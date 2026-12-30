"""Per-product ingredient exclusions: rows a product no longer contains.

data/ingredient-exclusions.json names them by exact ingredient name. Both rebuilds of
data/products.json apply the list last, so a removal survives the next run. A rebuild
from the database would otherwise put a dropped row straight back, because the
FileMaker recipe still carries it with a blank amount (Glen, 2026-12-30: "If the run
leaves it blank, it is not in the production").

Matching is exact. A name the rebuilt list no longer holds is reported, never guessed
at, so a renamed row shows up in the run's output instead of slipping through."""
from __future__ import annotations

import json
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(_ROOT, "data", "ingredient-exclusions.json")


def exclusions_path(products_path=None):
    """The exclusions file beside the catalogue being rebuilt, else the repository's."""
    if products_path:
        beside = os.path.join(os.path.dirname(products_path), "ingredient-exclusions.json")
        if os.path.exists(beside):
            return beside
    return DEFAULT_PATH


def load_exclusions(path=None):
    """{slug: [exact names]}. A missing or unreadable file raises: no file is not the
    same as nothing excluded."""
    with open(path or DEFAULT_PATH, encoding="utf-8") as f:
        raw = json.load(f)
    out = {}
    for slug, entry in raw.items():
        if slug.startswith("_"):
            continue
        names = (entry or {}).get("remove") if isinstance(entry, dict) else None
        if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
            raise ValueError(f"ingredient-exclusions: {slug} needs a list of names under 'remove'")
        out[slug] = list(names)
    return out


def apply_exclusions(products, exclusions):
    """Drop each excluded row from `products` in place.

    Returns (removed, not_found): lists of (slug, name). Only the `ingredients` list of a
    named product changes; every other field and product is left as it was."""
    removed, not_found = [], []
    for slug, names in exclusions.items():
        p = products.get(slug)
        if not isinstance(p, dict):
            not_found.extend((slug, n) for n in names)
            continue
        ings = p.get("ingredients") or []
        for n in names:
            keep = [i for i in ings if not (isinstance(i, dict) and i.get("name") == n)]
            if len(keep) == len(ings):
                not_found.append((slug, n))
            else:
                removed.append((slug, n))
            ings = keep
        if "ingredients" in p:
            p["ingredients"] = ings
    return removed, not_found
