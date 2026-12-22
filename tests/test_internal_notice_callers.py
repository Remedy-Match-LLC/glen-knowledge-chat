"""Caller boundary for the internal-notice exemption (2026-12-22).

A staff notice names its type with notice=. Client mail sent beside it must not, or a
client's unsubscribe would be ignored. Each test drives the real caller and records the
kwargs at the send call. Nothing sends: every send function here is replaced.
"""
import json
import sqlite3

import pytest

app = pytest.importorskip("app")
from dashboard import email_suppression as es   # noqa: E402
from dashboard import groovekart_notify as gkn  # noqa: E402

OWNER = "drglenswartwout@gmail.com"
BUYER = "storebuyer@gmail.com"

PAYLOAD = {
    "id": 1028, "reference": "OSYLCOYOS", "payment": "Credit Card",
    "customer_firstname": "Sam", "customer_lastname": "Buyer", "customer_email": BUYER,
    "date_add": "2026-09-03 11:47:44", "total_products": "69.970000",
    "total_shipping": "13.000000", "total_discounts": "0.000000", "total_paid": "82.970000",
    "carrier_name": "USPS", "products_count": 1,
    "products": [{"product_name": "Clear Lens Eye Drops", "product_quantity": "2",
                  "product_price": "69.970000", "product_reference": "CLED-5ML"}],
    "delivery": {"firstname": "Sam", "lastname": "Buyer", "address": "12 Elm St",
                 "city": "Boise", "state_name": "Idaho", "postcode": "83702",
                 "country": "United States", "phone_mobile": "2085550101"},
}


def test_store_order_buyer_copy_names_no_notice(monkeypatch):
    calls = []
    monkeypatch.setattr(app._inbox, "send_email",
                        lambda to, s, b, **k: calls.append((to, k)) or {"id": "m1"})
    app._notify_store_order(PAYLOAD)
    staff = [(t, k.get("notice")) for t, k in calls if t != BUYER]
    assert staff == [(t, "store_order_staff") for t in gkn.RECIPIENTS]
    assert [k for t, k in calls if t == BUYER] == [{}]


def test_triage_digest_names_its_notice(monkeypatch):
    from dashboard import portal_triage as pt
    monkeypatch.setattr(pt, "list_open", lambda cx, limit=200: [{"id": 1}])
    monkeypatch.setattr(pt, "format_digest", lambda items: (1, "one item\n"))
    monkeypatch.setattr(app.db, "connect", lambda *a, **k: sqlite3.connect(":memory:"))
    calls = []
    monkeypatch.setattr(app, "_send_full_report_email",
                        lambda to, name, s, b, **k: calls.append((to, k)) or ("gmail-api", None))
    assert app._send_triage_digest() == 1
    assert calls == [(OWNER, {"notice": "triage_digest"})]


@pytest.fixture
def owner_unsubscribed(tmp_path, monkeypatch):
    path = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(path)
    es.init_table(cx)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, tags TEXT)")
    cx.execute("INSERT INTO people (email, tags) VALUES (?, ?)",
               (OWNER, json.dumps([es.UNSUBSCRIBED_TAG])))
    cx.commit()
    cx.close()
    monkeypatch.setattr(app, "LOG_DB", path)
    calls = []
    from dashboard import inbox
    monkeypatch.setattr(inbox, "send_email",
                        lambda to, s, b, **k: calls.append((to, k)) or {"id": "m1"})
    return calls


def test_full_report_helper_honours_and_forwards_the_notice(owner_unsubscribed):
    r = app._send_full_report_email(OWNER, "Dr. Glen", "s", "b", notice="answer_audit")
    assert r == ("gmail-api", None)
    assert owner_unsubscribed == [(OWNER, {"notice": "answer_audit"})]


def test_full_report_helper_without_a_notice_still_skips(owner_unsubscribed):
    assert app._send_full_report_email(OWNER, "Dr. Glen", "s", "b") == ("suppressed", None)
    assert app._send_full_report_email(OWNER, "Dr. Glen", "s", "b", promo=True,
                                       notice="answer_audit") == ("suppressed", None)
    assert owner_unsubscribed == []


def test_full_report_helper_still_stops_at_a_hard_bounce(owner_unsubscribed):
    cx = sqlite3.connect(app.LOG_DB)
    es.add(cx, OWNER, "hard", "test", "test")
    cx.close()
    r = app._send_full_report_email(OWNER, "Dr. Glen", "s", "b", notice="answer_audit")
    assert r == ("suppressed", None)
    assert owner_unsubscribed == []


def test_promo_with_a_notice_is_skipped_at_both_guards(tmp_path, monkeypatch):
    """promo=True always wins. The outer guard is told to send anyway (a lookup that
    answers 'not blocked'), so the inner send_email guard must still skip it."""
    path = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(path)
    es.init_table(cx)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, tags TEXT)")
    cx.execute("INSERT INTO people (email, tags) VALUES (?, ?)",
               (OWNER, json.dumps([es.UNSUBSCRIBED_TAG])))
    cx.commit()
    cx.close()
    from dashboard import inbox
    monkeypatch.setattr(app, "LOG_DB", path)
    monkeypatch.setattr(inbox, "_db_path", lambda: path)
    gmail = []
    monkeypatch.setattr(inbox, "_get_gmail_service", lambda: gmail.append(1))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert es.is_internal_notice("answer_audit", OWNER, promo=True) is False
    # Outer guard, real: skips.
    assert app._send_full_report_email(OWNER, "Dr. Glen", "s", "b", promo=True,
                                       notice="answer_audit") == ("suppressed", None)
    # Inner guard, reached by bypassing the outer one: still skips, and sees promo.
    seen = []
    real = inbox.send_email
    monkeypatch.setattr(inbox, "send_email",
                        lambda *a, **k: seen.append((k, real(*a, **k))) or seen[-1][1])
    r = app._send_full_report_email(OWNER, "Dr. Glen", "s", "b", promo=True,
                                    notice="answer_audit", respect_suppression=False)
    assert seen == [({"notice": "answer_audit", "promo": True}, {"skipped": "suppressed"})]
    assert r == ("gmail-api", None)          # helper returns after the inner call
    assert real(OWNER, "s", "b", promo=True, notice="answer_audit") == {"skipped": "suppressed"}
    assert gmail == []                        # Gmail never constructed
