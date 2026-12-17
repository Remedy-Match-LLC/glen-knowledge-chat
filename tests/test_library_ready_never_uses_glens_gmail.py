# tests/test_library_ready_never_uses_glens_gmail.py
"""The free-ebook "library ready" email never goes out from Glen's own Gmail.

2026-10-29: about 50 a day of these, to anyone who typed an address into the public
opt-in form, filled his Gmail's daily cap and drew "Message blocked" bounces. His
own replies then bounced too. They now go through GHL/Mailgun only.
"""
import importlib
import sys
import threading
from pathlib import Path

import pytest


@pytest.fixture
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import app as a
    importlib.reload(a)
    return a


@pytest.fixture
def transports(appmod, monkeypatch):
    sent = []
    from dashboard import ghl_email, inbox
    monkeypatch.setattr(inbox, "send_email", lambda *a, **k: sent.append("gmail"))
    monkeypatch.setattr(ghl_email, "is_configured", lambda: True)
    monkeypatch.setattr(ghl_email, "send_via_ghl", lambda *a, **k: sent.append("ghl"))
    for k, v in (("SMTP_HOST", "smtp.gmail.com"), ("SMTP_USER", "glen@x.com"),
                 ("SMTP_PASS", "fake")):
        monkeypatch.setenv(k, v)
    import smtplib
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: sent.append("smtp") or 1 / 0)
    return sent


def test_bulk_skips_gmail_and_smtp(appmod, transports):
    assert appmod._send_full_report_email("a@b.co", "", "s", "b", bulk=True) == ("ghl", None)
    assert transports == ["ghl"]


def test_bulk_skips_smtp_when_ghl_fails(appmod, transports, monkeypatch):
    from dashboard import ghl_email
    monkeypatch.setattr(ghl_email, "send_via_ghl", lambda *a, **k: 1 / 0)
    via, _ = appmod._send_full_report_email("a@b.co", "", "s", "b", bulk=True)
    assert via == "console-log" and transports == []


def test_other_mail_still_prefers_gmail(appmod, transports):
    assert appmod._send_full_report_email("a@b.co", "", "s", "b")[0] == "gmail-api"
    assert transports == ["gmail"]


def _now_threads(monkeypatch):
    real = threading.Thread

    class Now(real):
        def start(self):
            self.run()
    monkeypatch.setattr(threading, "Thread", Now)


def _optin(appmod, email="lead@x.com"):
    return appmod.app.test_client().post("/api/ebook/optin", json={
        "email": email, "ebook_slug": "healing-glaucoma-starter",
        "source_site": "healingglaucoma.com"})


def _guard_rows(appmod):
    import sqlite3
    cx = sqlite3.connect(appmod.LOG_DB)
    return cx.execute("SELECT COUNT(*) FROM ebook_library_welcome_sent").fetchone()[0]


def test_the_optin_sends_bulk_without_logging_the_link(appmod, monkeypatch):
    calls = []
    monkeypatch.setattr(appmod, "_send_full_report_email",
                        lambda *a, **k: calls.append(k) or ("ghl", None))
    real = threading.Thread

    class Now(real):
        def start(self):
            self.run()
    monkeypatch.setattr(threading, "Thread", Now)
    r = appmod.app.test_client().post("/api/ebook/optin", json={
        "email": "lead@x.com", "ebook_slug": "healing-glaucoma-starter",
        "source_site": "healingglaucoma.com"})
    assert r.status_code == 200
    assert calls == [{"bulk": True, "log_body": False}]


def test_a_failed_send_never_logs_the_link_and_frees_the_guard(appmod, transports,
                                                                monkeypatch, capsys):
    """Review round 2: run the REAL sender with GHL failing, and read the logs."""
    from dashboard import ghl_email
    raised = []

    def boom(to, subject, *, html=None, text=None, **k):
        raised.append(text or "")
        raise RuntimeError("GHL rejected: " + (text or ""))   # an error that quotes the body
    monkeypatch.setattr(ghl_email, "send_via_ghl", boom)
    monkeypatch.setattr(appmod, "portal_link", lambda t: "https://x.test/p/SECRET-LINK-123")
    _now_threads(monkeypatch)
    assert _optin(appmod).status_code == 200
    got = capsys.readouterr()
    assert "SECRET-LINK-123" not in got.out + got.err
    assert raised and "SECRET-LINK-123" in raised[0]     # the error really held the link
    assert transports == []
    assert _guard_rows(appmod) == 0          # the next opt-in tries again


def test_a_sent_email_keeps_the_guard(appmod, transports, monkeypatch):
    _now_threads(monkeypatch)
    assert _optin(appmod).status_code == 200
    assert transports == ["ghl"] and _guard_rows(appmod) == 1
    assert _optin(appmod).status_code == 200
    assert transports == ["ghl"]             # once per address and ebook


def test_a_junk_address_never_reaches_ghl(appmod, transports, monkeypatch):
    _now_threads(monkeypatch)
    assert _optin(appmod, "someone@example.com").status_code == 200
    assert transports == [] and _guard_rows(appmod) == 1


# ── Amazon SES first (Glen, 2026-10-29: "yes") ───────────────────────────────
class _FakeSES:
    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def send_email(self, **kw):
        self.attempts = getattr(self, "attempts", 0) + 1
        if self.fail:
            raise self.fail(kw["Content"]["Raw"]["Data"].decode())
        self.calls.append(kw)
        return {"MessageId": "m-1"}


@pytest.fixture
def ses(appmod, transports, monkeypatch):
    from dashboard import ses_mail
    fake = _FakeSES()
    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=fake, **k))
    monkeypatch.setenv("SES_SEND_ENABLED", "1")
    monkeypatch.setenv("SES_CONFIGURATION_SET", "remedymatch-events")
    _now_threads(monkeypatch)
    return fake


def test_ses_sends_it_and_nothing_else_does(appmod, transports, ses, monkeypatch):
    monkeypatch.setattr(appmod, "portal_link", lambda t: "https://x.test/p/SECRET-LINK-9")
    assert _optin(appmod).status_code == 200
    assert len(ses.calls) == 1 and transports == []
    raw = ses.calls[0]["Content"]["Raw"]["Data"].decode()
    assert "To: lead@x.com" in raw and "Reply-To: drglenswartwout@gmail.com" in raw
    assert "SECRET-LINK-9" in raw
    assert "List-Unsubscribe-Post" in raw      # card #1329: a way out besides "Report spam"
    assert _guard_rows(appmod) == 1


def test_ses_off_falls_back_to_ghl(appmod, transports, ses, monkeypatch):
    monkeypatch.setenv("SES_SEND_ENABLED", "")
    assert _optin(appmod).status_code == 200
    assert ses.calls == [] and transports == ["ghl"]


def test_an_ses_failure_falls_back_to_ghl_and_never_logs_the_link(appmod, transports, ses,
                                                                  monkeypatch, capsys):
    from botocore.exceptions import ClientError
    ses.fail = lambda raw: ClientError({"Error": {"Code": "MessageRejected", "Message": raw},
                                             "ResponseMetadata": {"HTTPStatusCode": 400}},
                                       "SendEmail")
    monkeypatch.setattr(appmod, "portal_link", lambda t: "https://x.test/p/SECRET-LINK-9")
    assert _optin(appmod).status_code == 200
    assert ses.attempts == 1 and transports == ["ghl"]
    got = capsys.readouterr()
    assert "SECRET-LINK-9" not in got.out + got.err


def test_a_suppressed_lead_gets_nothing_from_either(appmod, transports, ses):
    """Called directly: the opt-in route's own check would stop it first (round 1)."""
    from dashboard import db, email_suppression as es
    with db.connect(appmod.LOG_DB) as cx:
        es.init_table(cx)
        es.add(cx, "lead@x.com", "hard", "bounce", "test")
    appmod._send_library_ready_mail("lead@x.com", "", "s", "b", "healing-glaucoma-starter")
    assert not getattr(ses, "attempts", 0) and transports == []


def test_ses_without_its_configuration_set_stays_off(appmod, transports, ses, monkeypatch):
    monkeypatch.setenv("SES_CONFIGURATION_SET", "")
    assert _optin(appmod).status_code == 200
    assert not getattr(ses, "attempts", 0) and transports == ["ghl"]


def test_no_connection_is_held_across_the_ses_call(appmod, transports, ses, monkeypatch):
    from dashboard import db
    open_now = []
    real_connect = db.connect

    class Tracked:
        def __init__(self, *a, **k):
            self.c = real_connect(*a, **k)

        def __enter__(self):
            open_now.append(1)
            return self.c.__enter__()

        def __exit__(self, *e):
            open_now.pop()
            return self.c.__exit__(*e)
    monkeypatch.setattr(db, "connect", Tracked)
    seen = []
    from dashboard import ses_mail
    real_send = ses_mail.send
    monkeypatch.setattr(ses_mail, "send",
                        lambda *a, **k: seen.append(len(open_now)) or real_send(*a, **k))
    appmod._send_library_ready_mail("lead@x.com", "", "s", "b", "healing-glaucoma-starter")
    assert seen == [0] and len(ses.calls) == 1


def test_a_junk_address_never_reaches_ses(appmod, transports, ses):
    assert _optin(appmod, "someone@example.com").status_code == 200
    assert ses.calls == [] and transports == [] and _guard_rows(appmod) == 1


def test_an_unclear_ses_failure_never_sends_a_second_copy(appmod, transports, ses):
    """A timeout after AWS accepted it: GHL must not send again (review round 2)."""
    from botocore.exceptions import ReadTimeoutError
    ses.fail = lambda raw: ReadTimeoutError(endpoint_url="https://email.us-west-2.amazonaws.com")
    assert _optin(appmod).status_code == 200
    assert transports == [] and _guard_rows(appmod) == 1


def test_ses_unreachable_falls_back_to_ghl(appmod, transports, ses):
    from botocore.exceptions import EndpointConnectionError
    ses.fail = lambda raw: EndpointConnectionError(endpoint_url="https://x")
    assert _optin(appmod).status_code == 200
    assert transports == ["ghl"]


# ── round 3: each settled branch, on its own ─────────────────────────────────
def _seed_guard(appmod, email="lead@x.com", slug="healing-glaucoma-starter"):
    import sqlite3
    cx = sqlite3.connect(appmod.LOG_DB)
    cx.execute("CREATE TABLE IF NOT EXISTS ebook_library_welcome_sent (email TEXT, "
               "ebook_slug TEXT, sent_at TEXT, PRIMARY KEY(email, ebook_slug))")
    cx.execute("INSERT OR IGNORE INTO ebook_library_welcome_sent VALUES (?,?,'x')", (email, slug))
    cx.commit()


@pytest.fixture
def fallback_spy(appmod, monkeypatch):
    calls = []
    real = appmod._send_full_report_email
    monkeypatch.setattr(appmod, "_send_full_report_email",
                        lambda *a, **k: calls.append(1) or real(*a, **k))
    return calls


def test_ses_suppressed_settles_without_the_fallback(appmod, transports, ses, fallback_spy):
    from dashboard import db, email_suppression as es
    with db.connect(appmod.LOG_DB) as cx:
        es.init_table(cx)
        es.add(cx, "lead@x.com", "hard", "bounce", "test")
    _seed_guard(appmod)
    appmod._send_library_ready_mail("lead@x.com", "", "s", "b", "healing-glaucoma-starter")
    assert fallback_spy == [] and transports == [] and _guard_rows(appmod) == 1


def test_ses_junk_settles_without_the_fallback(appmod, transports, ses, fallback_spy):
    _seed_guard(appmod, "someone@example.com")
    appmod._send_library_ready_mail("someone@example.com", "", "s", "b",
                                    "healing-glaucoma-starter")
    assert fallback_spy == [] and _guard_rows(appmod) == 1


def test_a_successful_ses_send_logs_neither_address_nor_link(appmod, transports, ses,
                                                              monkeypatch, capsys):
    monkeypatch.setattr(appmod, "portal_link", lambda t: "https://x.test/p/SECRET-LINK-9")
    _optin(appmod, "unique.lead@x.com")
    got = capsys.readouterr()
    assert len(ses.calls) == 1
    assert "SECRET-LINK-9" not in got.out + got.err
    assert "unique.lead" not in got.out + got.err


def test_a_raising_fallback_frees_the_guard_and_logs_no_link(appmod, monkeypatch, capsys):
    monkeypatch.setenv("SES_SEND_ENABLED", "")
    monkeypatch.setattr(appmod, "_send_full_report_email",
                        lambda em, n, s, body, **k: (_ for _ in ()).throw(RuntimeError(body)))
    _seed_guard(appmod)
    appmod._send_library_ready_mail("lead@x.com", "", "s", "SECRET-LINK-7",
                                    "healing-glaucoma-starter")
    got = capsys.readouterr()
    assert "SECRET-LINK-7" not in got.out + got.err and _guard_rows(appmod) == 0


def test_a_marketing_optout_is_honoured_by_the_library_email(appmod, transports, ses):
    """It offers "stop all marketing email" since card #1329, so it must stop too. Someone
    can opt out between the first check and the send."""
    from dashboard import db, email_suppression as es
    with db.connect(appmod.LOG_DB) as cx:
        es.init_table(cx)
        es.add_optout(cx, "lead@x.com", "test")
    appmod._send_library_ready_mail("lead@x.com", "", "s", "b", "healing-glaucoma-starter")
    assert ses.calls == [] and transports == []


def test_a_fault_in_the_ses_helper_falls_back_to_ghl(appmod, transports, ses, monkeypatch):
    from dashboard import ses_mail
    monkeypatch.setattr(ses_mail, "deliver", lambda *a, **k: 1 / 0)
    appmod._send_library_ready_mail("lead@x.com", "", "s", "b", "healing-glaucoma-starter")
    assert transports == ["ghl"]
