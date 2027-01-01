"""Which products stay on sale at a shelf count of 0 (card 1870, 2026-12-31).

Glen, card 1870, "approved with changes": "Infoceuticals are always buyable. If we are
back-ordered, we place an order so we can ship it out within a matter of days. Zinc Taste
test is orderable, as I can make it the same day. Waitlist SeaAmino Syntropy and Cinnamon
Blue". Where his words are silent, the card's approved baseline holds: a product that sold
in the last two months stays on sale, and the rest are refused at 0.

Every check reads the real catalog (data/products.json) with STOCK_COUNTS_ENABLED on and
a count of 0 set in a scratch database, so a catalog or rule change shows up here.
"""
import sqlite3

import pytest

import app
from dashboard import practitioner_portal as pp
from dashboard import stock_counts as SC

CATALOG = app._PRODUCTS.get("products") or {}
INFOCEUTICALS = sorted(s for s, p in CATALOG.items()
                       if "infoceutical" in str(p.get("name") or "").lower()
                       and not p.get("inactive"))
ON_SALE_AT_ZERO = ("zinc-taste-test", "zinc-taste-test-drops", "clear-lens-eye-drops")
REFUSED_AT_ZERO = ("bloodroot-cream", "holy-grail-ormus", "hydrolyzed-pea-protein-powder",
                   "myopia-eye-drops", "pterygium-eye-drops", "nir-brain-frequency-helmet")
WAITLIST_LINE = "Cinnamon Blue is not ready to order yet. Join the waiting list on its page."


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("STOCK_COUNTS_ENABLED", "1")
    path = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", path)
    monkeypatch.setattr(SC, "_send_one", lambda to, s, b: True)
    monkeypatch.setattr(SC, "_spawn", lambda fn: fn())
    monkeypatch.setattr(pp.pricing, "_load_catalog", lambda: CATALOG)
    SC._invalidate()
    yield
    SC._invalidate()


def _zero(*slugs):
    cx = sqlite3.connect(app.LOG_DB)
    try:
        for slug in slugs:
            SC.set_count(cx, slug, 0, who="test", reason="shelf count")
    finally:
        cx.close()
    SC._invalidate()


def _buyable(slug):
    p = CATALOG[slug]
    return (not SC.is_counted_out(slug, p) and pp.waitlist_block(slug, CATALOG) is None
            and pp.is_orderable(slug, CATALOG) and app._is_orderable(slug))


def test_the_catalog_still_holds_every_product_named():
    for slug in ON_SALE_AT_ZERO + REFUSED_AT_ZERO + ("cinnamon-blue", "seaamino-syntropy"):
        assert slug in CATALOG and not CATALOG[slug].get("inactive"), slug
    assert len(INFOCEUTICALS) == 83     # active catalog products with the word in the name


@pytest.mark.parametrize("slug", INFOCEUTICALS)
def test_an_infoceutical_at_zero_is_buyable_and_still_counted(slug):
    p = CATALOG[slug]
    assert SC.countable(p, slug)        # counted, so its low-stock alert keeps working
    _zero(slug)
    assert slug in SC.zero_slugs()
    assert _buyable(slug)


def test_infoceuticals_stay_on_the_stock_page():
    offered = {p["slug"] for p in SC.countable_products(CATALOG)}
    assert set(INFOCEUTICALS) <= offered


@pytest.mark.parametrize("slug", ON_SALE_AT_ZERO)
def test_zinc_taste_test_and_clear_lens_at_zero_are_buyable_and_counted(slug):
    assert SC.countable(CATALOG[slug], slug)
    _zero(slug)
    assert slug in SC.zero_slugs()
    assert _buyable(slug)


@pytest.mark.parametrize("slug", REFUSED_AT_ZERO)
def test_the_rest_are_refused_at_zero(slug):
    p = CATALOG[slug]
    assert _buyable(slug)               # on sale with bottles, or with no count
    _zero(slug)
    assert SC.is_counted_out(slug, p)
    assert not pp.is_orderable(slug, CATALOG) and not app._is_orderable(slug)
    assert pp.waitlist_refusal(pp.waitlist_block(slug, CATALOG)) == f"{p['name']} is out of stock."


def test_cinnamon_blue_is_waitlist_only_at_zero_and_with_no_count():
    assert CATALOG["cinnamon-blue"].get("waitlist_only") is True
    assert pp.waitlist_refusal(pp.waitlist_block("cinnamon-blue", CATALOG)) == WAITLIST_LINE
    assert not app._is_orderable("cinnamon-blue")
    _zero("cinnamon-blue")
    assert pp.waitlist_refusal(pp.waitlist_block("cinnamon-blue", CATALOG)) == WAITLIST_LINE
    assert not pp.is_orderable("cinnamon-blue", CATALOG)


def test_seaamino_syntropy_is_still_waitlist_only():
    assert CATALOG["seaamino-syntropy"].get("waitlist_only") is True
    assert not pp.is_orderable("seaamino-syntropy", CATALOG)


def test_a_flag_still_wins_over_the_infoceutical_rule(monkeypatch):
    """The name rule only ignores a count. A hand-set out_of_stock still refuses."""
    slug = INFOCEUTICALS[0]
    monkeypatch.setitem(CATALOG, slug, dict(CATALOG[slug], out_of_stock=True))
    assert not pp.is_orderable(slug, CATALOG)


def test_the_name_rule_reads_the_name_not_the_slug():
    assert SC.always_on_sale("anything", {"name": "Night Infoceutical"})
    assert SC.always_on_sale("anything", {"name": "NIGHT  INFOCEUTICAL"})
    assert not SC.always_on_sale("night-infoceutical", {"name": "Night"})
    assert not SC.always_on_sale("bloodroot-cream", CATALOG["bloodroot-cream"])


def test_cinnamon_blue_drops_twin_is_waitlist_only_too():
    # Same bottle as cinnamon-blue (production, 2026-12-31: FileMaker record 575). Before
    # this it had no count row, so it stayed on sale at $70 while cinnamon-blue was refused.
    p = CATALOG["cinnamon-blue-drops"]
    assert p.get("waitlist_only") is True
    assert not pp.is_orderable("cinnamon-blue-drops", CATALOG)
    assert not app._is_orderable("cinnamon-blue-drops")
