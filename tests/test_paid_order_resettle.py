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
CUTOFF = "2026-12-22T00:00:00+00:00"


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
    # The re-judge reaches only orders raised after its cutoff. Every order in these
    # tests is raised after this one, except where a test sets its own created_at.
    orders.record_rejudge_cutoff(c, now=CUTOFF)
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

def test_two_workers_owing_the_same_amount_report_one_insert(cx, monkeypatch):
    """Review round 4: each call returns what IT inserted, not what was owed."""
    points.credit(cx, EMAIL, value_cents=350, reason="earn", order_ref="INH-EQ")
    assert points.credit_shortfall(cx, EMAIL, owed_cents=700, reason="earn",
                                   order_ref="INH-EQ") == 350
    monkeypatch.setattr(points, "order_credited_cents", lambda *a, **k: 350)
    monkeypatch.setattr(points, "has_entry", lambda *a, **k: False)
    assert points.credit_shortfall(cx, EMAIL, owed_cents=700, reason="earn",
                                   order_ref="INH-EQ") == 0
    monkeypatch.undo()
    assert _total(cx, "INH-EQ", "earn") == 700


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


# ── Review round 3: scope, fee-free netting, legacy rows, the first-row race ──

def test_an_order_raised_before_the_cutoff_is_never_rejudged(cx):
    oid = _order(cx, ref="INH-OLD")
    cx.execute("UPDATE orders SET created_at=? WHERE id=?", ("2026-10-01T00:00:00+00:00", oid))
    cx.commit()
    op.add_payment(cx, oid, UNIT, "card")
    before = _all_ledger(cx)
    _amend(cx, oid, qty=2)
    op.add_payment(cx, oid, UNIT, "Zelle")
    appmod._rejudge_after_amend(oid)
    assert _all_ledger(cx) == before


def test_an_order_with_no_readable_creation_time_is_left_alone(cx):
    oid = _order(cx, ref="INH-NODATE")
    cx.execute("UPDATE orders SET created_at='' WHERE id=?", (oid,))
    cx.commit()
    assert orders.rejudge_allowed(cx, orders.get_order(cx, oid)) is False


def test_the_cutoff_is_written_once(cx):
    orders.record_rejudge_cutoff(cx, now="2030-01-01T00:00:00+00:00")
    assert orders.rejudge_cutoff(cx) == CUTOFF


def test_a_duplicate_reference_on_an_old_order_credits_nothing(cx):
    oid = _order(cx, ref="INH-DUP")
    cx.execute("UPDATE orders SET created_at=? WHERE id=?", ("2026-10-01T00:00:00+00:00", oid))
    cx.commit()
    op.add_payment(cx, oid, UNIT, "card", external_ref="pi_1")
    _amend(cx, oid, qty=2)
    op.add_payment(cx, oid, UNIT, "Zelle", external_ref="z-1")
    before = _all_ledger(cx)
    op.add_payment(cx, oid, UNIT, "Zelle", external_ref="z-1")    # re-imported
    assert _all_ledger(cx) == before


def test_a_retry_repairs_a_topup_whose_credit_failed(cx, monkeypatch):
    """Review round 4: the top-up committed, then the earn hook failed. The next
    delivery of the same payment re-judges and pays it, once."""
    oid = _order(cx, ref="INH-RETRY")
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    real = orders._points_rejudge_hook
    monkeypatch.setattr(orders, "_points_rejudge_hook",
                        lambda c, o: (_ for _ in ()).throw(RuntimeError("db blip")))
    op.add_payment(cx, oid, UNIT, "card", external_ref="pi_topup")
    assert _total(cx, "INH-RETRY", "earn") == int(round(UNIT * _pct()))
    monkeypatch.setattr(orders, "_points_rejudge_hook", real)
    op.add_payment(cx, oid, UNIT, "card", external_ref="pi_topup")      # redelivery
    op.add_payment(cx, oid, UNIT, "card", external_ref="pi_topup")      # and again
    assert _total(cx, "INH-RETRY", "earn") == int(round(2 * UNIT * _pct()))
    assert len(op.list_payments(cx, oid)) == 2


def test_a_refunded_zelle_paid_again_counts_once(cx):
    oid = _order(cx, ref="INH-REPAY", qty=2)
    op.add_payment(cx, oid, UNIT, "card")
    z = op.add_payment(cx, oid, UNIT, "Zelle")
    op.add_refund(cx, oid, UNIT, "Zelle", refunds_payment_id=z["id"])
    op.add_payment(cx, oid, UNIT, "Zelle")
    assert orders.fee_free_paid_cents(cx, orders.get_order(cx, oid)) == UNIT
    assert _total(cx, "INH-REPAY", points.FEE_FREE_REASON) == int(round(UNIT * 0.035))


def test_a_duplicate_zelle_on_a_card_paid_order_earns_nothing(cx):
    oid = _order(cx, ref="INH-DUPZ")
    op.add_payment(cx, oid, UNIT, "card")
    op.add_payment(cx, oid, UNIT, "Zelle")          # paid twice by mistake
    assert orders.fee_free_paid_cents(cx, orders.get_order(cx, oid)) == 0
    assert _total(cx, "INH-DUPZ", points.FEE_FREE_REASON) == 0


def test_a_legacy_order_with_no_ledger_rows_gets_no_fee_free_rejudge(cx):
    oid = _order(cx, ref="INH-LEG", status="new")
    cx.execute("UPDATE orders SET pay_status='paid', pay_method='Zelle', paid_cents=? "
               "WHERE id=?", (UNIT, oid))
    cx.commit()
    _amend(cx, oid, qty=2)                           # raised, never paid
    orders.rejudge_points_on_paid_order(cx, orders.get_order(cx, oid))
    assert _total(cx, "INH-LEG", points.FEE_FREE_REASON) == 0
    # The first settlement still reads the order row, as before.
    assert orders.fee_free_paid_cents(cx, orders.get_order(cx, oid)) == UNIT


@pytest.mark.parametrize("change", [
    {"status": "cancelled"},
    {"pay_method": orders.NO_CHARGE_METHOD},
    {"pay_status": "unpaid"},
])
def test_rejudge_guards(cx, monkeypatch, change):
    oid = _order(cx, ref="INH-GUARD", status="new")
    cx.execute("UPDATE orders SET pay_status='paid', pay_method='Zelle' WHERE id=?", (oid,))
    for k, v in change.items():
        cx.execute(f"UPDATE orders SET {k}=? WHERE id=?", (v, oid))
    cx.commit()
    seen = []
    monkeypatch.setattr(orders, "credit_fee_free_on_payment",
                        lambda *a, **k: seen.append("ff"))
    monkeypatch.setattr(orders, "_points_rejudge_hook", lambda c, o: seen.append("earn"))
    orders.rejudge_points_on_paid_order(cx, {"id": oid, "pay_status": "paid"})
    assert seen == []


def test_a_first_settlement_landing_mid_call_is_not_paid_twice(cx, monkeypatch):
    """The first settlement writes its row after this call read zero credited. The call
    still uses the plain key, so it collides instead of writing a second row."""
    points.credit(cx, EMAIL, value_cents=350, reason="earn", order_ref="INH-MID")
    monkeypatch.setattr(points, "order_credited_cents", lambda *a, **k: 0)
    assert points.credit_shortfall(cx, EMAIL, owed_cents=400, reason="earn",
                                   order_ref="INH-MID") == 0
    monkeypatch.undo()
    assert _rows(cx, "INH-MID", "earn") == [("INH-MID", 350)]


# ── The re-judge call in each amendment route ───────────────────────────────

_PRICED = {"total_cents": 2 * UNIT, "subtotal_cents": 2 * UNIT, "discount_cents": 0,
           "adjustment_cents": 0, "shipping_cents": 0, "get_cents": 0,
           "points_redeemed_cents": 0, "items_rec": [], "price_capped": []}


@pytest.fixture
def route(cx, monkeypatch):
    from dashboard import rbac as _rbac, inbox as _inbox
    monkeypatch.setattr(appmod, "_bos_actor", lambda: _rbac.Actor(role="owner", name="glen"))
    monkeypatch.setattr(appmod, "_push_invoice_edit_to_qbo", lambda *a, **k: {})
    monkeypatch.setattr(_inbox, "send_email", lambda *a, **k: None)
    seen = []
    monkeypatch.setattr(appmod, "_rejudge_after_amend", lambda i: seen.append(int(i)))
    return seen


def _stub_reprice(monkeypatch, was_paid=True):
    monkeypatch.setattr(appmod, "_reprice_and_persist_invoice",
                        lambda *a, **k: (dict(_PRICED), was_paid))


def test_route_grant_member_access_rejudges(cx, monkeypatch, route):
    oid = _order(cx, ref="INH-GMA", status="new")
    cx.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (oid,))
    cx.commit()
    _stub_reprice(monkeypatch)
    monkeypatch.setattr(appmod, "_active_membership_for_email", lambda e: {"id": 1})
    r = appmod.app.test_client().post(f"/api/orders/{oid}/grant-member-access")
    assert r.status_code == 200, r.get_json()
    assert route == [oid]


def test_route_caregiver_billing_rejudges_its_target(cx, monkeypatch, route):
    from dashboard import household as _hh, family_plan as _fp
    target = _order(cx, ref="INH-CARER")
    _stub_reprice(monkeypatch)
    monkeypatch.setattr(_hh, "can_pay", lambda *a: True)
    monkeypatch.setattr(_hh, "init_household_tables", lambda *a: None)
    monkeypatch.setattr(_fp, "init_family_plan_table", lambda *a: None)
    monkeypatch.setattr(_fp, "is_active", lambda *a: True)
    monkeypatch.setattr(appmod, "_caregiver_open_order",
                        lambda c, e: orders.get_order(cx, target))
    appmod._bill_lines_to_caregiver(member_email="m@x.com", member_name="M",
                                    caregiver_email=EMAIL,
                                    lines_in=[{"slug": "liver-support", "qty": 1}],
                                    remember=False)
    assert route == [target]


def _token_route(cx, monkeypatch, ref, *, pay_status, status):
    oid = _order(cx, ref=ref, status=status)
    cx.execute("UPDATE orders SET pay_status=? WHERE id=?", (pay_status, oid))
    cx.commit()
    monkeypatch.setattr(appmod, "_invoice_order_for_token",
                        lambda t: orders.get_order(cx, oid))
    monkeypatch.setattr(appmod, "_invoice_held_response", lambda o, code=200: None)
    monkeypatch.setattr(appmod, "_carry_client_approval", lambda *a: None)
    monkeypatch.setattr(appmod, "_client_edit_fp", lambda *a: "fp")
    monkeypatch.setattr(appmod, "api_invoice_get", lambda t: "ok")
    return oid


def test_route_customer_update_rejudges_a_paid_order(cx, monkeypatch, route):
    oid = _token_route(cx, monkeypatch, "INH-UPD", pay_status="paid", status="confirmed")
    _stub_reprice(monkeypatch)
    r = appmod.app.test_client().post("/api/invoice/tok/update", json={
        "lines": [{"slug": "liver-support", "qty": 2, "i": 0}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert route == [oid]


def test_route_customer_update_leaves_an_unpaid_order_alone(cx, monkeypatch, route):
    _token_route(cx, monkeypatch, "INH-UPD2", pay_status="unpaid", status="confirmed")
    _stub_reprice(monkeypatch, was_paid=False)
    r = appmod.app.test_client().post("/api/invoice/tok/update", json={
        "lines": [{"slug": "liver-support", "qty": 2, "i": 0}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert route == []


def test_route_customer_membership_refuses_a_paid_order_first(cx, monkeypatch, route):
    """The membership route rejects a paid invoice before any reprice, so its
    re-judge call is only reached on an unpaid order, where it does nothing."""
    _token_route(cx, monkeypatch, "INH-MEM", pay_status="paid", status="new")
    monkeypatch.setattr(appmod, "_reprice_and_persist_invoice",
                        lambda *a, **k: pytest.fail("repriced a paid invoice"))
    r = appmod.app.test_client().post("/api/invoice/tok/membership", json={"action": "remove"})
    assert r.status_code == 409
    assert route == []


def test_route_customer_membership_rejudges_when_the_reprice_says_paid(cx, monkeypatch,
                                                                       route):
    oid = _token_route(cx, monkeypatch, "INH-MEM2", pay_status="unpaid", status="proposed")
    _stub_reprice(monkeypatch, was_paid=True)
    r = appmod.app.test_client().post("/api/invoice/tok/membership", json={"action": "remove"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert route == [oid]


# ── Review round 4: nothing commits under the lock; the locked row is rechecked ──

class _LockSpy:
    """A sqlite connection that fails any commit between the row lock and the points
    insert: on Postgres such a commit would release the lock before the credit."""

    def __init__(self, real):
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "locked", False)
        object.__setattr__(self, "inserts", 0)

    def __getattr__(self, name):
        return getattr(self._real, name)

    def __setattr__(self, name, value):
        if name in ("locked", "inserts"):
            object.__setattr__(self, name, value)
        else:
            setattr(self._real, name, value)

    def execute(self, sql, params=()):
        if "INSERT" in sql.upper() and "POINTS_LEDGER" in sql.upper():
            self.inserts += 1
            self.locked = False
        return self._real.execute(sql, params)

    def commit(self):
        if self.locked:
            raise AssertionError("commit inside the locked section")
        return self._real.commit()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._real.commit()
        return False


@pytest.fixture
def lockspy(monkeypatch):
    spies = []
    real_lock = orders.lock_order_row

    def lock(c, oid):
        real_lock(c, oid)
        if isinstance(c, _LockSpy):
            c.locked = True

    monkeypatch.setattr(orders, "lock_order_row", lock)
    real_connect = appmod.db.connect

    def connect(path, **k):
        spy = _LockSpy(real_connect(path, **k))
        spies.append(spy)
        return spy

    monkeypatch.setattr(appmod.db, "connect", connect)
    return spies


def _topped_up(cx, ref):
    oid = _order(cx, ref=ref)
    op.add_payment(cx, oid, UNIT, "card")
    _amend(cx, oid, qty=2)
    op._insert(cx, oid, kind="payment", amount_cents=UNIT, method="Zelle", source="manual",
               external_ref=None, refunds_payment_id=None, paid_at=None, note=None,
               actor=None)                                   # ledger only, no re-judge
    return oid


def test_the_earn_rejudge_never_commits_under_its_lock(cx, lockspy):
    oid = _topped_up(cx, "INH-LOCK1")
    # A fresh DB has no cutoff yet: recording it inside the lock would commit.
    cx.execute("DELETE FROM points_rejudge_marks")
    cx.execute("UPDATE orders SET created_at=? WHERE id=?", ("2099-01-01T00:00:00+00:00", oid))
    cx.commit()
    assert appmod._rejudge_paid_order_earn({"id": oid}) == int(round(UNIT * _pct()))
    assert any(s.inserts for s in lockspy)


def test_the_fee_free_rejudge_never_commits_under_its_lock(cx):
    oid = _topped_up(cx, "INH-LOCK2")
    cx.execute("DELETE FROM points_rejudge_marks")
    cx.execute("UPDATE orders SET created_at=? WHERE id=?", ("2099-01-01T00:00:00+00:00", oid))
    cx.commit()
    spy = _LockSpy(cx)
    real_lock = orders.lock_order_row

    def lock(c, i):
        real_lock(c, i)
        spy.locked = True

    orders_lock, orders.lock_order_row = orders.lock_order_row, lock
    try:
        assert orders.credit_fee_free_on_payment(
            spy, orders.get_order(cx, oid), ledger_only=True, lock=True,
            cutoff=orders.ensure_rejudge_cutoff(cx)) == int(round(UNIT * 0.035))
    finally:
        orders.lock_order_row = orders_lock
    assert spy.inserts == 1


@pytest.mark.parametrize("change", ["status='cancelled'", "pay_status='unpaid'",
                                    "created_at='2026-01-01T00:00:00+00:00'"])
def test_the_locked_fresh_row_is_rechecked(cx, monkeypatch, change):
    """The order changes after the outer check and before the locked read."""
    oid = _topped_up(cx, "INH-RECHECK")
    real_lock = orders.lock_order_row

    def lock(c, i):
        real_lock(c, i)
        with sqlite3.connect(appmod.LOG_DB) as other:
            other.execute(f"UPDATE orders SET {change} WHERE id=?", (oid,))

    monkeypatch.setattr(orders, "lock_order_row", lock)
    before = _all_ledger(cx)
    orders.rejudge_points_on_paid_order(cx, orders.get_order(cx, oid))
    assert appmod._rejudge_paid_order_earn({"id": oid}) == 0
    assert _all_ledger(cx) == before
