"""The "Synergists" section of /begin/product/<slug> (Glen, 1 December 2026).

Reads data/synergists.json, built by scripts/build_synergists.py from ingredients.db.
Pure logic plus one file read. A missing or unreadable file shows no section.
"""
import json
import os

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "synergists.json")
_cache = {"mtime": None, "data": None}

TITLE = "Synergists"
# Functional formulations only; scripts/build_synergists.py keeps the same set.
FORMULATION_BOTTLES = {"30 Caps", "30 g"}
# One sentence per paragraph (Glen's rule for web pages).
INTRO = ["These single ingredients support the same pathways as this formula.",
         "Each works at a daily amount larger than a formula capsule can hold.",
         "The amounts are those used in published studies."]


def _load(path=None):
    path = path or _PATH
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    if _cache["mtime"] != (path, mtime):
        try:
            with open(path, encoding="utf-8") as f:
                _cache["data"] = json.load(f)
        except (OSError, ValueError):
            _cache["data"] = None
        _cache["mtime"] = (path, mtime)
    return _cache["data"]


def section_for(slug, path=None, orderable=None):
    """The section dict for this product, or None when it has no synergists.

    `orderable(slug)` is checked at request time for every link to our own product, so a
    powder taken off sale after the last build loses its link at once (review round 2)."""
    data = _load(path)
    if not data:
        return None
    ids = (data.get("products") or {}).get(slug) or []
    ings = data.get("ingredients") or {}
    items = []
    for i in ids:
        if i not in ings:
            continue
        it = dict(ings[i])
        links = []
        for l in it.get("links") or []:
            if l.get("kind") == "ours":
                own = (l.get("url") or "").rsplit("/", 1)[-1]
                if orderable is None or not orderable(own):
                    continue
            links.append(l)
        it["links"] = links
        items.append(it)
    if not items:
        return None
    has_amazon = any(l.get("kind") == "amazon" for it in items for l in it.get("links", []))
    return {"id": "synergists", "title": TITLE, "default_open": False,
            "body": {"intro": list(INTRO), "items": items,
                     "disclosure": data.get("disclosure", "") if has_amazon else ""}}
