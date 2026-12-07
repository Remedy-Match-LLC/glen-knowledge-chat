"""ensure_table must run no DDL on a ready Postgres schema, and must never leave a
transaction aborted behind a swallowed error (2026-12-07: payments reads 500'd with
InFailedSqlTransaction after the ADD COLUMN timed out on a table lock)."""
import sqlite3

from dashboard import order_payments as op


class _FakePg:
    backend = "postgres"

    def __init__(self, column=True, index=True, alter_fails=False):
        self.column, self.index, self.alter_fails = column, index, alter_fails
        self.sql, self.rolled_back = [], False

    def execute(self, sql, params=()):
        self.sql.append(" ".join(sql.split()))
        s = sql.lower()
        if "information_schema.columns" in s:
            return _Cur([(1,)] if self.column else [])
        if "pg_indexes" in s:
            return _Cur([(1,)] if self.index else [])
        if s.strip().startswith("alter") and self.alter_fails:
            raise RuntimeError("canceling statement due to lock timeout")
        return _Cur([])

    def rollback(self):
        self.rolled_back = True


class _Cur:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


def _ddl(cx):
    return [q for q in cx.sql if q.lower().startswith(("create", "alter"))]


def test_ready_postgres_schema_runs_no_ddl():
    cx = _FakePg()
    op.ensure_table(cx)
    assert _ddl(cx) == []


def test_missing_index_still_creates_but_skips_present_column():
    cx = _FakePg(index=False)
    op.ensure_table(cx)
    ddl = _ddl(cx)
    assert any(q.lower().startswith("create index") for q in ddl)
    assert not any(q.lower().startswith("alter") for q in ddl)


def test_failed_alter_rolls_back_only_to_its_savepoint():
    cx = _FakePg(column=False, alter_fails=True)
    op.ensure_table(cx)                       # best effort, as before: no raise
    assert not cx.rolled_back                 # the caller's transaction is untouched
    q = [x.lower() for x in cx.sql]
    i = q.index("savepoint op_ensure_payer_email")
    assert q[i + 1].startswith("alter")
    assert q[i + 2] == "rollback to savepoint op_ensure_payer_email"


def test_successful_alter_releases_its_savepoint():
    cx = _FakePg(column=False)
    op.ensure_table(cx)
    assert "release savepoint op_ensure_payer_email" in [x.lower() for x in cx.sql]


def test_sqlite_still_creates_table_and_column():
    cx = sqlite3.connect(":memory:")
    op.ensure_table(cx)
    op.ensure_table(cx)   # idempotent
    cols = [r[1] for r in cx.execute("PRAGMA table_info(order_payments)")]
    assert "payer_email" in cols
