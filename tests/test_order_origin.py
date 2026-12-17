"""The Orders board says which screen raised each in-house order (Glen, 2026-12-17).

`created_via` is written once, when the order is created. `channel` cannot carry it: that
says pickup or retail, and an edit changes it.
"""
import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from tests.test_orders_manual_idempotency import _post, env  # noqa: F401 - the fixture

ROOT = Path(__file__).resolve().parent.parent


def _fn(name):
    page = (ROOT / "static/console-orders.html").read_text()
    i = page.index(f"function {name}(")
    depth, j = 0, page.index("{", i)
    while True:
        depth += {"{": 1, "}": -1}.get(page[j], 0)
        if not depth:
            return page[i:j + 1]
        j += 1


def _js(names, expr):
    js = ("var STORE_SOURCES=['groovekart'];\n" + "\n".join(map(_fn, names))
          + f"\nconsole.log(JSON.stringify({expr}))")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def _row(db, oid):
    from dashboard import orders as O
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        return O.get_order(cx, oid)


@pytest.mark.parametrize("via", ["order-entry", "biofield-reveal", "biofield-intake"])
def test_the_screen_is_stored_and_nothing_else_changes(env, via):  # noqa: F811
    appmod, db = env
    row = _row(db, _post(appmod, "a@x.com", extra={"created_via": via})["order_id"])
    assert row["created_via"] == via
    assert (row["source"], row["channel"], row["status"]) == ("in-house", "retail", "proposed")


@pytest.mark.parametrize("extra", [{}, {"created_via": "<b>x"}, {"created_via": {"a": 1}}, {"created_via": None}])
def test_an_unknown_or_missing_screen_is_not_recorded(env, extra):  # noqa: F811
    appmod, db = env
    assert _row(db, _post(appmod, "a@x.com", extra=extra)["order_id"])["created_via"] is None


def test_a_pickup_order_keeps_both(env):  # noqa: F811
    appmod, db = env
    row = _row(db, _post(appmod, "a@x.com", extra={"created_via": "order-entry", "pickup": True})["order_id"])
    assert (row["channel"], row["created_via"]) == ("pickup", "order-entry")


def test_an_edit_never_changes_it(env):  # noqa: F811
    from dashboard import orders as O
    appmod, db = env
    oid = _post(appmod, "a@x.com", extra={"created_via": "biofield-reveal"})["order_id"]
    _post(appmod, "a@x.com", qty=3, extra={"update_order_id": oid, "created_via": "order-entry"})
    row = _row(db, oid)
    assert row["created_via"] == "biofield-reveal" and row["items"][0]["qty"] == 3
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        O.upsert_order(cx, source="in-house", external_ref=row["external_ref"], email="a@x.com", created_via="portal-ff")
    assert _row(db, oid)["created_via"] == "biofield-reveal"


def test_each_screen_sends_its_own_name():
    page = lambda p: (ROOT / p).read_text()  # noqa: E731
    assert page("static/order-new.html").count('created_via: "order-entry"') == 1
    assert page("static/console-biofield-reveals.html").count("created_via: 'biofield-reveal'") == 1
    assert page("dashboard/biofield_invoice.py").count('"created_via": "biofield-intake"') == 1
    app = page("app.py")
    assert app.count('created_via="portal-ff"') == 1 and app.count('created_via="portal-support"') == 1


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_what_the_board_shows():
    P = {"source": "in-house", "status": "proposed", "external_ref": "INH-1"}
    cases = [
        ({**P, "created_via": "order-entry"}, "From order entry"),
        ({**P, "created_via": "biofield-reveal"}, "From Biofield reveal"),
        ({**P, "created_via": "biofield-intake", "channel": "pickup"}, "From Biofield intake · Pickup"),
        ({**P, "created_via": "portal-ff"}, "From portal, matches"),
        # Raised before this was recorded: the portal's own references still say it.
        ({**P, "external_ref": "FFINV-a@x.com-2026"}, "From portal, matches"),
        ({**P, "external_ref": "SPINV-a@x.com-dry-eye"}, "From portal, support program"),
        (P, "Origin not recorded"),
        ({**P, "status": "done"}, "Origin not recorded"),
        ({"source": "reorder", "status": "new"}, "Order"),
    ]
    assert _js(["srcLabel", "originLabel", "whereLabel"],
               f"{json.dumps([c[0] for c in cases])}.map(whereLabel)") == [c[1] for c in cases]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_a_folded_cancelled_order_tells_its_money():
    C = {"source": "in-house", "status": "cancelled", "total_cents": 8000, "pay_status": "unpaid", "ledger_read": True, "cancelled_read": True}
    cases = [
        ({**C, "ledger_read": None}, True, "Payments could not be read, reload to check"),
        ({**C, "cancelled_read": None}, True, "Payments could not be read, reload to check"),
        ({**C, "pay_status": "paid", "paid_cents": 8000, "pay_method": "card", "money_refund_cents": 8000}, True,
         "Paid $80.00 (card), refunded $80.00"),
        # A void leaves the order marked paid, with no active payment row.
        ({**C, "pay_status": "paid", "paid_cents": 8000, "ledger_paid_cents": 8000, "payment_voided": True}, True,
         "Marked paid $80.00, but a payment on it was voided"),
        ({**C, "payment_voided": True}, True, "Payment entered, then voided"),
        ({**C, "ledger_paid_cents": 0, "ledger_refund_cents": 8000, "money_refund_cents": 8000}, True,
         "Paid $80.00, refunded $160.00, check for a double entry"),
        ({**C, "paid_cents": 8000, "test_order": True}, True, "Test order, marked paid $80.00"),
        ({**C, "paid_cents": 8000, "payment_applied_to": 66}, True, "Paid $80.00, applied to order #66"),
        ({**C, "paid_cents": 2000}, True, "Paid $20.00, no refund recorded"),
        (C, False, "Cancelled, nothing owed"),
        ({**C, "pay_status": "paid", "paid_cents": 8000}, True, "Paid $80.00, no refund recorded"),
        ({**C, "ledger_paid_cents": 8000, "ledger_refund_cents": 0}, True, "Paid $80.00, no refund recorded"),
        # The server's paid figure is net of refunds: a full refund leaves it at 0.
        ({**C, "ledger_paid_cents": 0, "ledger_refund_cents": 8000}, True, "Paid $80.00, refunded $80.00"),
        ({**C, "ledger_paid_cents": 3000, "ledger_refund_cents": 5000}, True,
         "Paid $80.00, refunded $50.00, $30.00 not refunded"),
        ({**C, "pay_status": "claimed", "pay_method": "zelle"}, True, "Client says they paid (zelle), not confirmed"),
        ({**C, "pay_status": "paid"}, True, "Marked paid, amount not recorded"),
        ({**C, "total_cents": 0, "pay_status": "paid"}, False, "Cancelled, nothing owed"),
        ({**C, "source": "groovekart"}, False, "Store order, no payment recorded here"),
    ]
    got = _js(["isStoreOrder", "cancelledMoney"], f"{json.dumps([c[0] for c in cases])}.map(cancelledMoney)")
    assert [(g["money"], g["text"]) for g in got] == [c[1:] for c in cases]


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_the_folded_line():
    o = {"id": 288, "source": "in-house", "status": "cancelled", "total_cents": 8000, "pay_status": "paid",
         "paid_cents": 8000, "ledger_read": True, "cancelled_read": True, "created_at": "2026-11-05T20:00:00Z", "cancelled_at": "2026-12-14T20:04:00Z",
         "items": [{"qty": 2}, {"qty": 1}]}
    html = _js(["isStoreOrder", "cancelledMoney", "lineQty", "esc", "dateStr", "numberHitHtml", "cancelledHead"],
               f"cancelledHead({json.dumps(o)}, '<b>Ann')")
    for want in ("&lt;b&gt;Ann", "#288", "2026", "3 items", "$80.00", "Paid $80.00, no refund recorded", "Cancelled "):
        assert want in html, want
    assert "Unpaid" not in html


def test_the_board_sends_the_refund_and_the_cancel_time(env):  # noqa: F811
    from dashboard import events as E, order_payments as P, orders as O
    appmod, db = env
    a, b, c = (_post(appmod, e)["order_id"] for e in ("a@x.com", "b@x.com", "c@x.com"))
    ref_b = _row(db, b)["external_ref"]
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        P.ensure_table(cx)
        for kind, cents in (("payment", 8000), ("refund", 5000)):
            cx.execute("INSERT INTO order_payments (order_id, kind, amount_cents, source, status, created_at) "
                       "VALUES (?,?,?,'manual','active','2026-12-01')", (a, kind, cents))
        cx.execute("INSERT INTO order_payments (order_id, kind, amount_cents, source, status, created_at) "
                   "VALUES (?,'payment',8000,'manual','void','2026-12-01')", (c,))
        E.init_event_tables(cx)
        for params in ({"order_id": str(b), "amount": "50.00"}, {"invoice_id": ref_b, "amount": 19.99},
                       {"invoice_id": str(a), "amount": 5}, {"order_id": a, "amount": "bad"}, [1]):
            E.append_event(cx, actor="owner", source="panel", action_key="finance.refund_order", module="money",
                           risk_tier="money", params=params, result=None, status="done")
        E.append_event(cx, actor="owner", source="panel", action_key="finance.refund_ship_credit", module="money",
                       risk_tier="money", params={"order_id": c}, result={"ship_credit_refunded_cents": 500},
                       status="done")
        for oid in (a, b, c):
            O.set_order_status(cx, oid, "cancelled")
        E.append_event(cx, actor="owner", source="panel", action_key="orders.cancel", module="orders",
                       risk_tier="low", params={"order_id": a}, result=None, status="done")
        cx.commit()
    rows = {o["id"]: o for o in appmod.app.test_client().get("/api/orders?include_cancelled=1").get_json()["data"]}
    assert (rows[a]["ledger_paid_cents"], rows[a]["ledger_refund_cents"]) == (3000, 5000)
    assert rows[a]["ledger_read"] is True and rows[b]["ledger_read"] is True
    assert [rows[i]["money_refund_cents"] for i in (a, b, c)] == [0, 6999, 500]
    assert [rows[i]["payment_voided"] for i in (a, b, c)] == [False, False, True]
    assert all(rows[i]["cancelled_read"] for i in (a, b, c))
    assert rows[a]["cancelled_at"] and rows[b]["cancelled_at"] is None


def test_a_payment_counted_on_another_order_and_a_test_order(env):  # noqa: F811
    """#69's card payment sits on #66, whose row naming it was voided and re-entered without the id."""
    from dashboard import order_payments as P, events as E
    appmod, db = env
    cancelled, live, near, tour = (_post(appmod, e)["order_id"]
                                   for e in ("a@x.com", "a@x.com", "n@x.com", "t@example.com"))
    with sqlite3.connect(db) as cx:
        P.ensure_table(cx)
        E.init_event_tables(cx)
        cx.execute("UPDATE orders SET status='cancelled', pay_status='paid', paid_cents=22291, "
                   "stripe_payment_intent='pi_1' WHERE id=?", (cancelled,))
        # The same payment named for another amount is not proof it was moved.
        cx.execute("UPDATE orders SET status='cancelled', pay_status='paid', paid_cents=500, "
                   "stripe_payment_intent='pi_1' WHERE id=?", (near,))
        cx.execute("UPDATE orders SET status='cancelled', external_ref='tour-seed-1' WHERE id=?", (tour,))
        cx.execute("INSERT INTO order_payments (order_id, kind, amount_cents, source, status, external_ref, paid_at, created_at) "
                   "VALUES (?,'payment',22291,'stripe','void','pi_1','T1','2026-07-14')", (live,))
        cx.commit()

    def rows():
        got = appmod.app.test_client().get("/api/orders?include_cancelled=1").get_json()["data"]
        return {o["id"]: o for o in got}
    def pay(oid, when, ref=None):
        with sqlite3.connect(db) as cx:
            cx.execute("INSERT INTO order_payments (order_id, kind, amount_cents, source, status, external_ref, paid_at, "
                       "created_at) VALUES (?,'payment',22291,'stripe','active',?,?,'2026-07-14')", (oid, ref, when))
            cx.commit()
    # Voided and never re-entered: the money is not on the other order.
    assert rows()[cancelled]["payment_applied_to"] is None
    pay(live, "T2")   # another payment that happens to be the same amount
    assert rows()[cancelled]["payment_applied_to"] is None
    pay(live, "T1")
    r = rows()
    assert r[cancelled]["payment_applied_to"] == live and r[near]["payment_applied_to"] is None
    assert r[tour]["test_order"] is True and r[cancelled]["test_order"] is False
    assert r[cancelled]["paid_cents"] == 22291   # the stored payment is never touched
    pay(_post(appmod, "z@x.com")["order_id"], "T1", "pi_1")   # two possible orders: claim neither
    assert rows()[cancelled]["payment_applied_to"] is None
