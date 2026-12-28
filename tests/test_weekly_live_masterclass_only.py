"""--masterclass-only: one free MasterClass, no Group Coaching (Glen, card 1603, 2026-12-28).

The week of 29 December has one longer free Wellness Whispering MasterClass on Tuesday at
2:00 PM HST, for everyone. The copy is the approved v2 in the vault,
marketing/04 Copy/masterclass-invitation-2026-12-29/change.md, pinned word for word below.

Drives run() and run_test() through the SES rig from test_weekly_live_ses.py: real SQLite,
the app's own suppression check, a fake SES send. Nothing sends mail.
"""
import hashlib
import json
import sqlite3
from datetime import date

import pytest

from tests.test_weekly_live_ses import (  # noqa: F401  (rig is a fixture)
    E4L, MAILABLE, TAGGED, _args, _listed, _rows, rig)

DAY = date(2026, 12, 29)
CAMPAIGN = "weekly-live-masterclass-2026-12-29"
PORTAL = "https://myhealingoasis.com/portal/tok#calendar"

# change.md v4, with the greeting, the portal link and the signature as the template
# writes them. The join step is the "if it stays on Zoom through the portal" branch.
EXPECTED_SUBJECT = "Free Wellness Whispering MasterClass: Tuesday, December 29, 2 PM Hawaii"
EXPECTED_TEXT = (
    "Aloha Pat,\n\n"
    "On Tuesday, December 29, I am teaching the free Wellness Whispering MasterClass.\n\n"
    "It starts at 2:00 PM Hawaii time, which is 4:00 PM Pacific and 7:00 PM Eastern.\n\n"
    "This week it is one longer session for everyone in our community.\n\n"
    "Open the Live Calendar in your private MyHealingOasis portal to RSVP and get your own "
    "private Zoom join link:\n\n"
    f"{PORTAL}\n\n"
    "Please keep your portal link and your join link to yourself.\n\n"
    "With aloha,\nDr. Glen Swartwout")


OK_GATE = lambda d, *a, **k: {"ok": True, "issues": []}  # noqa: E731


def _mc_args(**kw):
    base = dict(date="2026-12-29", masterclass_only=True, join_step_confirmed=True,
                duration=120)
    base.update(kw)
    return _args(**base)


# ── the copy ────────────────────────────────────────────────────────────────

def test_subject_is_the_approved_subject(rig):
    assert rig.weekly._masterclass_subject(DAY) == EXPECTED_SUBJECT


def test_body_is_the_approved_copy_word_for_word(rig):
    for eligible in (True, False):
        text, html = rig.weekly._masterclass_copy("Pat", PORTAL, eligible, DAY, "")
        assert text == EXPECTED_TEXT
        assert f'<a href="{PORTAL}">' in html


def test_the_copy_names_no_group_coaching_and_no_access_paragraph(rig):
    text, _ = rig.weekly._masterclass_copy("Pat", PORTAL, False, DAY, "")
    assert "Group Coaching" not in text
    assert "upgrade" not in text and "included with" not in text


def test_a_greeting_built_from_the_address_is_dropped_as_in_the_template(rig):
    text, _ = rig.weekly._masterclass_copy("Drglenswartwout", PORTAL, False, DAY,
                                           "drglenswartwout@example.com")
    assert text.startswith("Aloha,\n\nOn Tuesday")


def test_the_footer_is_the_templates_footer(rig):
    from dashboard import unsubscribe
    text, html = rig.weekly._masterclass_copy("Pat", PORTAL, False, DAY, TAGGED)
    assert text.endswith(unsubscribe.footer_text(TAGGED, "weekly-live"))
    assert html.endswith(unsubscribe.footer_html(TAGGED, "weekly-live"))
    bare, _ = rig.weekly._masterclass_copy("Pat", PORTAL, False, DAY, TAGGED, footer=False)
    assert bare == EXPECTED_TEXT


def test_no_em_dash_in_subject_or_body(rig):
    rig.weekly._refuse_em_dash(EXPECTED_SUBJECT, DAY, rig.weekly._masterclass_copy)


# ── the default mode is unchanged ───────────────────────────────────────────

# sha256 of text + "|" + html from origin/main's _copy("Pat",
# "https://myhealingoasis.com/portal/t#calendar", eligible,
# 2026-12-30, ""), taken before this change.
DEFAULT_COPY_SHA = {
    True: "8eb52e58aa82b95f35919a647d4fa34e52ab150c844f565439febe9d2fea0f5a",
    False: "8911ba23f4cf8560454d827abd0f4353448504c6eada0d1a4cd837dce71cc7f8",
}


def test_default_subject_and_copy_are_byte_identical_to_before(rig):
    wed = date(2026, 12, 30)
    assert rig.weekly._subject(wed) == "Wednesday live community sessions: December 30"
    for eligible, digest in DEFAULT_COPY_SHA.items():
        text, html = rig.weekly._copy("Pat", "https://myhealingoasis.com/portal/t#calendar",
                                      eligible, wed, "")
        assert hashlib.sha256((text + "|" + html).encode()).hexdigest() == digest


def test_default_run_uses_the_two_session_gate_and_campaign(monkeypatch, rig):
    gates = []
    monkeypatch.setattr(rig.weekly, "_event_gate",
                        lambda d: gates.append("both") or {"ok": True, "issues": []})
    monkeypatch.setattr(rig.weekly, "_masterclass_gate",
                        lambda d, *a, **k: gates.append("mc") or {"ok": True, "issues": []})
    rig.weekly.run(_args(only_list=_listed([TAGGED])))
    assert gates == ["both"]
    assert rig.sent[0]["subject"] == "Wednesday live community sessions: December 16"
    assert "Group Coaching:" in rig.sent[0]["text"]
    assert _rows(rig.path) == {TAGGED: "sent"}


# ── the masterclass-only run ────────────────────────────────────────────────

def test_send_uses_the_masterclass_gate_copy_and_its_own_campaign(monkeypatch, rig):
    gates = []
    monkeypatch.setattr(rig.weekly, "_event_gate",
                        lambda d: gates.append("both") or {"ok": False, "issues": ["x"]})
    monkeypatch.setattr(rig.weekly, "_masterclass_gate",
                        lambda d, *a, **k: gates.append((d, a[0] if a else None)) or {"ok": True, "issues": []})
    assert rig.weekly.run(_mc_args(only_list=_listed())) == 0
    assert gates == [(DAY, 120)]
    assert sorted(m["email"] for m in rig.sent) == MAILABLE
    msg = next(m for m in rig.sent if m["email"] == TAGGED)
    assert msg["subject"] == EXPECTED_SUBJECT
    assert msg["text"] == EXPECTED_TEXT          # SES adds the footer itself
    assert _rows(rig.path, CAMPAIGN)[TAGGED] == "sent"
    assert _rows(rig.path) == {}, "the weekly campaign's ledger was not touched"


def test_dry_run_needs_no_join_confirmation_and_sends_nothing(monkeypatch, rig, capsys):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    args = _mc_args(send=False, dry_run=True, only_list=_listed(), join_step_confirmed=False)
    assert rig.weekly.run(args) == 0
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["subject"] == EXPECTED_SUBJECT and report["campaign_id"] == CAMPAIGN
    assert rig.sent == [] and _rows(rig.path, CAMPAIGN) == {}


def test_a_full_send_refuses_until_the_join_step_is_confirmed(monkeypatch, rig):
    gate = []
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", lambda d, *a, **k: gate.append(d))
    with pytest.raises(RuntimeError, match="--join-step-confirmed"):
        rig.weekly.run(_mc_args(only_list=_listed(), join_step_confirmed=False))
    assert gate == [] and rig.sent == []


def test_send_without_the_list_still_refuses(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    with pytest.raises(RuntimeError, match="--send requires --only-list"):
        rig.weekly.run(_mc_args())
    assert rig.sent == []


def test_a_failed_masterclass_gate_stops_the_run(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate",
                        lambda d, *a, **k: {"ok": False, "issues": [
                            "MasterClass portal occurrence missing"]})
    with pytest.raises(RuntimeError, match="MasterClass portal occurrence missing"):
        rig.weekly.run(_mc_args(only_list=_listed()))
    assert rig.sent == []


def test_the_complaint_halt_still_applies(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    monkeypatch.setattr(rig.weekly, "_campaign_reputation",
                        lambda cx, cid: {"sent": 10, "complaints": 5, "hard_bounces": 0})
    code = rig.weekly.run(_mc_args(only_list=_listed()))
    assert code == 4 and rig.sent == []


def test_test_to_sends_the_masterclass_copy_to_one_address(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    args = _mc_args(test_to=E4L, join_step_confirmed=False)
    assert rig.weekly.run_test(args) == 0
    assert [m["email"] for m in rig.sent] == [E4L]
    assert rig.sent[0]["subject"] == EXPECTED_SUBJECT
    assert _rows(rig.path, CAMPAIGN + "-test") == {E4L: "sent"}


# ── the gate itself, against real rows ──────────────────────────────────────

def _gate_db(rig, *, occurrence="occ-1229", series=True, meeting="22222222222",
             start="2026-12-29T14:00:00", duration=120, price=0, member_price=0):
    from dashboard import live_event_series as _les, masterclass as _mc
    cx = sqlite3.connect(rig.path)
    _mc.init_masterclass_tables(cx)
    _les.init_tables(cx)
    if series:
        _les.upsert_series(cx, "free-masterclass", "Free Wellness Whispering MasterClass",
                           "22222222222", "")
    cx.execute("INSERT INTO masterclass_events (topic,start_ts,duration_min,price_cents,"
               "member_price_cents,zoom_meeting_id,zoom_occurrence_id,registration_required) "
               "VALUES ('Free Wellness Whispering MasterClass',?,?,?,?,?,?,1)",
               (start, duration, price, member_price, meeting, occurrence))
    cx.execute("CREATE TABLE IF NOT EXISTS calendar_events (id INTEGER PRIMARY KEY, "
               "summary TEXT, start TEXT, location TEXT, status TEXT, zoom_meeting_id TEXT, "
               "zoom_occurrence_id TEXT, zoom_registration_required INTEGER)")
    cx.commit()
    cx.close()


def test_the_gate_passes_with_no_group_coaching_row(rig):
    _gate_db(rig)
    gate = rig.weekly._masterclass_gate(DAY, 120)
    assert gate["ok"], gate
    assert gate["masterclass_occurrence_id"] == "occ-1229"


def test_the_default_gate_fails_on_the_same_rows(rig):
    _gate_db(rig)
    from tests.test_weekly_live_ses import _weekly
    gate = _weekly()._event_gate(DAY)      # the rig stubs its own copy's gate
    assert not gate["ok"]
    assert "Group Coaching portal occurrence missing" in gate["issues"]


def test_the_gate_fails_without_an_occurrence_id(rig):
    _gate_db(rig, occurrence="")
    gate = rig.weekly._masterclass_gate(DAY, 120)
    assert gate["issues"] == ["MasterClass occurrence is not identity-safe"]


def test_the_gate_fails_without_the_series(rig):
    _gate_db(rig, series=False)
    gate = rig.weekly._masterclass_gate(DAY, 120)
    assert "free-masterclass stable series missing" in gate["issues"]


def test_the_gate_fails_on_another_day(rig):
    _gate_db(rig)
    gate = rig.weekly._masterclass_gate(date(2026, 12, 30), 120)
    assert gate["issues"] == ["MasterClass portal occurrence missing"]


@pytest.mark.parametrize("kw,issue", [
    ({"price": 1500}, "MasterClass is not free"),
    ({"member_price": 500}, "MasterClass is not free"),
    ({"duration": 60}, "MasterClass duration is 60 minutes, expected 120"),
    ({"start": "2026-12-29T15:00:00"}, "MasterClass starts at 2026-12-29T15:00:00, "
                                       "expected 2026-12-29T14:00:00"),
    ({"start": "2026-12-29T14:30:00"}, "MasterClass starts at 2026-12-29T14:30:00, "
                                       "expected 2026-12-29T14:00:00"),
    ({"meeting": ""}, "MasterClass has no Zoom meeting id"),
    ({"meeting": "99999999999"}, "MasterClass Zoom meeting is not the free-masterclass series"),
])
def test_the_gate_refuses_what_the_copy_does_not_promise(rig, kw, issue):
    _gate_db(rig, **kw)
    gate = rig.weekly._masterclass_gate(DAY, 120)
    assert not gate["ok"] and gate["issues"] == [issue]


def test_the_gate_refuses_with_no_duration(rig):
    _gate_db(rig)
    assert not rig.weekly._masterclass_gate(DAY, None)["ok"]


def test_a_run_without_duration_refuses_before_the_gate(monkeypatch, rig):
    gate = []
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", lambda d, *a, **k: gate.append(d))
    for args in (_mc_args(only_list=_listed(), duration=None),
                 _mc_args(send=False, dry_run=True, duration=None),
                 _mc_args(test_to=E4L, duration=None)):
        runner = rig.weekly.run_test if args.test_to else rig.weekly.run
        with pytest.raises(RuntimeError, match="--duration"):
            runner(args)
    assert gate == [] and rig.sent == []


def test_a_real_gate_lets_a_run_through(rig):
    """End to end with the real gate on real rows, not a stub."""
    _gate_db(rig)
    assert rig.weekly.run(_mc_args(only_list=_listed([TAGGED]))) == 0
    assert [m["email"] for m in rig.sent] == [TAGGED]


# ── one invitation per person per date, across both modes ─────────────────

WEEKLY_SAME_DAY = "weekly-live-community-2026-12-29"


def _ledger_row(rig, campaign, email, status):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status) "
               "VALUES (?,?,?)", (campaign, email, status))
    cx.commit()
    cx.close()


@pytest.mark.parametrize("status", ["sent", "sending", "unknown", "queued"])
def test_masterclass_send_refuses_after_the_weekly_send_for_that_date(monkeypatch, rig, status):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    _ledger_row(rig, WEEKLY_SAME_DAY, "someone@example.com", status)
    with pytest.raises(RuntimeError, match=WEEKLY_SAME_DAY):
        rig.weekly.run(_mc_args(only_list=_listed()))
    assert rig.sent == []


def test_weekly_send_refuses_after_the_masterclass_send_for_that_date(rig):
    _ledger_row(rig, CAMPAIGN, "someone@example.com", "sent")
    with pytest.raises(RuntimeError, match=CAMPAIGN):
        rig.weekly.run(_args(date="2026-12-29", only_list=_listed()))
    assert rig.sent == []


def test_a_retryable_row_in_the_other_mode_does_not_block(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    _ledger_row(rig, WEEKLY_SAME_DAY, "someone@example.com", "failed")
    assert rig.weekly.run(_mc_args(only_list=_listed([TAGGED]))) == 0
    assert [m["email"] for m in rig.sent] == [TAGGED]


def test_another_date_does_not_block(monkeypatch, rig):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    _ledger_row(rig, "weekly-live-community-2026-12-30", "someone@example.com", "sent")
    assert rig.weekly.run(_mc_args(only_list=_listed([TAGGED]))) == 0


def test_a_dry_run_reports_the_conflict_and_sends_nothing(monkeypatch, rig, capsys):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    _ledger_row(rig, WEEKLY_SAME_DAY, "someone@example.com", "sent")
    assert rig.weekly.run(_mc_args(send=False, dry_run=True, only_list=_listed())) == 0
    lines = [json.loads(l) for l in capsys.readouterr().out.strip().splitlines()]
    assert lines[0]["status"] == "DRY_RUN_CROSS_MODE_CONFLICT"
    assert lines[0]["other_campaign_held"] == 1
    assert rig.sent == []


def test_a_concurrent_claim_by_the_other_mode_holds_that_person(monkeypatch, rig):
    """Both runs passed the start check. While this one is sending, the weekly run claims
    E4L for the same date. E4L must not get a second invitation."""
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    real_send = rig.weekly._ses_send_one

    def send_and_race(email, subject, text, html):
        if len(rig.sent) == 0:
            cx = sqlite3.connect(rig.path)
            assert rig.weekly._claim_day(cx, "2026-12-29", WEEKLY_SAME_DAY, E4L)
            cx.close()
        return real_send(email, subject, text, html)
    monkeypatch.setattr(rig.weekly, "_ses_send_one", send_and_race)
    code = rig.weekly.run(_mc_args(only_list=_listed()))
    assert code == 2, "a held person ends the run needs_attention"
    assert E4L not in [m["email"] for m in rig.sent]
    assert sorted(m["email"] for m in rig.sent) == sorted(set(MAILABLE) - {E4L})
    assert E4L not in _rows(rig.path, CAMPAIGN)


def test_the_day_claim_is_first_wins_and_idempotent(rig):
    cx = sqlite3.connect(rig.path)
    rig.weekly._init_run_tables(cx)
    assert rig.weekly._claim_day(cx, "2026-12-29", CAMPAIGN, TAGGED) is True
    assert rig.weekly._claim_day(cx, "2026-12-29", CAMPAIGN, TAGGED) is True
    assert rig.weekly._claim_day(cx, "2026-12-29", WEEKLY_SAME_DAY, TAGGED) is False
    assert rig.weekly._claim_day(cx, "2026-12-30", WEEKLY_SAME_DAY, TAGGED) is True
    cx.close()


def test_a_default_send_takes_the_day_claims(rig):
    rig.weekly.run(_args(only_list=_listed([TAGGED])))
    cx = sqlite3.connect(rig.path)
    rows = cx.execute("SELECT target_date,email,campaign_id FROM "
                      "weekly_live_invitation_day_claims").fetchall()
    cx.close()
    assert rows == [("2026-12-16", TAGGED, "weekly-live-community-2026-12-16")]


def test_a_test_send_takes_no_day_claim(rig, monkeypatch):
    monkeypatch.setattr(rig.weekly, "_masterclass_gate", OK_GATE)
    rig.weekly.run_test(_mc_args(test_to=TAGGED))
    cx = sqlite3.connect(rig.path)
    n = cx.execute("SELECT COUNT(*) FROM weekly_live_invitation_day_claims").fetchone()[0]
    cx.close()
    assert n == 0, "a test to Glen must not use up his place in the real send"


# ── --occurrence-start: the Zoom occurrence's own date ────────────────────
# 2026-12-29 14:00 HST is 2026-12-30 00:00 UTC, epoch ms 1798588800000
# (computed with zoneinfo, not by hand).
OCC_1229 = "1798588800000"


def test_the_occurrence_id_decodes_to_its_start(rig):
    from datetime import datetime, timezone
    assert rig.weekly._occurrence_start(OCC_1229) == datetime(2026, 12, 30, tzinfo=timezone.utc)
    assert rig.weekly._occurrence_start("occ-1229") is None
    assert rig.weekly._occurrence_start("1798588800") is None      # seconds, not ms


def test_occurrence_start_passes_on_the_right_occurrence(rig):
    _gate_db(rig, occurrence=OCC_1229)
    gate = rig.weekly._masterclass_gate(DAY, 120, True)
    assert gate["ok"], gate


@pytest.mark.parametrize("occurrence,why", [
    ("1799193600000", "2027-01-05T14:00:00-10:00"),   # next Tuesday's occurrence
    ("1798675200000", "2026-12-30T14:00:00-10:00"),   # the Wednesday class
    ("1798592400000", "2026-12-29T15:00:00-10:00"),   # right day, an hour late
])
def test_occurrence_start_refuses_another_occurrence(rig, occurrence, why):
    _gate_db(rig, occurrence=occurrence)
    gate = rig.weekly._masterclass_gate(DAY, 120, True)
    assert gate["issues"] == [f"MasterClass Zoom occurrence starts at {why}, "
                              "expected 2026-12-29T14:00:00-10:00"]


def test_occurrence_start_refuses_an_id_it_cannot_read(rig):
    _gate_db(rig, occurrence="occ-1229")
    gate = rig.weekly._masterclass_gate(DAY, 120, True)
    assert gate["issues"] == ["MasterClass occurrence id is not a Zoom start timestamp, "
                              "so its date cannot be checked"]


def test_without_the_flag_the_occurrence_date_is_not_checked(rig):
    _gate_db(rig, occurrence="1799193600000")
    assert rig.weekly._masterclass_gate(DAY, 120)["ok"]


def test_the_flag_reaches_the_gate_from_a_run(rig):
    _gate_db(rig, occurrence="1799193600000")
    with pytest.raises(RuntimeError, match="Zoom occurrence starts at 2027-01-05"):
        rig.weekly.run(_mc_args(only_list=_listed([TAGGED]), occurrence_start=True))
    assert rig.sent == []
