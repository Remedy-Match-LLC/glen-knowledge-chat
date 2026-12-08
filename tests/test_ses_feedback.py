"""Every SES bounce and complaint traces to the app sender that produced it.

ses_mail records (message id, sender tag) at send time; ses_events writes one
ses_feedback row per bounce and complaint, joined to that tag by message id. No
recipient address is stored in either table, and a failed feedback write never stops
the address being blocked. The owner console reads counts only.
"""
import importlib
import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

from dashboard import email_suppression as es
from dashboard import inbox, ses_events as se, ses_mail, ses_trace, unsubscribe

ADDR = "Dead.Person@Example.com"


def _db(path=":memory:"):
    cx = sqlite3.connect(path)
    es.init_table(cx)
    cx.execute("CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, email TEXT, tags TEXT)")
    cx.commit()
    return cx


def _bounce(mid="mid-1", btype="Permanent", fid="fb-1", subject="Your scan is ready"):
    return {"eventType": "Bounce",
            "mail": {"messageId": mid, "destination": [ADDR],
                     "commonHeaders": {"subject": subject, "to": [ADDR]}},
            "bounce": {"bounceType": btype, "bounceSubType": "General", "feedbackId": fid,
                       "bouncedRecipients": [{"emailAddress": ADDR}]}}


def _complaint(mid="mid-2", fid="fb-2", subject="Weekly live: Thursday"):
    return {"eventType": "Complaint",
            "mail": {"messageId": mid, "destination": [ADDR],
                     "commonHeaders": {"subject": subject, "to": [ADDR]}},
            "complaint": {"complaintFeedbackType": "abuse", "feedbackId": fid,
                          "complainedRecipients": [{"emailAddress": ADDR}]}}


def _rows(cx, table):
    return cx.execute(f"SELECT * FROM {table}").fetchall()


def _no_address_in(cx):
    for table in ("ses_feedback", "ses_sends"):
        for row in _rows(cx, table):
            for v in row:
                assert "@" not in str(v or ""), (table, row)
                assert "dead.person" not in str(v or "").lower(), (table, row)


# ── feedback rows ───────────────────────────────────────────────────────────────

def test_complaint_row_has_subject_and_joined_tag():
    cx = _db()
    ses_trace.record_send(cx, "mid-2", "weekly_live_invitation._ses_send_one")
    out = se.apply_event(cx, _complaint())
    assert out["blocked"] == 1 and out["feedback"] == 1
    row = cx.execute("SELECT kind, sub_type, ses_message_id, subject, sender_tag "
                     "FROM ses_feedback").fetchall()
    assert row == [("complaint", "abuse", "mid-2", "Weekly live: Thursday",
                    "weekly_live_invitation._ses_send_one")]
    _no_address_in(cx)


def test_permanent_and_transient_bounces_both_write_a_row():
    cx = _db()
    ses_trace.record_send(cx, "mid-1", "app._send_new_scan_email")
    se.apply_event(cx, _bounce())
    out = se.apply_event(cx, _bounce(mid="mid-9", btype="Transient", fid="fb-9"))
    assert out["blocked"] == 0 and out["feedback"] == 1
    rows = cx.execute("SELECT kind, sub_type, sender_tag FROM ses_feedback ORDER BY id").fetchall()
    assert rows == [("bounce", "Permanent/General", "app._send_new_scan_email"),
                    ("bounce", "Transient/General", "unknown")]
    # The transient bounce still blocks nothing.
    assert es.suppression_reason(cx, ADDR.lower()) == "hard"
    _no_address_in(cx)


def test_subject_is_truncated_and_replay_writes_nothing():
    cx = _db()
    ev = _bounce(subject="x" * 500)
    se.apply_event(cx, ev)
    assert se.apply_event(cx, ev)["feedback"] == 0
    (subj,), = cx.execute("SELECT subject FROM ses_feedback").fetchall()
    assert len(subj) == ses_trace.SUBJECT_MAX


def test_feedback_write_failure_still_blocks_the_address(monkeypatch):
    cx = _db()
    real = ses_trace.init_tables

    def broken(c):
        real(c)
        raise RuntimeError("boom")
    monkeypatch.setattr(ses_trace, "init_tables", broken)
    out = se.apply_event(cx, _complaint())
    assert out["feedback"] == 0 and out["blocked"] == 1
    assert es.suppression_reason(cx, ADDR.lower()) == "complaint"


def test_feedback_failure_rolls_back_only_to_its_savepoint(tmp_path, monkeypatch):
    """The block is committed and the half-written feedback row is not: a second
    connection sees exactly that."""
    path = str(tmp_path / "log.db")
    cx = _db(path)
    ses_trace.init_tables(cx)
    cx.commit()
    real_insert = []

    class Flaky:
        def __init__(self, c):
            self.c = c

        def execute(self, sql, params=()):
            if sql.startswith("INSERT INTO ses_feedback"):
                self.c.execute(sql, params)   # lands, then the next step fails
                real_insert.append(1)
                raise sqlite3.OperationalError("disk I/O")
            return self.c.execute(sql, params)

        def commit(self):
            self.c.commit()

    out = se.apply_event(Flaky(cx), _complaint())
    assert real_insert and out["feedback"] == 0 and out["blocked"] == 1
    other = sqlite3.connect(path)
    assert es.suppression_reason(other, ADDR.lower()) == "complaint"
    assert other.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 0


# ── send records the tag ────────────────────────────────────────────────────────

class FakeSES:
    def __init__(self, ids=("mid-77",)):
        self.calls, self.ids = [], list(ids)

    def send_email(self, **kw):
        self.calls.append(kw)
        return {"MessageId": self.ids[min(len(self.calls), len(self.ids)) - 1]}


@pytest.fixture
def ses_on(monkeypatch):
    monkeypatch.setenv("SES_SEND_ENABLED", "1")
    monkeypatch.setenv("SES_CONFIGURATION_SET", "remedymatch-events")
    monkeypatch.setattr(unsubscribe, "_SECRET", "test-secret-abc", raising=False)


def test_send_with_a_connection_records_the_explicit_tag(ses_on, capsys):
    cx = _db()
    r = ses_mail.send(cx, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                      sender_tag="order-confirm")
    assert r["sent"]
    assert _rows(cx, "ses_sends")[0][0::2] == ("mid-77", "order-confirm")
    out = capsys.readouterr().out
    assert "[ses] sent tag=order-confirm id=mid-77" in out
    assert "@" not in out
    _no_address_in(cx)


def test_prechecked_send_records_by_default(ses_on, tmp_path,
                                                                   monkeypatch):
    path = str(tmp_path / "log.db")
    _db(path).close()
    monkeypatch.setattr(ses_mail, "_default_record_connect", lambda: sqlite3.connect(path))
    ses_mail.send(None, ADDR, "Hi", "Body", marketing=True, client=FakeSES(),
                  prechecked=True)
    tag = sqlite3.connect(path).execute("SELECT sender_tag FROM ses_sends").fetchone()[0]
    assert tag == "test_ses_feedback.test_prechecked_send_records_by_default"


def test_send_bulk_records_its_callers_name_and_an_explicit_tag(ses_on, tmp_path,
                                                               monkeypatch, capsys):
    path = str(tmp_path / "inbox.db")
    _db(path).close()
    monkeypatch.setattr(inbox, "_db_path", lambda: path)
    monkeypatch.setattr(inbox, "_is_undeliverable", lambda e: False)
    fake = FakeSES(ids=("mid-a", "mid-b"))
    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=fake, **k))

    def portal_welcome():
        return inbox.send_bulk(ADDR, "Your portal", "Hello")
    assert portal_welcome()["via"] == "ses"
    inbox.send_bulk(ADDR, "News", "Hello", unsubscribe_scope="global",
                    sender_tag="newsletter")
    rows = dict(sqlite3.connect(path).execute(
        "SELECT ses_message_id, sender_tag FROM ses_sends").fetchall())
    assert rows == {"mid-a": "test_ses_feedback.portal_welcome", "mid-b": "newsletter"}
    assert "@" not in capsys.readouterr().out


def test_deliver_with_explicit_tag(ses_on, tmp_path, monkeypatch):
    path = str(tmp_path / "log.db")
    _db(path).close()
    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=FakeSES(), **k))
    out = ses_mail.deliver(lambda: sqlite3.connect(path), ADDR, "s", "b",
                           marketing=False, sender_tag="supplement-review")
    assert out == ("ses", "mid-77")
    cx = sqlite3.connect(path)
    assert cx.execute("SELECT sender_tag FROM ses_sends").fetchall() == [("supplement-review",)]
    _no_address_in(cx)


def test_a_failed_record_never_stops_a_send(ses_on, monkeypatch):
    monkeypatch.setattr(ses_trace, "init_tables", lambda c: 1 / 0)
    cx = _db()
    r = ses_mail.send(cx, ADDR, "Hi", "Body", marketing=False, client=FakeSES())
    assert r == {"sent": True, "message_id": "mid-77"}


def test_end_to_end_send_then_complaint_names_the_sender(ses_on):
    cx = _db()
    ses_mail.send(cx, ADDR, "Kloud Mat steps", "Body", marketing=False, client=FakeSES(),
                  sender_tag="kloud-mat")
    se.apply_event(cx, _complaint(mid="mid-77", subject="Kloud Mat steps"))
    s = ses_trace.summary(cx, 28)
    assert s["by_kind"] == {"complaint": 1}
    assert s["groups"] == [{"kind": "complaint", "sub_type": "abuse",
                            "sender_tag": "kloud-mat", "count": 1}]
    assert s["subjects"][0]["subject"] == "Kloud Mat steps"
    assert s["sends_by_tag"] == {"kloud-mat": 1}
    assert "@" not in json.dumps(s)


# ── console API ─────────────────────────────────────────────────────────────────

def _app(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        import app as appmod
        importlib.reload(appmod)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"app not importable: {e}")
    path = str(tmp_path / "log.db")
    cx = _db(path)
    ses_trace.record_send(cx, "mid-2", "weekly-live")
    se.apply_event(cx, _complaint())
    se.apply_event(cx, _complaint(mid="mid-3", fid="fb-3"))
    cx.close()
    monkeypatch.setattr(appmod, "LOG_DB", path, raising=False)
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "test-secret")
    appmod.app.config["TESTING"] = True
    return appmod, appmod.app.test_client()


def test_api_returns_counts_and_no_address(tmp_path, monkeypatch):
    _, c = _app(tmp_path, monkeypatch)
    r = c.get("/api/console/ses-feedback?days=7", headers={"X-Console-Key": "test-secret"})
    assert r.status_code == 200, r.data
    body = r.get_json()
    assert body["ok"] and body["days"] == 7
    assert body["by_kind"] == {"complaint": 2}
    assert {(g["sender_tag"], g["count"]) for g in body["groups"]} == {("weekly-live", 1),
                                                                       ("unknown", 1)}
    assert sorted((x["subject"], x["sender_tag"], x["count"]) for x in body["subjects"]) \
        == [("Weekly live: Thursday", "unknown", 1), ("Weekly live: Thursday", "weekly-live", 1)]
    assert "@" not in r.get_data(as_text=True)


def test_api_is_owner_only(tmp_path, monkeypatch):
    appmod, c = _app(tmp_path, monkeypatch)
    assert c.get("/api/console/ses-feedback").status_code == 401
    assert c.get("/api/console/ses-feedback",
                 headers={"X-Console-Key": "wrong"}).status_code == 401
    # No secret configured fails closed, unlike _portal_console_ok.
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "")
    import dashboard as _dash
    monkeypatch.setattr(_dash, "CONSOLE_SECRET", "")
    assert c.get("/api/console/ses-feedback").status_code == 401


# ── Postgres: production's backend ──────────────────────────────────────────────

PG_DSN = os.environ.get("BIOFIELD_PG_TEST_DSN")
pg_only = pytest.mark.skipif(not PG_DSN, reason="BIOFIELD_PG_TEST_DSN not set")


@pytest.fixture
def pg(monkeypatch):
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", PG_DSN)
    from dashboard import db
    with db.connect("unused") as cx:
        assert db.backend_of(cx) == "postgres"
        for t in ("ses_feedback", "ses_sends", "email_suppression", "people"):
            cx.execute(f"DROP TABLE IF EXISTS {t}")
        es.init_table(cx)
        cx.execute("CREATE TABLE people (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY, "
                   "email TEXT, tags TEXT DEFAULT '[]')")
        cx.commit()
        yield cx


@pg_only
def test_pg_send_complaint_and_summary(pg):
    ses_trace.record_send(pg, "mid-2", "weekly-live")
    pg.commit()
    out = se.apply_event(pg, _complaint())
    assert out["blocked"] == 1 and out["feedback"] == 1
    assert se.apply_event(pg, _complaint())["feedback"] == 0
    s = ses_trace.summary(pg, 28)
    assert s["groups"] == [{"kind": "complaint", "sub_type": "abuse",
                            "sender_tag": "weekly-live", "count": 1}]
    assert s["sends_by_tag"] == {"weekly-live": 1}
    _no_address_in(pg)


@pg_only
def test_pg_feedback_failure_does_not_poison_the_block(pg):
    """A failed statement inside the savepoint would abort a Postgres transaction and
    lose the block on commit. It rolls back to the savepoint instead."""
    ses_trace.init_tables(pg)
    pg.commit()

    class Failing:
        def __init__(self, c):
            self.c = c

        def execute(self, sql, params=()):
            if sql.startswith("INSERT INTO ses_feedback"):
                return self.c.execute("INSERT INTO no_such_table VALUES (1)")
            return self.c.execute(sql, params)

        def commit(self):
            self.c.commit()

    out = se.apply_event(Failing(pg), _complaint())
    assert out["blocked"] == 1 and out["feedback"] == 0
    from dashboard import db
    with db.connect("unused") as other:
        assert es.suppression_reason(other, ADDR.lower()) == "complaint"
        assert other.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 0
