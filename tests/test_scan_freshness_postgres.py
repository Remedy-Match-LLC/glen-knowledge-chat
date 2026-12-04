"""The upsert ran on SQLite in tests and on Postgres in prod, where two-argument MAX
does not exist. Every push returned 500 for weeks (found 3 Dec 2026).

Runs when BIOFIELD_PG_TEST_DSN names a throwaway database; skipped otherwise (CI)."""
import os

import pytest

DSN = os.environ.get("BIOFIELD_PG_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="BIOFIELD_PG_TEST_DSN not set")


def test_the_upsert_keeps_the_newest_date_on_postgres(monkeypatch):
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", DSN)
    from dashboard import db, scan_freshness as sf
    with db.connect("unused") as cx:
        cx.execute("DROP TABLE IF EXISTS scan_freshness")
        cx.commit()
        sf.init_table(cx)
        sf.upsert(cx, [{"email": "a@x.com", "last_scan_date": "2026-11-01"}])
        sf.upsert(cx, [{"email": "a@x.com", "last_scan_date": "2026-12-01"}])
        sf.upsert(cx, [{"email": "a@x.com", "last_scan_date": "2026-10-01"}])
        assert sf.latest_scan_date(cx, "a@x.com") == "2026-12-01"
        assert sf.new_scanners(cx, [{"email": "a@x.com", "last_scan_date": "2026-12-01"}]) == []
        assert sf.new_scanners(cx, [{"email": "a@x.com", "last_scan_date": "2026-12-02"}]) == ["a@x.com"]
        cx.execute("DROP TABLE scan_freshness")
        cx.commit()
