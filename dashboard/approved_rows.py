"""Ingredient rows Glen approved for one product, with that product's own row text.

A product may carry `approved_rows`: a list of {"name", "dose", "info"}. Two things follow.

1. The product page shows `info` as that row's hover text on THIS product only. The usual
   row text comes from the ingredient's own page, keyed by the ingredient's slug, and so is
   shared by every product listing it. The Bioavailability Blend row is listed by about 25
   products, at 34.5, 34, 17 and 5 mg, and Glen approved its text for nine of them (cards
   1781, 1782 and 1795, 2026-12-30). The text names 34.5 mg, so it is shown only when the
   row's dose is still the approved dose.

To take a product off, delete its `approved_rows` entry and its row, both in its own
products.json record. Nothing else holds them: the corrections replay lists do not carry
the row. Do that when the product is next made without the blend.
2. A rebuild of the ingredient list (scripts/generate_panels_from_db.py from the FileMaker
   recipes, scripts/apply_enrichment.py from the enrichment file) puts an approved row
   back at the end if the rebuilt list lacks it. Without this, a rebuild drops the rows
   added for those cards on every product whose recipe does not list the blend.
"""


def approved_rows(p):
    """The product's approved rows that carry a name, a dose and a text."""
    rows = (p or {}).get("approved_rows")
    if not isinstance(rows, list):
        return []
    return [r for r in rows if isinstance(r, dict)
            and all(isinstance(r.get(k), str) and r.get(k).strip() for k in ("name", "dose", "info"))]


def approved_info(p, name, dose):
    """The approved text for the row `name` at `dose`, or None."""
    for r in approved_rows(p):
        if r["name"] == (name or "") and r["dose"] == (dose or ""):
            return r["info"]
    return None


def ensure_approved_rows(p):
    """Append each approved row the product's ingredient list lacks, by name. Return the
    names appended. A row already there is left as it is, whatever its dose."""
    ings = p.get("ingredients")
    if not isinstance(ings, list):
        return []
    have = {i.get("name") for i in ings if isinstance(i, dict)}
    added = []
    for r in approved_rows(p):
        if r["name"] not in have:
            ings.append({"name": r["name"], "dose": r["dose"]})
            have.add(r["name"])
            added.append(r["name"])
    return added
