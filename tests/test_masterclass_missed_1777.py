"""Card 1777: the apology to the registrants of the 29 Dec 2026 MasterClass that never
opened (--masterclass-missed-1777).

Drives run_masterclass_missed() against a real SQLite file with the app's own
suppression check and portal token builder. Only Zoom, the SES call and the Postgres
rosters are faked.
"""
import hashlib
import importlib.util
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from dashboard import client_portal
from dashboard import email_suppression as es
from dashboard import live_event_series as les
from dashboard import masterclass as mc

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("PINECONE_API_KEY", "test-key")

REPO = Path(__file__).parents[1]
COPY = REPO / "data" / "masterclass-missed-2026-12-29.md"
APPROVED_MD5 = "d08ebd8466dd68fe06e5e537376d3521"   # card 1777, 2026-12-30T21:19:20Z
SERIES = "97681044460"
MISSED, NEXT = "1798675200000", "1799280000000"
BEFORE = datetime(2026, 12, 31, 0, 0, tzinfo=timezone.utc)
NEXT_START_UTC = "2027-01-06T00:00:00Z"              # 5 Jan 14:00 HST

ANA = "ana.client@mailhost.org"           # hub first name Ana, has a stored portal token
BEN = "ben.client@mailhost.org"           # not in the hub: Zoom's "Ben" is never used
HUBPAID = "hubpaid@mailhost.org"          # paid, hub unsubscribe tag only: waived, sent
HUBFREE = "hubfree@mailhost.org"          # not paid, hub unsubscribe tag: dropped
BOUNCED = "bounced@mailhost.org"          # SES hard bounce row: dropped
OPTED = "opted@mailhost.org"              # opt-out row, and paid: dropped, hash reported
DND = "dnd@mailhost.org"                  # GHL do-not-disturb row: dropped
SENT_TO = sorted([ANA, BEN, HUBPAID])
RSVP1, RSVP2 = "rsvp.only@mailhost.org", "rsvp.two@mailhost.org"   # E only, not on Zoom
EVENT20 = [ANA, "BEN.client@mailhost.org", OPTED, RSVP1, RSVP2]    # BEN in another case

REGISTRANTS = [
    {"email": ANA, "first_name": "Ana", "last_name": "Client"},
    {"email": " Ana.Client@Mailhost.org ", "first_name": "Ana", "last_name": "C"},  # dup
    {"email": BEN, "first_name": "Ben", "last_name": "Client"},
    {"email": "not-an-email", "first_name": "X", "last_name": "Y"},
    {"email": "drglenswartwout@gmail.com", "first_name": "Glen", "last_name": "S"},
    {"email": BOUNCED, "first_name": "Bo", "last_name": "B"},
    {"email": OPTED, "first_name": "Oli", "last_name": "O"},
    {"email": DND, "first_name": "Dee", "last_name": "D"},
    {"email": HUBFREE, "first_name": "Fay", "last_name": "F"},
    {"email": HUBPAID, "first_name": "Pia", "last_name": "P"},
]


def _weekly():
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_mm_under_test", REPO / "scripts" / "weekly_live_invitation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed(path):
    cx = sqlite3.connect(path)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, "
               "first_name TEXT DEFAULT '', name TEXT DEFAULT '', tags TEXT DEFAULT '[]')")
    for email, first, tags in [(ANA, "Ana", []), (HUBPAID, "Pia", [es.UNSUBSCRIBED_TAG]),
                               (HUBFREE, "Fay", [es.UNSUBSCRIBED_TAG]), (BOUNCED, "Bo", []),
                               (OPTED, "Oli", []), (DND, "Dee", [])]:
        cx.execute("INSERT INTO people (email, first_name, name, tags) VALUES (?,?,?,?)",
                   (email, first, first + " Client", json.dumps(tags)))
    es.init_table(cx)
    es.add(cx, BOUNCED, "hard", "test", "test")
    es.add_optout(cx, OPTED, "unsubscribe-link:weekly-live")
    es.add(cx, DND, "ghl-dnd", "test", "test")
    les.upsert_series(cx, "free-masterclass", "Free Wellness Whispering MasterClass",
                      SERIES, "")
    mc.init_masterclass_tables(cx)
    for i in range(1, 20):
        cx.execute("INSERT INTO masterclass_events (id, topic) VALUES (?, 'filler')", (i,))
    cx.execute("INSERT INTO masterclass_events (id, topic, start_ts, zoom_meeting_id, "
               "zoom_occurrence_id, registration_required) VALUES (20, "
               "'Wellness Whispering MasterClass', '2026-12-29T14:00:00', ?, ?, 1)",
               (SERIES, MISSED))
    cx.execute("INSERT INTO masterclass_events (id, topic, start_ts, zoom_meeting_id, "
               "zoom_occurrence_id, registration_required) VALUES (21, "
               "'Wellness Whispering MasterClass', '2027-01-05T14:00:00', ?, ?, 1)",
               (SERIES, NEXT))
    client_portal.init_client_portal_table(cx)
    client_portal.ensure_token(cx, ANA, "Ana Client")
    for email in EVENT20:   # the portal's own RSVPs for the 29 Dec row (event 20)
        cx.execute("INSERT INTO masterclass_registrations (event_id, email, name) "
                   "VALUES (20, ?, 'Portal Name')", (email,))
    cx.execute("INSERT INTO masterclass_registrations (event_id, email) VALUES (21, ?)",
               ("other.event@mailhost.org",))
    cx.commit()
    cx.close()


@pytest.fixture
def rig(monkeypatch, tmp_path):
    weekly = _weekly()
    from dashboard import unsubscribe, zoom
    monkeypatch.setattr(unsubscribe, "_SECRET", "test-secret-abc", raising=False)
    monkeypatch.setenv("SES_SEND_ENABLED", "1")
    monkeypatch.setenv("SES_CONFIGURATION_SET", "test-set")
    for name in ("LIVE_INVITE_STEPS", "LIVE_INVITE_STEP_WAIT_MINUTES",
                 "LIVE_INVITE_COMPLAINT_MAX", "CONSOLE_OWNER_EMAILS"):
        monkeypatch.delenv(name, raising=False)
    for name in ("ZOOM_ACCOUNT_ID", "ZOOM_CLIENT_ID", "ZOOM_CLIENT_SECRET"):
        monkeypatch.setenv(name, "fake")
    path = str(tmp_path / "chat_log.db")
    _seed(path)
    monkeypatch.setattr(weekly.appmod, "LOG_DB", path)
    monkeypatch.setattr(weekly, "_authoritative_access_sets",
                        lambda: ({HUBPAID, OPTED}, set()))
    zoom_calls = []
    meeting = {"meeting_id": SERIES, "topic": "Free Wellness Whispering MasterClass",
               "type": 8, "host_email": "drglenswartwout@gmail.com",
               "occurrences": [
                   {"occurrence_id": MISSED, "start_time": "2026-12-30T00:00:00Z",
                    "status": "available"},
                   {"occurrence_id": NEXT, "start_time": NEXT_START_UTC,
                    "status": "available"}]}
    monkeypatch.setattr(zoom, "get_token", lambda *a, **k: "tok")
    monkeypatch.setattr(zoom, "get_meeting",
                        lambda token, mid, **k: zoom_calls.append(("meeting", mid)) or meeting)
    registrants = [dict(r) for r in REGISTRANTS]
    monkeypatch.setattr(zoom, "list_registrants",
                        lambda token, mid, **k: zoom_calls.append(
                            ("registrants", mid, k.get("occurrence_id")))
                        or [dict(r) for r in registrants])

    def no_ghl(*a, **k):
        raise AssertionError("this mode must not call GoHighLevel")
    monkeypatch.setattr(weekly, "_api", no_ghl)
    sent = []

    def fake_send(email, subject, text, body_html):
        sent.append({"email": email, "subject": subject, "text": text, "html": body_html})
        return "sent", f"ses-{len(sent)}", ""

    clock = SimpleNamespace(now=BEFORE)

    def go(send_one=None, **kw):
        return weekly.run_masterclass_missed(_args(**kw), send_one=send_one or fake_send,
                                             sleep=lambda s: None, clock=lambda: clock.now)
    return SimpleNamespace(weekly=weekly, path=path, sent=sent, go=go, meeting=meeting,
                           zoom_calls=zoom_calls, clock=clock, fake_send=fake_send,
                           registrants=registrants)


def _args(**kw):
    base = dict(date="2026-12-29", dry_run=True, send=False, test_run=False, resume=False,
                audience="zoom", check_hashes=None,
                steps=None, step_wait_minutes=0, complaint_max=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _q(path, sql, *params):
    cx = sqlite3.connect(path)
    try:
        return cx.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        cx.close()


def _ledger(path):
    return dict(_q(path, "SELECT email, status FROM weekly_live_invitation_recipients "
                         "WHERE campaign_id='masterclass-missed-2026-12-29-apology'"))


def _last_json(out):
    return json.loads(out.strip().splitlines()[-1])


def _h12(email):
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:12]


# ── the approved copy ───────────────────────────────────────────────────────

def test_the_copy_file_is_the_approved_one_byte_for_byte():
    assert hashlib.md5(COPY.read_bytes()).hexdigest() == APPROVED_MD5
    weekly = _weekly()
    assert weekly.MM_COPY_MD5 == APPROVED_MD5
    assert weekly.MM_COPY_PATH == COPY.resolve()
    assert weekly._mm_copy_source()[0] == "Tuesday, December 29 MasterClass did not open"


def test_a_changed_copy_file_refuses(rig, tmp_path, monkeypatch):
    changed = tmp_path / "copy.md"
    changed.write_bytes(COPY.read_bytes().replace(b"I am sorry", b"We are sorry"))
    monkeypatch.setattr(rig.weekly, "MM_COPY_PATH", changed)
    with pytest.raises(RuntimeError, match="md5"):
        rig.go()
    with pytest.raises(RuntimeError, match="md5"):
        rig.go(dry_run=False, send=True)
    assert rig.sent == [] and _ledger(rig.path) == {}


def test_the_email_is_the_copy_with_the_two_placeholders_filled(rig):
    lines = COPY.read_text(encoding="utf-8").split("\n")
    body = "\n".join(lines[2:]).rstrip("\n")
    url = "https://myhealingoasis.com/portal/abc#calendar"
    text, html_body = rig.weekly._mm_copy("Ana", url, False, None, ANA, footer=False)
    assert text == body.replace("{first_name}", "Ana").replace("{portal link}", url)
    assert f'<a href="{url}">' in html_body
    assert text.endswith("With aloha,\n\nDr. Glen Swartwout")
    with_footer, _ = rig.weekly._mm_copy("Ana", url, False, None, ANA)
    assert with_footer.startswith(text) and "scope=weekly-live" in with_footer


@pytest.mark.parametrize("name", ["", "   ", None])
def test_empty_first_name_greets_plain_aloha(rig, name):
    text, _ = rig.weekly._mm_copy(name, "https://x/portal/t#calendar", footer=False)
    assert text.startswith("Aloha,\n\n")


# ── audience, suppression, dedupe ───────────────────────────────────────────

def _portal_state(path):
    return (_q(path, "SELECT * FROM client_portals ORDER BY email"),
            _q(path, "SELECT * FROM portal_notify_state ORDER BY email"))


def test_dry_run_prints_counts_only_and_writes_nothing(rig, capsys):
    portals = _portal_state(rig.path)
    assert portals[0] and portals[1]          # ANA's portal and stored token are seeded
    assert rig.go() == 0
    assert _portal_state(rig.path) == portals
    out = capsys.readouterr().out
    report = _last_json(out)
    c = report["counts"]
    assert report["status"] == "DRY_RUN" and report["date_gate_ok"] is True
    assert c["listed"] == len(REGISTRANTS)
    assert c["matched_to_contacts"] == 6
    assert c["dropped_duplicate"] == 1 and c["dropped_no_valid_email"] == 1
    assert c["dropped_host"] == 1 and c["dropped_suppressed"] == 4
    assert c["dropped_suppressed_by_reason"] == {"consent:unsubscribed": 1, "ghl-dnd": 1,
                                                 "hard": 1, "optout": 1}
    assert c["dropped_paid_sha256_12"] == [_h12(OPTED)]
    assert c["would_send"] == 3 and c["no_first_name"] == 1
    assert ("registrants", SERIES, None) in rig.zoom_calls
    assert rig.sent == [] and _ledger(rig.path) == {}
    assert "@" not in out and "/portal/" not in out


def test_send_respects_every_suppression_row_and_the_paid_hub_waiver(rig, capsys):
    assert rig.go(dry_run=False, send=True) == 0
    assert sorted(m["email"] for m in rig.sent) == SENT_TO
    for blocked in (BOUNCED, OPTED, DND, HUBFREE):
        assert blocked not in {m["email"] for m in rig.sent}
    ledger = _ledger(rig.path)
    assert {e for e, s in ledger.items() if s == "sent"} == set(SENT_TO)
    by = {m["email"]: m for m in rig.sent}
    assert by[ANA]["text"].startswith("Aloha Ana,\n\n")
    assert by[BEN]["text"].startswith("Aloha,\n\n")
    assert by[ANA]["subject"] == "Tuesday, December 29 MasterClass did not open"
    assert "/portal/" in by[ANA]["text"] and by[ANA]["text"].count("#calendar") == 1
    out = capsys.readouterr().out
    assert "@" not in out and "/portal/" not in out


def test_suppression_that_lands_mid_run_blocks_the_next_send(rig):
    """The plan is made before any send. A bounce row that lands after the plan, while
    the run is sending, still blocks: each person is re-checked right before SES."""
    def bounce_hubpaid_after_first(email, subject, text, body_html):
        if not rig.sent:
            cx = sqlite3.connect(rig.path)
            es.add(cx, HUBPAID, "hard", "test", "test")
            cx.commit()
            cx.close()
        return rig.weekly_fake(email, subject, text, body_html)
    rig.weekly_fake = lambda *a: (rig.sent.append({"email": a[0]}) or ("sent", "m", ""))
    rig.go(dry_run=False, send=True, send_one=bounce_hubpaid_after_first)
    assert [m["email"] for m in rig.sent] == [ANA, BEN]
    assert _ledger(rig.path)[HUBPAID] == "suppressed"


def test_one_email_per_address_case_insensitively(rig):
    rig.go(dry_run=False, send=True)
    emails = [m["email"] for m in rig.sent]
    assert len(emails) == len(set(e.lower() for e in emails)) == 3


# ── second run, resume ──────────────────────────────────────────────────────

def test_a_second_run_is_refused(rig):
    rig.go(dry_run=False, send=True)
    first = len(rig.sent)
    with pytest.raises(RuntimeError, match="refusing a second run"):
        rig.go(dry_run=False, send=True)
    with pytest.raises(RuntimeError, match="not an interrupted run"):
        rig.go(dry_run=False, send=True, resume=True)
    assert len(rig.sent) == first


def test_an_interrupted_run_resumes_without_resending(rig):
    calls = []

    def dies_on_second(email, subject, text, body_html):
        calls.append(email)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return "sent", "ses-x", ""
    with pytest.raises(KeyboardInterrupt):
        rig.go(dry_run=False, send=True, send_one=dies_on_second)
    # The interrupted claim is left 'sending': a person must resolve it first.
    with pytest.raises(RuntimeError, match="sending"):
        rig.go(dry_run=False, send=True, resume=True)
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE weekly_live_invitation_recipients SET status='failed' "
               "WHERE status='sending'")
    cx.commit()
    cx.close()
    rig.go(dry_run=False, send=True, resume=True)
    assert sorted([calls[0]] + [m["email"] for m in rig.sent]) == SENT_TO


# ── test run ────────────────────────────────────────────────────────────────

def test_test_run_mails_only_the_test_inbox_and_writes_nothing(rig, capsys):
    portals = _q(rig.path, "SELECT COUNT(*) FROM client_portals")
    assert rig.go(dry_run=False, test_run=True) == 0
    assert len(rig.sent) == 1
    msg = rig.sent[0]
    assert msg["email"] == rig.weekly.TEST_INBOX == "emaryvanmerlin@gmail.com"
    assert msg["subject"] == "[TEST] Tuesday, December 29 MasterClass did not open"
    assert msg["text"].startswith("Aloha Ana,\n\n") and "/portal/" in msg["text"]
    assert _ledger(rig.path) == {}
    assert _q(rig.path, "SELECT COUNT(*) FROM weekly_live_invitation_runs") == [(0,)]
    assert _q(rig.path, "SELECT COUNT(*) FROM client_portals") == portals
    out = capsys.readouterr().out
    assert _last_json(out)["registrant_sha256_12"] == _h12(ANA)
    assert "@" not in out and "/portal/" not in out


# ── the 5 January date gate ─────────────────────────────────────────────────

@pytest.mark.parametrize("start", ["2027-01-07T00:00:00Z", "2027-01-06T01:00:00Z", ""])
def test_send_refuses_unless_zoom_says_5_january_14_00(rig, capsys, start):
    rig.meeting["occurrences"][1]["start_time"] = start
    with pytest.raises(RuntimeError, match="date gate"):
        rig.go(dry_run=False, send=True)
    assert rig.sent == [] and _ledger(rig.path) == {}
    rig.go()
    assert _last_json(capsys.readouterr().out)["date_gate_ok"] is False


def test_send_refuses_when_the_occurrence_is_gone(rig):
    rig.meeting["occurrences"] = rig.meeting["occurrences"][:1]
    with pytest.raises(RuntimeError, match="not found"):
        rig.go(dry_run=False, send=True)
    assert rig.sent == []


def test_send_refuses_when_the_portal_row_points_elsewhere(rig):
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE masterclass_events SET start_ts='2027-01-06T14:00:00' WHERE id=21")
    cx.commit()
    cx.close()
    with pytest.raises(RuntimeError, match="row 21"):
        rig.go(dry_run=False, send=True)
    assert rig.sent == []


# ── the command line ────────────────────────────────────────────────────────

def test_the_mode_runs_alone_and_on_its_date(rig):
    with pytest.raises(RuntimeError, match="--date"):
        rig.go(date="2026-12-30")


@pytest.mark.parametrize("argv", [
    ["--test-run", "--date", "2026-12-29"],
    ["--send", "--resume", "--date", "2026-12-29"],
    ["--dry-run", "--masterclass-missed-1777", "--masterclass-only", "--date", "2026-12-29"],
    ["--dry-run", "--masterclass-missed-1777", "--expect-transport", "ghl",
     "--date", "2026-12-29"],
])
def test_main_refuses_flags_outside_the_mode(rig, monkeypatch, argv):
    monkeypatch.setattr("sys.argv", ["weekly_live_invitation.py", *argv])
    with pytest.raises(RuntimeError):
        rig.weekly.main()
    assert rig.sent == []


# ── round 2: checks right before each send, and the run guard ───────────────

AFTER = datetime(2027, 1, 6, 0, 0, tzinfo=timezone.utc)   # 5 Jan 14:00 HST


def _while_rendering(rig, monkeypatch, who, action):
    """Run `action` while `who`'s email is being rendered: after the claim and the
    first suppression check, before the SES call."""
    real = rig.weekly._mm_copy

    def wrapped(first_name, portal_url, eligible=False, target_date=None, email="", **kw):
        if email == who:
            action()
        return real(first_name, portal_url, eligible, target_date, email, **kw)
    monkeypatch.setattr(rig.weekly, "_mm_copy", wrapped)


def _set_run_status(path, status):
    cx = sqlite3.connect(path)
    cx.execute("UPDATE weekly_live_invitation_runs SET status=? "
               "WHERE campaign_id='masterclass-missed-2026-12-29-apology'", (status,))
    cx.commit()
    cx.close()


def test_cutoff_passing_mid_run_stops_before_the_next_send(rig, monkeypatch):
    _while_rendering(rig, monkeypatch, BEN, lambda: setattr(rig.clock, "now", AFTER))
    assert rig.go(dry_run=False, send=True) == 7
    assert [m["email"] for m in rig.sent] == [ANA]
    ledger = _ledger(rig.path)
    assert ledger[BEN] == "cutoff_unsent" and HUBPAID not in ledger
    assert _q(rig.path, "SELECT status FROM weekly_live_invitation_runs") == [("stopped_cutoff",)]


def test_suppression_committed_during_render_blocks_that_send(rig, monkeypatch):
    def bounce_ben():
        cx = sqlite3.connect(rig.path)
        es.add(cx, BEN, "hard", "test", "test")
        cx.commit()
        cx.close()
    _while_rendering(rig, monkeypatch, BEN, bounce_ben)
    rig.go(dry_run=False, send=True)
    assert [m["email"] for m in rig.sent] == [ANA, HUBPAID]
    assert _ledger(rig.path)[BEN] == "suppressed"


@pytest.mark.parametrize("status", ["verified_sent", "halted_complaints", "stopped_cutoff",
                                    "stopped_unknown"])
def test_any_finished_run_refuses_a_second_even_with_nobody_held(rig, status):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_runs (campaign_id,status) VALUES "
               "('masterclass-missed-2026-12-29-apology', ?)", (status,))
    cx.commit()
    cx.close()
    with pytest.raises(RuntimeError, match="refusing a second run"):
        rig.go(dry_run=False, send=True)
    with pytest.raises(RuntimeError, match="not an interrupted run"):
        rig.go(dry_run=False, send=True, resume=True)
    assert rig.sent == []


@pytest.mark.parametrize("status", ["stopped_error", "stopped_failures", "needs_attention"])
def test_an_interrupted_run_needs_resume_even_with_nobody_held(rig, status):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_runs (campaign_id,status) VALUES "
               "('masterclass-missed-2026-12-29-apology', ?)", (status,))
    cx.commit()
    cx.close()
    with pytest.raises(RuntimeError, match="--resume"):
        rig.go(dry_run=False, send=True)
    assert rig.sent == []
    assert rig.go(dry_run=False, send=True, resume=True) == 0
    assert sorted(m["email"] for m in rig.sent) == SENT_TO


def test_resume_with_no_prior_run_refuses(rig):
    with pytest.raises(RuntimeError, match="nothing to resume"):
        rig.go(dry_run=False, send=True, resume=True)
    assert rig.sent == []


def test_needs_attention_resumes_only_the_failed(rig):
    def ben_fails(email, subject, text, body_html):
        if email == BEN:
            return "failed", "", "test failure"
        return rig.fake_send(email, subject, text, body_html)
    assert rig.go(dry_run=False, send=True, send_one=ben_fails) == 2
    assert _ledger(rig.path)[BEN] == "failed"
    rig.sent.clear()
    assert rig.go(dry_run=False, send=True, resume=True) == 0
    assert [m["email"] for m in rig.sent] == [BEN]


def test_resume_never_retries_a_suppressed_or_cutoff_row(rig):
    rig.go(dry_run=False, send=True)
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE weekly_live_invitation_recipients SET status='suppressed' "
               "WHERE email=?", (BEN,))
    cx.execute("UPDATE weekly_live_invitation_recipients SET status='cutoff_unsent' "
               "WHERE email=?", (HUBPAID,))
    cx.commit()
    cx.close()
    _set_run_status(rig.path, "needs_attention")
    rig.sent.clear()
    rig.go(dry_run=False, send=True, resume=True)
    assert rig.sent == []


# ── round 3 ─────────────────────────────────────────────────────────────────

def test_a_zoom_first_name_is_never_used(rig):
    """Not in the hub: Zoom's first name, even a real-looking one, and even one that is
    the address's own local part, gives plain "Aloha,"."""
    rig.registrants.append({"email": "zed.reader77@mailhost.org",
                            "first_name": "zed.reader77", "last_name": "R"})
    rig.go(dry_run=False, send=True)
    by = {m["email"]: m for m in rig.sent}
    assert by[BEN]["text"].startswith("Aloha,\n\n")
    assert by["zed.reader77@mailhost.org"]["text"].startswith("Aloha,\n\n")
    assert by[ANA]["text"].startswith("Aloha Ana,\n\n")


def test_test_run_renders_for_the_registrant_and_delivers_to_test_inbox(rig):
    """The greeting rule is applied against the REGISTRANT's address. A hub first name
    that is the TEST_INBOX's own local part is a real name for Ana, so it is kept: it
    would be dropped if the rule were run against the test inbox's address."""
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE people SET first_name='emaryvanmerlin' WHERE email=?", (ANA,))
    token = cx.execute("SELECT portal_token FROM portal_notify_state WHERE email=?",
                       (ANA,)).fetchone()[0]
    cx.commit()
    cx.close()
    assert rig.go(dry_run=False, test_run=True) == 0
    msg = rig.sent[0]
    assert msg["email"] == rig.weekly.TEST_INBOX
    assert msg["text"].startswith("Aloha emaryvanmerlin,\n\n")
    assert rig.weekly.portal_link(token) in msg["text"]


def test_dry_run_reports_both_audiences_and_their_overlap(rig, capsys):
    rig.go(audience=None)
    out = capsys.readouterr().out
    report = _last_json(out)
    assert report["counts"] is None
    assert report["audience_overlap"] == {"zoom_series": 8, "event20": 5,
                                          "event20_and_zoom": 3, "event20_not_on_zoom": 2}
    z, e = report["audiences"]["zoom"], report["audiences"]["event20"]
    assert z["listed"] == len(REGISTRANTS) and z["would_send"] == 3
    assert e["listed"] == 5 and e["would_send"] == 4      # ANA, BEN, two RSVPs
    assert e["dropped_suppressed"] == 1 and e["dropped_suppressed_by_reason"] == {"optout": 1}
    assert e["dropped_paid_sha256_12"] == [_h12(OPTED)]
    assert report["event20_issues"] == []
    assert "@" not in out and "/portal/" not in out


def test_event20_audience_sends_to_the_rsvps(rig):
    rig.go(dry_run=False, send=True, audience="event20")
    assert sorted(m["email"] for m in rig.sent) == sorted([ANA, BEN, RSVP1, RSVP2])
    by = {m["email"]: m for m in rig.sent}
    assert by[RSVP1]["text"].startswith("Aloha,\n\n")     # portal name never used


@pytest.mark.parametrize("mode", [dict(send=True), dict(test_run=True)])
def test_send_and_test_run_refuse_without_an_audience(rig, mode):
    with pytest.raises(RuntimeError, match="--audience"):
        rig.go(dry_run=False, audience=None, **mode)
    assert rig.sent == [] and _ledger(rig.path) == {}


def test_event20_send_refuses_if_row_20_is_not_29_december(rig):
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE masterclass_events SET start_ts='2026-12-30T14:00:00' WHERE id=20")
    cx.commit()
    cx.close()
    with pytest.raises(RuntimeError, match="row 20"):
        rig.go(dry_run=False, send=True, audience="event20")
    assert rig.sent == []


def test_check_hashes_says_yes_or_no_for_event20_only(rig, capsys, tmp_path):
    f = tmp_path / "hashes.txt"
    f.write_text(f"# two in E, one only on Zoom, one nowhere\n{_h12(RSVP1)}\n"
                 f"{_h12('ben.client@mailhost.org')}\n{_h12(HUBPAID)}\n"
                 f"{_h12('nobody@mailhost.org')}\n")
    rig.go(check_hashes=str(f))
    out = capsys.readouterr().out
    line = [json.loads(l) for l in out.splitlines() if '"HASH_CHECK"' in l][0]
    assert line["in_event20"] == {_h12(RSVP1): "yes", _h12(BEN): "yes",
                                  _h12(HUBPAID): "no", _h12("nobody@mailhost.org"): "no"}
    assert "@" not in out
    bad = tmp_path / "bad.txt"
    bad.write_text("not-a-hash\n")
    with pytest.raises(RuntimeError, match="12-character"):
        rig.go(check_hashes=str(bad))
    with pytest.raises(RuntimeError, match="dry run only"):
        rig.go(dry_run=False, send=True, check_hashes=str(f))


@pytest.mark.parametrize("argv", [
    ["--dry-run", "--audience", "zoom", "--date", "2026-12-29"],
    ["--dry-run", "--check-hashes", "x.txt", "--date", "2026-12-29"],
])
def test_main_refuses_audience_flags_outside_the_mode(rig, monkeypatch, argv):
    monkeypatch.setattr("sys.argv", ["weekly_live_invitation.py", *argv])
    with pytest.raises(RuntimeError):
        rig.weekly.main()
