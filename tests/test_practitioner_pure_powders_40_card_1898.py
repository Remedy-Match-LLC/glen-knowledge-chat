"""Card 1898 (Glen, 2027-01-01): "Practitioner price can stay at $40 for pure powders."
Retail for his Pure Powder list moved to $50 (card 1887). A practitioner's unit price for a
listed powder never exceeds $40; other products keep the never-above-retail cap only."""
import pytest

from dashboard import wholesale_pricing as wp
from dashboard.pure_powders import PURE_POWDER_SLUGS

POWDER = "nacetyl-cysteine"
OTHER = "some-formula"
CAT = {POWDER: {"name": "N-Acetyl Cysteine", "price_cents": 5000, "bottle_type": "30 g"},
       OTHER: {"name": "A Formula", "price_cents": 5000, "bottle_type": "30 g"}}


@pytest.fixture(autouse=True)
def _fixed_box(monkeypatch):
    monkeypatch.setattr(wp, "_resolve_B", lambda items, db_path=None, catalog=None: (20, []))


def _unit(slug, qty, modules=0):
    q = wp.order_quote([{"slug": slug, "qty": qty}], {"modules_completed": modules}, catalog=CAT)
    return q["lines"][0]["unit_price_cents"]


def test_the_powder_is_on_the_list():
    assert POWDER in PURE_POWDER_SLUGS and OTHER not in PURE_POWDER_SLUGS


@pytest.mark.parametrize("qty", [1, 2, 3, 10, 20, 40])
def test_a_listed_powder_never_costs_a_practitioner_more_than_40(qty):
    assert _unit(POWDER, qty) <= 4000
    assert _unit(POWDER, qty) <= _unit(OTHER, qty)


def test_one_to_three_is_exactly_40_not_the_50_retail():
    assert [_unit(POWDER, q) for q in (1, 2, 3)] == [4000, 4000, 4000]
    assert _unit(OTHER, 1) == 5000          # a non-powder at $50 retail is unchanged


def test_volume_and_modules_can_still_go_lower():
    deep = _unit(POWDER, 40, modules=12)
    assert deep == _unit(OTHER, 40, modules=12) and deep <= 4000


def test_a_product_discount_cannot_lift_a_powder_above_40():
    cat = dict(CAT)
    cat[POWDER] = dict(CAT[POWDER], wholesale_discount_pct=10)   # $50 less 10% = $45
    q = wp.order_quote([{"slug": POWDER, "qty": 1}], {"modules_completed": 0}, catalog=cat)
    assert q["lines"][0]["unit_price_cents"] == 4000
