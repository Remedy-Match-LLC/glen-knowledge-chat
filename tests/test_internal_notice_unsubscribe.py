"""Internal notices to the owner and Rae ignore a marketing unsubscribe (2026-12-22).

Glen's own People record carries consent:unsubscribed, so from 10 Sep 2026 every notice
to him was skipped as [suppressed]. A named internal notice to a staff inbox now goes,
unless the address hard-bounced or complained. Everything else is unchanged.

No test here can send: _get_gmail_service is replaced with a fake that records the call.
"""
import json
import re
import sqlite3
from pathlib import Path

import pytest

from dashboard import email_suppression as es
from dashboard import inbox

REPO = Path(__file__).resolve().parent.parent
OWNER = "drglenswartwout@gmail.com"
RAE = "suerae1111@gmail.com"
CLIENT = "someclient@gmail.com"   # never reached: Gmail is a fake here


class _Exec:
    def execute(self):
        return {"id": "m1", "threadId": "t1"}


class _Svc:
    def __init__(self, log):
        self.log = log

    def users(self):
        return self

    def messages(self):
        return self

    def send(self, userId=None, body=None):
        self.log.append(body)
        return _Exec()


@pytest.fixture
def mailbox(tmp_path, monkeypatch):
    """A fresh db, the pytest send guard lifted, and a fake Gmail that records."""
    path = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(path)
    es.init_table(cx)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, tags TEXT)")
    cx.commit()
    cx.close()
    sent = []
    monkeypatch.setattr(inbox, "_db_path", lambda: path)
    monkeypatch.setattr(inbox, "_get_gmail_service", lambda: _Svc(sent))
    monkeypatch.setattr(inbox, "_MIN_SEND_INTERVAL", 0, raising=False)

    def live():
        # pytest re-sets PYTEST_CURRENT_TEST at the call phase, so lift it in the test body.
        monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    def tag_unsubscribed(email):
        c = sqlite3.connect(path)
        c.execute("INSERT INTO people (email, tags) VALUES (?, ?)",
                  (email, json.dumps(["client", es.UNSUBSCRIBED_TAG])))
        c.commit()
        c.close()

    def block(email, bounce_type):
        c = sqlite3.connect(path)
        es.add(c, email, bounce_type, "test", "test")
        c.close()

    return {"sent": sent, "tag": tag_unsubscribed, "block": block, "live": live}


def test_allowlisted_notice_reaches_an_unsubscribed_owner(mailbox):
    mailbox["live"]()
    mailbox["tag"](OWNER)
    r = inbox.send_email(OWNER, "Invoice INH-1 changed by customer", "body",
                         notice="invoice_changed_by_customer")
    assert r.get("id") == "m1"
    assert len(mailbox["sent"]) == 1


def test_every_allowlisted_type_reaches_unsubscribed_staff(mailbox):
    mailbox["live"]()
    mailbox["tag"](OWNER)
    mailbox["tag"](RAE)
    for notice in sorted(es.INTERNAL_NOTICE_TYPES):
        for to in (OWNER, RAE):
            assert inbox.send_email(to, "s", "b", notice=notice).get("id") == "m1", notice


def test_an_optout_row_does_not_stop_an_internal_notice(mailbox):
    mailbox["live"]()
    mailbox["block"](OWNER, "optout")
    r = inbox.send_email(OWNER, "Payment claimed: invoice INH-1", "b", notice="payment_claimed")
    assert r.get("id") == "m1"


@pytest.mark.parametrize("kwargs", [
    {},                                  # a service send with no notice named
    {"promo": True},                     # marketing
    {"notice": "weekly_broadcast"},      # a type not on the list
    {"notice": "sequence_step"},
    {"promo": True, "notice": "payment_claimed"},   # promo always wins
])
def test_marketing_and_unnamed_mail_to_unsubscribed_owner_is_still_skipped(mailbox, kwargs):
    mailbox["live"]()
    mailbox["tag"](OWNER)
    r = inbox.send_email(OWNER, "s", "b", **kwargs)
    assert r == {"skipped": "suppressed"}
    assert mailbox["sent"] == []


def test_scoped_bulk_mail_to_unsubscribed_owner_is_still_skipped(mailbox):
    mailbox["live"]()
    mailbox["tag"](OWNER)
    r = inbox.send_bulk(OWNER, "s", "b", unsubscribe_scope="newsletter")
    assert r == {"skipped": "suppressed"}
    assert mailbox["sent"] == []


def test_a_client_address_never_gets_the_exemption(mailbox):
    mailbox["live"]()
    mailbox["tag"](CLIENT)
    r = inbox.send_email(CLIENT, "s", "b", notice="payment_claimed")
    assert r == {"skipped": "suppressed"}
    assert mailbox["sent"] == []


def test_a_client_notice_to_a_clean_client_is_unaffected(mailbox):
    mailbox["live"]()
    assert inbox.send_email(CLIENT, "Your invoice", "b").get("id") == "m1"


@pytest.mark.parametrize("bounce_type", ["hard", "complaint"])
def test_a_hard_bounce_or_complaint_still_blocks_an_internal_notice(mailbox, bounce_type):
    mailbox["live"]()
    mailbox["block"](OWNER, bounce_type)
    r = inbox.send_email(OWNER, "s", "b", notice="invoice_changed_by_customer")
    assert r == {"skipped": "suppressed"}
    assert mailbox["sent"] == []


def test_every_allowlisted_type_is_wired_to_a_call_site():
    src = (REPO / "app.py").read_text() + "".join(
        p.read_text() for p in (REPO / "dashboard").glob("*.py")) + (
        REPO / "scrapers" / "practitioner_finder" / "run_all.py").read_text()
    named = set(re.findall(r'notice=["\']([a-z_]+)["\']', src))
    assert es.INTERNAL_NOTICE_TYPES <= named, es.INTERNAL_NOTICE_TYPES - named


def test_allowlist_holds_no_marketing_words():
    bad = ("marketing", "sequence", "broadcast", "promo", "newsletter", "review", "client")
    for notice in es.INTERNAL_NOTICE_TYPES:
        assert not any(w in notice for w in bad), notice
    assert es.INTERNAL_STAFF_ADDRESSES == {OWNER, RAE}
