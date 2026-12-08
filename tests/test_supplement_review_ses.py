"""The review-ready email through Amazon SES, behind SUPPLEMENT_REVIEW_EMAIL_TRANSPORT.

Unset or "ghl" keeps GoHighLevel. "ses" sends through SES with the same subject and
wording. Every send is recorded in supplement_review_notices; on SES the row comes
first, and a review with a row is never mailed again.

A confirmed review never leaves 'confirmed', so the console cannot confirm it twice.
A second call of notify_confirmed stands for a re-run or retry of the notice itself.
"""
import sqlite3

import pytest

from dashboard import email_suppression as es
from dashboard import ghl_email as ghl
from dashboard import ses_mail
from dashboard import supplement_review_notify as srn
from dashboard import supplement_reviews as sr
from dashboard import supplement_reviews_actions as sra

EMAIL = "reviewee@example.com"


@pytest.fixture
def cx():
    c = sqlite3.connect(":memory:")
    sr.init_table(c)
    es.init_table(c)
    c.execute("CREATE TABLE people (email TEXT, tags TEXT DEFAULT '[]')")
    c.commit()
    yield c
    c.close()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("PORTAL_BASE_URL", "https://myhealingoasis.com")
    monkeypatch.setattr(es, "is_suppressed", lambda cx, email: False)
    monkeypatch.setattr(ses_mail, "enabled", lambda: True)
    ghl_box = []

    def _ghl(to, subject, *, html=None, text=None, **kw):
        ghl_box.append({"to": to, "subject": subject, "html": html, "text": text})
        return {"id": "ghl-1", "via": "ghl"}
    monkeypatch.setattr(ghl, "is_configured", lambda: True)
    monkeypatch.setattr(ghl, "send_via_ghl", _ghl)
    return ghl_box


@pytest.fixture
def deliver(monkeypatch):
    """A stand-in for ses_mail.deliver. Set .outcome to change its answer."""
    class D:
        outcome = ("ses", "ses-1")
        calls = []
        seen = []

        def __call__(self, connect, to, subject, text, html=None, **kw):
            with connect() as c:
                self.seen.append(c.execute(
                    "SELECT status FROM supplement_review_notices").fetchall())
            self.calls.append({"to": to, "subject": subject, "text": text, "html": html,
                               **kw})
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome
    d = D()
    d.calls, d.seen = [], []
    monkeypatch.setattr(ses_mail, "deliver", d)
    return d


def ready(cx, email=EMAIL):
    rid = sr.create_request(cx, email, "Neuro Magnesium", "Acme", source="portal")["id"]
    sr.set_draft(cx, rid, "draft text")
    return rid


def confirm(cx, rid):
    return sra._exec_confirm({"id": rid}, {"cx": cx, "actor": {"name": "Glen"}})["notified"]


def notice(cx, rid):
    return cx.execute("SELECT channel, status, message_id FROM supplement_review_notices "
                      "WHERE review_id=?", (rid,)).fetchone()


def test_unset_flag_keeps_ghl_and_records_the_send(cx, env, deliver, monkeypatch):
    monkeypatch.delenv(srn.TRANSPORT_ENV, raising=False)
    rid = ready(cx)
    out = confirm(cx, rid)
    assert out["sent"] is True and len(env) == 1 and deliver.calls == []
    assert notice(cx, rid) == ("ghl", "sent", "ghl-1")


def test_ses_flag_sends_once_through_ses_with_the_ghl_wording(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    rid = ready(cx)
    out = confirm(cx, rid)
    assert out == {"sent": True, "email": EMAIL, "via": "ses"}
    assert env == [], "GHL was called on the SES path"
    call = deliver.calls[0]
    assert call["to"] == EMAIL and call["subject"] == srn.SUBJECT
    assert call["marketing"] is False
    link = call["text"].split("\n\n")[3]
    assert (call["text"], call["html"]) == srn.body_for("Neuro Magnesium", "Acme", link)
    assert notice(cx, rid) == ("ses", "sent", "ses-1")


def test_the_row_is_written_before_ses_is_called(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    confirm(cx, ready(cx))
    assert deliver.seen == [[("sending",)]]


def test_an_invalid_flag_sends_nothing(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "mailchimp")
    out = confirm(cx, ready(cx))
    assert out == {"sent": False, "reason": "transport-invalid"}
    assert env == [] and deliver.calls == []


def test_ses_switched_off_sends_nothing(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    monkeypatch.setattr(ses_mail, "enabled", lambda: False)
    out = confirm(cx, ready(cx))
    assert out["reason"] == "ses-not-enabled" and deliver.calls == [] and env == []


def test_a_suppressed_address_is_not_sent_on_ses(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    monkeypatch.setattr(es, "is_suppressed", lambda cx, email: True)
    out = confirm(cx, ready(cx))
    assert out == {"sent": False, "reason": "suppressed"} and deliver.calls == []


def test_a_review_announced_by_ghl_is_not_announced_again_by_ses(cx, env, deliver,
                                                                  monkeypatch):
    rid = ready(cx)
    monkeypatch.delenv(srn.TRANSPORT_ENV, raising=False)
    confirm(cx, rid)
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    out = srn.notify_confirmed(cx, rid)
    assert out["reason"] == "already-notified" and deliver.calls == []


def test_an_unknown_outcome_is_never_retried(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    deliver.outcome = ("unknown", None)
    rid = ready(cx)
    assert confirm(cx, rid)["reason"] == "ses-outcome-unknown"
    assert srn.notify_confirmed(cx, rid)["reason"] == "already-notified"
    assert len(deliver.calls) == 1 and notice(cx, rid)[1] == "unknown"


def test_a_raising_deliver_counts_as_unknown(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    deliver.outcome = RuntimeError("boom")
    rid = ready(cx)
    assert confirm(cx, rid)["reason"] == "ses-outcome-unknown"
    assert notice(cx, rid)[1] == "unknown"


def test_ses_sent_nothing_may_be_tried_again(cx, env, deliver,
                                                                monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    deliver.outcome = (None, None)
    rid = ready(cx)
    assert confirm(cx, rid)["reason"] == "ses-sent-nothing"
    assert notice(cx, rid)[1] == "failed"
    deliver.outcome = ("ses", "ses-2")
    assert srn.notify_confirmed(cx, rid)["sent"] is True
    assert len(deliver.calls) == 2 and notice(cx, rid) == ("ses", "sent", "ses-2")


def test_ses_suppressed_outcome_is_recorded(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    deliver.outcome = ("suppressed", None)
    rid = ready(cx)
    assert confirm(cx, rid) == {"sent": False, "reason": "suppressed"}
    assert notice(cx, rid)[1] == "suppressed"


def test_an_outcome_that_cannot_be_written_stays_sending_and_is_not_resent(cx, env, deliver,
                                                                          monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")

    def _boom(*a, **k):
        raise sqlite3.OperationalError("locked")
    monkeypatch.setattr(srn, "_settle", _boom)
    rid = ready(cx)
    assert confirm(cx, rid)["sent"] is True
    assert notice(cx, rid)[1] == "sending"
    assert srn.notify_confirmed(cx, rid)["reason"] == "already-notified"
    assert len(deliver.calls) == 1


# ── Review round 2 ─────────────────────────────────────────────────────────

def test_ghl_never_resends_a_notice_ses_may_have_sent(cx, env, deliver, monkeypatch):
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    deliver.outcome = ("unknown", None)
    rid = ready(cx)
    confirm(cx, rid)
    monkeypatch.delenv(srn.TRANSPORT_ENV)
    out = srn.notify_confirmed(cx, rid)
    assert out["reason"] == "already-notified" and env == []


@pytest.mark.parametrize("bounce_type", ["hard", "complaint", "optout", "ghl-dnd"])
def test_real_suppression_rows_stop_the_ses_notice(cx, env, deliver, monkeypatch, bounce_type):
    monkeypatch.undo()       # the real suppression check, not the env fixture's stub
    monkeypatch.setenv("PORTAL_BASE_URL", "https://myhealingoasis.com")
    monkeypatch.setattr(ses_mail, "enabled", lambda: True)
    monkeypatch.setattr(ses_mail, "deliver", deliver)
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    es.add(cx, EMAIL, bounce_type, "t", "t")
    out = confirm(cx, ready(cx))
    assert out == {"sent": False, "reason": "suppressed"} and deliver.calls == []


def test_the_hub_unsubscribed_tag_stops_the_ses_notice(cx, deliver, monkeypatch):
    monkeypatch.setenv("PORTAL_BASE_URL", "https://myhealingoasis.com")
    monkeypatch.setattr(ses_mail, "enabled", lambda: True)
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    cx.execute("INSERT INTO people VALUES (?, ?)", (EMAIL, '["consent:unsubscribed"]'))
    cx.commit()
    out = confirm(cx, ready(cx))
    assert out == {"sent": False, "reason": "suppressed"} and deliver.calls == []


def test_an_unreadable_suppression_list_stops_the_ses_notice(cx, deliver, monkeypatch):
    """No email_suppression table: is_suppressed reads that as 'not blocked'; the SES
    path must not."""
    monkeypatch.setenv("PORTAL_BASE_URL", "https://myhealingoasis.com")
    monkeypatch.setattr(ses_mail, "enabled", lambda: True)
    monkeypatch.setenv(srn.TRANSPORT_ENV, "ses")
    monkeypatch.setattr(es, "is_suppressed", lambda cx, email: False)
    cx.execute("DROP TABLE email_suppression")
    cx.commit()
    out = confirm(cx, ready(cx))
    assert out["reason"] == "suppression-unreadable" and deliver.calls == []
