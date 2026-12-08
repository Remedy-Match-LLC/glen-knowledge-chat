"""In-app replacements for three GoHighLevel workflows, on the sequence engine.

GHL December cut, items 3 and 8 (platform handoff 2026-11-24). GHL is cancelled on
12 Dec 2026. These put the same emails on the app's own sequence engine, sent by SES.

  welcome          replaces "E4L Onboarding Workflow" (its email "Your two free courses
                   are open"). Started where the app starts that workflow today:
                   ghl_onboard_contact and the tracking watcher's new-buyer path.
  scan-reminder    replaces "Reminder (Voice Scan) - How to Scan", which GHL chains on
                   from the welcome. Stops as soon as the person has scanned.
  reorder-reminder replaces "Client Reorder/Retention", which GHL starts when the tag
                   type:client is added. Started where the app adds that tag.

Each is behind its own environment flag, OFF unless set to exactly "1". This module
decides; it never sends. Sending stays in scripts/sequence_runner.py, which checks
suppression again at send time.

Never twice: the app "owns" a workflow only when its flag is on AND its sequence is
stored and active. While it owns one, the app stops every trigger it feeds the GHL
workflow: no direct GHL enrolment, none of GHL's trigger tags for the welcome, and no
type:client tag mirrored to GHL for the reorder reminder. While it does not own one,
nothing here changes what GHL gets. A GHL workflow can still be started from inside
GHL itself (a tag added by hand, an inbound webhook), so the GHL workflow must also be
paused when a flag is turned on. That is an operational step, stated in the PR.

Only someone GHL has not already welcomed is enrolled: the hub's copy of GHL's
"e4l account" tag means GHL's welcome already ran for that address. That tag is read
for that one purpose, never-twice with GHL. It is never read as account status.

The scan reminder comes in two wordings, picked at enrolment from the app's own record
of an Energy4Life account (has_e4l_account), never from a GHL tag or a GHL error:
  scan-reminder      for someone with an account: sign in and scan.
  scan-reminder-new  for someone without one: create the free account, then scan.
Both run under the scan reminder's flag and both end once a scan is on record.
"""
from __future__ import annotations

import json
import os

WELCOME_SLUG = "welcome"
SCAN_REMINDER_SLUG = "scan-reminder"
# The same reminder for someone with no Energy4Life account on record.
SCAN_REMINDER_NEW_SLUG = "scan-reminder-new"
SCAN_REMINDER_SLUGS = (SCAN_REMINDER_SLUG, SCAN_REMINDER_NEW_SLUG)
REORDER_SLUG = "reorder-reminder"
# The pre-existing manual sequence that carries the same five reorder emails. Anyone
# on it already has, or will get, these emails, so they are not enrolled twice.
NURTURE_SLUG = "nurture"

FLAG_WELCOME = "SEQ_WELCOME_ENABLED"
FLAG_SCAN_REMINDER = "SEQ_SCAN_REMINDER_ENABLED"
FLAG_REORDER = "SEQ_REORDER_REMINDER_ENABLED"

# Added by GHL's own E4L Onboarding workflow ("Add Tag" step), synced into the hub.
GHL_WELCOMED_TAG = "e4l account"
SCANNED_TAG = "e4l:scanned"
CLIENT_TAG = "type:client"

# GHL's E4L Onboarding triggers: "Tag added includes ...". The builder showed these
# cut off, so they are matched as prefixes. Held back from GHL while the app owns the
# welcome, or adding the tag would start GHL's copy of the same email.
GHL_WELCOME_TRIGGER_PREFIXES = ("source:pb-sig", "source:scorea", "source:podcast",
                                "source:gk-pur", "source:referral")

# GHL waits one hour after the welcome before the first scan reminder.
SCAN_REMINDER_OFFSET_MINUTES = 60


def _on(name):
    # Exactly "1". Not stripped: " 1" is a typo, and a typo must leave GHL in charge.
    return os.environ.get(name, "") == "1"


def welcome_flag():
    return _on(FLAG_WELCOME)


def scan_reminder_flag():
    # GHL starts its scan reminder from inside its welcome workflow. While GHL still
    # sends the welcome it also sends the reminder, so the app's reminder may only run
    # when the app owns the welcome too.
    return _on(FLAG_SCAN_REMINDER) and _on(FLAG_WELCOME)


def reorder_flag():
    return _on(FLAG_REORDER)


def _norm(email):
    return (email or "").strip().lower()


def _rollback(cx):
    try:
        cx.rollback()
    except Exception:  # noqa: BLE001
        pass


def _sequence_live(cx, slug):
    from dashboard import sequences as _seq
    _seq.init_tables(cx)
    s = _seq.get(cx, slug)
    return bool(s and s.get("active") and s.get("steps"))


def _live_slugs(slug):
    # GHL's welcome workflow also starts its scan reminder. Taking the welcome from
    # GHL without the reminder would leave new people with no reminder at all
    # (review round 2, final). So the app owns the welcome only while it can send
    # both scan reminder wordings too.
    if slug == WELCOME_SLUG:
        return (WELCOME_SLUG,) + SCAN_REMINDER_SLUGS
    return (slug,)


def owns(cx, slug):
    """True when the app, not GHL, sends this workflow's emails: its flag is on and
    its sequence is stored and active. Any error reads as False, which leaves GHL's
    path exactly as it was."""
    flag = {WELCOME_SLUG: welcome_flag, SCAN_REMINDER_SLUG: scan_reminder_flag,
            SCAN_REMINDER_NEW_SLUG: scan_reminder_flag,
            REORDER_SLUG: reorder_flag}.get(slug)
    if not flag or not flag():
        return False
    if slug == WELCOME_SLUG and not scan_reminder_flag():
        return False
    try:
        return all(_sequence_live(cx, s) for s in _live_slugs(slug))
    except Exception:  # noqa: BLE001
        _rollback(cx)
        return False


def owns_now(slug):
    """owns() on its own connection, for callers that hold none. Never raises."""
    try:
        from dashboard import db
        import app as _app
        with db.connect(_app.LOG_DB) as cx:
            return owns(cx, slug)
    except Exception:  # noqa: BLE001
        return False


def hub_tags(cx, email):
    """Lower-cased tags on every hub row for this address."""
    rows = cx.execute("SELECT tags FROM people WHERE lower(email)=?",
                      (_norm(email),)).fetchall()
    out = set()
    for r in rows:
        raw = r[0]
        try:
            tags = json.loads(raw) if isinstance(raw, str) else (raw or [])
        except Exception:  # noqa: BLE001
            tags = []
        out.update(str(t).strip().lower() for t in tags or [])
    return out


def has_scanned(cx, email):
    """A Bioenergetic Wellness Scan is on record: the scan mirror holds a date, or the
    hub carries the scanned tag. Raises on a database error, so a caller can hold the
    reminder rather than send it to someone who may have scanned."""
    from dashboard import scan_freshness
    scan_freshness.init_table(cx)
    if scan_freshness.latest_scan_date(cx, _norm(email)):
        return True
    return SCANNED_TAG in hub_tags(cx, email)


def _e4l_db_has_client(email):
    """The synced e4l.db lists this address in e4l_clients. Read through the app's own
    reader, read-only. A missing or unreadable file reads as False."""
    from dashboard import biofield_e4l
    ecx = biofield_e4l._connect_ro(biofield_e4l._db_path())
    if ecx is None:
        return False
    try:
        return ecx.execute("SELECT 1 FROM e4l_clients WHERE lower(trim(email))=? LIMIT 1",
                           (_norm(email),)).fetchone() is not None
    except Exception:  # noqa: BLE001
        return False
    finally:
        ecx.close()


def has_e4l_account(cx, email):
    """An Energy4Life account is on the app's own record for this address: an E4L
    sign-up notice (e4l_accounts), a client row in the synced e4l.db, or a scan.
    No GHL tag and no GHL error is read. Any failure reads as False: the no-account
    wording still works for someone who has one, because the scan page it links
    recognises an existing account. The reverse would tell someone to sign in to an
    account they do not have."""
    e = _norm(email)
    if not e:
        return False
    try:
        from dashboard import e4l_account_notifications as _accts
        if _accts.has_account(cx, e):
            return True
    except Exception:  # noqa: BLE001
        _rollback(cx)
    try:
        if _e4l_db_has_client(e):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        from dashboard import scan_freshness
        scan_freshness.init_table(cx)
        return bool(scan_freshness.latest_scan_date(cx, e))
    except Exception:  # noqa: BLE001
        _rollback(cx)
        return False


def scan_reminder_slug_for(cx, email):
    """Which scan reminder wording this person gets."""
    return SCAN_REMINDER_SLUG if has_e4l_account(cx, email) else SCAN_REMINDER_NEW_SLUG


def hold_back_welcome_triggers(tags):
    """The tags minus GHL's welcome triggers. Used only while the app owns the welcome."""
    return [t for t in (tags or [])
            if not str(t or "").strip().lower().startswith(GHL_WELCOME_TRIGGER_PREFIXES)]


def _enrolled(cx, slug, email):
    return cx.execute("SELECT 1 FROM sequence_enrollments WHERE slug=? AND email=?",
                      (slug, _norm(email))).fetchone() is not None


def _enroll_at(minutes=0, base=None):
    import datetime as _dt
    from dashboard import sequences as _seq
    return _seq._now_iso((base or _seq._utcnow()) + _dt.timedelta(minutes=minutes))


def start_welcome(cx, email):
    """Enrol a new contact on the welcome and, when that flag is on too, the scan
    reminder an hour later. Returns {"owned": bool, "welcome": outcome,
    "scan_reminder": outcome}. "owned" False means GHL keeps the contact, unchanged."""
    from dashboard import email_suppression as _es, sequences as _seq
    e = _norm(email)
    out = {"owned": False, "welcome": "not owned", "scan_reminder": "not owned"}
    if not owns(cx, WELCOME_SLUG):
        return out
    out["owned"] = True
    if not e or "@" not in e:
        out["welcome"] = out["scan_reminder"] = "no address"
        return out
    _es.init_table(cx)
    if _es.is_suppressed(cx, e):
        out["welcome"] = out["scan_reminder"] = "suppressed"
        return out
    tags = hub_tags(cx, e)
    if GHL_WELCOMED_TAG in tags:
        out["welcome"] = out["scan_reminder"] = "GHL already welcomed"
        return out
    if CLIENT_TAG in tags:
        # An existing client passing through a sign-up form is not new. GHL welcomed
        # only contacts it had just created (review round 1).
        out["welcome"] = out["scan_reminder"] = "existing client"
        return out
    # One clock reading for both, so the reminder is exactly an hour after the welcome.
    now = _seq._utcnow()
    if _enrolled(cx, WELCOME_SLUG, e):
        out["welcome"] = "already enrolled"
    else:
        _seq.enroll(cx, WELCOME_SLUG, e, enrolled_at=_enroll_at(base=now))
        out["welcome"] = "enrolled"
    # From here the welcome is the app's and stored. An error in the reminder part
    # must not report owned=False, or the caller would start GHL's welcome as well
    # (review round 1). The reminder is then missed, which is logged.
    try:
        slug = scan_reminder_slug_for(cx, e)
        out["scan_reminder_variant"] = slug
        if not owns(cx, slug):
            out["scan_reminder"] = "not owned"
            print("[seq-welcome] scan reminder not owned while the welcome is",
                  flush=True)
        elif has_scanned(cx, e):
            out["scan_reminder"] = "already scanned"
        elif any(_enrolled(cx, s, e) for s in SCAN_REMINDER_SLUGS):
            out["scan_reminder"] = "already enrolled"
        else:
            _seq.enroll(cx, slug, e,
                        enrolled_at=_enroll_at(SCAN_REMINDER_OFFSET_MINUTES, base=now))
            out["scan_reminder"] = "enrolled"
    except Exception as ex:  # noqa: BLE001
        _rollback(cx)
        out["scan_reminder"] = "error"
        print(f"[seq-welcome] scan reminder enrol failed: {type(ex).__name__}", flush=True)
    return out


def start_welcome_now(email):
    """start_welcome on its own connection. Never raises: a failure here must not
    break a sign-up or an order. On any error it reports owned=False, so the caller
    keeps GHL's path, exactly as before this module existed."""
    try:
        from dashboard import db
        import app as _app
        with db.connect(_app.LOG_DB) as cx:
            return start_welcome(cx, email)
    except Exception as e:  # noqa: BLE001
        print(f"[seq-welcome] enrol failed: {type(e).__name__}", flush=True)
        return {"owned": False, "welcome": "error", "scan_reminder": "error"}


def start_welcome_for_buyer(cx, email):
    """The tracking watcher's storefront buyer. GHL welcomed only a buyer it had just
    created. The app decides from its own hub instead, before GHL is called, so a GHL
    outage or a crash between the two cannot lose the welcome (review round 2).
    start_welcome already skips an existing client."""
    return start_welcome(cx, email)


def start_welcome_for_buyer_now(email):
    """start_welcome_for_buyer on its own connection. Never raises; owned=False on error."""
    try:
        from dashboard import db
        import app as _app
        with db.connect(_app.LOG_DB) as cx:
            return start_welcome_for_buyer(cx, email)
    except Exception as e:  # noqa: BLE001
        print(f"[seq-welcome] buyer enrol failed: {type(e).__name__}", flush=True)
        return {"owned": False, "welcome": "error", "scan_reminder": "error"}


def start_reorder(cx, email):
    """Enrol a new client on the reorder reminder. Called by the classifier at the
    moment a hub row first holds both type:client and consent:opted-in. That is the
    moment the tag was first mirrored to GHL, where its tag trigger fired; cold
    contacts never reached GHL, so they never got these emails (review round 1)."""
    from dashboard import email_suppression as _es, sequences as _seq
    e = _norm(email)
    if not reorder_flag():
        return "not owned"
    # A lookup error must read "error", not "not owned": the classifier retries only
    # an error, and would otherwise write the tags and lose the enrolment for good
    # (review round 2, final). Errors raise to the caller, which reports "error".
    if not _sequence_live(cx, REORDER_SLUG):
        return "not owned"
    if not e or "@" not in e:
        return "no address"
    _es.init_table(cx)
    if _es.is_suppressed(cx, e):
        return "suppressed"
    if _enrolled(cx, NURTURE_SLUG, e):
        return "on nurture"
    if _enrolled(cx, REORDER_SLUG, e):
        return "already enrolled"
    _seq.enroll(cx, REORDER_SLUG, e, enrolled_at=_enroll_at())
    return "enrolled"


def type_client_hold_back(cx):
    """Who must not be sent type:client in GHL now, for the people mirror.
    Returns (hold_all, started): hold_all is True while the app owns the reorder
    reminder, or when that cannot be read; started is every address the app has ever
    put on the reorder reminder. Those keep the tag out of GHL even after a hand
    back, or GHL would start the five emails they already had from the app (review
    rounds 1 and 2, final). Holding a tag back for one run costs nothing: the mirror
    runs again."""
    try:
        if reorder_flag() and _sequence_live(cx, REORDER_SLUG):
            return True, set()
        from dashboard import sequences as _seq
        _seq.init_tables(cx)   # a database that never had sequences has no enrolments
        rows = cx.execute("SELECT email FROM sequence_enrollments WHERE slug=?",
                          (REORDER_SLUG,)).fetchall()
        return False, {_norm(r[0]) for r in rows}
    except Exception as ex:  # noqa: BLE001
        _rollback(cx)
        print(f"[seq-reorder] hold-back lookup failed: {type(ex).__name__}", flush=True)
        return True, set()


def held(cx, slug):
    """True when this is one of the GHL replacements and the app does not own it
    now. Its due steps then wait instead of sending: a flag turned off hands the work
    back to GHL, and the app must not keep sending its copy beside GHL's (review
    round 2). Turned back on, waiting steps resume inside the catch-up window."""
    if slug not in (WELCOME_SLUG, REORDER_SLUG) + SCAN_REMINDER_SLUGS:
        return False
    return not owns(cx, slug)


def exit_reason(cx, slug, email):
    """Why an enrolled person should get no more of this sequence, or None.
    The scan reminder ends once a scan is on record. Raises on a database error."""
    if slug in SCAN_REMINDER_SLUGS and has_scanned(cx, email):
        return "scanned"
    return None
