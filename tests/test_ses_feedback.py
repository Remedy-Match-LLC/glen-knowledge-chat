"""Every SES bounce and complaint traces to the app sender that produced it.

ses_mail records (message id, sender tag, subject template) at send time, on a
connection of its own. ses_events writes one ses_feedback row per bounce and
complaint. The owner console joins the two by message id at read time and returns
counts only. No recipient address is stored or returned, a personalised subject is
never stored, and a failed trace write never stops the address being blocked.
"""
import datetime
import importlib
import json
import os
import sqlite3
import sys
import threading
import time
import types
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


@pytest.fixture(autouse=True)
def fresh_trace_state(monkeypatch):
    monkeypatch.setattr(ses_trace, "_PG_READY", False)
    monkeypatch.setattr(ses_trace, "_LAST_PRUNE", 0.0)


# ── feedback rows ───────────────────────────────────────────────────────────────

def test_complaint_row_has_template_subject_and_joined_tag():
    cx = _db()
    ses_trace.record_send(cx, "mid-2", "weekly_live_invitation._ses_send_one",
                          "Weekly live: {{day}}")
    out = se.apply_event(cx, _complaint())
    assert out["blocked"] == 1 and out["feedback"] == 1
    row = cx.execute("SELECT kind, sub_type, ses_message_id, subject, sender_tag "
                     "FROM ses_feedback").fetchall()
    assert row == [("complaint", "abuse", "mid-2", "Weekly live: {{day}}",
                    "weekly_live_invitation._ses_send_one")]
    _no_address_in(cx)


def test_a_personalised_subject_is_never_stored_without_a_template():
    """SES reports the subject as sent, first name and all. With no template the
    subject is left empty and only the tag is kept."""
    cx = _db()
    ses_trace.record_send(cx, "mid-2", "app._send_new_scan_email")
    se.apply_event(cx, _complaint(subject="For Jane Doe"))
    assert cx.execute("SELECT subject, sender_tag FROM ses_feedback").fetchall() == \
        [(None, "app._send_new_scan_email")]
    assert "Jane" not in json.dumps(ses_trace.summary(cx))


def test_permanent_and_transient_bounces_both_write_a_row():
    cx = _db()
    ses_trace.record_send(cx, "mid-1", "app._send_new_scan_email")
    se.apply_event(cx, _bounce())
    out = se.apply_event(cx, _bounce(mid="mid-9", btype="Transient", fid="fb-9"))
    assert out["blocked"] == 0 and out["feedback"] == 1
    rows = cx.execute("SELECT kind, sub_type, sender_tag FROM ses_feedback ORDER BY id").fetchall()
    assert rows == [("bounce", "permanent-general", "app._send_new_scan_email"),
                    ("bounce", "transient-general", "unknown")]
    # The transient bounce still blocks nothing.
    assert es.suppression_reason(cx, ADDR.lower()) == "hard"
    _no_address_in(cx)


def test_template_is_truncated_and_replay_writes_nothing():
    cx = _db()
    ses_trace.record_send(cx, "mid-1", "t", "x" * 500)
    ev = _bounce()
    se.apply_event(cx, ev)
    assert se.apply_event(cx, ev)["feedback"] == 0
    (subj,), = cx.execute("SELECT subject FROM ses_feedback").fetchall()
    assert len(subj) == ses_trace.SUBJECT_MAX


# ── addresses scrubbed from subjects and tags ───────────────────────────────────

def test_an_address_in_the_subject_template_is_scrubbed():
    cx = _db()
    ses_trace.record_send(cx, "mid-2", "t", f"Your order, {ADDR} (copy to a.b+c@x.co)")
    se.apply_event(cx, _complaint())
    assert cx.execute("SELECT subject_template FROM ses_sends").fetchone()[0] == \
        "Your order, <addr> (copy to <addr>)"
    assert cx.execute("SELECT subject FROM ses_feedback").fetchone()[0] == \
        "Your order, <addr> (copy to <addr>)"
    _no_address_in(cx)


def test_an_address_in_the_tag_is_scrubbed_and_the_tag_is_restricted(ses_on, rec, capsys):
    ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                  prechecked=True, sender_tag=f"Promo for {ADDR}!")
    cx = sqlite3.connect(rec)
    (tag,), = cx.execute("SELECT sender_tag FROM ses_sends").fetchall()
    assert tag == "promo-for-addr"
    assert set(tag) <= set("abcdefghijklmnopqrstuvwxyz0123456789:._-")
    assert "@" not in capsys.readouterr().out
    _no_address_in(cx)


def test_summary_scrubs_on_the_way_out_too():
    """A row written by older code, or by hand, still never reaches the API raw."""
    cx = _db()
    ses_trace.init_tables(cx)
    cx.execute("INSERT INTO ses_feedback (received_at, kind, sub_type, subject, sender_tag) "
               "VALUES (?, 'complaint', 'abuse', ?, ?)",
               (ses_trace._now(), f"Hi {ADDR}", f"tag {ADDR}"))
    out = json.dumps(ses_trace.summary(cx))
    assert "@" not in out and "<addr>" in out


# ── a malformed event never undoes the block ────────────────────────────────────

@pytest.mark.parametrize("mutate", [
    lambda e: e.update(mail="not a dict"),
    lambda e: e["mail"].update(commonHeaders=["not", "a", "dict"]),
    lambda e: e["bounce"].update(bounceSubType={"not": "a string"}),
    lambda e: e["bounce"].update(feedbackId=12345),
], ids=["mail", "commonHeaders", "bounceSubType", "feedbackId"])
def test_malformed_fields_never_stop_the_block(tmp_path, mutate):
    path = str(tmp_path / "log.db")
    cx = _db(path)
    ev = _bounce()
    mutate(ev)
    out = se.apply_event(cx, ev)
    assert out["blocked"] == 1
    assert es.suppression_reason(sqlite3.connect(path), ADDR.lower()) == "hard"


def test_a_feedback_parse_failure_is_swallowed(monkeypatch, tmp_path):
    path = str(tmp_path / "log.db")
    cx = _db(path)
    monkeypatch.setattr(ses_trace, "_feedback_fields", lambda e: 1 / 0)
    out = se.apply_event(cx, _complaint())
    assert out["blocked"] == 1 and out["feedback"] == 0
    assert es.suppression_reason(sqlite3.connect(path), ADDR.lower()) == "complaint"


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


def test_feedback_failure_rolls_back_only_to_its_savepoint(tmp_path):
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


# ── replay across processes ─────────────────────────────────────────────────────

def test_replay_from_a_second_connection_writes_nothing(tmp_path):
    """The unique index decides, not a SELECT: two connections stand in for two
    worker processes."""
    path = str(tmp_path / "log.db")
    a, b = _db(path), sqlite3.connect(path)
    assert ses_trace.record_feedback(a, _complaint()) is True
    a.commit()
    assert ses_trace.record_feedback(b, _complaint()) is False
    b.commit()
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 1


def test_an_event_without_feedback_id_gets_a_derived_key():
    cx = _db()
    ev = _complaint(fid=None)
    del ev["complaint"]["feedbackId"]
    ev["complaint"]["timestamp"] = "2026-12-08T10:00:00.000Z"
    assert ses_trace.record_feedback(cx, ev) is True
    assert ses_trace.record_feedback(cx, ev) is False
    ev2 = json.loads(json.dumps(ev))
    ev2["complaint"]["timestamp"] = "2026-12-08T11:00:00.000Z"
    assert ses_trace.record_feedback(cx, ev2) is True
    keys = [r[0] for r in cx.execute("SELECT feedback_id FROM ses_feedback ORDER BY id")]
    assert keys == ["mid-2:complaint:2026-12-08T10:00:00.000Z",
                    "mid-2:complaint:2026-12-08T11:00:00.000Z"]


# ── late attribution, indexes, prune ────────────────────────────────────────────

def test_a_bounce_before_its_send_row_is_attributed_at_read_time():
    cx = _db()
    se.apply_event(cx, _bounce())
    assert cx.execute("SELECT sender_tag FROM ses_feedback").fetchone()[0] == "unknown"
    ses_trace.record_send(cx, "mid-1", "late-sender", "Your scan is ready")
    s = ses_trace.summary(cx)
    assert s["groups"] == [{"kind": "bounce", "sub_type": "permanent-general",
                            "sender_tag": "late-sender", "count": 1}]
    assert s["subjects"][0]["subject"] == "Your scan is ready"


def test_the_filtered_columns_are_indexed():
    cx = _db()
    ses_trace.init_tables(cx)
    idx = {}
    for table in ("ses_feedback", "ses_sends"):
        for _, name, unique, *_ in cx.execute(f"PRAGMA index_list({table})").fetchall():
            cols = [r[2] for r in cx.execute(f"PRAGMA index_info({name})").fetchall()]
            idx[(table, tuple(cols))] = unique
    assert idx[("ses_feedback", ("feedback_id",))] == 1
    assert ("ses_feedback", ("received_at",)) in idx
    assert ("ses_feedback", ("ses_message_id",)) in idx
    assert ("ses_sends", ("sent_at",)) in idx
    assert ("ses_sends", ("ses_message_id",)) in idx       # the primary key


def test_prune_runs_from_the_read_at_most_once_a_day():
    cx = _db()
    ses_trace.init_tables(cx)
    old = ses_trace._now(ses_trace.RETAIN_DAYS + 1)
    keep = ses_trace._now(ses_trace.RETAIN_DAYS - 1)
    cx.execute("INSERT INTO ses_sends VALUES ('old', ?, 't', NULL)", (old,))
    cx.execute("INSERT INTO ses_sends VALUES ('keep', ?, 't', NULL)", (keep,))
    cx.execute("INSERT INTO ses_feedback (received_at, kind) VALUES (?, 'bounce')", (old,))
    ses_trace.summary(cx)
    assert [r[0] for r in cx.execute("SELECT ses_message_id FROM ses_sends")] == ["keep"]
    assert cx.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 0
    cx.execute("INSERT INTO ses_sends VALUES ('old2', ?, 't', NULL)", (old,))
    ses_trace.summary(cx)
    assert cx.execute("SELECT COUNT(*) FROM ses_sends WHERE ses_message_id='old2'").fetchone()[0] == 1


# ── send records the tag, on its own connection ─────────────────────────────────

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


@pytest.fixture
def rec(tmp_path, monkeypatch):
    """The trace database, opened fresh for each record as in production."""
    path = str(tmp_path / "trace.db")
    _db(path).close()
    monkeypatch.setattr(ses_mail, "_default_record_connect", lambda: sqlite3.connect(path))
    monkeypatch.setattr(ses_mail, "_app_db_lock", lambda: None)
    return path


def test_send_records_the_explicit_tag_and_logs_no_address(ses_on, rec, capsys):
    cx = _db()
    r = ses_mail.send(cx, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                      sender_tag="order-confirm")
    assert r["sent"]
    assert sqlite3.connect(rec).execute("SELECT ses_message_id, sender_tag FROM ses_sends"
                                        ).fetchall() == [("mid-77", "order-confirm")]
    out = capsys.readouterr().out
    assert "[ses] sent tag=order-confirm id=mid-77" in out
    assert "@" not in out


def test_prechecked_send_records_the_callers_name(ses_on, rec):
    ses_mail.send(None, ADDR, "Hi", "Body", marketing=True, client=FakeSES(),
                  prechecked=True)
    tag = sqlite3.connect(rec).execute("SELECT sender_tag FROM ses_sends").fetchone()[0]
    assert tag == "test_ses_feedback.test_prechecked_send_records_the_callers_name"


def test_send_bulk_records_its_callers_name_and_an_explicit_tag(ses_on, rec, tmp_path,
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
    rows = dict(sqlite3.connect(rec).execute(
        "SELECT ses_message_id, sender_tag FROM ses_sends").fetchall())
    assert rows == {"mid-a": "test_ses_feedback.portal_welcome", "mid-b": "newsletter"}
    assert "@" not in capsys.readouterr().out


class _LentSpy:
    """A caller's open connection, lent to deliver. Records every statement."""

    def __init__(self, cx):
        self.cx, self.sql = cx, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=()):
        self.sql.append(sql)
        return self.cx.execute(sql, params)

    def commit(self):
        self.cx.commit()

    def rollback(self):
        self.cx.rollback()


def test_deliver_never_writes_the_trace_on_a_lent_connection(ses_on, rec, tmp_path,
                                                             monkeypatch):
    """The caller rolls back after the send, as the sequence runner, the CNS watcher
    and supplement review do. The trace row is on its own connection and survives."""
    caller = _db(str(tmp_path / "caller.db"))
    spy = _LentSpy(caller)
    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=FakeSES(), **k))
    out = ses_mail.deliver(lambda: spy, ADDR, "s", "b", marketing=False,
                           sender_tag="supplement-review")
    spy.rollback()
    assert out == ("ses", "mid-77")
    assert not any("ses_sends" in s or "SAVEPOINT" in s for s in spy.sql), spy.sql
    cx = sqlite3.connect(rec)
    assert cx.execute("SELECT sender_tag FROM ses_sends").fetchall() == [("supplement-review",)]
    _no_address_in(cx)


def test_a_failed_record_never_stops_a_send(ses_on, rec, monkeypatch):
    monkeypatch.setattr(ses_trace, "init_tables", lambda c: 1 / 0)
    r = ses_mail.send(_db(), ADDR, "Hi", "Body", marketing=False, client=FakeSES())
    assert r == {"sent": True, "message_id": "mid-77"}


def test_end_to_end_send_then_complaint_names_the_sender(ses_on, rec):
    ses_mail.send(_db(), ADDR, "Kloud Mat steps", "Body", marketing=False, client=FakeSES(),
                  sender_tag="kloud-mat", subject_template="Kloud Mat steps")
    cx = _db(rec)
    se.apply_event(cx, _complaint(mid="mid-77", subject="Kloud Mat steps"))
    s = ses_trace.summary(cx, 28)
    assert s["by_kind"] == {"complaint": 1}
    assert s["groups"] == [{"kind": "complaint", "sub_type": "abuse",
                            "sender_tag": "kloud-mat", "count": 1}]
    assert s["subjects"][0]["subject"] == "Kloud Mat steps"
    assert s["sends_by_tag"] == {"kloud-mat": 1}
    assert "@" not in json.dumps(s)


def test_the_sequence_runner_records_its_unpersonalised_subject(ses_on, rec, tmp_path,
                                                                monkeypatch):
    from dashboard import db, sequences
    from scripts import sequence_runner as sr
    importlib.reload(sr)
    monkeypatch.setattr(sr, "_UNDER_TEST", False, raising=False)
    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, **{**k, "client": FakeSES()}))
    c = db.connect(str(tmp_path / "seq.db"))
    sequences.init_tables(c)
    es.init_table(c)
    sequences.upsert(c, slug="nurture", name="Nurture", trigger_kind="manual",
                     steps=[{"step_no": 1, "subject": "For {{first_name}}",
                             "body_md": "Aloha {{first_name}}", "delay_days": 0}])
    sequences.set_active(c, "nurture", True)
    now = datetime.datetime(2026, 9, 1, 12, 0, 0)
    sequences.enroll(c, "nurture", "a@b.com", enrolled_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"))
    assert sr.run_once(c, now=now)["sent"] == 1
    assert sqlite3.connect(rec).execute(
        "SELECT sender_tag, subject_template FROM ses_sends").fetchall() == \
        [("sequence:nurture", "For {{first_name}}")]


# ── the default connection, and never waiting on a lock ─────────────────────────

@pytest.fixture
def real_default(tmp_path, monkeypatch):
    """_default_record_connect itself. Each test calls _outside_pytest() in its body:
    pytest sets PYTEST_CURRENT_TEST again for the call phase."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DB_BACKEND", "sqlite")
    path = tmp_path / "chat_log.db"
    cx = _db(str(path))
    ses_trace.init_tables(cx)
    cx.commit()
    cx.close()
    return path


def _outside_pytest(monkeypatch):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)


def test_default_record_connect_writes_data_dir_chat_log(ses_on, real_default, monkeypatch):
    _outside_pytest(monkeypatch)
    monkeypatch.setattr(ses_mail, "_app_db_lock", lambda: None)
    ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                  prechecked=True, sender_tag="weekly-live")
    assert sqlite3.connect(str(real_default)).execute(
        "SELECT ses_message_id, sender_tag FROM ses_sends").fetchall() == [("mid-77", "weekly-live")]


def test_a_held_app_lock_skips_the_trace_without_waiting(ses_on, real_default, monkeypatch):
    _outside_pytest(monkeypatch)
    lock = threading.Lock()
    lock.acquire()
    monkeypatch.setitem(sys.modules, "app", types.SimpleNamespace(_db_lock=lock))
    t = time.monotonic()
    r = ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                      prechecked=True, sender_tag="x")
    assert r["sent"] and time.monotonic() - t < 1.0
    assert sqlite3.connect(str(real_default)).execute(
        "SELECT COUNT(*) FROM ses_sends").fetchone()[0] == 0
    lock.release()
    ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                  prechecked=True, sender_tag="x")
    assert sqlite3.connect(str(real_default)).execute(
        "SELECT COUNT(*) FROM ses_sends").fetchone()[0] == 1


def test_a_locked_sqlite_file_skips_the_trace_in_well_under_5s(ses_on, real_default,
                                                               monkeypatch):
    _outside_pytest(monkeypatch)
    monkeypatch.setattr(ses_mail, "_app_db_lock", lambda: None)
    blocker = sqlite3.connect(str(real_default), isolation_level=None)
    blocker.execute("BEGIN EXCLUSIVE")   # even a read waits on the busy timeout
    t = time.monotonic()
    r = ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                      prechecked=True, sender_tag="x")
    took = time.monotonic() - t
    blocker.execute("ROLLBACK")
    assert r["sent"] and took < 1.5, took
    assert sqlite3.connect(str(real_default)).execute(
        "SELECT COUNT(*) FROM ses_sends").fetchone()[0] == 0


# ── review round 3 ──────────────────────────────────────────────────────────────

def test_send_never_stores_the_personalised_subject(ses_on, rec):
    """M09: through send() itself, not record_send. No template, no subject."""
    ses_mail.send(_db(), ADDR, "For Jane Doe", "Body", marketing=False, client=FakeSES(),
                  sender_tag="t")
    cx = sqlite3.connect(rec)
    assert cx.execute("SELECT subject_template FROM ses_sends").fetchall() == [(None,)]
    se.apply_event(_db(rec), _complaint(mid="mid-77", subject="For Jane Doe"))
    assert "Jane" not in json.dumps(ses_trace.summary(sqlite3.connect(rec)))


class _SpyConn:
    """A trace connection that records the order of commit and close."""

    def __init__(self, path, log):
        self.c, self.log = sqlite3.connect(path), log

    def execute(self, sql, params=()):
        return self.c.execute(sql, params)

    def commit(self):
        self.log.append("commit")
        self.c.commit()

    def close(self):
        self.log.append("close")
        self.c.close()


def test_record_sent_commits_its_own_connection_before_closing(ses_on, rec, monkeypatch):
    """M19: without the commit, every send row is lost on Postgres. CI has no Postgres,
    so the order is asserted on a spy."""
    log = []
    monkeypatch.setattr(ses_mail, "_default_record_connect", lambda: _SpyConn(rec, log))
    ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                  prechecked=True, sender_tag="t")
    assert log == ["commit", "close"]
    assert sqlite3.connect(rec).execute("SELECT COUNT(*) FROM ses_sends").fetchone()[0] == 1


@pytest.mark.parametrize("where", ["connect", "record_sent"])
def test_a_trace_failure_never_changes_the_send_outcome(ses_on, rec, tmp_path, monkeypatch,
                                                        where):
    """M20: SES has the message. A trace failure at either layer must leave send()
    reporting it sent and deliver returning ("ses", mid)."""
    def boom(*a, **k):
        raise RuntimeError("trace down")
    if where == "connect":
        monkeypatch.setattr(ses_mail, "_default_record_connect", boom)   # inner catch
    else:
        monkeypatch.setattr(ses_mail, "_record_sent", boom)              # send()'s catch
    assert ses_mail.send(None, ADDR, "Hi", "Body", marketing=False, client=FakeSES(),
                         prechecked=True) == {"sent": True, "message_id": "mid-77"}
    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=FakeSES(), **k))
    path = str(tmp_path / "caller.db")
    _db(path).close()
    assert ses_mail.deliver(lambda: sqlite3.connect(path), ADDR, "s", "b",
                            marketing=False) == ("ses", "mid-77")


def test_rows_outside_the_window_are_not_counted():
    """M39."""
    cx = _db()
    ses_trace.init_tables(cx)
    cx.execute("INSERT INTO ses_feedback (received_at, kind, sub_type, sender_tag) "
               "VALUES (?, 'complaint', 'abuse', 'old')", (ses_trace._now(40),))
    cx.execute("INSERT INTO ses_feedback (received_at, kind, sub_type, sender_tag) "
               "VALUES (?, 'complaint', 'abuse', 'new')", (ses_trace._now(),))
    cx.execute("INSERT INTO ses_sends VALUES ('s-old', ?, 'old', NULL)", (ses_trace._now(40),))
    cx.execute("INSERT INTO ses_sends VALUES ('s-new', ?, 'new', NULL)", (ses_trace._now(),))
    s = ses_trace.summary(cx, 28)
    assert s["by_kind"] == {"complaint": 1}
    assert [g["sender_tag"] for g in s["groups"]] == ["new"]
    assert s["sends_by_tag"] == {"new": 1}


def test_retention_is_180_days():
    """M37: literal dates, so a shorter retention cannot pass by moving with the
    constant."""
    assert ses_trace.RETAIN_DAYS == 180
    cx = _db()
    ses_trace.init_tables(cx)
    now = datetime.datetime.now(datetime.timezone.utc)
    fmt = lambda d: (now - datetime.timedelta(days=d)).strftime("%Y-%m-%d %H:%M:%S")  # noqa: E731
    cx.execute("INSERT INTO ses_sends VALUES ('d100', ?, 't', NULL)", (fmt(100),))
    cx.execute("INSERT INTO ses_sends VALUES ('d179', ?, 't', NULL)", (fmt(179),))
    cx.execute("INSERT INTO ses_sends VALUES ('d181', ?, 't', NULL)", (fmt(181),))
    ses_trace.prune(cx)
    assert sorted(r[0] for r in cx.execute("SELECT ses_message_id FROM ses_sends")) == \
        ["d100", "d179"]


def _old_send(cx, mid):
    cx.execute("INSERT INTO ses_sends VALUES (?, ?, 't', NULL)",
               (mid, ses_trace._now(ses_trace.RETAIN_DAYS + 5)))


def _has(cx, mid):
    return cx.execute("SELECT COUNT(*) FROM ses_sends WHERE ses_message_id=?",
                      (mid,)).fetchone()[0] == 1


def test_the_prune_runs_again_after_a_day(monkeypatch):
    """M40, first half: a successful prune, then a day on the clock, then another."""
    clock = [1_000_000_000.0]
    monkeypatch.setattr(ses_trace, "time", types.SimpleNamespace(time=lambda: clock[0]))
    cx = _db()
    ses_trace.init_tables(cx)
    _old_send(cx, "old")
    ses_trace.summary(cx)
    assert not _has(cx, "old")
    _old_send(cx, "old2")
    clock[0] += 3600
    ses_trace.summary(cx)
    assert _has(cx, "old2")                     # not again within the day
    clock[0] += 86400
    ses_trace.summary(cx)
    assert not _has(cx, "old2")                 # again once the day is up


def test_record_sent_itself_never_raises(monkeypatch):
    """M20, inner layer alone: send() has its own catch, so test this one directly."""
    def boom():
        raise RuntimeError("trace down")
    monkeypatch.setattr(ses_mail, "_default_record_connect", boom)
    monkeypatch.setattr(ses_mail, "_app_db_lock", lambda: None)
    assert ses_mail._record_sent("mid-1", "t") is None


def test_a_failed_prune_is_retried_on_the_next_read(monkeypatch):
    """M40, second half."""
    cx = _db()
    ses_trace.init_tables(cx)
    _old_send(cx, "old")
    real, calls = ses_trace.prune, []

    def flaky(c, days=ses_trace.RETAIN_DAYS):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real(c, days)
    monkeypatch.setattr(ses_trace, "prune", flaky)
    ses_trace.summary(cx)
    assert _has(cx, "old")
    ses_trace.summary(cx)
    assert not _has(cx, "old") and len(calls) == 2


class _PgOnSqlite:
    """SQLite standing in for Postgres, so the once-per-process DDL flag is used.
    SQLite rolls back DDL to a savepoint just as Postgres does."""
    backend = "postgres"

    def __init__(self, c, fail_first_insert):
        self.c, self.fail = c, fail_first_insert

    def execute(self, sql, params=()):
        if self.fail and sql.startswith("INSERT INTO ses_feedback"):
            self.fail = False
            raise sqlite3.OperationalError("first write fails")
        return self.c.execute(sql, params)

    def commit(self):
        self.c.commit()


def test_a_failed_first_write_runs_the_ddl_again(monkeypatch):
    """M07: the failed write rolled the new tables back. The next write must create
    them again, not trust the flag."""
    cx = _PgOnSqlite(_db(), fail_first_insert=True)
    assert ses_trace.record_feedback(cx, _complaint()) is False
    assert cx.c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='ses_feedback'"
                        ).fetchone()[0] == 0
    assert ses_trace.record_feedback(cx, _complaint()) is True
    assert cx.c.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 1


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
    ses_trace.record_send(cx, "mid-2", "weekly-live", "Weekly live: {{day}}")
    se.apply_event(cx, _complaint())
    se.apply_event(cx, _complaint(mid="mid-3", fid="fb-3"))
    cx.commit()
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
    assert sorted((str(x["subject"]), x["sender_tag"], x["count"]) for x in body["subjects"]) \
        == [("None", "unknown", 1), ("Weekly live: {{day}}", "weekly-live", 1)]
    assert "@" not in r.get_data(as_text=True)


def test_api_caps_days_at_the_retention(tmp_path, monkeypatch):
    _, c = _app(tmp_path, monkeypatch)
    r = c.get("/api/console/ses-feedback?days=365", headers={"X-Console-Key": "test-secret"})
    assert r.status_code == 200 and r.get_json()["days"] == 180
    assert ses_trace.summary(_db(), 365)["days"] == 180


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
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", PG_DSN)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    from dashboard import db
    path = str(tmp_path / "chat_log.db")       # the schema the default connection uses
    with db.connect(path) as cx:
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
        backend = "postgres"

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
    with db.connect(os.environ["DATA_DIR"] + "/chat_log.db") as other:
        assert es.suppression_reason(other, ADDR.lower()) == "complaint"
        assert other.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 0


@pg_only
def test_pg_a_lent_connection_then_rollback_keeps_the_send_row(pg, ses_on, monkeypatch):
    """Review round 1 #1: the row used to ride the caller's transaction and vanish."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    class Lent:
        def __enter__(self):
            return pg

        def __exit__(self, *exc):
            return False

    real = ses_mail.send
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=FakeSES(), **k))
    pg.execute("INSERT INTO people (email) VALUES ('claim-row')")   # the caller's open work
    out = ses_mail.deliver(lambda: Lent(), ADDR, "s", "b", marketing=False,
                           sender_tag="sequence:nurture")
    pg.rollback()
    assert out == ("ses", "mid-77")
    from dashboard import db
    with db.connect(os.environ["DATA_DIR"] + "/chat_log.db") as other:
        assert [tuple(r) for r in other.execute("SELECT sender_tag FROM ses_sends")] == \
            [("sequence:nurture",)]
        assert other.execute("SELECT COUNT(*) FROM people").fetchone()[0] == 0


@pg_only
def test_pg_replay_is_refused_by_the_index(pg):
    assert ses_trace.record_feedback(pg, _complaint()) is True
    pg.commit()
    from dashboard import db
    with db.connect(os.environ["DATA_DIR"] + "/chat_log.db") as other:
        assert ses_trace.record_feedback(other, _complaint()) is False
        assert other.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 1


@pg_only
def test_pg_a_failed_first_write_on_a_fresh_schema_recovers(pg):
    """M07 on real Postgres: no trace tables yet, the first insert fails and rolls the
    new tables back; the second write must create them again."""
    class FailFirst:
        backend = "postgres"

        def __init__(self, c):
            self.c, self.fail = c, True

        def execute(self, sql, params=()):
            if self.fail and sql.startswith("INSERT INTO ses_feedback"):
                self.fail = False
                return self.c.execute("INSERT INTO no_such_table VALUES (1)")
            return self.c.execute(sql, params)

        def commit(self):
            self.c.commit()

    cx = FailFirst(pg)
    assert ses_trace.record_feedback(cx, _complaint()) is False
    assert ses_trace.record_feedback(cx, _complaint()) is True
    pg.commit()
    assert pg.execute("SELECT COUNT(*) FROM ses_feedback").fetchone()[0] == 1
