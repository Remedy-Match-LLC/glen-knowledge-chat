"""Publish an authored Biofield Intake report to the illtowell.com client portal.

Pure / none-raising builder + an injectable prod POST. PHI stays local; only the
finished portal payload crosses to prod via the existing /admin/portal/upsert.
"""
import json
import re
import secrets
import requests

from dashboard.practitioner_portal import name_to_slug
from dashboard import wholesale_pricing as _pricing
from dashboard.biofield_invoice import line_bottles
from dashboard.biofield_authoring import authored_report, remedy_dosing, merge_dosing
from dashboard.biofield_narrative import get_narrative

# Protocol wordings that differ from the catalog. Keyed by alphanumeric-only,
# lowercased remedy text so "Focus, Neuromagnesium" and "Focus Neuro-Magnesium"
# collapse to the same key.
ALIAS_SLUGS = {
    # Focus is the stocked jar; neuro-magnesium is the Founding Batch presale, which keeps
    # its own name (production, approved by Glen 2026-09-28).
    "focusneuromagnesium": "focus-neuro-magnesium-powder",
    "focusneuromagnesiumpowder": "focus-neuro-magnesium-powder",
    "communityspiritformulainterrainrestore": "terrain-restore",
    # Cistus Syntropy Powder was replaced by Cistus Shield capsules (Glen, 2026-09-10).
    # `superseded_by` carries "Cistus" and "Cistus Synergy" forward on its own; these
    # three match nothing in the catalog, so only an alias reaches them. "cystusshield"
    # is Glen's own misspelling, used on 2026-09-10, so it will recur.
    "cistussyntropy": "cistus-shield",
    "cistussyntropypowder": "cistus-shield",
    "cystusshield": "cistus-shield",
}


def _norm_key(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def load_catalog():
    """The slug-keyed products map (data/products.json 'products')."""
    return _pricing._load_catalog()


_FOCUS, _PRESALE = "focus-neuro-magnesium-powder", "neuro-magnesium"


def _remedy_keys(remedy):
    """Alias keys for a layer's remedy text: the whole text and each remedy joined by
    ' + ' or ';', so "Chelation + Focus Neuro-Magnesium" yields both."""
    parts = [remedy or ""] + re.split(r"\s\+\s|;|\n", remedy or "")
    return {re.sub(r"[^a-z0-9]", "", p.lower()) for p in parts if p.strip()}


def _rehome_one(content):
    """The content with its presale line moved to the stocked jar, or None to leave it.

    Moves only when the layers name Focus and nothing else that reads as the presale
    ("Neuro Magnesium" in any spelling), and the list holds a presale line but no jar line:
    two lines may both be real, so they are left for a person (review round 2)."""
    if not isinstance(content, dict):
        return None
    items = content.get("reorder_items") or []
    if not isinstance(items, list):
        return None
    slugs = [i.get("slug") for i in items if isinstance(i, dict)]
    if _PRESALE not in slugs or _FOCUS in slugs:
        return None
    focus = {k for k, v in ALIAS_SLUGS.items() if v == _FOCUS}
    keys = set()
    for L in content.get("layers") or []:
        if isinstance(L, dict):
            keys |= _remedy_keys(L.get("remedy"))
    if not (keys & focus):
        return None
    # A presale spelling names neuro-magnesium without Focus. (The whole text of a joined
    # layer, "Chelation + Focus Neuro-Magnesium", names Focus, and its parts are split out.)
    if any("neuromagnesium" in k and "focus" not in k for k in keys):
        return None
    out = dict(content)
    # The line keeps its own quantity and the special price set at publishing.
    out["reorder_items"] = [dict(i, slug=_FOCUS) if isinstance(i, dict) and i.get("slug") == _PRESALE
                            else i for i in items]
    return out


def rehome_focus_reorder_items(cx):
    """Move stored reorder lines that came from a Focus remedy off the presale slug.

    reorder_items is persisted portal content, so reports published before the alias moved
    still hold neuro-magnesium for Focus (production counted 1 on 2026-09-28). Only rows whose
    content mentions the presale slug are read. A row is written only if it is unchanged since
    it was read, so a newer save wins. Idempotent. Returns the rows changed; commits."""
    moved = 0
    for table in ("portal_biofield_reports", "client_portals"):
        try:
            rows = cx.execute(f"SELECT id, content_json FROM {table} "
                              "WHERE content_json LIKE '%\"neuro-magnesium\"%'").fetchall()
        except Exception:  # noqa: BLE001 - table not created yet
            try:
                cx.rollback()
            except Exception:  # noqa: BLE001
                pass
            continue
        for rid, raw in rows:
            try:
                new = _rehome_one(json.loads(raw or "{}"))
            except Exception:  # noqa: BLE001 - one bad report never stops the rest
                new = None
            if new is None:
                continue
            cur = cx.execute(f"UPDATE {table} SET content_json=? WHERE id=? AND content_json=?",
                             (json.dumps(new), rid, raw))
            if getattr(cur, "rowcount", 1):
                moved += 1
        cx.commit()
    return moved


def resolve_remedy_slug(name, catalog):
    """Resolve a protocol remedy name to a catalog slug: alias override first,
    then the in-repo fuzzy resolver. None when genuinely unresolvable.

    Every hit is routed through `superseded_slug`, because this result is STORED in
    `reorder_items` — persisted portal content, not a per-request lookup. The matchers
    below compare against `product["name"]` and never check `inactive`, so a retired
    record keeps matching its own name forever. Without the redirect, retiring a
    product silently starts writing dead slugs into every report published after it.
    Same rule, same reason as `test_superseded_write_boundary.py`."""
    if not (name or "").strip():
        return None
    return _live(_match(name, catalog), catalog)


def _live(slug, catalog):
    """A stored slug must name the survivor, never the record it replaced. An off-sale
    record with no survivor stores nothing (Molybdenum Syntropy, 2026-10-07)."""
    if not slug:
        return None
    from dashboard.products import superseded_slug
    live = superseded_slug(slug, catalog or {})
    return None if ((catalog or {}).get(live) or {}).get("inactive") else live


def _match(name, catalog):
    alias = ALIAS_SLUGS.get(_norm_key(name))
    if alias:
        return alias
    wanted = (name or "").strip().lower()
    for slug, product in (catalog or {}).items():
        if (product.get("name") or "").strip().lower() == wanted:
            return slug
    from dashboard.biofield_invoice import (
        CUSTOM_TERRAIN_RESTORE_SLUG, _old_names, terrain_restore_fallback)
    # A renamed product's old name, as the invoice resolves it, before the Terrain
    # Restore fallback swallows "LF-CHNG ... in Terrain Restore" (2026-12-21).
    old = _old_names().get(" ".join(wanted.split()))
    if old and old in (catalog or {}) and not (catalog[old] or {}).get("inactive"):
        return old
    if " in terrain restore" in " ".join(wanted.replace("-", " ").split()):
        # An ingredient for the client's Terrain Restore bottle: an exact product, or
        # the bottle itself, never a near match. A near match turned "Digestzymes in
        # Terrain Restore" into a bare Digestzymes bottle, and "Jasper Gem Elixir in
        # Terrain Restore" into Green Jasper (Glen, 2026-10-19; review rounds 1 and 2).
        # A spelling the bottle cannot take stays unresolved, as the invoice skips it.
        live = {s: p for s, p in (catalog or {}).items() if not (p or {}).get("inactive")}
        custom = live.get(CUSTOM_TERRAIN_RESTORE_SLUG) or {}
        return terrain_restore_fallback(name, live, bool(custom)
                                        and not custom.get("waitlist_only"))
    return name_to_slug(name, catalog)


def _dosing(layer):
    parts = [(layer.get("dosage") or "").strip(),
             (layer.get("frequency") or "").strip(),
             (layer.get("timing") or "").strip()]
    return " ".join(p for p in parts if p)


def _cue_candidates(layer):
    """Ordered phrases to locate this layer in the narrative blob."""
    rem = (layer.get("remedy") or "").strip()
    out = []
    if rem:
        out.append(rem)
        first = rem.split(",")[0].strip()      # "Focus, Neuromagnesium" -> "Focus"
        if first and first != rem:
            out.append(first)
    head = (layer.get("head") or "").strip()
    if head:
        out.append(head)
    return out


# A layer's paragraph opens with its number: "1. ", "2) ", "**3.** ". Only a number at
# the start of a PARAGRAPH counts: a list inside a paragraph, or a closing "Next steps"
# list, is not a layer boundary (blind review, 2026-09-25).
_NUM_PREFIX = re.compile(r"^[ \t]*(?:#{1,6}[ \t]*)?(?:\*\*)?(\d{1,2})[.)](?:\*\*)?[ \t]+",
                         re.MULTILINE)
_PARA_BREAK = re.compile(r"\n[ \t]*\n\s*")


def _paragraph_starts(text):
    return [0] + [m.end() for m in _PARA_BREAK.finditer(text)]


def _has_cue(segment, layer):
    low = segment.lower()
    return any(c.lower() in low for c in _cue_candidates(layer))


def _numbered_segments(text, layers):
    """One segment per numbered paragraph, the number stripped (the card shows its own).
    Trusted only when the paragraph numbers run exactly 1..n and paragraph k names a cue
    of layer k. A numbered terrain paragraph, extra numbers, or a stray list otherwise
    shifted every card onto the wrong layer. None when not trusted."""
    n = len(layers)
    numbered = []
    for start in _paragraph_starts(text):
        m = _NUM_PREFIX.match(text, start)
        if m:
            numbered.append((int(m.group(1)), start, m.end()))
    if [k for k, _, _ in numbered] != list(range(1, n + 1)):
        return None
    # A closing recap list ("What to do:\n\n1. Take Liver Flow...") repeats remedies the
    # letter already explained, each in its own paragraph (blind review round 3). An intro
    # naming the whole chain in one sentence is normal and keeps the numbering.
    head = text[:numbered[0][1]]
    paras = [p for p in _PARA_BREAK.split(head) if p.strip()]
    with_cue = [p for p in paras if any(_has_cue(p, layer) for layer in layers)]
    if paras and (paras[-1].rstrip().endswith(":") or len(with_cue) >= 2):
        return None
    segs = []
    for i, (_, _, body) in enumerate(numbered):
        stop = numbered[i + 1][1] if i + 1 < n else len(text)
        segs.append(text[body:stop].strip())
    if not all(_has_cue(seg, layer) for seg, layer in zip(segs, layers)):
        return None
    return segs


def segment_narrative(narrative, layers):
    """Split the single narrative blob into one segment per layer.

    By the writer's numbered paragraphs first. Cutting at each remedy's name started
    every portal card mid-paragraph and ended it with the next layer's opening clause
    (clinical, 2026-09-25, Peach Goddard). The remedy cues remain the fallback for a
    narrative without clean numbering. Returns a list aligned to ``layers``; ``[]``
    when it cannot align."""
    # "\r\n" never matches the blank-line search below (blind review, 2026-09-25).
    text = (narrative or "").replace("\r\n", "\n")
    if not text or not layers:
        return []
    numbered = _numbered_segments(text, layers)
    if numbered:
        return numbered
    low = text.lower()
    positions = []
    cursor = 0
    for layer in layers:
        found = -1
        for cue in _cue_candidates(layer):
            idx = low.find(cue.lower(), cursor)
            if idx != -1:
                found = idx
                break
        if found == -1:
            return []                          # a layer has no cue -> fall back
        positions.append(found)
        cursor = found + 1
    # Narratives written before the paragraphs were numbered (a2 to a32 on 2026-09-25)
    # still come apart at blank lines. Move each cut back to the start of the paragraph
    # its cue sits in, so a card never opens mid-sentence, as long as that stays after
    # the previous cut.
    prev = -1
    for i, pos in enumerate(positions):
        breaks = [m.end() for m in _PARA_BREAK.finditer(text, prev + 1, pos)]
        if breaks:
            positions[i] = breaks[-1]
        prev = positions[i]
    # positions are strictly increasing by construction (each search starts past
    # the previous hit). Slice between consecutive cue starts.
    segs = []
    for i, start in enumerate(positions):
        end = positions[i + 1] if i + 1 < len(positions) else len(text)
        seg = text[start:end].strip()
        lead = _NUM_PREFIX.match(seg)         # only at the card's start, never a list inside
        segs.append(seg[lead.end():] if lead else seg)
    return segs


# A device one household shares, and the line the portal shows after its dose. Glen,
# 2026-11-21: "Same laser can be shared by multiple people and animals", then "add the
# line" to this wording.
SHARED_DEVICE_NOTES = {
    "harmony-laser": "One laser can be shared by everyone in your household.",
}


def _with_share_note(dosing, slug):
    note = SHARED_DEVICE_NOTES.get(slug or "")
    if not note:
        return dosing
    d = (dosing or "").strip().rstrip(":;,").rstrip()
    if not d:
        return note
    # A sentence already ends at . ! ? or an ellipsis, even inside a closing quote or
    # bracket.
    ended = re.search(r"[.!?\u2026][\"')\]\u201d\u2019]*$", d)
    return d + ("" if ended else ".") + " " + note


def build_portal_content(cx, test_id, *, special_price_cents, catalog=None,
                         audio_url=None, report_pdf_url=None, findings_provider=None,
                         primary_on=None):
    """Map an authored intake report to the portal content payload.

    `primary_on` is the set of sections switched on in the Biofield Analysis. A layer
    remedy whose section is off is left out of the layers, the reorder list and the
    schedule, as it is left off the invoice and the printed report (Glen,
    2026-10-19). None publishes every layer remedy, as before.

    Returns {email, name, scan_date, scan_id, content, unresolved}. Never raises
    on missing narrative (falls back to greeting=full narrative, blank meanings)."""
    cat = catalog if catalog is not None else load_catalog()
    rep = authored_report(cx, test_id)
    # Glen's narrative is cut into cards by the layers as he wrote them, so a
    # switch never changes which of his words land on which card.
    written_layers = rep.get("layers") or []
    if primary_on is not None:
        from dashboard.biofield_report_split import primary_report
        rep = primary_report(rep, primary_on)
    raw_layers = rep.get("layers") or []
    client = rep.get("client") or {}
    name = (client.get("name") or "").strip()
    first = name.split()[0] if name else ""

    # One portal layer per CAUSAL-CHAIN LAYER, not per remedy row. A layer can carry
    # several remedies (Glen, 2026-09-22: "one card per layer with all its remedies").
    # They share one card, with the remedies joined by " + ", the form the console
    # portal editor already reads (syncOrderFromLayers splits on "+"). Grouping is the
    # intake page's own group_layers, so the portal numbers layers as the page does.
    from dashboard.biofield_report_html import group_layers
    groups = group_layers(raw_layers)
    written = group_layers(written_layers) if written_layers is not raw_layers else groups

    narrative = get_narrative(cx, test_id) or ""
    segs = segment_narrative(narrative, [g["rows"][0] for g in written])
    if segs:
        greeting = f"Aloha {first}," if first else "Aloha,"
        meanings = segs
    else:
        greeting = narrative or (f"Aloha {first}," if first else "Aloha,")
        meanings = [""] * len(groups)

    layers, reorder, seen, unresolved, candidates = [], [], set(), [], []
    for i, g in enumerate(groups):
        names, dosings = [], []
        for L in g["rows"]:
            remedy = (L.get("remedy") or "").strip()
            if not remedy:
                continue
            # Standard-dosage fallback: fill any dose field the practitioner left blank
            # from the product catalog default (remedy_dosing -> fmp_snap_products), so
            # every unblurred recommendation carries its standard schedule. merge_dosing
            # fills per-field, so an authored value (a manual biofield test) always wins
            # over the standard.
            dose = merge_dosing(L.get("dosage"), L.get("frequency"), L.get("timing"),
                                remedy_dosing(cx, remedy))
            slug = resolve_remedy_slug(remedy, cat)
            if remedy not in names:
                names.append(remedy)
                dosings.append((remedy, _with_share_note(_dosing(dose), slug)))
            if slug is None:
                if remedy not in unresolved:
                    unresolved.append(remedy)
                continue
            from dashboard.biofield_invoice import RECOMMEND_ONLY_SLUGS
            if slug in RECOMMEND_ONLY_SLUGS:
                continue                      # shown on the report, never carted
            candidates.append({"slug": slug, "qty": line_bottles(L), "name": remedy})
        if len(dosings) > 1:
            dosing = "; ".join(f"{n}: {d}" if d else n for n, d in dosings)
        else:
            dosing = dosings[0][1] if dosings else ""
        layers.append({
            "n": g["layer"],
            "title": (g.get("head") or "").strip(),
            "meaning": meanings[i] if i < len(meanings) else "",
            "remedy": " + ".join(names),
            "dosing": dosing,
        })

    # All "in Terrain Restore" items are one bottle of Terrain Restore, as on the
    # invoice (Glen, 2026-10-19). Then one remedy on several layers is one product
    # with the largest count, as the invoice does (build_invoice_lines).
    from dashboard.biofield_invoice import CUSTOM_TERRAIN_RESTORE_SLUG, fold_terrain_restore
    cat_d = cat if isinstance(cat, dict) else {}

    def _ready(slug):
        p = cat_d.get(slug)
        return bool(p) and not p.get("inactive") and not p.get("waitlist_only")

    for cand in fold_terrain_restore(candidates, _ready(CUSTOM_TERRAIN_RESTORE_SLUG),
                                     name_of=lambda sl: (cat_d.get(sl) or {}).get("name"),
                                     ready=_ready):
        slug = cand["slug"]
        if slug in seen:
            for it in reorder:
                if it["slug"] == slug:
                    it["qty"] = max(it["qty"], cand["qty"])
            continue
        seen.add(slug)
        item = {"slug": slug, "qty": cand["qty"]}
        if cand.get("note"):
            item["note"] = cand["note"]
        if cand.get("held"):
            item["held"] = cand["held"]       # so a later edit can unfold it
        # No courtesy price means store prices: the item carries no price at all.
        # A stored 0 was read as a $0 price (found on a client report, 2026-10-09).
        # A Terrain Restore with added ingredients is always its catalog price (Glen,
        # 2026-10-19: "yes, always $70"), so it takes no courtesy price.
        if (special_price_cents and int(special_price_cents) > 0
                and slug != CUSTOM_TERRAIN_RESTORE_SLUG
                and not (cat_d.get(slug) or {}).get("fixed_price")):
            item["price_cents"] = int(special_price_cents)
        reorder.append(item)

    # Bake the ASSIGNED stresses under each layer (from list_stresses' by_layer grouping)
    # so the portal can show, per layer, which stress patterns that layer addresses.
    # Each row carries its group's number AND its rid: without the rid, a stress placed
    # on a layer by hand (biofield_auth_layer_stress, keyed by row id) was never read.
    # Best-effort; a stress lookup failure must never break a publish.
    try:
        from dashboard import biofield_stress as _bstr
        # The layers' findings are the scan's, not the remedies': read from the rows
        # as written, so a switched-off remedy never hides its layer's stresses.
        _chain = [{"layer": g["layer"], "head": L.get("head"), "remedy": L.get("remedy"),
                   "rid": L.get("rid")}
                  for g in written for L in g["rows"]]
        _sbl = {}
        for _grp in (_bstr.list_stresses(cx, test_id, _chain).get("by_layer") or []):
            _sbl[_grp.get("layer")] = [{"code": (s.get("code") or ""), "label": (s.get("label") or "")}
                                       for s in (_grp.get("stresses") or [])]
        for _cl in layers:
            _cl["stresses"] = _sbl.get(_cl["n"], [])
    except Exception:
        for _cl in layers:
            _cl.setdefault("stresses", [])

    # Bake the scan's findings (name + e4l_description) into the portal content so
    # the client-portal stress-pattern chips render. findings_for_scan_date reads the
    # local e4l.db and returns the findings for the EXACT scan_date being published
    # (scan_context would always return the latest scan). Injectable for tests; never
    # raises (portal must publish even when e4l.db is missing/unreadable). Trimmed to
    # the fields the portal uses. Empty when no scan matches that date.
    email = (client.get("email") or "").strip().lower()
    scan_date = rep.get("date") or ""
    findings = []
    if email and scan_date:
        try:
            _fp = findings_provider
            if _fp is None:
                from dashboard.biofield_e4l import findings_for_scan_date as _fp
            raw = _fp(email, scan_date) or []
            findings = [{"code": f.get("code", ""), "name": f.get("name", ""),
                         "description": f.get("description", ""), "rank": f.get("rank")}
                        for f in raw]
        except Exception:
            findings = []

    content = {
        "greeting": greeting,
        "video": {"url": "", "label": "Watch your message from Dr. Glen"},
        # Terrain reading from the scan's BSI (phase P + spoken location). Carried so
        # the portal report can show it at the top, mirroring the printed report.
        "phase": rep.get("phase"),
        "location": rep.get("location") or "",
        "layers": layers,
        "reorder_items": reorder,
        "pricing_note": "",
        "findings": findings,
        "biofield_status": "confirmed",
        # A comped intake has no payment by design, so the portal's paid gate needs
        # to be told, or it would blur exactly the reports Glen chose to give away.
        "comped_intake": comped_intake(cx, test_id),
        "client_id": str(client.get("client_id") or "").strip(),
        # Time-of-day remedy schedule (Breakfast/Lunch/Dinner/etc.), same source the
        # printed report uses (authored_report -> build_schedule). Forward-only:
        # existing portals must be re-published to gain it.
        "schedule": rep.get("schedule") or {},
    }
    if audio_url:
        content["audio"] = {"url": audio_url, "label": "Listen to your walkthrough"}
    if report_pdf_url:
        content["report_pdf"] = {"url": report_pdf_url}
    return {
        "email": email,
        "name": name,
        "scan_date": scan_date,
        "scan_id": "",
        # Glen's own analysis, published from the local app: a paid Biofield. Sent at
        # the top of the upsert body so the report row keeps it through any later edit.
        "report_kind": "biofield",
        "content": content,
        "unresolved": unresolved,
    }


def publish_to_portal(payload, *, base_url, console_key, send=False,
                      send_if_new=False, http_post=None):
    """POST the portal payload to the prod /admin/portal/upsert.

    send=True auto-emails the portal link on EVERY publish. This used to claim it
    "only emails when a NEW token is minted"; it never did -- the upsert resolves an
    existing client's stable link precisely so send=true can re-notify them when a
    new scan lands. Acting on that claim mails a client "your healing home is ready"
    every time the practitioner prints.

    send_if_new=True is the once-only form: the upsert emails only when it actually
    minted a token, so a longstanding client is never mailed as though they were new.

    Returns the parsed JSON (contains url/token). Raises RuntimeError on non-2xx."""
    post = http_post or requests.post
    url = f"{base_url.rstrip('/')}/admin/portal/upsert"
    body = {**payload, "send": bool(send)}
    if send_if_new:
        body["send_if_new"] = True
    r = post(url, json=body, headers={"X-Console-Key": console_key}, timeout=30)
    if not (200 <= r.status_code < 300):
        raise RuntimeError(f"portal upsert failed {r.status_code}: {r.text[:300]}")
    return r.json()


def comped_intake(cx, test_id):
    """True when this test was run without charging for the analysis, so the portal
    gate can un-blur it: a comped intake has no payment by design."""
    from dashboard.biofield_authoring import get_no_charge
    try:
        return bool(get_no_charge(cx, test_id))
    except Exception:
        return False


def _asset_name(ext):
    """Return an opaque portal asset filename: biofield-<16 hex chars>.<ext>."""
    return f"biofield-{secrets.token_hex(8)}.{ext}"


def upload_asset(data_bytes, filename, *, base_url, console_key, http_put=None):
    """PUT raw bytes to the prod /portal-asset/upload; return the served url.
    Raises RuntimeError on non-2xx. http_put injectable (defaults requests.put)."""
    put = http_put or requests.put
    url = f"{base_url.rstrip('/')}/portal-asset/upload?filename={filename}"
    r = put(url, data=data_bytes, headers={"X-Console-Key": console_key}, timeout=60)
    if not (200 <= r.status_code < 300):
        raise RuntimeError(f"asset upload failed {r.status_code}: {r.text[:300]}")
    return r.json()["url"]
