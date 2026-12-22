"""An open invoice keeps the price it was issued at, through an edit.

Glen, 2026-10-01, decision 3 of the whole-dollar plan: "Open invoices and quotes keep the
price they were issued at." Before this, editing an unpaid invoice re-priced every line
that had no typed price, so a $69.97 line issued before whole dollars came back at $70,
and a pre-rounding member line at $49.68 came back at $50. A rise of a dollar or more
is a real change (a membership removed, a quantity rule) and still applies.
"""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

from dashboard import rbac as _rbac

EMAIL = "buyer@x.com"
PRODUCT = {"slug": "thing", "name": "Thing", "price_cents": 7000}
# Points redeem on services only (Glen 2026-10-10), so the points tests bill a service.
SERVICE = {"slug": "evox-session", "name": "EVOX", "price_cents": 7000, "service": True}


def _app(tmp_path, monkeypatch, *, unit_cents=6997, qty=1, pay_status="unpaid", slug="thing"):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    db = str(tmp_path / "chat_log.db")
    from dashboard import orders as O
    with sqlite3.connect(db) as cx:
        O.init_orders_table(cx)
        O.upsert_order(cx, source="in-house", external_ref="INH-W1", status="proposed",
                       email=EMAIL, name="Buyer", channel="pickup",
                       items=[{"slug": slug, "name": "Thing", "qty": qty,
                               "unit_cents": unit_cents, "line_cents": unit_cents * qty}],
                       total_cents=unit_cents * qty)
        if pay_status == "paid":
            cx.execute("UPDATE orders SET pay_status='paid' WHERE id=1")
        cx.commit()
        # Rae approved these invoices (2026-12-21). They are raised after the rule's
        # cutoff, so the import-time grandfather does not stamp them.
        from dashboard import invoice_approval as _ia
        cx.row_factory = sqlite3.Row
        for _r in cx.execute("SELECT id FROM orders").fetchall():
            _ia.approve(cx, _r[0], by="rae", via="test")
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        import app as appmod
        importlib.reload(appmod)
    except Exception as e:
        pytest.skip(f"app not importable: {e}")
    appmod.app.config["TESTING"] = True
    monkeypatch.setattr(appmod, "_bos_actor", lambda: _rbac.Actor(role="owner", name="glen"))
    monkeypatch.setattr(appmod, "_get_product",
                        lambda s: dict(PRODUCT) if s == "thing" else
                        dict(SERVICE) if s == "evox-session" else None)
    monkeypatch.setattr(appmod, "_push_invoice_edit_to_qbo", lambda *a, **k: {"pushed": False})
    return appmod, appmod.app.test_client(), db


def _order(db):
    from dashboard import orders as O
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        return O.get_order(cx, 1)


def _edit(client, lines):
    r = client.post("/api/orders/1/edit", json={"lines": lines, "pickup": True})
    assert r.status_code == 200, r.get_json()
    return r


def test_an_unchanged_line_keeps_its_issued_price(tmp_path, monkeypatch):
    _, client, db = _app(tmp_path, monkeypatch, unit_cents=6997)
    _edit(client, [{"slug": "thing", "qty": 1}])
    o = _order(db)
    assert o["items"][0]["unit_cents"] == 6997
    assert o["total_cents"] == 6997


def test_a_changed_quantity_is_priced_fresh(tmp_path, monkeypatch):
    _, client, db = _app(tmp_path, monkeypatch, unit_cents=6997)
    _edit(client, [{"slug": "thing", "qty": 2}])
    assert _order(db)["items"][0]["unit_cents"] == 7000


def test_a_rise_of_a_dollar_or_more_still_applies(tmp_path, monkeypatch):
    """A member line at $50 whose membership is gone goes back to list."""
    _, client, db = _app(tmp_path, monkeypatch, unit_cents=5000)
    _edit(client, [{"slug": "thing", "qty": 1}])
    assert _order(db)["items"][0]["unit_cents"] == 7000


def test_a_typed_price_is_the_owners_and_wins(tmp_path, monkeypatch):
    _, client, db = _app(tmp_path, monkeypatch, unit_cents=6997)
    _edit(client, [{"slug": "thing", "qty": 1, "unit_cents": 6500}])
    assert _order(db)["items"][0]["unit_cents"] == 6500


def test_the_rule_itself():
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import app as appmod
    keep = appmod._keep_issued_unit
    assert keep(None, 7000) == 7000          # no issued price: re-price
    assert keep(6997, 7000) == 6997          # a sub-dollar rise: keep what was issued
    assert keep(4968, 5000) == 4968
    assert keep(6900, 7000) == 7000          # a full dollar is a real change
    assert keep(7000, 6000) == 6000          # a fall always applies


def test_a_typed_price_does_not_lend_its_issued_price_to_a_twin_line():
    """Two identical lines issued at $69.50 and $69.97. The first is retyped; the second
    must keep its own $69.97, not inherit the first one's $69.50 (round 2 review)."""
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import app as appmod
    order = {"pay_status": "unpaid", "items": [
        {"slug": "thing", "qty": 1, "unit_cents": 6950},
        {"slug": "thing", "qty": 1, "unit_cents": 6997}]}
    out = appmod._mark_issued_units(order, [
        {"slug": "thing", "qty": 1, "unit_cents": 6500},
        {"slug": "thing", "qty": 1}])
    assert "issued_unit_cents" not in out[0]
    assert out[1]["issued_unit_cents"] == 6997


def _appmod():
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import app as appmod
    return appmod


def test_a_paid_order_keeps_its_prices_too():
    """Editing a paid order's note or address must not lift its lines by cents and raise
    a false "collect the difference" warning (round 1 review)."""
    order = {"pay_status": "paid", "items": [{"slug": "thing", "qty": 1, "unit_cents": 6997}]}
    out = _appmod()._mark_issued_units(order, [{"slug": "thing", "qty": 1}])
    assert out[0]["issued_unit_cents"] == 6997


def test_a_cleared_typed_price_goes_back_to_list():
    """The owner typed $69.50 (stored as an override) and then cleared it: back to list."""
    order = {"pay_status": "unpaid", "items": [
        {"slug": "thing", "qty": 1, "unit_cents": 6950, "override": True}]}
    out = _appmod()._mark_issued_units(order, [{"slug": "thing", "qty": 1}])
    assert "issued_unit_cents" not in out[0]


def test_the_customers_own_edit_matches_a_caregiver_line():
    """client_invoice_lines.rebuild sends no billed_for; the stored line still matches."""
    order = {"pay_status": "unpaid", "items": [
        {"slug": "thing", "qty": 1, "unit_cents": 6997, "billed_for": "member@x.com"}]}
    out = _appmod()._mark_issued_units(order, [{"slug": "thing", "qty": 1}])
    assert out[0]["issued_unit_cents"] == 6997


def test_a_line_for_another_member_does_not_match():
    order = {"pay_status": "unpaid", "items": [
        {"slug": "thing", "qty": 1, "unit_cents": 6997, "billed_for": "a@x.com"}]}
    out = _appmod()._mark_issued_units(
        order, [{"slug": "thing", "qty": 1, "billed_for": "b@x.com"}])
    assert "issued_unit_cents" not in out[0]


def _credit(db, cents):
    from dashboard import points as P
    with sqlite3.connect(db) as cx:
        P.init_points_table(cx)
        P.credit(cx, EMAIL, value_cents=cents, reason="earn", order_ref="OLD-1")
        cx.commit()


def test_the_order_builder_redeems_points_in_whole_dollars(tmp_path, monkeypatch):
    appmod, _, db = _app(tmp_path, monkeypatch, unit_cents=7000)
    _credit(db, 1347)
    priced = appmod._price_inhouse_invoice(
        [{"slug": "evox-session", "qty": 1}], email=EMAIL, pickup=True, ship={},
        points_redeem_cents_in=1347)
    assert priced["points_redeemed_cents"] == 1300
    assert priced["total_cents"] == 7000 - 1300


def test_the_order_builder_redeems_no_points_on_a_product(tmp_path, monkeypatch):
    appmod, _, db = _app(tmp_path, monkeypatch, unit_cents=7000)
    _credit(db, 1347)
    priced = appmod._price_inhouse_invoice(
        [{"slug": "thing", "qty": 1}], email=EMAIL, pickup=True, ship={},
        points_redeem_cents_in=1347)
    assert priced["points_redeemed_cents"] == 0
    assert priced["total_cents"] == 7000


def test_the_customer_invoice_applies_points_in_whole_dollars(tmp_path, monkeypatch):
    appmod, client, db = _app(tmp_path, monkeypatch, unit_cents=7000, slug="evox-session")
    _credit(db, 1347)
    from dashboard import practitioner_portal as PP
    monkeypatch.setattr(PP, "_LOG_DB", Path(db))
    token = PP.create_order_invoice_token(1)
    r = client.post(f"/api/invoice/{token}/apply-points", json={"cents": 1347})
    assert r.status_code == 200, r.get_json()
    o = _order(db)
    assert o["points_redeemed_cents"] == 1300
    assert o["total_cents"] == 7000 - 1300


def test_the_customer_invoice_applies_no_points_to_a_product(tmp_path, monkeypatch):
    appmod, client, db = _app(tmp_path, monkeypatch, unit_cents=7000)
    _credit(db, 1347)
    from dashboard import practitioner_portal as PP
    monkeypatch.setattr(PP, "_LOG_DB", Path(db))
    token = PP.create_order_invoice_token(1)
    r = client.post(f"/api/invoice/{token}/apply-points", json={"cents": 1347})
    assert r.status_code == 200, r.get_json()
    o = _order(db)
    assert o["points_redeemed_cents"] == 0
    assert o["total_cents"] == 7000
