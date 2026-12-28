"""scripts/check_masterclass_date.py: read-only, and counts only for registrations.

Fake rows in a real SQLite file. The weekly job's own audience builder and suppression
rule run; only the two rosters that need Postgres or Supabase are stood in for, as in
test_weekly_live_ses.py.
"""
import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pytest

if not os.environ.get("PINECONE_API_KEY"):
    pytest.skip("needs doppler env for import app", allow_module_level=True)

from dashboard import db as _db
from dashboard import email_suppression as es
from scripts import live_invitation_allowlist as allowlist
from tests.test_weekly_live_ses import (
    BOARD_ONLY, BOUNCED, E4L, EVERYONE, FREE_HUB_OPTOUT, KEY, OPTED_OUT, PAID_HUB_OPTOUT,
    TAGGED, _seed)

STRANGER = "stranger.registrant@example.com"      # registered, in no audience
NAMES = ("Pat", "Lee", "Kai", "Ann", "Bo", "Oli", "Bea", "Stranger Person")


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def checker(monkeypatch, tmp_path):
    from scripts import check_masterclass_date as chk
    from scripts import weekly_live_invitation as weekly
    import app as appmod
    from dashboard import masterclass as _mc, live_event_series as _les
    path = str(tmp_path / "chat_log.db")
    _seed(path)
    monkeypatch.setattr(appmod, "LOG_DB", path)
    monkeypatch.setenv("CONSOLE_SECRET", KEY)
    appmod._init_calendar_table()
    with sqlite3.connect(path) as cx:
        _mc.init_masterclass_tables(cx)
        cx.execute("INSERT INTO masterclass_events (id,topic,start_ts,zoom_meeting_id,"
                   "zoom_occurrence_id,registration_required,zoom_join_url) VALUES "
                   "(41,'Free Wellness Whispering MasterClass','2026-12-29T14:00:00',"
                   "'22222222222','occ-1229',1,'https://zoom.test/s/HOST-START')")
        _les.upsert_series(cx, "free-masterclass", "Free Wellness Whispering MasterClass",
                           "22222222222", "")
        _les.upsert_series(cx, "group-coaching", "Group Coaching", "11111111111", "")
        # (summary, google_cal_id, google_event_id, zoom_meeting_id, location)
        for summary, cal, gid, meeting, loc in (
                ("Call with Stranger Person", "glen", "ev-1", "", "Zoom"),
                # A private appointment that a title match would have admitted.
                ("MasterClass follow-up with Stranger Person", "glen", "ev-2",
                 "55555555555", "Stranger Person's house"),
                ("Group Coaching with Stranger Person", "glen", "ev-3", "", "Zoom"),
                ("Group Coaching", "community", "ev-4", "11111111111", "Zoom"),
                ("MasterClass: Wellness Whispering", "delegated", "masterclass-41", "", "Zoom")):
            cx.execute("INSERT INTO calendar_events (pushed_at,google_event_id,calendar_name,"
                       'summary,start,"end",status,google_cal_id,zoom_meeting_id,location,'
                       "zoom_occurrence_id) VALUES "
                       "('x',?,'c',?,'2026-12-29T15:00:00','2026-12-29T16:00:00','visible',"
                       "?,?,?,'occ')", (gid, summary, cal, meeting, loc))
        for email, name in ((TAGGED, "Pat Example"), (E4L, "Lee Example"),
                            (BOUNCED, "Bo Example"), (FREE_HUB_OPTOUT, "Ann Example"),
                            (STRANGER, "Stranger Person")):
            cx.execute("INSERT INTO masterclass_registrations (event_id,email,name) "
                       "VALUES (41,?,?)", (email, name))
        cx.execute("INSERT INTO masterclass_registrations (event_id,email,name) "
                   "VALUES (99,?,'Other Event')", (BOARD_ONLY,))
        cx.commit()
    monkeypatch.setattr(weekly, "_authoritative_access_sets",
                        lambda: ({PAID_HUB_OPTOUT, OPTED_OUT}, set()))
    monkeypatch.setattr(weekly, "_board_emails", lambda: {BOARD_ONLY})
    # main() swaps dashboard.db.connect for the read-only one; put it back afterwards.
    monkeypatch.setattr(_db, "connect", _db.connect)
    for name in ("SKIPPED", "REFUSED_MIGRATIONS", "SKIPPED_AT_IMPORT"):
        monkeypatch.setattr(chk, name, [])
    return chk, path


def _run(chk, capsys, *argv):
    assert chk.main(list(argv)) == 0
    return capsys.readouterr().out


def test_registration_counts_name_no_one(checker, capsys):
    chk, path = checker
    argument, _ = allowlist.encode(EVERYONE + [STRANGER], KEY)
    out = _run(chk, capsys, "--event-id", "41", "--only-list", argument)
    assert "@" not in out
    for name in NAMES:
        assert name not in out
    for email in EVERYONE + [STRANGER]:
        assert email not in out and email.split("@")[0] not in out
    report = json.loads(out)["registrations"]
    assert report["registration_rows"] == 5
    assert report["registered_addresses"] == 5
    assert report["would_send_total"] == 4          # MAILABLE in the SES tests
    assert report["registered_in_would_send"] == 2  # TAGGED, E4L
    assert report["registered_not_in_would_send"] == 3
    assert report["would_send_after_ledger"] == 4
    assert report["registered_in_would_send_after_ledger"] == 2


def test_the_ledger_is_subtracted_from_would_send(checker, capsys):
    """TAGGED already sent in the MasterClass campaign, E4L claimed by the weekly one for
    the same date, BOARD_ONLY held by a day claim. A failed row holds nobody."""
    chk, path = checker
    from scripts import weekly_live_invitation as weekly
    with sqlite3.connect(path) as cx:
        weekly._init_run_tables(cx)
        for campaign, email, status in (
                ("weekly-live-masterclass-2026-12-29", TAGGED, "sent"),
                ("weekly-live-community-2026-12-29", E4L, "sending"),
                ("weekly-live-community-2026-12-29", PAID_HUB_OPTOUT, "failed"),
                ("weekly-live-community-2026-12-30", PAID_HUB_OPTOUT, "sent")):
            cx.execute("INSERT INTO weekly_live_invitation_recipients "
                       "(campaign_id,email,status) VALUES (?,?,?)", (campaign, email, status))
        cx.execute("INSERT INTO weekly_live_invitation_day_claims "
                   "(target_date,email,campaign_id) VALUES "
                   "('2026-12-29',?,'weekly-live-community-2026-12-29')", (BOARD_ONLY,))
        cx.commit()
    argument, _ = allowlist.encode(EVERYONE + [STRANGER], KEY)
    out = _run(chk, capsys, "--event-id", "41", "--only-list", argument)
    assert "@" not in out
    report = json.loads(out)["registrations"]
    assert report["event_date"] == "2026-12-29"
    assert report["would_send_total"] == 4
    assert report["would_send_after_ledger"] == 1          # PAID_HUB_OPTOUT only
    assert report["already_held_masterclass_campaign"] == 1
    assert report["already_held_weekly_campaign"] == 1
    assert report["already_held_day_claim"] == 1
    assert report["registered_in_would_send"] == 2
    assert report["registered_in_would_send_after_ledger"] == 0


def test_the_allowlist_narrows_the_would_send_set(checker, capsys):
    chk, _ = checker
    argument, _ = allowlist.encode([TAGGED], KEY)
    report = json.loads(_run(chk, capsys, "--event-id", "41", "--only-list", argument))
    assert report["registrations"]["would_send_total"] == 1
    assert report["registrations"]["registered_in_would_send"] == 1


def test_the_date_report_prints_no_free_text(checker, capsys):
    chk, _ = checker
    out = _run(chk, capsys, "--date", "2026-12-29")
    report = json.loads(out)
    master = report["masterclass_events"]
    assert [r["id"] for r in master] == [41]
    assert master[0]["has_occurrence_id"] is True
    assert master[0]["meeting_is_free_masterclass_series"] is True
    for row in master + report["calendar_events"]:
        assert not {"topic", "summary", "location", "description"} & set(row)
    for text in ("HOST-START", "Stranger", "follow-up", "house", "Wellness", "occ-1229",
                 "22222222222", "11111111111"):
        assert text not in out


def test_only_community_series_calendar_rows_are_listed(checker, capsys):
    """"MasterClass follow-up with <client>" and "Group Coaching with <client>" are Glen's
    own appointments: a title match admitted them. Only the series row and the delegated
    masterclass-<id> row are community sessions."""
    chk, _ = checker
    report = json.loads(_run(chk, capsys, "--date", "2026-12-29"))
    kinds = [r["kind"] for r in report["calendar_events"]]
    assert kinds == ["group-coaching", "delegated-masterclass"]
    assert report["counts"] == {"masterclass_events": 1, "calendar_events": 2,
                                "calendar_visible": 2}


def test_nothing_is_written(checker, capsys):
    chk, path = checker
    before = _digest(path)
    argument, _ = allowlist.encode(EVERYONE, KEY)
    _run(chk, capsys, "--date", "2026-12-29", "--event-id", "41", "--only-list", argument)
    assert _digest(path) == before


def test_after_install_a_write_is_refused(checker):
    chk, path = checker
    chk.install_read_only()
    import app as appmod
    with _db.connect(appmod.LOG_DB) as cx:
        with pytest.raises(chk.ReadOnlyViolation):
            cx.execute("DELETE FROM masterclass_registrations")
        with pytest.raises(chk.ReadOnlyViolation):
            cx.execute("WITH x AS (DELETE FROM people RETURNING 1) SELECT * FROM x")
        with pytest.raises(chk.ReadOnlyViolation):
            cx.executescript("DELETE FROM people;")
        with pytest.raises(sqlite3.OperationalError):
            cx.execute("ALTER TABLE people ADD COLUMN x TEXT")
        assert cx.execute("SELECT COUNT(*) FROM masterclass_registrations").fetchone()[0] == 6
    with sqlite3.connect(path) as cx:
        assert cx.execute("SELECT COUNT(*) FROM masterclass_registrations").fetchone()[0] == 6


def test_the_database_itself_is_opened_read_only(checker):
    """Below the statement guard, SQLite is opened with mode=ro."""
    chk, path = checker
    chk.install_read_only()
    cx = chk._read_only_connect(path)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        cx._cx.execute("DELETE FROM people")


@pytest.mark.parametrize("sql,kind", [
    ("SELECT 1", "read"), ("  with a as (select 1) select * from a", "read"),
    ("PRAGMA table_info(people)", "read"), ("PRAGMA journal_mode=WAL", "refuse"),
    ("CREATE TABLE IF NOT EXISTS t (x)", "skip"), ("CREATE TABLE t (x)", "refuse"),
    ("INSERT INTO t VALUES (1)", "refuse"), ("UPDATE t SET x=1", "refuse"),
    ("DROP TABLE t", "refuse"), ("ALTER TABLE t ADD COLUMN y TEXT", "refuse"),
])
def test_statement_kinds(sql, kind):
    from scripts import check_masterclass_date as chk
    assert chk.statement_kind(sql) == kind
