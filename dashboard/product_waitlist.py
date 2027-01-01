"""Free waiting lists for a product that is not on sale yet.

First list, 2026-09-28: Retina Renew, on the Neuro-Magnesium presale page (production's brief,
production/05 Formulations/retina-renew-neuro-magnesium/2026-09-28/waitlist-brief.md). Glen:
"yes in GHL for now, but make sure we are mirroring that in house". So a sign-up is recorded
here first, with the consent wording it was given. Once its owner clicks the confirmation link
(Glen, 2026-09-29), it is tagged on the person's own record and only then mirrored to
GoHighLevel through ghl_write_queue. The in-house copy is the source of truth.

The consent covers the launch email only: a sign-up never adds consent:opted-in, which drives
recurring mail. Anyone who reserves the founding batch is left out at send time; their tag
stays, as history.

Second list, 2026-10-09: Scar Soft Drink, which is `waitlist_only` until tetrahydrocurcumin is
in stock (spec production/05 Formulations/_store-updates/2026-10-09-scar-reduction-program.md).
Every string a person sees is per list (TEXTS); each row stores the consent it was given, and
each list has its own daily send allowance.
"""
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from dashboard import ghl_queue as _gq
from dashboard import people as _pe

# One list per product slug, with the tag it carries in house and in GoHighLevel.
LISTS = {"neuro-magnesium": "retina-renew-waitlist",
         "scar-soft-drink": "scar-soft-drink-waitlist",
         "fungal-nail-repair": "fungal-nail-repair-waitlist",
         "alkalize-bicarbonate-blend": "alkalize-bicarbonate-blend-waitlist",
         "seaamino-syntropy": "seaamino-syntropy-waitlist",
         # Card 1874 (Glen, 2026-12-31). Both catalogue records are one bottle (FileMaker
         # 575), so both slugs share one list and one tag.
         "cinnamon-blue": "cinnamon-blue-waitlist",
         "cinnamon-blue-drops": "cinnamon-blue-waitlist"}

# Every string a person sees, per list. Retina Renew's are Glen's approved wording of
# 2026-09-29, word for word, except the consent (Glen, 2026-10-09: "fix Retina Renew also";
# the old text promised "nothing else unless you ask", untrue for people already on the
# mailing list). Scar Soft Drink's: Glen, 2026-10-09, "other 5 are fine" and "yes" to the
# consent. `reserve_line` is Retina Renew's only: Scar Soft Drink has nothing to reserve.
TEXTS = {
    "neuro-magnesium": {
        "product": "Retina Renew",
        "consent": ("We will email you when Retina Renew launches. Joining this list does not "
                    "add you to any other mailing list."),
        "intro": ("Leave your email and we will send you one email when Retina Renew launches. "
                  "No card, no charge."),
        "reserve_line": "Not ready to reserve? Join the waiting list.",
        "subject": "Confirm your Retina Renew launch email",
        "body_lead": "Please confirm you'd like an email when Retina Renew launches:",
        "page_title": "Confirm your Retina Renew launch email",
        "success": "You're on the list. We'll email you when Retina Renew is ready.",
    },
    "scar-soft-drink": {
        "product": "Scar Soft Drink",
        "consent": ("We will email you when Scar Soft Drink and the new Scar Support Program "
                    "bundles are ready to order. Joining this list does not add you to any "
                    "other mailing list."),
        "intro": ("Scar Soft Drink is not ready to order yet. Join the waiting list and we will "
                  "email you when Scar Soft Drink and the new Scar Support Program bundles "
                  "are ready. No card, no charge."),
        "reserve_line": "",
        "subject": "Confirm your Scar Soft Drink email",
        "body_lead": ("Please confirm you'd like an email when Scar Soft Drink and the new Scar "
                      "Support Program bundles are ready to order:"),
        "page_title": "Confirm your Scar Soft Drink email",
        "success": ("We'll email you when Scar Soft Drink and the new Scar Support Program "
                    "bundles are ready."),
    },
    # Third list, 2026-10-10: Fungal Nail Repair has never been made. Glen: "the
    # formulation needs completion and production" (formulation tab, via formulation-1b).
    # Wording modelled on Scar Soft Drink's; approved by Glen 2026-10-10 (platform tab).
    "fungal-nail-repair": {
        "product": "Fungal Nail Repair",
        "consent": ("We will email you when Fungal Nail Repair is ready to order. Joining this "
                    "list does not add you to any other mailing list."),
        "intro": ("Fungal Nail Repair is not ready to order yet. Join the waiting list and we "
                  "will email you when it is ready. No card, no charge."),
        "reserve_line": "",
        "subject": "Confirm your Fungal Nail Repair email",
        "body_lead": "Please confirm you'd like an email when Fungal Nail Repair is ready to order:",
        "page_title": "Confirm your Fungal Nail Repair email",
        "success": "We'll email you when Fungal Nail Repair is ready.",
    },
    # Fourth list, 2026-10-20: Alkalize Bicarbonate Blend is out of stock and being
    # reformulated. Glen: "Take back orders, or a waiting list." He approved `intro` and
    # `consent` word for word (platform tab, 2026-10-20). The other fields are Fungal Nail
    # Repair's with the product name swapped.
    "alkalize-bicarbonate-blend": {
        "product": "Alkalize Bicarbonate Blend",
        "consent": ("We will email you when Alkalize Bicarbonate Blend is ready to order. "
                    "Joining this list does not add you to any other mailing list."),
        "intro": ("Alkalize Bicarbonate Blend is not ready to order yet. Join the waiting list "
                  "and we will email you when it is ready. No card, no charge."),
        "reserve_line": "",
        "subject": "Confirm your Alkalize Bicarbonate Blend email",
        "body_lead": ("Please confirm you'd like an email when Alkalize Bicarbonate Blend is "
                      "ready to order:"),
        "page_title": "Confirm your Alkalize Bicarbonate Blend email",
        "success": "We'll email you when Alkalize Bicarbonate Blend is ready.",
    },
    # Fifth list, 2026-12-23: SeaAmino Syntropy is being reformulated (Glen: "put a note that
    # it's in reformulation and that people can sign up on a waiting list rather than
    # order"). Every string is Glen's approved wording, cards #1526 and #1528. The intro is
    # his four page lines, shown as one paragraph. `success` is his original email opening,
    # moved to the page they reach after confirming, where it is true.
    "seaamino-syntropy": {
        "product": "SeaAmino Syntropy",
        "consent": "Yes, email me when SeaAmino Syntropy is ready. This consent covers that email only.",
        "intro": ("SeaAmino Syntropy is being reformulated. It is not available to order while that "
                  "work is under way. Join the waiting list and we will email you when the new "
                  "formulation is ready. No card, no charge."),
        "reserve_line": "",
        "subject": "Confirm your SeaAmino Syntropy email",
        "body_lead": "Please confirm you'd like an email when SeaAmino Syntropy is ready:",
        "page_title": "Confirm your SeaAmino Syntropy email",
        "success": ("Thank you. You are on the waiting list for SeaAmino Syntropy. We will email you "
                    "when the new formulation is ready."),
    },
    # Sixth list, card 1874 (Glen, 2026-12-31, approved): the six lines word for word. No
    # reason sentence in the lines themselves. Glen's intent was "offer a waiting list for the
    # new formulation" (production/STATE.md); the six lines make no reformulation claim.
    "cinnamon-blue": {
        "product": "Cinnamon Blue",
        "consent": "Yes, email me when Cinnamon Blue is ready. This consent covers that email only.",
        "intro": ("Cinnamon Blue is not ready to order yet. Join the waiting list and we will email "
                  "you when it is. No card, no charge."),
        "reserve_line": "",
        "subject": "Confirm your Cinnamon Blue email",
        "body_lead": "Please confirm you'd like an email when Cinnamon Blue is ready:",
        "page_title": "Confirm your Cinnamon Blue email",
        "success": ("Thank you. You are on the waiting list for Cinnamon Blue. We will email you "
                    "when it is ready to order."),
    },
}
# Retina Renew's consent, kept as the module constant earlier code and tests import.
# The Cinnamon Blue twin shares the same approved words (card 1874).
TEXTS["cinnamon-blue-drops"] = TEXTS["cinnamon-blue"]
CONSENT_TEXT = TEXTS["neuro-magnesium"]["consent"]
# What Retina Renew rows signed up before 2026-10-09 agreed to. They keep it: a stored
# consent is never rewritten.
RETINA_CONSENT_BEFORE_2026_10_09 = ("We will email you when Retina Renew launches, and nothing "
                                    "else unless you ask.")
# Glen, 2026-09-29 ("confirm email"): a sign-up counts only once its owner clicks the link.
CONFIRM_DAYS = 30
RESEND_MINUTES = 10
# Round 3: one address gets at most MAX_SENDS confirmation emails, and each list at most
# DAILY_SENDS a day, so the form cannot be used to flood an inbox or Glen's Gmail quota.
# Per list since 2026-10-09, so Scar sign-ups never use up Retina Renew's allowance.
MAX_SENDS = 3
DAILY_SENDS = 200


def _now():
    return datetime.now(timezone.utc).isoformat()


def _norm(email):
    return (email or "").strip().lower()


def init_table(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS product_waitlist ("
               "product_slug TEXT NOT NULL, email TEXT NOT NULL, first_name TEXT DEFAULT '', "
               "consent_text TEXT NOT NULL, created_at TEXT NOT NULL, emailed_at TEXT DEFAULT '', "
               "confirm_hash TEXT DEFAULT '', confirm_sent_at TEXT DEFAULT '', "
               "confirmed_at TEXT DEFAULT '', confirm_sends INTEGER DEFAULT 0, "
               "PRIMARY KEY (product_slug, email))")
    # Confirmation emails sent, per list per UTC day (review round 2, 2026-10-09). A row's
    # confirm_sent_at is overwritten on a resend, so counting rows missed every resend.
    cx.execute("CREATE TABLE IF NOT EXISTS product_waitlist_sends ("
               "product_slug TEXT NOT NULL, day TEXT NOT NULL, sends INTEGER NOT NULL DEFAULT 0, "
               "PRIMARY KEY (product_slug, day))")
    cx.commit()


def _table_missing(exc):
    """True only for "this table does not exist", never a missing column or other failure."""
    try:
        import psycopg
        if isinstance(exc, psycopg.errors.UndefinedTable):
            return True
    except ImportError:
        pass
    import sqlite3
    return isinstance(exc, sqlite3.OperationalError) and "no such table" in str(exc).lower()


def _person_email(cx, email):
    """The surviving person's address: a merged-away address tags the survivor (round 1)."""
    from dashboard import person_aliases as _pa
    cx.execute("SAVEPOINT waitlist_alias")
    try:
        out = _pa.canonical_email(cx, email) or email
    except Exception as exc:  # noqa: BLE001
        # Undo only this lookup: a full rollback would drop the caller's open writes.
        try:
            cx.execute("ROLLBACK TO SAVEPOINT waitlist_alias")
            cx.execute("RELEASE SAVEPOINT waitlist_alias")
        except Exception:  # noqa: BLE001
            raise exc
        # Only a missing alias TABLE means "no aliases". A missing column, timeout or lock
        # raises, or _reserved could miss a reserver filed under a merged-away address
        # (rounds 2 and 3).
        if _table_missing(exc):
            return email
        raise
    cx.execute("RELEASE SAVEPOINT waitlist_alias")
    return out


def _listed_row(cx, slug, email):
    return cx.execute("SELECT confirmed_at, confirm_sent_at, COALESCE(confirm_sends, 0) "
                      "FROM product_waitlist WHERE product_slug=? AND email=?",
                      (slug, email)).fetchone()


def clean_first_name(raw):
    """A first name of letters, spaces, hyphens and apostrophes, or '' (round 3): it goes into
    an email sent from Glen's Gmail, so nothing else may ride in it."""
    name = " ".join(str(raw or "").split())[:40]
    ok = all(ch.isalpha() or ch in " -'’." for ch in name)
    return name if name and ok and any(ch.isalpha() for ch in name) else ""


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def _sent_today(cx, slug):
    """Confirmation emails this list sent today (UTC), resends included."""
    row = cx.execute("SELECT sends FROM product_waitlist_sends WHERE product_slug=? AND day=?",
                     (slug, _today())).fetchone()
    return int(row[0]) if row else 0


def _count_send(cx, slug):
    cx.execute("INSERT INTO product_waitlist_sends (product_slug, day, sends) VALUES (?,?,1) "
               "ON CONFLICT (product_slug, day) DO UPDATE SET sends = product_waitlist_sends.sends + 1",
               (slug, _today()))


def texts(slug):
    """The strings a person sees for this list, or None when there is no list."""
    return TEXTS.get(slug)


def _hash(token):
    return hashlib.sha256((token or "").encode()).hexdigest()


def _ago(ts):
    try:
        return datetime.now(timezone.utc) - datetime.fromisoformat(ts)
    except (TypeError, ValueError):
        return timedelta.max


def _tag_person(cx, email, tag, first_name, slug):
    """Add the tag to the person's own record, creating a minimal person if needed. The write
    applies only if the tags are unchanged since read, so a tag another worker removed
    meanwhile (an opt-out) is never written back (review round 2)."""
    for _ in range(5):
        row = cx.execute("SELECT id, tags FROM people WHERE lower(email)=?", (email,)).fetchone()
        if row is None:
            cx.execute("INSERT INTO people (email, name, source, tags, created_at, updated_at) "
                       "VALUES (?,?,?,?,?,?) ON CONFLICT (email) DO NOTHING",
                       (email, (first_name or "").strip()[:80], "waitlist:" + slug,
                        json.dumps([tag]), _now(), _now()))
            continue
        raw = row[1] or "[]"
        tags = _pe.set_person_tags(json.loads(raw), add=[tag])
        if tag in json.loads(raw):
            return
        cur = cx.execute("UPDATE people SET tags=? WHERE id=? AND COALESCE(tags,'[]')=?",
                         (json.dumps(tags), row[0], raw))
        if getattr(cur, "rowcount", 1):
            return


def sign_up(cx, slug, email, *, first_name=""):
    """Record a sign-up and return (status, token). The token goes in the confirmation email;
    only its hash is stored. Nothing is tagged or mirrored until confirm().

    'new'       a new sign-up; send the email.
    'resend'    signed up before, not confirmed, last email over RESEND_MINUTES ago; send again.
    'throttled' signed up before, not confirmed, emailed recently; send nothing.
    'capped'    this address, or the whole list today, has had its confirmation emails.
    'existing'  already confirmed (or a simultaneous duplicate); send nothing. Commits."""
    if slug not in LISTS:
        raise ValueError("no waiting list for this product")
    e = _norm(email)
    if not e:
        raise ValueError("email required")
    init_table(cx)
    e = _norm(_person_email(cx, e))
    row = _listed_row(cx, slug, e)
    token = secrets.token_urlsafe(24)
    if row is not None:
        if (row[0] or "").strip():
            return ("existing", None)
        if _ago(row[1]) < timedelta(minutes=RESEND_MINUTES):
            return ("throttled", None)
        if int(row[2] or 0) >= MAX_SENDS or _sent_today(cx, slug) >= DAILY_SENDS:
            return ("capped", None)
        cx.execute("UPDATE product_waitlist SET confirm_hash=?, confirm_sent_at=?, "
                   "confirm_sends=COALESCE(confirm_sends,0)+1 "
                   "WHERE product_slug=? AND email=? AND COALESCE(confirmed_at,'')=''",
                   (_hash(token), _now(), slug, e))
        _count_send(cx, slug)
        cx.commit()
        return ("resend", token)
    if _sent_today(cx, slug) >= DAILY_SENDS:
        return ("capped", None)
    cur = cx.execute("INSERT INTO product_waitlist (product_slug, email, first_name, consent_text, "
                     "created_at, confirm_hash, confirm_sent_at, confirm_sends) "
                     "VALUES (?,?,?,?,?,?,?,1) ON CONFLICT (product_slug, email) DO NOTHING",
                     (slug, e, clean_first_name(first_name), TEXTS[slug]["consent"], _now(),
                      _hash(token), _now()))
    if not getattr(cur, "rowcount", 1):
        cx.commit()
        return ("existing", None)
    _count_send(cx, slug)
    cx.commit()
    return ("new", token)


def token_status(cx, token):
    """(slug, "pending" | "confirmed") for a confirmation token, or (None, None) for an
    unknown, replaced or expired one. Read-only: it never confirms."""
    if not token:
        return (None, None)
    init_table(cx)
    row = cx.execute("SELECT product_slug, confirm_sent_at, confirmed_at FROM product_waitlist "
                     "WHERE confirm_hash=?", (_hash(token),)).fetchone()
    if not row or row[0] not in LISTS:
        return (None, None)
    if (row[2] or "").strip():
        return (row[0], "confirmed")
    if _ago(row[1]) > timedelta(days=CONFIRM_DAYS):
        return (None, None)
    return (row[0], "pending")


def confirm(cx, token):
    """The owner clicked the link: mark the sign-up confirmed, tag the person in house and
    queue ONE GoHighLevel tag_add. Returns the product slug, or None for an unknown, replaced
    or expired link. A second click on a used link changes nothing and still returns the slug."""
    if not token:
        return None
    init_table(cx)
    row = cx.execute("SELECT product_slug, email, first_name, confirm_sent_at, confirmed_at "
                     "FROM product_waitlist WHERE confirm_hash=?", (_hash(token),)).fetchone()
    if row is None:
        return None
    slug, e, first_name, sent_at, confirmed_at = row
    if (confirmed_at or "").strip():
        return slug
    if _ago(sent_at) > timedelta(days=CONFIRM_DAYS):
        return None
    cur = cx.execute("UPDATE product_waitlist SET confirmed_at=? WHERE product_slug=? AND email=? "
                     "AND COALESCE(confirmed_at,'')=''", (_now(), slug, e))
    if not getattr(cur, "rowcount", 1):
        cx.commit()
        return slug                        # another click confirmed it a moment ago
    tag = LISTS[slug]
    _tag_person(cx, e, tag, first_name, slug)
    _gq.init_ghl_queue_table(cx)
    _gq.enqueue(cx, op="tag_add", email=e, payload={"tags": [tag]}, actor="waitlist:" + slug)
    cx.commit()
    return slug


def _reserved(cx, slug):
    """Emails holding a live founding reservation.

    A missing subscriptions table, or a table without the founding columns, means none
    exist: the reserve and ship paths add those columns before they write any
    reservation (subscriptions.migrate_add_founding_columns). Production has the table
    without the columns, and the old check raised UndefinedColumn there, so no launch
    email could ever be sent (2026-11-12). Any OTHER failure still raises, because
    failing open would email every reserver (round 2).

    The lookup runs inside a savepoint, as count_founding does. On Postgres a failed
    SELECT aborts the whole transaction; rolling back to the savepoint undoes only it."""
    from dashboard import subscriptions as _subs   # lazy: avoids an import cycle
    cx.execute("SAVEPOINT waitlist_reserved")
    try:
        rows = cx.execute(
            "SELECT email FROM subscriptions WHERE founding=1 AND founding_slug=? "
            "AND status!='cancelled'", (slug,)).fetchall()
    except Exception as exc:
        try:
            cx.execute("ROLLBACK TO SAVEPOINT waitlist_reserved")
            cx.execute("RELEASE SAVEPOINT waitlist_reserved")
        except Exception:
            raise exc       # a dead connection: report the lookup's own failure
        if _subs._schema_missing(exc):
            return set()
        raise
    cx.execute("RELEASE SAVEPOINT waitlist_reserved")
    return {_norm(_person_email(cx, _norm(r[0]))) for r in rows}


def _unmailable(cx):
    """Addresses the launch email must skip: suppressed (bounced) or unsubscribed."""
    out = set()
    cx.execute("SAVEPOINT waitlist_suppression")
    try:
        out |= {_norm(r[0]) for r in cx.execute("SELECT email FROM email_suppression").fetchall()}
        cx.execute("RELEASE SAVEPOINT waitlist_suppression")
    except Exception as exc:  # noqa: BLE001
        # Undo only this lookup: a full rollback would drop the caller's open writes.
        try:
            cx.execute("ROLLBACK TO SAVEPOINT waitlist_suppression")
            cx.execute("RELEASE SAVEPOINT waitlist_suppression")
        except Exception:  # noqa: BLE001
            raise exc
        # Only a missing table means "nobody suppressed". A timeout or lock raises, or a
        # bounced address would get the launch email (round 3).
        from dashboard import subscriptions as _subs
        if not _subs._schema_missing(exc):
            raise
    for e, t in cx.execute("SELECT email, tags FROM people WHERE tags LIKE ?",
                           ('%"consent:unsubscribed"%',)).fetchall():
        if "consent:unsubscribed" in json.loads(t or "[]"):
            out.add(_norm(e))
    return out


def waiters_to_email(cx, slug):
    """Who gets the launch email: confirmed, not yet emailed, not holding a founding
    reservation, not suppressed and not unsubscribed."""
    init_table(cx)
    skip = _reserved(cx, slug) | _unmailable(cx)
    rows = cx.execute("SELECT email, first_name, created_at FROM product_waitlist "
                      "WHERE product_slug=? AND COALESCE(emailed_at,'')='' "
                      "AND COALESCE(confirmed_at,'')<>'' ORDER BY created_at",
                      (slug,)).fetchall()
    return [{"email": r[0], "first_name": r[1], "created_at": r[2]}
            for r in rows if _norm(r[0]) not in skip]


def mark_emailed(cx, slug, email):
    cx.execute("UPDATE product_waitlist SET emailed_at=? WHERE product_slug=? AND email=?",
               (_now(), slug, _norm(email)))
    cx.commit()


def counts(cx, slug):
    """In-house sign-ups beside the in-house tag and the GoHighLevel queue, so drift shows."""
    init_table(cx)
    tag = LISTS.get(slug, "")
    signed = cx.execute("SELECT COUNT(*) FROM product_waitlist WHERE product_slug=?", (slug,)).fetchone()[0]
    confirmed = cx.execute("SELECT COUNT(*) FROM product_waitlist WHERE product_slug=? "
                           "AND COALESCE(confirmed_at,'')<>''", (slug,)).fetchone()[0]
    emailed = cx.execute("SELECT COUNT(*) FROM product_waitlist WHERE product_slug=? "
                         "AND COALESCE(emailed_at,'')<>''", (slug,)).fetchone()[0]
    tagged = sum(1 for (t,) in cx.execute("SELECT tags FROM people WHERE tags LIKE ?",
                                           (f'%"{tag}"%',)).fetchall()
                 if tag in json.loads(t or "[]"))
    queued = sum(1 for (p,) in cx.execute("SELECT payload_json FROM ghl_write_queue "
                                           "WHERE op='tag_add' AND actor=?",
                                           ("waitlist:" + slug,)).fetchall()
                 if tag in (json.loads(p or "{}").get("tags") or []))
    return {"signed_up": signed, "confirmed": confirmed, "tagged_in_house": tagged,
            "ghl_queued": queued, "emailed": emailed}
