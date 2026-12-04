"""Pure logic for the product-page related-products section. No I/O here so it is
unit-testable without importing app.py (which needs pinecone)."""

import re as _re
from urllib.parse import urlsplit as _urlsplit

DO_NOT_RECOMMEND = frozenset({
    "electrolyte-mineral-manna",
    "fungifuge",
    # AllerFree is sold but never recommended (Glen). The phantom listing is retired to
    # the drops; both slugs stay here because manual picks bypass the inactive guard.
    "aller-free-aid",
    "allerfree-homeoenergetic-drops",
    # Food Tolerance: available, not promoted; Immune Modulation instead (Glen 2026-10-03).
    "food-tolerance",
    "food-tolerance-homeoenergetic-drops",
    # Holy Grail ORMUS: already an ingredient in Terrain Restore, so never recommended
    # on its own (Glen 2026-12-04). It stays on sale. The retired drops listing too.
    "holy-grail-ormus",
    "holy-grail-full-spectrum-drops",
})


def guardrail_ok(slug, base_slug, products):
    """Auto-list gate: real, sellable, not the product itself, not blocked."""
    if not slug or slug == base_slug:
        return False
    p = products.get(slug)
    if p is None or p.get("inactive"):
        return False
    if slug in DO_NOT_RECOMMEND:
        return False
    return True


def _entry_slug(entry):
    """A manual pick is either a bare slug string or {"slug","reason"}."""
    return entry.get("slug") if isinstance(entry, dict) else entry


def _entry_reason(entry):
    return (entry.get("reason") or "").strip() if isinstance(entry, dict) else ""


def resolve_related(base_slug, *, manual, harvested, semantic, products, cap=12, exclude=()):
    """Merge the three sources into {featured, more, reasons}. Manual picks bypass
    the guardrail (Glen's explicit choice) and lead; auto = harvested then semantic,
    guardrail-filtered, deduped, capped at `cap`. `reasons` maps slug -> Glen's
    optional explanation, only for manual picks that carry one.

    `exclude` lists slugs this page never shows, a hand pick included (the base record's
    `related_exclude`; Dental Powder, Glen 2026-11-29)."""
    seen = {s for s in (exclude or ()) if isinstance(s, str)}
    featured_manual = []
    reasons = {}
    for entry in manual:
        s = _entry_slug(entry)
        # A hand pick still obeys the never-recommend list (Glen's standing rule: listed
        # and sold, never volunteered; production found none of it enforced here).
        if s and s != base_slug and s not in seen and s in products and s not in DO_NOT_RECOMMEND:
            seen.add(s)
            featured_manual.append(s)
            r = _entry_reason(entry)
            if r:
                reasons[s] = r

    auto = []
    for s in list(harvested) + list(semantic):
        if s in seen or not guardrail_ok(s, base_slug, products):
            continue
        seen.add(s)
        auto.append(s)
        if len(auto) >= cap:
            break

    if not featured_manual and not auto:
        return {"featured": [], "more": [], "reasons": {}}
    # Glen, 2026-09-15: "feature my picks only". When a page has manual picks, only they
    # are featured and every automatic suggestion goes to "more". A page with no picks
    # still features its top automatic suggestion.
    if featured_manual:
        featured, more = featured_manual, auto
    else:
        featured, more = auto[:1], auto[1:]
    return {"featured": featured, "more": more, "reasons": reasons}


_URL_TAIL = _re.compile(r"/(?:remedies/[^/]+|resources)/\d+-([a-z0-9-]+)/?$", _re.I)


def map_storefront_slug(url, catalog_slugs, aliases):
    """remedymatch storefront URL -> catalog slug, or None if unresolvable.
    Only maps URLs on the remedymatch.com host; query strings/fragments are ignored."""
    if not url:
        return None
    parts = _urlsplit(url.strip())
    if "remedymatch.com" not in (parts.netloc or "").lower():
        return None
    m = _URL_TAIL.search(parts.path or "")
    if not m:
        return None
    sf = m.group(1).lower()
    if sf in aliases:
        return aliases[sf]
    if sf in catalog_slugs:
        return sf
    return None
