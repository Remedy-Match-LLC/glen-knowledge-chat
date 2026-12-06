"""Persistent client-portal chat thread, keyed by client email.

Before this, the portal "Ask Dr. Glen" chat lived only in the browser (lost on
refresh) — only a rolled-up ASH ally summary was stored. This keeps the actual
turns so the thread is remembered across sessions and Dr. Glen can reply into it
from the console. Pure sqlite; caller passes the connection.
"""
import sqlite3
from datetime import datetime, timezone

from dashboard import dbwrite

# role values
CLIENT = "client"          # the portal client
ASSISTANT = "assistant"    # the AI concierge ("Ask Dr. Glen")
PRACTITIONER = "practitioner"  # a real reply from Dr. Glen / Rae


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def init_table(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS portal_chat_messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL, role TEXT NOT NULL,
        author TEXT, content TEXT NOT NULL, created_at TEXT)""")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_pcm_email ON portal_chat_messages(email, id)")
    cx.commit()


def init_email_import_table(cx):
    """Durable Gmail-message ledger for retry-safe email imports."""
    cx.execute("""CREATE TABLE IF NOT EXISTS portal_email_imports(
        source_message_id TEXT PRIMARY KEY, portal_message_id INTEGER NOT NULL,
        email TEXT NOT NULL, imported_at TEXT)""")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_pei_email ON portal_email_imports(email)")
    cx.commit()


def add_message(cx, email, role, content, author=None):
    """Append a message to a client's thread. role = client|assistant|practitioner.
    Returns the new row id, or None if email/content is empty (no-op)."""
    init_table(cx)
    e = (email or "").strip().lower()
    c = (content or "").strip()
    if not e or not c:
        return None
    new_id = dbwrite.insert_returning_id(
        cx,
        "INSERT INTO portal_chat_messages(email,role,author,content,created_at) VALUES(?,?,?,?,?)",
        (e, role, (author or "").strip() or None, c, _now()))
    cx.commit()
    return new_id


def add_message_once(cx, email, role, content, author=None):
    """Append an exact message only when it is not already in the thread.

    Returns ``(id, created)``. Existing rows return their id with ``False``;
    this gives console-driven email imports retry-safe semantics without adding
    transport metadata to the client-visible chat schema.
    """
    init_table(cx)
    e = (email or "").strip().lower()
    c = (content or "").strip()
    if not e or not c:
        return None, False
    row = cx.execute(
        "SELECT id FROM portal_chat_messages "
        "WHERE email=? AND role=? AND content=? ORDER BY id LIMIT 1",
        (e, role, c)).fetchone()
    if row:
        existing_id = row["id"] if hasattr(row, "keys") else row[0]
        return int(existing_id), False
    return add_message(cx, e, role, c, author=author), True


def import_email_once(cx, email, content, source_message_id, author=None, role=CLIENT):
    """Import one Gmail message into a client's thread exactly once.

    ``role`` is CLIENT for a client's own email and PRACTITIONER for a reply we
    sent by email (Glen, 6 Dec 2026: "show replies in their chat").

    ``source_message_id`` is Gmail's immutable message id. Exact-content
    deduplication remains as a compatibility fallback for imports made before
    the ledger existed.
    """
    init_email_import_table(cx)
    source_id = (source_message_id or "").strip()
    if not source_id:
        return None, False
    row = cx.execute(
        "SELECT portal_message_id FROM portal_email_imports "
        "WHERE source_message_id=?", (source_id,)).fetchone()
    if row:
        existing_id = row["portal_message_id"] if hasattr(row, "keys") else row[0]
        return int(existing_id), False

    message_id, created = add_message_once(
        cx, email, role, content, author=author)
    if message_id is None:
        return None, False
    cx.execute(
        "INSERT INTO portal_email_imports"
        "(source_message_id,portal_message_id,email,imported_at) VALUES(?,?,?,?)",
        (source_id, int(message_id), (email or "").strip().lower(), _now()))
    cx.commit()
    return int(message_id), bool(created)


def init_sent_seen_table(cx):
    """Sent Gmail messages the sent-reply import has looked at, so each run reads only
    new ones. outcome "retry:N" means N failed tries so far; the row with message_id
    "__start__" holds when the import first ran (epoch ms in outcome)."""
    cx.execute("""CREATE TABLE IF NOT EXISTS portal_sent_seen(
        message_id TEXT PRIMARY KEY, outcome TEXT, seen_at TEXT)""")
    cx.commit()


def _table_exists(cx):
    try:
        cx.execute("SELECT 1 FROM portal_sent_seen LIMIT 1").fetchall()
        return True
    except Exception:
        try:
            cx.rollback()
        except Exception:
            pass
        return False


def sent_start_ms(cx, create=True, now_ms=None):
    """When the sent-reply import first ran, in epoch ms. The first real run records
    now. A dry run creates nothing and gets None until then."""
    if not create and not _table_exists(cx):
        return None
    if create:
        init_sent_seen_table(cx)
    row = cx.execute("SELECT outcome FROM portal_sent_seen WHERE message_id='__start__'"
                     ).fetchone()
    if row:
        return int((row["outcome"] if hasattr(row, "keys") else row[0]) or 0)
    if not create:
        return None
    import time
    ms = int(now_ms if now_ms is not None else time.time() * 1000)
    cx.execute("INSERT INTO portal_sent_seen(message_id,outcome,seen_at) VALUES(?,?,?)",
               ("__start__", str(ms), _now()))
    cx.commit()
    return ms


def unseen_sent(cx, message_ids):
    """The ids not yet settled, in the order given. One query, not one per id."""
    ids = [i for i in dict.fromkeys((m or "").strip() for m in message_ids) if i]
    if not ids or not _table_exists(cx):
        return ids
    marks = ",".join("?" for _ in ids)
    done = {(r["message_id"] if hasattr(r, "keys") else r[0]) for r in cx.execute(
        f"SELECT message_id FROM portal_sent_seen WHERE message_id IN ({marks}) "
        f"AND outcome NOT LIKE 'retry:%'", ids).fetchall()}
    return [i for i in ids if i not in done]


def sent_seen(cx, message_id):
    return not unseen_sent(cx, [message_id])


def mark_sent_seen(cx, message_id, outcome):
    init_sent_seen_table(cx)
    mid = (message_id or "").strip()
    if not mid:
        return
    cx.execute("DELETE FROM portal_sent_seen WHERE message_id=?", (mid,))
    cx.execute("INSERT INTO portal_sent_seen(message_id,outcome,seen_at) VALUES(?,?,?)",
               (mid, (outcome or "")[:40], _now()))
    cx.commit()


def mark_sent_failed(cx, message_id, max_tries):
    """Count one failed try. At max_tries the message is given up, so a message that
    always fails cannot take every run's slots (review round 2)."""
    init_sent_seen_table(cx)
    mid = (message_id or "").strip()
    if not mid:
        return
    row = cx.execute("SELECT outcome FROM portal_sent_seen WHERE message_id=?",
                     (mid,)).fetchone()
    prev = (row["outcome"] if row is not None and hasattr(row, "keys") else
            (row[0] if row else "")) or ""
    tries = int(prev.split(":", 1)[1]) + 1 if prev.startswith("retry:") else 1
    mark_sent_seen(cx, mid, "gave up" if tries >= int(max_tries) else f"retry:{tries}")


def list_messages(cx, email, limit=100):
    """The client's thread in chronological order (oldest first), capped at `limit`
    most-recent messages."""
    init_table(cx)
    cx.row_factory = sqlite3.Row
    e = (email or "").strip().lower()
    rows = cx.execute(
        "SELECT role, author, content, created_at FROM portal_chat_messages "
        "WHERE email=? ORDER BY id DESC LIMIT ?", (e, int(limit or 100))).fetchall()
    return [{"role": r["role"], "author": r["author"] or "", "content": r["content"],
             "created_at": r["created_at"]} for r in reversed(rows)]


IMPORTED_PREFIX = "Imported from email for reference."
INBOUND_MAX = 500


def inbound_since(cx, since, limit=INBOUND_MAX):
    """Client-authored messages created at or after `since` (ISO UTC), oldest first, for
    the morning check (Glen, 2026-11-05: "add the check on portal chats to the start of day
    new client message check process"). Each row says whether an email import made it and
    whether a practitioner or an AI row followed it in that client's thread. The name is
    the people record's, else the message's author unless that is the portal's "You".
    Returns (rows, truncated). At the cap the NEWEST rows are cut and truncated is True;
    the morning job treats that as a failed run. The import flag is the label prefix that
    both email importers write."""
    init_table(cx)
    lim = max(1, min(int(limit or INBOUND_MAX), INBOUND_MAX))
    rows = cx.execute(
        "SELECT m.id, m.email, m.author, m.content, m.created_at, "
        "EXISTS (SELECT 1 FROM portal_chat_messages p WHERE p.email = m.email "
        "AND p.role = ? AND p.id > m.id), "
        "EXISTS (SELECT 1 FROM portal_chat_messages a WHERE a.email = m.email "
        "AND a.role = ? AND a.id > m.id) "
        "FROM portal_chat_messages m WHERE m.role = ? AND m.created_at >= ? "
        "ORDER BY m.id LIMIT ?",
        (PRACTITIONER, ASSISTANT, CLIENT, str(since or ""), lim + 1)).fetchall()
    truncated = len(rows) > lim
    rows = rows[:lim]
    names = {}
    emails = sorted({(r[1] or "").strip().lower() for r in rows})
    if emails:
        try:
            marks = ",".join("?" for _ in emails)
            for e, n in cx.execute(f"SELECT lower(email), name FROM people WHERE "
                                   f"lower(email) IN ({marks})", emails).fetchall():
                names[(e or "").strip()] = (n or "").strip()
        except Exception:
            names = {}     # no people table: fall back to the message's author
    out = []
    for mid, email, author, content, at, human, ai in rows:
        e = (email or "").strip().lower()
        author = (author or "").strip()
        name = names.get(e) or ("" if author.lower() in ("", "you") else author)
        out.append({"id": mid, "email": e, "name": name, "content": content or "",
                    "created_at": at or "",
                    "imported": (content or "").startswith(IMPORTED_PREFIX),
                    "human_reply_after": bool(human), "ai_reply_after": bool(ai)})
    return out, truncated


def record_exchange(cx, email, query, answer, client_name=None):
    """Persist one concierge turn: the client's message + the AI answer.
    Returns the client message's row id (or None if it was a no-op), so a
    caller can attribute a downstream extraction (e.g. health_suggestions)
    back to the turn that produced it."""
    client_msg_id = add_message(cx, email, CLIENT, query, author=client_name or "You")
    add_message(cx, email, ASSISTANT, answer, author="Ask Dr. Glen")
    return client_msg_id
