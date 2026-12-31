"""The amygdalin cart notice (card 1728, Glen approved 2026-12-29T03:15:04Z).

Shown, as plain text near the cart lines, when a cart holds two or more distinct
amygdalin products and one dose of each adds up to more than the threshold. The
wording is Glen's. Card 1871 (approved 2026-12-31T23:11:29Z) replaced the card 1728 text.
The approved page is YouCloned/Reports/what-each-page-will-say-about-the-limit-2026-12-31.md,
copied byte for byte to tests/fixtures/amygdalin-caution-card-1871-2026-12-31.md. That page shows the
two slots as "these" and "so-many" and says the names and total are filled from the cart.

Every amount, the threshold and every exclusion live in data/amygdalin_per_dose.json.
Lifting an exclusion is a data-only change; this module has no product names in it.

The functions here take slugs ALREADY resolved to their live twin, with display names,
so they stay pure. app.py resolves retired slugs through _get_product, as the cart does.
The notice is display only: it never blocks checkout and never touches a price.
"""
import json
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
from pathlib import Path

TEMPLATE = ("Together, {names} give about {total} mg of amygdalin a day, at one dose of "
            "each. The European Food Safety Authority sets a one-day cyanide limit of 20 "
            "micrograms per kilogram of body weight. That is about 23 mg of amygdalin for a "
            "70 kg adult, and less for a lighter one. One day's doses add up to more than "
            "that. That limit covers one day only. The same authority found the evidence too "
            "limited to set a limit for daily use, so there is none to compare against. "
            "Please read each product's caution.")

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "amygdalin_per_dose.json"


def load_config(path=DATA_PATH):
    """The data file, parsed. A fresh dict each call, so a caller may edit its copy."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


@lru_cache(maxsize=1)
def _cached_config():
    return load_config()


def config():
    """The live config, read once per process. Callers must not mutate it."""
    return _cached_config()


def join_names(names):
    """"A", "A and B", "A, B and C". No Oxford comma."""
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def round_half_up(value):
    """A whole number, halves rounded up (2.5 -> 3), never banker's rounding."""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def notice(lines, cfg=None):
    """The notice text for a cart, or "".

    `lines`: (live_slug, display_name) pairs in cart order. Repeats of a slug (a second
    bottle, a second packaging line) count once. Non-amygdalin slugs are ignored.
    Names appear in cart order, by each product's first line."""
    cfg = cfg if cfg is not None else config()
    per_dose = cfg.get("per_dose_mg") or {}
    seen, picked = set(), []
    for slug, name in lines or []:
        if slug in seen:
            continue
        seen.add(slug)
        if slug in per_dose:
            picked.append((slug, name or slug))
    if len(picked) < 2:
        return ""
    slugs = {s for s, _ in picked}
    if slugs & set(cfg.get("exclude_products") or []):
        return ""
    for group in cfg.get("exclude_sets") or []:
        if group and set(group) <= slugs:
            return ""
    total = sum(Decimal(str((per_dose[s] or {}).get("mg") or 0)) for s, _ in picked)
    if not total > Decimal(str(cfg.get("threshold_mg"))):
        return ""
    return TEMPLATE.format(names=join_names(n for _, n in picked),
                           total=round_half_up(total))
