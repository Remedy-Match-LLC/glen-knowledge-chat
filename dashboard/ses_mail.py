"""Amazon SES sender, replacing GoHighLevel's send. Switched off until SES_SEND_ENABLED.

Account and identity: `mail.remedymatch.com`, verified in SES us-west-2 on
2026-09-17, with DKIM and a custom MAIL FROM at `bounce.mail.remedymatch.com`.
Production access was requested the same day. Until AWS grants it, SES accepts
mail only to verified addresses and to its mailbox simulator.

The free-ebook library email is the first caller (2026-10-29). Each GoHighLevel send moves over one at a time, per the
replacement plan, and only after bounce and complaint events reach the
suppression list through `dashboard/ses_events.py`.

Two kinds of mail, told apart by the caller:
  marketing=True   checks the whole suppression list (bounces, opt-outs, the hub's
                   refusal tag) and carries an unsubscribe footer plus the RFC 8058
                   one-click headers.
  marketing=False  transactional: orders, shipping, sign-in links. It still stops
                   at a dead address or a spam complaint, but reaches a person who
                   only opted out of marketing. It carries no unsubscribe footer.
"""
from __future__ import annotations

import os
from email import policy as _policy
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from dashboard import email_suppression as es
from dashboard import ses_trace
from dashboard import unsubscribe as un

ENABLED_ENV = "SES_SEND_ENABLED"
DEFAULT_FROM = "Dr. Glen Swartwout <drglen@mail.remedymatch.com>"
MSGID_DOMAIN = "mail.remedymatch.com"

# The default policy folds any header over 78 characters, and a header with no
# spaces to fold at gets RFC 2047 encoded. That turns the List-Unsubscribe URL
# into =?utf-8?q?...?=, which no mail client can POST to. 998 is the RFC 5322 limit.
_POLICY = _policy.SMTP.clone(max_line_length=998)

# Table rows that block transactional mail too. A hard bounce is a dead address,
# and a complaint means the person marked us as spam. An opt-out does not stop an
# order confirmation.
TRANSACTIONAL_BLOCKS = frozenset({"hard", "complaint"})


def enabled() -> bool:
    """On only with the configuration set too: without it, bounces and complaints never
    reach the suppression list, and dead addresses would keep being mailed."""
    return (os.environ.get(ENABLED_ENV, "").strip().lower() in ("1", "true", "yes", "on")
            and bool(os.environ.get("SES_CONFIGURATION_SET", "").strip()))


def region() -> str:
    return os.environ.get("SES_REGION", "us-west-2").strip() or "us-west-2"


def block_reason(cx, email: str, *, marketing: bool):
    """Why this address must not get this kind of mail, or None."""
    email = es.normalize(email)
    if not email:
        return "no-address"
    if marketing:
        return es.suppression_reason(cx, email)
    row = es._table_reason(cx, email)
    return row if row in TRANSACTIONAL_BLOCKS else None


def build_message(to, subject, text, html=None, *, from_addr=None, reply_to=None,
                  unsubscribe_scope=None, own_footer=False) -> EmailMessage:
    """The MIME message. A scope adds the footer and the one-click headers. own_footer says
    the text already carries its unsubscribe links and postal address: headers only."""
    to = es.normalize(to)
    msg = EmailMessage(policy=_POLICY)
    msg["From"] = from_addr or os.environ.get("SES_FROM") or DEFAULT_FROM
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=MSGID_DOMAIN)
    if reply_to:
        msg["Reply-To"] = reply_to
    if unsubscribe_scope:
        url = un.unsubscribe_url(to, unsubscribe_scope)
        msg["List-Unsubscribe"] = f"<{url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        if not own_footer:
            text = text + un.footer_text(to, unsubscribe_scope)
        if html is not None and not own_footer:
            html = html + un.footer_html(to, unsubscribe_scope)
    msg.set_content(text)
    if html is not None:
        msg.add_alternative(html, subtype="html")
    return msg


def _client():
    # One attempt, short timeouts: SendEmail has no idempotency key, so a retry after a
    # lost reply can deliver a second copy.
    import boto3
    from botocore.config import Config
    return boto3.client("sesv2", region_name=region(),
                        config=Config(retries={"total_max_attempts": 1, "mode": "standard"},
                                      connect_timeout=5,
                                      read_timeout=15))


# SQLite only: how long a trace write may wait for another writer before it is skipped.
TRACE_SQLITE_TIMEOUT = 0.25


def _default_record_connect():
    """A new connection to the app database (DATA_DIR/chat_log.db, the same file as
    app.LOG_DB), used only for the ses_sends row. None under pytest, so a test never
    writes the repo's database; tests that want the record monkeypatch this or clear
    PYTEST_CURRENT_TEST with a temporary DATA_DIR. On SQLite the busy wait is
    TRACE_SQLITE_TIMEOUT, so a send never waits the usual 5 s for a lock."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return None
    from pathlib import Path
    from dashboard import db
    base = os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent.parent))
    path = str(Path(base) / "chat_log.db")
    if db.backend() == "sqlite":
        return db.connect(path, timeout=TRACE_SQLITE_TIMEOUT)
    return db.connect(path)


def _app_db_lock():
    """app._db_lock when the app is loaded and this is SQLite, else None."""
    import sys
    from dashboard import db
    if db.backend() != "sqlite":
        return None
    return getattr(sys.modules.get("app"), "_db_lock", None)


def _record_sent(message_id, tag, subject_template=None):
    """ses_sends row for one accepted message, on a connection of its own that is
    committed and closed here. Never on a caller's connection: a caller that rolls back
    after the send would take the row with it. Never raises. On SQLite it is skipped
    when app._db_lock is held, rather than making the send wait."""
    lock = None
    try:
        lock = _app_db_lock()
        if lock is not None and not lock.acquire(blocking=False):
            print("[ses-trace] send not recorded: database busy", flush=True)
            lock = None
            return
        cx = _default_record_connect()
        if cx is None:
            return
        try:
            if ses_trace.record_send(cx, message_id, tag, subject_template):
                cx.commit()
        finally:
            cx.close()
    except Exception as e:
        print(f"[ses-trace] send not recorded: {type(e).__name__}", flush=True)
    finally:
        if lock is not None:
            lock.release()


def _tag_for(sender_tag, scope):
    if sender_tag:
        return ses_trace.clean_tag(sender_tag)
    return ses_trace.caller_tag(skip_files=(__file__,),
                                default=scope if scope and scope != un.GLOBAL else None)


def send(cx, to, subject, text, html=None, *, marketing: bool, from_addr=None,
         reply_to=None, scope: str = un.GLOBAL, client=None,
         prechecked: bool = False, sender_tag=None, subject_template=None,
         own_footer: bool = False) -> dict:
    """Send one message through SES. Returns what happened, never raises on a skip.

    prechecked=True, with cx None, says the caller already ran block_reason and closed
    its connection, so no database connection is held across the network call.
    `client` is for tests. Without one, a pytest run never reaches AWS.

    sender_tag names the calling feature in ses_sends and the log, so a later bounce
    or complaint can be traced to it. Without one, the calling function's name is used.
    subject_template is the subject before personalisation, when the caller has one;
    without it no subject is kept for this message. The send is recorded on a new
    connection to the app database, never on cx. Recording never stops or changes a
    send."""
    to = es.normalize(to)
    if prechecked and cx is not None:
        raise ValueError("prechecked sends take no connection")
    if not prechecked and cx is None:
        raise ValueError("a send needs a connection for the suppression check")
    reason = None if prechecked else block_reason(cx, to, marketing=marketing)
    if reason:
        return {"skipped": "suppressed", "reason": reason}
    if not enabled():
        return {"skipped": "disabled"}
    if client is None and os.environ.get("PYTEST_CURRENT_TEST"):
        return {"skipped": "pytest"}
    msg = build_message(to, subject, text, html, from_addr=from_addr, reply_to=reply_to,
                        unsubscribe_scope=scope if marketing else None, own_footer=own_footer)
    kwargs = {
        "FromEmailAddress": msg["From"],
        "Destination": {"ToAddresses": [to]},
        "Content": {"Raw": {"Data": msg.as_bytes()}},
    }
    config_set = os.environ.get("SES_CONFIGURATION_SET", "").strip()
    if config_set:
        kwargs["ConfigurationSetName"] = config_set
    resp = (client or _client()).send_email(**kwargs)
    mid = resp.get("MessageId")
    try:
        tag = _tag_for(sender_tag, scope)
        print(f"[ses] sent tag={tag} id={mid}", flush=True)
        _record_sent(mid, tag, subject_template)
    except Exception:
        pass
    return {"sent": True, "message_id": mid}


# Reply-To for app mail sent through SES: Glen's inbox, where replies went on Gmail.
REPLY_TO = "drglenswartwout@gmail.com"


def failure_outcome(e):
    """What a raised send means: None when SES surely sent nothing, "unknown" when it may
    have taken the message. Shared by deliver and any caller that runs its own
    suppression check and calls send(prechecked=True)."""
    try:
        from botocore.exceptions import (ClientError, ConnectTimeoutError, EndpointConnectionError,
                                         NoCredentialsError, ParamValidationError,
                                         PartialCredentialsError)
        # Each of these is raised before AWS accepts anything (round 1). Never ValueError:
        # it can follow acceptance (round 2).
        sure_not_sent = (ClientError, ConnectTimeoutError, EndpointConnectionError,
                         NoCredentialsError, ParamValidationError, PartialCredentialsError)
    except Exception:
        sure_not_sent = (ImportError,)   # no SDK: nothing can have gone out
    # A 5xx, or no status at all, may follow acceptance: only a 4xx counts (rounds 1, 2).
    resp = getattr(e, "response", None)
    status = (resp.get("ResponseMetadata") or {}).get("HTTPStatusCode") \
        if isinstance(resp, dict) else None
    refused = not isinstance(resp, dict) or (status is not None and 400 <= status < 500)
    return None if (isinstance(e, sure_not_sent) and refused) else "unknown"


def deliver(connect, to, subject, text, html=None, *, marketing: bool, scope: str = un.GLOBAL,
            from_name=None, reply_to=REPLY_TO, sender_tag=None, subject_template=None,
            own_footer: bool = False):
    """Try one message through SES, for a caller that has another transport to fall back
    to. Returns (outcome, message_id). outcome is:
      "ses"         sent
      "suppressed"  this address must not get this mail; send it nowhere
      "unknown"     SES may have taken it (a timeout after the request went out); do NOT
                    fall back, or the person can get two copies
      None          SES surely sent nothing (switched off, refused, unreachable): fall back
    connect() opens a database connection. It is held only for the suppression check,
    never across the network call. Never logs the body or the address.
    sender_tag, subject_template: see send(). The trace row never uses connect()."""
    if not enabled():
        return None, None
    try:
        with connect() as cx:
            reason = block_reason(cx, to, marketing=marketing)
    except Exception as e:
        print(f"[ses] suppression check failed: {type(e).__name__}", flush=True)
        return None, None
    if reason:
        return "suppressed", None
    from_addr = None
    if from_name:
        from email.utils import formataddr, parseaddr
        from_addr = formataddr((from_name, parseaddr(os.environ.get("SES_FROM")
                                                     or DEFAULT_FROM)[1]))
    try:
        tag = _tag_for(sender_tag, scope)
    except Exception:
        tag = ses_trace.UNKNOWN
    r = None
    try:
        r = send(None, to, subject, text, html, marketing=marketing, scope=scope,
                 from_addr=from_addr, reply_to=reply_to, prechecked=True,
                 sender_tag=tag, subject_template=subject_template, own_footer=own_footer)
    except Exception as e:
        print(f"[ses] send failed: {type(e).__name__}", flush=True)
        if r is None:
            return failure_outcome(e), None
    if r.get("sent"):
        return "ses", r.get("message_id")
    return None, None
