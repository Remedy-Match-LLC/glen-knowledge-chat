"""The weekly live invitation through Amazon SES (GoHighLevel is cancelled 12 Dec 2026).

These drive run() and run_test() against a real SQLite file, with the app's own
suppression check left in place. Only the network call (_ses_send_one), the event gate
and the rosters that need Postgres are stood in for.
"""
import importlib.util
import json
import os
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from dashboard import email_suppression as es
from scripts import live_invitation_allowlist as allowlist

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("PINECONE_API_KEY", "test-key")

KEY = "test-console-secret"
TAGGED = "tagged.reader@example.com"
E4L = "e4l.reader@example.com"
PAID_HUB_OPTOUT = "paid.hubonly@example.com"      # paid, unsubscribed by hub tag only
FREE_HUB_OPTOUT = "free.hubonly@example.com"      # not paid, unsubscribed by hub tag
BOUNCED = "bounced.reader@example.com"            # hard bounce row
OPTED_OUT = "opted.out@example.com"               # opt-out row (even if paid)
BOARD_ONLY = "board.only@example.com"             # on the board, no tag
EVERYONE = [TAGGED, E4L, PAID_HUB_OPTOUT, FREE_HUB_OPTOUT, BOUNCED, OPTED_OUT, BOARD_ONLY]


def _weekly():
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_ses_under_test",
        Path(__file__).parents[1] / "scripts" / "weekly_live_invitation.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed(path):
    cx = sqlite3.connect(path)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE, "
               "first_name TEXT DEFAULT '', name TEXT DEFAULT '', tags TEXT DEFAULT '[]')")
    rows = [(TAGGED, "Pat", ["pb:member"]), (E4L, "Lee", ["e4l account"]),
            (PAID_HUB_OPTOUT, "Kai", ["pb:member", es.UNSUBSCRIBED_TAG]),
            (FREE_HUB_OPTOUT, "Ann", ["e4l account", es.UNSUBSCRIBED_TAG]),
            (BOUNCED, "Bo", ["pb:member"]), (OPTED_OUT, "Oli", ["pb:member"]),
            (BOARD_ONLY, "Bea", [])]
    for email, first, tags in rows:
        cx.execute("INSERT INTO people (email, first_name, name, tags) VALUES (?,?,?,?)",
                   (email, first, first + " Example", json.dumps(tags)))
    es.init_table(cx)
    es.add(cx, BOUNCED, "hard", "test", "test")
    es.add_optout(cx, OPTED_OUT, "test")
    cx.commit()
    cx.close()


@pytest.fixture
def rig(monkeypatch, tmp_path):
    weekly = _weekly()
    from dashboard import unsubscribe
    monkeypatch.setattr(unsubscribe, "_SECRET", "test-secret-abc", raising=False)
    monkeypatch.setenv("CONSOLE_SECRET", KEY)
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "ses")
    monkeypatch.setenv("SES_SEND_ENABLED", "1")
    monkeypatch.setenv("SES_CONFIGURATION_SET", "test-set")
    for name in ("LIVE_INVITE_STEPS", "LIVE_INVITE_STEP_WAIT_MINUTES",
                 "LIVE_INVITE_COMPLAINT_MAX"):
        monkeypatch.delenv(name, raising=False)
    path = str(tmp_path / "chat_log.db")
    _seed(path)
    monkeypatch.setattr(weekly.appmod, "LOG_DB", path)
    monkeypatch.setattr(weekly, "_event_gate", lambda d: {"ok": True, "issues": []})
    monkeypatch.setattr(weekly, "_authoritative_access_sets",
                        lambda: ({PAID_HUB_OPTOUT, OPTED_OUT}, set()))
    monkeypatch.setattr(weekly, "_board_emails", lambda: {BOARD_ONLY})
    monkeypatch.setattr(weekly, "_spend_set", lambda: set())
    monkeypatch.setattr(weekly.client_portal, "ensure_token", lambda cx, email, name: "tok")
    slept = []
    monkeypatch.setattr(weekly.time, "sleep", lambda s: slept.append(s))

    def no_ghl(*a, **k):
        raise AssertionError("the SES path must not call GoHighLevel")
    monkeypatch.setattr(weekly, "_api", no_ghl)
    sent = []

    def fake_send(email, subject, text, body_html):
        sent.append({"email": email, "subject": subject, "text": text, "html": body_html})
        return "sent", f"ses-{len(sent)}", ""
    monkeypatch.setattr(weekly, "_ses_send_one", fake_send)
    return SimpleNamespace(weekly=weekly, path=path, sent=sent, slept=slept)


def _args(**kw):
    base = dict(date="2026-12-16", dry_run=False, send=True, only_list=None, steps=None,
                step_wait_minutes=None, complaint_max=None, test_to=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _listed(emails=None):
    argument, _ = allowlist.encode(emails or EVERYONE, KEY)
    return argument


def _rows(path, campaign="weekly-live-community-2026-12-16"):
    cx = sqlite3.connect(path)
    try:
        return dict(cx.execute("SELECT email, status FROM weekly_live_invitation_recipients "
                               "WHERE campaign_id=?", (campaign,)).fetchall())
    except sqlite3.OperationalError:     # the table was never created: nothing recorded
        return {}
    finally:
        cx.close()


MAILABLE = sorted([TAGGED, E4L, PAID_HUB_OPTOUT, BOARD_ONLY])


# ── the flag ────────────────────────────────────────────────────────────────

def test_the_flag_defaults_to_ghl(monkeypatch, rig):
    monkeypatch.delenv("LIVE_INVITE_TRANSPORT")
    assert rig.weekly._transport() == "ghl"
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "  ")
    assert rig.weekly._transport() == "ghl"
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "SES")
    assert rig.weekly._transport() == "ses"


def test_an_unknown_flag_value_refuses_before_any_read(monkeypatch, rig):
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "sse")
    gate = []
    monkeypatch.setattr(rig.weekly, "_event_gate", lambda d: gate.append(d))
    with pytest.raises(RuntimeError, match="LIVE_INVITE_TRANSPORT"):
        rig.weekly.run(_args(only_list=_listed()))
    assert gate == [] and rig.sent == []


def test_with_the_flag_unset_the_ghl_path_runs(monkeypatch, rig):
    monkeypatch.delenv("LIVE_INVITE_TRANSPORT")
    called = []
    monkeypatch.setattr(rig.weekly, "_build_audience",
                        lambda **k: called.append("ghl") or ({}, {"pb:member": set(),
                                                                  "e4l account": set()},
                                                             set(), set(), []))
    monkeypatch.setattr(rig.weekly, "_build_audience_local",
                        lambda: called.append("ses"))
    rig.weekly.run(_args(send=False, dry_run=True))
    assert called == ["ghl"]


# ── dry run ─────────────────────────────────────────────────────────────────

def test_dry_run_prints_counts_only_and_writes_nothing(rig, capsys):
    assert rig.weekly.run(_args(send=False, dry_run=True, only_list=_listed())) == 0
    out = capsys.readouterr().out
    report = json.loads(out.strip().splitlines()[-1])
    assert report["status"] == "DRY_RUN" and report["transport"] == "ses"
    c = report["counts"]
    assert (c["audience"], c["suppressed"], c["would_send"]) == (7, 3, 4)
    assert report["step_sizes"] == [4]
    assert rig.sent == [] and _rows(rig.path) == {}
    assert "@" not in out


# ── the send ────────────────────────────────────────────────────────────────

def test_send_reaches_exactly_the_unsuppressed_audience(rig, capsys):
    assert rig.weekly.run(_args(only_list=_listed())) == 0
    assert sorted(m["email"] for m in rig.sent) == MAILABLE
    rows = _rows(rig.path)
    assert {e for e, s in rows.items() if s == "sent"} == set(MAILABLE)
    assert {e for e, s in rows.items() if s == "suppressed"} == {FREE_HUB_OPTOUT, BOUNCED,
                                                                OPTED_OUT}
    out = capsys.readouterr().out
    assert '"status": "verified_sent"' in out
    assert "@example.com" not in out


def test_a_paid_member_unsubscribed_only_in_the_hub_is_still_invited(rig):
    """Glen, 2026-09-13, unchanged on SES: they are invited to sessions they pay for."""
    rig.weekly.run(_args(only_list=_listed()))
    assert PAID_HUB_OPTOUT in [m["email"] for m in rig.sent]
    assert FREE_HUB_OPTOUT not in [m["email"] for m in rig.sent]
    assert OPTED_OUT not in [m["email"] for m in rig.sent]


def test_only_listed_people_are_mailed(rig):
    rig.weekly.run(_args(only_list=_listed([TAGGED, E4L])))
    assert sorted(m["email"] for m in rig.sent) == sorted([TAGGED, E4L])


def test_send_without_the_list_refuses(rig):
    with pytest.raises(RuntimeError, match="--send requires --only-list"):
        rig.weekly.run(_args())
    assert rig.sent == []


def test_ses_switched_off_refuses_before_any_send(monkeypatch, rig):
    monkeypatch.delenv("SES_CONFIGURATION_SET")
    with pytest.raises(RuntimeError, match="SES is off"):
        rig.weekly.run(_args(only_list=_listed()))
    assert rig.sent == [] and _rows(rig.path) == {}


def test_a_hub_with_no_tagged_people_refuses(rig):
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE people SET tags='[]'")
    cx.commit()
    cx.close()
    with pytest.raises(RuntimeError, match="holds nobody tagged"):
        rig.weekly.run(_args(only_list=_listed()))
    assert rig.sent == []


def test_wording_and_sender_match_the_ghl_copy(rig):
    """The SES body is the GHL body without the footer, because ses_mail adds the same
    footer itself. Built through ses_mail, the result has exactly one footer."""
    from dashboard import ses_mail
    rig.weekly.run(_args(only_list=_listed([TAGGED])))
    msg = rig.sent[0]
    target = __import__("datetime").date(2026, 12, 16)
    ghl_text, ghl_html = rig.weekly._copy("Pat", rig.weekly.portal_link("tok"), False,
                                          target, TAGGED)
    built = ses_mail.build_message(TAGGED, msg["subject"], msg["text"], msg["html"],
                                   from_addr=rig.weekly.FROM_ADDRESS,
                                   unsubscribe_scope=rig.weekly.UNSUB_SCOPE)
    text_part = built.get_body(("plain",)).get_content()
    html_part = built.get_body(("html",)).get_content()
    assert text_part.rstrip("\n") == ghl_text.rstrip("\n")
    assert html_part.rstrip("\n") == ghl_html.rstrip("\n")
    assert text_part.count("Unsubscribe:") == 1
    assert built["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert msg["subject"] == "Wednesday live community sessions: December 16"
    from email.utils import parseaddr
    assert parseaddr(built["From"]) == ("Dr. Glen Swartwout", "drglen@mail.remedymatch.com")


# ── once per person per week ────────────────────────────────────────────────

def test_a_rerun_sends_nobody_twice(rig):
    rig.weekly.run(_args(only_list=_listed()))
    first = len(rig.sent)
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE weekly_live_invitation_runs SET status='verified_sent'")
    cx.commit()
    cx.close()
    assert rig.weekly.run(_args(only_list=_listed())) == 0
    assert len(rig.sent) == first == 4


def test_a_row_left_sending_by_a_crash_is_never_resent(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('weekly-live-community-2026-12-16',?,'sending')", (TAGGED,))
    cx.commit()
    cx.close()
    rig.weekly.run(_args(only_list=_listed()))
    assert TAGGED not in [m["email"] for m in rig.sent]


def test_the_ghl_path_also_skips_a_row_left_sending(monkeypatch, rig):
    """Flipping the flag back after a broken SES run must not mail that person again."""
    weekly = rig.weekly
    cx = sqlite3.connect(rig.path)
    weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('weekly-live-community-2026-12-16',?,'sending')", (TAGGED,))
    cx.commit()
    cx.close()
    monkeypatch.delenv("LIVE_INVITE_TRANSPORT")
    contact = {"id": "c1", "email": TAGGED, "firstName": "Pat"}
    monkeypatch.setattr(weekly, "_build_audience", lambda **k: (
        {TAGGED: contact}, {"pb:member": {TAGGED}, "e4l account": set()}, set(), set(), []))
    ghl_sent = []
    monkeypatch.setattr(weekly, "_send", lambda *a, **k: ghl_sent.append(1) or (201, "m", {}))
    weekly.run(_args(only_list=_listed([TAGGED])))
    assert ghl_sent == []


def test_a_claim_is_won_once(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    assert rig.weekly._claim(cx, "c", TAGGED) is True
    assert rig.weekly._claim(cx, "c", TAGGED) is False
    cx.execute("UPDATE weekly_live_invitation_recipients SET status='failed'")
    assert rig.weekly._claim(cx, "c", TAGGED) is True
    cx.close()


def test_an_unknown_outcome_stops_the_run_and_is_never_resent(monkeypatch, rig, capsys):
    calls = []

    def flaky(email, subject, text, body_html):
        calls.append(email)
        return ("unknown", "", "ReadTimeoutError") if len(calls) == 1 else ("sent", "m", "")
    monkeypatch.setattr(rig.weekly, "_ses_send_one", flaky)
    assert rig.weekly.run(_args(only_list=_listed())) == 3
    assert len(calls) == 1
    first = calls[0]
    assert _rows(rig.path)[first] == "unknown"
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE weekly_live_invitation_runs SET status='stopped_unknown'")
    cx.commit()
    cx.close()
    rig.weekly.run(_args(only_list=_listed()))
    assert calls.count(first) == 1


def test_a_failure_before_the_call_frees_the_claim(monkeypatch, rig):
    def broken(cx, email, name):
        raise RuntimeError("portal table locked")
    monkeypatch.setattr(rig.weekly.client_portal, "ensure_token", broken)
    with pytest.raises(RuntimeError, match="portal table locked"):
        rig.weekly.run(_args(only_list=_listed([TAGGED])))
    assert _rows(rig.path)[TAGGED] == "failed"


def test_repeated_failures_stop_the_run(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "MAX_CONSECUTIVE_FAILURES", 2)
    monkeypatch.setattr(rig.weekly, "_ses_send_one",
                        lambda *a: rig.sent.append(a[0]) or ("failed", "", "Throttling"))
    assert rig.weekly.run(_args(only_list=_listed())) == 5
    assert len(rig.sent) == 2


# ── steps and the complaint halt ────────────────────────────────────────────

def test_steps_are_sliced_smallest_first_then_the_rest(rig):
    slices = rig.weekly._step_slices
    assert slices(884, [25, 100, 250]) == [(0, 25), (25, 125), (125, 375), (375, 884)]
    assert slices(30, [25, 100, 250]) == [(0, 25), (25, 30)]
    assert slices(0, [25]) == []


def test_step_settings_come_from_args_then_env(monkeypatch, rig):
    cfg = rig.weekly._ramp_config
    assert cfg(_args()) == ([25, 100, 250], 30.0, 0.001)
    monkeypatch.setenv("LIVE_INVITE_STEPS", "10,20,0")
    monkeypatch.setenv("LIVE_INVITE_COMPLAINT_MAX", "0.002")
    assert cfg(_args()) == ([10, 20], 30.0, 0.002)
    assert cfg(_args(steps="5", step_wait_minutes=0, complaint_max=0.0)) == ([5], 0.0, 0.0)
    for bad in (dict(steps="0,5"), dict(steps="a"), dict(steps="100,25"),
                dict(complaint_max=1.5),
                dict(step_wait_minutes=-1)):
        with pytest.raises(RuntimeError):
            cfg(_args(**bad))


def _complain_after_first(rig, monkeypatch):
    def send(email, subject, text, body_html):
        rig.sent.append({"email": email})
        if len(rig.sent) == 1:
            cx = sqlite3.connect(rig.path)
            cx.execute("INSERT INTO email_suppression (email,bounce_type,reason,source) "
                       "VALUES (?,'complaint','ses complaint abuse','ses-complaint')", (email,))
            cx.commit()
            cx.close()
        return "sent", f"m{len(rig.sent)}", ""
    monkeypatch.setattr(rig.weekly, "_ses_send_one", send)


def test_a_complaint_in_a_step_halts_before_the_next(monkeypatch, rig, capsys):
    _complain_after_first(rig, monkeypatch)
    rc = rig.weekly.run(_args(only_list=_listed(), steps="1,1", step_wait_minutes=20))
    assert rc == 4
    assert len(rig.sent) == 1
    assert 20 * 60 in rig.slept, "the run did not wait before checking"
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["status"] == "halted_complaints" and report["counts"]["complaints"] == 1


@pytest.mark.parametrize("ceiling,rc,mailed", [(0.6, 0, 4), (0.4, 4, 2)])
def test_the_threshold_is_configurable(monkeypatch, rig, ceiling, rc, mailed):
    """One complaint from a first step of 2 is 50%: under a 0.6 ceiling the run goes on,
    under 0.4 it halts. Both sides, so the comparison itself is pinned."""
    _complain_after_first(rig, monkeypatch)
    assert rig.weekly.run(_args(only_list=_listed(), steps="2,2",
                                complaint_max=ceiling)) == rc
    assert len(rig.sent) == mailed


# ── the one-address test send ───────────────────────────────────────────────

def test_a_test_send_mails_one_address_through_ses_whatever_the_flag(monkeypatch, rig,
                                                                      capsys):
    monkeypatch.delenv("LIVE_INVITE_TRANSPORT")
    assert rig.weekly.run_test(_args(test_to=" Tagged.Reader@Example.com ")) == 0
    assert [m["email"] for m in rig.sent] == [TAGGED]
    out = capsys.readouterr().out
    assert "@" not in out and '"status": "TEST_SENT"' in out
    assert _rows(rig.path, "weekly-live-community-2026-12-16-test") == {TAGGED: "sent"}
    # The real send still reaches that person: the test used its own campaign.
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "ses")
    rig.weekly.run(_args(only_list=_listed([TAGGED])))
    assert [m["email"] for m in rig.sent] == [TAGGED, TAGGED]


def test_a_test_send_to_a_suppressed_address_sends_nothing(rig):
    assert rig.weekly.run_test(_args(test_to=BOUNCED)) == 2
    assert rig.sent == []


def test_a_test_send_needs_send_mode(rig):
    with pytest.raises(RuntimeError, match="needs --send"):
        rig.weekly.run_test(_args(send=False, dry_run=True, test_to=TAGGED))


# ── the SES call itself ─────────────────────────────────────────────────────

def test_ses_send_one_maps_outcomes(monkeypatch, rig):
    from dashboard import ses_mail
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: {"sent": True, "message_id": "x"})
    real = _weekly()._ses_send_one
    assert real("a@b.co", "s", "t", "h") == ("sent", "x", "")
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: {"skipped": "disabled"})
    assert real("a@b.co", "s", "t", "h")[0] == "failed"

    def timeout(*a, **k):
        raise TimeoutError("read")
    monkeypatch.setattr(ses_mail, "send", timeout)
    assert real("a@b.co", "s", "t", "h")[0] == "unknown"
    seen = {}
    monkeypatch.setattr(ses_mail, "send",
                        lambda *a, **k: seen.update(k) or {"sent": True, "message_id": "y"})
    real("a@b.co", "s", "t", "h")
    assert seen["marketing"] is True and seen["prechecked"] is True
    assert seen["scope"] == "weekly-live"


# ── the send record, for the Mac-side checks ────────────────────────────────

def test_the_record_counts_and_rows(rig):
    from dashboard import live_invitation_record as lir
    rig.weekly.run(_args(only_list=_listed()))
    cx = sqlite3.connect(rig.path)
    try:
        s = lir.summary(cx, "2026-12-16")
        assert s["reached"] == 4 and s["uncertain"] == 0 and s["recipients"] == 7
        assert s["run"]["transport"] == "ses" and s["run"]["status"] == "verified_sent"
        assert "rows" not in s and "@" not in json.dumps(s)
        r = lir.summary(cx, "2026-12-16", rows=True)
        by = {row["email"]: row for row in r["rows"]}
        assert by[BOUNCED]["suppression"] == "hard" and by[TAGGED]["status"] == "sent"
        empty = lir.summary(cx, "2026-12-23")
        assert empty["run"] is None and empty["reached"] == 0
    finally:
        cx.close()


def test_the_record_route(monkeypatch, rig):
    import app as appmod
    monkeypatch.setattr(appmod, "LOG_DB", rig.path)
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "route-key")
    rig.weekly.run(_args(only_list=_listed()))
    client = appmod.app.test_client()
    assert client.get("/api/console/live-invitation?date=2026-12-16").status_code == 401
    head = {"X-Console-Key": "route-key"}
    r = client.get("/api/console/live-invitation?date=2026-12-16", headers=head)
    assert r.status_code == 200 and r.get_json()["reached"] == 4
    assert "rows" not in r.get_json()
    r = client.get("/api/console/live-invitation?date=2026-12-16&rows=1", headers=head)
    assert len(r.get_json()["rows"]) == 7
    assert client.get("/api/console/live-invitation?date=next",
                      headers=head).status_code == 400


# ── review round 2 ──────────────────────────────────────────────────────────

def test_a_suppressed_write_never_overwrites_a_held_row(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    for email, status in ((TAGGED, "sending"), (E4L, "sent"), (BOARD_ONLY, "failed")):
        cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
                   "VALUES ('c',?,?)", (email, status))
    cx.commit()
    for email in (TAGGED, E4L, BOARD_ONLY, BOUNCED):
        rig.weekly._record_suppressed(cx, "c", email)
    rows = dict(cx.execute("SELECT email, status FROM weekly_live_invitation_recipients"))
    cx.close()
    assert rows == {TAGGED: "sending", E4L: "sent", BOARD_ONLY: "suppressed",
                    BOUNCED: "suppressed"}


def test_a_complaint_from_an_uncertain_send_counts(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('c',?,'unknown')", (TAGGED,))
    cx.execute("INSERT INTO email_suppression (email,bounce_type,reason,source) "
               "VALUES (?,'complaint','x','ses-complaint')", (TAGGED,))
    cx.commit()
    rep = rig.weekly._campaign_reputation(cx, "c")
    cx.close()
    assert (rep["sent"], rep["complaints"]) == (1, 1)


def test_a_resumed_run_waits_before_its_first_step(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('weekly-live-community-2026-12-16',?,'sent')", (TAGGED,))
    cx.commit()
    cx.close()
    rig.weekly.run(_args(only_list=_listed(), steps="100", step_wait_minutes=7))
    assert rig.slept and rig.slept[0] == 7 * 60
    assert TAGGED not in [m["email"] for m in rig.sent]


def test_a_fresh_run_does_not_wait_before_its_first_step(rig):
    """The control for the test above."""
    rig.weekly.run(_args(only_list=_listed(), steps="100", step_wait_minutes=7))
    assert 7 * 60 not in rig.slept


def test_a_database_error_prints_no_address(monkeypatch, rig, capsys):
    def boom(args):
        raise sqlite3.IntegrityError(f"UNIQUE failed: Key (email)=({TAGGED})")
    monkeypatch.setattr(rig.weekly, "run", boom)
    monkeypatch.setattr(rig.weekly.sys, "argv",
                        ["x", "--dry-run", "--date", "2026-12-16"])
    with pytest.raises(SystemExit) as exc:
        rig.weekly.main()
    assert exc.value.code == 1
    out = capsys.readouterr()
    assert "@" not in out.out + out.err and "IntegrityError" in out.out


def test_the_real_wrapper_builds_one_footer_from_the_right_sender(monkeypatch, rig):
    """Only the SES network client is stood in for: ses_mail.send runs for real."""
    from email import message_from_bytes, policy
    from email.utils import parseaddr
    from dashboard import ses_mail
    captured = []

    class Client:
        def send_email(self, **kw):
            captured.append(kw)
            return {"MessageId": "real-1"}
    monkeypatch.setattr(ses_mail, "_client", lambda: Client())
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    weekly = _weekly()
    monkeypatch.setattr(weekly, "_event_gate", lambda d: {"ok": True, "issues": []})
    monkeypatch.setattr(weekly.appmod, "LOG_DB", rig.path)
    monkeypatch.setattr(weekly, "_authoritative_access_sets", lambda: (set(), set()))
    monkeypatch.setattr(weekly, "_board_emails", lambda: {BOARD_ONLY})
    monkeypatch.setattr(weekly, "_spend_set", lambda: set())
    monkeypatch.setattr(weekly.client_portal, "ensure_token", lambda cx, email, name: "tok")
    monkeypatch.setattr(weekly.time, "sleep", lambda s: None)
    assert weekly.run(_args(only_list=_listed([TAGGED]))) == 0
    [call] = captured
    msg = message_from_bytes(call["Content"]["Raw"]["Data"], policy=policy.default)
    assert parseaddr(msg["From"]) == ("Dr. Glen Swartwout", "drglen@mail.remedymatch.com")
    assert call["ConfigurationSetName"] == "test-set"
    assert msg.get_body(("plain",)).get_content().count("Unsubscribe:") == 1
    assert "scope=weekly-live" in msg["List-Unsubscribe"]
    assert _rows(rig.path)[TAGGED] == "sent"


# ── review round 1 ──────────────────────────────────────────────────────────

def _run_status(path):
    cx = sqlite3.connect(path)
    try:
        return cx.execute("SELECT status FROM weekly_live_invitation_runs").fetchone()[0]
    finally:
        cx.close()


def test_the_ghl_path_refuses_while_an_ses_run_is_sending(monkeypatch, rig):
    weekly = rig.weekly
    cx = sqlite3.connect(rig.path)
    weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_runs (campaign_id,status,updated_at) "
               "VALUES ('weekly-live-community-2026-12-16','sending',?)", (weekly._now(),))
    cx.commit()
    cx.close()
    monkeypatch.delenv("LIVE_INVITE_TRANSPORT")
    contact = {"id": "c1", "email": TAGGED, "firstName": "Pat"}
    monkeypatch.setattr(weekly, "_build_audience", lambda **k: (
        {TAGGED: contact}, {"pb:member": {TAGGED}, "e4l account": set()}, set(), set(), []))
    ghl_sent = []
    monkeypatch.setattr(weekly, "_send", lambda *a, **k: ghl_sent.append(1) or (201, "m", {}))
    with pytest.raises(RuntimeError, match="already sending"):
        weekly.run(_args(only_list=_listed([TAGGED])))
    assert ghl_sent == []


def test_an_error_mid_run_does_not_leave_the_run_sending(monkeypatch, rig):
    def broken(cx, email, name):
        raise RuntimeError("portal table locked")
    monkeypatch.setattr(rig.weekly.client_portal, "ensure_token", broken)
    with pytest.raises(RuntimeError):
        rig.weekly.run(_args(only_list=_listed([TAGGED])))
    assert _run_status(rig.path) == "stopped_error"


def test_the_run_row_is_refreshed_around_each_wait(monkeypatch, rig):
    touched = []
    monkeypatch.setattr(rig.weekly, "_touch_run", lambda connect, cid: touched.append(cid))
    rig.weekly.run(_args(only_list=_listed(), steps="1,1", step_wait_minutes=5))
    assert len(touched) == 4      # before and after each of the two waits


def test_the_dry_run_counts_people_greeted_without_a_name(rig, capsys):
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE people SET first_name='' WHERE email=?", (TAGGED,))
    cx.commit()
    cx.close()
    rig.weekly.run(_args(send=False, dry_run=True, only_list=_listed()))
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["counts"]["no_first_name"] == 1


def test_the_record_route_fails_closed_on_a_database_error(monkeypatch, rig):
    import app as appmod
    from dashboard import live_invitation_record as lir
    monkeypatch.setattr(appmod, "LOG_DB", rig.path)
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "route-key")

    def broken(cx, target, rows=False):
        raise sqlite3.OperationalError("no such table: weekly_live_invitation_runs")
    monkeypatch.setattr(lir, "summary", broken)
    client = appmod.app.test_client()
    try:
        r = client.get("/api/console/live-invitation?date=2026-12-16",
                       headers={"X-Console-Key": "route-key"})
    except sqlite3.OperationalError:
        return                      # propagated in testing mode: not an empty answer
    assert r.status_code == 500


def test_expect_transport_refuses_a_mismatch(monkeypatch, rig, capsys):
    """The launcher's --transport ses also passes --expect-transport ses."""
    ran = []
    monkeypatch.setattr(rig.weekly, "run", lambda args: ran.append(1) or 0)
    monkeypatch.delenv("LIVE_INVITE_TRANSPORT")
    monkeypatch.setattr(rig.weekly.sys, "argv", ["x", "--dry-run", "--date", "2026-12-16",
                                                 "--expect-transport", "ses"])
    with pytest.raises(RuntimeError, match="expected ses"):
        rig.weekly.main()
    assert ran == []
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "ses")
    with pytest.raises(SystemExit) as done:
        rig.weekly.main()
    assert done.value.code == 0 and ran == [1]


# ── review round 3: mutation survivors ──────────────────────────────────────

def _client_error(status=None):
    from botocore.exceptions import ClientError
    resp = {"Error": {"Code": "X", "Message": "m"}}
    if status is not None:
        resp["ResponseMetadata"] = {"HTTPStatusCode": status}
    return ClientError(resp, "SendEmail")


@pytest.mark.parametrize("status,outcome", [(400, None), (500, "unknown"),
                                            (None, "unknown")])
def test_failure_outcome_only_a_4xx_is_surely_not_sent(status, outcome):
    """Round 3, mutations 27 and 28: a 5xx or a missing status may follow acceptance."""
    from dashboard import ses_mail
    assert ses_mail.failure_outcome(_client_error(status)) == outcome


def test_a_5xx_is_recorded_unknown_and_never_resent(monkeypatch, rig):
    from dashboard import ses_mail
    calls = []

    def raising(*a, **k):
        calls.append(1)
        raise _client_error(503)
    monkeypatch.setattr(ses_mail, "send", raising)
    monkeypatch.setattr(rig.weekly, "_ses_send_one", _weekly()._ses_send_one)
    assert rig.weekly.run(_args(only_list=_listed([TAGGED]))) == 3
    assert _rows(rig.path)[TAGGED] == "unknown"
    cx = sqlite3.connect(rig.path)
    cx.execute("UPDATE weekly_live_invitation_runs SET status='stopped_unknown'")
    cx.commit()
    cx.close()
    rig.weekly.run(_args(only_list=_listed([TAGGED])))
    assert len(calls) == 1


def test_a_resumed_run_over_the_threshold_mails_nobody(rig):
    """Round 3, mutation 22: the check runs before step 1 too."""
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('weekly-live-community-2026-12-16','x@example.com','sent')")
    cx.execute("INSERT INTO email_suppression (email,bounce_type,reason,source) "
               "VALUES ('x@example.com','complaint','x','ses-complaint')")
    cx.commit()
    cx.close()
    assert rig.weekly.run(_args(only_list=_listed(), step_wait_minutes=0)) == 4
    assert rig.sent == []


def test_spending_does_not_waive_an_unsubscribe(monkeypatch, rig):
    """Round 3, mutation 13: the spend set opens Group Coaching, never the waiver."""
    monkeypatch.setattr(rig.weekly, "_spend_set", lambda: {FREE_HUB_OPTOUT})
    rig.weekly.run(_args(only_list=_listed()))
    assert FREE_HUB_OPTOUT not in [m["email"] for m in rig.sent]


def test_a_second_ses_job_refuses_while_one_is_sending(rig):
    """Round 3, mutation 32."""
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_runs (campaign_id,status,updated_at) "
               "VALUES ('weekly-live-community-2026-12-16','sending',?)",
               (rig.weekly._now(),))
    cx.commit()
    cx.close()
    with pytest.raises(RuntimeError, match="already sending"):
        rig.weekly.run(_args(only_list=_listed()))
    assert rig.sent == []


def test_a_rate_exactly_at_the_threshold_does_not_halt(monkeypatch, rig):
    """Round 3, mutation 17: halt only ABOVE the threshold. 1 complaint in 4 is 0.25."""
    _complain_after_first(rig, monkeypatch)
    assert rig.weekly.run(_args(only_list=_listed(), steps="4",
                                complaint_max=0.25)) == 0
    rep_halt = {"sent": 4, "complaints": 1, "hard_bounces": 0}
    assert rig.weekly._over_threshold(rep_halt, 0.25) is False
    assert rig.weekly._over_threshold(rep_halt, 0.24) is True


def test_the_default_failure_limit_is_five(monkeypatch, rig):
    """Round 3, mutation 24: five failures in a row stop the run."""
    monkeypatch.setattr(rig.weekly, "_build_audience_local", lambda: (
        {f"p{i}@example.com": {"firstName": "", "name": ""} for i in range(8)},
        {"pb:member": {"p0@example.com"}, "e4l account": {"p0@example.com"}}, set(), set()))
    calls = []
    monkeypatch.setattr(rig.weekly, "_ses_send_one",
                        lambda *a: calls.append(1) or ("failed", "", "Throttling"))
    assert rig.weekly.run(_args(send=True, only_list=_listed(
        [f"p{i}@example.com" for i in range(8)]))) == 5
    assert len(calls) == 5


def test_a_suppressed_person_held_by_another_run_reports_held(rig):
    """Round 3, mutation 3."""
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('c',?,'sending')", (BOUNCED,))
    cx.commit()
    cx.close()
    status = rig.weekly._send_and_record(
        lambda: sqlite3.connect(rig.path), "c", BOUNCED, {}, set(), set(),
        __import__("datetime").date(2026, 12, 16), "s", lambda *a: ("sent", "m", ""))
    assert status == "held"


def test_the_record_counts_a_sending_row_as_uncertain(rig):
    """Round 3, mutation 39."""
    from dashboard import live_invitation_record as lir
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES ('weekly-live-community-2026-12-16',?,'sending')", (TAGGED,))
    cx.commit()
    s = lir.summary(cx, "2026-12-16")
    cx.close()
    assert (s["uncertain"], s["reached"]) == (1, 0)
