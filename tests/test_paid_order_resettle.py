"""A paid order that is amended or topped up is judged again (card #1415, 2026-12-22).

Order 381 was paid $63 by card, raised to $83, then topped up $20 by Zelle. It got no
points and no Zelle credit, because both were worked out once, when the order first
became paid. This covers two changes Glen approved:

1. A paid order amended or topped up earns any buyer points it now qualifies for and did
   not get. Points already earned are never reduced or taken back.
2. A later Zelle or Wise payment earns 3.5% on its own money, once.

orders.paid_cents is NOT updated here: that change is held. These tests check that it
stays as it was. The paid transition's side effects never run again.

Glen, card #1409: points and credits apply to the next order. So every credit goes to the
buyer's points balance and nothing on the order changes.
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
                                  "adjustment_cents", "shipping_cents", "paid_cents")}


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


def test_the_repricer_never_rejudges_or_commits_for_its_caller(cx, monkeypatch):
    """Review round 2: the re-judge runs after the caller commits, never inside."""
    oid = _order(cx, ref="INH-RS7", status="new")
    cx.execute("UPDATE orders SET pay_status='paid', paid_cents=? WHERE id=?", (UNIT, oid))
    cx.commit()
    seen = []
    monkeypatch.setattr(orders, "rejudge_points_on_paid_order",
                        lambda c, o: seen.append(o["id"]))
    monkeypatch.setattr(appmod, "_rejudge_after_amend", lambda i: seen.append(i))
    priced, was_paid = appmod._reprice_and_persist_invoice(
        cx, orders.get_order(cx, oid), [{"slug": "liver-support", "qty": 1}], pickup=True)
    assert was_paid is True and priced is not None
    assert seen == []


def test_edit_invoice_rejudges_after_its_own_commit(cx, monkeypatch):
    from dashboard import rbac as _rbac, invoice_approval as _ia
    oid = _order(cx, ref="INH-RS7B", status="new")
    op.add_payment(cx, oid, UNIT, "card")
    _ia.approve(cx, oid, by="rae", via="test")
    cx.commit()
    monkeypatch.setattr(appmod, "_bos_actor", lambda: _rbac.Actor(role="owner", name="glen"))
    monkeypatch.setattr(appmod, "_push_invoice_edit_to_qbo", lambda *a, **k: {})
    # The edit route's own owner notice is not part of this change: record, do not send.
    from dashboard import inbox as _inbox
    monkeypatch.setattr(_inbox, "send_email", lambda *a, **k: None)
    seen = []

    def spy(order_id):
        # A fresh connection sees the edit, so the route committed before calling.
        with sqlite3.connect(appmod.LOG_DB) as c2:
            n = c2.execute("SELECT items_json FROM orders WHERE id=?", (order_id,)).fetchone()[0]
        seen.append((order_id, json.loads(n)[0]["qty"]))

    monkeypatch.setattr(appmod, "_rejudge_after_amend", spy)
    r = appmod.app.test_client().post(f"/api/orders/{oid}/edit", json={
        "lines": [{"slug": "liver-support", "qty": 2}], "pickup": True})
    assert r.status_code == 200, r.get_json()
    assert seen == [(oid, 2)]


def test_rejudge_after_amend_credits_on_its_own_connection(cx):
    oid = _order(cx, ref="INH-RS7C", discount=1000)
    op.add_payment(cx, oid, UNIT - 1000, "card")
    assert _total(cx, "INH-RS7C", "earn") == 0
    # Amended to full price at the same total paid: now qualifies.
    _amend(cx, oid, qty=1, unit=UNIT - 1000)
    cx.execute("UPDATE orders SET items_json=?, discount_cents=0 WHERE id=?",
               (json.dumps([{"slug": "liver-support", "qty": 1, "unit_cents": UNIT,
                             "line_cents": UNIT}]), oid))
    cx.execute("UPDATE orders SET total_cents=? WHERE id=?", (UNIT - 1000, oid))
    cx.commit()
    appmod._rejudge_after_amend(oid)
    assert _total(cx, "INH-RS7C", "earn") == int(round((UNIT - 1000) * _pct()))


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


# ── Review round 2: concurrency, fresh reads, fail closed, earn base ─────────

def test_a_stale_second_worker_cannot_credit_twice(cx, monkeypatch):
    """Two workers read the same credited total. The second's insert hits the key the
    first already wrote, so the unique index lets nothing in."""
    points.credit(cx, EMAIL, value_cents=350, reason="earn", order_ref="INH-RACE")
    assert points.credit_shortfall(cx, EMAIL, owed_cents=700, reason="earn",
                                   order_ref="INH-RACE") == 350
    # Worker B read before A wrote: it still sees 350 credited and no top-up row.
    monkeypatch.setattr(points, "order_credited_cents", lambda *a, **k: 350)
    real_has = points.has_entry
    monkeypatch.setattr(points, "has_entry", lambda c, *, order_ref, reason, scope="rm":
                        False if "#" in order_ref else real_has(c, order_ref=order_ref,
                                                                reason=reason, scope=scope))
    assert points.credit_shortfall(cx, EMAIL, owed_cents=750, reason="earn",
                                   order_ref="INH-RACE") == 0
    monkeypatch.undo()
    assert _total(cx, "INH-RACE", "earn") == 700


def test_two_first_credits_from_one_reading_insert_once(cx, monkeypatch):
    monkeypatch.setattr(points, "has_entry", lambda *a, **k: False)
    for owed in (350, 400):
        points.credit_shortfall(cx, EMAIL, owed_cents=owed, reason="earn",
                                order_ref="INH-RACE2")
        monkeypatch.setattr(points, "order_credited_cents", lambda *a, **k: 0)
    monkeypatch.undo()
    assert _rows(cx, "INH-RACE2", "earn") == [("INH-RACE2", 350)]


def test_the_earn_rejudge_ignores_a_stale_snapshot(cx):
    oid = _order(cx, ref="INH-FRESH")
    op.add_payment(cx, oid, UNIT, "card")
    stale = orders.get_order(cx, oid)
    _amend(cx, oid, qty=2)
    op._insert(cx, oid, kind="payment", amount_cents=UNIT, method="card", source="manual",
               external_ref=None, refunds_payment_id=None, paid_at=None, note=None,
               actor=None)                                   # ledger only, no re-judge
    assert _total(cx, "INH-FRESH", "earn") == int(round(UNIT * _pct()))
    appmod._rejudge_paid_order_earn(stale)                   # stale: one line, $70
    assert _total(cx, "INH-FRESH", "earn") == int(round(2 * UNIT * _pct()))


def test_the_earn_rejudge_refuses_an_order_cancelled_since_the_snapshot(cx):
    oid = _order(cx, ref="INH-FRESH2")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    op._insert(cx, oid, kind="payment", amount_cents=UNIT, method="card", source="manual",
               external_ref=None, refunds_payment_id=None, paid_at=None, note=None,
               actor=None)
    stale = orders.get_order(cx, oid)
    cx.execute("UPDATE orders SET status='cancelled' WHERE id=?", (oid,))
    cx.commit()
    assert appmod._rejudge_paid_order_earn(stale) == 0
    assert _total(cx, "INH-FRESH2", "earn") == int(round(UNIT * _pct()))


def _base(cx, oid):
    o = orders.get_order(cx, oid)
    return appmod._buyer_earn_base_cents(cx, o, EMAIL, order_ref=o["external_ref"],
                                         as_of_order_id=oid)


def _set(cx, oid, **cols):
    for k, v in cols.items():
        cx.execute(f"UPDATE orders SET {k}=? WHERE id=?", (v, oid))
    cx.commit()


def test_earn_base_full_price_line(cx):
    assert _base(cx, _order(cx, ref="EB1")) == UNIT


def test_earn_base_nets_out_shipping(cx):
    oid = _order(cx, ref="EB2")
    _set(cx, oid, shipping_cents=1200, total_cents=UNIT + 1200)
    assert _base(cx, oid) == UNIT


def test_earn_base_nets_out_get_tax(cx):
    oid = _order(cx, ref="EB3")
    _set(cx, oid, get_cents=330, total_cents=UNIT + 330)
    assert _base(cx, oid) == UNIT


def test_earn_base_is_zero_with_points_redeemed(cx):
    oid = _order(cx, ref="EB4")
    _set(cx, oid, points_redeemed_cents=500, total_cents=UNIT - 500)
    assert _base(cx, oid) == 0


def test_earn_base_is_zero_with_a_line_below_store_price(cx):
    assert _base(cx, _order(cx, ref="EB5", unit=UNIT - 1000)) == 0


def test_earn_base_is_zero_on_a_wholesale_order(cx):
    oid = _order(cx, ref="EB6")
    _set(cx, oid, source="dropship")
    assert _base(cx, oid) == 0


@pytest.fixture
def affiliate(monkeypatch):
    monkeypatch.setattr(appmod, "_rewards_enabled", lambda: True)
    state = {"slug": "aff-1"}

    def lookup(c, email):
        if isinstance(state["slug"], Exception):
            raise state["slug"]
        return state["slug"]

    monkeypatch.setattr(appmod, "_referrer_slug_for_email", lookup)
    return state


def test_earn_base_is_zero_on_an_affiliate_first_order(cx, affiliate):
    assert _base(cx, _order(cx, ref="EB7")) == 0


def test_a_later_order_does_not_lift_the_first_order_rule(cx, affiliate):
    first = _order(cx, ref="EB8")
    second = _order(cx, ref="EB9")
    assert _base(cx, first) == 0
    assert _base(cx, second) == UNIT


def test_earn_base_fails_closed_when_the_affiliate_lookup_fails(cx, affiliate):
    affiliate["slug"] = RuntimeError("lookup down")
    assert _base(cx, _order(cx, ref="EB10")) == 0


def test_earn_base_without_a_referrer_earns(cx, affiliate):
    affiliate["slug"] = None
    assert _base(cx, _order(cx, ref="EB11")) == UNIT
