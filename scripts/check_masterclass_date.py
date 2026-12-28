#!/usr/bin/env python3
"""Read-only check of the live sessions published for one HST date.

    python scripts/check_masterclass_date.py --date 2026-12-29
    python scripts/check_masterclass_date.py --event-id 123 --only-list <fingerprints>

--date prints the masterclass_events and calendar_events rows whose start falls on that
date. --event-id counts that event's masterclass_registrations, and how many of those
addresses the weekly live invitation would send to: the job's own SES audience builder,
the same --only-list fingerprints, and the job's own suppression rule. It prints counts
only, never an address or a name.

Nothing here writes. Every database connection the process opens, including the ones
`import app` and the job's resolver open, goes through ReadOnlyConnection. It runs
SELECT, WITH and read-only PRAGMA, skips CREATE ... IF NOT EXISTS without running it (the
tables exist in production; the app creates them at import), and refuses anything else.
SQLite is also opened read-only (mode=ro). A Postgres session is also set read only.
Card 1603, 2026-12-28.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["NO_BACKGROUND_SCHEDULER"] = "1"

from dashboard import db as _db


class ReadOnlyViolation(RuntimeError):
    pass


class RefusedMigration(sqlite3.OperationalError):
    """An additive ALTER TABLE ... ADD COLUMN, refused. app.py runs some unconditionally at
    import and treats OperationalError as "the column already exists", which in production
    it does. Raising one here lets the import finish with nothing written."""


SKIPPED, REFUSED_MIGRATIONS, SKIPPED_AT_IMPORT = [], [], []
# True while `import app` runs. app.py seeds and migrates tables at import (CREATE, ALTER,
# INSERT OR IGNORE). In this window no such statement is run either: each is skipped and
# counted. After the import, anything but a read raises.
IMPORTING = [False]


_ALLOWED = re.compile(r"^\s*(SELECT|WITH)\b", re.I)
_PRAGMA = re.compile(r"^\s*PRAGMA\b", re.I)
_CREATE_IF_NOT_EXISTS = re.compile(
    r"^\s*CREATE\s+(UNIQUE\s+)?(TABLE|INDEX|SCHEMA)\s+IF\s+NOT\s+EXISTS\b", re.I)
_WRITE_IN_WITH = re.compile(r"\b(INSERT|UPDATE|DELETE|MERGE)\b", re.I)
_ADD_COLUMN = re.compile(r"^\s*ALTER\s+TABLE\s+\S+\s+ADD\s+COLUMN\b", re.I)


def _refuse(sql):
    if IMPORTING[0]:
        SKIPPED_AT_IMPORT.append(1)
        return _EmptyCursor()
    if _ADD_COLUMN.match(str(sql or "")):
        REFUSED_MIGRATIONS.append(1)
        raise RefusedMigration("refused ALTER TABLE ADD COLUMN (read-only check)")
    raise ReadOnlyViolation("refused a non-SELECT statement: "
                            + (str(sql).strip().split(None, 1) or [""])[0][:20])


def statement_kind(sql):
    """'read', 'skip' (CREATE IF NOT EXISTS: not run) or 'refuse'."""
    text = str(sql or "")
    if _ALLOWED.match(text):
        # A data-modifying CTE starts with WITH too.
        if text.lstrip()[:4].upper() == "WITH" and _WRITE_IN_WITH.search(text):
            return "refuse"
        return "read"
    if _PRAGMA.match(text) and "=" not in text:
        return "read"
    if _CREATE_IF_NOT_EXISTS.match(text):
        return "skip"
    return "refuse"


class _EmptyCursor:
    rowcount = 0
    description = None
    lastrowid = None

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def __iter__(self):
        return iter(())


class _ReadOnlyCursor:
    def __init__(self, cur):
        object.__setattr__(self, "_cur", cur)

    def execute(self, sql, params=()):
        kind = statement_kind(sql)
        if kind == "skip":
            SKIPPED.append(1)
            return _EmptyCursor()
        if kind == "refuse":
            return _refuse(sql)
        self._cur.execute(sql, params)
        return self

    def executemany(self, *a, **k):
        return _refuse("EXECUTEMANY")

    def executescript(self, *a, **k):
        return _refuse("EXECUTESCRIPT")

    def __getattr__(self, name):
        return getattr(self._cur, name)

    def __iter__(self):
        return iter(self._cur)


class ReadOnlyConnection:
    """Wraps one sqlite3 or Postgres connection from dashboard.db.connect."""

    def __init__(self, cx):
        object.__setattr__(self, "_cx", cx)

    def execute(self, sql, params=()):
        kind = statement_kind(sql)
        if kind == "skip":
            SKIPPED.append(1)
            return _EmptyCursor()
        if kind == "refuse":
            return _refuse(sql)
        return self._cx.execute(sql, params)

    def cursor(self):
        return _ReadOnlyCursor(self._cx.cursor())

    def executemany(self, *a, **k):
        return _refuse("EXECUTEMANY")

    def executescript(self, *a, **k):
        return _refuse("EXECUTESCRIPT")

    def commit(self):
        return None            # nothing was written, so there is nothing to commit

    def __enter__(self):
        self._cx.__enter__()
        return self

    def __exit__(self, *exc):
        return self._cx.__exit__(*exc)

    def __getattr__(self, name):
        return getattr(self._cx, name)

    def __setattr__(self, name, value):
        setattr(self._cx, name, value)   # row_factory


_original_connect = _db.connect


def _read_only_connect(db_path, *, timeout=5.0):
    if _db.backend() == "sqlite":
        uri = Path(db_path).resolve().as_uri() + "?mode=ro"
        return ReadOnlyConnection(sqlite3.connect(uri, uri=True, timeout=timeout))
    cx = _original_connect(db_path, timeout=timeout)
    raw = getattr(cx, "_conn", None)
    if raw is not None:
        with raw.cursor() as c:
            c.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        raw.commit()
    return ReadOnlyConnection(cx)


def install_read_only():
    """Every later dashboard.db.connect is read-only. Call before importing app."""
    _db.connect = _read_only_connect


def _rows(cx, sql, params):
    cur = cx.execute(sql, params)
    cols = [d[0] for d in cur.description or ()]
    return [dict(zip(cols, tuple(row))) for row in cur.fetchall()]


# Explicit columns: masterclass_events.zoom_join_url can be a host link, so it is left out.
_MASTER_SQL = ("SELECT id,topic,start_ts,duration_min,price_cents,zoom_meeting_id,"
               "zoom_occurrence_id,registration_required,created_at FROM masterclass_events "
               "WHERE start_ts LIKE ? ORDER BY id")
_CALENDAR_SQL = ('SELECT id,summary,start,"end",status,location,calendar_name,zoom_meeting_id,'
                 "zoom_occurrence_id,zoom_registration_required FROM calendar_events "
                 "WHERE start LIKE ? AND (google_cal_id='community' "
                 "OR lower(summary) LIKE '%group coaching%' OR lower(summary) LIKE '%masterclass%') "
                 "ORDER BY id")
# Only the community sessions: the same table holds Glen's own appointments, whose
# titles can name a client.


def date_report(appmod, day):
    with _db.connect(appmod.LOG_DB) as cx:
        return {"date": day,
                "masterclass_events": _rows(cx, _MASTER_SQL, (day + "%",)),
                "calendar_events": _rows(cx, _CALENDAR_SQL, (day + "%",))}


def registration_report(weekly, event_id, only_list):
    """Counts only. The would-send set is the SES path's: the job's audience builder,
    narrowed by the fingerprints, less anyone the job's suppression rule drops."""
    from scripts import live_invitation_allowlist as allowlist
    appmod = weekly.appmod
    with _db.connect(appmod.LOG_DB) as cx:
        rows = cx.execute("SELECT email FROM masterclass_registrations WHERE event_id=?",
                          (event_id,)).fetchall()
    registered = {weekly._email(row[0]) for row in rows}
    registered.discard("")
    audience, _tags, paid, certification = weekly._build_audience_local()
    fingerprints = allowlist.decode(only_list) if only_list else None
    if fingerprints is not None:
        audience = {e: c for e, c in audience.items() if allowlist.allows(fingerprints, e)}
    waived = paid | certification
    with _db.connect(appmod.LOG_DB) as cx:
        would_send = {e for e in audience if not weekly._suppressed_for_invitation(cx, e, waived)}
    return {"event_id": event_id,
            "registration_rows": len(rows),
            "registered_addresses": len(registered),
            "allowlist_applied": fingerprints is not None,
            "allowlist_size": len(fingerprints) if fingerprints is not None else None,
            "would_send_total": len(would_send),
            "registered_in_would_send": len(registered & would_send),
            "registered_not_in_would_send": len(registered - would_send)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--date", help="HST date, YYYY-MM-DD")
    parser.add_argument("--event-id", dest="event_id", type=int, default=None)
    parser.add_argument("--only-list", dest="only_list", default=None,
                        help="fingerprints from live_invitation_allowlist.py")
    args = parser.parse_args(argv)
    if not args.date and args.event_id is None:
        parser.error("give --date, --event-id, or both")
    install_read_only()
    IMPORTING[0] = True
    try:
        from scripts import weekly_live_invitation as weekly
    finally:
        IMPORTING[0] = False
    out = {}
    if args.date:
        out.update(date_report(weekly.appmod, args.date))
    if args.event_id is not None:
        out["registrations"] = registration_report(weekly, args.event_id, args.only_list)
    out["read_only"] = {"create_if_not_exists_skipped": len(SKIPPED),
                        "add_column_refused": len(REFUSED_MIGRATIONS),
                        "app_import_writes_skipped": len(SKIPPED_AT_IMPORT)}
    print(json.dumps(out, indent=2, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
