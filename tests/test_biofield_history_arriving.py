"""Card #1151 (Glen, 2026-12-14): an intake under a minute old whose client has no
conditions yet says the history may still be arriving, not an empty summary."""
import datetime as dt
import sqlite3

import biofield_local_app as b
from dashboard.biofield_report_html import render_clinical_checklist

NOW = dt.datetime(2026, 12, 14, 19, 41, 0, tzinfo=dt.timezone.utc)


def _cx(created="2026-12-14T19:40:57Z"):
    cx = sqlite3.connect(":memory:")
    cx.execute("CREATE TABLE biofield_auth_tests (id INTEGER PRIMARY KEY, created_at TEXT)")
    cx.execute("INSERT INTO biofield_auth_tests VALUES (78, ?)", (created,))
    return cx


def test_new_intake_with_no_conditions_is_arriving():
    assert b._history_may_be_arriving(_cx(), "a78", {"email": "x"}, now=NOW) is True


def test_a_minute_later_is_not():
    later = NOW + dt.timedelta(seconds=60)
    assert b._history_may_be_arriving(_cx(), "a78", {}, now=later) is False


def test_conditions_present_is_not():
    assert b._history_may_be_arriving(_cx(), "a78", {"conditions": ["PCOS"]}, now=NOW) is False


def test_unknown_test_or_non_authored_id_is_not():
    assert b._history_may_be_arriving(_cx(), "a99", {}, now=NOW) is False
    assert b._history_may_be_arriving(_cx(), "78", {}, now=NOW) is False


def test_render_shows_the_arriving_line_only_when_flagged():
    on = render_clinical_checklist([], history_arriving=True)
    off = render_clinical_checklist([])
    assert "may still be arriving" in on
    assert "may still be arriving" not in off
    failed = render_clinical_checklist([], profile_unavailable=True, history_arriving=True)
    assert "did not load" in failed and "may still be arriving" not in failed
