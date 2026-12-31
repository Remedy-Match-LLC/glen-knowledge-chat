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
import re

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_PATH = os.path.join(_ROOT, "data", "ingredient-exclusions.json")


def exclusions_path(products_path=None):
    """The exclusions file beside the catalogue being rebuilt, else the repository's."""
    if products_path:
        beside = os.path.join(os.path.dirname(products_path), "ingredient-exclusions.json")
        if os.path.exists(beside):
            return beside
    return DEFAULT_PATH


def _entries(path):
    with open(path or DEFAULT_PATH, encoding="utf-8") as f:
        raw = json.load(f)
    for slug, entry in raw.items():
        if slug.startswith("_"):
            continue
        if not isinstance(entry, dict) or not ("remove" in entry or "dose" in entry):
            raise ValueError(f"ingredient-exclusions: {slug} needs 'remove' or 'dose'")
        yield slug, entry


def load_exclusions(path=None):
    """{slug: [exact names]}. A missing or unreadable file raises: no file is not the
    same as nothing excluded."""
    out = {}
    for slug, entry in _entries(path):
        if "remove" not in entry:
            continue
        names = entry["remove"]
        if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
            raise ValueError(f"ingredient-exclusions: {slug} needs a list of names under 'remove'")
        out[slug] = list(names)
    return out


def load_doses(path=None):
    """{slug: {exact name: amount}}: rows whose amount is set from the label and run (card
    1833: Salvianolic Acid B at 20 mg on Macular Wellness Safranal and Crocin, where the
    FileMaker recipe leaves it blank)."""
    out = {}
    for slug, entry in _entries(path):
        if "dose" not in entry:
            continue
        d = entry["dose"]
        if not isinstance(d, dict) or not d or not all(
                isinstance(k, str) and k and isinstance(v, str) and v.strip() for k, v in d.items()):
            raise ValueError(f"ingredient-exclusions: {slug} needs {{name: amount}} under 'dose'")
        out[slug] = dict(d)
    return out


def held_slugs(path=None):
    """Every product this file names, for either reason. The enrichment rebuild keeps their
    current lists."""
    return {slug for slug, _ in _entries(path)}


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


def apply_doses(products, doses):
    """Set each named row's amount in `products` in place. Returns (set, not_found): lists of
    (slug, name). A name must match exactly one row; only that row's `dose` changes."""
    done, not_found = [], []
    for slug, rows in doses.items():
        p = products.get(slug)
        ings = (p.get("ingredients") or []) if isinstance(p, dict) else []
        for name, amount in rows.items():
            hits = [i for i in ings if isinstance(i, dict) and i.get("name") == name]
            if len(hits) != 1:
                not_found.append((slug, name))
                continue
            hits[0]["dose"] = amount
            done.append((slug, name))
    return done, not_found


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", str(name or "").casefold())


def load_watch(path=None):
    """{slug: [lower-case words]}: words no row of that product may contain once its
    removals are applied (review round 2, card 1833)."""
    out = {}
    for slug, entry in _entries(path):
        w = entry.get("watch")
        if w is None:
            continue
        if not isinstance(w, list) or not all(isinstance(x, str) and x.strip() for x in w):
            raise ValueError(f"ingredient-exclusions: {slug} needs a list of words under 'watch'")
        out[slug] = [x.casefold() for x in w]
    return out


def near_misses(products, exclusions, watch=None):
    """Rows still listed whose name differs from a ruled-out name only in case, spacing or
    punctuation, e.g. "Salvianolic Acid B (20%)" for "Salvianolic Acid B 20%". Exact-name
    removal cannot see them, so a rebuild that finds one must not write (review round 2,
    card 1833). Returns a list of (slug, row name)."""
    out = []
    for slug, names in exclusions.items():
        p = products.get(slug)
        keys = {_norm(n) for n in names}
        for i in (p.get("ingredients") or []) if isinstance(p, dict) else []:
            if isinstance(i, dict) and _norm(i.get("name")) in keys:
                out.append((slug, i.get("name")))
    # A watched word anywhere in a row: an abbreviation such as "Hesperidin Methyl Chalcone
    # (HMC)" normalises to nothing like the long name, but still names the ingredient.
    for slug, words in (watch or {}).items():
        p = products.get(slug)
        for i in (p.get("ingredients") or []) if isinstance(p, dict) else []:
            n = str(i.get("name") or "").casefold() if isinstance(i, dict) else ""
            if any(re.search(r"\b" + re.escape(w) + r"\b", n) for w in words) \
                    and (slug, i.get("name")) not in out:
                out.append((slug, i.get("name")))
    return out
