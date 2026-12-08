"""Which app sender produced each SES complaint and bounce.

Two tables, neither holding a recipient address or a body:
  ses_sends     one row per message SES accepted: message id, sender tag, and the
                subject TEMPLATE when the caller has one (a sequence step's subject
                before the first name is filled in)
  ses_feedback  one row per bounce (permanent or transient) and complaint: kind, sub
                type, message id, the tag known when it arrived, and the template
                subject when one was recorded. Never the subject SES reports, which
                can carry a name or an address.

Every write is best effort and never raises. Feedback is written inside a savepoint,
so on Postgres the caller's transaction is never left aborted and the suppression rows
written before it still commit. A send row is written by ses_mail on its own short
connection, never on a caller's.

The sender tag is joined again at read time, so feedback that arrived before its send
row was committed is still attributed once the send row exists.

Times are UTC text 'YYYY-MM-DD HH:MM:SS', written by Python, so string comparison
behaves the same on SQLite and Postgres.
"""
from __future__ import annotations

import datetime
import os
import re
import sys
import time

SUBJECT_MAX = 200
TAG_MAX = 64
UNKNOWN = "unknown"
RETAIN_DAYS = 180
ADDR_MARK = "<addr>"

# Frames that only pass a send through. The tag names whoever called them.
_PASS_THROUGH = frozenset({"send_bulk", "<lambda>"})
_HERE = {os.path.abspath(__file__)}

_ADDR = re.compile(r"[^\s<>()\[\],;:\"'@]+@[^\s<>()\[\],;:\"'@]+")
_TAG_BAD = re.compile(r"[^a-z0-9:._-]+")

_PG_READY = False          # Postgres DDL already run in this process
_LAST_PRUNE = 0.0          # time.time() of this process's last prune


def _now(delta_days: float = 0) -> str:
    t = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=delta_days)
    return t.strftime("%Y-%m-%d %H:%M:%S")


def scrub(text) -> str:
    """Every email address replaced by <addr>."""
    return _ADDR.sub(ADDR_MARK, str(text))


def clean_subject(subject):
    """A storable subject: addresses scrubbed, at most SUBJECT_MAX characters."""
    if subject is None:
        return None
    s = " ".join(scrub(subject).split())[:SUBJECT_MAX]
    return s or None


def clean_tag(tag) -> str:
    """Addresses scrubbed, lowercased, only [a-z0-9:._-], at most TAG_MAX characters."""
    s = _TAG_BAD.sub("-", scrub(tag or "").lower()).strip("-")[:TAG_MAX]
    return s or UNKNOWN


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


def _is_pg(cx) -> bool:
    return getattr(cx, "backend", "sqlite") == "postgres"


def _forget_ddl() -> None:
    """After any failed trace write: run the DDL again next time. A failed first write
    on a fresh Postgres schema rolls the new tables back with it."""
    global _PG_READY
    _PG_READY = False


def init_tables(cx) -> None:
    global _PG_READY
    if _is_pg(cx) and _PG_READY:
        return
    cx.execute("""CREATE TABLE IF NOT EXISTS ses_sends (
        ses_message_id TEXT PRIMARY KEY, sent_at TEXT, sender_tag TEXT,
        subject_template TEXT)""")
    cx.execute("""CREATE TABLE IF NOT EXISTS ses_feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT, kind TEXT,
        sub_type TEXT, ses_message_id TEXT, subject TEXT, sender_tag TEXT,
        feedback_id TEXT)""")
    cx.execute("CREATE UNIQUE INDEX IF NOT EXISTS ses_feedback_feedback_id "
               "ON ses_feedback (feedback_id)")
    cx.execute("CREATE INDEX IF NOT EXISTS ses_feedback_received_at "
               "ON ses_feedback (received_at)")
    cx.execute("CREATE INDEX IF NOT EXISTS ses_feedback_message_id "
               "ON ses_feedback (ses_message_id)")
    cx.execute("CREATE INDEX IF NOT EXISTS ses_sends_sent_at ON ses_sends (sent_at)")
    if _is_pg(cx):
        _PG_READY = True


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
        _forget_ddl()          # the DDL may have been rolled back with it
        try:
            self.cx.execute(f"ROLLBACK TO SAVEPOINT {self.name}")
            self.cx.execute(f"RELEASE SAVEPOINT {self.name}")
        except Exception:
            pass
        print(f"[ses-trace] {self.label} not recorded: {exc_type.__name__}", flush=True)
        return True


def record_send(cx, message_id, sender_tag, subject_template=None) -> bool:
    """One ses_sends row on cx. Never raises, never commits. ses_mail calls it on a
    connection of its own and commits that."""
    try:
        if not message_id:
            return False
        with _Savepoint(cx, "ses_trace_send", "send") as sp:
            init_tables(cx)
            cx.execute("INSERT INTO ses_sends (ses_message_id, sent_at, sender_tag, "
                       "subject_template) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                       (str(message_id), _now(), clean_tag(sender_tag),
                        clean_subject(subject_template)))
        return sp.ok
    except Exception as e:
        _forget_ddl()
        print(f"[ses-trace] send not recorded: {type(e).__name__}", flush=True)
        return False


def _d(v) -> dict:
    return v if isinstance(v, dict) else {}


def _s(v):
    return None if v is None else str(v)


def _feedback_fields(event: dict):
    """(kind, sub_type, message_id, feedback_key) for a bounce or complaint, else None.
    The key is SES's feedbackId, or messageId:kind:timestamp when that is missing."""
    event = _d(event)
    kind = event.get("eventType") or event.get("notificationType") or ""
    mail = _d(event.get("mail"))
    mid = _s(mail.get("messageId")) or None
    if kind == "Bounce":
        b = _d(event.get("bounce"))
        sub = "/".join(str(x) for x in (b.get("bounceType"), b.get("bounceSubType")) if x)
        kind, sub, body = "bounce", sub or UNKNOWN, b
    elif kind == "Complaint":
        c = _d(event.get("complaint"))
        kind, sub, body = "complaint", _s(c.get("complaintFeedbackType")) or UNKNOWN, c
    else:
        return None
    key = _s(body.get("feedbackId"))
    if not key:
        ts = _s(body.get("timestamp") or mail.get("timestamp"))
        key = f"{mid}:{kind}:{ts}" if (mid and ts) else None
    return kind, clean_tag(sub), mid, key


def record_feedback(cx, event) -> bool:
    """One ses_feedback row for a bounce or complaint. Never raises, never commits.
    A replayed event (same key) writes nothing, across processes too: the key carries
    a unique index and the insert ignores the conflict."""
    try:
        fields = _feedback_fields(event)
        if fields is None:
            return False
        kind, sub_type, mid, key = fields
        with _Savepoint(cx, "ses_trace_feedback", "feedback") as sp:
            init_tables(cx)
            tag, subject = None, None
            if mid:
                row = cx.execute("SELECT sender_tag, subject_template FROM ses_sends "
                                 "WHERE ses_message_id=?", (mid,)).fetchone()
                if row:
                    tag, subject = row[0], row[1]
            cur = cx.execute("INSERT INTO ses_feedback (received_at, kind, sub_type, "
                             "ses_message_id, subject, sender_tag, feedback_id) "
                             "VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                             (_now(), kind, sub_type, mid, clean_subject(subject),
                              clean_tag(tag), key))
            wrote = (cur.rowcount or 0) > 0
        return sp.ok and wrote
    except Exception as e:
        _forget_ddl()
        print(f"[ses-trace] feedback not recorded: {type(e).__name__}", flush=True)
        return False


def prune(cx, days: int = RETAIN_DAYS) -> None:
    """Delete rows older than `days`. Does not commit."""
    cut = _now(days)
    cx.execute("DELETE FROM ses_feedback WHERE received_at < ?", (cut,))
    cx.execute("DELETE FROM ses_sends WHERE sent_at < ?", (cut,))


def _maybe_prune(cx) -> None:
    """At most once a day per process, from the console read. Never raises."""
    global _LAST_PRUNE
    if time.time() - _LAST_PRUNE < 86400:
        return
    try:
        with _Savepoint(cx, "ses_trace_prune", "prune") as sp:
            prune(cx)
        if sp.ok:
            _LAST_PRUNE = time.time()
    except Exception as e:
        print(f"[ses-trace] prune skipped: {type(e).__name__}", flush=True)


def summary(cx, days: int = 28) -> dict:
    """Counts only. The tag is joined from ses_sends now, the stored tag is the
    fallback. Subjects and tags are scrubbed again on the way out."""
    days = max(1, min(RETAIN_DAYS, int(days)))   # older rows are pruned anyway
    init_tables(cx)
    _maybe_prune(cx)
    since = _now(days)
    rows = cx.execute(
        "SELECT f.kind, f.sub_type, s.sender_tag, f.sender_tag, "
        "COALESCE(f.subject, s.subject_template), COUNT(*) "
        "FROM ses_feedback f LEFT JOIN ses_sends s ON s.ses_message_id = f.ses_message_id "
        "WHERE f.received_at >= ? "
        "GROUP BY f.kind, f.sub_type, s.sender_tag, f.sender_tag, "
        "COALESCE(f.subject, s.subject_template)", (since,)).fetchall()
    groups: dict = {}
    subjects: dict = {}
    by_kind: dict = {}
    for kind, sub, joined, stored, subj, n in rows:
        n = int(n)
        tag = clean_tag(joined or (stored if stored != UNKNOWN else None))
        sub = clean_tag(sub)
        groups[(kind, sub, tag)] = groups.get((kind, sub, tag), 0) + n
        skey = (clean_subject(subj), kind, tag)
        subjects[skey] = subjects.get(skey, 0) + n
        by_kind[kind] = by_kind.get(kind, 0) + n
    sends: dict = {}
    for t, n in cx.execute("SELECT sender_tag, COUNT(*) FROM ses_sends WHERE sent_at >= ? "
                           "GROUP BY sender_tag", (since,)).fetchall():
        t = clean_tag(t)
        sends[t] = sends.get(t, 0) + int(n)
    order = lambda kv: (-kv[1], [str(x) for x in kv[0]])   # noqa: E731
    return {"days": days, "since": since, "by_kind": by_kind,
            "groups": [{"kind": k, "sub_type": s, "sender_tag": t, "count": n}
                       for (k, s, t), n in sorted(groups.items(), key=order)],
            "subjects": [{"subject": s, "kind": k, "sender_tag": t, "count": n}
                         for (s, k, t), n in sorted(subjects.items(), key=order)][:200],
            "sends_by_tag": sends}
