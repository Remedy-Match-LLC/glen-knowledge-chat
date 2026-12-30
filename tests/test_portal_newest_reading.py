"""Card 1780 (Glen, 2026-12-30): "Current" means the member's NEWEST reading.

newest_scan_date is the latest scan_date across stored reports and reveals. It is
separate from current_scan_date (the persisted pointer, which can pin an older report
and never names a reveal) and from scan_date (the reading on screen). Synthetic data.
"""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

from dashboard import portal_biofield_reports as pbr

EMAIL = "newest-reading@example.invalid"


def test_newest_reading_date_spans_reports_and_reveals():
    assert pbr.newest_reading_date(["2026-06-30"], ["2026-12-28"]) == "2026-12-28"
    assert pbr.newest_reading_date(["2026-12-28", "2026-06-30"], []) == "2026-12-28"
    assert pbr.newest_reading_date([], ["2026-08-02", "2026-09-01"]) == "2026-09-01"
    assert pbr.newest_reading_date(["2026-09-01"], ["2026-08-02"]) == "2026-09-01"


def test_newest_reading_date_none_without_readings():
    assert pbr.newest_reading_date([], []) is None
    assert pbr.newest_reading_date(None, None) is None


def _app(monkeypatch, tmp_db):
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        app = importlib.import_module("app")
    except Exception as e:
        pytest.skip(f"app not importable: {e}")
    monkeypatch.setattr(app, "LOG_DB", str(tmp_db))
    app._init_workspace_schema()
    return app


def _seed_abby_shape(app, tmp_db):
    """An authored report on 30 Jun, pinned by the pointer, and a newer reveal-only
    reading on 28 Dec: the shape that showed "Current" on June."""
    from dashboard import biofield_reveals as br
    from dashboard import client_portal as cp
    with sqlite3.connect(str(tmp_db)) as cx:
        cp.init_client_portal_table(cx)
        pbr.init_table(cx)
        token, _ = cp.upsert_portal(cx, EMAIL, "N R", {"current_scan_date": "2026-06-30"})
        pbr.upsert_report(cx, EMAIL, "2026-06-30", "scan-june",
                          {"greeting": "June", "layers": []}, "confirmed")
        br.init_table(cx)
        br.upsert(cx, EMAIL, "2026-12-28", {"greeting": "December"},
                  [{"name": "Calm", "slug": "calm", "meaning": "m", "dosing": "1 daily"}], "e4l")
    return token


def test_payload_newest_is_the_newer_reveal(monkeypatch, tmp_db):
    monkeypatch.setenv("PORTAL_SCAN_HISTORY_ENABLED", "1")
    app = _app(monkeypatch, tmp_db)
    token = _seed_abby_shape(app, tmp_db)
    c = app.app.test_client()
    j = c.get(f"/api/portal/{token}").get_json()
    assert j["newest_scan_date"] == "2026-12-28"
    # Landing is unchanged by card 1780: the pinned June report is still the default.
    assert j["scan_date"] == "2026-06-30"
    assert j["current_scan_date"] == "2026-06-30"
    jd = c.get(f"/api/portal/{token}?scan_date=2026-12-28").get_json()
    assert jd["scan_date"] == "2026-12-28"
    assert jd["newest_scan_date"] == "2026-12-28"   # independent of the reading on screen


def test_payload_newest_does_not_follow_viewed_older(monkeypatch, tmp_db):
    monkeypatch.setenv("PORTAL_SCAN_HISTORY_ENABLED", "1")
    app = _app(monkeypatch, tmp_db)
    from dashboard import client_portal as cp
    with sqlite3.connect(str(tmp_db)) as cx:
        cp.init_client_portal_table(cx)
        pbr.init_table(cx)
        token, _ = cp.upsert_portal(cx, EMAIL, "N R", {})
        pbr.upsert_report(cx, EMAIL, "2026-07-02", "a", {"greeting": "old"}, "confirmed")
        pbr.upsert_report(cx, EMAIL, "2026-07-09", "b", {"greeting": "new"}, "confirmed")
    j = app.app.test_client().get(f"/api/portal/{token}?scan_date=2026-07-02").get_json()
    assert j["scan_date"] == "2026-07-02"
    assert j["newest_scan_date"] == "2026-07-09"


def test_flag_off_payload_has_no_newest_key(monkeypatch, tmp_db):
    monkeypatch.delenv("PORTAL_SCAN_HISTORY_ENABLED", raising=False)
    app = _app(monkeypatch, tmp_db)
    token = _seed_abby_shape(app, tmp_db)
    j = app.app.test_client().get(f"/api/portal/{token}").get_json()
    assert "newest_scan_date" not in j
