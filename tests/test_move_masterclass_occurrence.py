"""scripts/move_masterclass_occurrence.py against a fake Zoom and a temp SQLite DB.

No test reaches Zoom or sends mail: every Zoom call goes to FakeZoom below.
"""
import importlib.util
import os
import sqlite3
from datetime import date
from pathlib import Path

import pytest

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("PINECONE_API_KEY", "test-key")

ROOT = Path(__file__).parents[1]


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


mover = _load("move_masterclass_occurrence", "scripts/move_masterclass_occurrence.py")

MEETING = "22222222222"
OLD_OCC = "1767139200000"      # Wed 30 Dec 14:00 HST = 2026-12-31T00:00Z
NEW_OCC = "1767052800000"      # what the fake hands back after the move


class FakeZoom:
    """The dashboard.zoom calls the script makes, held in memory."""

    def __init__(self, *, move_works=True, new_id=NEW_OCC):
        self.move_works = move_works
        self.new_id = new_id
        self.patches = []
        self.deleted = []
        self.created = []
        self.registrants = [{"id": "r1", "email": "a@example.test",
                             "join_url": "https://zoom.test/w/1?tk=a"},
                            {"id": "r2", "email": "b@example.test",
                             "join_url": "https://zoom.test/w/1?tk=b"}]
        self.occurrences = [
            {"occurrence_id": OLD_OCC, "start_time": "2026-12-31T00:00:00Z",
             "duration": 60, "status": "available"},
            {"occurrence_id": "1767744000000", "start_time": "2027-01-07T00:00:00Z",
             "duration": 60, "status": "available"},
        ]

    def get_meeting(self, token, meeting_id):
        return {"meeting_id": str(meeting_id), "type": 8,
                "occurrences": [dict(o) for o in self.occurrences],
                "settings": {"approval_type": 0, "registration_type": 1}}

    def update_occurrence(self, token, meeting_id, occurrence_id, start_iso, duration_min):
        self.patches.append((str(meeting_id), str(occurrence_id), start_iso, duration_min))
        if self.move_works:
            for occ in self.occurrences:
                if occ["occurrence_id"] == str(occurrence_id):
                    occ.update(start_time=start_iso, duration=duration_min,
                               occurrence_id=self.new_id)
        return 204

    def list_registrants(self, token, meeting_id, occurrence_id=""):
        return [dict(r) for r in self.registrants]

    # probe-only calls
    def create_meeting(self, token, **kw):
        self.created.append(kw)
        self.occurrences = [{"occurrence_id": "1800000000000",
                             "start_time": "2027-01-07T20:00:00Z",
                             "duration": 60, "status": "available"}]
        self.registrants = []
        return {"meeting_id": "33333333333", "occurrences": self.occurrences}

    def add_meeting_registrant(self, token, *, meeting_id, email, first_name, last_name=""):
        self.registrants.append({"id": "probe-r", "email": email,
                                 "join_url": "https://zoom.test/w/3?tk=p"})
        return {"registrant_id": "probe-r", "join_url": "https://zoom.test/w/3?tk=p"}

    def delete_meeting(self, token, meeting_id):
        self.deleted.append(str(meeting_id))
        return 204


def _seed(path):
    cx = sqlite3.connect(str(path))
    from dashboard import masterclass, live_event_series
    masterclass.init_masterclass_tables(cx)
    live_event_series.init_tables(cx)
    cx.execute("""CREATE TABLE calendar_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, pushed_at TEXT, google_cal_id TEXT,
        google_event_id TEXT, calendar_name TEXT, summary TEXT, start TEXT,
        "end" TEXT, location TEXT, owner TEXT, status TEXT DEFAULT 'visible',
        cal_alert INTEGER DEFAULT 0, zoom_meeting_id TEXT DEFAULT '',
        zoom_occurrence_id TEXT DEFAULT '', zoom_registration_url TEXT DEFAULT '',
        zoom_registration_required INTEGER DEFAULT 0)""")
    live_event_series.upsert_series(cx, "free-masterclass",
                                    "Free Wellness Whispering MasterClass", MEETING, "")
    live_event_series.upsert_series(cx, "group-coaching", "Group Coaching",
                                    "11111111111", "")
    cx.execute("INSERT INTO masterclass_events (id,topic,description,start_ts,duration_min,"
               "price_cents,member_price_cents,zoom_join_url,zoom_meeting_id,"
               "zoom_registration_url,zoom_occurrence_id,registration_required,created_at) "
               "VALUES (20,'Free Wellness Whispering MasterClass','',"
               "'2026-12-30T14:00:00',60,0,0,'',?,'',?,1,'')", (MEETING, OLD_OCC))
    for i, email in enumerate(("a@example.test", "b@example.test"), 1):
        cx.execute("INSERT INTO masterclass_registrations (event_id,email,name,is_member,"
                   "amount_cents,paid,created_at,zoom_registrant_id,zoom_join_url,"
                   "zoom_occurrence_id) VALUES (20,?,?,0,0,1,'',?,?,?)",
                   (email, f"Person {i}", f"r{i}", f"https://zoom.test/w/1?tk={'ab'[i-1]}",
                    OLD_OCC))
        live_event_series.set_registration(cx, "free-masterclass", email, f"r{i}",
                                           f"https://zoom.test/w/1?tk={'ab'[i-1]}")
    cx.execute("INSERT INTO calendar_events (google_cal_id,google_event_id,summary,start,"
               '"end",status,zoom_meeting_id,zoom_occurrence_id,zoom_registration_required) '
               "VALUES ('community','zoom-gc','Group Coaching','2026-12-30T15:00:00',"
               "'2026-12-30T16:00:00','visible','11111111111','gc-occ',1)")
    cx.execute("INSERT INTO calendar_events (google_cal_id,google_event_id,summary,start,"
               '"end",status) VALUES (\'delegated\',\'masterclass-20\','
               "'MasterClass: Free Wellness Whispering MasterClass',"
               "'2026-12-30T14:00:00','2026-12-30T15:00:00','visible')")
    # A Group Coaching on another Wednesday must stay visible.
    cx.execute("INSERT INTO calendar_events (google_cal_id,google_event_id,summary,start,"
               '"end",status) VALUES (\'community\',\'zoom-gc-2\',\'Group Coaching\','
               "'2027-01-06T15:00:00','2027-01-06T16:00:00','visible')")
    cx.commit()
    return cx


def _args(*extra):
    return mover.build_parser().parse_args(
        ["--from", "2026-12-30", "--to", "2026-12-29", "--start", "14:00",
         "--duration", "120", "--event-id", "20", *extra])


def _snapshot(cx):
    return (cx.execute("SELECT * FROM masterclass_events ORDER BY id").fetchall(),
            cx.execute("SELECT * FROM calendar_events ORDER BY id").fetchall(),
            cx.execute("SELECT * FROM masterclass_registrations ORDER BY id").fetchall())


@pytest.fixture
def cx(tmp_path):
    conn = _seed(tmp_path / "log.db")
    yield conn
    conn.close()


def test_dry_run_writes_nothing_and_patches_nothing(cx):
    zoom, lines = FakeZoom(), []
    before = _snapshot(cx)
    assert mover.run(cx, zoom, "tok", _args(), out=lines.append) == 0
    assert _snapshot(cx) == before
    assert zoom.patches == []
    text = "\n".join(lines)
    assert "[dry run] nothing changed" in text
    assert "registrations on event 20: 2 rows" in text
    assert "Group Coaching to hide: calendar_events 1 at 2026-12-30T15:00:00" in text
    # No client data in the output.
    assert "example.test" not in text and "tk=" not in text and "Person" not in text


def test_apply_moves_row_with_read_back_id_and_hides_group_coaching(cx):
    zoom, lines = FakeZoom(), []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 0
    assert zoom.patches == [(MEETING, OLD_OCC, "2026-12-30T00:00:00Z", 120)]
    ev = cx.execute("SELECT start_ts,duration_min,zoom_occurrence_id FROM masterclass_events "
                    "WHERE id=20").fetchone()
    assert ev == ("2026-12-29T14:00:00", 120, NEW_OCC)   # the READ-BACK id, not OLD_OCC
    cal = cx.execute('SELECT start,"end",status FROM calendar_events '
                     "WHERE google_event_id='masterclass-20'").fetchone()
    assert cal == ("2026-12-29T14:00:00", "2026-12-29T16:00:00", "visible")
    statuses = dict(cx.execute("SELECT google_event_id,status FROM calendar_events").fetchall())
    assert statuses["zoom-gc"] == "hidden"
    assert statuses["zoom-gc-2"] == "visible"
    # Registrations stay on event 20.
    assert cx.execute("SELECT COUNT(*) FROM masterclass_registrations "
                      "WHERE event_id=20").fetchone()[0] == 2


def test_apply_refuses_when_read_back_has_no_occurrence_at_new_time(cx):
    zoom, lines = FakeZoom(move_works=False), []   # 204, but nothing moved
    before = _snapshot(cx)
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 2
    assert len(zoom.patches) == 1
    assert _snapshot(cx) == before
    assert any("READ-BACK FAILED" in line for line in lines)


def test_rerun_is_a_no_op(cx):
    zoom = FakeZoom()
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lambda *_: None) == 0
    after_first = _snapshot(cx)
    lines = []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 0
    assert len(zoom.patches) == 1
    assert _snapshot(cx) == after_first
    assert any("already done" in line for line in lines)


def test_rerun_after_zoom_moved_but_db_did_not_finishes_without_second_patch(cx):
    zoom = FakeZoom()
    zoom.update_occurrence("tok", MEETING, OLD_OCC, "2026-12-30T00:00:00Z", 120)
    zoom.patches.clear()
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lambda *_: None) == 0
    assert zoom.patches == []
    assert cx.execute("SELECT zoom_occurrence_id FROM masterclass_events WHERE id=20"
                      ).fetchone()[0] == NEW_OCC


def test_apply_reports_changed_join_links(cx):
    zoom = FakeZoom()
    real_patch = zoom.update_occurrence

    def patch_and_rotate(*a, **k):
        status = real_patch(*a, **k)
        zoom.registrants[0]["join_url"] = "https://zoom.test/w/1?tk=NEW"
        return status

    zoom.update_occurrence = patch_and_rotate
    lines = []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 3
    assert any("1 changed" in line for line in lines)


def test_after_apply_weekly_gate_masterclass_checks_pass(cx, tmp_path, monkeypatch):
    mover.run(cx, FakeZoom(), "tok", _args("--apply"), out=lambda *_: None)
    weekly = _load("weekly_live_invitation", "scripts/weekly_live_invitation.py")
    monkeypatch.setattr(weekly.appmod, "LOG_DB", str(tmp_path / "log.db"))
    gate = weekly._event_gate(date(2026, 12, 29))
    # Group Coaching is absent on Tuesday by design; only the MasterClass checks apply.
    master_issues = [i for i in gate["issues"]
                     if "MasterClass" in i or "free-masterclass" in i or "distinct" in i]
    assert master_issues == []
    assert gate["masterclass_occurrence_id"] == NEW_OCC
    assert gate["masterclass_meeting_id"] == MEETING
    # And the old Wednesday no longer offers a MasterClass.
    old = weekly._event_gate(date(2026, 12, 30))
    assert "MasterClass portal occurrence missing" in old["issues"]


def test_probe_moves_scratch_meeting_and_always_deletes_it(cx):
    zoom, lines = FakeZoom(), []
    before = _snapshot(cx)
    start = mover._next_probe_start(mover.datetime(2026, 12, 28, 9, tzinfo=mover.HST))
    code = mover.probe(zoom, "tok", host="me", email="probe@example.test",
                       start_at=start, out=lines.append)
    assert code == 0
    assert zoom.created[0]["topic"] == "TEST probe, delete me"
    assert zoom.created[0]["registration_required"] is True
    assert zoom.created[0]["waiting_room"] is False
    assert zoom.created[0]["recurrence"]["type"] == 2
    assert len(zoom.patches) == 1 and zoom.patches[0][0] == "33333333333"
    assert zoom.deleted == ["33333333333"]
    assert _snapshot(cx) == before                       # no app table touched
    assert any(line.startswith("before:") for line in lines)
    assert any(line.startswith("after:") for line in lines)


def test_probe_deletes_meeting_even_when_a_step_raises(cx):
    zoom = FakeZoom()

    def boom(*a, **k):
        raise RuntimeError("Zoom refused the occurrence update (HTTP 400)")

    zoom.update_occurrence = boom
    start = mover._next_probe_start(mover.datetime(2026, 12, 28, 9, tzinfo=mover.HST))
    with pytest.raises(RuntimeError):
        mover.probe(zoom, "tok", host="me", email="probe@example.test",
                    start_at=start, out=lambda *_: None)
    assert zoom.deleted == ["33333333333"]


def test_update_occurrence_sends_patch_with_occurrence_query():
    from dashboard import zoom as zoom_mod
    seen = {}

    class Resp:
        status = 204
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def opener(req, timeout=30):
        seen.update(method=req.get_method(), url=req.full_url, body=req.data)
        return Resp()

    status = zoom_mod.update_occurrence("tok", MEETING, OLD_OCC, "2026-12-30T00:00:00Z",
                                        120, opener=opener)
    assert status == 204
    assert seen["method"] == "PATCH"
    assert seen["url"] == f"https://api.zoom.us/v2/meetings/{MEETING}?occurrence_id={OLD_OCC}"
    assert b'"duration": 120' in seen["body"]
    assert b'"start_time": "2026-12-30T00:00:00Z"' in seen["body"]


def _rotate_first_link(zoom):
    zoom.registrants[0]["join_url"] = "https://zoom.test/w/1?tk=ROTATED"


def test_rerun_after_partial_apply_with_rotated_links_exits_3(cx):
    """The reviewer's case: PATCH landed, links rotated, DB not written, then --apply."""
    zoom = FakeZoom()
    zoom.update_occurrence("tok", MEETING, OLD_OCC, "2026-12-30T00:00:00Z", 120)
    _rotate_first_link(zoom)
    zoom.patches.clear()
    lines = []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 3
    assert zoom.patches == []
    text = "\n".join(lines)
    assert "series join links vs Zoom: 1 unchanged, 1 changed" in text
    assert "event 20 join links vs Zoom: 1 unchanged, 1 changed" in text
    assert "ROTATED" not in text and "tk=" not in text and "example.test" not in text


def test_rerun_after_full_apply_still_exits_3_when_links_rotated(cx):
    zoom = FakeZoom()
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lambda *_: None) == 0
    _rotate_first_link(zoom)
    lines = []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 3
    assert any("already done" in line for line in lines)


def test_registrant_missing_from_zoom_exits_3(cx):
    zoom = FakeZoom()
    real_patch = zoom.update_occurrence

    def patch_and_drop(*a, **k):
        status = real_patch(*a, **k)
        zoom.registrants.pop()
        return status

    zoom.update_occurrence = patch_and_drop
    lines = []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 3
    assert any("1 not found in Zoom" in line for line in lines)


def _add_gc(cx, start, meeting="11111111111", status="visible", key="extra"):
    cx.execute("INSERT INTO calendar_events (google_cal_id,google_event_id,summary,start,"
               '"end",status,zoom_meeting_id) VALUES (\'community\',?,\'Group Coaching\','
               "?,?,?,?)", (key, start, start, status, meeting))
    cx.commit()


def test_group_coaching_hide_ignores_other_times_and_non_series_rows(cx):
    _add_gc(cx, "2026-12-30T10:00:00", key="gc-morning")              # same day, other time
    _add_gc(cx, "2026-12-30T15:00:00", meeting="99999999999", key="gc-other")  # not the series
    assert mover.run(cx, FakeZoom(), "tok", _args("--apply"), out=lambda *_: None) == 0
    statuses = dict(cx.execute("SELECT google_event_id,status FROM calendar_events").fetchall())
    assert statuses["zoom-gc"] == "hidden"
    assert statuses["gc-morning"] == "visible"
    assert statuses["gc-other"] == "visible"


def test_group_coaching_hide_refuses_two_matching_rows(cx):
    _add_gc(cx, "2026-12-30T15:00:00", key="gc-dup")
    zoom, lines = FakeZoom(), []
    before = _snapshot(cx)
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 2
    assert zoom.patches == [] and _snapshot(cx) == before
    assert any("2 group-coaching series rows" in line for line in lines)


def test_group_coaching_hide_refuses_no_matching_row(cx):
    cx.execute("DELETE FROM calendar_events WHERE google_event_id='zoom-gc'")
    cx.commit()
    zoom, lines = FakeZoom(), []
    assert mover.run(cx, zoom, "tok", _args("--apply"), out=lines.append) == 2
    assert zoom.patches == []
    assert any("0 group-coaching series rows" in line for line in lines)
