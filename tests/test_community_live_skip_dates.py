"""COMMUNITY_LIVE_SKIP_DATES: HST dates the Wednesday bootstrap must not publish.

Glen, card 1603, 2026-12-28: no Wednesday sessions on 30 December, so Monday's publish
must not put them back. Unset or empty skips nothing. A skip stops a publish only: it
never moves, hides or deletes a row already published.
"""
import os
import sqlite3

import pytest

if not os.environ.get("PINECONE_API_KEY"):
    pytest.skip("needs doppler env for import app", allow_module_level=True)

import app as appmod
from tests.test_wednesday_live_class_times import (  # noqa: F401  (fixture)
    _FakeZoom, published_at_old_times)

ENV = "COMMUNITY_LIVE_SKIP_DATES"


def _post():
    return appmod.app.test_client().post("/api/console/community-live/bootstrap",
                                         headers={"X-Console-Key": "secret"})


def _published(path):
    with sqlite3.connect(path) as cx:
        master = sorted(r[0][:10] for r in cx.execute(
            "SELECT start_ts FROM masterclass_events "
            "WHERE lower(topic) LIKE '%wellness whispering%'"))
        group = sorted(r[0][:10] for r in cx.execute(
            "SELECT start FROM calendar_events WHERE status='visible' "
            "AND lower(summary) LIKE '%group coaching%'"))
    return master, group


def test_the_list_parses_and_defaults_to_empty(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert appmod._community_live_skip_dates() == set()
    monkeypatch.setenv(ENV, "  ")
    assert appmod._community_live_skip_dates() == set()
    monkeypatch.setenv(ENV, "2026-12-30, 2027-01-06")
    assert {d.isoformat() for d in appmod._community_live_skip_dates()} == {
        "2026-12-30", "2027-01-06"}


def test_empty_publishes_both_wednesdays(published_at_old_times, monkeypatch):
    path, _wed, _mc, master_starts, _g = published_at_old_times
    monkeypatch.setenv(ENV, "")
    r = _post()
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert "skipped_dates" not in body
    dates = [s.date().isoformat() for s in master_starts]
    assert _published(path) == (dates, dates)


def test_a_skipped_wednesday_is_not_published(published_at_old_times, monkeypatch):
    from dashboard import zoom as _zoom
    path, _wed, _mc, master_starts, group_starts = published_at_old_times
    skip = master_starts[1].date().isoformat()
    monkeypatch.setenv(ENV, skip)
    # Zoom has no occurrence on the skipped day (Glen deleted it). The publish must not
    # ask for it, or the whole publish fails.
    fake = _FakeZoom(master_starts[:1], group_starts[:1])
    monkeypatch.setattr(_zoom, "get_meeting", fake.get_meeting)
    r = _post()
    assert r.status_code == 200, r.get_data(as_text=True)
    body = r.get_json()
    assert body["skipped_dates"] == [skip]
    assert body["published_through_hst"].startswith(master_starts[0].date().isoformat())
    master, group = _published(path)
    assert skip not in master and skip not in group
    assert master == group == [master_starts[0].date().isoformat()]


def test_a_skip_leaves_an_already_published_row_alone(published_at_old_times, monkeypatch):
    """The fixture published this Wednesday at the old hours. Skipping it must leave the
    rows exactly as they were: hiding them is a separate, approved step."""
    path, wed, mc_id, master_starts, group_starts = published_at_old_times
    with sqlite3.connect(path) as cx:
        before = (cx.execute("SELECT start,status,zoom_occurrence_id FROM calendar_events "
                             "WHERE id=77").fetchone(),
                  cx.execute("SELECT start_ts,zoom_occurrence_id FROM masterclass_events "
                             "WHERE id=?", (mc_id,)).fetchone())
    monkeypatch.setenv(ENV, wed.date().isoformat())
    r = _post()
    assert r.status_code == 200, r.get_data(as_text=True)
    with sqlite3.connect(path) as cx:
        after = (cx.execute("SELECT start,status,zoom_occurrence_id FROM calendar_events "
                            "WHERE id=77").fetchone(),
                 cx.execute("SELECT start_ts,zoom_occurrence_id FROM masterclass_events "
                            "WHERE id=?", (mc_id,)).fetchone())
    assert after == before
    assert r.get_json()["masterclass_start_hst"].startswith(
        master_starts[1].date().isoformat())


def test_a_malformed_entry_refuses_before_zoom(published_at_old_times, monkeypatch):
    from dashboard import zoom as _zoom
    path, *_ = published_at_old_times
    calls = []
    monkeypatch.setattr(_zoom, "get_token", lambda *a, **k: calls.append("token") or "tok")
    monkeypatch.setenv(ENV, "2026-12-3O")       # letter O
    before = _published(path)
    r = _post()
    assert r.status_code == 400
    assert r.get_json()["error"] == "skip_dates_invalid"
    assert calls == [] and _published(path) == before
