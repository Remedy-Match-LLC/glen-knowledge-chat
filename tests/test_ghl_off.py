"""GHL_OFF: the switch that stops every network call the app makes to GoHighLevel.

GoHighLevel is cancelled on Sat 12 Dec 2026. With GHL_OFF set to 1, true or yes, no
request may reach a GHL host, and each caller degrades the way it already does when
GHL is unconfigured or failing: the next path in its cascade runs, or the step is
skipped with a logged "ghl-off" reason and a return value the caller already handles.

Every test runs behind `net`, which replaces requests, urllib and the curl subprocess
with a recorder that answers like GHL would. Recording is used rather than raising,
because most callers catch exceptions: a raised assertion could be swallowed and the
test pass anyway. Each "on" test proves the same recorder does see the GHL call when
the switch is unset, so an "off" test's empty list is evidence and not a blind spot.

The pytest guards in ghl_email and app.ghl_upsert_contact are removed in the "on"
tests (PYTEST_CURRENT_TEST deleted), so the GHL call really is attempted. That is safe
only because `net` answers every request locally.
"""
import http.client
import importlib.util
import json
import smtplib
import sqlite3
import subprocess
import urllib.request
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
GHL_HOSTS = ("leadconnectorhq.com", "gohighlevel.com", "msgsndr.com")
FAKE = {"contact": {"id": "c1"}, "id": "c1", "messageId": "m1", "contacts": [],
        "pipelines": [], "opportunities": [], "meta": {"total": 0}}


def _is_ghl(text):
    return any(h in str(text) for h in GHL_HOSTS)


class _Resp:
    status_code = 200
    status = 200
    text = json.dumps(FAKE)

    def json(self):
        return json.loads(json.dumps(FAKE))

    def raise_for_status(self):
        return None

    # urllib shape
    def read(self):
        return self.text.encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def net(monkeypatch):
    """Record every outbound call. Returns the list of (transport, url-or-argv)."""
    calls = []

    def _req(method):
        def f(url, *a, **k):
            calls.append(("requests", str(url)))
            return _Resp()
        return f

    for m in ("get", "post", "put", "delete", "patch"):
        monkeypatch.setattr(requests, m, _req(m))
    monkeypatch.setattr(requests, "request",
                        lambda method, url, *a, **k: calls.append(("requests", str(url))) or _Resp())
    monkeypatch.setattr(requests.Session, "request",
                        lambda self, method, url, *a, **k:
                        calls.append(("requests", str(url))) or _Resp())

    def _urlopen(req, *a, **k):
        calls.append(("urllib", str(getattr(req, "full_url", req))))
        return _Resp()
    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)

    real_run = subprocess.run

    def _run(args, *a, **k):
        argv = " ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args)
        if _is_ghl(argv) or "curl" in argv.split(" ")[0]:
            calls.append(("curl", argv))
            return subprocess.CompletedProcess(args, 0, stdout=json.dumps(FAKE), stderr="")
        return real_run(args, *a, **k)
    monkeypatch.setattr(subprocess, "run", _run)

    # Mail and HTTP transports the "on" tests could otherwise reach for real (round 1).
    class _SMTP:
        def __init__(self, host="", *a, **k):
            calls.append(("smtp", f"connect {host}"))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __getattr__(self, name):         # starttls, login, ehlo, quit ...
            return lambda *a, **k: None

        def sendmail(self, frm, to, msg, *a, **k):
            calls.append(("smtp", f"sendmail {to}"))
            return {}

        def send_message(self, msg, *a, **k):
            calls.append(("smtp", f"send_message {msg.get('To')}"))
            return {}
    monkeypatch.setattr(smtplib, "SMTP", _SMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _SMTP)

    class _Boto:
        def __init__(self, service):
            self.service = service

        def __getattr__(self, op):
            def f(*a, **k):
                calls.append(("boto3", f"{self.service}.{op}"))
                return {"MessageId": "fake-boto"}
            return f
    try:
        import boto3
        import boto3.session
        monkeypatch.setattr(boto3, "client", lambda service, *a, **k: _Boto(service))
        monkeypatch.setattr(boto3.session.Session, "client",
                            lambda self, service, *a, **k: _Boto(service))
    except ImportError:
        pass

    def _connect(self):
        calls.append(("http.client", f"{self.host}:{self.port}"))
        raise OSError("test net: no real connection")
    monkeypatch.setattr(http.client.HTTPConnection, "connect", _connect)
    monkeypatch.setattr(http.client.HTTPSConnection, "connect", _connect)
    return calls


def real_sends(calls):
    """Anything that would have left the machine as mail or raw HTTP."""
    return [c for c in calls if c[0] in ("smtp", "boto3", "http.client")]


def ghl_hits(calls):
    return [c for c in calls if _is_ghl(c[1])]


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setenv("GHL_OFF", "1")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.delenv("GHL_OFF", raising=False)


@pytest.fixture
def live(monkeypatch):
    """Call it in the test body to lift the pytest guards, so the GHL path is really
    attempted (into `net`). pytest sets PYTEST_CURRENT_TEST after fixture setup, so
    deleting it in a fixture would be undone before the test runs."""
    return lambda: monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)


@pytest.fixture
def ghl_creds(monkeypatch):
    monkeypatch.setenv("GHL_PIT", "pit-fake")
    monkeypatch.setenv("GHL_LOCATION_ID", "loc-fake")


@pytest.fixture
def appmod(monkeypatch):
    # No skip: a broken app import must fail these checks, not hide them (review round 2).
    import app as _app
    monkeypatch.setattr(_app, "GHL_API_KEY", "v1-fake")
    return _app


# ── The switch itself ────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "yes", " Yes "])
def test_truthy_values_turn_it_off(monkeypatch, raw):
    from dashboard.ghl import ghl_off
    monkeypatch.setenv("GHL_OFF", raw)
    assert ghl_off() is True


@pytest.mark.parametrize("raw", ["", "0", "false", "no", "off"])
def test_other_values_leave_it_on(monkeypatch, raw):
    from dashboard.ghl import ghl_off
    monkeypatch.setenv("GHL_OFF", raw)
    assert ghl_off() is False


# ── dashboard/ghl_email.py ───────────────────────────────────────────────────

def test_is_configured_is_false_when_off(off, ghl_creds):
    from dashboard import ghl_email
    assert ghl_email.is_configured() is False


def test_is_configured_is_true_when_on(on, ghl_creds):
    from dashboard import ghl_email
    assert ghl_email.is_configured() is True


def test_send_via_ghl_raises_ghl_off_and_calls_nothing(off, ghl_creds, live, net):
    live()
    from dashboard import ghl_email
    with pytest.raises(RuntimeError, match="ghl-off"):
        ghl_email.send_via_ghl("a@example.com", "s", text="b")
    assert ghl_hits(net) == []


def test_send_via_ghl_reaches_ghl_when_on(on, ghl_creds, live, net):
    live()
    from dashboard import ghl_email
    res = ghl_email.send_via_ghl("a@example.com", "s", text="b")
    assert res["via"] == "ghl"
    assert len(ghl_hits(net)) == 2          # contact upsert, then the message


def test_the_low_level_post_refuses_when_off(off, ghl_creds, net):
    # A future caller of _upsert_contact with no guard of its own is still covered.
    from dashboard import ghl_email
    with pytest.raises(RuntimeError, match="ghl-off"):
        ghl_email._upsert_contact("a@example.com")
    assert ghl_hits(net) == []


def test_the_low_level_post_reaches_ghl_when_on(on, ghl_creds, net):
    from dashboard import ghl_email
    assert ghl_email._upsert_contact("a@example.com") == "c1"
    assert len(ghl_hits(net)) == 1


def test_sms_is_skipped_with_the_reason(off, ghl_creds, live, net):
    live()
    from dashboard import ghl_email
    assert ghl_email.send_sms_via_ghl("a@example.com", "hi") == {"skipped": "ghl-off"}
    assert ghl_hits(net) == []


def test_sms_reaches_ghl_when_on(on, ghl_creds, live, net):
    live()
    from dashboard import ghl_email
    assert ghl_email.send_sms_via_ghl("a@example.com", "hi")["via"] == "ghl-sms"
    assert len(ghl_hits(net)) == 2


# ── dashboard/ghl.py (v1 reads: name lookup, pipeline widget) ────────────────

def test_v1_reads_make_no_call_when_off(off, net):
    from dashboard import cache, ghl
    cache.clear()
    assert ghl.find_contact_by_name("Ann Example") is None
    out = ghl.opportunities_by_stage()
    assert out["empty"] is True and "ghl-off" in out["message"]
    with pytest.raises(RuntimeError, match="ghl-off"):
        ghl.pipelines()
    cache.clear()
    assert ghl_hits(net) == []


def test_v1_reads_reach_ghl_when_on(on, net):
    from dashboard import cache, ghl
    cache.clear()
    ghl.find_contact_by_name("Ann Example")
    ghl.pipelines()
    cache.clear()
    assert len(ghl_hits(net)) == 2


# ── dashboard/inbox.py send_bulk ─────────────────────────────────────────────

@pytest.fixture
def bulk(monkeypatch, tmp_path, ghl_creds):
    from dashboard import email_suppression as es
    from dashboard import inbox, ses_mail
    path = str(tmp_path / "inbox.db")
    with sqlite3.connect(path) as c:
        es.init_table(c)
    monkeypatch.setattr(inbox, "_db_path", lambda: path)
    monkeypatch.setattr(inbox, "_is_undeliverable", lambda e: False)
    monkeypatch.setenv("BULK_VIA_GHL", "1")
    # SES fails: it surely sent nothing, so the cascade moves on.
    monkeypatch.setattr(ses_mail, "deliver", lambda *a, **k: (None, None))
    gmail = []
    monkeypatch.setattr(inbox, "send_email",
                        lambda *a, **k: gmail.append(a[0]) or {"id": "g1", "via": "gmail"})
    return gmail


def test_send_bulk_skips_only_the_ghl_fallback_when_off(off, bulk, net, capsys, live):
    live()
    from dashboard import inbox
    res = inbox.send_bulk("a@example.com", "s", "b")
    assert res["via"] == "gmail" and bulk == ["a@example.com"]
    assert ghl_hits(net) == []
    assert "ghl-off" in capsys.readouterr().out


def test_send_bulk_uses_ghl_when_on(on, bulk, net, live):
    live()
    from dashboard import inbox
    res = inbox.send_bulk("a@example.com", "s", "b")
    assert res["via"] == "ghl" and bulk == []
    assert len(ghl_hits(net)) == 2


# ── app.py: the curl helpers, the contact upsert, the welcome cascade ────────

@pytest.mark.parametrize("helper,args", [("_ghl_get", ("/contacts/lookup", {"email": "a@x.co"})),
                                         ("_ghl_post", ("/contacts/", {"email": "a@x.co"})),
                                         ("_ghl_put", ("/contacts/c1", {"tags": []}))])
def test_app_helpers_return_ghl_off_and_call_nothing(off, appmod, net, capsys, helper, args):
    data, err = getattr(appmod, helper)(*args)
    assert (data, err) == (None, "ghl-off")
    assert ghl_hits(net) == []
    out = capsys.readouterr().out
    assert "ghl-off" in out and "a@x.co" not in out      # the log never carries the address


@pytest.mark.parametrize("helper,args", [("_ghl_get", ("/contacts/lookup", {"email": "a@x.co"})),
                                         ("_ghl_post", ("/contacts/", {"email": "a@x.co"})),
                                         ("_ghl_put", ("/contacts/c1", {"tags": []}))])
def test_app_helpers_reach_ghl_when_on(on, appmod, net, helper, args):
    data, err = getattr(appmod, helper)(*args)
    assert err is None and data == FAKE
    assert len(ghl_hits(net)) == 1


def test_contact_upsert_returns_ghl_off(off, appmod, live, net, monkeypatch):
    live()
    # It stops before the helpers too, so no tag or welcome decision is computed for it.
    helper_calls = []
    monkeypatch.setattr(appmod, "_ghl_get", lambda *a, **k: helper_calls.append(a) or (None, "x"))
    monkeypatch.setattr(appmod, "_ghl_post", lambda *a, **k: helper_calls.append(a) or (None, "x"))
    assert appmod.ghl_upsert_contact("a@example.com") == (None, False, "ghl-off")
    assert helper_calls == []
    assert ghl_hits(net) == []


def test_contact_upsert_reaches_ghl_when_on(on, appmod, live, net, monkeypatch):
    live()
    from dashboard import sequence_triggers as st
    monkeypatch.setattr(st, "welcome_flag", lambda: False)
    cid, created, err = appmod.ghl_upsert_contact("a@example.com")
    assert err is None and cid == "c1"
    assert ghl_hits(net)


def test_tag_update_and_merge_mark_degrade_to_an_error(off, appmod, net):
    assert appmod.ghl_update_tags("a@example.com", add=["x"]) == (None, "ghl-off")
    assert appmod.ghl_mark_merged("a@example.com", 7, True) == (None, "ghl-off")
    assert ghl_hits(net) == []


def smtp_sends(calls):
    return [c[1] for c in calls if c[0] == "smtp" and c[1].startswith("sendmail")]


@pytest.fixture
def welcome(appmod, monkeypatch):
    monkeypatch.delenv("BULK_VIA_GHL", raising=False)
    monkeypatch.setattr(appmod, "GHL_MAGIC_WORKFLOW", "wf-fake")
    from dashboard import sequence_triggers as st
    monkeypatch.setattr(st, "welcome_flag", lambda: False)
    return appmod


def test_welcome_falls_to_smtp_when_off(off, welcome, net, monkeypatch, live):
    live()
    monkeypatch.setenv("SMTP_HOST", "smtp.example.com")
    monkeypatch.setenv("SMTP_USER", "u")
    monkeypatch.setenv("SMTP_PASS", "p")
    via, err = welcome.send_portal_welcome_email("a@example.com", "Ann", "https://x/login")
    assert via == "smtp" and err is None
    assert smtp_sends(net) == ["sendmail ['a@example.com']"]
    assert ghl_hits(net) == []


def test_welcome_with_no_smtp_is_a_visible_console_log_when_off(off, welcome, net, monkeypatch, live):
    live()
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS"):
        monkeypatch.delenv(k, raising=False)
    via, err = welcome.send_portal_welcome_email("a@example.com", "Ann", "https://x/login")
    assert via == "console-log" and err
    assert ghl_hits(net) == [] and real_sends(net) == []
    # The GHL workflow cannot have delivered, so the once-only guard is released for a retry.
    assert welcome._welcome_surely_not_delivered(via) is True


def test_welcome_uses_the_ghl_workflow_when_on(on, welcome, net, monkeypatch, live):
    live()
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS"):
        monkeypatch.delenv(k, raising=False)
    via, err = welcome.send_portal_welcome_email("a@example.com", "Ann", "https://x/login")
    assert via == "ghl-workflow"
    assert any("/workflows/wf-fake/run" in c[1] for c in ghl_hits(net))
    assert real_sends(net) == []
    assert welcome._welcome_surely_not_delivered("console-log") is False


# Production sets BULK_VIA_GHL=1, so the welcome goes through send_bulk (review round 1).

def test_welcome_with_bulk_via_ghl_goes_to_gmail_when_off(off, welcome, bulk, net, live):
    live()
    via, err = welcome.send_portal_welcome_email("a@example.com", "Ann", "https://x/login")
    assert via == "gmail" and err is None
    assert bulk == ["a@example.com"]
    assert ghl_hits(net) == [] and real_sends(net) == []


def test_welcome_with_bulk_via_ghl_uses_ghl_when_on(on, welcome, bulk, net, live):
    live()
    via, err = welcome.send_portal_welcome_email("a@example.com", "Ann", "https://x/login")
    assert via == "ghl" and bulk == []
    assert len(ghl_hits(net)) == 2 and real_sends(net) == []


def test_the_debug_route_is_gone(appmod):
    assert not hasattr(appmod, "debug_ghl")
    assert appmod.app.test_client().get("/debug-ghl").status_code == 404


# ── The query string never reaches the log (review round 2) ─────────────────

def test_the_skip_log_drops_a_query_string_and_fragment(off, appmod, net, capsys):
    data, err = appmod._ghl_get("/contacts/lookup?email=ann%40example.com#frag")
    assert (data, err) == (None, "ghl-off")
    out = capsys.readouterr().out
    assert "ghl-off: skipped GET /contacts/lookup\n" in out
    assert "ann" not in out and "example" not in out and "frag" not in out


# ── New-scan notice keeps the reason (review round 1) ────────────────────────

def test_new_scan_failure_log_names_ghl_off(off, appmod, ghl_creds, net, live, monkeypatch,
                                             tmp_path, capsys):
    live()
    from dashboard import ses_mail
    monkeypatch.setattr(appmod, "LOG_DB", str(tmp_path / "log.db"))
    monkeypatch.setattr(ses_mail, "deliver", lambda *a, **k: (None, None))
    appmod._send_new_scan_email("a@example.com", "2026-12-12", 9, "tok")
    out = capsys.readouterr().out
    assert "[new-scan-email] GHL send failed: RuntimeError (ghl-off)" in out
    assert "a@example.com" not in out
    assert ghl_hits(net) == [] and real_sends(net) == []


# ── Readiness: who goes silent under GHL_OFF (review round 1) ────────────────

READINESS_KEYS = ("SEQ_WELCOME_ENABLED", "SEQ_SCAN_REMINDER_ENABLED",
                  "SEQ_REORDER_REMINDER_ENABLED", "TRACKING_EMAIL_TRANSPORT",
                  "SUPPLEMENT_REVIEW_EMAIL_TRANSPORT", "LIVE_INVITE_TRANSPORT")


@pytest.fixture
def unready(monkeypatch):
    for k in READINESS_KEYS:
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def ready(monkeypatch):
    for k in READINESS_KEYS[:3]:
        monkeypatch.setenv(k, "1")
    for k in READINESS_KEYS[3:]:
        monkeypatch.setenv(k, "ses")


def test_readiness_lists_every_sender_with_no_other_path(unready):
    from dashboard.ghl import ghl_off_readiness
    silent = ghl_off_readiness()
    assert [s["env"] for s in silent] == list(READINESS_KEYS) + [None]
    assert "C2 nurture" in silent[-1]["name"]
    assert all(set(s) == {"name", "env", "needs"} for s in silent)


def test_readiness_lists_only_the_c2_nurture_once_every_key_is_set(ready):
    from dashboard.ghl import ghl_off_readiness
    silent = ghl_off_readiness()
    assert [s["env"] for s in silent] == [None]


@pytest.mark.parametrize("key,bad", [("SEQ_WELCOME_ENABLED", "true"),
                                     ("SEQ_SCAN_REMINDER_ENABLED", " 1"),
                                     ("SEQ_REORDER_REMINDER_ENABLED", "0"),
                                     ("TRACKING_EMAIL_TRANSPORT", "ghl"),
                                     ("SUPPLEMENT_REVIEW_EMAIL_TRANSPORT", ""),
                                     ("LIVE_INVITE_TRANSPORT", "sendgrid")])
def test_readiness_flags_each_key_on_its_own(ready, monkeypatch, key, bad):
    from dashboard.ghl import ghl_off_readiness
    monkeypatch.setenv(key, bad)
    assert [s["env"] for s in ghl_off_readiness()] == [key, None]


def test_readiness_route_is_owner_only_and_returns_keys_not_values(appmod, unready, off,
                                                                   monkeypatch):
    c = appmod.app.test_client()
    monkeypatch.setattr(appmod, "_portal_open_is_owner", lambda: False)
    assert c.get("/api/console/ghl-off-readiness").status_code == 403
    monkeypatch.setattr(appmod, "_portal_open_is_owner", lambda: True)
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "a-value-that-must-not-show")
    r = c.get("/api/console/ghl-off-readiness")
    body = r.get_json()
    assert r.status_code == 200 and body["ghl_off"] is True and body["ready"] is False
    assert "LIVE_INVITE_TRANSPORT" in [s["env"] for s in body["silent"]]
    assert "a-value-that-must-not-show" not in r.get_data(as_text=True)


def test_startup_line_names_the_keys_when_off(appmod, unready, off, capsys):
    appmod._ghl_off_readiness_at_startup()
    out = capsys.readouterr().out
    assert "[ghl-off-readiness] !!! warning: GHL_OFF is on and 7 sender(s) will go silent" in out
    assert "SEQ_WELCOME_ENABLED" in out and "C2 nurture" in out


def test_startup_line_is_silent_when_on(appmod, unready, on, capsys):
    appmod._ghl_off_readiness_at_startup()
    assert "ghl-off-readiness" not in capsys.readouterr().out




# ── dashboard/supplement_review_notify.py ────────────────────────────────────

@pytest.fixture
def review(monkeypatch, ghl_creds):
    from dashboard import email_suppression as es
    from dashboard import supplement_reviews as sr
    monkeypatch.setenv("PORTAL_BASE_URL", "https://portal.example.com")
    monkeypatch.delenv("SUPPLEMENT_REVIEW_EMAIL_TRANSPORT", raising=False)
    monkeypatch.setattr(es, "is_suppressed", lambda cx, email: False)
    cx = sqlite3.connect(":memory:")
    sr.init_table(cx)
    rid = sr.create_request(cx, "client@example.com", "Neuro Magnesium", "Acme",
                            source="portal")["id"]
    sr.set_draft(cx, rid, "text")
    sr.set_status(cx, rid, "confirmed", by="Glen")
    yield cx, rid
    cx.close()


def test_review_notice_is_skipped_with_the_reason_when_off(off, review, net, live, capsys):
    live()
    from dashboard import supplement_review_notify as srn
    cx, rid = review
    assert srn.notify_confirmed(cx, rid) == {"sent": False, "reason": "ghl-off"}
    assert ghl_hits(net) == []
    out = capsys.readouterr().out
    assert "ghl-off" in out                            # the skip is logged
    assert "client@example.com" not in out and "client@" not in out   # never the address


def test_a_ghl_off_skip_never_reopens_a_notice_already_sent(off, unconfirmed, net, live,
                                                            monkeypatch):
    # Round 3, S8: a sent row must survive a skip, or the next press sends it twice.
    live()
    from dashboard import supplement_review_notify as srn
    cx, rid = unconfirmed
    srn.init_notice_table(cx)
    cx.execute("INSERT INTO supplement_review_notices (review_id, email, channel, status, "
               "message_id, claim, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
               (rid, "second@example.com", "ses", "sent", "mid-0", "c0", "t0", "t0"))
    cx.commit()
    row = lambda: cx.execute("SELECT * FROM supplement_review_notices WHERE review_id=?",
                             (rid,)).fetchall()
    before = row()
    assert _press(cx, rid) == {"sent": False, "reason": "ghl-off"}
    assert row() == before
    assert srn.resend_pending(cx, rid) is False
    monkeypatch.delenv("GHL_OFF")
    assert _press(cx, rid) == {"sent": False, "reason": "no-transition"}
    assert row() == before
    assert ghl_hits(net) == [] and real_sends(net) == []


def test_review_notice_reaches_ghl_when_on(on, review, net, live):
    live()
    from dashboard import supplement_review_notify as srn
    cx, rid = review
    assert srn.notify_confirmed(cx, rid)["sent"] is True
    assert len(ghl_hits(net)) == 2


# A notice skipped under GHL_OFF stays owed: a later Confirm press sends it (round 1).

@pytest.fixture
def unconfirmed(review):
    from dashboard import supplement_reviews as sr
    cx, _ = review
    rid = sr.create_request(cx, "second@example.com", "Zinc", "Acme", source="portal")["id"]
    sr.set_draft(cx, rid, "text")
    return cx, rid


def _press(cx, rid):
    from dashboard import supplement_reviews_actions as sra
    return sra._exec_confirm({"id": rid}, {"cx": cx, "actor": {"name": "Glen"}})["notified"]


def test_a_ghl_off_skip_is_sent_by_a_later_press_once_ghl_is_back(off, unconfirmed, net, live,
                                                                   monkeypatch):
    live()
    cx, rid = unconfirmed
    assert _press(cx, rid) == {"sent": False, "reason": "ghl-off"}
    assert _press(cx, rid) == {"sent": False, "reason": "ghl-off"}   # still owed, still off
    assert ghl_hits(net) == []
    monkeypatch.delenv("GHL_OFF")
    assert _press(cx, rid)["sent"] is True
    assert len(ghl_hits(net)) == 2
    assert _press(cx, rid) == {"sent": False, "reason": "no-transition"}   # once only
    assert len(ghl_hits(net)) == 2


def test_a_ghl_off_skip_is_sent_through_ses_once_the_transport_is_switched(
        off, unconfirmed, net, live, monkeypatch):
    live()
    from dashboard import email_suppression as es
    from dashboard import ses_mail
    from tests.test_retina_waitlist import _people
    cx, rid = unconfirmed
    es.init_table(cx)
    _people(cx)
    assert _press(cx, rid)["reason"] == "ghl-off"
    monkeypatch.setenv("SUPPLEMENT_REVIEW_EMAIL_TRANSPORT", "ses")
    monkeypatch.setattr(ses_mail, "enabled", lambda: True)
    monkeypatch.setattr(ses_mail, "deliver", lambda *a, **k: ("ses", "mid-1"))
    assert _press(cx, rid) == {"sent": True, "email": "second@example.com", "via": "ses"}
    assert _press(cx, rid) == {"sent": False, "reason": "no-transition"}
    assert ghl_hits(net) == [] and real_sends(net) == []


def test_with_ghl_off_unset_a_repeat_press_still_sends_nothing(on, unconfirmed, net, live):
    # Today's behaviour: only the first move to confirmed notifies, even after a failure.
    live()
    from dashboard import supplement_review_notify as srn
    cx, rid = unconfirmed
    srn.init_notice_table(cx)
    assert _press(cx, rid)["sent"] is True
    cx.execute("UPDATE supplement_review_notices SET status='failed', channel='ses'")
    cx.commit()
    assert _press(cx, rid) == {"sent": False, "reason": "no-transition"}
    assert len(ghl_hits(net)) == 2


# ── dashboard/product_waitlist.py (writes only the queue; never calls GHL) ───

def test_waitlist_confirm_calls_no_ghl_and_keeps_the_in_house_tag(off, net):
    from dashboard import ghl_queue as gq
    from dashboard import product_waitlist as pw
    from tests.test_retina_waitlist import SLUG, TAG, _people, _tags
    cx = sqlite3.connect(":memory:")
    cx.row_factory = sqlite3.Row
    _people(cx)
    pw.init_table(cx)
    gq.init_ghl_queue_table(cx)
    status, token = pw.sign_up(cx, SLUG, "ann@example.com", first_name="Ann")
    assert pw.confirm(cx, token) == SLUG
    assert TAG in _tags(cx, "ann@example.com")
    # The queued row stays pending: the drain refuses under GHL_OFF (below).
    assert cx.execute("SELECT status FROM ghl_write_queue").fetchone()[0] == "pending"
    assert ghl_hits(net) == []


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), ROOT / name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("script", ["sync-ghl-writes.py", "sync-ghl-leads.py"])
def test_the_mac_drains_refuse_when_off(off, net, monkeypatch, capsys, script):
    monkeypatch.setenv("GHL_API_KEY", "v1-fake")
    monkeypatch.setenv("WEBHOOK_SECRET", "hook-fake")
    mod = _load_script(script)
    mod.main()
    assert net == []                       # not even the app's queue is read
    assert "ghl-off" in capsys.readouterr().out


def test_the_write_drain_runs_when_on(on, net, monkeypatch):
    monkeypatch.setenv("GHL_API_KEY", "v1-fake")
    monkeypatch.setenv("WEBHOOK_SECRET", "hook-fake")
    mod = _load_script("sync-ghl-writes.py")
    monkeypatch.setattr(mod, "_render", lambda m, p, payload=None: (
        ({"queue": [{"id": 1, "op": "tag_add", "email": "a@example.com",
                     "payload_json": json.dumps({"tags": ["t"]})}]}, None)
        if m == "GET" else ({}, None)))
    mod.main()
    assert ghl_hits(net)


# ── cns_tracking_watcher.py ──────────────────────────────────────────────────

def test_tracking_with_the_ghl_transport_drafts_everything_when_off(off, tmp_path, monkeypatch):
    from tests.test_tracking_ses_transport import _run_watch
    summary, used, svc = _run_watch(tmp_path, monkeypatch, None)
    assert used == [] and summary["transport"] == "ghl-off"
    assert len(svc.drafts) == 1             # the email waits as a draft, nothing is lost


def test_tracking_with_the_ghl_transport_sends_when_on(on, tmp_path, monkeypatch):
    from tests.test_tracking_ses_transport import _run_watch
    summary, used, _ = _run_watch(tmp_path, monkeypatch, None)
    assert used == ["ghl"] and summary["transport"] == "ghl"


def test_tracking_ses_transport_is_untouched_by_the_switch(off, tmp_path, monkeypatch):
    from tests.test_tracking_ses_transport import _run_watch
    summary, used, _ = _run_watch(tmp_path, monkeypatch, "ses")
    assert used == ["ses"] and summary["transport"] == "ses"


def test_tracking_ghl_send_fn_raises_ghl_off(off, ghl_creds, live, net):
    live()
    import cns_tracking_watcher as cns
    with pytest.raises(RuntimeError, match="ghl-off"):
        cns.make_ghl_send_fn()("a@example.com", "s", "<p>h</p>", "t")
    assert ghl_hits(net) == []


# ── console_push_cron.py ─────────────────────────────────────────────────────

@pytest.fixture
def cron(monkeypatch):
    import console_push_cron as c
    monkeypatch.setattr(c, "GHL_API_KEY", "v1-fake")
    monkeypatch.setattr(c, "GHL_OFF_SECRET", "")
    monkeypatch.setattr(c, "_get_secret",
                        lambda name: {"GHL_PIT": "pit-fake", "GHL_LOCATION_ID": "loc"}.get(name, ""))
    monkeypatch.setattr(c.time, "sleep", lambda s: None)
    return c


def test_console_push_makes_no_ghl_call_when_off(off, cron, net, capsys):
    assert cron.fetch_ghl_tasks() == []
    assert cron.fetch_email_dnd_v2() is None
    assert cron.sync_people_from_ghl() == 0
    assert ghl_hits(net) == []
    assert capsys.readouterr().out.count("ghl-off") == 3


def test_console_push_reads_the_doppler_secret_too(on, cron, net, monkeypatch):
    monkeypatch.setattr(cron, "GHL_OFF_SECRET", "true")
    assert cron.fetch_ghl_tasks() == []
    assert ghl_hits(net) == []


@pytest.mark.parametrize("fn", ["fetch_ghl_tasks", "fetch_email_dnd_v2", "sync_people_from_ghl"])
def test_console_push_reaches_ghl_when_on(on, cron, net, fn):
    getattr(cron, fn)()
    assert ghl_hits(net)


# ── scripts/weekly_live_invitation.py ────────────────────────────────────────

@pytest.fixture
def weekly(appmod):
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_ghl_off", ROOT / "scripts" / "weekly_live_invitation.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_weekly_invitation_api_refuses_when_off(off, weekly, net, monkeypatch):
    monkeypatch.setenv("GHL_CONTENT_PIT", "pit-fake")
    monkeypatch.setenv("GHL_PIT", "pit-fake")
    for write in (False, True):
        with pytest.raises(RuntimeError, match="ghl-off"):
            weekly._api("POST", "/contacts/search", "2021-07-28", {}, write=write)
    assert ghl_hits(net) == []


def test_weekly_invitation_api_reaches_ghl_when_on(on, weekly, net, monkeypatch):
    monkeypatch.setenv("GHL_CONTENT_PIT", "pit-fake")
    status, _ = weekly._api("POST", "/contacts/search", "2021-07-28", {})
    assert status == 200 and len(ghl_hits(net)) == 1


# ── The net itself: every transport an "on" test could reach is intercepted ───

def test_the_net_intercepts_smtp_boto3_and_http_client(net):
    import boto3
    with smtplib.SMTP("smtp.example.com", 587) as s:
        s.sendmail("a@x.co", ["b@x.co"], "msg")
    smtplib.SMTP_SSL("smtp.example.com").sendmail("a@x.co", ["c@x.co"], "msg")
    boto3.client("sesv2", region_name="us-west-2").send_email(Content={})
    boto3.session.Session().client("sesv2").send_email(Content={})
    with pytest.raises(OSError, match="test net"):
        conn = http.client.HTTPSConnection("example.com")
        conn.request("GET", "/")
    kinds = [c[0] for c in real_sends(net)]
    assert kinds.count("smtp") == 4 and kinds.count("boto3") == 2
    assert kinds.count("http.client") == 1


# ── Round 3 ──────────────────────────────────────────────────────────────────

# A8: under GHL_OFF, BULK_VIA_GHL still routes the welcome (SES, then Gmail). A
# console-log result after it may follow a delivery, so the once-only guard is kept
# and a retry can never send the welcome twice.

@pytest.fixture
def no_other_route(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "GHL_MAGIC_WORKFLOW", "")
    for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS"):
        monkeypatch.delenv(k, raising=False)
    return appmod


def test_bulk_via_ghl_keeps_the_welcome_guard_when_off(off, no_other_route, monkeypatch):
    monkeypatch.setenv("BULK_VIA_GHL", "1")
    assert no_other_route._welcome_surely_not_delivered("console-log") is False


def test_bulk_via_ghl_keeps_the_welcome_guard_when_on(on, no_other_route, monkeypatch):
    monkeypatch.setenv("BULK_VIA_GHL", "1")
    assert no_other_route._welcome_surely_not_delivered("console-log") is False


def test_with_no_route_at_all_the_guard_is_released(off, no_other_route, monkeypatch):
    monkeypatch.delenv("BULK_VIA_GHL", raising=False)
    assert no_other_route._welcome_surely_not_delivered("console-log") is True


# P2, L1, L4: all four readers of GHL_OFF follow one rule.

def _parsers(monkeypatch):
    import console_push_cron as cron
    from dashboard.ghl import ghl_off
    monkeypatch.setattr(cron, "GHL_OFF_SECRET", "")
    writes, leads = _load_script("sync-ghl-writes.py"), _load_script("sync-ghl-leads.py")
    return {"dashboard.ghl": ghl_off, "console_push_cron": cron._ghl_off,
            "sync-ghl-writes": writes._ghl_off, "sync-ghl-leads": leads._ghl_off}


@pytest.mark.parametrize("raw,want", [("1", True), ("true", True), ("TRUE", True),
                                      ("yes", True), (" Yes ", True),
                                      ("0", False), ("false", False), ("", False)])
def test_every_reader_uses_the_same_truthy_rule(monkeypatch, raw, want):
    monkeypatch.setenv("GHL_OFF", raw)
    got = {name: fn() for name, fn in _parsers(monkeypatch).items()}
    assert got == {name: want for name in got}


@pytest.mark.parametrize("raw,want", [(" Yes ", True), ("TRUE", True), ("0", False)])
def test_the_doppler_secret_uses_the_same_rule(monkeypatch, raw, want):
    import console_push_cron as cron
    monkeypatch.delenv("GHL_OFF", raising=False)
    monkeypatch.setattr(cron, "GHL_OFF_SECRET", raw)
    assert cron._ghl_off() is want


# A5: a fragment with no query string never reaches the log.

def test_the_skip_log_drops_a_bare_fragment(off, appmod, net, capsys):
    assert appmod._ghl_get("/contacts/x#ann@example.com") == (None, "ghl-off")
    out = capsys.readouterr().out
    assert "ghl-off: skipped GET /contacts/x\n" in out and "ann" not in out


# G9: a transport of "SES" or " ses " sends through SES, so it is not listed as silent.

@pytest.mark.parametrize("val", ["SES", " ses ", "Ses"])
def test_readiness_reads_ses_in_any_case(ready, monkeypatch, val):
    from dashboard.ghl import ghl_off_readiness
    for k in READINESS_KEYS[3:]:
        monkeypatch.setenv(k, val)
    assert [s["env"] for s in ghl_off_readiness()] == [None]
