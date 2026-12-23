# tests/test_member_twelve_curve_store.py  (app-importing -> fake-env)
"""Card #1467: the store's MEMBER curve per $70 formula bottle reaches the $50 floor at
twelve bottles, the same curve Rae's invoices already run.

4 bottles $65, 6 bottles $61, 9 bottles $56, 12 bottles $50, $50 from there on.

Every price here comes from the store's own pricer, app._price_cart, which calls
dashboard.pricing.compute with the live settings. A member's cart of DIFFERENT formulas
is the case the member curve decides: one bottle of each gives the same-SKU discount
nothing to do, so only the order-total (program_total) curve can move the price.
"""
import importlib
import sys
from pathlib import Path

import pytest

repo = Path(__file__).resolve().parent.parent
if str(repo) not in sys.path:
    sys.path.insert(0, str(repo))

SHIP = {"country": "US", "zip": "01950", "state": "MA", "city": "X", "street": "1 A St"}
N_FORMULAS = 15


def _formula(i):
    return {"slug": f"ff{i}", "name": f"Formula {i}", "price_cents": 7000,
            "bottle_type": "30 Caps", "qty_pricing": True, "qbo_item_id": "27"}


CATALOG = {f"ff{i}": _formula(i) for i in range(1, N_FORMULAS + 1)}


@pytest.fixture
def a(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    try:
        import app as appmod
        importlib.reload(appmod)
    except Exception as e:
        pytest.skip(f"app not importable: {e}")
    monkeypatch.setattr(appmod, "_get_product", lambda s: CATALOG.get(s))
    monkeypatch.setattr(appmod, "_is_paid_member", lambda e: False)
    monkeypatch.setattr(appmod, "REPERTOIRE_ENABLED", False, raising=False)
    # No saved pricing-settings.json in tmp DATA_DIR: the store runs the code defaults.
    assert appmod._pricing_settings() == {}
    return appmod


def _mixed_unit_prices(a, n, **kw):
    """Per-bottle prices for one bottle each of n different $70 formulas."""
    cart = [{"slug": f"ff{i}", "qty": 1} for i in range(1, n + 1)]
    pc = a._price_cart(cart, ship=SHIP, **kw)
    return {ln["line_total_cents"] // ln["qty"] for ln in pc["priced"]["lines"]}


def _same_unit_price(a, n, **kw):
    """Per-bottle price for n bottles of one $70 formula."""
    pc = a._price_cart([{"slug": "ff1", "qty": n}], ship=SHIP, **kw)
    (ln,) = pc["priced"]["lines"]
    return ln["line_total_cents"] // ln["qty"]


APPROVED_MEMBER = {1: 7000, 4: 6500, 6: 6100, 9: 5600, 12: 5000, 15: 5000}


@pytest.mark.parametrize("n,cents", sorted(APPROVED_MEMBER.items()))
def test_member_mixed_cart_runs_the_approved_curve(a, n, cents):
    assert _mixed_unit_prices(a, n, program_member=True) == {cents}


@pytest.mark.parametrize("n,cents", sorted(APPROVED_MEMBER.items()))
def test_member_same_formula_runs_the_approved_curve(a, n, cents):
    assert _same_unit_price(a, n, program_member=True) == cents


def test_member_curve_matches_rae_invoice_curve(a):
    """The store's member curve now equals the in-house invoice pricer's, bottle for bottle."""
    from dashboard import pricing as _pricing
    settings = _pricing.load_settings(a._pricing_settings())
    p = CATALOG["ff1"]
    for n in range(1, 16):
        inv = a._inhouse_ff_unit_cents(p, n, settings, program_member=True, line_qty=1)
        assert _mixed_unit_prices(a, n, program_member=True) == {inv}, n


# ---- unchanged by card #1467 ------------------------------------------------------------

# Non-member, n bottles of one formula: the same-SKU curve, floor at twelve (unchanged).
NON_MEMBER_SAME = {1: 7000, 2: 6900, 3: 6700, 4: 6500, 5: 6300, 6: 6100, 7: 5900,
                   8: 5800, 9: 5600, 10: 5400, 11: 5200, 12: 5000, 15: 5000}


@pytest.mark.parametrize("n,cents", sorted(NON_MEMBER_SAME.items()))
def test_non_member_same_formula_unchanged(a, n, cents):
    assert _same_unit_price(a, n, program_member=False) == cents


@pytest.mark.parametrize("n", [1, 4, 6, 9, 12, 15])
def test_non_member_mixed_cart_gets_no_order_total_discount(a, n):
    assert _mixed_unit_prices(a, n, program_member=False) == {7000}


@pytest.mark.parametrize("order_count,pct,cents", [(0, 3, 6800), (11, 25, 5300)])
def test_autoship_single_bottle_keeps_its_ladder_price(a, order_count, pct, cents):
    """An autoship line's own ladder rate decides a one-bottle charge, member or not."""
    from dashboard import subscriptions as _subs
    assert _subs.tier_for(order_count) == pct
    for member in (False, True):
        pc = a._price_cart([{"slug": "ff1", "qty": 1}], ship=SHIP,
                           subscriber_order_count=order_count, subscriber_active=True,
                           program_member=member)
        assert pc["priced"]["lines"][0]["line_total_cents"] == cents


def test_saved_special_keeps_its_price(a, monkeypatch):
    """A client's saved per-SKU special is applied by the portal pricer and only ever
    lowers the automatic price; it is not touched by the curve change."""
    assert a._special_lowers_only(5500, 6500) == 5500
    assert a._special_lowers_only(4500, 5000) == 4500


def test_previously_bought_flat_rate_unchanged(a):
    """A paid member's repertoire (previously bought) formula keeps its flat 29% rate,
    $50 on a $70 bottle, from a single bottle."""
    from dashboard import pricing as _pricing
    settings = _pricing.load_settings(a._pricing_settings())
    assert settings["repertoire_reorder_pct"] == 0.29
    item = a._engine_item(CATALOG["ff1"], 1)
    out = _pricing.compute([item], settings=settings, program_member=True,
                           repertoire_slugs={"ff1"})
    assert out["lines"][0]["list_cents"] - out["lines"][0]["discount_cents"] == 5000


def test_print_store_table(a, capsys):
    """Not an assertion: prints the store's per-bottle table for the PR (-s)."""
    rows = []
    for n in range(1, 13):
        rows.append((n, _same_unit_price(a, n, program_member=False),
                     _mixed_unit_prices(a, n, program_member=False),
                     _same_unit_price(a, n, program_member=True),
                     _mixed_unit_prices(a, n, program_member=True)))
    auto = {}
    for oc in (0, 11):
        auto[oc] = [_mixed_unit_prices(a, n, program_member=True, subscriber_order_count=oc,
                                       subscriber_active=True) for n in range(1, 13)]
    with capsys.disabled():
        print("\nn | non-member same | non-member mixed | member same | member mixed"
              " | member autoship mixed (1st charge) | (12th charge)")
        for (n, ns, nm, ms, mm), a0, a11 in zip(rows, auto[0], auto[11]):
            print(n, ns // 100, sorted(x // 100 for x in nm), ms // 100,
                  sorted(x // 100 for x in mm), sorted(x // 100 for x in a0),
                  sorted(x // 100 for x in a11))
