"""Gmail reply watcher — polls Glen's inbox for unread replies from
beta-cohort users, runs each through the personalization loop, and
labels processed messages so the cron is idempotent.

Public entrypoint: process_inbox_replies()
"""

import base64
import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Optional

from dashboard import gmail_token as _gmail_token


PROCESSED_LABEL = "AMG_PROCESSED"
NONUSER_LABEL = "AMG_NONUSER"

GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
]


def _build_service_from_creds(creds):
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=creds)


def _get_gmail_service(db_path=None):
    """Load durable creds (DB-first, file fallback, self-heal) and build the
    Gmail service. Returns (svc, LoadedGmail) so the caller can persist a
    refresh and record token health at the end of a run."""
    loaded = _gmail_token.load_gmail_credentials(
        db_path or _gmail_token.default_db_path(),
        name="inbox_gmail", scopes=GMAIL_SCOPES,
    )
    return _build_service_from_creds(loaded.creds), loaded


def _ensure_label(svc, label_name: str) -> str:
    """Get-or-create the named Gmail label; return its ID."""
    labels = svc.users().labels().list(userId="me").execute().get("labels", [])
    for l in labels:
        if l["name"] == label_name:
            return l["id"]
    new = svc.users().labels().create(
        userId="me",
        body={
            "name": label_name,
            "labelListVisibility": "labelHide",
            "messageListVisibility": "show",
        },
    ).execute()
    return new["id"]


def _strip_quoted_reply(body: str) -> str:
    """Remove the quoted prior message from a reply body so we feed only
    the user's new content into the LLM. Handles two common patterns:

      1. "On <date>, <name> wrote:" — strip from there onward
      2. Lines beginning with ">" — drop them
    """
    if not body:
        return ""
    # Pattern 1: "On ... wrote:" — strip from there to the end. The
    # match is non-greedy and capped to keep us from chewing through
    # legitimately long bodies.
    m = re.search(r"\n\s*On\s+.{0,200}?wrote:\s*\n?", body)
    if m:
        body = body[:m.start()]
    # Pattern 2: drop ">" prefixed lines
    out = []
    for line in body.split("\n"):
        if line.lstrip().startswith(">"):
            continue
        out.append(line)
    return "\n".join(out).strip()


def _resolve_user_id(email: str, db_path: str) -> Optional[int]:
    """Look up the users.id for the given email (case-insensitive).
    Returns None if the email isn't a registered user."""
    if not email:
        return None
    from dashboard import db
    with db.connect(db_path) as cx:
        cx.row_factory = sqlite3.Row
        row = cx.execute(
            "SELECT id FROM users WHERE LOWER(email) = ?",
            (email.lower(),),
        ).fetchone()
    return row["id"] if row else None


def _record_feedback(
    db_path: str,
    user_id: Optional[int],
    raw_text: str,
    result: dict,
) -> int:
    """Persist one personal_email_feedback row and return its rowid."""
    now = datetime.now(timezone.utc).isoformat()
    from dashboard import db, dbwrite
    with db.connect(db_path) as cx:
        new_id = dbwrite.insert_returning_id(
            cx,
            """INSERT INTO personal_email_feedback
                 (received_at, user_id, original_send_id, raw_text,
                  ai_summary, ai_category, routed_to,
                  extracted_topics, extracted_products, extracted_conditions)
               VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, ?)""",
            (
                now,
                user_id,
                raw_text[:8000],
                result.get("ai_summary", ""),
                result.get("ai_category", "question"),
                result.get("routed_to", "glen-review"),
                json.dumps(result.get("extracted_topics", [])),
                json.dumps(result.get("extracted_products", [])),
                json.dumps(result.get("extracted_conditions", [])),
            ),
            pk="id",
        )
        cx.commit()
        return new_id


def _extract_plain_body(payload: dict) -> str:
    """Walk the MIME tree and return the first text/plain body found.
    Gmail uses urlsafe base64 with padding sometimes stripped, so we
    pad defensively before decoding."""
    if payload.get("mimeType") == "text/plain":
        data = payload.get("body", {}).get("data", "")
        if data:
            try:
                return base64.urlsafe_b64decode(data + "===").decode(
                    "utf-8", errors="replace"
                )
            except Exception:
                return ""
    for part in payload.get("parts", []) or []:
        result = _extract_plain_body(part)
        if result:
            return result
    return ""


def _extract_sender_email(headers_lower: dict) -> str:
    """Pull the bare email out of a 'From: Name <email@x.com>' header."""
    sender_raw = headers_lower.get("from", "") or ""
    m = re.search(r"<([^>]+)>", sender_raw)
    bare = (m.group(1) if m else sender_raw).strip().lower()
    return bare


def _extract_sender_name(headers_lower: dict) -> str:
    """Return the display name without treating the address as a name."""
    sender_raw = (headers_lower.get("from", "") or "").strip()
    if "<" in sender_raw:
        name = sender_raw.split("<", 1)[0].strip().strip('"')
        if name:
            return name
    return _extract_sender_email(headers_lower)


def _attachment_note(payload: dict) -> str:
    """Describe attachments by filename only; never claim uninspected content."""
    names = []
    stack = [payload or {}]
    while stack:
        part = stack.pop()
        filename = (part.get("filename") or "").strip()
        if filename:
            names.append(filename)
        stack.extend(part.get("parts") or [])
    if not names:
        return ""
    return ", ".join(dict.fromkeys(names))


def _portal_exists(email: str, db_path: str) -> bool:
    if not email:
        return False
    from dashboard import client_portal, db
    with db.connect(db_path) as cx:
        return client_portal.get_portal_content_by_email(cx, email) is not None


def _import_portal_email(db_path, email, sender_name, headers, body, payload, msg_id,
                         triage=True):
    """Persist a Gmail reply in an existing client's portal conversation. ``triage``
    is False for mail already opened in Gmail: someone has seen it, so it is copied
    for the record without adding a to-do."""
    label = ("Imported from email for reference. (You can now communicate directly "
             "in here, either in writing or by voice.)")
    received_at = (headers.get("date") or "Unknown").strip()
    subject = (headers.get("subject") or "(no subject)").strip()
    parts = [label, "", f"From: {sender_name}", f"Received: {received_at}",
             f"Subject: {subject}", "", body]
    attachment_note = _attachment_note(payload)
    if attachment_note:
        parts.extend(["", f"Attachment: {attachment_note}"])
    content = "\n".join(parts)
    from dashboard import db, portal_chat, portal_triage
    with db.connect(db_path) as cx:
        message_id, created = portal_chat.import_email_once(
            cx, email, content, msg_id, author=sender_name)
        if created and triage:
            portal_triage.add_item(
                cx, email, sender_name, "question", "medium",
                f"Email imported: {subject}",
                "Reply in the portal chat, then send a brief bridge reply in Gmail.",
                body, "")
        return message_id, created


SENT_PREFIX = "Sent by email."
SENT_PAGES = 10         # most pages of 100 Sent ids listed in one run
SENT_MAX_RECIPIENTS = 10  # more To/Cc/Bcc than this is a mailing, not a reply
SENT_FETCH_MAX = 25     # Sent messages opened per run; a backlog drains over runs
SENT_MAX_TRIES = 3      # a message failing this often is given up, not retried forever


def _addresses(value: str) -> list:
    import email.utils
    return [a.strip().lower() for _n, a in email.utils.getaddresses([value or ""])
            if a and "@" in a]


def _msg_ids(value: str) -> set:
    return {m.strip().lower() for m in re.findall(r"<[^<>\s]+>", value or "")}


def _hdrs(m: dict) -> dict:
    return {h["name"].lower(): h["value"]
            for h in ((m.get("payload") or {}).get("headers") or [])}


def _answered_message(svc, msg, recipient, cache):
    """True when our message answers an email FROM this recipient: its In-Reply-To or
    References names the Message-ID of a message in the thread that the recipient sent
    and we did not. A message we start, or an automated one that only shares the
    thread, carries no such header (review round 2)."""
    h = _hdrs(msg)
    if not h.get("in-reply-to"):
        return None
    refs = _msg_ids(h.get("in-reply-to", "")) | _msg_ids(h.get("references", ""))
    if not refs:
        return None
    thread_id = msg.get("threadId") or ""
    if thread_id not in cache:
        cache[thread_id] = svc.users().threads().get(
            userId="me", id=thread_id, format="metadata",
            metadataHeaders=["From", "Message-ID"]).execute()
    for m in (cache[thread_id].get("messages") or []):
        if "SENT" in (m.get("labelIds") or []):
            continue
        mh = _hdrs(m)
        if (_extract_sender_email(mh) == recipient
                and _msg_ids(mh.get("message-id", "")) & refs):
            return m.get("id")       # the client's Gmail message we answered
    return None


def import_sent_replies(svc, db_path, dry_run=False, pages=SENT_PAGES) -> dict:
    """Copy our emailed replies into each client's portal chat (Glen, 6 Dec 2026:
    "yes, build both, show replies in their chat").

    A Sent message is copied to a To or Cc address only when that address has a portal
    and the message answers an email that address sent us. It is stored as a
    practitioner message headed "Sent by email." No portal notice is sent: the client
    already has the email. Gmail is only read here: no labels, nothing marked read.

    Only mail sent after this step first ran is copied. An older reply landing below a
    newer client message would make that message look answered (review round 2).
    Each Sent message is looked at once (portal_sent_seen); each copy is stored once
    per client (portal_email_imports)."""
    from dashboard import db, portal_chat
    out = {"sent_seen": 0, "sent_imported": 0, "sent_already_imported": 0,
           "sent_errored": 0}
    with db.connect(db_path) as cx:
        start = portal_chat.sent_start_ms(cx, create=not dry_run)
    if start is None:              # dry run before the first real run
        return out
    after = max(0, start // 1000 - 60)
    fresh, token = [], None
    with db.connect(db_path) as cx:
        for _ in range(max(1, int(pages))):
            kw = {"userId": "me", "q": f"in:sent after:{after}", "maxResults": 100}
            if token:
                kw["pageToken"] = token
            resp = svc.users().messages().list(**kw).execute()
            ids = [m["id"] for m in (resp.get("messages") or []) if m.get("id")]
            unseen = portal_chat.unseen_sent(cx, ids)
            fresh += unseen
            token = resp.get("nextPageToken")
            # Listed newest first, so a page with nothing new means the rest is done.
            if not token or not unseen:
                break
    threads = {}
    # Oldest first, so a thread reads in order. Capped, so one run cannot hold the web
    # request open for minutes.
    for mid in list(reversed(list(dict.fromkeys(fresh))))[:SENT_FETCH_MAX]:
        try:
            msg = svc.users().messages().get(userId="me", id=mid, format="full").execute()
            if "SENT" not in (msg.get("labelIds") or []):
                outcome = "not sent"
            elif int(msg.get("internalDate") or 0) < start:
                outcome = "before start"
            else:
                outcome = _import_one_sent(svc, db_path, msg, dry_run, threads, out)
            out["sent_seen"] += 1
            if not dry_run:
                with db.connect(db_path) as cx:
                    portal_chat.mark_sent_seen(cx, mid, outcome)
        except Exception as e:  # one bad message must not stop the rest
            out["sent_errored"] += 1
            print(f"[reply-watcher] sent message failed: {type(e).__name__}", flush=True)
            if not dry_run:
                try:
                    with db.connect(db_path) as cx:
                        portal_chat.mark_sent_failed(cx, mid, SENT_MAX_TRIES)
                except Exception:
                    pass
    return out


def _ensure_client_email_imported(svc, db_path, email, gmail_id):
    from dashboard import db, portal_chat
    with db.connect(db_path) as cx:
        portal_chat.init_email_import_table(cx)
        if cx.execute("SELECT 1 FROM portal_email_imports WHERE source_message_id=?",
                      (gmail_id,)).fetchone():
            return
    m = svc.users().messages().get(userId="me", id=gmail_id, format="full").execute()
    h = {k.lower(): v for k, v in _hdrs(m).items()}
    body = _strip_quoted_reply(_extract_plain_body(m.get("payload") or {}))
    body = body.strip() or (m.get("snippet") or "")
    _import_portal_email(db_path, email, _extract_sender_name(h), h, body,
                         m.get("payload") or {}, gmail_id, triage=False)


def _import_one_sent(svc, db_path, msg, dry_run, threads, out) -> str:
    hdrs = _hdrs(msg)
    ours = _extract_sender_email(hdrs)
    to_cc = list(dict.fromkeys(_addresses(hdrs.get("to", "")) +
                               _addresses(hdrs.get("cc", ""))))
    everyone = set(to_cc) | set(_addresses(hdrs.get("bcc", "")))
    everyone.discard(ours)
    recipients = [r for r in to_cc if r != ours]
    if not recipients:
        return "no recipient"
    if len(everyone) > SENT_MAX_RECIPIENTS:
        return "mailing"
    answered = {}
    for r in recipients:
        if _portal_exists(r, db_path):
            got = _answered_message(svc, msg, r, threads)
            if got is not None:
                answered[r] = got
    targets = list(answered)
    if not targets:
        return "not a reply to a portal client"
    # Only our own new words. No snippet fallback: Gmail's snippet still holds the
    # quoted history (review round 2).
    # The leading newline lets an "On ... wrote:" first line be found too.
    body = _strip_quoted_reply("\n" + _extract_plain_body(msg.get("payload") or {})).strip()
    if not body:
        return "no new text"
    author = _extract_sender_name(hdrs)
    if author == ours:
        author = "Dr. Glen"
    parts = [SENT_PREFIX, "", f"From: {author}",
             f"Sent: {(hdrs.get('date') or 'Unknown').strip()}",
             f"Subject: {(hdrs.get('subject') or '(no subject)').strip()}", "", body]
    note = _attachment_note(msg.get("payload") or {})
    if note:
        parts.extend(["", f"Attachment: {note}"])
    content = "\n".join(parts)
    if dry_run:
        return "dry run"
    from dashboard import db, portal_chat
    for r in targets:
        # The client's email goes in first when the inbox scan has not reached it yet
        # (written and answered inside one 15-minute cycle), so the question never
        # sits below its answer (review round 3). The inbox scan then finds it
        # already imported. No to-do: it has been answered.
        if answered[r]:
            _ensure_client_email_imported(svc, db_path, r, answered[r])
        with db.connect(db_path) as cx:
            _id, created = portal_chat.import_email_once(
                cx, r, content, f"sent:{msg['id']}:{r}", author=author,
                role=portal_chat.PRACTITIONER)
        out["sent_imported" if created else "sent_already_imported"] += 1
    return "imported"


def process_inbox_replies(
    svc=None,
    db_path: Optional[str] = None,
    dry_run: bool = False,
    max_messages: int = 50,
) -> dict:
    """Poll Gmail for unread inbox replies, run each through the
    personalization loop, and label processed messages.

    Idempotency: messages already carrying AMG_PROCESSED or AMG_NONUSER
    are excluded by the search query, so re-running this is safe.

    When no svc is injected, credentials are loaded from the durable store
    (dashboard/gmail_token.py) and, at the end of the run, any refreshed
    token is written back and the token health row is marked ok. An
    injected svc bypasses the token load entirely (existing callers/tests).

    Returns a counts dict:
      {"processed": int, "skipped_nonuser": int, "errored": int,
       "details": [...]}
    """
    if db_path is None:
        db_path = _gmail_token.default_db_path()

    loaded = None
    if svc is None:
        svc, loaded = _get_gmail_service(db_path)

    processed_label_id = _ensure_label(svc, PROCESSED_LABEL)
    nonuser_label_id = _ensure_label(svc, NONUSER_LABEL)
    # Bank notifications are machine-generated (not cohort replies), but this
    # existing 15-minute Gmail cron is the reliable place to reconcile them.
    from dashboard.zelle_email_import import process_notifications
    try:
        zelle_counts = process_notifications(
            svc, db_path, dry_run=dry_run, max_messages=max_messages)
    except Exception as e:
        # Bank-email import is additive and must never take down the established
        # reply watcher if Gmail labels or a DB migration are temporarily unavailable.
        print(f"[reply-watcher] Zelle scan failed: {e!r}", flush=True)
        zelle_counts = {"zelle_applied": 0, "zelle_review": 0,
                        "zelle_errored": 1, "zelle_details": []}
    # Our replies BEFORE the inbox. A reply to question A sent while follow-up B sat
    # unread then lands above B, so B never looks answered by it (review round 2).
    try:
        sent_counts = import_sent_replies(svc, db_path, dry_run=dry_run)
    except Exception as e:  # additive: never take down the inbox watcher
        print(f"[reply-watcher] sent-reply import failed: {type(e).__name__}", flush=True)
        sent_counts = {"sent_imported": 0, "sent_errored": 1}
    counts = _scan_and_process(
        svc, db_path, dry_run, max_messages,
        processed_label_id, nonuser_label_id,
    )
    counts.update(zelle_counts)
    counts.update(sent_counts)

    if loaded is not None:
        try:
            _gmail_token.persist_refreshed_credentials(db_path, loaded)
            _gmail_token.record_ok(db_path, "inbox_gmail")
        except Exception as e:  # best-effort; never fail the run on write-back
            print(f"[reply-watcher] token write-back failed: {e!r}", flush=True)

    return counts


def _already_read(labels):
    """True when Gmail's label list says the message was opened. Reads labels only; nothing
    here or anywhere may remove UNREAD (Glen, 2026-09-07). No list means an old fixture."""
    return labels is not None and "UNREAD" not in labels


def _scan_and_process(
    svc, db_path, dry_run, max_messages, processed_label_id, nonuser_label_id
) -> dict:
    """Query Gmail for unprocessed inbox replies, read or unread, and run each
    through the personalization loop. Extracted from process_inbox_replies
    so the token-load/persist bookends can wrap it without touching this
    scanning logic."""
    # Read or unread (Glen, 6 Dec 2026): a client email opened in Gmail before this
    # run used to be skipped for good, so it never reached the portal chat. The two
    # labels and the portal import ledger keep a re-run from handling one twice.
    query = (
        f"in:inbox "
        f"-label:{PROCESSED_LABEL} -label:{NONUSER_LABEL} "
        f"newer_than:7d"
    )
    resp = svc.users().messages().list(
        userId="me", q=query, maxResults=max_messages
    ).execute()
    msg_ids = [m["id"] for m in (resp.get("messages") or [])]

    counts = {
        "processed": 0,
        "skipped_nonuser": 0,
        "portal_imported": 0,
        "portal_already_imported": 0,
        "errored": 0,
        "details": [],
    }

    # Lazy import — keeps the module testable without anthropic configured.
    from incentive_engine import (
        process_reply,
        update_personalization_from_reply,
    )

    for mid in msg_ids:
        try:
            msg = svc.users().messages().get(
                userId="me", id=mid, format="full"
            ).execute()

            headers_lower = {
                h["name"].lower(): h["value"]
                for h in (msg.get("payload", {}).get("headers") or [])
            }
            sender = _extract_sender_email(headers_lower)

            body = _extract_plain_body(msg.get("payload", {})) or msg.get(
                "snippet", ""
            )
            cleaned = _strip_quoted_reply(body)
            if not cleaned.strip():
                cleaned = msg.get("snippet", "")

            # Read mail is picked up now (6 Dec 2026) only so it reaches the portal
            # chat. It skips the personalization loop and the to-do, which only ever
            # saw unread mail (review round 2). No label list means an old fixture.
            labels = msg.get("labelIds")
            already_read = _already_read(labels)

            if not dry_run and _portal_exists(sender, db_path):
                _portal_mid, portal_created = _import_portal_email(
                    db_path, sender, _extract_sender_name(headers_lower),
                    headers_lower, cleaned, msg.get("payload", {}), mid,
                    triage=not already_read)
                if portal_created:
                    counts["portal_imported"] += 1
                else:
                    counts["portal_already_imported"] += 1

            user_id = _resolve_user_id(sender, db_path)
            if user_id is None:
                if not dry_run:
                    svc.users().messages().modify(
                        userId="me",
                        id=mid,
                        body={"addLabelIds": [nonuser_label_id]},
                    ).execute()
                counts["skipped_nonuser"] += 1
                counts["details"].append(
                    {
                        "msg_id": mid,
                        "sender": sender,
                        "action": "skipped_nonuser",
                    }
                )
                continue

            if already_read:
                if not dry_run:
                    svc.users().messages().modify(
                        userId="me", id=mid,
                        body={"addLabelIds": [processed_label_id]},
                    ).execute()
                counts["read_not_personalized"] = counts.get("read_not_personalized", 0) + 1
                continue

            result = process_reply(
                user_id=user_id,
                original_send_id=None,  # Phase 0: no in-reply-to mapping
                raw_text=cleaned,
            )
            if not dry_run:
                _record_feedback(db_path, user_id, cleaned, result)
                update_personalization_from_reply(
                    user_id=user_id,
                    extracted_topics=result.get("extracted_topics", []),
                    extracted_products=result.get("extracted_products", []),
                )
                svc.users().messages().modify(
                    userId="me",
                    id=mid,
                    body={"addLabelIds": [processed_label_id]},
                ).execute()
            counts["processed"] += 1
            counts["details"].append(
                {
                    "msg_id": mid,
                    "sender": sender,
                    "user_id": user_id,
                    "category": result.get("ai_category"),
                    "topics": result.get("extracted_topics", []),
                }
            )
        except Exception as e:
            counts["errored"] += 1
            counts["details"].append({"msg_id": mid, "error": str(e)})

    return counts
