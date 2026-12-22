"""An order's adjustment survives every path that does not mean to change it.

Money-6a, 2026-12-04: applying points to an invoice wiped the order's adjustment,
because it called upsert_order without one and upsert_order writes 0. Four owner paths
also repriced with no adjustment (member access, caregiver billing, the Biofield
re-raise, plan changes), which dropped the credit from the total too. Order 198
carries a -$613.00 adjustment on Glen's ruling.
"""
import sqlite3

from dashboard import orders as O
from tests.test_points_services_only import _app, _apply, _order


def _set_adjustment(db, oid, cents):
    """A credit as Glen sets it: the column and the total move together."""
    with sqlite3.connect(db) as cx:
        cx.execute("UPDATE orders SET adjustment_cents=?, total_cents=total_cents+? WHERE id=?",
                   (cents, cents, oid))


def test_applying_points_keeps_the_adjustment(tmp_path, monkeypatch):
    appmod, client, db = _app(tmp_path, monkeypatch,
                              orders=[("INH-1", "evox-session", 0, "unpaid")])
    _set_adjustment(db, 1, -1000)
    # Glen's credit changed the invoice, so Rae approves it again (2026-12-21).
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        from dashboard import invoice_approval as _ia
        _ia.approve(cx, 1, by="rae", via="test")
    before = _order(db, 1)["total_cents"]
    assert _apply(appmod, client, db, 1, 2000).status_code == 200
    o = _order(db, 1)
    assert o["points_redeemed_cents"] == 2000 and o["adjustment_cents"] == -1000
    assert o["total_cents"] == before - 2000
    assert _apply(appmod, client, db, 1, 2000).status_code == 200     # a repeat changes nothing
    o2 = _order(db, 1)
    assert (o2["total_cents"], o2["adjustment_cents"]) == (before - 2000, -1000)


def _reprice(appmod, db, **kw):
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        order = O.get_order(cx, 1)
        lines = [{"slug": i["slug"], "qty": i["qty"]} for i in order["items"]]
        priced, _ = appmod._reprice_and_persist_invoice(cx, order, lines, pickup=True, **kw)
        cx.commit()
    return priced


def test_a_reprice_without_an_adjustment_keeps_it_in_the_total(tmp_path, monkeypatch):
    appmod, client, db = _app(tmp_path, monkeypatch,
                              orders=[("INH-1", "evox-session", 0, "unpaid")])
    base = _reprice(appmod, db)["total_cents"]
    _set_adjustment(db, 1, -1000)
    priced = _reprice(appmod, db)
    assert priced["adjustment_cents"] == -1000
    assert priced["total_cents"] == base - 1000
    o = _order(db, 1)
    assert (o["adjustment_cents"], o["total_cents"]) == (-1000, base - 1000)


def test_a_reprice_given_zero_clears_it(tmp_path, monkeypatch):
    appmod, client, db = _app(tmp_path, monkeypatch,
                              orders=[("INH-1", "evox-session", 0, "unpaid")])
    base = _reprice(appmod, db)["total_cents"]          # before any credit
    _set_adjustment(db, 1, -1000)
    assert _reprice(appmod, db, adjustment_cents_in=0)["total_cents"] == base
    o = _order(db, 1)
    assert (o["adjustment_cents"], o["total_cents"]) == (0, base)


def test_the_order_form_always_sends_the_adjustment():
    """The server now keeps an absent adjustment, so a cleared field must send 0."""
    import pathlib
    html = (pathlib.Path(__file__).resolve().parent.parent / "static" / "order-new.html").read_text()
    assert 'if (aRaw!=="") body.adjustment_cents' not in html
    assert html.count('body.adjustment_cents = aRaw!=="" ? Math.round(parseFloat(aRaw)*100) : 0;') == 2


def test_applying_points_keeps_a_pickup_order_pickup(tmp_path, monkeypatch):
    """Review round 1: the route wrote channel="retail", so a later reprice could add
    shipping to a pickup invoice. The fixture's orders are channel "pickup"."""
    appmod, client, db = _app(tmp_path, monkeypatch,
                              orders=[("INH-1", "evox-session", 0, "unpaid")])
    assert _order(db, 1)["channel"] == "pickup"
    assert _apply(appmod, client, db, 1, 2000).status_code == 200
    assert _order(db, 1)["channel"] == "pickup"
