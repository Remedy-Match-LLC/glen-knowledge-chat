"""Card 1614: the one-off Group Coaching change email (--group-coaching-change-1614).

Drives run_group_coaching_change() against a real SQLite file with the app's own
suppression check in place. Only Zoom, the SES call and the Postgres rosters are faked.
"""
import hashlib
import importlib.util
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from dashboard import email_suppression as es
from dashboard import live_event_series as les

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("PINECONE_API_KEY", "test-key")

REPO = Path(__file__).parents[1]
COPY = REPO / "data" / "group-coaching-change-1614.md"
APPROVED_MD5 = "7e5ea26640bf9d5145d0ed60ccae6809"   # card 1614, 2026-12-28T19:20:08Z
GC_MEETING, MC_MEETING = "81111111111", "82222222222"
BEFORE = datetime(2026, 12, 29, 1, 0, tzinfo=timezone.utc)   # 28 Dec 15:00 HST

ANA = "ana.client@mailhost.org"           # hub first name Ana
BEN = "ben.client@mailhost.org"           # not in the hub: no first name
HUBPAID = "hubpaid@mailhost.org"          # paid, unsubscribed by hub tag only: removed
HUBFREE = "hubfree@mailhost.org"          # not paid, hub tag: removed
BOUNCED = "bounced@mailhost.org"          # SES hard bounce row
OPTED = "opted@mailhost.org"              # email opt-out row
DND = "dnd@mailhost.org"                  # GHL do-not-disturb row
FINAL = sorted([ANA, BEN])

REGISTRANTS = [
    {"email": ANA, "first_name": "Ana", "last_name": "Client"},
    {"email": " Ana.Client@Mailhost.org ", "first_name": "Ana", "last_name": "C"},  # dup
    {"email": BEN, "first_name": "Ben", "last_name": "Client"},
    {"email": "not-an-email", "first_name": "X", "last_name": "Y"},
    {"email": "drglenswartwout@gmail.com", "first_name": "Glen", "last_name": "S"},
    {"email": "suerae1111@gmail.com", "first_name": "Rae", "last_name": "L"},
    {"email": "this.elf@gmail.com", "first_name": "Glen", "last_name": "S"},
    {"email": "portal.user@mailhost.org", "first_name": "Portal", "last_name": "Test"},
    {"email": "zztest+groupcoaching@example.com", "first_name": "ZZ", "last_name": "T"},
    {"email": BOUNCED, "first_name": "Bo", "last_name": "B"},
    {"email": OPTED, "first_name": "Oli", "last_name": "O"},
    {"email": DND, "first_name": "Dee", "last_name": "D"},
    {"email": HUBFREE, "first_name": "Fay", "last_name": "F"},
    {"email": HUBPAID, "first_name": "Pia", "last_name": "P"},
]


def _weekly():
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_gcc_under_test",
        REPO / "scripts" / "weekly_live_invitation.py")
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
    les.upsert_series(cx, "group-coaching", "Group Coaching", GC_MEETING, "")
    les.upsert_series(cx, "free-masterclass", "Free Wellness Whispering MasterClass",
                      MC_MEETING, "")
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
    monkeypatch.setattr(weekly, "_authoritative_access_sets", lambda: ({HUBPAID}, set()))
    zoom_calls = []
    meeting = {"meeting_id": GC_MEETING, "topic": "Group Coaching", "type": 8,
               "host_email": "drglenswartwout@gmail.com"}
    monkeypatch.setattr(zoom, "get_token", lambda *a, **k: "tok")
    monkeypatch.setattr(zoom, "get_meeting",
                        lambda token, mid, **k: zoom_calls.append(("meeting", mid)) or meeting)
    monkeypatch.setattr(zoom, "list_registrants",
                        lambda token, mid, **k: zoom_calls.append(("registrants", mid))
                        or [dict(r) for r in REGISTRANTS])

    def no_ghl(*a, **k):
        raise AssertionError("this mode must not call GoHighLevel")
    monkeypatch.setattr(weekly, "_api", no_ghl)
    sent = []

    def fake_send(email, subject, text, body_html):
        sent.append({"email": email, "subject": subject, "text": text, "html": body_html})
        return "sent", f"ses-{len(sent)}", ""
    slept = []
    clock = SimpleNamespace(now=BEFORE)

    def go(send_one=None, sleep=None, **kw):
        return weekly.run_group_coaching_change(_args(**kw), send_one=send_one or fake_send,
                                                sleep=sleep or slept.append,
                                                clock=lambda: clock.now)
    return SimpleNamespace(weekly=weekly, path=path, sent=sent, slept=slept, go=go,
                           zoom_calls=zoom_calls, meeting=meeting, clock=clock,
                           fake_send=fake_send)


def _hashes(emails, sep=","):
    return sep.join(hashlib.sha256(e.strip().lower().encode()).hexdigest()[:8]
                    for e in emails)


def _args(**kw):
    base = dict(date="2026-12-29", dry_run=False, send=True, expect_count=2,
                paid_hub_unsub_decided="exclude", expect_hashes=_hashes(FINAL), steps=None,
                step_wait_minutes=None, complaint_max=None)
    base.update(kw)
    return SimpleNamespace(**base)


def _rows(path, campaign="group-coaching-change-2026-12-29"):
    cx = sqlite3.connect(path)
    try:
        return dict(cx.execute("SELECT email, status FROM weekly_live_invitation_recipients "
                               "WHERE campaign_id=?", (campaign,)).fetchall())
    except sqlite3.OperationalError:
        return {}
    finally:
        cx.close()


def _no_recipient_address(out):
    """Only the sender's own address may appear in the printed report."""
    shown = out.replace("drglen@mail.remedymatch.com", "")
    return "@" not in shown


def _sha8(email):
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:8]


# ── the approved copy ───────────────────────────────────────────────────────

def test_the_copy_file_is_the_approved_one_byte_for_byte():
    assert hashlib.md5(COPY.read_bytes()).hexdigest() == APPROVED_MD5
    weekly = _weekly()
    assert weekly.GCC_COPY_MD5 == APPROVED_MD5
    assert weekly.GCC_COPY_PATH == COPY.resolve()


def test_the_built_email_carries_every_body_line_verbatim(monkeypatch):
    weekly = _weekly()
    from dashboard import unsubscribe
    monkeypatch.setattr(unsubscribe, "_SECRET", "test-secret-abc", raising=False)
    lines = COPY.read_text(encoding="utf-8").split("\n")
    assert lines[0].startswith("# ")
    subject_line = next(l for l in lines[1:] if l.strip())
    assert subject_line.startswith("Subject: ")
    start = lines.index("Aloha {first name},")
    body = "\n".join(lines[start:]).rstrip("\n")
    assert weekly._gcc_subject() == subject_line[len("Subject: "):]
    text, html_body = weekly._gcc_copy("Ana", "", False, None, ANA, footer=False)
    assert text == body.replace("Aloha {first name},", "Aloha Ana,")
    for line in lines[start + 1:]:
        assert line in text
        if line.strip():
            assert line.replace("'", "&#x27;") in html_body
    # The SES send adds the footer itself; the preview form carries the same scope.
    with_footer, _ = weekly._gcc_copy("Ana", "", False, None, ANA)
    assert with_footer.startswith(text) and "scope=weekly-live" in with_footer


def test_no_usable_first_name_greets_plain_aloha():
    weekly = _weekly()
    assert weekly._gcc_copy("", footer=False)[0].startswith("Aloha,\n\n")
    assert weekly._gcc_copy("Drglenswartwout", "", False, None,
                            "drglenswartwout@gmail.com", footer=False)[0].startswith("Aloha,\n")


def test_a_changed_copy_file_refuses(tmp_path):
    weekly = _weekly()
    changed = tmp_path / "change.md"
    changed.write_bytes(COPY.read_bytes().replace(b"two working days", b"three working days"))
    with pytest.raises(RuntimeError, match="md5"):
        weekly._gcc_copy_source(changed)


def test_the_copy_has_no_em_dash():
    weekly = _weekly()
    weekly._refuse_em_dash(weekly._gcc_subject(), weekly.GCC_DATE, weekly._gcc_copy)
    assert "—" not in COPY.read_text(encoding="utf-8")


def test_the_send_goes_through_ses_from_drglen_with_the_default_reply_to(monkeypatch):
    weekly = _weekly()
    from dashboard import ses_mail
    seen = {}
    monkeypatch.setattr(ses_mail, "send", lambda cx, to, subject, text, html, **kw:
                        seen.update(kw, to=to) or {"sent": True, "message_id": "m1"})
    assert weekly._ses_send_one(ANA, "s", "t", "h") == ("sent", "m1", "")
    assert seen["from_addr"] == "Dr. Glen Swartwout <drglen@mail.remedymatch.com>"
    assert seen["reply_to"] == ses_mail.REPLY_TO
    assert seen["scope"] == "weekly-live" and seen["marketing"] is True


# ── the audience filters ───────────────────────────────────────────────────

def test_dry_run_counts_each_filter_and_sends_nothing(rig, capsys):
    assert rig.go(send=False, dry_run=True, expect_count=None) == 0
    out = capsys.readouterr().out
    report = json.loads(out.strip().splitlines()[-1])
    assert report["status"] == "DRY_RUN" and report["transport"] == "ses"
    c = report["counts"]
    assert c["registrants_before_filtering"] == len(REGISTRANTS)
    assert (c["removed_no_valid_email"], c["removed_duplicate"], c["removed_host"],
            c["removed_test"], c["removed_ses_suppression"], c["removed_email_optout"],
            c["removed_ghl_dnd"], c["removed_hub_unsubscribe"]) == (1, 1, 3, 2, 1, 1, 1, 2)
    assert c["removed_hub_unsubscribe_paid"] == 1
    assert c["removed_hub_unsubscribe_paid_sha256_8"] == [_sha8(HUBPAID)]
    assert c["removed_hub_unsubscribe_unpaid"] == 1
    assert c["removed_hub_unsubscribe_unpaid_sha256_8"] == [_sha8(HUBFREE)]
    assert c["final_count"] == 2 and c["would_send"] == 2 and c["no_first_name"] == 1
    assert report["recipients_sha256_8"] == [_sha8(e) for e in FINAL]
    assert report["campaign_id"] == "group-coaching-change-2026-12-29"
    assert rig.sent == [] and _rows(rig.path) == {}
    assert _no_recipient_address(out)
    assert ("registrants", GC_MEETING) in rig.zoom_calls
    assert all(mid != MC_MEETING for _kind, mid in rig.zoom_calls)


def test_the_opt_out_filter_removes_an_opted_out_registrant(rig, capsys):
    rig.go(send=False, dry_run=True, expect_count=None)
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert _sha8(OPTED) not in report["recipients_sha256_8"]
    assert _sha8(DND) not in report["recipients_sha256_8"]
    assert _sha8(HUBFREE) not in report["recipients_sha256_8"]
    assert _sha8(HUBPAID) not in report["recipients_sha256_8"]


def test_a_meeting_not_titled_group_coaching_refuses(rig):
    rig.meeting["topic"] = "Free Wellness Whispering MasterClass"
    with pytest.raises(RuntimeError, match="not titled Group Coaching"):
        rig.go(send=False, dry_run=True, expect_count=None)


# ── the send guards ────────────────────────────────────────────────────────

def test_send_without_expect_count_refuses_before_reading_zoom(rig):
    with pytest.raises(RuntimeError, match="--expect-count"):
        rig.go(expect_count=None)
    assert rig.sent == [] and rig.zoom_calls == [] and _rows(rig.path) == {}


def test_send_with_a_different_count_refuses(rig):
    for wrong in (1, 3, 0):
        with pytest.raises(RuntimeError, match="does not match the final count 2"):
            rig.go(expect_count=wrong)
    assert rig.sent == [] and _rows(rig.path) == {}


def test_send_after_the_masterclass_starts_refuses(rig):
    with pytest.raises(RuntimeError, match="has started"):
        rig.weekly.run_group_coaching_change(
            _args(), send_one=lambda *a: ("sent", "x", ""), sleep=lambda s: None,
            clock=lambda: datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc))
    assert _rows(rig.path) == {}


def test_send_with_the_matching_count_mails_exactly_the_final_list(rig, capsys):
    assert rig.go() == 0
    assert sorted(m["email"] for m in rig.sent) == FINAL
    rows = _rows(rig.path)
    assert rows == {e: "sent" for e in FINAL}
    by = {m["email"]: m for m in rig.sent}
    assert by[ANA]["text"].startswith("Aloha Ana,\n\n")
    assert by[BEN]["text"].startswith("Aloha,\n\n")
    assert all(m["subject"] == rig.weekly._gcc_subject() for m in rig.sent)
    out = capsys.readouterr().out
    assert '"status": "verified_sent"' in out and _no_recipient_address(out)


def test_a_resume_skips_anyone_already_sent(rig, capsys):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    rig.weekly._record_recipient(cx, "group-coaching-change-2026-12-29", ANA, "", "ses-0",
                                 "sent")
    cx.close()
    assert rig.go() == 0
    assert [m["email"] for m in rig.sent] == [BEN]
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["counts"]["already_sent"] == 1 and report["counts"]["sent"] == 1
    # A second run mails nobody.
    rig.sent.clear()
    assert rig.go() == 0
    assert rig.sent == []


def test_it_never_claims_the_day_and_is_not_blocked_by_a_masterclass_claim(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    rig.weekly._claim_day(cx, "2026-12-29", "weekly-live-masterclass-2026-12-29", ANA)
    cx.close()
    rig.go()
    assert ANA in [m["email"] for m in rig.sent]
    cx = sqlite3.connect(rig.path)
    claims = cx.execute("SELECT campaign_id, email FROM weekly_live_invitation_day_claims"
                        ).fetchall()
    cx.close()
    assert claims == [("weekly-live-masterclass-2026-12-29", ANA)]
    # And its ledger rows never count against the MasterClass or weekly campaigns.
    # _cross_mode_holds counts the OTHER mode: the weekly run sees only the MasterClass
    # claim, and the MasterClass run sees nothing at all from this campaign's 3 sends.
    assert rig.weekly._cross_mode_holds(rig.weekly.GCC_DATE, False) == 1
    assert rig.weekly._cross_mode_holds(rig.weekly.GCC_DATE, True) == 0


def test_the_wrong_date_refuses(rig):
    with pytest.raises(RuntimeError, match="--date 2026-12-29"):
        rig.go(date="2026-12-30")


# ── the other modes ────────────────────────────────────────────────────────

def test_the_other_modes_are_unchanged():
    weekly = _weekly()
    assert weekly._campaign_for(True, weekly.GCC_DATE) == "weekly-live-masterclass-2026-12-29"
    assert weekly._campaign_for(False, weekly.GCC_DATE) == "weekly-live-community-2026-12-29"
    assert weekly._mode(False)["copy"] is weekly._copy
    assert weekly._mode(True)["copy"] is weekly._masterclass_copy


def _main(weekly, monkeypatch, argv, refusal=None):
    """Runs main(). With `refusal`, main must raise exactly that RuntimeError; without,
    it must exit through SystemExit from the mode it routed to."""
    monkeypatch.setattr(sys, "argv", ["weekly_live_invitation.py"] + argv)
    called = []
    monkeypatch.setattr(weekly, "run", lambda a: called.append("run") or 0)
    monkeypatch.setattr(weekly, "run_group_coaching_change",
                        lambda a: called.append("gcc") or 0)
    if refusal:
        with pytest.raises(RuntimeError, match=refusal):
            weekly.main()
    else:
        with pytest.raises(SystemExit) as stop:
            weekly.main()
        assert stop.value.code == 0
    return called


def test_main_routes_the_flag_and_leaves_other_runs_alone(monkeypatch):
    weekly = _weekly()
    day = ["--dry-run", "--date", "2026-12-29"]
    assert _main(weekly, monkeypatch, day + ["--group-coaching-change-1614"]) == ["gcc"]
    assert _main(weekly, monkeypatch,
                 day + ["--masterclass-only", "--duration", "120"]) == ["run"]
    only = ("--expect-count, --expect-hashes and --paid-hub-unsub-decided are only for "
            "--group-coaching-change-1614")
    for extra in (["--expect-count", "3"], ["--expect-hashes", "deadbeef"],
                  ["--paid-hub-unsub-decided=exclude"]):
        assert _main(weekly, monkeypatch, day + extra, refusal=only) == []
    alone = ("--group-coaching-change-1614 runs alone: no --masterclass-only, "
             "--correction, --test-to or --only-list")
    assert _main(weekly, monkeypatch, day + ["--group-coaching-change-1614",
                                             "--masterclass-only"], refusal=alone) == []


# ── review round 2: no hub-unsubscribe waiver, the cutoff, unresolved rows ─────

def test_a_paid_member_unsubscribed_in_the_hub_is_not_mailed(rig):
    rig.go()
    assert HUBPAID not in [m["email"] for m in rig.sent]
    assert HUBPAID not in _rows(rig.path)


def test_send_refuses_a_paid_hub_unsubscribe_without_the_decision(rig, capsys):
    assert rig.go(paid_hub_unsub_decided=None) == 8
    out = capsys.readouterr().out
    assert "paid member removed by hub unsubscribe only: needs Glen" in out
    assert rig.sent == [] and _rows(rig.path) == {}


def test_with_no_paid_hub_unsubscribe_no_decision_is_needed(rig, monkeypatch):
    monkeypatch.setattr(rig.weekly, "_authoritative_access_sets", lambda: (set(), set()))
    assert rig.go(paid_hub_unsub_decided=None) == 0
    assert sorted(m["email"] for m in rig.sent) == FINAL


def test_only_exclude_is_accepted_for_the_decision_flag(monkeypatch, capsys):
    weekly = _weekly()
    monkeypatch.setattr(sys, "argv", ["weekly_live_invitation.py", "--send", "--date",
                                      "2026-12-29", "--group-coaching-change-1614",
                                      "--expect-count", "2",
                                      "--paid-hub-unsub-decided=include"])
    monkeypatch.setattr(weekly, "run_group_coaching_change",
                        lambda a: pytest.fail("must not run"))
    with pytest.raises(SystemExit) as stop:
        weekly.main()
    assert stop.value.code == 2


def test_a_ramp_wait_that_crosses_the_cutoff_stops_and_leaves_the_rest_unsent(rig, capsys):
    from zoneinfo import ZoneInfo
    hst = ZoneInfo("Pacific/Honolulu")
    rig.clock.now = datetime(2026, 12, 29, 13, 45, tzinfo=hst)

    def wait(seconds):
        rig.clock.now = rig.clock.now + timedelta(seconds=seconds)
    assert rig.go(steps="1", step_wait_minutes=30, sleep=wait) == 7
    assert [m["email"] for m in rig.sent] == [ANA]
    assert _rows(rig.path) == {ANA: "sent"}          # BEN: no row, no claim, unsent
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["status"] == "stopped_cutoff"
    assert report["counts"]["left_unsent_at_cutoff"] == 1
    # The check right after the wait stops the run before step 2 begins. Without it, the
    # per-send check still stops the send, but step 2 is counted as started.
    assert report["counts"]["steps_done"] == 1


def test_the_cutoff_is_checked_before_every_single_send(rig, capsys):
    from zoneinfo import ZoneInfo
    rig.clock.now = datetime(2026, 12, 29, 13, 59, tzinfo=ZoneInfo("Pacific/Honolulu"))

    def send_then_tick(email, subject, text, body_html):
        rig.clock.now = datetime(2026, 12, 29, 14, 0, tzinfo=ZoneInfo("Pacific/Honolulu"))
        return rig.fake_send(email, subject, text, body_html)
    assert rig.go(send_one=send_then_tick) == 7
    assert [m["email"] for m in rig.sent] == [ANA]
    assert _rows(rig.path) == {ANA: "sent"}


def test_an_unknown_or_sending_row_refuses_the_whole_run(rig, capsys):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    rig.weekly._record_recipient(cx, "group-coaching-change-2026-12-29", ANA, "", "",
                                 "unknown")
    rig.weekly._record_recipient(cx, "group-coaching-change-2026-12-29",
                                 "someone.else@mailhost.org", "", "", "sending")
    cx.close()
    assert rig.go() == 6
    out = capsys.readouterr().out
    status = json.loads(out.strip().splitlines()[-1])
    assert status["status"] == "refused_unresolved_rows" and status["unresolved_rows"] == 2
    assert rig.sent == []
    rig.go(send=False, dry_run=True, expect_count=None)
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["status"] == "DRY_RUN_UNRESOLVED_ROWS"
    assert report["counts"]["unresolved_rows"] == 2


def test_never_verified_sent_while_an_unresolved_row_exists(rig, capsys):
    def send_and_leave_a_row(email, subject, text, body_html):
        cx = sqlite3.connect(rig.path)
        rig.weekly._record_recipient(cx, "group-coaching-change-2026-12-29",
                                     "other.run@mailhost.org", "", "", "sending")
        cx.close()
        return rig.fake_send(email, subject, text, body_html)
    assert rig.go(send_one=send_and_leave_a_row) == 2
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["status"] == "needs_attention"
    assert report["counts"]["unresolved_rows"] == 1


# ── review round 3: combined hub tags, --expect-hashes ─────────────────────────

def _add_people_row(path, email, tags):
    cx = sqlite3.connect(path)
    cx.execute("INSERT INTO people (email, first_name, name, tags) VALUES (?,?,?,?)",
               (email, "", "", json.dumps(tags)))
    cx.commit()
    cx.close()


def test_a_case_variant_row_tagged_unsubscribed_removes_the_person(rig, capsys):
    _add_people_row(rig.path, "Ana.Client@Mailhost.org", [es.UNSUBSCRIBED_TAG])
    rig.go(send=False, dry_run=True, expect_count=None, expect_hashes=None)
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert _sha8(ANA) not in report["recipients_sha256_8"]
    assert report["counts"]["removed_hub_unsubscribe_unpaid_sha256_8"] == sorted(
        [_sha8(ANA), _sha8(HUBFREE)])


def test_the_check_before_each_send_reads_the_combined_tags(rig):
    def send_and_tag_ben(email, subject, text, body_html):
        if email == ANA:   # Ben unsubscribes on a case-variant row after the plan
            _add_people_row(rig.path, " BEN.Client@Mailhost.ORG", [es.UNSUBSCRIBED_TAG])
        return rig.fake_send(email, subject, text, body_html)
    rig.go(send_one=send_and_tag_ben)
    assert [m["email"] for m in rig.sent] == [ANA]
    assert _rows(rig.path) == {ANA: "sent", BEN: "suppressed"}


def test_dry_run_prints_the_expect_hashes_value(rig, capsys):
    rig.go(send=False, dry_run=True, expect_count=None, expect_hashes=None)
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["expect_hashes"] == _hashes(FINAL)
    assert report["expect_hashes_render_runner"] == _hashes(FINAL, ":")


def test_send_without_expect_hashes_refuses(rig):
    with pytest.raises(RuntimeError, match="--expect-hashes"):
        rig.go(expect_hashes=None)
    assert rig.sent == [] and rig.zoom_calls == []


def test_an_added_person_refuses_and_is_named(rig):
    with pytest.raises(RuntimeError) as err:
        rig.go(expect_hashes=_hashes([ANA]), expect_count=2)
    assert f"added {_sha8(BEN)}; missing none" in str(err.value)
    assert rig.sent == [] and _rows(rig.path) == {}


def test_a_missing_person_refuses_and_is_named(rig):
    with pytest.raises(RuntimeError) as err:
        rig.go(expect_hashes=_hashes(FINAL) + ",deadbeef", expect_count=2)
    assert "added none; missing deadbeef" in str(err.value)
    assert rig.sent == [] and _rows(rig.path) == {}


def test_the_colon_form_of_the_hashes_is_accepted(rig):
    assert rig.go(expect_hashes=_hashes(FINAL, ":")) == 0
    assert sorted(m["email"] for m in rig.sent) == FINAL


# ── review round 4: the cutoff after the claim, --expect-transport ────────────

def test_a_cutoff_between_the_claim_and_the_send_marks_the_row_and_stops(rig, monkeypatch,
                                                                         capsys):
    from zoneinfo import ZoneInfo
    hst = ZoneInfo("Pacific/Honolulu")
    rig.clock.now = datetime(2026, 12, 29, 13, 59, tzinfo=hst)
    real_claim = rig.weekly._claim

    def claim_then_tick(cx, campaign_id, email):
        won = real_claim(cx, campaign_id, email)     # committed inside _claim
        rig.clock.now = datetime(2026, 12, 29, 14, 0, tzinfo=hst)
        return won
    monkeypatch.setattr(rig.weekly, "_claim", claim_then_tick)
    assert rig.go() == 7
    assert rig.sent == []
    assert _rows(rig.path) == {ANA: "cutoff_unsent"}     # BEN never claimed
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["status"] == "stopped_cutoff"
    assert report["counts"]["left_unsent_at_cutoff"] == 2
    # The marked row is never claimed again by a later run.
    cx = sqlite3.connect(rig.path)
    assert real_claim(cx, "group-coaching-change-2026-12-29", ANA) is False
    cx.close()


def test_expect_transport_is_checked_against_ses_in_this_mode(monkeypatch):
    weekly = _weekly()
    day = ["--dry-run", "--date", "2026-12-29", "--group-coaching-change-1614"]
    monkeypatch.setenv("LIVE_INVITE_TRANSPORT", "ghl")     # the env does not decide here
    assert _main(weekly, monkeypatch, day + ["--expect-transport", "ses"]) == ["gcc"]
    assert _main(weekly, monkeypatch, day + ["--expect-transport", "ghl"],
                 refusal="--group-coaching-change-1614 sends through ses, "
                         "expected ghl") == []
    # The other modes still check the environment's transport.
    assert _main(weekly, monkeypatch, ["--dry-run", "--date", "2026-12-29",
                                       "--expect-transport", "ses"],
                 refusal="transport is ghl, expected ses") == []
