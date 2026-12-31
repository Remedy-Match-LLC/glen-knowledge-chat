"""Ingredient resolver for the ingredient page. Maps a URL slug to an ingredient
name + its FMP record, the formulations that use it, and its research studies."""
import json
import re
from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_FMP = _ROOT / "data" / "fmp-ingredient-content.json"
_PRODUCTS = _ROOT / "data" / "products.json"
_GROUPS = _ROOT / "data" / "ingredient_formulations.json"
_ALIASES = _ROOT / "data" / "ingredient-slug-aliases.json"


def slugify(name):
    s = (name or "").lower().strip()
    s = re.sub(r"[^a-z0-9]+", "-", s)
    s = re.sub(r"-{2,}", "-", s)
    return s.strip("-")[:40]


@lru_cache(maxsize=1)
def _fmp_records():
    """Return the ingredients sub-dict from fmp-ingredient-content.json.
    The file has top-level keys _source and ingredients; we want the latter."""
    try:
        raw = json.loads(_FMP.read_text())
        if isinstance(raw, dict):
            return raw.get("ingredients", {}) or {}
        return {}
    except Exception:
        return {}


@lru_cache(maxsize=1)
def _name_index():
    """{slug: canonical_name} over all known ingredient names (FMP + products)."""
    idx = {}
    for rec in _fmp_records().values():
        if not isinstance(rec, dict):
            continue
        nm = (rec.get("name") or "").strip().replace("\n", " ")
        if nm:
            idx.setdefault(slugify(nm), nm)
    try:
        prods = json.loads(_PRODUCTS.read_text()).get("products", {})
    except Exception:
        prods = {}
    for p in prods.values():
        for ing in (p.get("ingredients") or []):
            nm = (ing.get("name") if isinstance(ing, dict) else ing) or ""
            nm = nm.strip()
            # A renamed label line keeps its old page (Fibrolysis Factors, 2026-10-10).
            # It is indexed under that page only, named as before, so the new label text
            # does not open a second page for the same ingredient (review round 2).
            if isinstance(ing, dict) and ing.get("page_slug"):
                idx.setdefault(ing["page_slug"], (ing.get("page_name") or nm).strip())
            elif nm:
                idx.setdefault(slugify(nm), nm)
    return idx


def _fmp_for(name):
    try:
        from dashboard import ingredient_content
        return ingredient_content.get(name) or {}
    except Exception:
        return {}


def resolve(slug):
    name = _name_index().get(slug)
    if not name:
        return None
    # The record is found by its stored name; the reader sees it without its bracketed
    # database notes (Glen, 2026-12-28).
    from dashboard.bracket_notes import strip_bracket_notes
    return {"slug": slug, "name": strip_bracket_notes(name), "fmp": _fmp_for(name)}


_ALIAS_CACHE = {}


def _slug_aliases():
    """{old slug: new slug}. Only a good read is cached, so one failed read never
    turns the aliases off until a restart (review round 2)."""
    if "v" in _ALIAS_CACHE:
        return _ALIAS_CACHE["v"]
    try:
        raw = json.loads(_ALIASES.read_text()).get("aliases") or {}
        out = {str(k): str(v) for k, v in raw.items() if k and v}
    except Exception:
        return {}
    _ALIAS_CACHE["v"] = out
    return out


def moved_to(slug):
    """The address an old ingredient page moved to, or None.

    Only for a slug that no longer resolves on its own, so an alias never hides a live
    page, and only to a slug that does resolve. Follows at most three hops (2026-11-10:
    the phosphatides pages moved from 50% to 30%)."""
    if not slug or resolve(slug):
        return None
    aliases, seen, cur = _slug_aliases(), {slug}, slug
    for _ in range(3):
        cur = aliases.get(cur)
        if not cur or cur in seen:
            return None
        if resolve(cur):
            return cur
        seen.add(cur)
    return None


_GROUPS_CACHE = None


def _groups_by_page():
    """{page slug: group} from ingredient_formulations.json, built from the formula data.
    Cached only after a good read, so one failed read is retried rather than kept."""
    global _GROUPS_CACHE
    if _GROUPS_CACHE is None:
        try:
            groups = json.loads(_GROUPS.read_text()).get("groups", {}) or {}
        except Exception as e:
            import logging
            logging.getLogger(__name__).warning("ingredient_formulations.json unreadable: %s", e)
            return {}
        _GROUPS_CACHE = {pg: g for g in groups.values() for pg in (g.get("pages") or [])}
    return _GROUPS_CACHE


def formulations_with(name, slug=None):
    """Products to link from an ingredient page. An ingredient Glen asked to link by formula
    data (ingredient_formulations.json) lists every live product whose formula contains it,
    in the file's order. Any other ingredient keeps the exact-name match.

    `slug` is the page's own address. The page shows a name cleaned of bracketed notes,
    whose slug differs from the stored name's ("cancer bush,[2]"), so the page matches on
    its address (review round 3, 2026-12-30)."""
    target = slug or slugify(name)
    out = []
    try:
        prods = json.loads(_PRODUCTS.read_text()).get("products", {})
    except Exception:
        return out
    group = _groups_by_page().get(target)
    if group:
        for item in group.get("products") or []:
            p = prods.get(item.get("slug"))
            if not p or p.get("inactive"):
                continue
            row = {"slug": item["slug"], "name": p.get("name", item["slug"])}
            if item.get("note"):
                row["note"] = item["note"]
            out.append(row)
        return out
    for pslug, p in prods.items():
        for ing in (p.get("ingredients") or []):
            nm = (ing.get("name") if isinstance(ing, dict) else ing) or ""
            if slugify(nm) == target or (isinstance(ing, dict)
                                         and ing.get("page_slug") == target):
                out.append({"slug": pslug, "name": p.get("name", pslug)})
                break
    return out


def research_studies(name, k=12):
    try:
        from dashboard import product_content
        return product_content._research_sources(name, k=k) or []
    except Exception:
        return []
