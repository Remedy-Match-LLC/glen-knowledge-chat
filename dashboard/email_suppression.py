"""Email suppression list: addresses we must stop emailing — permanent delivery
failures (hard bounces) and recipient opt-outs, told apart by bounce_type. Populated by the local bounce scanner via the
email_suppression.add console action. Spam-blocks are NOT stored here (the address
is valid — our sender reputation is the problem). Reversible: delete a row if an
address recovers.

is_suppressed is the one check every app sender calls. It reads TWO stores:
  (a) this table, any bounce_type — an address-level block, and
  (b) the People hub's `consent:unsubscribed` person tag — the person asked to stop.
A block in either store is a block. Until 2026-09-15 only (a) was read, so an
opt-out recorded only in the hub was invisible to every sender."""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone

from dashboard import db

# The People hub's refusal tag. ONE meaning: the person asked to stop email.
# Matched as a whole tag, never as a substring: `consent:sms-unsubscribed` is a
# text opt-out and must not gate email.
UNSUBSCRIBED_TAG = "consent:unsubscribed"


def init_table(cx, *, commit=True):
    cx.execute("""CREATE TABLE IF NOT EXISTS email_suppression (
        email TEXT PRIMARY KEY, bounce_type TEXT, reason TEXT,
        source TEXT, created_at TEXT DEFAULT (datetime('now')))""")
    if commit:
        cx.commit()


def _table_reason(cx, email):
    """The row's bounce_type when the address has a row, else None."""
    try:
        r = cx.execute("SELECT bounce_type FROM email_suppression WHERE email=lower(?)",
                       (email,)).fetchone()
    except db.OperationalError:
        return None
    if not r:
        return None
    return str(r[0] or "").strip() or "suppressed"


def _tags_of(raw):
    """people.tags is a JSON array stored as TEXT. Tolerate a list already decoded."""
    if isinstance(raw, (list, tuple)):
        return list(raw)
    try:
        v = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return v if isinstance(v, list) else []


def has_unsubscribed_tag(tags):
    """True when the tag list carries the exact refusal tag (whole tag, any case)."""
    return any(isinstance(t, str) and t.strip().lower() == UNSUBSCRIBED_TAG
               for t in tags or [])


def _hub_unsubscribed(cx, email):
    try:
        r = cx.execute("SELECT tags FROM people WHERE lower(email)=?", (email,)).fetchone()
    except db.OperationalError:
        return False  # no people table on this connection (a test db, a side db)
    if not r:
        return False
    return has_unsubscribed_tag(_tags_of(r[0]))


def normalize(email):
    """Trim and lowercase. '' for a blank or a non-string."""
    return email.strip().lower() if isinstance(email, str) else ""


def suppression_reason(cx, email):
    """Why this address must not be emailed, or None when it may be.

    The table's bounce_type (hard, ghl-dnd, optout, ...) when the address has a row;
    otherwise "consent:unsubscribed" when the hub person carries that exact tag.
    This is the one implementation. is_suppressed and the console check both call it."""
    email = normalize(email)
    if not email:
        return None
    reason = _table_reason(cx, email)
    if reason is not None:
        return reason
    if _hub_unsubscribed(cx, email):
        return UNSUBSCRIBED_TAG
    return None


# Addresses per IN (...) query. Postgres takes far more; this keeps one statement small.
_BATCH_IN = 500


def suppression_reasons(cx, emails):
    """suppression_reason for many addresses at once: {normalised address: reason or None}.

    The console check called suppression_reason per address, two queries each, about
    0.22 s an address on prod (2026-11-26), so 505 addresses ran past a 90 s client
    timeout. This reads both stores in two IN queries per 500 addresses.

    It gives suppression_reason's answer for every address, with two differences, both
    stricter. An address held by more than one People row is blocked if ANY row carries
    the tag, where suppression_reason reads whichever row comes first. And a database
    error raises, where suppression_reason reads it as "no row"; the console route turns
    that into a 500, so the caller fails closed (review, 2026-11-26)."""
    wanted = sorted({normalize(e) for e in emails} - {""})
    out = {e: None for e in wanted}
    if not wanted:
        return out
    for i in range(0, len(wanted), _BATCH_IN):
        part = wanted[i:i + _BATCH_IN]
        marks = ",".join("?" * len(part))
        # No except: a timeout or lock here must reach the route as a 500, so the caller
        # fails closed. A swallowed error would answer "not blocked" for the whole batch.
        rows = cx.execute(f"SELECT email, bounce_type FROM email_suppression "
                          f"WHERE email IN ({marks})", part).fetchall()
        for r in rows:
            key = normalize(r[0])
            if key in out:
                out[key] = str(r[1] or "").strip() or "suppressed"
        rest = [e for e in part if out[e] is None]
        if not rest:
            continue
        marks = ",".join("?" * len(rest))
        rows = cx.execute(f"SELECT lower(email), tags FROM people "
                          f"WHERE lower(email) IN ({marks})", rest).fetchall()
        seen = {}
        for r in rows:
            seen.setdefault(normalize(r[0]), []).append(r[1])
        for em, all_tags in seen.items():
            if em in out and any(has_unsubscribed_tag(_tags_of(t)) for t in all_tags):
                out[em] = UNSUBSCRIBED_TAG
    return out


def is_suppressed(cx, email):
    return suppression_reason(cx, email) is not None


# Rows written when GHL refused a send because the person unsubscribed in GHL (Glen, card
# #1232, 15 Dec 2026). GHL's own list is unreadable, so the refusal is the only signal.
# The label marks the rows this path wrote, and the undo removes nothing else.
GHL_REFUSAL_SOURCE = "ghl-send-refusal"
GHL_REFUSAL_REASON = "GHL email service: unsubscribed"


def add(cx, email, bounce_type, reason, source, *, overwrite=True, commit=True):
    """Record an address-level block.

    overwrite=False keeps an existing row exactly as it is, except the two kinds that can be
    undone: a GHL_REFUSAL_SOURCE row and an EBOOK_HOLD_SOURCE row.
    The People hub upsert uses that, so an hourly GHL sync never rewrites a bounce
    scanner's row or downgrades an opt-out. commit=False lets a caller that holds the
    transaction (the hub upsert) keep holding it. Returns the rows written, 0 or 1."""
    if not email:
        return 0
    if overwrite:
        conflict = ("DO UPDATE SET bounce_type=excluded.bounce_type, "
                    "reason=excluded.reason, source=excluded.source")
    else:
        conflict = "DO NOTHING"
    cur = cx.execute(f"""INSERT INTO email_suppression(email,bounce_type,reason,source)
        VALUES(lower(?),?,?,?) ON CONFLICT(email) {conflict}""",
                     (email.strip().lower(), bounce_type, reason, source))
    written = cur.rowcount
    if not written:
        # These two kinds of row can be undone. A block found elsewhere takes one over, so
        # the undo can never lift that later block. A separate UPDATE, because ON CONFLICT DO UPDATE ... WHERE locks rows it leaves alone on Postgres,
        # and the hub sync would hold up a person's own unsubscribe.
        for label in (GHL_REFUSAL_SOURCE, EBOOK_HOLD_SOURCE):
            if label != source and not written:
                written = cx.execute(
                    "UPDATE email_suppression SET bounce_type=?, reason=?, source=? "
                    "WHERE email=? AND source=?",
                    (bounce_type, reason, source, normalize(email), label)).rowcount
    if commit:
        cx.commit()
    return written


def add_ghl_refusals(cx, emails):
    """Block addresses GHL refused as unsubscribed. An existing row is left exactly as it
    is. Returns the number of rows written. The caller commits."""
    return sum(add(cx, email, "ghl-dnd", GHL_REFUSAL_REASON, GHL_REFUSAL_SOURCE,
                   overwrite=False, commit=False)
               for email in sorted({normalize(e) for e in emails} - {""}))


def remove_ghl_refusal(cx, email):
    """Undo one add_ghl_refusals row. Returns 1 or 0. Any other block
    recorded since has replaced the label, so that block stays. The caller commits."""
    return cx.execute("DELETE FROM email_suppression WHERE email=? AND source=?",
                      (normalize(email), GHL_REFUSAL_SOURCE)).rowcount


def list_recent(cx, limit=200):
    cx.row_factory = sqlite3.Row
    return [dict(r) for r in cx.execute(
        "SELECT * FROM email_suppression ORDER BY created_at DESC LIMIT ?", (limit,))]


# Glen, card #1329, 2026-12-17: "Stop mailing the 1,760 and keep their records. Anyone
# real can sign up again through the fixed form." So this block, and no other kind, lifts
# when that address signs up again and passes the form's human check.
EBOOK_HOLD = "held"
EBOOK_HOLD_SOURCE = "ebook-signup-hold"


def blocks_service_mail(cx, email):
    """is_suppressed for mail a person's own order, visit or request brings: an invoice, a
    sign-in link, their scan. A held sign-up never asked us to stop, so it still comes."""
    if not is_suppressed(cx, email):
        return False
    email = normalize(email)        # an unsubscribe tag on the person still counts behind a hold
    return _table_reason(cx, email) != EBOOK_HOLD or _hub_unsubscribed(cx, email)


# Internal notices the app sends to the business's own staff: the owner's Gmail and Rae.
# Glen's own People record carries consent:unsubscribed, so from 10 Sep 2026 every notice
# to him ("Invoice ... changed by customer", "Payment claimed ...") was skipped as if he
# were a client who had asked to stop (2026-12-22).
#
# An internal notice reaches a staff address past a marketing unsubscribe, an opt-out row,
# a GHL DND or a sign-up hold. Only a hard bounce or a spam complaint still blocks it.
#
# This list must NEVER include marketing, sequences, broadcasts, review invites, or
# anything sent to a client. A type is exempt only when it is named here AND the address is
# in INTERNAL_STAFF_ADDRESSES. A notice type added here needs its call site to pass notice=.
INTERNAL_NOTICE_TYPES = frozenset({
    "invoice_changed_by_customer",   # "Invoice {ref} changed by customer"
    "order_cancelled_by_customer",   # "Order {ref} CANCELLED by customer"
    "payment_claimed",               # "Payment claimed: invoice {ref}"
    "invoice_overpaid",              # "Overpaid: invoice {ref}"
    "invoice_waiting_for_rae",       # "Invoice waiting for you: ..." / "N invoices waiting"
    "kloud_enquiry_staff",           # "Kloud enquiry: ..."
    "store_order_staff",             # "New store order {ref}: ..."
    "stock_alert",                   # "Low stock: ..." / "Under one month of ..."
    "usps_price_watch",              # "USPS shipping price ..." / "USPS price check ..."
    "stripe_card_failure",           # "Card payment failure (Stripe)"
    "cc_first_signup",               # "First Continuous Care signup"
    "triage_digest",                 # "[Triage digest] N open item(s)"
    "answer_audit",                  # "[Answer audit] N question(s) flagged"
    "practitioner_registration_rae", # "New practitioner portal registration: ..."
    "resale_licence_rae",            # "Resale license submitted for reselling activation"
    "wholesale_application_rae",     # "New wholesale application: ..."
    "practitioner_finder_failure",   # "[practitioner-finder] {adapter} failed"
})

# The business's own inboxes. A client address can never be exempt, whatever notice it is.
INTERNAL_STAFF_ADDRESSES = frozenset({"drglenswartwout@gmail.com", "suerae1111@gmail.com"})

# What still blocks an internal notice: the address is dead, or its owner marked us as spam.
_INTERNAL_NOTICE_BLOCKS = frozenset({"hard", "complaint"})


def is_internal_notice(notice, email, promo=False):
    """True when this send is a named internal notice to a staff inbox. A promo send
    never is, whatever notice it names: promo always wins."""
    if promo:
        return False
    return notice in INTERNAL_NOTICE_TYPES and normalize(email) in INTERNAL_STAFF_ADDRESSES


def blocks_internal_notice(cx, email):
    """For an internal notice to a staff inbox: only a hard bounce or a complaint blocks."""
    return _table_reason(cx, normalize(email)) in _INTERNAL_NOTICE_BLOCKS


def _ebook_signups(cx, start, end):
    """Who signed up for a free e-book between two ISO times and is not a person we know."""
    people = {normalize(r[0]) for r in cx.execute("SELECT email FROM people").fetchall()}
    got = {normalize(r[0]) for r in cx.execute(
        "SELECT email FROM ebook_library_welcome_sent WHERE sent_at >= ? AND sent_at < ?",
        (start, end)).fetchall()}
    return got - people - {""}


def ebook_hold_counts(cx, start, end):
    """What the hold covers, read from the tables: never from what a write intended."""
    group = _ebook_signups(cx, start, end)
    rows = {normalize(r[0]): (r[1], r[2]) for r in cx.execute(
        "SELECT email, bounce_type, source FROM email_suppression").fetchall()}
    held = {e for e, r in rows.items() if r == (EBOOK_HOLD, EBOOK_HOLD_SOURCE)}
    free = group - set(rows)
    return {"digest": hashlib.sha256("\n".join(sorted(free)).encode()).hexdigest()[:16],
            "signups": len(group), "held": len(group & held),
            "blocked_otherwise": len((group & set(rows)) - held),
            "not_blocked": len(free), "held_outside_group": len(held - group)}


def hold_ebook_signups(cx, start, end, digest):
    """Hold every one of them not already blocked, if they are still exactly the addresses
    `digest` was made from; else None and nothing is written. An existing row is never
    touched. Returns the rows written. The caller commits."""
    blocked = {normalize(r[0]) for r in cx.execute("SELECT email FROM email_suppression").fetchall()}
    group = sorted(_ebook_signups(cx, start, end) - blocked)
    if hashlib.sha256("\n".join(group).encode()).hexdigest()[:16] != digest:
        return None
    return sum(cx.execute(
        "INSERT INTO email_suppression(email,bounce_type,reason,source) VALUES(?,?,?,?) "
        "ON CONFLICT(email) DO NOTHING",
        (e, EBOOK_HOLD, "e-book sign-up, no other record (card #1329)", EBOOK_HOLD_SOURCE)).rowcount
        for e in group)


def lift_ebook_hold(cx, email=None):
    """Lift the hold on one address, or on all when email is None. A row that has since
    become an opt-out, a bounce or a complaint no longer matches, and stays."""
    sql, args = ("DELETE FROM email_suppression WHERE bounce_type=? AND source=?",
                 [EBOOK_HOLD, EBOOK_HOLD_SOURCE])
    if email is not None:
        sql, args = sql + " AND email=?", args + [normalize(email)]
    return cx.execute(sql, args).rowcount


def add_scope_optout(cx, email, scope):
    """Stop one kind of email only, such as the free e-books. Every other email, and the
    suppression list above, is untouched. The caller commits."""
    _init_scopes(cx)
    cx.execute("INSERT OR IGNORE INTO email_scope_optouts (email, scope, created_at) VALUES (?,?,?)",
               (normalize(email), scope, datetime.now(timezone.utc).isoformat()))


def scope_opted_out(cx, email, scope):
    _init_scopes(cx)
    return cx.execute("SELECT 1 FROM email_scope_optouts WHERE email=? AND scope=?",
                      (normalize(email), scope)).fetchone() is not None


def _init_scopes(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS email_scope_optouts ("
               "email TEXT, scope TEXT, created_at TEXT, PRIMARY KEY(email, scope))")


def add_optout(cx, email, source):
    """Record a recipient-initiated opt-out. Distinct from a bounce: the address is
    valid, the person asked us to stop. Stored here so every sender that already
    calls is_suppressed honors it with no further change. Never downgrades an
    existing hard bounce — a dead address stays dead. A held sign-up becomes a real opt-out."""
    if not email:
        return
    cx.execute("""INSERT INTO email_suppression(email,bounce_type,reason,source)
        VALUES(lower(?),'optout','recipient unsubscribed',?)
        ON CONFLICT(email) DO UPDATE SET source=excluded.source, bounce_type=
            CASE WHEN email_suppression.bounce_type='held' THEN 'optout'
                 ELSE email_suppression.bounce_type END""",
        (email.strip().lower(), source))
    cx.commit()
