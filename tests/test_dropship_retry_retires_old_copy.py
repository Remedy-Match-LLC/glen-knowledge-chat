"""A drop-ship card retry retires the older unpaid copy (Glen, 2026-12-14).

A practitioner's card retries left seven unpaid copies of one parcel beside the paid
order, and each showed its three lines as back orders. A new card checkout, and the
paid return, now cancel the older unpaid card copy to the same recipient, expire its
Stripe session first, and link it to the newer order. A copy with fulfillment rows or a
ledger payment, or whose Stripe expiry fails, is left open.
"""
import sqlite3

import pytest

import app
from dashboard import orders as O
from dashboard import order_payments as OP
from dashboard import stripe_pay

PID = "pid-test"
ADDR = {"name": "Pat Patient", "state": "CA", "country": "US",
        "street": "1 Main St", "city": "Los Angeles", "zip": "90001"}


@pytest.fixture
def env(monkeypatch, tmp_path):
    app.app.config["TESTING"] = True
    db = str(tmp_path / "log.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    cx = sqlite3.connect(db)
    O.init_orders_table(cx)
    O.init_fulfillments_table(cx)
    OP.ensure_table(cx)
    cx.commit()
    cx.close()

    expired = []
    state = {"fail_expire": False, "n": 0, "paid_refs": set()}

    def fake_expire(ref, **k):
        if state["fail_expire"]:
            raise RuntimeError("stripe down")
        expired.append(ref)
        return 1
    monkeypatch.setattr(stripe_pay, "expire_open_sessions_for_invoice", fake_expire)
    monkeypatch.setattr(stripe_pay, "paid_session_exists_for_invoice",
                        lambda ref, **k: ref in state["paid_refs"])
    monkeypatch.setattr(app._pp, "cart_clear_if_matches", lambda *a, **k: None,
                        raising=False)
    monkeypatch.setattr(app, "_STRIPE_ACTIVE", True)
    monkeypatch.setattr(app, "_practitioner_session_pid", lambda: PID)
    monkeypatch.setattr(app._pp, "portal_data", lambda pid: {
        "cart": [{"slug": "muscle-mass", "qty": 1}], "modules_completed": 0,
        "email": "dr@x.com", "name": "Dr Test", "wholesale_unlocked": True})
    monkeypatch.setattr(app._pp, "cart_clear", lambda pid: None)
    monkeypatch.setattr(app, "_price_cart", lambda items, ship=None: {"shipping_cents": 0})
    monkeypatch.setattr(app, "_stripe_checkout_url_for_order", lambda *a, **k: "https://pay")

    state["lines"] = [{"slug": "muscle-mass", "qty": 1, "unit_cents": 14300}]

    def fake_build(items, prac, patient_ship=None, method="card", shipping_cents=0):
        state["n"] += 1
        return {"ok": True, "invoice_id": f"ref{state['n']:029d}", "total": 143.0,
                "lines": [dict(x) for x in state["lines"]],
                "get_cents": 0, "shipping_cents": 0}
    monkeypatch.setattr(app._dropship, "build_dropship_order", fake_build)
    return {"db": db, "expired": expired, "state": state}


def _checkout(method="card", addr=ADDR):
    r = app.app.test_client().post("/api/practitioner/dropship/checkout",
                                   json={"method": method, "patient_address": dict(addr)})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()["invoice_id"]


def _order(db, ref):
    cx = sqlite3.connect(db)
    cx.row_factory = sqlite3.Row
    try:
        row = O.find_order_by_external_ref(cx, ref)
        return dict(row) if row else None
    finally:
        cx.close()


def test_two_card_checkouts_leave_one_open_order(env):
    a = _checkout()
    b = _checkout()
    old, new = _order(env["db"], a), _order(env["db"], b)
    assert old["status"] == "cancelled"
    assert old["superseded_by_order_id"] == new["id"]
    assert new["status"] != "cancelled" and new["superseded_by_order_id"] is None
    assert env["expired"] == [a]


def _pay_and_return(env, ref):
    cx = sqlite3.connect(env["db"])
    O.set_order_payment(cx, _order(env["db"], ref)["id"], method="card", amount_cents=14300)
    cx.close()
    sess = {"payment_status": "paid", "amount_total": 14300,
            "metadata": {"invoice_id": ref, "kind": "dropship", "practitioner_id": PID}}
    import pytest as _pt
    mp = _pt.MonkeyPatch()
    mp.setattr(stripe_pay, "get_session", lambda sid: sess)
    try:
        r = app.app.test_client().get("/practitioner/checkout-return?session_id=cs_test")
    finally:
        mp.undo()
    assert r.status_code in (301, 302, 303)


def _open_unpaid(env):
    cx = sqlite3.connect(env["db"])
    try:
        return cx.execute(
            "SELECT COUNT(*) FROM orders WHERE source='dropship' AND status<>'cancelled' "
            "AND COALESCE(pay_status,'unpaid')<>'paid'").fetchone()[0]
    finally:
        cx.close()


def test_paid_return_retires_an_older_copy_checkout_had_to_leave(env):
    a = _checkout()
    env["state"]["fail_expire"] = True
    c = _checkout()                       # A stays open: its expiry failed
    assert _order(env["db"], a)["status"] != "cancelled"
    env["state"]["fail_expire"] = False
    _pay_and_return(env, c)
    assert _order(env["db"], a)["status"] == "cancelled"
    assert _open_unpaid(env) == 0


def test_paying_an_older_copy_retires_a_newer_identical_one(env):
    a = _checkout()
    env["state"]["fail_expire"] = True
    b = _checkout()                       # A left open, B newer and identical
    env["state"]["fail_expire"] = False
    _pay_and_return(env, a)
    assert _order(env["db"], b)["status"] == "cancelled"
    assert _order(env["db"], b)["superseded_by_order_id"] == _order(env["db"], a)["id"]
    assert _open_unpaid(env) == 0


def test_paying_an_older_copy_leaves_a_newer_different_order(env):
    a = _checkout()
    env["state"]["fail_expire"] = True
    env["state"]["lines"] = [{"slug": "terrain-restore", "qty": 2, "unit_cents": 5000}]
    b = _checkout()
    env["state"]["fail_expire"] = False
    _pay_and_return(env, a)
    assert _order(env["db"], b)["status"] != "cancelled"


def test_a_copy_whose_stripe_session_completed_is_left_open(env):
    a = _checkout()
    env["state"]["paid_refs"].add(a)
    _checkout()
    old = _order(env["db"], a)
    assert old["status"] != "cancelled" and old["superseded_by_order_id"] is None


def test_a_checkout_retired_by_a_parallel_one_closes_its_own_link(env, monkeypatch):
    def racing_url(out, email, token):
        cx = sqlite3.connect(env["db"])
        O.set_order_status(cx, _order(env["db"], out["invoice_id"])["id"], "cancelled")
        cx.close()
        return "https://pay"
    monkeypatch.setattr(app, "_stripe_checkout_url_for_order", racing_url)
    r = app.app.test_client().post("/api/practitioner/dropship/checkout",
                                   json={"method": "card", "patient_address": dict(ADDR)})
    assert r.status_code == 409
    assert r.get_json()["code"] == "checkout_replaced"
    assert env["expired"] == ["ref" + "1".zfill(29)]


def test_copy_with_fulfillment_rows_is_left_open(env):
    a = _checkout()
    cx = sqlite3.connect(env["db"])
    cx.execute("INSERT INTO order_fulfillments (order_id, line_index, slug, qty, fulfilled_at) "
               "VALUES (?, 0, 'muscle-mass', 1, '2026-12-14')", (_order(env["db"], a)["id"],))
    cx.commit()
    cx.close()
    _checkout()
    assert _order(env["db"], a)["status"] != "cancelled"
    assert a not in env["expired"]


def test_copy_with_a_ledger_payment_is_left_open(env):
    a = _checkout()
    cx = sqlite3.connect(env["db"])
    cx.execute("INSERT INTO order_payments (order_id, amount_cents, created_at) "
               "VALUES (?, 5000, '2026-12-14')", (_order(env["db"], a)["id"],))
    cx.commit()
    cx.close()
    _checkout()
    assert _order(env["db"], a)["status"] != "cancelled"


def test_failed_stripe_expiry_leaves_the_copy_open(env):
    a = _checkout()
    env["state"]["fail_expire"] = True
    _checkout()
    old = _order(env["db"], a)
    assert old["status"] != "cancelled" and old["superseded_by_order_id"] is None


def test_other_recipient_is_left_open(env):
    a = _checkout(addr=dict(ADDR, name="Other Patient", street="9 Elm", zip="10001"))
    _checkout()
    assert _order(env["db"], a)["status"] != "cancelled"


def test_an_older_zelle_order_is_left_open(env):
    a = _checkout(method="zelle")
    _checkout()
    assert _order(env["db"], a)["status"] != "cancelled"
