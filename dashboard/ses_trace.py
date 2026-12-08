"""Which app sender produced each SES complaint and bounce.

Two tables, neither holding a recipient address or a body:
  ses_sends     one row per message SES accepted: its message id and the sender tag
  ses_feedback  one row per bounce (permanent or transient) and complaint, with the
                message's subject and the tag joined from ses_sends by message id

Every write here is best effort and runs inside a savepoint. A failure rolls back to
the savepoint only, so on Postgres the caller's transaction is never left aborted and
the suppression rows written before it still commit.

Times are UTC text 'YYYY-MM-DD HH:MM:SS', written by Python, so the string comparison
in summary() behaves the same on SQLite and Postgres.
"""
from __future__ import annotations

import datetime
import os
import sys

SUBJECT_MAX = 200
TAG_MAX = 64
UNKNOWN = "unknown"

# Frames that only pass a send through. The tag names whoever called them.
_PASS_THROUGH = frozenset({"send_bulk", "<lambda>"})
_HERE = {os.path.abspath(__file__)}


def _now(delta_days: float = 0) -> str:
    t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=delta_days)
    return t.strftime("%Y-%m-%d %H:%M:%S")


def init_tables(cx) -> None:
    cx.execute("""CREATE TABLE IF NOT EXISTS ses_sends (
        ses_message_id TEXT PRIMARY KEY, sent_at TEXT, sender_tag TEXT)""")
    cx.execute("""CREATE TABLE IF NOT EXISTS ses_feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT, kind TEXT,
        sub_type TEXT, ses_message_id TEXT, subject TEXT, sender_tag TEXT,
        feedback_id TEXT)""")


def clean_tag(tag) -> str:
    tag = " ".join(str(tag or "").split())[:TAG_MAX]
    return tag or UNKNOWN


def caller_tag(skip_files=(), default=None) -> str:
    """'<file stem>.<function>' of the first frame outside the sender modules and the
    pass-through wrappers. Uses code names only, never argument values."""
    skip = _HERE | {os.path.abspath(f) for f in skip_files}
    try:
        f = sys._getframe(1)
        while f is not None:
            code = f.f_code
            if os.path.abspath(code.co_filename) not in skip \
                    and code.co_name not in _PASS_THROUGH:
                stem = os.path.splitext(os.path.basename(code.co_filename))[0]
                return clean_tag(f"{stem}.{code.co_name}")
            f = f.f_back
    except Exception:
        pass
    return clean_tag(default)


class _Savepoint:
    """SAVEPOINT on entry; RELEASE on success; ROLLBACK TO and swallow on failure.
    Exceptions inside are reported by type only, so no address can reach the log."""

    def __init__(self, cx, name, label):
        self.cx, self.name, self.label = cx, name, label
        self.ok = False

    def __enter__(self):
        self.cx.execute(f"SAVEPOINT {self.name}")
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.cx.execute(f"RELEASE SAVEPOINT {self.name}")
            self.ok = True
            return False
        try:
            self.cx.execute(f"ROLLBACK TO SAVEPOINT {self.name}")
            self.cx.execute(f"RELEASE SAVEPOINT {self.name}")
        except Exception:
            pass
        print(f"[ses-trace] {self.label} not recorded: {exc_type.__name__}", flush=True)
        return True


def record_send(cx, message_id, sender_tag) -> bool:
    """One ses_sends row. Never raises. Does not commit: the caller's commit (or the
    connection's context exit) does."""
    if not message_id:
        return False
    try:
        with _Savepoint(cx, "ses_trace_send", "send") as sp:
            init_tables(cx)
            cx.execute("INSERT INTO ses_sends (ses_message_id, sent_at, sender_tag) "
                       "VALUES (?, ?, ?)", (str(message_id), _now(), clean_tag(sender_tag)))
        return sp.ok
    except Exception as e:
        # SAVEPOINT itself failed: nothing was written, and nothing to roll back.
        print(f"[ses-trace] send not recorded: {type(e).__name__}", flush=True)
        return False


def _feedback_fields(event: dict):
    """(kind, sub_type, feedback_id) for a bounce or complaint, else None."""
    kind = event.get("eventType") or event.get("notificationType") or ""
    if kind == "Bounce":
        b = event.get("bounce") or {}
        sub = "/".join(x for x in (b.get("bounceType"), b.get("bounceSubType")) if x)
        return "bounce", sub or UNKNOWN, b.get("feedbackId")
    if kind == "Complaint":
        c = event.get("complaint") or {}
        return "complaint", c.get("complaintFeedbackType") or UNKNOWN, c.get("feedbackId")
    return None


def record_feedback(cx, event: dict) -> bool:
    """One ses_feedback row for a bounce or complaint. Never raises, never commits.
    A replayed event (same SES feedbackId) writes nothing."""
    fields = _feedback_fields(event)
    if fields is None:
        return False
    kind, sub_type, feedback_id = fields
    mail = event.get("mail") or {}
    mid = mail.get("messageId") or None
    subject = (mail.get("commonHeaders") or {}).get("subject")
    subject = str(subject)[:SUBJECT_MAX] if subject is not None else None
    try:
        with _Savepoint(cx, "ses_trace_feedback", "feedback") as sp:
            init_tables(cx)
            if feedback_id and cx.execute(
                    "SELECT 1 FROM ses_feedback WHERE feedback_id=?",
                    (str(feedback_id),)).fetchone():
                return False
            tag = None
            if mid:
                row = cx.execute("SELECT sender_tag FROM ses_sends WHERE ses_message_id=?",
                                 (str(mid),)).fetchone()
                tag = row[0] if row else None
            cx.execute("INSERT INTO ses_feedback (received_at, kind, sub_type, "
                       "ses_message_id, subject, sender_tag, feedback_id) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (_now(), kind, sub_type, mid, subject, clean_tag(tag),
                        str(feedback_id) if feedback_id else None))
        return sp.ok
    except Exception as e:
        print(f"[ses-trace] feedback not recorded: {type(e).__name__}", flush=True)
        return False


def summary(cx, days: int = 28) -> dict:
    """Counts only. No address is stored, so none can be returned."""
    init_tables(cx)
    since = _now(days)
    groups = [{"kind": k, "sub_type": s, "sender_tag": t, "count": int(n)}
              for k, s, t, n in cx.execute(
                  "SELECT kind, sub_type, sender_tag, COUNT(*) FROM ses_feedback "
                  "WHERE received_at >= ? GROUP BY kind, sub_type, sender_tag "
                  "ORDER BY COUNT(*) DESC, kind, sub_type, sender_tag",
                  (since,)).fetchall()]
    subjects = [{"subject": s, "kind": k, "sender_tag": t, "count": int(n)}
                for s, k, t, n in cx.execute(
                    "SELECT subject, kind, sender_tag, COUNT(*) FROM ses_feedback "
                    "WHERE received_at >= ? GROUP BY subject, kind, sender_tag "
                    "ORDER BY COUNT(*) DESC, kind, sender_tag LIMIT 200",
                    (since,)).fetchall()]
    sends = {t: int(n) for t, n in cx.execute(
        "SELECT sender_tag, COUNT(*) FROM ses_sends WHERE sent_at >= ? "
        "GROUP BY sender_tag", (since,)).fetchall()}
    by_kind: dict = {}
    for g in groups:
        by_kind[g["kind"]] = by_kind.get(g["kind"], 0) + g["count"]
    return {"days": days, "since": since, "by_kind": by_kind, "groups": groups,
            "subjects": subjects, "sends_by_tag": sends}
