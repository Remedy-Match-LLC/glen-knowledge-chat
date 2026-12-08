"""Tell a client their free product review is ready.

Glen's ruling, 2026-09-09: confirming a review should email the client. Until now a
finished review sat in the portal unannounced, so anyone who did not happen to revisit
never learned it was there.

The mail carries no review text. It says the review is ready and links the person to
their own portal, which is where the text lives and where access is already gated.

Failure-isolated by design. `notify_confirmed` never raises, so a mail problem can
never roll back a confirm that already succeeded in the database.

Transport (GHL is cancelled 12 Dec 2026): SUPPLEMENT_REVIEW_EMAIL_TRANSPORT. Unset or
"ghl" sends through GoHighLevel, as before. "ses" sends through Amazon SES. Any other
value sends nothing. Both paths run the same suppression check and send the same
subject and wording. Every send is recorded in supplement_review_notices, one row per
review. On SES the row is written before the send, and a review with a row is never
mailed again, whichever path made the row.
"""
import os
import uuid
from datetime import datetime, timezone

from dashboard import db

SUBJECT = "Your supplement review is ready"

TRANSPORT_ENV = "SUPPLEMENT_REVIEW_EMAIL_TRANSPORT"
TRANSPORTS = ("ghl", "ses")


def transport():
    """'ghl' or 'ses'. Raises ValueError on any other value."""
    raw = (os.environ.get(TRANSPORT_ENV) or "").strip().lower()
    if not raw:
        return "ghl"
    if raw not in TRANSPORTS:
        raise ValueError(f"{TRANSPORT_ENV} must be 'ghl' or 'ses'")
    return raw


def _now():
    return datetime.now(timezone.utc).isoformat()


def init_notice_table(cx):
    """One row per review that has been, or is being, announced. status: 'sending'
    (claimed, SES not yet answered, or the answer could not be written), 'sent',
    'unknown' (SES may have taken it), 'failed' (SES surely sent nothing; a later
    confirm may try again)."""
    cx.execute("""CREATE TABLE IF NOT EXISTS supplement_review_notices (
        review_id INTEGER PRIMARY KEY, email TEXT, channel TEXT, status TEXT,
        message_id TEXT, claim TEXT, created_at TEXT, updated_at TEXT)""")
    cx.commit()


def _notice(cx, review_id):
    r = cx.execute("SELECT status, claim FROM supplement_review_notices WHERE review_id=?",
                   (int(review_id),)).fetchone()
    return (r[0], r[1]) if r else (None, None)


def _claim(cx, review_id, email):
    """Write the 'sending' row before the send. True when this call owns it.
    A 'failed' row (SES surely sent nothing) may be claimed again."""
    claim = uuid.uuid4().hex
    now = _now()
    cx.execute("INSERT INTO supplement_review_notices (review_id, email, channel, status, "
               "claim, created_at, updated_at) VALUES (?,?,?,?,?,?,?) "
               "ON CONFLICT(review_id) DO NOTHING",
               (int(review_id), email, "ses", "sending", claim, now, now))
    cx.execute("UPDATE supplement_review_notices SET status='sending', claim=?, channel='ses', "
               "email=?, updated_at=? WHERE review_id=? AND status='failed'",
               (claim, email, now, int(review_id)))
    cx.commit()
    status, owner = _notice(cx, review_id)
    return status == "sending" and owner == claim, claim


def _settle(cx, review_id, claim, status, message_id=None):
    cx.execute("UPDATE supplement_review_notices SET status=?, message_id=?, updated_at=? "
               "WHERE review_id=? AND claim=?",
               (status, message_id, _now(), int(review_id), claim))
    cx.commit()


def _record_ghl(cx, review_id, email, message_id):
    """The GHL path records its send after it, so a later switch to SES knows."""
    now = _now()
    cx.execute("INSERT INTO supplement_review_notices (review_id, email, channel, status, "
               "message_id, claim, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?) "
               "ON CONFLICT(review_id) DO NOTHING",
               (int(review_id), email, "ghl", "sent", message_id, None, now, now))
    # A notice first skipped under GHL_OFF and now sent closes its skip row.
    cx.execute("UPDATE supplement_review_notices SET channel='ghl', status='sent', "
               "message_id=?, updated_at=? WHERE review_id=? AND channel=?",
               (message_id, now, int(review_id), GHL_OFF_CHANNEL))
    cx.commit()


# A notice skipped because GHL_OFF was on. Recorded as 'failed' (surely sent nothing),
# which the SES claim already re-takes, under its own channel so it is told apart from
# an SES failure. Only these rows are resent by a later Confirm press (review round 1):
# with GHL_OFF unset none is ever written, so today's behaviour is unchanged.
GHL_OFF_CHANNEL = "ghl-off"


def _record_ghl_off_skip(cx, review_id, email):
    try:
        init_notice_table(cx)
        now = _now()
        cx.execute("INSERT INTO supplement_review_notices (review_id, email, channel, status, "
                   "message_id, claim, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?) "
                   "ON CONFLICT(review_id) DO NOTHING",
                   (int(review_id), email, GHL_OFF_CHANNEL, "failed", None, None, now, now))
        cx.commit()
    except Exception as e:  # noqa: BLE001 - the skip is still returned to the caller
        print(f"[review-ready] ghl-off skip not recorded: {type(e).__name__}", flush=True)
        try:
            cx.rollback()
        except Exception:
            pass


def resend_pending(cx, review_id):
    """True when this review's notice was skipped under GHL_OFF and has not gone since."""
    try:
        init_notice_table(cx)
        r = cx.execute("SELECT status, channel FROM supplement_review_notices "
                       "WHERE review_id=?", (int(review_id),)).fetchone()
    except Exception:  # noqa: BLE001
        try:
            cx.rollback()
        except Exception:
            pass
        return False
    return bool(r) and r[0] == "failed" and r[1] == GHL_OFF_CHANNEL


class _Lent:
    """Lends the open connection to ses_mail.deliver without closing it."""
    def __init__(self, cx):
        self.cx = cx

    def __enter__(self):
        return self.cx

    def __exit__(self, *exc):
        return False


def _portal_base():
    """Same rule as app.portal_base: the client portal host, read at call time."""
    base = (os.environ.get("PORTAL_BASE_URL")
            or os.environ.get("PUBLIC_BASE_URL") or "").rstrip("/")
    return base


def _product_label(name, brand):
    name = (name or "").strip()
    brand = (brand or "").strip()
    return f"{name} by {brand}" if brand else name


def body_for(product_name, product_brand, link):
    """The wording, split out so a test can read it without sending anything."""
    label = _product_label(product_name, product_brand)
    text = (
        "Aloha,\n\n"
        f"Your review of {label} is ready.\n\n"
        "It is on your Upcoming Live Events and account page, under Free Product "
        "Review:\n\n"
        f"{link}\n\n"
        "Please keep that link to yourself.\n\n"
        "With aloha,\n"
        "Dr. Glen Swartwout"
    )
    html = (
        '<div style="font-family:Arial,sans-serif;font-size:16px;line-height:1.55">'
        "<p>Aloha,</p>"
        f"<p>Your review of {label} is ready.</p>"
        "<p>It is on your account page, under Free Product Review:</p>"
        f'<p><a href="{link}">{link}</a></p>'
        "<p>Please keep that link to yourself.</p>"
        "<p>With aloha,<br>Dr. Glen Swartwout</p>"
        "</div>"
    )
    return text, html


def notify_confirmed(cx, review_id):
    """Email the client that review `review_id` is ready. Returns a small dict
    describing what happened, and never raises.

    Skips when: the row is missing, it is not confirmed, the address is suppressed,
    no portal base URL is configured, the transport flag is invalid, the chosen
    transport is not configured, or (SES) this review was already announced.
    """
    try:
        from dashboard import supplement_reviews as _sr
        row = _sr.get(cx, review_id)
        if not row:
            return {"sent": False, "reason": "no-row"}
        if row.get("status") != "confirmed":
            return {"sent": False, "reason": "not-confirmed"}
        email = (row.get("email") or "").strip().lower()
        if not email:
            return {"sent": False, "reason": "no-email"}

        try:
            from dashboard import email_suppression as _es
            if _es.is_suppressed(cx, email):
                return {"sent": False, "reason": "suppressed"}
        except Exception as e:
            # Fail closed. An unreadable suppression list is not permission to send.
            print(f"[review-ready] suppression check failed for {email}: {e!r}",
                  flush=True)
            return {"sent": False, "reason": "suppression-unreadable"}

        base = _portal_base()
        if not base:
            return {"sent": False, "reason": "no-portal-base"}

        try:
            way = transport()
        except ValueError:
            return {"sent": False, "reason": "transport-invalid"}
        if way == "ses":
            from dashboard import ses_mail as _ses
            if not _ses.enabled():
                return {"sent": False, "reason": "ses-not-enabled"}

        from dashboard import client_portal as _cp
        from dashboard import notify_state as _ns
        # Self-sufficient: the confirm action's connection has only had the review
        # tables created, so do not assume the portal tables are already there.
        _cp.init_client_portal_table(cx)
        _ns.init_table(cx)
        token = _cp.ensure_token(cx, email)
        link = f"{base}/portal/{token}"

        text, html = body_for(row.get("product_name"), row.get("product_brand"), link)
        if way == "ses":
            return _send_ses(cx, review_id, email, text, html)

        from dashboard import ghl_email as _ghl
        from dashboard.ghl import ghl_off as _ghl_off
        if _ghl_off():
            # GHL was this transport's only path. Nothing is sent and the caller sees why;
            # SUPPLEMENT_REVIEW_EMAIL_TRANSPORT=ses is the route that still sends.
            print(f"[review-ready] ghl-off: review {review_id} not notified", flush=True)
            _record_ghl_off_skip(cx, review_id, email)
            return {"sent": False, "reason": "ghl-off"}
        if not _ghl.is_configured():
            return {"sent": False, "reason": "ghl-not-configured"}
        # A notice SES sent, may have sent, or is sending is never sent again by GHL,
        # for a flag switched back from ses to ghl (review round 2). Without a row the
        # GHL path is exactly as before, so an unreadable record does not stop it.
        try:
            init_notice_table(cx)
            prior, _ = _notice(cx, review_id)
        except Exception:
            prior = None
            try:
                cx.rollback()
            except Exception:
                pass
        if prior in ("sending", "sent", "unknown"):
            return {"sent": False, "reason": "already-notified", "email": email}
        res = _ghl.send_via_ghl(email, SUBJECT, html=html, text=text) or {}
        # send_via_ghl no-ops under pytest and says so. Report that rather than
        # claiming a send, so a test run cannot read as proof that mail goes out.
        if res.get("skipped"):
            return {"sent": False, "reason": "skipped:" + str(res["skipped"]),
                    "email": email}
        try:
            init_notice_table(cx)
            _record_ghl(cx, review_id, email, res.get("id"))
        except Exception as e:
            print(f"[review-ready] GHL send not recorded: {type(e).__name__}", flush=True)
            try:
                cx.rollback()
            except Exception:
                pass
        return {"sent": True, "email": email}
    except Exception as e:
        print(f"[review-ready] send failed for review {review_id}: {e!r}", flush=True)
        return {"sent": False, "reason": "error"}


def _send_ses(cx, review_id, email, text, html):
    """Record first, then one SES send. Never raises (the caller catches too)."""
    from dashboard import ses_mail as _ses
    from dashboard import email_suppression as _es
    # The raising form of the suppression check: a database error stops the send,
    # where is_suppressed would read a missing table as "not blocked" (round 2).
    try:
        key = _es.normalize(email)
        if _es.suppression_reasons(cx, [key]).get(key):
            return {"sent": False, "reason": "suppressed"}
    except Exception as e:
        print(f"[review-ready] suppression check failed: {type(e).__name__}", flush=True)
        try:
            cx.rollback()
        except Exception:
            pass
        return {"sent": False, "reason": "suppression-unreadable"}
    init_notice_table(cx)
    owned, claim = _claim(cx, review_id, email)
    if not owned:
        return {"sent": False, "reason": "already-notified", "email": email}
    try:
        outcome, mid = _ses.deliver(lambda: _Lent(cx), email, SUBJECT, text, html,
                                    marketing=False)
    except Exception as e:
        # deliver never raises by contract. If it does, the message may be out.
        print(f"[review-ready] SES raised: {type(e).__name__}", flush=True)
        outcome, mid = "unknown", None
    status = {"ses": "sent", "unknown": "unknown", "suppressed": "suppressed"}.get(
        outcome, "failed")
    try:
        cx.rollback()   # deliver's read may leave a Postgres transaction aborted
    except Exception:
        pass
    try:
        _settle(cx, review_id, claim, status, mid)
    except Exception as e:
        # The row stays 'sending', which is never sent again. On Postgres the failed
        # UPDATE aborts the transaction the console action still holds (round 2).
        print(f"[review-ready] SES outcome not recorded: {type(e).__name__}", flush=True)
        try:
            cx.rollback()
        except Exception:
            pass
    if status == "sent":
        return {"sent": True, "email": email, "via": "ses"}
    if status == "unknown":
        return {"sent": False, "reason": "ses-outcome-unknown", "email": email}
    if status == "suppressed":
        return {"sent": False, "reason": "suppressed"}
    return {"sent": False, "reason": "ses-sent-nothing", "email": email}
