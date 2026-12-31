"""Self-contained product-selection chat scoped to a single practitioner's catalog.
Recommends ONLY from the supplied catalog; never emits external/RM links or prices."""
import json, re

from dashboard.portal_concierge import SOURCED_PRODUCT_CLAIMS
from dashboard import capsule_rule

_SYSTEM = (
    "You are a product-selection assistant for a natural-health practitioner's own "
    "dispensary. You may ONLY discuss and recommend products from the CATALOG provided "
    "below. Never mention, link to, or price any other store, website, or 'online' option. "
    "Never invent products not in the catalog. In the reply, write every product "
    "as [[its-catalog-slug]]; never type a product name yourself. The server replaces "
    "valid markers with current catalog names and blocks invalid markers. Keep replies "
    "short and supportive.\n"
    # The client and invoice chats use this prompt too, so it carries the shared rule
    # (review of #1944, 2026-10-18). The CATALOG below is the product data.
    + SOURCED_PRODUCT_CLAIMS +
    "Return JSON: {\"reply\": str, \"suggested_slugs\": [slugs from the catalog]}.\n\nCATALOG:\n"
)
_URL_RE = re.compile(r"https?://\S+", re.I)
_BANNED = re.compile(r"\b(truly\.vip|truly\.so|remedy[\s-]*match|illtowell)\S*", re.I)


def _llm_json(system, messages):
    """One Haiku call returning parsed JSON. Monkeypatched in tests."""
    import app as _app
    r = _app._cl.messages.create(
        model="claude-haiku-4-5-20251001", max_tokens=400,
        system=system, messages=messages)
    txt = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    m = re.search(r"\{.*\}", txt, re.S)
    return json.loads(m.group(0)) if m else {"reply": txt.strip(), "suggested_slugs": []}


def _scrub(text):
    text = _URL_RE.sub("", text or "")
    text = _BANNED.sub("our selection", text)
    return text.strip()


_CONFIRMED_NAME_CORRECTIONS = {"skin support": "perfect-skin"}


def _ground_product_names(text, catalog):
    """Render product markers from the catalog and block unknown markers/names."""
    by_slug = {c["slug"]: c for c in (catalog or [])}

    def marker(match):
        slug = match.group(1).strip()
        product = by_slug.get(slug)
        if product:
            return product.get("name") or slug
        print(f"[catalog-grounding] blocked unknown product slug {slug!r}", flush=True)
        return "a catalog product"

    grounded = re.sub(r"\[\[([^\]]+)\]\]", marker, text or "")
    for phrase, slug in _CONFIRMED_NAME_CORRECTIONS.items():
        product = by_slug.get(slug)
        replacement = ((product.get("name") or slug) if product
                       else "a catalog product")
        grounded = re.sub(re.escape(phrase), replacement, grounded, flags=re.I)
    return grounded


def scoped_reply(message, history, catalog, overlay=""):
    """Return {reply, suggested_slugs} grounded only in `catalog`
    ([{slug,name,description}]). Suggested slugs are validated against the catalog;
    the reply is scrubbed of any external links/store mentions."""
    valid = {c["slug"] for c in (catalog or [])}
    cat_txt = "\n".join(f"- {c['slug']}: {c.get('name','')} — {c.get('description','')}"
                        for c in (catalog or []))
    msgs = list(history or []) + [{"role": "user", "content": str(message or "")}]
    try:
        # 28 Dec 2026, log 4153: the capsule rule reaches these chats too, without the size 4
        # answer, whose link this module forbids.
        out = _llm_json(_SYSTEM + (overlay + "\n\n" if overlay else "") + cat_txt + capsule_rule.SCOPED_RULE, msgs)
    except Exception as e:
        # 2026-12-30: the approved text, without the contact lines (this chat names no
        # Remedy Match address). The error goes to the server log and chat_errors only.
        import app as _app
        route = "scoped-chat"
        try:
            from flask import has_request_context, request
            if has_request_context() and request.url_rule is not None:
                route = request.url_rule.rule
        except Exception:  # noqa: BLE001
            pass
        return {"reply": _app._visitor_fail(route, "model", e, scoped=True),
                "suggested_slugs": []}
    suggested = out.get("suggested_slugs") or []
    slugs = [s for s in suggested if s in valid]
    for slug in suggested:
        if slug not in valid:
            print(f"[catalog-grounding] blocked unknown suggested slug {slug!r}",
                  flush=True)
    reply = _ground_product_names(_scrub(out.get("reply", "")), catalog)
    return {"reply": reply, "suggested_slugs": slugs}
