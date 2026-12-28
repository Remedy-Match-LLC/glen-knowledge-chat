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
    from dashboard import masterclass as _mc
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
        for summary, cal in (("Call with Stranger Person", "glen"),
                             ("Group Coaching", "community")):
            cx.execute("INSERT INTO calendar_events (pushed_at,google_event_id,calendar_name,"
                       'summary,start,"end",status,google_cal_id) VALUES '
                       "('x',?,'c',?,'2026-12-29T15:00:00','2026-12-29T16:00:00','visible',?)",
                       ("ev-" + cal, summary, cal))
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


def test_the_allowlist_narrows_the_would_send_set(checker, capsys):
    chk, _ = checker
    argument, _ = allowlist.encode([TAGGED], KEY)
    report = json.loads(_run(chk, capsys, "--event-id", "41", "--only-list", argument))
    assert report["registrations"]["would_send_total"] == 1
    assert report["registrations"]["registered_in_would_send"] == 1


def test_the_date_report_shows_the_rows_but_no_host_link_or_private_title(checker, capsys):
    chk, _ = checker
    out = _run(chk, capsys, "--date", "2026-12-29")
    report = json.loads(out)
    assert [r["id"] for r in report["masterclass_events"]] == [41]
    assert report["masterclass_events"][0]["zoom_occurrence_id"] == "occ-1229"
    assert [r["summary"] for r in report["calendar_events"]] == ["Group Coaching"]
    assert "HOST-START" not in out and "Stranger" not in out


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
