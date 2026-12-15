"""Store orders marked paid from Authorize.net (dashboard/store_paid_capture.py).

Plan: platform/plans/2026-12-14-store-orders-paid-from-card-processor.md. Every
Authorize.net call is a fake; nothing here reaches the network or sends mail.

Run: OPENAI_API_KEY=sk-fake PINECONE_API_KEY=pcsk_fake ANTHROPIC_API_KEY=sk-ant-fake \
     python3 -m pytest tests/test_store_paid_capture.py -q
(The fake keys only let app.py import, for the webhook and scheduler tests.)
"""
import json
import sqlite3
from pathlib import Path

import pytest

from dashboard import order_payments as op
from dashboard import orders
from dashboard import store_paid_capture as spc

ON = {spc.FLAG: "1"}
AUTH = {"name": "test-login", "transactionKey": "test-key"}
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "groovekart_order_webhook.json"


def _ok(**body):
    return dict(body, messages={"resultCode": "Ok", "message": [{"code": "I00001",
                                                                   "text": "Successful."}]})


class FakeAN:
    """Answers the four Authorize.net reads the job makes, from fixed data.
    Pages list answers by the request's paging block, as Authorize.net does."""

    def __init__(self, unsettled=(), batches=None, details=None, error=False,
                 fail_details=()):
        self.unsettled = list(unsettled)
        self.batches = batches or {}
        self.details = details or {}
        self.error = error
        self.fail_details = set(fail_details)
        self.calls = []
        self.requests = []
        self.on_call = None

    @staticmethod
    def _page(rows, req):
        p = req.get("paging") or {}
        limit, offset = int(p.get("limit", 1000)), int(p.get("offset", 1))
        return rows[(offset - 1) * limit: offset * limit]

    def __call__(self, payload):
        (name, req), = payload.items()
        self.calls.append(name)
        self.requests.append((name, req))
        if self.on_call:
            self.on_call(name)
        err = {"messages": {"resultCode": "Error", "message": [
            {"code": "E00007", "text": "User authentication failed."}]}}
        if self.error:
            return err
        if name == "getUnsettledTransactionListRequest":
            return _ok(transactions=self._page(self.unsettled, req))
        if name == "getSettledBatchListRequest":
            return _ok(batchList=[{"batchId": b, "settlementState": "settledSuccessfully"}
                                  for b in self.batches])
        if name == "getTransactionListRequest":
            return _ok(transactions=self._page(self.batches[req["batchId"]], req))
        if name == "getTransactionDetailsRequest":
            if req["transId"] in self.fail_details:
                return err
            return _ok(transaction=self.details[req["transId"]])
        raise AssertionError(name)


def _utc(days=0):
    from datetime import datetime, timedelta, timezone
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _txn(tid, status, amount, invoice="3144", last="Test", submitted=None):
    return {"transId": tid, "transactionStatus": status, "settleAmount": amount,
            "invoiceNumber": invoice, "firstName": "Jane", "lastName": last,
            "submitTimeUTC": submitted or _utc()}


def _import_app():
    """Import app.py. Skip only when the one known cause, a missing API key, stops it;
    any other import error fails the test."""
    try:
        import app
    except Exception as e:  # noqa: BLE001
        if "API key configured" in str(e):
            pytest.skip(f"app import needs the fake keys: {e}")
        raise
    return app


@pytest.fixture(autouse=True)
def _clear_batch_cache():
    spc._BATCH_CACHE.clear()
    yield
    spc._BATCH_CACHE.clear()


@pytest.fixture
def cx():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    orders.init_orders_table(c)
    op.ensure_table(c)
    return c


def _order(cx, ref="1040", cart="3144", total=8300, **extra):
    oid = orders.upsert_order(cx, source="groovekart", external_ref=ref,
                              email="jane@example.com", name="Jane Test",
                              total_cents=total)
    orders.set_order_store_cart(cx, "groovekart", ref, cart)
    for k, v in extra.items():
        cx.execute(f"UPDATE orders SET {k}=? WHERE id=?", (v, oid))
    cx.commit()
    return oid


def _run(cx, an, **kw):
    kw.setdefault("environ", ON)
    return spc.run(cx, an_post=an, auth=AUTH, **kw)


def _payments(cx, oid):
    return [r for r in op.list_payments(cx, oid) if r["kind"] == "payment"]


# ── the webhook keeps the cart number ───────────────────────────────────────────

def test_webhook_stores_cart_number(monkeypatch, tmp_path):
    app = _import_app()
    db_path = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", db_path)
    monkeypatch.setattr(app, "_record_webhook_debug", lambda *a, **k: None)
    monkeypatch.setattr(app, "ghl_onboard_contact", lambda **k: {"contact_id": None})
    monkeypatch.setattr(app, "_log_inbound_lead", lambda *a, **k: None)
    monkeypatch.setattr(app, "_attribute_conversion_by_email", lambda *a, **k: None)
    monkeypatch.setattr(app, "_stock_groovekart_arrival", lambda *a, **k: None)
    monkeypatch.setattr(app, "_send_kloud_order_instructions", lambda *a, **k: None)
    monkeypatch.setattr(app, "_notify_store_order", lambda *a, **k: None)

    def ingest(**k):
        c = sqlite3.connect(db_path)
        orders.init_orders_table(c)
        orders.upsert_order(c, source=k["source"], external_ref=k["external_ref"],
                            email=k["email"], total_cents=k["total_cents"])
        c.close()
    monkeypatch.setattr(app, "_ingest_order", ingest)

    payload = json.loads(FIXTURE.read_text())
    r = app.app.test_client().post("/webhook/groovekart", json=payload)
    assert r.status_code == 200
    c = sqlite3.connect(db_path)
    row = c.execute("SELECT external_ref, store_cart_id FROM orders").fetchone()
    assert row == (str(payload["id"]), payload["id_cart"])


# ── matching ────────────────────────────────────────────────────────────────────

def test_exact_captured_charge_marks_paid(cx):
    oid = _order(cx)
    res = _run(cx, FakeAN(unsettled=[_txn("81951435920", spc.CAPTURED, 83.0)]))
    pays = _payments(cx, oid)
    assert len(pays) == 1
    assert pays[0]["external_ref"] == "authnet:81951435920"
    assert pays[0]["method"] == "Authorize.net" and pays[0]["amount_cents"] == 8300
    o = orders.get_order(cx, oid)
    assert o["pay_status"] == "paid" and o["status"] == "new"
    assert [r["order_id"] for r in res["recorded"]] == [oid]


def test_settled_charge_marks_paid(cx):
    oid = _order(cx)
    an = FakeAN(batches={"B1": [_txn("900", spc.SETTLED, "83.00")]})
    _run(cx, an)
    assert [p["external_ref"] for p in _payments(cx, oid)] == ["authnet:900"]
    assert orders.get_order(cx, oid)["pay_status"] == "paid"


def test_second_run_adds_no_second_row(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("901", spc.CAPTURED, 83)],
                details={"901": _txn("901", spc.CAPTURED, 83)})
    _run(cx, an)
    # Make the order look unpaid again, as if the projection had been lost, so the
    # second pass really reaches the match and add_payment's dedup.
    cx.execute("UPDATE orders SET pay_status='unpaid' WHERE id=?", (oid,))
    cx.commit()
    _run(cx, an)
    assert len(_payments(cx, oid)) == 1


def test_amount_mismatch_left_alone_and_listed(cx):
    oid = _order(cx)
    res = _run(cx, FakeAN(unsettled=[_txn("902", spc.CAPTURED, 82.99)]))
    assert _payments(cx, oid) == []
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    assert res["left_alone"][0]["order_id"] == oid
    assert "differs" in res["left_alone"][0]["reason"]


def test_two_charges_left_alone(cx):
    oid = _order(cx)
    res = _run(cx, FakeAN(unsettled=[_txn("903", spc.CAPTURED, 83)],
                          batches={"B1": [_txn("904", spc.SETTLED, 83)]}))
    assert _payments(cx, oid) == []
    assert "2 charges" in res["left_alone"][0]["reason"]


def test_refund_on_cart_left_alone(cx):
    oid = _order(cx)
    res = _run(cx, FakeAN(batches={"B1": [_txn("905", spc.SETTLED, 83),
                                          _txn("906", "refundSettledSuccessfully", 83)]}))
    assert _payments(cx, oid) == []
    assert "refund" in res["left_alone"][0]["reason"]


def test_voided_duplicate_beside_one_capture_still_matches(cx):
    oid = _order(cx)
    _run(cx, FakeAN(unsettled=[_txn("907", "voided", 83), _txn("908", spc.CAPTURED, 83)]))
    assert [p["external_ref"] for p in _payments(cx, oid)] == ["authnet:908"]


def test_captured_then_settled_stops_rechecking(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("909", spc.CAPTURED, 83)],
                details={"909": _txn("909", spc.SETTLED, 83)})
    _run(cx, an)
    res = _run(cx, an)
    assert res["settled"] == [{"order_id": oid, "trans_id": "909"}]
    an.calls.clear()
    _run(cx, an)
    assert "getTransactionDetailsRequest" not in an.calls


# ── a void after the order was marked paid ──────────────────────────────────────

def _paid_then_voided(cx, sent_mail_search=None, **order_extra):
    oid = _order(cx, **order_extra)
    cards = []
    an = FakeAN(unsettled=[_txn("910", spc.CAPTURED, 83)],
                details={"910": _txn("910", spc.CAPTURED, 83)})
    _run(cx, an, card=lambda *a: cards.append(a) or True)
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    an.details["910"] = _txn("910", "voided", 83)
    res = _run(cx, an, card=lambda *a: cards.append(a) or True,
               sent_mail_search=sent_mail_search)
    return oid, res, cards


def test_void_after_paid_voids_payment_sets_unpaid_posts_card(cx):
    oid, res, cards = _paid_then_voided(cx)
    pays = _payments(cx, oid)
    assert len(pays) == 1 and pays[0]["status"] == "void"
    o = orders.get_order(cx, oid)
    assert o["pay_status"] == "unpaid" and o["paid_cents"] == 0
    assert len(cards) == 1
    title, body, key = cards[0]
    assert key == "store-paid-capture:reversed:910"
    assert "voided" in title and f"#{oid}" in title
    assert res["reversed"][0]["order_reads"] == "unpaid"


def test_card_with_tracking_found_never_says_unshipped(cx):
    oid, res, cards = _paid_then_voided(cx, tracking_number="9405530109355633624946")
    _, body, _ = cards[0]
    assert "9405530109355633624946" in body
    assert "Shipping record found" in body
    for phrase in ("unshipped", "not shipped", "should be shipped", "please ship"):
        assert phrase not in body.lower()


def test_card_without_tracking_says_no_tracking_found_and_where(cx):
    searched = []
    oid, res, cards = _paid_then_voided(
        cx, sent_mail_search=lambda email, since: searched.append(email) or
        {"mailbox": "support@example.com", "messages": []})
    _, body, _ = cards[0]
    assert "No tracking number found" in body
    assert "tracking number and label fields" in body
    assert "shipment records" in body
    assert "Sent mail to jane@example.com" in body
    assert "support@example.com" in body
    assert searched == ["jane@example.com"]
    assert "not shipped" not in body.lower() and "unshipped" not in body.lower()


def test_card_names_sent_mail_as_unchecked_when_no_search(cx):
    _, _, cards = _paid_then_voided(cx)
    assert "Sent mail was not checked" in cards[0][1]


def test_tracking_in_shipments_table_is_found(cx):
    from dashboard import tracking
    tracking.init_tracking_schema(cx)
    cx.execute("INSERT INTO shipments (tracking_number, linked_order_ids) VALUES (?,?)",
               ("9400111", json.dumps([1])))
    cx.commit()
    oid = _order(cx)
    assert oid == 1
    chk = spc.shipping_check(cx, orders.get_order(cx, oid))
    assert "9400111" in chk["text"] and chk["found"]


# ── the gate and failures ───────────────────────────────────────────────────────

def test_flag_off_does_nothing(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("911", spc.CAPTURED, 83)])
    for env in ({}, {spc.FLAG: ""}, {spc.FLAG: "0"}, {spc.FLAG: "false"}):
        res = spc.run(cx, an_post=an, auth=AUTH, environ=env)
        assert res["ran"] is False
    assert an.calls == []
    assert _payments(cx, oid) == []


def test_authnet_error_is_reported_and_writes_nothing(cx):
    oid = _order(cx)
    res = _run(cx, FakeAN(error=True))
    assert any("E00007" in e for e in res["errors"])
    assert _payments(cx, oid) == []
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    assert cx.execute("SELECT COUNT(*) FROM authnet_capture_watch").fetchone()[0] == 0


def test_authnet_error_on_recheck_changes_nothing(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("912", spc.CAPTURED, 83)],
                details={"912": _txn("912", spc.CAPTURED, 83)})
    _run(cx, an)
    an.error = True
    res = _run(cx, an)
    assert res["errors"]
    assert [p["status"] for p in _payments(cx, oid)] == ["active"]
    assert orders.get_order(cx, oid)["pay_status"] == "paid"


def test_missing_credentials_are_reported(cx, monkeypatch):
    from dashboard import money
    monkeypatch.setattr(money, "AN_LOGIN", "", raising=False)
    oid = _order(cx)
    res = spc.run(cx, an_post=FakeAN(), environ=ON)
    assert any("credentials" in e for e in res["errors"])
    assert _payments(cx, oid) == []


def test_second_worker_skips_while_lease_held(cx):
    spc.ensure_tables(cx)
    assert spc._claim_lease(cx, "worker-a", spc._now())
    res = _run(cx, FakeAN())
    assert res["skipped"] == "another worker holds the run"


def test_old_orders_without_cart_are_not_touched(cx):
    oid = orders.upsert_order(cx, source="groovekart", external_ref="1034",
                              total_cents=19291)
    an = FakeAN(unsettled=[_txn("913", spc.CAPTURED, "192.91", invoice="1915")])
    _run(cx, an)
    assert _payments(cx, oid) == [] and an.calls == []


def test_scheduler_job_is_a_no_op_with_flag_absent(monkeypatch):
    app = _import_app()
    monkeypatch.delenv(spc.FLAG, raising=False)

    def boom(*a, **k):
        raise AssertionError("must not run")
    monkeypatch.setattr(spc, "run", boom)
    app._run_store_paid_capture()


# ── review round findings (15 Dec 2026) ─────────────────────────────────────────

def _cards():
    got = []

    def card(title, body, key):
        got.append((title, body, key))
        return True
    return got, card


def test_1_payment_voided_by_a_person_is_never_recorded_again(cx):
    oid = _order(cx)
    an = FakeAN(batches={"B1": [_txn("920", spc.SETTLED, 83)]})
    _run(cx, an)
    pid = _payments(cx, oid)[0]["id"]
    op.void(cx, pid, "entered by mistake")
    cx.execute("UPDATE orders SET pay_status='unpaid' WHERE id=?", (oid,))
    cx.commit()
    res = _run(cx, an)
    assert [p["status"] for p in _payments(cx, oid)] == ["void"]
    assert any("920" in r["reason"] for r in res["left_alone"])


def test_1_reversed_watch_is_never_recorded_again(cx):
    # The unsettled list can still show the charge as captured after the details
    # read says voided. The reversed transaction must not be recorded a second time.
    oid, _, _ = _paid_then_voided(cx)
    an = FakeAN(unsettled=[_txn("910", spc.CAPTURED, 83)])
    _run(cx, an)
    assert [p["status"] for p in _payments(cx, oid)] == ["void"]
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"


@pytest.mark.parametrize("change", [
    "UPDATE orders SET total_cents=9000 WHERE id=?",
    "UPDATE orders SET store_cart_id='9999' WHERE id=?",
    "UPDATE orders SET status='cancelled' WHERE id=?",
    "UPDATE orders SET superseded_by_order_id=77 WHERE id=?",
    "UPDATE orders SET pay_status='claimed' WHERE id=?",
])
def test_2_order_changed_after_the_snapshot_is_left_alone(cx, monkeypatch, change):
    oid = _order(cx)
    real = spc._candidates

    def stale(c, since):
        rows = real(c, since)
        c.execute(change, (oid,))
        c.commit()
        return rows
    monkeypatch.setattr(spc, "_candidates", stale)
    res = _run(cx, FakeAN(unsettled=[_txn("921", spc.CAPTURED, 83)]))
    assert _payments(cx, oid) == []
    assert any(r["order_id"] == oid and "changed" in r["reason"] for r in res["left_alone"])


def test_2_payment_added_after_the_snapshot_is_left_alone(cx, monkeypatch):
    oid = _order(cx)
    real = spc._candidates

    def stale(c, since):
        rows = real(c, since)
        op.add_payment(c, oid, 1000, "Zelle")
        return rows
    monkeypatch.setattr(spc, "_candidates", stale)
    _run(cx, FakeAN(unsettled=[_txn("922", spc.CAPTURED, 83)]))
    assert [p["method"] for p in _payments(cx, oid)] == ["Zelle"]


def test_3_two_orders_sharing_a_cart_are_both_left_alone(cx):
    a = _order(cx, ref="1040")
    b = _order(cx, ref="1041")
    res = _run(cx, FakeAN(unsettled=[_txn("923", spc.CAPTURED, 83)]))
    assert _payments(cx, a) == [] and _payments(cx, b) == []
    listed = {r["order_id"] for r in res["left_alone"] if "share" in r["reason"]}
    assert listed == {a, b}


def test_4_truncated_paging_matches_nothing_and_is_not_cached(cx, monkeypatch):
    monkeypatch.setattr(spc, "PAGE", 2)
    monkeypatch.setattr(spc, "MAX_PAGES", 2)
    oid = _order(cx)
    filler = [_txn(f"x{i}", spc.SETTLED, 1, invoice=f"9{i}") for i in range(4)]
    an = FakeAN(batches={"B1": filler + [_txn("924", spc.SETTLED, 83)]})
    res = _run(cx, an)
    assert _payments(cx, oid) == []
    assert any("incomplete" in e for e in res["errors"])
    assert "B1" not in spc._BATCH_CACHE


def test_4_paging_reads_every_page_when_complete(cx, monkeypatch):
    monkeypatch.setattr(spc, "PAGE", 2)
    monkeypatch.setattr(spc, "MAX_PAGES", 5)
    oid = _order(cx)
    filler = [_txn(f"x{i}", spc.SETTLED, 1, invoice=f"9{i}") for i in range(4)]
    an = FakeAN(batches={"B1": filler + [_txn("925", spc.SETTLED, 83)]})
    _run(cx, an)
    assert [p["external_ref"] for p in _payments(cx, oid)] == ["authnet:925"]
    assert "B1" in spc._BATCH_CACHE


@pytest.mark.parametrize("last", ["Other", ""])
def test_5_payer_last_name_must_match_the_order(cx, last):
    # Name differs and the charge's details match nothing on the order: left alone.
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("926", spc.CAPTURED, 83, last=last)],
                details={"926": {"transId": "926", "billTo": {"zip": "10001"},
                                 "customer": {"email": "someone@example.com"}}})
    res = _run(cx, an)
    assert _payments(cx, oid) == []
    assert any("name" in r["reason"] for r in res["left_alone"])


def test_5_payer_last_name_match_ignores_case(cx):
    oid = _order(cx)
    _run(cx, FakeAN(unsettled=[_txn("927", spc.CAPTURED, 83, last="TEST")]))
    assert len(_payments(cx, oid)) == 1


def test_6_newly_paid_order_with_tracking_posts_a_card(cx):
    oid = _order(cx, tracking_number="9405530109355633624946")
    got, card = _cards()
    _run(cx, FakeAN(unsettled=[_txn("928", spc.CAPTURED, 83)]), card=card)
    assert len(_payments(cx, oid)) == 1
    assert len(got) == 1
    title, body, key = got[0]
    assert "9405530109355633624946" in body and key == f"store-paid-capture:shipped:{oid}"
    assert "unshipped" not in body.lower() and "not shipped" not in body.lower()


def test_6_newly_paid_order_without_tracking_posts_no_card(cx):
    _order(cx)
    got, card = _cards()
    _run(cx, FakeAN(unsettled=[_txn("929", spc.CAPTURED, 83)]), card=card)
    assert got == []


def test_6_failed_card_falls_back_to_an_order_note(cx):
    oid = _order(cx, tracking_number="9405530109355633624946")

    def broken(*a):
        raise RuntimeError("todos down")
    _run(cx, FakeAN(unsettled=[_txn("930", spc.CAPTURED, 83)]), card=broken)
    assert "9405530109355633624946" in (orders.get_order(cx, oid)["notes"] or "")


def test_7_one_failing_watch_does_not_stop_the_others(cx):
    a = _order(cx, ref="1040", cart="3144")
    b = _order(cx, ref="1041", cart="3145")
    an = FakeAN(unsettled=[_txn("931", spc.CAPTURED, 83, invoice="3144"),
                           _txn("932", spc.CAPTURED, 83, invoice="3145")],
                details={"931": _txn("931", spc.CAPTURED, 83, invoice="3144"),
                         "932": _txn("932", spc.CAPTURED, 83, invoice="3145")})
    _run(cx, an)
    an.fail_details = {"931"}
    an.details["932"] = _txn("932", spc.SETTLED, 83, invoice="3145")
    res = _run(cx, an)
    assert res["settled"] == [{"order_id": b, "trans_id": "932"}]
    assert any("931" in e for e in res["errors"])
    assert orders.get_order(cx, a)["pay_status"] == "paid"


def test_7_three_failed_passes_post_one_card_a_day(cx):
    _order(cx)
    got, card = _cards()
    an = FakeAN(error=True)
    for _ in range(2):
        _run(cx, an, card=card)
    assert got == []
    _run(cx, an, card=card)
    _run(cx, an, card=card)
    keys = {k for _, _, k in got}
    assert len(keys) == 1 and next(iter(keys)).startswith("store-paid-capture:failing:")
    an.error = False
    _run(cx, an, card=card)
    assert cx.execute("SELECT consecutive_failures FROM job_health WHERE job=?",
                      (spc.JOB,)).fetchone()[0] == 0


class _TxnTracker:
    """A connection that counts any statement, SELECT included, as opening a
    transaction until commit or rollback, as Postgres does. SQLite opens none for a
    SELECT, so sqlite3's own in_transaction cannot show this."""

    def __init__(self, raw):
        self._raw = raw
        self.open = False

    def execute(self, *a):
        self.open = True
        return self._raw.execute(*a)

    def commit(self):
        self.open = False
        return self._raw.commit()

    def rollback(self):
        self.open = False
        return self._raw.rollback()

    def __getattr__(self, name):
        return getattr(self._raw, name)


def test_8_no_open_transaction_during_authorize_net_calls(cx):
    oid = _order(cx, cart="3144")
    _order(cx, ref="1041", cart="3145")
    an = FakeAN(unsettled=[_txn("933", spc.CAPTURED, 83),
                           _txn("936", spc.CAPTURED, 83, invoice="3145")],
                details={"933": _txn("933", spc.CAPTURED, 83),
                         "936": _txn("936", spc.CAPTURED, 83, invoice="3145")})
    _run(cx, an)
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    tracked = _TxnTracker(cx)
    seen = []
    an.on_call = lambda name: seen.append((name, tracked.open))
    _order(cx, ref="1042", cart="3146")
    an.unsettled.append(_txn("937", spc.CAPTURED, 83, invoice="3146"))
    spc.run(tracked, an_post=an, auth=AUTH, environ=ON)
    assert seen and [s for s in seen if s[1]] == []


def test_9_lost_lease_stops_writes(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("934", spc.CAPTURED, 83)])

    def steal(name):
        cx.execute("UPDATE job_leases SET holder='other-worker' WHERE job=?", (spc.JOB,))
        cx.commit()
    an.on_call = steal
    res = _run(cx, an)
    assert _payments(cx, oid) == []
    assert any("lease" in e for e in res["errors"])


def test_10_failed_reversal_card_is_retried_next_pass(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("935", spc.CAPTURED, 83)],
                details={"935": _txn("935", spc.CAPTURED, 83)})
    _run(cx, an)
    an.details["935"] = _txn("935", "voided", 83)

    def broken(*a):
        raise RuntimeError("todos down")
    _run(cx, an, card=broken)
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    got, card = _cards()
    _run(cx, an, card=card)
    assert len(got) == 1
    body = got[0][1]
    assert "was voided" in body and "set back to unpaid" in body
    got.clear()
    _run(cx, an, card=card)
    assert got == []


def _mail(*messages):
    return lambda email, since: {"mailbox": "support@example.com",
                                 "messages": list(messages)}


def _ms(dt):
    return int(dt.timestamp() * 1000)


def test_11_sent_mail_needs_a_tracking_number_dated_after_the_order(cx):
    from datetime import datetime, timedelta, timezone
    oid = _order(cx)
    o = orders.get_order(cx, oid)
    made = datetime.fromisoformat(o["created_at"])
    after, before = _ms(made + timedelta(hours=2)), _ms(made - timedelta(days=2))
    words = {"subject": "Your order has shipped", "text": "It is on its way", "date_ms": after}
    old = {"subject": "Tracking", "text": "USPS 9405530109355633624946", "date_ms": before}
    assert spc.shipping_check(cx, o, _mail(words, old))["found"] == []
    good = {"subject": "Tracking", "text": "USPS 9405530109355633624946", "date_ms": after}
    chk = spc.shipping_check(cx, o, _mail(good))
    assert any("9405530109355633624946" in f for f in chk["found"])
    assert "support@example.com" in chk["text"]
    ups = {"subject": "UPS", "text": "1Z999AA10123456784", "date_ms": after}
    assert spc.shipping_check(cx, o, _mail(ups))["found"]


def test_12_settled_batch_window_is_at_most_31_days(cx):
    from datetime import datetime
    _order(cx)
    an = FakeAN()
    _run(cx, an, environ={spc.FLAG: "1", spc.LOOKBACK_FLAG: "31"})
    req = next(r for n, r in an.requests if n == "getSettledBatchListRequest")
    first = datetime.strptime(req["firstSettlementDate"], "%Y-%m-%dT%H:%M:%SZ")
    last = datetime.strptime(req["lastSettlementDate"], "%Y-%m-%dT%H:%M:%SZ")
    assert (last - first).total_seconds() <= 31 * 86400


def test_14_set_unpaid_reports_only_a_real_change(cx):
    oid = _order(cx)
    assert spc._set_unpaid(cx, oid) is False      # already unpaid: nothing changed


def test_14_reversal_card_lists_what_was_not_reversed(cx):
    _, _, cards = _paid_then_voided(cx)
    body = cards[0][1].lower()
    for word in ("stock", "ebook", "receipt", "points", "membership"):
        assert word in body


def test_14_webhook_without_store_order_id_sets_no_cart(monkeypatch, tmp_path):
    app = _import_app()
    db_path = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", db_path)
    for name in ("_record_webhook_debug", "_log_inbound_lead", "_attribute_conversion_by_email",
                 "_stock_groovekart_arrival", "_send_kloud_order_instructions",
                 "_notify_store_order"):
        monkeypatch.setattr(app, name, lambda *a, **k: None)
    monkeypatch.setattr(app, "ghl_onboard_contact", lambda **k: {"contact_id": None})

    def ingest(**k):
        c = sqlite3.connect(db_path)
        orders.init_orders_table(c)
        orders.upsert_order(c, source=k["source"], external_ref=k["external_ref"],
                            email=k["email"], total_cents=k["total_cents"])
        c.close()
    monkeypatch.setattr(app, "_ingest_order", ingest)
    payload = json.loads(FIXTURE.read_text())
    payload.pop("id")
    payload.pop("order_id", None)
    assert app.app.test_client().post("/webhook/groovekart", json=payload).status_code == 200
    c = sqlite3.connect(db_path)
    assert c.execute("SELECT store_cart_id FROM orders").fetchone() == (None,)


def test_11_app_sent_mail_helper_keeps_only_sent_messages_to_the_customer(monkeypatch):
    app = _import_app()
    from dashboard import inbox

    class Svc:
        def users(self):
            return self

        def getProfile(self, userId):
            return self

        def execute(self):
            return {"emailAddress": "support@example.com"}
    queries = []
    monkeypatch.setattr(inbox, "_get_gmail_service", lambda: Svc())
    monkeypatch.setattr(inbox, "list_threads",
                        lambda query, **k: queries.append(query) or [{"id": "t1"}])
    monkeypatch.setattr(inbox, "get_thread", lambda tid: {"messages": [
        {"labels": ["SENT"], "to": "Jane <jane@example.com>", "subject": "Tracking",
         "body_clean": "USPS 9405530109355633624946", "internal_date_ms": 5},
        {"labels": ["INBOX"], "to": "support@example.com", "subject": "Re: order",
         "body_clean": "9405530109355633624946", "internal_date_ms": 6},
        {"labels": ["SENT"], "to": "someone@example.com", "subject": "Other",
         "body_clean": "9405530109355633624946", "internal_date_ms": 7}]})
    res = app._store_paid_sent_mail("jane@example.com", "2026-12-04T10:00:00+00:00")
    assert res["mailbox"] == "support@example.com"
    assert [m["date_ms"] for m in res["messages"]] == [5]
    assert queries[0].startswith("in:sent to:jane@example.com")



# ── round 3 findings (15 Dec 2026) ──────────────────────────────────────────────

def _spouse(cx, details, **order_extra):
    oid = _order(cx, **order_extra)
    an = FakeAN(unsettled=[_txn("940", spc.CAPTURED, 83, last="Partner")],
                details={"940": details} if details is not None else {},
                fail_details=() if details is not None else {"940"})
    return oid, an, _run(cx, an)


def test_A_spouse_card_matches_on_billing_zip(cx):
    oid, _, _ = _spouse(cx, {"transId": "940", "billTo": {"zip": "96720-1234"},
                             "customer": {"email": "partner@example.com"}})
    cx.execute("UPDATE orders SET address_json=? WHERE id=?",
               (json.dumps({"zip": "96720"}), oid))
    cx.commit()
    assert _payments(cx, oid) == []          # address was set after the first pass
    cx.execute("DELETE FROM authnet_capture_watch")
    cx.commit()
    _run(cx, FakeAN(unsettled=[_txn("940", spc.CAPTURED, 83, last="Partner")],
                    details={"940": {"transId": "940", "billTo": {"zip": "96720-1234"},
                                     "customer": {"email": "partner@example.com"}}}))
    assert [p["external_ref"] for p in _payments(cx, oid)] == ["authnet:940"]


def test_A_spouse_card_matches_on_customer_email(cx):
    oid, _, _ = _spouse(cx, {"transId": "940", "billTo": {"zip": "10001"},
                             "customer": {"email": "JANE@example.com"}})
    assert [p["external_ref"] for p in _payments(cx, oid)] == ["authnet:940"]


def test_A_spouse_card_unreadable_details_left_alone(cx):
    oid, _, res = _spouse(cx, None)
    assert _payments(cx, oid) == []
    assert any("details" in r["reason"] for r in res["left_alone"])
    assert any("940" in e for e in res["errors"])


def test_A_name_match_reads_no_details(cx):
    _order(cx)
    an = FakeAN(unsettled=[_txn("941", spc.CAPTURED, 83)])
    _run(cx, an)
    assert "getTransactionDetailsRequest" not in an.calls


def test_1_a_failing_watch_is_listed_and_counted_not_raised(cx, monkeypatch):
    a = _order(cx, ref="1040", cart="3144")
    b = _order(cx, ref="1041", cart="3145")
    an = FakeAN(unsettled=[_txn("942", spc.CAPTURED, 83, invoice="3144"),
                           _txn("943", spc.CAPTURED, 83, invoice="3145")],
                details={"942": _txn("942", spc.CAPTURED, 83, invoice="3144"),
                         "943": _txn("943", spc.CAPTURED, 83, invoice="3145")})
    _run(cx, an)
    an.details["942"] = _txn("942", "voided", 83, invoice="3144")
    an.details["943"] = _txn("943", spc.SETTLED, 83, invoice="3145")

    def broken(*a, **k):
        raise RuntimeError("void failed")
    monkeypatch.setattr(op, "void", broken)
    res = _run(cx, an)
    assert any("void failed" in e for e in res["errors"])
    assert res["settled"] == [{"order_id": b, "trans_id": "943"}]
    assert cx.execute("SELECT consecutive_failures FROM job_health WHERE job=?",
                      (spc.JOB,)).fetchone()[0] == 1


def test_2_card_retry_does_not_undo_a_later_hand_payment(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("944", spc.CAPTURED, 83)],
                details={"944": _txn("944", spc.CAPTURED, 83)})
    _run(cx, an)
    an.details["944"] = _txn("944", "voided", 83)

    def broken(*a):
        raise RuntimeError("todos down")
    _run(cx, an, card=broken)
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    # Marked paid by hand on the order row, the way money entered order 358.
    orders.mark_order_paid_keep_status(cx, oid, method="Zelle", amount_cents=8300)
    got, card = _cards()
    _run(cx, an, card=card)
    assert len(got) == 1
    o = orders.get_order(cx, oid)
    assert o["pay_status"] == "paid" and o["pay_method"] == "Zelle"


@pytest.mark.parametrize("failed", ["settlementError", "expired", "failedReview",
                                    "generalError", "communicationError", "returnedItem",
                                    "chargeback"])
def test_3_failed_collection_is_reversed_like_a_void(cx, failed):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("945", spc.CAPTURED, 83)],
                details={"945": _txn("945", spc.CAPTURED, 83)})
    _run(cx, an)
    an.details["945"] = _txn("945", failed, 83)
    got, card = _cards()
    _run(cx, an, card=card)
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    assert len(got) == 1 and failed in got[0][0]


def test_3_unknown_status_left_alone_with_one_card(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("946", spc.CAPTURED, 83)],
                details={"946": _txn("946", spc.CAPTURED, 83)})
    _run(cx, an)
    an.details["946"] = _txn("946", "somethingNew", 83)
    got, card = _cards()
    res = _run(cx, an, card=card)
    _run(cx, an, card=card)
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    assert any("somethingNew" in r["reason"] for r in res["left_alone"])
    assert {k for _, _, k in got} == {"store-paid-capture:unknown:946"}


def test_3_pending_settlement_keeps_watching_without_a_card(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("947", spc.CAPTURED, 83)],
                details={"947": _txn("947", spc.CAPTURED, 83)})
    _run(cx, an)
    an.details["947"] = _txn("947", "pendingFinalSettlement", 83)
    got, card = _cards()
    _run(cx, an, card=card)
    assert got == [] and orders.get_order(cx, oid)["pay_status"] == "paid"
    an.details["947"] = _txn("947", spc.SETTLED, 83)
    res = _run(cx, an, card=card)
    assert res["settled"] == [{"order_id": oid, "trans_id": "947"}]


def test_4_cart_on_any_other_live_order_is_left_alone(cx):
    paid = _order(cx, ref="1040", cart="3144")
    cx.execute("UPDATE orders SET pay_status='paid', status='delivered' WHERE id=?", (paid,))
    cx.commit()
    oid = _order(cx, ref="1050", cart="3144")
    res = _run(cx, FakeAN(unsettled=[_txn("948", spc.CAPTURED, 83)]))
    assert _payments(cx, oid) == []
    assert any(r["order_id"] == oid and "share" in r["reason"] for r in res["left_alone"])


def test_4_cart_on_a_cancelled_order_does_not_block(cx):
    gone = _order(cx, ref="1040", cart="3144")
    cx.execute("UPDATE orders SET status='cancelled' WHERE id=?", (gone,))
    cx.commit()
    oid = _order(cx, ref="1050", cart="3144")
    _run(cx, FakeAN(unsettled=[_txn("949", spc.CAPTURED, 83)]))
    assert len(_payments(cx, oid)) == 1


@pytest.mark.parametrize("text", ["USPS 9400 1118 9922 3344 5566 77",
                                  "USPS 9400-1118-9922-3344-5566-77",
                                  "UPS 1Z 999 AA1 01 2345 6784"])
def test_5_spaced_or_dashed_tracking_numbers_are_found(cx, text):
    from datetime import datetime, timedelta
    oid = _order(cx)
    o = orders.get_order(cx, oid)
    after = _ms(datetime.fromisoformat(o["created_at"]) + timedelta(hours=1))
    chk = spc.shipping_check(cx, o, _mail({"subject": "Shipped", "text": text,
                                           "date_ms": after}))
    assert chk["found"], text


def test_5_app_helper_reads_up_to_20_threads(monkeypatch):
    app = _import_app()
    from dashboard import inbox
    seen = {}
    monkeypatch.setattr(inbox, "_get_gmail_service", lambda: (_ for _ in ()).throw(
        RuntimeError("no profile")))
    monkeypatch.setattr(inbox, "list_threads",
                        lambda query, max_results, **k: seen.update(n=max_results) or [])
    app._store_paid_sent_mail("jane@example.com", "2026-12-04T10:00:00+00:00")
    assert seen["n"] == 20


@pytest.mark.parametrize("status,pack", [("new", True), ("packed", True),
                                         ("delivered", False), ("shipped", False)])
def test_6_pack_list_sentence_follows_the_real_status(cx, status, pack):
    oid = _order(cx, tracking_number="9405530109355633624946", status=status)
    got, card = _cards()
    _run(cx, FakeAN(unsettled=[_txn("950", spc.CAPTURED, 83)]), card=card)
    body = got[0][1]
    assert f"Its status is {status}" in body
    assert ("pack list" in body) is pack


def test_7_charge_already_watched_on_another_order_is_left_alone(cx):
    oid = _order(cx)
    spc.ensure_tables(cx)
    cx.execute("INSERT INTO authnet_capture_watch (trans_id, order_id, amount_cents, status, "
               "created_at) VALUES (?,?,?,?,?)", ("951", 999, 8300, spc.SETTLED, _utc()))
    cx.commit()
    res = _run(cx, FakeAN(unsettled=[_txn("951", spc.CAPTURED, 83)]))
    assert _payments(cx, oid) == []
    assert any("#999" in r["reason"] for r in res["left_alone"])


@pytest.mark.parametrize("days", [-8, 8])
def test_8_charge_far_from_the_order_date_is_left_alone(cx, days):
    oid = _order(cx)
    res = _run(cx, FakeAN(unsettled=[_txn("952", spc.CAPTURED, 83, submitted=_utc(days))]))
    assert _payments(cx, oid) == []
    assert any("days" in r["reason"] for r in res["left_alone"])


def test_8_charge_within_a_week_matches(cx):
    oid = _order(cx)
    _run(cx, FakeAN(unsettled=[_txn("953", spc.CAPTURED, 83, submitted=_utc(-6))]))
    assert len(_payments(cx, oid)) == 1


def test_8_charge_without_a_time_is_left_alone(cx):
    oid = _order(cx)
    t = _txn("954", spc.CAPTURED, 83)
    t.pop("submitTimeUTC")
    _run(cx, FakeAN(unsettled=[t]))
    assert _payments(cx, oid) == []


def test_9_order_with_empty_status_is_included(cx):
    oid = _order(cx, status="")
    _run(cx, FakeAN(unsettled=[_txn("955", spc.CAPTURED, 83)]))
    assert len(_payments(cx, oid)) == 1



# ── round 4 findings (15 Dec 2026) ──────────────────────────────────────────────

def test_r4_1_no_active_payment_from_the_charge_leaves_the_order_alone(cx):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("960", spc.CAPTURED, 83)],
                details={"960": _txn("960", spc.CAPTURED, 83)})
    _run(cx, an)
    # A person voids the card payment and marks the order paid another way.
    op.void(cx, _payments(cx, oid)[0]["id"], "paid by Zelle instead")
    orders.mark_order_paid_keep_status(cx, oid, method="Zelle", amount_cents=8300)
    an.details["960"] = _txn("960", "voided", 83)
    got, card = _cards()
    _run(cx, an, card=card)
    o = orders.get_order(cx, oid)
    assert o["pay_status"] == "paid" and o["pay_method"] == "Zelle"
    title, body, _ = got[0]
    assert "left as it is" in title
    assert "No active payment from it was found" in body
    assert "set back to unpaid" not in body
    assert "payment recorded from it was voided" not in body


def test_r4_1_card_wording_when_a_payment_was_voided(cx):
    _, _, cards = _paid_then_voided(cx)
    title, body, _ = cards[0]
    assert "set back to unpaid" in title
    assert "was voided and order" in body and "set back to unpaid" in body


def _settled_watch(cx, tid="961"):
    oid = _order(cx)
    an = FakeAN(batches={"B1": [_txn(tid, spc.SETTLED, 83)]},
                details={tid: _txn(tid, spc.SETTLED, 83)})
    _run(cx, an)
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    return oid, an


def _later(days):
    from datetime import timedelta
    return spc._now() + timedelta(days=days)


@pytest.mark.parametrize("lost", ["chargeback", "returnedItem"])
def test_r4_2_settled_charge_later_lost_is_reversed(cx, lost):
    oid, an = _settled_watch(cx)
    an.details["961"] = _txn("961", lost, 83)
    got, card = _cards()
    _run(cx, an, card=card, now=_later(2))
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    assert len(got) == 1 and lost in got[0][0]


def test_r4_2_settled_watch_is_read_at_most_once_a_day(cx):
    _, an = _settled_watch(cx)
    an.calls.clear()
    _run(cx, an, now=_later(0.5))
    assert "getTransactionDetailsRequest" not in an.calls
    _run(cx, an, now=_later(1.5))
    assert an.calls.count("getTransactionDetailsRequest") == 1
    an.calls.clear()
    _run(cx, an, now=_later(1.6))
    assert "getTransactionDetailsRequest" not in an.calls


def test_r4_2_settled_watch_stops_after_120_days(cx):
    _, an = _settled_watch(cx)
    an.calls.clear()
    _run(cx, an, now=_later(121))
    assert "getTransactionDetailsRequest" not in an.calls


def test_r4_3_lost_shipping_warning_is_retried(cx, monkeypatch):
    oid = _order(cx, tracking_number="9405530109355633624946")

    def broken(*a, **k):
        raise RuntimeError("down")
    real_note = spc._note_on_order
    monkeypatch.setattr(spc, "_note_on_order", broken)
    an = FakeAN(unsettled=[_txn("962", spc.CAPTURED, 83)],
                details={"962": _txn("962", spc.CAPTURED, 83)})
    _run(cx, an, card=broken)
    assert len(_payments(cx, oid)) == 1
    assert cx.execute("SELECT ship_check_pending FROM authnet_capture_watch "
                      "WHERE trans_id='962'").fetchone()[0] == 1
    monkeypatch.setattr(spc, "_note_on_order", real_note)
    got, card = _cards()
    _run(cx, an, card=card)
    assert len(got) == 1 and "9405530109355633624946" in got[0][1]
    assert cx.execute("SELECT ship_check_pending FROM authnet_capture_watch "
                      "WHERE trans_id='962'").fetchone()[0] == 0
    got.clear()
    _run(cx, an, card=card)
    assert got == []


def test_r4_4_lease_or_table_failure_is_counted_not_raised(cx, monkeypatch):
    spc.ensure_tables(cx)

    def broken(*a, **k):
        raise RuntimeError("lease table locked")
    monkeypatch.setattr(spc, "_claim_lease", broken)
    res = _run(cx, FakeAN())
    assert any("lease table locked" in e for e in res["errors"])
    assert cx.execute("SELECT consecutive_failures FROM job_health WHERE job=?",
                      (spc.JOB,)).fetchone()[0] == 1


def test_r4_5_one_order_raising_does_not_stop_the_others(cx, monkeypatch):
    a = _order(cx, ref="1040", cart="3144")
    b = _order(cx, ref="1041", cart="3145")
    real = spc._match

    def flaky(c, order, *rest):
        if order["id"] == a:
            raise RuntimeError("bad order")
        return real(c, order, *rest)
    monkeypatch.setattr(spc, "_match", flaky)
    res = _run(cx, FakeAN(unsettled=[_txn("963", spc.CAPTURED, 83, invoice="3144"),
                                     _txn("964", spc.CAPTURED, 83, invoice="3145")]))
    assert any(f"order #{a}" in e and "bad order" in e for e in res["errors"])
    assert _payments(cx, a) == [] and len(_payments(cx, b)) == 1


def test_r4_6_cart_on_an_order_from_another_source_blocks(cx):
    other = orders.upsert_order(cx, source="manual", external_ref="M-1", total_cents=8300)
    cx.execute("UPDATE orders SET store_cart_id='3144' WHERE id=?", (other,))
    cx.commit()
    oid = _order(cx)
    res = _run(cx, FakeAN(unsettled=[_txn("965", spc.CAPTURED, 83)]))
    assert _payments(cx, oid) == []
    assert any(r["order_id"] == oid and f"#{other}" in r["reason"] for r in res["left_alone"])


# ── round 5 findings (15 Dec 2026) ──────────────────────────────────────────────

def _watch(cx, tid):
    cx.row_factory = sqlite3.Row
    r = cx.execute("SELECT * FROM authnet_capture_watch WHERE trans_id=?", (tid,)).fetchone()
    return dict(r) if r else None


def test_r5_1_reversal_interrupted_after_the_void_is_finished_next_pass(cx, monkeypatch):
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn("970", spc.CAPTURED, 83)],
                details={"970": _txn("970", spc.CAPTURED, 83)})
    _run(cx, an)
    an.details["970"] = _txn("970", "voided", 83)
    real = spc._set_unpaid
    calls = []

    def once(c, order_id):
        calls.append(order_id)
        if len(calls) == 1:
            raise RuntimeError("killed mid-reversal")
        return real(c, order_id)
    monkeypatch.setattr(spc, "_set_unpaid", once)
    got, card = _cards()
    res = _run(cx, an, card=card)
    assert any("killed mid-reversal" in e for e in res["errors"])
    assert [p["status"] for p in _payments(cx, oid)] == ["void"]
    assert _watch(cx, "970")["reversal_done"] == "voiding"
    _run(cx, an, card=card)
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    assert _watch(cx, "970")["reversal_done"] == "voided,unpaid"
    assert len(got) == 1 and "set back to unpaid" in got[0][0]


def test_r5_2_failed_reads_back_off(cx):
    _, an = _settled_watch(cx)
    an.fail_details = {"961"}
    base = _later(2)
    from datetime import timedelta

    def reads(at):
        an.calls.clear()
        _run(cx, an, now=at)
        return an.calls.count("getTransactionDetailsRequest")
    assert reads(base) == 1
    assert reads(base + timedelta(minutes=15)) == 0
    assert reads(base + timedelta(minutes=61)) == 1
    assert reads(base + timedelta(minutes=61 + 61)) == 0          # now 2 hours
    assert reads(base + timedelta(minutes=61 + 121)) == 1
    w = _watch(cx, "961")
    assert w["read_failures"] == 3
    an.fail_details = set()
    assert reads(base + timedelta(days=3)) == 1
    assert _watch(cx, "961")["read_failures"] == 0


def test_r5_2_backoff_is_capped_at_a_day(cx):
    spc.ensure_tables(cx)
    assert spc._backoff(1) == 3600 and spc._backoff(2) == 7200
    assert spc._backoff(10) == 86400


def _pending_marker(cx, tid="971"):
    """A recorded charge whose shipping warning could not be posted or noted."""
    oid = _order(cx, tracking_number="9405530109355633624946")
    an = FakeAN(unsettled=[_txn(tid, spc.CAPTURED, 83)],
                details={tid: _txn(tid, spc.CAPTURED, 83)})
    import dashboard.store_paid_capture as m
    real = m._note_on_order

    def broken(*a, **k):
        raise RuntimeError("down")
    m._note_on_order = broken
    try:
        _run(cx, an, card=broken)
    finally:
        m._note_on_order = real
    assert _watch(cx, tid)["ship_check_pending"] == 1
    return oid, an


def test_r5_3_retry_skips_card_when_payment_voided_since(cx):
    oid, an = _pending_marker(cx)
    op.void(cx, _payments(cx, oid)[0]["id"], "refunded by hand")
    got, card = _cards()
    _run(cx, an, card=card)
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert _watch(cx, "971")["ship_check_pending"] == 0


def test_r5_3_retry_skips_card_when_order_cancelled(cx):
    oid, an = _pending_marker(cx)
    cx.execute("UPDATE orders SET status='cancelled' WHERE id=?", (oid,))
    cx.commit()
    got, card = _cards()
    _run(cx, an, card=card)
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert _watch(cx, "971")["ship_check_pending"] == 0


def test_r5_3_retry_waits_when_the_status_read_failed(cx):
    oid, an = _pending_marker(cx)
    an.fail_details = {"971"}
    got, card = _cards()
    _run(cx, an, card=card)
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert _watch(cx, "971")["ship_check_pending"] == 1


def test_r5_4_postgres_adds_columns_with_if_not_exists(monkeypatch):
    sql = []

    class PgCx:
        backend = "postgres"

        def execute(self, q, params=()):
            sql.append(q)

            class R:
                rowcount = 0

                def fetchone(self):
                    return None
            return R()

        def commit(self):
            pass
    from dashboard import db
    monkeypatch.setattr(db, "column_exists", lambda *a: False)
    spc.ensure_tables(PgCx())
    alters = [q for q in sql if "ALTER TABLE" in q]
    assert alters and all("ADD COLUMN IF NOT EXISTS" in q for q in alters)


def test_r5_5_retried_ship_card_skips_a_reversed_charge(cx):
    oid, an = _pending_marker(cx)
    an.details["971"] = _txn("971", "voided", 83)
    got, card = _cards()
    _run(cx, an, card=card)
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert [k for _, _, k in got if ":reversed:" in k] == ["store-paid-capture:reversed:971"]
    assert _watch(cx, "971")["ship_check_pending"] == 0


def test_r5_5_retried_reversal_card_wording_comes_from_reversal_done(cx):
    oid = _order(cx)
    spc.ensure_tables(cx)
    cx.execute("INSERT INTO authnet_capture_watch (trans_id, order_id, amount_cents, status, "
               "created_at, reversal_done) VALUES (?,?,?,?,?,?)",
               ("972", oid, 8300, "voided", _utc(), "voided"))
    cx.commit()
    got, card = _cards()
    _run(cx, FakeAN(), card=card)
    title, body, _ = got[0]
    assert "payment voided" in title
    assert f"Order #{oid} was not changed" in body


def test_r5_5_pending_marker_alone_is_retried(cx):
    oid, an = _pending_marker(cx)
    # The order is paid (not a candidate) and the watch is not due: only the marker.
    cx.execute("UPDATE authnet_capture_watch SET status=?, checked_at=? WHERE trans_id='971'",
               (spc.SETTLED, spc._iso(spc._now())))
    cx.commit()
    assert spc._open_watches(cx, spc._now()) == []
    assert spc._candidates(cx, "1970") == []
    got, card = _cards()
    _run(cx, an, card=card)
    assert [k for _, _, k in got] == [f"store-paid-capture:shipped:{oid}"]


def test_r5_5_settled_read_again_is_not_newly_settled(cx):
    _, an = _settled_watch(cx)
    before = _watch(cx, "961")["settled_at"]
    res = _run(cx, an, now=_later(2))
    assert res["settled"] == []
    assert _watch(cx, "961")["settled_at"] == before


def test_r5_5_retried_ship_card_skips_a_charge_whose_reversal_is_stuck(cx, monkeypatch):
    # The void keeps failing, so the payment row is still active. The status alone
    # must stop the "marked paid" card.
    oid, an = _pending_marker(cx)
    an.details["971"] = _txn("971", "voided", 83)

    def broken(*a, **k):
        raise RuntimeError("void failed")
    monkeypatch.setattr(op, "void", broken)
    got, card = _cards()
    _run(cx, an, card=card)
    assert [p["status"] for p in _payments(cx, oid)] == ["active"]
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert _watch(cx, "971")["reversal_done"] == "voiding"


def test_r6_backed_off_watch_keeps_the_pass_failed(cx):
    from datetime import timedelta
    _, an = _settled_watch(cx)
    an.fail_details = {"961"}
    base = _later(2)
    got, card = _cards()
    for minutes in (0, 61, 61 + 121):                 # three failed reads
        _run(cx, an, now=base + timedelta(minutes=minutes), card=card)
    assert _watch(cx, "961")["read_failures"] == 3
    an.calls.clear()
    res = _run(cx, an, now=base + timedelta(minutes=61 + 121 + 15), card=card)
    assert "getTransactionDetailsRequest" not in an.calls     # still backing off
    assert any("961" in e for e in res["errors"])
    assert cx.execute("SELECT consecutive_failures FROM job_health WHERE job=?",
                      (spc.JOB,)).fetchone()[0] == 4
    assert any(k.startswith("store-paid-capture:failing:") for _, _, k in got)


# ── round 7 findings (15 Dec 2026) ──────────────────────────────────────────────

def _recorded_then(cx, status, tid="980"):
    """An order paid from charge `tid`, whose details now read `status`."""
    oid = _order(cx)
    an = FakeAN(unsettled=[_txn(tid, spc.CAPTURED, 83)],
                details={tid: _txn(tid, spc.CAPTURED, 83)})
    _run(cx, an)
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    an.details[tid] = _txn(tid, status, 83)
    return oid, an


def _assert_left_on_zelle(cx, oid, got):
    o = orders.get_order(cx, oid)
    assert o["pay_status"] == "paid" and o["pay_method"] == "Zelle"
    assert len(got) == 1
    title, body, _ = got[0]
    assert "set back to unpaid" not in title + body
    assert "reads paid by Zelle" in body


def test_r7_1_hand_void_and_zelle_while_stuck_at_voiding(cx, monkeypatch):
    oid, an = _recorded_then(cx, "voided")
    real = op.void

    def broken(*a, **k):
        raise RuntimeError("void failed")
    monkeypatch.setattr(op, "void", broken)
    got, card = _cards()
    _run(cx, an, card=card)
    assert _watch(cx, "980")["reversal_done"] == "voiding" and got == []
    monkeypatch.setattr(op, "void", real)
    op.void(cx, _payments(cx, oid)[0]["id"], "paid by Zelle instead")
    orders.mark_order_paid_keep_status(cx, oid, method="Zelle", amount_cents=8300)
    _run(cx, an, card=card)
    _assert_left_on_zelle(cx, oid, got)
    assert _watch(cx, "980")["reversal_done"] == "none"
    assert "nothing was voided" in got[0][1]


def test_r7_1_hand_void_alone_is_not_counted_as_ours(cx, monkeypatch):
    # The order still reads paid by Authorize.net, so only the void reason can tell.
    oid, an = _recorded_then(cx, "voided")
    real = op.void

    def broken(*a, **k):
        raise RuntimeError("void failed")
    monkeypatch.setattr(op, "void", broken)
    got, card = _cards()
    _run(cx, an, card=card)
    monkeypatch.setattr(op, "void", real)
    op.void(cx, _payments(cx, oid)[0]["id"], "entered by mistake")
    _run(cx, an, card=card)
    assert _watch(cx, "980")["reversal_done"] == "none"
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    assert "reads paid by Authorize.net" in got[0][1]


def test_r7_1_death_after_our_void_then_zelle(cx, monkeypatch):
    oid, an = _recorded_then(cx, "voided")
    real = spc._set_unpaid

    def killed(*a):
        raise RuntimeError("killed")
    monkeypatch.setattr(spc, "_set_unpaid", killed)
    got, card = _cards()
    _run(cx, an, card=card)
    assert [p["status"] for p in _payments(cx, oid)] == ["void"]
    monkeypatch.setattr(spc, "_set_unpaid", real)
    orders.mark_order_paid_keep_status(cx, oid, method="Zelle", amount_cents=8300)
    _run(cx, an, card=card)
    _assert_left_on_zelle(cx, oid, got)
    assert _watch(cx, "980")["reversal_done"] == "voided"


def test_r7_1_first_pass_leaves_an_order_re_marked_by_hand(cx):
    # Our row is still active, but a person has since marked the order paid by Zelle.
    oid, an = _recorded_then(cx, "voided")
    orders.mark_order_paid_keep_status(cx, oid, method="Zelle", amount_cents=8300)
    got, card = _cards()
    _run(cx, an, card=card)
    assert [p["status"] for p in _payments(cx, oid)] == ["void"]
    _assert_left_on_zelle(cx, oid, got)


def test_r7_2_aged_out_failing_watch_does_not_fail_the_pass(cx):
    _, an = _settled_watch(cx)
    cx.execute("UPDATE authnet_capture_watch SET read_failures=9, next_try_at=?",
               (spc._iso(_later(119)),))
    cx.commit()
    res = _run(cx, an, now=_later(130))
    assert res["errors"] == []
    assert cx.execute("SELECT consecutive_failures FROM job_health WHERE job=?",
                      (spc.JOB,)).fetchone()[0] == 0


def test_r7_3_ship_card_retry_waits_out_the_back_off(cx):
    from datetime import timedelta
    oid, an = _pending_marker(cx)
    an.fail_details = {"971"}
    got, card = _cards()
    base = spc._now()
    _run(cx, an, card=card, now=base)
    an.calls.clear()
    _run(cx, an, card=card, now=base + timedelta(minutes=15))
    assert "getTransactionDetailsRequest" not in an.calls
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert _watch(cx, "971")["ship_check_pending"] == 1
    an.fail_details = set()
    _run(cx, an, card=card, now=base + timedelta(minutes=61))
    assert [k for _, _, k in got if ":shipped:" in k] == [f"store-paid-capture:shipped:{oid}"]


def test_r7_4_killed_between_set_unpaid_and_the_outcome_write(cx, monkeypatch):
    oid, an = _recorded_then(cx, "voided")
    real = spc._set_unpaid

    def then_die(c, order_id):
        real(c, order_id)
        raise RuntimeError("killed")
    monkeypatch.setattr(spc, "_set_unpaid", then_die)
    got, card = _cards()
    _run(cx, an, card=card)
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"
    assert _watch(cx, "980")["reversal_done"] == "voiding" and got == []
    monkeypatch.setattr(spc, "_set_unpaid", real)
    _run(cx, an, card=card)
    assert _watch(cx, "980")["reversal_done"] == "voided,unpaid"
    assert len(got) == 1
    assert "order set back to unpaid" in got[0][0]
    assert "was voided and order" in got[0][1]


def test_r7_5_no_open_transaction_when_void_is_called(cx, monkeypatch):
    _, an = _recorded_then(cx, "voided")
    tracked, seen, real = _TxnTracker(cx), [], op.void

    def watched(*a, **k):
        seen.append(tracked.open)
        return real(*a, **k)
    monkeypatch.setattr(op, "void", watched)
    _run(tracked, an)
    assert seen == [False]


# ── round 8 findings (15 Dec 2026) ──────────────────────────────────────────────

def test_r8_1_card_names_the_ledger_payment_that_covers_the_order(cx):
    oid, an = _recorded_then(cx, "voided")
    op.add_payment(cx, oid, 8300, "Zelle")
    assert orders.get_order(cx, oid)["pay_method"] == "Authorize.net"
    got, card = _cards()
    _run(cx, an, card=card)
    assert orders.get_order(cx, oid)["pay_status"] == "paid"
    body = got[0][1]
    assert "other payments cover it (Zelle)" in body
    assert "paid by Authorize.net" not in body


def test_r8_2_ship_card_posts_once_the_charge_is_stuck_unread(cx):
    from datetime import timedelta
    oid, an = _pending_marker(cx)
    an.fail_details = {"971"}
    got, card = _cards()
    base = spc._now()

    def shipped():
        return [b for _, b, k in got if k == f"store-paid-capture:shipped:{oid}"]
    for minutes in (0, 61):                              # two failed reads: still waits
        _run(cx, an, card=card, now=base + timedelta(minutes=minutes))
    assert shipped() == []
    _run(cx, an, card=card, now=base + timedelta(minutes=61 + 121))
    assert _watch(cx, "971")["read_failures"] == 3
    assert len(shipped()) == 1
    assert "current status could not be read" in shipped()[0]
    assert _watch(cx, "971")["ship_check_pending"] == 0


def test_r8_2_stuck_charge_still_checks_the_payment_stands(cx):
    oid, an = _pending_marker(cx)
    op.void(cx, _payments(cx, oid)[0]["id"], "refunded by hand")
    spc.ensure_tables(cx)
    cx.execute("UPDATE authnet_capture_watch SET read_failures=5, next_try_at=?",
               (spc._iso(_later(1)),))
    cx.commit()
    got, card = _cards()
    _run(cx, an, card=card)
    assert [k for _, _, k in got if ":shipped:" in k] == []
    assert _watch(cx, "971")["ship_check_pending"] == 0


@pytest.mark.parametrize("method", ["", None])
def test_r8_3_set_unpaid_accepts_an_empty_pay_method(cx, method):
    oid = _order(cx, pay_status="paid", pay_method=method)
    assert spc._set_unpaid(cx, oid) is True
    assert orders.get_order(cx, oid)["pay_status"] == "unpaid"


# ── the webhook keeps the store's addresses (Glen, 15 Dec 2026: "yes") ──────────

_SHIP = {"address": "9 Ship Ave", "city": "Hilo", "state_name": "Hawaii",
         "country": "United States", "postcode": "96720", "firstname": "Pat", "lastname": "Kim"}
_BILL = {**_SHIP, "address": "1 Billing St", "postcode": "10001", "state_name": "New York"}


def _hook(monkeypatch, tmp_path, **blocks):
    """Post to the real webhook, with the real order writer on a scratch database."""
    app = _import_app()
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "chat_log.db"))
    monkeypatch.setattr(app, "ghl_onboard_contact", lambda **k: {})
    for fn in ("_log_inbound_lead", "_attribute_conversion_by_email",
               "_stock_groovekart_arrival", "_send_kloud_order_instructions",
               "_notify_store_order"):
        monkeypatch.setattr(app, fn, lambda *a, **k: None)
    with sqlite3.connect(app.LOG_DB) as c:      # the app does this at startup
        orders.init_orders_table(c)
    r = app.app.test_client().post("/webhook/groovekart", json={
        "id": 77, "id_cart": 88, "customer_email": "pat@example.com",
        "customer_firstname": "Pat", "customer_lastname": "Kim",
        "total_paid": "83.00", "products": [{"product_name": "Widget"}], **blocks})
    assert r.status_code == 200
    c = sqlite3.connect(app.LOG_DB)
    c.row_factory = sqlite3.Row
    rows = c.execute("SELECT * FROM orders").fetchall()
    assert len(rows) == 1
    return orders._row_to_dict(rows[0])


def test_webhook_keeps_both_store_addresses(monkeypatch, tmp_path):
    o = _hook(monkeypatch, tmp_path, delivery=_SHIP, invoice=_BILL)
    assert json.loads(o["store_addresses_json"]) == {"delivery": _SHIP, "invoice": _BILL}
    assert spc._order_zips(o) == {"96720", "10001"}


def test_webhook_leaves_the_ship_to_empty(monkeypatch, tmp_path):
    """address_json drives tracking emails, label links and reorder defaults."""
    assert _hook(monkeypatch, tmp_path, delivery=_SHIP, invoice=_BILL)["address"] == {}


def test_webhook_digital_order_keeps_billing_only(monkeypatch, tmp_path):
    o = _hook(monkeypatch, tmp_path, delivery=[], invoice=_BILL)
    assert json.loads(o["store_addresses_json"]) == {"invoice": _BILL}


def test_webhook_survives_a_failed_address_write(monkeypatch, tmp_path):
    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(orders, "set_order_store_addresses", boom)
    assert _hook(monkeypatch, tmp_path, delivery=_SHIP, invoice=_BILL)["store_cart_id"] == "88"


@pytest.mark.parametrize("card_zip,paid", [("10001-1234", True), ("96720", True),
                                           ("33333", False), ("", False)])
def test_spouse_card_matches_either_store_zip(cx, card_zip, paid):
    blocks = json.dumps({"delivery": _SHIP, "invoice": _BILL})
    oid, _, _ = _spouse(cx, {"transId": "940", "billTo": {"zip": card_zip},
                             "customer": {"email": "partner@example.com"}},
                        store_addresses_json=blocks)
    assert bool(_payments(cx, oid)) is paid


@pytest.mark.parametrize("stored", [None, "", "not json", "[]", '{"delivery": []}',
                                    '{"delivery": {"postcode": null}}'])
def test_bad_store_addresses_never_match_a_blank_zip(cx, stored):
    oid, _, res = _spouse(cx, {"transId": "940", "billTo": {"zip": ""},
                               "customer": {"email": "partner@example.com"}},
                          store_addresses_json=stored)
    assert _payments(cx, oid) == [] and res["errors"] == []


@pytest.mark.parametrize("value,want", [
    ("96720", "96720"), (" 96720-1234 ", "96720"), ("967201234", "96720"), ("00000", ""),
    ("110001", ""), ("bad10001", ""), ("9672", ""), ("K1A 0B1", ""), ("N/A", ""), (None, "")])
def test_only_a_real_us_zip_counts(value, want):
    assert spc._zip5(value) == want


def test_resend_without_addresses_keeps_the_saved_ones(cx):
    oid = _order(cx)
    orders.set_order_store_addresses(cx, "groovekart", "1040", _SHIP, _BILL)
    assert orders.set_order_store_addresses(cx, "groovekart", "1040", {}, {}) is False
    saved = cx.execute("SELECT store_addresses_json FROM orders WHERE id=?", (oid,)).fetchone()[0]
    assert json.loads(saved) == {"delivery": _SHIP, "invoice": _BILL}


def test_webhook_without_a_store_order_id_saves_no_addresses(monkeypatch, tmp_path):
    o = _hook(monkeypatch, tmp_path, id=None, reference="REF-1", delivery=_SHIP, invoice=_BILL)
    assert o["store_addresses_json"] is None and o["store_cart_id"] is None


def test_webhook_does_not_rerun_the_table_setup(monkeypatch, tmp_path):
    """The setup takes table locks; one wait there lost the addresses in review."""
    real = orders.init_orders_table
    calls = []
    app = _import_app()
    monkeypatch.setattr(app._bos_orders, "init_orders_table",
                        lambda cx: (calls.append(1), real(cx))[1])
    _hook(monkeypatch, tmp_path, delivery=_SHIP, invoice=_BILL)
    assert calls == [1]                         # _hook's own setup only


def test_staff_order_list_hides_the_billing_address(monkeypatch, tmp_path):
    o = _hook(monkeypatch, tmp_path, delivery=_SHIP, invoice=_BILL)
    app = _import_app()
    monkeypatch.setattr(app, "_bos_actor", lambda: {"role": "owner", "name": "t"})
    r = app.app.test_client().get("/api/orders?limit=5")
    assert r.status_code == 200 and str(o["id"]) in r.get_data(as_text=True)
    assert "Billing St" not in r.get_data(as_text=True)
