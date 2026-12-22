"""A paid order that is amended or topped up is judged again (card #1415, 2026-12-22).

Order 381 was paid $63 by card, raised to $83, then topped up $20 by Zelle. It got no
points, no Zelle credit, and orders.paid_cents stayed $63, because all three were worked
out once, when the order first became paid. Glen approved three changes:

1. A paid order amended or topped up earns any buyer points it now qualifies for and did
   not get. Points already earned are never reduced or taken back.
2. A later Zelle or Wise payment earns 3.5% on its own money, once.
3. orders.paid_cents follows the ledger net on a paid order (tested with that change).
The paid transition's side effects never run again.

Glen, card #1409: points and credits apply to the next order. So every credit goes to the
buyer's points balance and nothing changes the order's total, discount or redeemed points.
"""
import json
import sqlite3

import pytest

appmod = pytest.importorskip("app")
from dashboard import order_payments as op
from dashboard import orders, points, referrals as rf, rewards

EMAIL = "buyer@x.com"
UNIT = 7000          # liver-support's store price, so a line at UNIT is full price


@pytest.fixture
def cx(tmp_path, monkeypatch):
    db = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(appmod, "LOG_DB", db)
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    orders.init_orders_table(c)
    op.ensure_table(c)
    points.init_points_table(c)
    rewards.init_affiliate_earnings_table(c)
    rf.init_tables(c)
    c.execute("CREATE TABLE people (email TEXT UNIQUE, tags TEXT DEFAULT '[]')")
    c.execute("CREATE TABLE affiliate_signups (slug TEXT UNIQUE, email TEXT, status TEXT)")
    c.execute("CREATE TABLE referral_events (received_at TEXT, email TEXT, utm_source TEXT)")
    c.commit()
    monkeypatch.setattr(appmod._pp, "modules_completed_for_email", lambda e: None)
    monkeypatch.setattr(appmod, "_REFERRALS", False)
    # No email may leave this change: any send fails the test.
    from dashboard import inbox as _inbox
    monkeypatch.setattr(_inbox, "send_email",
                        lambda *a, **k: pytest.fail("an email was sent"))
    yield c
    c.close()


def _order(cx, *, ref="INH-RS1", qty=1, unit=UNIT, status="proposed", discount=0):
    total = qty * unit - discount
    oid = orders.upsert_order(cx, source="in-house", external_ref=ref, email=EMAIL,
                              total_cents=total, discount_cents=discount,
                              items=[{"slug": "liver-support", "qty": qty,
                                      "unit_cents": unit, "line_cents": qty * unit}])
    cx.execute("UPDATE orders SET status=? WHERE id=?", (status, oid))
    cx.commit()
    return oid


def _amend(cx, oid, *, qty, unit=UNIT, discount=0):
    """An amendment as the invoice editor leaves it: new lines and total together."""
    cx.execute("UPDATE orders SET items_json=?, total_cents=?, discount_cents=? WHERE id=?",
               (json.dumps([{"slug": "liver-support", "qty": qty, "unit_cents": unit,
                             "line_cents": qty * unit}]), qty * unit - discount, discount,
                oid))
    cx.commit()


def _pct():
    return float(appmod._pricing_settings().get("points_earn_pct", 0.05))


def _rows(cx, ref, reason):
    return [(r["order_ref"], r["delta_cents"]) for r in cx.execute(
        "SELECT order_ref, delta_cents FROM points_ledger WHERE reason=? "
        "AND (order_ref=? OR order_ref LIKE ?) ORDER BY id", (reason, ref, ref + "#%"))]


def _total(cx, ref, reason):
    return sum(d for _, d in _rows(cx, ref, reason))


def _frozen(cx, oid):
    o = orders.get_order(cx, oid)
    return {k: o.get(k) for k in ("total_cents", "discount_cents", "points_redeemed_cents",
                                  "pay_status", "status", "paid_at", "pay_method",
                                  "adjustment_cents", "shipping_cents")}


def _all_ledger(cx):
    return [tuple(r) for r in cx.execute(
        "SELECT email, delta_cents, reason, order_ref FROM points_ledger ORDER BY id")]


# ── Order 381, replayed ───────────────────────────────────────────────────────

def test_order_381_topped_up_by_zelle_gets_points_and_credit(cx):
    oid = _order(cx, ref="INH-381")
    op.add_payment(cx, oid, UNIT, "Credit card (Stripe)")
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    first_earn = int(round(UNIT * _pct()))
    assert _total(cx, "INH-381", "earn") == first_earn
    assert _total(cx, "INH-381", points.FEE_FREE_REASON) == 0

    _amend(cx, oid, qty=2)
    op.add_payment(cx, oid, UNIT, "Zelle")

    assert _total(cx, "INH-381", "earn") == int(round(2 * UNIT * _pct()))  # change 1
    assert _total(cx, "INH-381", points.FEE_FREE_REASON) == \
        int(round(UNIT * points.FEE_FREE_PCT))                           # change 2
    assert points.balance(cx, EMAIL) == (int(round(2 * UNIT * _pct()))
                                         + int(round(UNIT * points.FEE_FREE_PCT)))


def test_a_topup_changes_nothing_on_the_order(cx):
    oid = _order(cx, ref="INH-RS2")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    before = _frozen(cx, oid)
    op.add_payment(cx, oid, UNIT, "Zelle")
    assert _frozen(cx, oid) == before


def test_a_topup_does_not_rerun_the_paid_transition(cx, monkeypatch):
    oid = _order(cx, ref="INH-RS3")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    calls = []
    monkeypatch.setattr(orders, "_referral_settle_hook", lambda c, o: calls.append("ref"))
    monkeypatch.setattr(orders, "_membership_grant_hook",
                        lambda c, o: calls.append("grant"), raising=False)
    monkeypatch.setattr(orders, "_points_settle_hook", lambda c, o: calls.append("settle"))
    monkeypatch.setattr(orders, "set_order_payment",
                        lambda *a, **k: pytest.fail("paid transition re-run"))
    monkeypatch.setattr(orders, "mark_order_paid_keep_status",
                        lambda *a, **k: pytest.fail("paid transition re-run"))
    op.add_payment(cx, oid, UNIT, "Zelle")
    assert calls == []


# ── Change 1: buyer earn re-judged ───────────────────────────────────────────

def test_an_amendment_that_raises_the_total_waits_for_the_topup(cx):
    oid = _order(cx, ref="INH-RS4")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    orders.rejudge_points_on_paid_order(cx, orders.get_order(cx, oid))
    assert _total(cx, "INH-RS4", "earn") == int(round(UNIT * _pct()))   # unpaid part earns nothing


def test_an_amendment_never_takes_earn_back(cx):
    oid = _order(cx, ref="INH-RS5", qty=2)
    op.add_payment(cx, oid, 2 * UNIT, "card")
    earned = _total(cx, "INH-RS5", "earn")
    assert earned > 0
    _amend(cx, oid, qty=2, discount=1000)     # now has a discount: earns nothing
    orders.rejudge_points_on_paid_order(cx, orders.get_order(cx, oid))
    _amend(cx, oid, qty=1)                    # smaller order: owes less
    orders.rejudge_points_on_paid_order(cx, orders.get_order(cx, oid))
    assert _rows(cx, "INH-RS5", "earn") == [("INH-RS5", earned)]
    assert all(d > 0 for _, d, _, _ in _all_ledger(cx))


def test_an_order_paid_before_it_qualified_earns_once_it_does(cx):
    oid = _order(cx, ref="INH-RS6", discount=1000)
    op.add_payment(cx, oid, UNIT - 1000, "card")
    assert _total(cx, "INH-RS6", "earn") == 0
    # The owner drops the discount and the client pays the difference.
    _amend(cx, oid, qty=1)
    op.add_payment(cx, oid, 1000, "card")
    assert _rows(cx, "INH-RS6", "earn") == [("INH-RS6", int(round(UNIT * _pct())))]


def test_the_reprice_path_rejudges_a_paid_order(cx, monkeypatch):
    """Edit Invoice on a paid order runs the re-judge after it saves."""
    oid = _order(cx, ref="INH-RS7", status="new")
    cx.execute("UPDATE orders SET pay_status='paid', paid_cents=? WHERE id=?", (UNIT, oid))
    cx.commit()
    seen = []
    monkeypatch.setattr(orders, "rejudge_points_on_paid_order",
                        lambda c, o: seen.append((o["id"], o["total_cents"])))
    order = orders.get_order(cx, oid)
    priced, was_paid = appmod._reprice_and_persist_invoice(
        cx, order, [{"slug": "liver-support", "qty": 1}], pickup=True)
    assert was_paid is True and priced is not None
    assert seen == [(oid, orders.get_order(cx, oid)["total_cents"])]


def test_the_reprice_path_leaves_an_unpaid_order_alone(cx, monkeypatch):
    oid = _order(cx, ref="INH-RS8")
    seen = []
    monkeypatch.setattr(orders, "rejudge_points_on_paid_order",
                        lambda c, o: seen.append(o["id"]))
    appmod._reprice_and_persist_invoice(
        cx, orders.get_order(cx, oid), [{"slug": "liver-support", "qty": 1}], pickup=True)
    assert seen == []


# ── Change 2: a later Zelle or Wise payment earns its fee-free credit ─────────

def test_a_second_zelle_payment_earns_on_its_own_money(cx):
    oid = _order(cx, ref="INH-RS9")
    op.add_payment(cx, oid, UNIT, "Zelle")
    assert _total(cx, "INH-RS9", points.FEE_FREE_REASON) == int(round(UNIT * 0.035))
    _amend(cx, oid, qty=2)
    op.add_payment(cx, oid, UNIT, "Wise")
    assert _total(cx, "INH-RS9", points.FEE_FREE_REASON) == int(round(2 * UNIT * 0.035))
    assert len(_rows(cx, "INH-RS9", points.FEE_FREE_REASON)) == 2


def test_a_card_topup_earns_no_fee_free_credit(cx):
    oid = _order(cx, ref="INH-RS10")
    op.add_payment(cx, oid, UNIT, "Zelle")
    _amend(cx, oid, qty=2)
    op.add_payment(cx, oid, UNIT, "card")
    assert _total(cx, "INH-RS10", points.FEE_FREE_REASON) == int(round(UNIT * 0.035))


def test_a_void_claws_nothing_back_and_a_repayment_is_not_double_credited(cx):
    oid = _order(cx, ref="INH-RS11")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    row = op.add_payment(cx, oid, UNIT, "Zelle")
    credited = _total(cx, "INH-RS11", points.FEE_FREE_REASON)
    assert credited == int(round(UNIT * 0.035))
    op.void(cx, row["id"], "entered twice")
    assert _total(cx, "INH-RS11", points.FEE_FREE_REASON) == credited
    op.add_payment(cx, oid, UNIT, "Zelle")      # the real payment, entered again
    assert _total(cx, "INH-RS11", points.FEE_FREE_REASON) == credited
    assert all(d > 0 for _, d, _, _ in _all_ledger(cx))


# ── Idempotency ──────────────────────────────────────────────────────────────

def test_rerunning_credits_nothing_more(cx):
    oid = _order(cx, ref="INH-RS12")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    op.add_payment(cx, oid, UNIT, "Zelle", external_ref="zelle-123")
    snap = _all_ledger(cx)
    for _ in range(3):
        orders.rejudge_points_on_paid_order(cx, orders.get_order(cx, oid))
        op.resettle_paid_order(cx, oid)
        op.add_payment(cx, oid, UNIT, "Zelle", external_ref="zelle-123")   # same import again
    assert _all_ledger(cx) == snap


def test_the_first_settlement_still_credits_once(cx):
    oid = _order(cx, ref="INH-RS13")
    op.add_payment(cx, oid, UNIT, "Zelle")
    orders.settle_points_on_payment(cx, orders.get_order(cx, oid))
    assert _rows(cx, "INH-RS13", points.FEE_FREE_REASON) == \
        [("INH-RS13", int(round(UNIT * 0.035)))]
    assert _rows(cx, "INH-RS13", "earn") == [("INH-RS13", int(round(UNIT * _pct())))]
