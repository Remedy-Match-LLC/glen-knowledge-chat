#!/usr/bin/env python3
"""Stage C apply: merge the reviewed clean enrichment into data/products.json.

ONLY ADDS fields per product (ingredients, ingredients_source, description,
gk_stale, gk_stale_reason). NEVER overwrites existing fields (name, price_cents,
qbo_item_id, pinecone_title) and never touches the 162 recipe-less products.

Excludes the slugs in HOLD (low-confidence matches + Glen-flagged wrong/unconfirmed
matches) so nothing uncertain lands in the canonical catalog."""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dashboard.bracket_notes import strip_footnote_markers  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLEAN = os.path.join(ROOT, "data", "products-enrich-clean.json")
PRODUCTS = os.path.join(ROOT, "data", "products.json")
CORRECTIONS = os.path.join(ROOT, "data", "products-manual-corrections.json")

# Held out of the apply (flagged for Glen's review):
HOLD = {
    # low-confidence name matches
    "c15-syntropy-pentadecanoic-acid", "dry-eye-relief-program",
    "glucose-tolerance-program", "humic-acid", "macular-wellness-program",
    "serenity",
    # magnesium-taurate: a single-ingredient Pure Powder (Glen); the FMP
    # "Magnesium Glycinate" match is wrong. Held; its one ingredient is itself.
    "magnesium-taurate",
    # heart-health: "Rhythm Section/Restore" is a DIFFERENT product (Glen).
    "heart-health",
    # reverse-age (Reverse AGE) is confirmed a real product (Glen) -> applied.
    # day: an infoceutical with no ingredient panel. Its T33 name match was Vital Energy
    # Be's B-vitamin list, amygdalin included (Glen 2026-12-30: "Day is an infoceutical.
    # there is no B17."). Held so a rebuild cannot write that list back.
    "day",
}


def _clean_desc(text):
    if not text:
        return ""
    t = re.sub(r"\([^)]*remedies[^)]*\)", " ", text, flags=re.I)   # breadcrumb
    t = re.sub(r"(Retail|Your Price)\s*\$[\d.,]+", " ", t, flags=re.I)  # prices
    # Bare footnote markers, "[1]" or "[1][4]", are database notes (Glen, 2026-12-28).
    t = strip_footnote_markers(t)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > 600:
        t = t[:600].rsplit(" ", 1)[0] + "..."
    return t


def apply_corrections(products, corr):
    """Replay Glen's manual corrections onto `products` in place; return the slugs
    corrected. main() calls this, and tests call it too, so a test proves the real
    replay restores an approved text rather than a copy of its logic.

    Glen's manual corrections override the LLM output and the HOLD list."""
    corrected = []
    for slug, c in corr.items():
        if slug.startswith("_") or slug not in products:
            continue
        p = products[slug]
        if c.get("ingredients"):
            p["ingredients"] = c["ingredients"]
        # A dose-only fix patches the named lines and leaves the rest of the list, and its
        # source tag, to the upstream import. Pinning the whole list to fix one line would
        # restore today's unverified values over a later correction (Bone Builder D3,
        # review round 2, 2026-11-23).
        dose_only = bool(c.get("ingredient_doses")) and not c.get("ingredients")
        for _name, _dose in (c.get("ingredient_doses") or {}).items():
            # Names match with case and punctuation ignored: the enrichment file writes
            # "Vitamin D3 (Cholecalciferol)" where the catalogue has "Vitamin D3: Cholecalciferol".
            _key = re.sub(r"[^a-z0-9]", "", _name.lower())
            _hits = [i for i in p.get("ingredients") or []
                     if re.sub(r"[^a-z0-9]", "", str(i.get("name") or "").lower()) == _key]
            if len(_hits) != 1:
                raise ValueError(f"{slug}: ingredient_doses names {_name!r}, found {len(_hits)}")
            _hits[0]["dose"] = _dose
        # A description-only entry pins the approved text and nothing else: it leaves the
        # source tag, and so the stale-page flag, to the upstream import (sentence
        # deletions, 2026-12-30). Only note_* keys may sit beside it.
        desc_only = {k for k in c if not k.startswith("note_")} == {"description"}
        if not dose_only and not desc_only:
            p["ingredients_source"] = c.get("ingredients_source", "manual")
        # description/bottle_type are corrected here too, or the GK-scraped
        # description above wins on the next run and silently reverts the fix.
        # fibrolysis-factors reverted to the "Fibrolysis Factors . Price: $69.97."
        # placeholder exactly this way.
        if c.get("description"):
            p["description"] = c["description"]
        # A bundle's approved text is its pinned intro (Estrogen and Fibrin Balance
        # Program, 2026-10-09).
        if c.get("intro"):
            p["intro"] = c["intro"]
        # Pinned page texts and chat roles (Estro-Clear, spec 2026-10-10-estro-clear-roles).
        # Restored here so a writer that rebuilds the record cannot drop them silently.
        # research_links and content_since: Clarity, 2026-10-23.
        for _pinned_field in ("ingredient_roles", "copy_pinned", "order_note", "research_links",
                              "content_since"):
            if c.get(_pinned_field):
                p[_pinned_field] = c[_pinned_field]
        # Replayed by key presence, so an approved empty text or list also clears an old
        # one, and emptying a hide list un-hides (Dental Powder v12, review round 1). The
        # only other entry holding an empty one, b17-syntropy, holds the same in
        # products.json.
        for _pinned_field in ("how_it_works", "learn_markdown", "benefits",
                              "directions_label", "hide_sections", "related_exclude",
                              "page_text", "waitlist_only"):
            if _pinned_field in c:
                p[_pinned_field] = c[_pinned_field]
        # The chatbot's caution opt-in is a switch, so an explicit false is replayed too:
        # withdrawing it must take the caution back out of the bot (review round 2,
        # Brain Cleanse, 2026-10-15).
        # A held Learn more page (card #1313), by key presence so false releases it.
        if "learn_held" in c:
            p["learn_held"] = c["learn_held"] is True
        if "chat_caution" in c:
            p["chat_caution"] = bool(c["chat_caution"])
        # A bundle's allowlist of component cautions, replayed by key presence too, so an
        # emptied list also withdraws them (Sleep Syntropy spec, 2026-10-15).
        if "caution_components" in c:
            p["caution_components"] = list(c["caution_components"] or [])
        if c.get("bottle_type"):
            p["bottle_type"] = c["bottle_type"]
        for _label_field in ("directions", "warning"):
            if c.get(_label_field):
                p[_label_field] = c[_label_field]
        if c.get("panel_note"):
            p["panel_note"] = c["panel_note"]
            if c.get("panel_note_link"):
                p["panel_note_link"] = c["panel_note_link"]
        if c.get("note"):
            p["enrichment_note"] = c["note"]
        # a Glen-verified formula is authoritative here -> not a stale-GK item.
        # Only a MANUAL correction clears the flag: a record that pins one label name but
        # keeps its original source (the nine garlic products, 2026-09-14) must not
        # silently mark its GrooveKart page as current.
        if p.get("ingredients_source") == "manual" and not desc_only:
            p.pop("gk_stale", None)
            p.pop("gk_stale_reason", None)
        corrected.append(slug)

    return corrected


# HELD, card 1880 (Glen, approved 2027-01-01). Run against the real catalogue, this script
# would rewrite 135 products: 61 ingredient lists, 11 doses (among them Macular Wellness
# Crocin's salvianolic acid B, blank to 50 mg, where card 1833 sets 20 mg) and 21
# descriptions, overwriting rulings made since its data was built. It refuses until the 61
# are reconciled row by row and Glen has ruled on the real changes. Do not lift this by
# making the script's data match the catalogue: that hides the drift, the only record of
# what it would have done. Lift it only in a change that cites his ruling.
HELD_CARD_1880 = True
_REAL_PRODUCTS = os.path.join(ROOT, "data", "products.json")


class HeldByCard1880(SystemExit):
    pass


def _refuse_if_held():
    # The real catalogue is data/products.json beside the app (app.py at ROOT): a checkout,
    # a worktree, a ZIP download or a deploy. A test that copies only this script and
    # data/ into a temporary folder has no app.py there and is not refused.
    in_checkout = os.path.exists(os.path.join(ROOT, "app.py"))
    if (HELD_CARD_1880 and in_checkout
            and os.path.realpath(PRODUCTS) == os.path.realpath(_REAL_PRODUCTS)):
        raise HeldByCard1880(
            "apply_enrichment.py is HELD by card 1880: it would rewrite 61 ingredient lists, "
            "11 doses and 21 descriptions over Glen's later rulings. Nothing was written. "
            "See the comment above HELD_CARD_1880.")


def main():
    _refuse_if_held()
    clean = json.load(open(CLEAN))
    doc = json.load(open(PRODUCTS))
    products = doc.get("products", {})

    applied, held, missing = [], [], []
    for slug, e in clean.items():
        if slug in HOLD:
            held.append(slug)
            continue
        if slug not in products:
            missing.append(slug)
            continue
        p = products[slug]
        ings = e.get("ingredients") or []
        if not ings:
            continue
        p["ingredients"] = ings                      # clean [{name, dose}]
        p["ingredients_source"] = e.get("ingredients_source")
        desc = _clean_desc(e.get("description"))
        if desc:
            p["description"] = desc
        if e.get("gk_stale"):
            p["gk_stale"] = True
            if e.get("stale_reason"):
                p["gk_stale_reason"] = e["stale_reason"]
        applied.append(slug)

    # Glen's manual corrections override the LLM output and the HOLD list.
    corrected = []
    if os.path.exists(CORRECTIONS):
        corrected = apply_corrections(products, json.load(open(CORRECTIONS)))

    # A row Glen approved for one product survives a rebuilt list that lacks it
    # (Bioavailability Blend, cards 1781, 1782 and 1795; dashboard/approved_rows.py).
    from dashboard.approved_rows import ensure_approved_rows
    for p in products.values():
        if isinstance(p, dict):
            ensure_approved_rows(p)

    doc["_enriched"] = "ingredients (FMP/Formulations/GK) + descriptions applied 2026-06-05; see products-stale-gk-clean.md"
    json.dump(doc, open(PRODUCTS, "w"), indent=2, ensure_ascii=False)

    print(f"applied: {len(applied)}  corrected: {len(corrected)} ({', '.join(sorted(corrected))})  "
          f"held: {len(held)}  missing-from-products.json: {len(missing)}")
    if held:
        print("HELD (flagged for review):", ", ".join(sorted(held)))
    if missing:
        print("MISSING (in clean candidate but not products.json):", ", ".join(sorted(missing)))


if __name__ == "__main__":
    main()
