"""GHL December cut, items 3 and 8: welcome, scan reminder and reorder reminder in the app.

The safety properties tested here:
  - each flag is off unless set to exactly "1", and off means GHL's path is unchanged;
  - the app owns a workflow only with its flag on AND its sequence stored and active;
  - while the app owns one, GHL is not started for it (no enrolment, no trigger tag);
  - suppressed, already-welcomed, already-scanned and nurture people are not enrolled;
  - the scan reminder ends at send time once a scan is on record.
"""
import datetime
import importlib
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from dashboard import db, email_suppression as es, scan_freshness, sequences  # noqa: E402
from dashboard import sequence_triggers as st  # noqa: E402

STEPS = [{"step_no": 1, "subject": "one", "body_md": "Aloha,\n\nOne.", "delay_days": 0},
         {"step_no": 2, "subject": "two", "body_md": "Two.", "delay_days": 3}]
FLAGS = (st.FLAG_WELCOME, st.FLAG_SCAN_REMINDER, st.FLAG_REORDER)


@pytest.fixture(autouse=True)
def _flags_off(monkeypatch, tmp_path):
    for f in FLAGS:
        monkeypatch.delenv(f, raising=False)
    # Never read the real e4l.db on this Mac: point the reader at an absent file.
    monkeypatch.setenv("E4L_DB", str(tmp_path / "no-e4l.db"))


def _people_table(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS people (
        id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,
        name TEXT DEFAULT '', tags TEXT DEFAULT '[]')""")
    cx.commit()


@pytest.fixture()
def cx(tmp_path):
    c = db.connect(str(tmp_path / "log.db"))
    sequences.init_tables(c)
    es.init_table(c)
    scan_freshness.init_table(c)
    _people_table(c)
    for slug in (st.WELCOME_SLUG, st.REORDER_SLUG) + st.SCAN_REMINDER_SLUGS:
        sequences.upsert(c, slug=slug, name=slug, trigger_kind="manual", steps=STEPS)
        sequences.set_active(c, slug, True)
    return c


def _person(cx, email, tags):
    cx.execute("INSERT INTO people (email, tags) VALUES (?,?)", (email, json.dumps(tags)))
    cx.commit()


def _enrolled(cx, slug):
    return [r[0] for r in cx.execute(
        "SELECT email FROM sequence_enrollments WHERE slug=? ORDER BY email",
        (slug,)).fetchall()]


def _all_on(monkeypatch):
    for f in FLAGS:
        monkeypatch.setenv(f, "1")


# ── flags ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("value", ["", "0", "true", "yes", "on", " 2", " 1", "1\n"])
def test_a_flag_is_off_unless_exactly_1(monkeypatch, value):
    monkeypatch.setenv(st.FLAG_WELCOME, value)
    monkeypatch.setenv(st.FLAG_REORDER, value)
    assert not st.welcome_flag() and not st.reorder_flag()


def test_with_every_flag_off_nothing_is_owned_or_enrolled(cx):
    out = st.start_welcome(cx, "new@x.com")
    assert out["owned"] is False
    assert st.start_reorder(cx, "new@x.com") == "not owned"
    assert _enrolled(cx, st.WELCOME_SLUG) == [] and _enrolled(cx, st.REORDER_SLUG) == []


def test_a_flag_on_with_the_sequence_inactive_leaves_it_with_ghl(cx, monkeypatch):
    _all_on(monkeypatch)
    sequences.set_active(cx, st.WELCOME_SLUG, False)
    assert st.start_welcome(cx, "new@x.com")["owned"] is False
    assert _enrolled(cx, st.WELCOME_SLUG) == []


def test_a_flag_on_with_no_sequence_stored_leaves_it_with_ghl(tmp_path, monkeypatch):
    _all_on(monkeypatch)
    c = db.connect(str(tmp_path / "empty.db"))
    _people_table(c)
    assert st.owns(c, st.WELCOME_SLUG) is False
    assert st.owns(c, st.REORDER_SLUG) is False


def test_the_scan_reminder_needs_the_welcome_flag_too(cx, monkeypatch):
    """GHL starts its scan reminder from its own welcome. While GHL sends the welcome,
    the app must not send the reminder as well."""
    monkeypatch.setenv(st.FLAG_SCAN_REMINDER, "1")
    assert st.owns(cx, st.SCAN_REMINDER_SLUG) is False


# ── welcome and scan reminder ────────────────────────────────────────────────

def test_welcome_and_scan_reminder_enrol_the_reminder_an_hour_later(cx, monkeypatch):
    _all_on(monkeypatch)
    out = st.start_welcome(cx, " New@X.com ")
    assert out == {"owned": True, "welcome": "enrolled", "scan_reminder": "enrolled",
                   "scan_reminder_variant": st.SCAN_REMINDER_NEW_SLUG}
    rows = dict(cx.execute("SELECT slug, enrolled_at FROM sequence_enrollments "
                           "WHERE email='new@x.com'").fetchall())
    w = sequences._parse(rows[st.WELCOME_SLUG])
    r = sequences._parse(rows[st.SCAN_REMINDER_NEW_SLUG])
    assert r - w == datetime.timedelta(minutes=60)


def test_welcome_without_the_scan_flag_stays_with_ghl(cx, monkeypatch):
    """GHL's welcome also starts its scan reminder. Taking the welcome alone would
    leave new people with no reminder, so the welcome stays with GHL (round 2, final)."""
    monkeypatch.setenv(st.FLAG_WELCOME, "1")
    out = st.start_welcome(cx, "new@x.com")
    assert out["owned"] is False
    assert _enrolled(cx, st.WELCOME_SLUG) == []
    assert all(_enrolled(cx, s) == [] for s in st.SCAN_REMINDER_SLUGS)


def test_a_suppressed_address_is_not_enrolled(cx, monkeypatch):
    _all_on(monkeypatch)
    es.add(cx, "gone@x.com", "optout", "test", "test")
    out = st.start_welcome(cx, "gone@x.com")
    assert out["owned"] is True and out["welcome"] == "suppressed"
    assert _enrolled(cx, st.WELCOME_SLUG) == []


def test_a_hub_unsubscribe_is_not_enrolled(cx, monkeypatch):
    _all_on(monkeypatch)
    _person(cx, "unsub@x.com", ["consent:unsubscribed"])
    assert st.start_welcome(cx, "unsub@x.com")["welcome"] == "suppressed"
    assert st.start_reorder(cx, "unsub@x.com") == "suppressed"


def test_someone_ghl_already_welcomed_is_not_welcomed_again(cx, monkeypatch):
    _all_on(monkeypatch)
    _person(cx, "old@x.com", ["E4L Account"])
    assert st.start_welcome(cx, "old@x.com")["welcome"] == "GHL already welcomed"
    assert _enrolled(cx, st.WELCOME_SLUG) == []


def test_someone_who_has_scanned_gets_no_scan_reminder(cx, monkeypatch):
    _all_on(monkeypatch)
    scan_freshness.upsert(cx, [{"email": "s@x.com", "last_scan_date": "2026-11-01"}])
    out = st.start_welcome(cx, "s@x.com")
    assert out["welcome"] == "enrolled" and out["scan_reminder"] == "already scanned"
    _person(cx, "t@x.com", ["e4l:scanned"])
    assert st.start_welcome(cx, "t@x.com")["scan_reminder"] == "already scanned"


def test_a_second_trigger_does_not_restart_anyone(cx, monkeypatch):
    _all_on(monkeypatch)
    st.start_welcome(cx, "new@x.com")
    before = cx.execute("SELECT slug, enrolled_at FROM sequence_enrollments").fetchall()
    out = st.start_welcome(cx, "new@x.com")
    assert out["welcome"] == "already enrolled"
    assert cx.execute("SELECT slug, enrolled_at FROM sequence_enrollments").fetchall() == before


def test_trigger_tags_are_held_back_only_while_the_app_owns_the_welcome():
    tags = ["source:gk-purchase", "source:scoreapp", "source:pb-signup", "source:podcast",
            "source:referral", "tracking-harvest", "source:phone-email-order"]
    assert st.hold_back_welcome_triggers(tags) == ["tracking-harvest",
                                                   "source:phone-email-order"]


# ── reorder reminder ─────────────────────────────────────────────────────────

def test_a_new_client_is_enrolled_on_the_reorder_reminder(cx, monkeypatch):
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    assert st.start_reorder(cx, "C@x.com") == "enrolled"
    assert _enrolled(cx, st.REORDER_SLUG) == ["c@x.com"]


def test_someone_on_nurture_is_not_given_the_same_emails_again(cx, monkeypatch):
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    sequences.upsert(cx, slug="nurture", name="n", trigger_kind="manual", steps=STEPS)
    sequences.enroll(cx, "nurture", "c@x.com")
    assert st.start_reorder(cx, "c@x.com") == "on nurture"
    assert _enrolled(cx, st.REORDER_SLUG) == []


# ── the runner ends the scan reminder at send time ───────────────────────────

NOW = datetime.datetime(2026, 12, 10, 12, 0, 0)


@pytest.fixture()
def runner(monkeypatch):
    _all_on(monkeypatch)
    from scripts import sequence_runner as sr
    importlib.reload(sr)
    monkeypatch.setattr(sr, "_UNDER_TEST", False, raising=False)
    sent = []
    monkeypatch.setattr(sr, "send_one",
                        lambda c, **kw: (sent.append(kw), ("ses", "m-1"))[1])
    sr._sent = sent
    return sr


def test_the_scan_reminder_stops_once_a_scan_is_on_record(cx, runner):
    sequences.enroll(cx, st.SCAN_REMINDER_SLUG, "s@x.com",
                     enrolled_at=sequences._now_iso(NOW))
    scan_freshness.upsert(cx, [{"email": "s@x.com", "last_scan_date": "2026-12-10"}])
    counts = runner.run_once(cx, now=NOW)
    assert runner._sent == [] and counts["ended"] == 1
    status = cx.execute("SELECT status FROM sequence_enrollments WHERE slug=? AND email=?",
                        (st.SCAN_REMINDER_SLUG, "s@x.com")).fetchone()[0]
    assert status == "completed"
    later = NOW + datetime.timedelta(days=3)
    runner.run_once(cx, now=later)
    assert runner._sent == []


def test_the_scan_reminder_sends_to_someone_who_has_not_scanned(cx, runner):
    sequences.enroll(cx, st.SCAN_REMINDER_SLUG, "s@x.com",
                     enrolled_at=sequences._now_iso(NOW))
    counts = runner.run_once(cx, now=NOW)
    assert counts["sent"] == 1 and runner._sent[0]["to_email"] == "s@x.com"


def test_a_failed_end_check_sends_nothing_and_frees_the_claim(cx, runner, monkeypatch):
    sequences.enroll(cx, st.SCAN_REMINDER_SLUG, "s@x.com",
                     enrolled_at=sequences._now_iso(NOW))

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "has_scanned", boom)
    counts = runner.run_once(cx, now=NOW)
    assert runner._sent == [] and counts["failed"] == 1
    assert cx.execute("SELECT COUNT(*) FROM sequence_sends").fetchone()[0] == 0


def test_other_sequences_have_no_end_check(cx, runner):
    sequences.enroll(cx, st.WELCOME_SLUG, "s@x.com", enrolled_at=sequences._now_iso(NOW))
    scan_freshness.upsert(cx, [{"email": "s@x.com", "last_scan_date": "2026-12-10"}])
    counts = runner.run_once(cx, now=NOW)
    assert counts["sent"] == 1 and counts["ended"] == 0


# ── through the real callers in app.py ───────────────────────────────────────

def _app():
    os.environ.setdefault("OPENAI_API_KEY", "sk-dummy")
    os.environ.setdefault("PINECONE_API_KEY", "pc-dummy")
    try:
        return importlib.import_module("app")
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"app not importable: {e}")


@pytest.fixture()
def app_db(monkeypatch, tmp_path):
    app = _app()
    path = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", path)
    monkeypatch.setattr(app, "CONSOLE_SECRET", "testkey")
    app._init_people_table()
    with db.connect(path) as c:
        app._bos_ghl_queue.init_ghl_queue_table(c)
        sequences.init_tables(c)
        es.init_table(c)
        for slug in (st.WELCOME_SLUG, st.REORDER_SLUG) + st.SCAN_REMINDER_SLUGS:
            sequences.upsert(c, slug=slug, name=slug, trigger_kind="manual", steps=STEPS)
            sequences.set_active(c, slug, True)
        c.commit()
    return app, path


def _ghl_fakes(app, monkeypatch):
    calls = {"enroll": [], "tags": []}
    def upsert(email, first="", last="", phone="", source_tag="", extra_tags=None,
               custom_fields=None, hold_back_welcome=None):
        # The real tag rule, with GHL's HTTP calls left out.
        calls["tags"].append(app._ghl_new_tags(source_tag, extra_tags, hold_back_welcome))
        return "cid-1", True, None
    monkeypatch.setattr(app, "ghl_upsert_contact", upsert)
    monkeypatch.setattr(app, "ghl_add_to_pipeline", lambda *a, **k: ("opp-1", None))
    monkeypatch.setattr(app, "ghl_enroll_workflow",
                        lambda cid: (calls["enroll"].append(cid), ({}, None))[1])
    return calls


def test_onboarding_with_the_flag_off_still_starts_ghl(app_db, monkeypatch):
    app, path = app_db
    calls = _ghl_fakes(app, monkeypatch)
    r = app.ghl_onboard_contact("new@x.com", source_tag="source:gk-purchase")
    assert calls["enroll"] == ["cid-1"] and r["workflow_enrolled"] is True
    assert calls["tags"] == [{"source:gk-purchase"}]
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == []


def test_onboarding_owned_by_the_app_never_starts_ghl(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    calls = _ghl_fakes(app, monkeypatch)
    r = app.ghl_onboard_contact("new@x.com", source_tag="source:gk-purchase",
                                extra_tags=["chatbot-lead"])
    assert calls["enroll"] == [] and r["workflow_enrolled"] is False
    assert calls["tags"] == [{"chatbot-lead"}]          # GHL's trigger tag held back
    assert r["app_welcome"] == "enrolled" and r["app_scan_reminder"] == "enrolled"
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == ["new@x.com"]


def test_onboarding_still_welcomes_when_ghl_is_down(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    _ghl_fakes(app, monkeypatch)
    monkeypatch.setattr(app, "ghl_upsert_contact", lambda *a, **k: (None, False, "HTTP 503"))
    r = app.ghl_onboard_contact("new@x.com", source_tag="source:scoreapp")
    assert r["app_welcome"] == "enrolled"
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == ["new@x.com"]


def _queue(path):
    with sqlite3.connect(path) as c:
        return [json.loads(r[0])["tags"] for r in c.execute(
            "SELECT payload_json FROM ghl_write_queue WHERE status='pending'")]


def _seed(app, people):
    app.app.test_client().post("/api/people?merge_tags=1", json=people,
                               headers={"X-Console-Key": "testkey"})


def test_classifier_enrols_only_people_who_just_became_clients(app_db, monkeypatch):
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "new@x.com", "tags": ["nes client"]},
                {"email": "old@x.com", "tags": ["nes client", "type:client", "consent:opted-in"]},
                {"email": "lead@x.com", "tags": []}])
    s = app.classify_people()
    assert s["reorder_reminder"] == {"enrolled": 1}
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == ["new@x.com"]
    app.classify_people()                    # the tag is there now: no second trigger
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == ["new@x.com"]


def test_classifier_with_the_flag_off_enrols_nobody(app_db):
    app, path = app_db
    _seed(app, [{"email": "new@x.com", "tags": ["nes client"]}])
    s = app.classify_people()
    assert s["reorder_reminder"] == {}
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == []


def test_classifier_dry_run_enrols_nobody(app_db, monkeypatch):
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "new@x.com", "tags": ["nes client"]}])
    app.classify_people(dry_run=True)
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == []


def test_mirror_sends_type_client_to_ghl_only_while_ghl_owns_the_reminder(app_db, monkeypatch):
    app, path = app_db
    _seed(app, [{"email": "c@x.com", "tags": ["type:client", "consent:opted-in"]}])
    app.sync_people_to_ghl()
    assert _queue(path) == [["type:client"]]
    with sqlite3.connect(path) as c:
        c.execute("DELETE FROM ghl_write_queue")
        c.commit()
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    s = app.sync_people_to_ghl()
    assert s["type_client_held_back"] is True and _queue(path) == []


# ── the tracking watcher's storefront buyer ─────────────────────────────────

def _watcher(app, monkeypatch, created, err):
    import cns_tracking_watcher as w
    calls = {"enroll": [], "hold_back": []}

    def upsert(*a, **k):
        calls["hold_back"].append(k.get("hold_back_welcome"))
        return ("cid-1" if not err else None, created, err)
    monkeypatch.setattr(app, "ghl_upsert_contact", upsert)
    calls["pipeline"] = []
    monkeypatch.setattr(app, "ghl_add_to_pipeline",
                        lambda *a, **k: (calls["pipeline"].append(a[0]), ("opp-1", None))[1])
    monkeypatch.setattr(app, "ghl_enroll_workflow",
                        lambda cid: (calls["enroll"].append(cid), ({}, None))[1])
    return w.make_persist_contact(), calls


def test_watcher_new_buyer_goes_to_the_app_not_ghl(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    persist, calls = _watcher(app, monkeypatch, created=True, err=None)
    out = persist({"email": "buyer@x.com", "source": "neworder"}, "Buyer")
    assert calls["enroll"] == [] and out["onboarded"] is True
    assert calls["pipeline"] == ["cid-1"]          # the pipeline card is kept
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == ["buyer@x.com"]


def test_watcher_known_buyer_gets_no_welcome_and_no_ghl_start(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    _seed(app, [{"email": "buyer@x.com", "tags": ["type:client"]}])
    persist, calls = _watcher(app, monkeypatch, created=True, err=None)
    out = persist({"email": "buyer@x.com", "source": "neworder"}, "Buyer")
    assert calls["enroll"] == [] and out["onboarded"] is False
    assert calls["hold_back"] == [True]
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == []


def test_watcher_welcomes_a_buyer_the_hub_does_not_know_even_with_ghl_down(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    _seed(app, [{"email": "client@x.com", "tags": ["type:client"]}])
    persist, _ = _watcher(app, monkeypatch, created=False, err="HTTP 503")
    persist({"email": "buyer@x.com", "source": "neworder"}, "Buyer")
    persist({"email": "client@x.com", "source": "neworder"}, "Client")
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == ["buyer@x.com"]


def test_watcher_with_the_flag_off_is_unchanged(app_db, monkeypatch):
    app, path = app_db
    persist, calls = _watcher(app, monkeypatch, created=True, err=None)
    out = persist({"email": "buyer@x.com", "source": "neworder"}, "Buyer")
    assert calls["enroll"] == ["cid-1"] and out["onboarded"] is True


def test_watcher_owned_welcome_holds_back_the_trigger_tag(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    persist, calls = _watcher(app, monkeypatch, created=True, err=None)
    persist({"email": "buyer@x.com", "source": "neworder"}, "Buyer")
    assert calls["hold_back"] == [True] and calls["enroll"] == []


def test_watcher_flag_off_never_holds_back(app_db, monkeypatch):
    app, path = app_db
    persist, calls = _watcher(app, monkeypatch, created=True, err=None)
    persist({"email": "buyer@x.com", "source": "neworder"}, "Buyer")
    assert calls["hold_back"] == [False]


# ── review round 2 ──────────────────────────────────────────────────────────

def test_onboarding_uses_one_ownership_decision_for_both_ghl_paths(app_db, monkeypatch):
    """If the second ownership lookup failed, the trigger tag used to reach GHL while the
    app had already enrolled the person. The upsert now takes the onboarding's decision."""
    app, path = app_db
    _all_on(monkeypatch)
    calls = _ghl_fakes(app, monkeypatch)
    monkeypatch.setattr(st, "owns_now", lambda slug: False)    # a later lookup fails
    app.ghl_onboard_contact("new@x.com", source_tag="source:gk-purchase")
    assert calls["tags"] == [set()] and calls["enroll"] == []


def test_a_flag_turned_off_holds_the_apps_steps(cx, runner, monkeypatch):
    sequences.enroll(cx, st.WELCOME_SLUG, "w@x.com", enrolled_at=sequences._now_iso(NOW))
    monkeypatch.delenv(st.FLAG_WELCOME)
    counts = runner.run_once(cx, now=NOW)
    assert runner._sent == [] and counts["held"] == 1
    assert cx.execute("SELECT COUNT(*) FROM sequence_sends").fetchone()[0] == 0
    monkeypatch.setenv(st.FLAG_WELCOME, "1")
    runner.run_once(cx, now=NOW)
    assert len(runner._sent) == 1                       # resumes when turned back on


def test_held_never_touches_other_sequences(cx, runner, monkeypatch):
    for f in FLAGS:
        monkeypatch.delenv(f)
    sequences.upsert(cx, slug="nurture", name="n", trigger_kind="manual", steps=STEPS)
    sequences.set_active(cx, "nurture", True)
    sequences.enroll(cx, "nurture", "n@x.com", enrolled_at=sequences._now_iso(NOW))
    counts = runner.run_once(cx, now=NOW)
    assert counts["sent"] == 1 and counts["held"] == 0


def test_a_failed_reorder_enrolment_is_retried_on_the_next_run(app_db, monkeypatch):
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "new@x.com", "tags": ["nes client"]}])
    real = st.start_reorder

    def boom(cx, email):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "start_reorder", boom)
    s = app.classify_people()
    assert s["reorder_reminder"] == {"error": 1}
    monkeypatch.setattr(st, "start_reorder", real)
    s = app.classify_people()
    assert s["reorder_reminder"] == {"enrolled": 1}
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == ["new@x.com"]


# ── review round 1 ──────────────────────────────────────────────────────────

def test_a_cold_client_gets_no_reorder_reminder_until_they_opt_in(app_db, monkeypatch):
    """GHL only ever saw opted-in people, so a cold client never got these emails."""
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "cold@x.com",
                 "tags": ["nes client", "consent:cold-no-consent", "email bounced"]}])
    app.classify_people()
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == []


def test_a_client_who_opts_in_later_is_enrolled_then(app_db, monkeypatch):
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "c@x.com", "tags": ["type:client", "consent:cold-no-consent"]}])
    app.classify_people()
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == []
    _seed(app, [{"email": "c@x.com", "tags": ["newsletter-opt-in"]}])
    app.classify_people()                   # the classifier upgrades cold to opted-in
    with db.connect(path) as c:
        assert _enrolled(c, st.REORDER_SLUG) == ["c@x.com"]


def test_an_existing_client_is_not_welcomed(cx, monkeypatch):
    _all_on(monkeypatch)
    _person(cx, "c@x.com", ["type:client"])
    out = st.start_welcome(cx, "c@x.com")
    assert out["owned"] is True and out["welcome"] == "existing client"
    assert _enrolled(cx, st.WELCOME_SLUG) == []


def test_a_scan_reminder_error_after_the_welcome_still_reports_owned(cx, monkeypatch):
    """owned=False here would start GHL's welcome beside the app's stored one."""
    _all_on(monkeypatch)

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "has_scanned", boom)
    out = st.start_welcome(cx, "new@x.com")
    assert out["owned"] is True and out["welcome"] == "enrolled"
    assert out["scan_reminder"] == "error"


# ── review round 3: guards a mutation survived ──────────────────────────────

def test_an_active_sequence_with_no_steps_is_not_owned(cx, monkeypatch):
    """Owned with nothing to send would hold GHL back and welcome nobody."""
    _all_on(monkeypatch)
    cx.execute("DELETE FROM sequence_steps WHERE slug=?", (st.WELCOME_SLUG,))
    cx.commit()
    assert st.owns(cx, st.WELCOME_SLUG) is False


def test_an_ownership_lookup_error_leaves_it_with_ghl(cx, monkeypatch):
    _all_on(monkeypatch)

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "_sequence_live", boom)
    assert st.owns(cx, st.WELCOME_SLUG) is False


def test_a_welcome_error_before_enrolling_leaves_it_with_ghl(monkeypatch):
    _all_on(monkeypatch)

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "start_welcome", boom)
    assert st.start_welcome_now("new@x.com")["owned"] is False


def test_mirror_keeps_type_client_while_the_reorder_sequence_is_off(app_db, monkeypatch):
    """The flag alone must not hold the tag back: nobody would get the emails."""
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    with db.connect(path) as c:
        sequences.set_active(c, st.REORDER_SLUG, False)
    _seed(app, [{"email": "c@x.com", "tags": ["type:client", "consent:opted-in"]}])
    s = app.sync_people_to_ghl()
    assert s["type_client_held_back"] is False and _queue(path) == [["type:client"]]


# ── E4L account targeting (phase 2, Glen 7 Dec) ──────────────────────────────

def _e4l_db(path, emails):
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE e4l_clients (client_id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
    c.executemany("INSERT INTO e4l_clients (name, email) VALUES ('x', ?)", [(e,) for e in emails])
    c.commit()
    c.close()


def _notice(cx, email):
    from dashboard import e4l_account_notifications as acc
    acc.init_table(cx)
    cx.execute("INSERT INTO e4l_accounts (email, gmail_msg_id, ingested_at) VALUES (?,?,?)",
               (email, "m-" + email, "2026-12-07"))
    cx.commit()


def test_someone_with_no_account_on_record_gets_the_new_account_wording(cx, monkeypatch):
    _all_on(monkeypatch)
    out = st.start_welcome(cx, "new@x.com")
    assert out["scan_reminder"] == "enrolled"
    assert _enrolled(cx, st.SCAN_REMINDER_NEW_SLUG) == ["new@x.com"]
    assert _enrolled(cx, st.SCAN_REMINDER_SLUG) == []


def test_an_e4l_signup_notice_gets_the_has_account_wording(cx, monkeypatch):
    _all_on(monkeypatch)
    _notice(cx, "acct@x.com")
    st.start_welcome(cx, "Acct@X.com")
    assert _enrolled(cx, st.SCAN_REMINDER_SLUG) == ["acct@x.com"]
    assert _enrolled(cx, st.SCAN_REMINDER_NEW_SLUG) == []


def test_a_client_row_in_the_synced_e4l_db_gets_the_has_account_wording(cx, monkeypatch, tmp_path):
    _all_on(monkeypatch)
    path = str(tmp_path / "e4l.db")
    _e4l_db(path, [" Client@X.com "])
    monkeypatch.setenv("E4L_DB", path)
    assert st.has_e4l_account(cx, "client@x.com") is True
    st.start_welcome(cx, "client@x.com")
    assert _enrolled(cx, st.SCAN_REMINDER_SLUG) == ["client@x.com"]


def test_a_ghl_tag_is_never_read_as_an_e4l_account(cx):
    _person(cx, "tagged@x.com", ["e4l account", "e4l", "e4l:account"])
    assert st.has_e4l_account(cx, "tagged@x.com") is False


def test_a_scan_on_record_counts_as_an_account(cx):
    scan_freshness.upsert(cx, [{"email": "s@x.com", "last_scan_date": "2026-12-01"}])
    assert st.has_e4l_account(cx, "s@x.com") is True


def test_a_failed_account_lookup_falls_back_to_the_new_account_wording(cx, monkeypatch):
    from dashboard import e4l_account_notifications as acc

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    _notice(cx, "acct@x.com")
    monkeypatch.setattr(acc, "has_account", boom)
    assert st.has_e4l_account(cx, "acct@x.com") is False
    assert st.scan_reminder_slug_for(cx, "acct@x.com") == st.SCAN_REMINDER_NEW_SLUG


def test_an_unreadable_e4l_db_reads_as_no_account(cx, monkeypatch, tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database")
    monkeypatch.setenv("E4L_DB", str(bad))
    assert st.has_e4l_account(cx, "x@x.com") is False


def test_someone_on_either_wording_is_not_enrolled_on_the_other(cx, monkeypatch):
    _all_on(monkeypatch)
    sequences.enroll(cx, st.SCAN_REMINDER_NEW_SLUG, "acct@x.com",
                     enrolled_at=sequences._now_iso(NOW))
    _notice(cx, "acct@x.com")
    out = st.start_welcome(cx, "acct@x.com")
    assert out["scan_reminder"] == "already enrolled"
    assert _enrolled(cx, st.SCAN_REMINDER_SLUG) == []


def test_the_new_account_reminder_stops_once_a_scan_is_on_record(cx, runner):
    sequences.enroll(cx, st.SCAN_REMINDER_NEW_SLUG, "s@x.com",
                     enrolled_at=sequences._now_iso(NOW))
    scan_freshness.upsert(cx, [{"email": "s@x.com", "last_scan_date": "2026-12-10"}])
    counts = runner.run_once(cx, now=NOW)
    assert runner._sent == [] and counts["ended"] == 1


def test_the_new_account_reminder_is_held_when_its_flag_is_off(cx, runner, monkeypatch):
    sequences.enroll(cx, st.SCAN_REMINDER_NEW_SLUG, "s@x.com",
                     enrolled_at=sequences._now_iso(NOW))
    monkeypatch.delenv(st.FLAG_SCAN_REMINDER)
    counts = runner.run_once(cx, now=NOW)
    assert runner._sent == [] and counts["held"] == 1


def test_the_new_account_reminder_needs_the_welcome_flag_too(cx, monkeypatch):
    monkeypatch.setenv(st.FLAG_SCAN_REMINDER, "1")
    assert st.owns(cx, st.SCAN_REMINDER_NEW_SLUG) is False
    monkeypatch.setenv(st.FLAG_WELCOME, "1")
    assert st.owns(cx, st.SCAN_REMINDER_NEW_SLUG) is True


# ── review round 2, final ────────────────────────────────────────────────────

@pytest.mark.parametrize("slug", [st.SCAN_REMINDER_SLUG, st.SCAN_REMINDER_NEW_SLUG])
def test_the_welcome_is_not_owned_while_either_scan_wording_is_off(cx, monkeypatch, slug):
    _all_on(monkeypatch)
    sequences.set_active(cx, slug, False)
    assert st.owns(cx, st.WELCOME_SLUG) is False
    assert st.start_welcome(cx, "new@x.com")["owned"] is False


def test_a_reorder_lookup_error_is_an_error_not_a_hand_back(cx, monkeypatch):
    """The classifier retries only "error". "not owned" would write the tags and lose
    the enrolment for good."""
    _all_on(monkeypatch)

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "_sequence_live", boom)
    with pytest.raises(sqlite3.OperationalError):
        st.start_reorder(cx, "new@x.com")


def test_a_reorder_lookup_error_is_retried_through_the_classifier(app_db, monkeypatch):
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "new@x.com", "tags": ["nes client"]}])
    real = st._sequence_live

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "_sequence_live", boom)
    assert app.classify_people()["reorder_reminder"] == {"error": 1}
    monkeypatch.setattr(st, "_sequence_live", real)
    assert app.classify_people()["reorder_reminder"] == {"enrolled": 1}


# ── review round 1, final ────────────────────────────────────────────────────

def test_a_client_the_app_enrolled_never_gets_type_client_in_ghl_after_a_hand_back(app_db, monkeypatch):
    """Flag turned off: GHL takes new clients again, but someone who already had the
    app's emails must not start GHL's copy of the same five."""
    app, path = app_db
    _seed(app, [{"email": "had@x.com", "tags": ["type:client", "consent:opted-in"]},
                {"email": "new@x.com", "tags": ["type:client", "consent:opted-in"]}])
    with db.connect(path) as c:
        sequences.enroll(c, st.REORDER_SLUG, "had@x.com")
    s = app.sync_people_to_ghl()                       # every flag off
    assert s["type_client_held_back"] is False
    with sqlite3.connect(path) as c:
        rows = c.execute("SELECT email FROM ghl_write_queue").fetchall()
    assert [r[0] for r in rows] == ["new@x.com"]


def test_a_reorder_lookup_error_holds_type_client_back_from_ghl(app_db, monkeypatch):
    app, path = app_db
    monkeypatch.setenv(st.FLAG_REORDER, "1")
    _seed(app, [{"email": "c@x.com", "tags": ["type:client", "consent:opted-in"]}])

    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(st, "_sequence_live", boom)
    s = app.sync_people_to_ghl()
    assert s["type_client_held_back"] is True and _queue(path) == []


def test_the_welcome_and_reminder_share_one_clock_reading(cx, monkeypatch):
    _all_on(monkeypatch)
    ticks = iter([datetime.datetime(2026, 12, 7, 0, 0, 0, 999000),
                  datetime.datetime(2026, 12, 7, 0, 0, 1, 1000)])
    monkeypatch.setattr(sequences, "_utcnow", lambda: next(ticks))
    st.start_welcome(cx, "new@x.com")
    rows = dict(cx.execute("SELECT slug, enrolled_at FROM sequence_enrollments").fetchall())
    gap = (sequences._parse(rows[st.SCAN_REMINDER_NEW_SLUG])
           - sequences._parse(rows[st.WELCOME_SLUG]))
    assert gap == datetime.timedelta(minutes=60)


# ── review round 3, final: survivors ─────────────────────────────────────────

def test_a_scan_mirror_error_in_the_account_check_picks_the_new_account_wording(cx, monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("db gone")
    monkeypatch.setattr(scan_freshness, "latest_scan_date", boom)
    assert st.has_e4l_account(cx, "x@x.com") is False
    assert st.scan_reminder_slug_for(cx, "x@x.com") == st.SCAN_REMINDER_NEW_SLUG


def test_an_e4l_db_reader_error_picks_the_new_account_wording(cx, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("reader broke")
    monkeypatch.setattr(st, "_e4l_db_has_client", boom)
    assert st.has_e4l_account(cx, "x@x.com") is False


@pytest.mark.parametrize("owned", [True, False])
def test_new_tags_with_no_caller_decision_asks_ownership(app_db, monkeypatch, owned):
    app, _ = app_db
    monkeypatch.setattr(st, "welcome_flag", lambda: owned)
    monkeypatch.setattr(st, "owns_now", lambda slug: owned)
    tags = set(app._ghl_new_tags("source:referral", ["other"]))
    assert ("source:referral" in tags) is (not owned)
    assert "other" in tags


def test_watcher_phone_order_gets_no_app_welcome(app_db, monkeypatch):
    app, path = app_db
    _all_on(monkeypatch)
    persist, calls = _watcher(app, monkeypatch, created=True, err=None)
    persist({"email": "phone@x.com", "source": "phone"}, "Caller")
    with db.connect(path) as c:
        assert _enrolled(c, st.WELCOME_SLUG) == []
