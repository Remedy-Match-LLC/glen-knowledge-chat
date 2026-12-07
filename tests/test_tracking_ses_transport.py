"""Tracking emails through Amazon SES, behind TRACKING_EMAIL_TRANSPORT (unset = GHL).

GHL is cancelled on 12 Dec 2026. What these pin:
  - the flag: unset or "ghl" keeps the GHL path, "ses" picks SES, anything else sends nothing
  - every SES recipient passes the app's full suppression check, and an unreadable list
    sends nothing
  - record first: the shipments row is written as 'sending' before SES is called, so a
    re-run never mails the person twice, whatever SES answered
  - the SES email is the GHL email: same subject, text and HTML, same display name
"""
import sqlite3

import pytest

import cns_tracking_watcher as cns
from cns_tracking_watcher import handle_confirmation
from dashboard import email_suppression as es
from dashboard import tracking as T
from dashboard.tracking import init_tracking_schema
from tests.test_tracking_name_lookup import _people_table, add_person, confirmation

TRACKING = "9405530109355381515251"
TO = "tobias.quill@example.com"
from tests.test_cns_watcher_one_email_per_address import N, _block, _confirmation

QUILL = ("Tobias Quill", "77 FICTION LN", "NOWHERE OR 97000-0000 US")
TWO_BOXES = _confirmation(_block(N[0], *QUILL), _block(N[1], *QUILL))


@pytest.fixture
def cx(tmp_path, monkeypatch):
    monkeypatch.setenv("E4L_DB", str(tmp_path / "no-e4l.db"))
    conn = sqlite3.connect(str(tmp_path / "chat_log.db"))
    init_tracking_schema(conn)
    _people_table(conn)
    es.init_table(conn)
    yield conn
    conn.close()


def FOUND(name):
    return {"email": TO, "confidence": "hub", "source": "People hub", "contact_id": None}


def ses(outcome="ses", mid="ses-msg-1", seen=None, cx=None):
    calls = []

    def fn(cx_, to, subject, html, text):
        calls.append({"to": to, "subject": subject, "html": html, "text": text})
        if seen is not None:
            seen.append(cx.execute("SELECT status FROM shipments WHERE tracking_number=?",
                                   (TRACKING,)).fetchone())
        if isinstance(outcome, Exception):
            raise outcome
        return outcome, mid
    fn.channel = "ses"
    fn.calls = calls
    return fn


def drafts():
    calls = []

    def fn(to, subject, html, text):
        calls.append({"to": to, "subject": subject, "html": html, "text": text})
        return f"draft_{len(calls)}"
    fn.calls = calls
    return fn


def run(cx, send_fn, html=None, draft_fn=None, find=FOUND):
    draft_fn = draft_fn or drafts()
    res = handle_confirmation(html or confirmation("Tobias Quill"), "m1", cx, find, draft_fn,
                              send_fn=send_fn, auto_send=True, dry_run=False)
    return res, draft_fn.calls


def row(cx, tn=TRACKING):
    return cx.execute("SELECT status, notification_channel, notification_error, draft_id, "
                      "resolved_email FROM shipments WHERE tracking_number=?",
                      (tn,)).fetchone()


# ── The flag ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,want", [(None, "ghl"), ("", "ghl"), ("ghl", "ghl"),
                                      (" SES ", "ses"), ("ses", "ses")])
def test_the_flag_defaults_to_ghl(monkeypatch, raw, want):
    if raw is None:
        monkeypatch.delenv(cns.TRANSPORT_ENV, raising=False)
    else:
        monkeypatch.setenv(cns.TRANSPORT_ENV, raw)
    assert cns.transport() == want


def test_an_unknown_flag_value_refuses(monkeypatch):
    monkeypatch.setenv(cns.TRANSPORT_ENV, "gmail")
    with pytest.raises(ValueError):
        cns.transport()


def _run_watch(tmp_path, monkeypatch, flag):
    from tests.test_cns_cron_endpoint import FakeGmail
    monkeypatch.setenv("E4L_DB", str(tmp_path / "no-e4l.db"))
    if flag is None:
        monkeypatch.delenv(cns.TRANSPORT_ENV, raising=False)
    else:
        monkeypatch.setenv(cns.TRANSPORT_ENV, flag)
    db_file = str(tmp_path / "w.db")
    with sqlite3.connect(db_file) as c:
        init_tracking_schema(c)
        _people_table(c)
        es.init_table(c)
        add_person(c, "cyndi.test@example.com", name="Cyndi O'Brien")
    used = []

    def ghl_fn(**k):
        used.append("ghl")
        return "ghl-1"

    def ses_fn(cx_, **k):
        used.append("ses")
        return "ses", "ses-1"
    ses_fn.channel = "ses"
    monkeypatch.setattr(cns, "make_persist_contact", lambda: None)
    monkeypatch.setattr(cns, "make_ghl_send_fn", lambda: ghl_fn)
    monkeypatch.setattr(cns, "make_ses_send_fn", lambda: ses_fn)
    svc = FakeGmail()
    summary = cns.run_watch(live=True, auto_send=True, days=1, db_file=db_file, service=svc)
    return summary, used, svc


def test_the_runner_uses_ghl_when_the_flag_is_unset(tmp_path, monkeypatch):
    summary, used, _ = _run_watch(tmp_path, monkeypatch, None)
    assert used == ["ghl"] and summary["transport"] == "ghl"


def test_the_runner_uses_ses_when_the_flag_says_so(tmp_path, monkeypatch):
    summary, used, _ = _run_watch(tmp_path, monkeypatch, "ses")
    assert used == ["ses"] and summary["transport"] == "ses"


def test_the_runner_sends_nothing_on_a_bad_flag(tmp_path, monkeypatch):
    summary, used, svc = _run_watch(tmp_path, monkeypatch, "sendgrid")
    assert used == [] and summary["transport"] == "invalid"
    assert len(svc.drafts) == 1


# ── Suppression ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bounce_type", ["optout", "ghl-dnd", "hard", "complaint"])
def test_a_suppressed_address_is_not_sent_and_its_draft_has_no_recipient(cx, bounce_type):
    es.add(cx, TO, bounce_type, "test", "test")
    send = ses(cx=cx)
    res, drafted = run(cx, send)
    assert send.calls == []
    assert res[0]["status"] == "suppressed"
    assert [d["to"] for d in drafted] == [None]
    assert row(cx)[0] == "suppressed" and bounce_type in row(cx)[2]


def test_the_hub_unsubscribed_tag_stops_an_ses_send(cx):
    add_person(cx, TO, name="Tobias Quill")
    cx.execute("UPDATE people SET tags=? WHERE email=?", ('["consent:unsubscribed"]', TO))
    cx.commit()
    send = ses(cx=cx)
    res, _ = run(cx, send)
    assert send.calls == [] and res[0]["status"] == "suppressed"


def test_an_unreadable_suppression_list_sends_nothing(cx):
    cx.execute("DROP TABLE email_suppression")
    cx.commit()
    send = ses(cx=cx)
    res, drafted = run(cx, send)
    assert send.calls == [] and res[0]["status"] == "send_failed"
    assert [d["to"] for d in drafted] == [None]


# ── Record first, never twice ──────────────────────────────────────────────

def test_the_row_is_written_as_sending_before_ses_is_called(cx):
    seen = []
    send = ses(seen=seen, cx=cx)
    res, drafted = run(cx, send)
    assert seen == [("sending",)]
    assert res[0]["status"] == "sent" and res[0]["notification_channel"] == "ses"
    assert drafted == []
    assert row(cx) == ("sent", "ses", None, "ses-msg-1", TO)


def test_a_rerun_never_sends_again(cx):
    send = ses(cx=cx)
    run(cx, send)
    res, _ = run(cx, send)
    assert len(send.calls) == 1 and res[0]["action"] == "skipped (already processed)"


def test_an_unknown_outcome_is_recorded_as_sent_and_never_drafted_or_resent(cx):
    send = ses(outcome="unknown", mid=None, cx=cx)
    res, drafted = run(cx, send)
    assert drafted == [], "a draft invites a second copy by hand"
    assert row(cx)[0] == "sent" and "unknown" in row(cx)[2]
    run(cx, send)
    assert len(send.calls) == 1


def test_a_raising_sender_counts_as_unknown(cx):
    send = ses(outcome=RuntimeError("boom"), cx=cx)
    res, drafted = run(cx, send)
    assert drafted == [] and row(cx)[0] == "sent"


def test_ses_sent_nothing_drafts_with_the_recipient_and_never_tries_ghl(cx):
    send = ses(outcome=None, mid=None, cx=cx)
    res, drafted = run(cx, send)
    assert res[0]["status"] == "send_failed"
    assert [d["to"] for d in drafted] == [TO]
    assert row(cx)[0] == "send_failed" and row(cx)[1] is None


def test_ses_suppressed_outcome_drafts_without_recipient(cx):
    send = ses(outcome="suppressed", mid=None, cx=cx)
    res, drafted = run(cx, send)
    assert res[0]["status"] == "suppressed" and [d["to"] for d in drafted] == [None]


def test_a_box_that_cannot_be_recorded_is_not_sent(cx, monkeypatch):
    real = cns.record_shipment

    def failing(cx_, **f):
        if f.get("status") == "sending":
            raise sqlite3.OperationalError("disk full")
        return real(cx_, **f)
    monkeypatch.setattr(cns, "record_shipment", failing)
    send = ses(cx=cx)
    res, drafted = run(cx, send)
    assert send.calls == [] and res[0]["status"] == "send_failed"
    assert [d["to"] for d in drafted] == [None], "an addressed draft invites a duplicate"


def test_an_outcome_that_cannot_be_written_leaves_the_row_sending_and_unsent_again(cx):
    class Flaky:
        """The UPDATE after the send fails; everything else passes through."""
        def __init__(self, inner):
            self.inner = inner

        def execute(self, sql, *a):
            if sql.lstrip().upper().startswith("UPDATE SHIPMENTS"):
                raise sqlite3.OperationalError("locked")
            return self.inner.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.inner, name)
    flaky = Flaky(cx)
    send = ses(cx=cx)
    res, _ = run(flaky, send)
    assert len(send.calls) == 1
    assert row(cx)[0] == "sending"
    assert "left 'sending'" in (res[0]["record_error"] or "")
    run(cx, send)
    assert len(send.calls) == 1


def test_two_boxes_are_one_ses_email_and_both_rows_are_claimed(cx):
    send = ses(cx=cx)
    res, _ = run(cx, send, html=TWO_BOXES)
    assert len(send.calls) == 1 and len(res) == 2
    assert {r["status"] for r in res} == {"sent"}
    assert row(cx, N[0])[0] == "sent" and row(cx, N[1])[0] == "sent"


def test_a_drop_ship_hold_is_never_sent_by_ses(cx, monkeypatch):
    from dashboard import tracking_recipient as trc
    monkeypatch.setattr(trc, "dropship_holds", lambda c: None)   # unreadable: hold
    send = ses(cx=cx)
    res, drafted = run(cx, send)
    assert send.calls == [] and res[0]["confidence"] == "dropship-held"


# ── The same email on both paths ───────────────────────────────────────────

def test_ses_gets_exactly_the_email_ghl_gets(cx, tmp_path):
    send = ses(cx=cx)
    run(cx, send)
    ghl_calls = []

    def ghl(to, subject, html, text):
        ghl_calls.append({"to": to, "subject": subject, "html": html, "text": text})
        return "ghl-1"
    other = sqlite3.connect(str(tmp_path / "other.db"))
    init_tracking_schema(other)
    handle_confirmation(confirmation("Tobias Quill"), "m1", other, FOUND, drafts(),
                        send_fn=ghl, auto_send=True, dry_run=False)
    assert send.calls == ghl_calls


def test_the_ses_sender_is_transactional_with_the_ghl_display_name(monkeypatch):
    from dashboard import ses_mail
    got = {}

    def deliver(connect, to, subject, text, html=None, **kw):
        got.update(kw, to=to, subject=subject, text=text, html=html)
        with connect() as c:
            got["cx"] = c
        return "ses", "m-1"
    monkeypatch.setattr(ses_mail, "deliver", deliver)
    fn = cns.make_ses_send_fn()
    sentinel = object()
    assert fn(sentinel, to=TO, subject="S", html="<p>H</p>", text="T") == ("ses", "m-1")
    assert got["marketing"] is False and got["from_name"] == "Dr. Glen Swartwout"
    assert got["cx"] is sentinel
    assert (got["subject"], got["text"], got["html"]) == ("S", "T", "<p>H</p>")



# ── Review round 2 ─────────────────────────────────────────────────────────

def test_a_box_another_run_recorded_is_neither_sent_nor_drafted(cx, monkeypatch):
    """Two cron runs both pass the 'already processed' check. The loser must not leave
    an addressed draft: the winner may have mailed the person already."""
    real = cns.record_shipment

    def raced(cx_, **f):
        if f.get("status") == "sending":
            real(cx_, **{**f, "status": "sent"})      # the other run got there first
            return None
        return real(cx_, **f)
    monkeypatch.setattr(cns, "record_shipment", raced)
    send = ses(cx=cx)
    res, drafted = run(cx, send)
    assert send.calls == [] and drafted == []
    assert res[0]["status"] == "skipped"
    assert row(cx)[0] == "sent", "the winner's row must be left as it is"


def test_a_failed_claim_drafts_with_no_recipient(cx, monkeypatch):
    def failing(cx_, **f):
        raise sqlite3.IntegrityError("UNIQUE constraint failed")
    monkeypatch.setattr(cns, "record_shipment", failing)
    send = ses(cx=cx)
    res, drafted = run(cx, send)
    assert send.calls == [] and [d["to"] for d in drafted] == [None]


def test_a_draft_that_fails_after_ses_sent_nothing_leaves_no_row_sending(cx):
    def broken_draft(to, subject, html, text):
        raise RuntimeError("gmail down")
    broken_draft.calls = []
    send = ses(outcome=None, mid=None, cx=cx)
    res, _ = run(cx, send, draft_fn=broken_draft)
    assert row(cx)[0] == "send_failed"
    assert "draft failed" in row(cx)[2]


def test_filemaker_does_not_settle_a_hub_name_conflict(cx):
    from dashboard import tracking_name_lookup as tnl
    add_person(cx, "first.t@example.com", name="Tobias Quill")
    add_person(cx, "second.t@example.com", first="Tobias", last="Quill")
    send = ses(cx=cx)
    res = handle_confirmation(confirmation("Tobias Quill"), "m1", cx,
                              lambda n: tnl.find_by_name(cx, n), drafts(), send_fn=send,
                              auto_send=True, dry_run=False,
                              address_resolve=lambda s: {"email": "second.t@example.com",
                                                         "source": "fmp",
                                                         "conflict": False})
    assert send.calls == [] and res[0]["confidence"] == "conflict"
