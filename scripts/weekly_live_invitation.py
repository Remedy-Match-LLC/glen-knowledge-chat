#!/usr/bin/env python3
"""Prepare and send the Wednesday community invitation through GHL.

The script is intended for a Render one-off job so it has the same production
database and secret environment as MyHealingOasis.  It is idempotent by logical
campaign ID and schedules batches of at most 100 at 15-minute intervals.
"""

import argparse
import html
import http.client
import json
import re
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

# Render invokes operational scripts by file path as well as with ``python -m``.
# Keep the repository root importable in both modes.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Must precede `import app`: a one-off job inherits DATA_DIR, and without this the
# import starts the web scheduler, whose console push runs immediately.
os.environ["NO_BACKGROUND_SCHEDULER"] = "1"

import app as appmod
from dashboard import client_portal, email_suppression, people_by_tag
from scripts import live_invitation_allowlist as allowlist


GHL_BASE = "https://services.leadconnectorhq.com"
GHL_CONTACTS_VERSION = "2021-07-28"
GHL_MESSAGES_VERSION = "2021-04-15"
HST = ZoneInfo("Pacific/Honolulu")
# Glen, 2026-09-27: list the class times in Hawaii, Pacific and Eastern time. Computed
# from each session's own date, so the mainland daylight-saving change stays right.
MAINLAND = (("Pacific", ZoneInfo("America/Los_Angeles")),
            ("Eastern", ZoneInfo("America/New_York")))


def session_times(target_date, hour):
    """'2:00 PM Hawaii · 5:00 PM Pacific · 8:00 PM Eastern' for a session at `hour` HST."""
    start = datetime(target_date.year, target_date.month, target_date.day, hour, tzinfo=HST)
    fmt = lambda d: d.strftime("%-I:%M %p")
    return " · ".join([f"{fmt(start)} Hawaii"] +
                      [f"{fmt(start.astimezone(z))} {label}" for label, z in MAINLAND])
PORTAL_BASE = "https://myhealingoasis.com"
FROM_ADDRESS = "Dr. Glen Swartwout <drglen@mail.remedymatch.com>"
SOURCE_TAGS = ("pb:member", "e4l account")


def _now():
    return datetime.now(timezone.utc).isoformat()


def _email(value):
    # One rule for the audience and for the fingerprinted list, or a changed
    # rule would silently match nobody.
    return allowlist.normalize_email(value)


def _api(method, path, version, body=None, *, write=False):
    # GHL_OFF: refuse before any connection, read or write. The GHL transport has no
    # other path, so the run stops here, before it reads an audience or sends anything.
    # LIVE_INVITE_TRANSPORT=ses is the route that still sends.
    from dashboard.ghl import ghl_off
    if ghl_off():
        raise RuntimeError("ghl-off: GoHighLevel is switched off; "
                           "set LIVE_INVITE_TRANSPORT=ses to send through SES")
    token = os.environ.get("GHL_PIT" if write else "GHL_CONTENT_PIT")
    if not token:
        raise RuntimeError("required GHL private integration token is missing")
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(GHL_BASE + path, data=data, method=method)
    for key, value in {
        "Authorization": "Bearer " + token,
        "Version": version,
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (compatible; RemedyMatch-LiveEvents/1.0)",
    }.items():
        request.add_header(key, value)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            raw = response.read().decode()
            return response.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw[:500]}
        return exc.code, payload
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        # 2026-09-14: a message POST timed out after GHL had accepted it, and the
        # exception aborted the run with that recipient unrecorded. A write with no
        # response is status 0, meaning "may have happened". A read has no side
        # effect, so it still raises.
        if not write:
            raise
        return 0, {"transport_error": type(exc).__name__, "detail": str(exc)[:200]}


def _contacts_by_tag(tag):
    contacts, search_after = [], None
    while True:
        body = {"locationId": os.environ["GHL_LOCATION_ID"], "pageLimit": 100,
                "filters": [{"field": "tags", "operator": "contains", "value": tag}]}
        if search_after:
            body["searchAfter"] = search_after
        status, data = _api("POST", "/contacts/search", GHL_CONTACTS_VERSION, body)
        if status >= 400:
            raise RuntimeError(f"GHL contact search for {tag!r} failed ({status})")
        page = data.get("contacts") or data.get("items") or []
        if not page:
            break
        contacts.extend(page)
        search_after = page[-1].get("searchAfter")
        if not search_after:
            break
        time.sleep(0.2)
    return contacts


def _find_contact(email):
    status, data = _api("POST", "/contacts/search", GHL_CONTACTS_VERSION, {
        "locationId": os.environ["GHL_LOCATION_ID"], "pageLimit": 1,
        "filters": [{"field": "email", "operator": "eq", "value": email}],
    })
    rows = data.get("contacts") or data.get("items") or []
    return rows[0] if status < 400 and rows else None


def _create_contact(email, name=""):
    parts = [part for part in (name or "").strip().split() if part]
    status, data = _api("POST", "/contacts/", GHL_CONTACTS_VERSION, {
        "locationId": os.environ["GHL_LOCATION_ID"], "email": email,
        "name": name or None, "firstName": parts[0] if parts else None,
        "lastName": " ".join(parts[1:]) if len(parts) > 1 else None,
        "source": "MyHealingOasis weekly live community",
    }, write=True)
    if status == 0:
        # No response. The contact may or may not exist now, so there is no id to
        # send to. Returning the error dict would count as a contact and let the
        # send proceed; None makes the member missing, and --send refuses.
        return None
    if status >= 400:
        # HighLevel can report the authoritative membership email as an
        # additional address on an existing contact.  Reuse that contact instead
        # of creating a duplicate; _send pins emailTo to this verified address.
        existing_id = ((data.get("meta") or {}).get("contactId") or "").strip()
        if status == 400 and existing_id:
            return {"id": existing_id, "email": email}
        return None
    return data.get("contact") or data


def _dnd_email(contact):
    if contact.get("dnd") is True:
        return True
    settings = contact.get("dndSettings") or {}
    email_setting = settings.get("Email") or settings.get("email") or {}
    status = str(email_setting.get("status") or "").lower()
    return status in {"active", "enabled", "dnd", "opted_out", "opt_out"}


def _authoritative_access_sets():
    with appmod.db.connect(appmod.LOG_DB) as cx:
        candidates = {row[0] for row in cx.execute(
            "SELECT DISTINCT lower(email) FROM memberships "
            "WHERE email IS NOT NULL AND trim(email)<>''").fetchall()}
        # A family plan grants membership with no memberships row, so its holder
        # and covered members never reached _is_paid_member and were told Group
        # Coaching was an upgrade. Measured 2026-09-13: 2 of 3 family-plan
        # members were missing. Read them the way the members board does.
        try:
            from dashboard import family_plan as _fp
            from dashboard import household as _hh
            _fp.init_family_plan_table(cx)
            _hh.init_household_tables(cx)
            for plan in _fp.list_active(cx):
                holder = plan.get("caregiver_email") or ""
                candidates.add(holder)
                candidates.update(m.get("email") or "" for m in _hh.members_for(cx, holder))
        except Exception as exc:
            raise RuntimeError(f"family plan roster unavailable: {exc}") from exc
    candidates = {_email(email) for email in candidates}
    candidates.discard("")
    paid = {email for email in candidates if appmod._is_paid_member(email)}
    paid.add("drglenswartwout@gmail.com")
    certification = set()
    try:
        from db_supabase import supabase_cursor
        with supabase_cursor() as cur:
            # The alias is load-bearing: RealDictCursor names an unaliased lower(email)
            # "lower", so row.get("email") read nothing and all 15 coaches were dropped.
            cur.execute("SELECT lower(email) AS email FROM practitioners "
                        "WHERE portal_role='coach' AND email IS NOT NULL")
            certification = {
                _email(row.get("email") if hasattr(row, "get") else row[0])
                for row in cur.fetchall()
            }
            certification.discard("")
    except Exception as exc:
        raise RuntimeError(f"certification roster unavailable: {exc}") from exc
    return paid, certification


def _spend_set():
    """Over $200 paid in 30 days opens Group Coaching (Glen, 2026-11-04), so they are told
    coaching is included, as the Reserve gate lets them in. Kept apart from the paid set:
    an unsubscribe still drops them, because the waiver is for sessions people pay for
    (review round 1, 2026-11-04)."""
    from dashboard import spend_access as _sa
    with appmod.db.connect(appmod.LOG_DB) as cx:
        _sa.ensure_tables(cx)
        out = {_email(e) for e in _sa.spenders(cx)}
    out.discard("")
    return out


def _board_emails():
    """Everyone on the members board, trial and paused included: the roster
    filter_audience.py --members-board adds (Glen, 2026-10-14). Read here from the
    same function the board route uses. Until this fix (October 2026) the sender built its
    audience from tags and paid members only, so a trial member with no tag was on
    the consent list and was never sent: Steven Blank on 18 October."""
    with appmod.db.connect(appmod.LOG_DB) as cx:
        buckets = appmod.members_board_buckets(cx, strict=True)
    out = {_email(row.get("email")) for rows in buckets.values() for row in rows}
    out.discard("")
    if not out:
        raise RuntimeError("members board is empty")
    return out


def _build_audience(*, create_missing_contacts=False, allowed=None):
    """``allowed``, when given, is a predicate over an email. Members outside it
    are never looked up or created in GHL, and cannot block the run.

    The audience is the union of the source tags, paid members, certification and
    the members board. filter_audience.py's consent list stays the gate."""
    by_email, tag_sets = {}, {}
    for tag in SOURCE_TAGS:
        tag_sets[tag] = set()
        for contact in _contacts_by_tag(tag):
            email = _email(contact.get("email"))
            if not email:
                continue
            tag_sets[tag].add(email)
            by_email.setdefault(email, contact)
    paid, certification = _authoritative_access_sets()
    board = _board_emails()
    missing_ghl = []
    for email in sorted(paid | certification | board):
        if email in by_email:
            continue
        if allowed is not None and not allowed(email):
            continue
        contact = _find_contact(email)
        if not contact and create_missing_contacts:
            with appmod.db.connect(appmod.LOG_DB) as cx:
                row = cx.execute("SELECT name FROM people WHERE lower(email)=? LIMIT 1",
                                 (email,)).fetchone()
            contact = _create_contact(email, (row[0] if row else "") or "")
        if contact:
            by_email[email] = contact
        else:
            missing_ghl.append(email)
    return by_email, tag_sets, paid, certification, missing_ghl


def _event_gate(target_date):
    day = target_date.isoformat()
    with appmod.db.connect(appmod.LOG_DB) as cx:
        cx.row_factory = appmod.sqlite3.Row
        series_rows = cx.execute(
            "SELECT series_key,zoom_meeting_id,registration_required,recurring "
            "FROM live_event_series ORDER BY series_key").fetchall()
        series = {row["series_key"]: dict(row) for row in series_rows}
        group = cx.execute(
            "SELECT id,start,location,zoom_meeting_id,zoom_occurrence_id,"
            "zoom_registration_required FROM calendar_events "
            "WHERE status='visible' AND lower(summary) LIKE '%group coaching%' "
            "AND start LIKE ? ORDER BY id DESC LIMIT 1", (day + "%",)).fetchone()
        master = cx.execute(
            "SELECT id,start_ts,zoom_meeting_id,zoom_occurrence_id,registration_required "
            "FROM masterclass_events WHERE lower(topic) LIKE '%wellness whispering%' "
            "AND start_ts LIKE ? ORDER BY id DESC LIMIT 1", (day + "%",)).fetchone()
    issues = []
    for key in ("group-coaching", "free-masterclass"):
        row = series.get(key)
        if not row or not row.get("zoom_meeting_id") or not row.get("registration_required") or not row.get("recurring"):
            issues.append(f"{key} stable series missing")
    if not group:
        issues.append("Group Coaching portal occurrence missing")
    elif (not group["zoom_occurrence_id"] or not group["zoom_registration_required"]
          or str(group["location"] or "").lower().startswith("http")):
        issues.append("Group Coaching occurrence is not identity-safe")
    if not master:
        issues.append("MasterClass portal occurrence missing")
    elif not master["zoom_occurrence_id"] or not master["registration_required"]:
        issues.append("MasterClass occurrence is not identity-safe")
    if group and master and group["zoom_meeting_id"] == master["zoom_meeting_id"]:
        issues.append("Zoom series meeting IDs are not distinct")
    return {"ok": not issues, "issues": issues,
            "group_meeting_id": group["zoom_meeting_id"] if group else "",
            "group_occurrence_id": group["zoom_occurrence_id"] if group else "",
            "masterclass_meeting_id": master["zoom_meeting_id"] if master else "",
            "masterclass_occurrence_id": master["zoom_occurrence_id"] if master else ""}


def portal_link(token):
    """The invitation's link: the client's own portal, opened at the Live Calendar.

    The bare portal link opened Home, which shows no sessions and no Reserve or Join
    button: those live only in the Live Calendar under Learn & Ask. Two clients were
    stuck there in September 2026 (Peach Goddard; Robin Rohr, 2026-09-27). `#calendar`
    is the portal's hash route to that card (PORTAL_HASH_ROUTES in client-portal.html),
    and the nearest session is first in its list."""
    return f"{PORTAL_BASE}/portal/{token}#calendar"


def _access(eligible):
    if eligible:
        return ("Group Coaching is included with your certification or active full membership.\n"
                "The Free Wellness Whispering MasterClass is also open to you.")
    return ("The Free Wellness Whispering MasterClass is open to you.\n"
            "Group Coaching is a certification/full-membership upgrade benefit; "
            "your current access does not include the private session.")


def _html_body(text, portal_url):
    """Paragraphs, the times' separator as &middot; (no charset can garble it), and the
    portal link as an explicit anchor (no linkifier can drop the #calendar fragment)."""
    escaped = html.escape(text).replace("\n\n", "</p><p>").replace("\n", "<br>")
    escaped = escaped.replace("\u00b7", "&middot;")
    if portal_url:
        shown = html.escape(portal_url)
        escaped = escaped.replace(shown, f'<a href="{html.escape(portal_url, quote=True)}">{shown}</a>', 1)
    return '<div style="font-family:Arial,sans-serif;font-size:16px;line-height:1.55"><p>' + escaped + "</p></div>"


def _built_from_address(first_name, email):
    """True when a contact's stored first name is only its email address's local part,
    or the tag after a "+", which GoHighLevel fills in when a contact has no name, AND it
    runs past 10 letters or holds a digit. Glen, 2026-11-24: such a contact is greeted
    "Aloha," and never by a name built from the address. His own copy opened "Aloha Drglenswartwout". Letters of any alphabet and
    digits are compared, case aside, so "john.smith" still keeps a real first name "John"."""
    def keep(text, digits=True):   # letters (any alphabet) and digits, case folded
        return re.sub(r"[\W_]" if digits else r"[\W\d_]", "", str(text or "").casefold())

    name = keep(first_name)
    local = str(email or "").casefold().split("@", 1)[0]
    if not name or not local:
        return False
    base, _, tag = local.partition("+")
    forms = {keep(local), keep(base), keep(tag), keep(tag, digits=False)}
    if name not in forms - {""}:
        return False
    # Glen, 2026-11-24: drop it only when it cannot pass for a name, past 10 letters or
    # holding a digit. 23 of the 25 matches on 23 Nov were plain words of 3 to 8 letters,
    # such as "Mary" for mary@, which may be her real name and reads correctly either way.
    shown = re.sub(r"[\W_]", "", str(first_name or ""))   # counted as written: ß stays 1
    return len(shown) > 10 or any(ch.isdigit() for ch in shown)


def _copy(first_name, portal_url, eligible, target_date, email="", *, footer=True):
    """footer=False leaves the unsubscribe footer off, for the SES path: ses_mail adds the
    same footer (same scope, same words) itself, with the one-click headers."""
    date_label = target_date.strftime("%A, %B %-d")
    if _built_from_address(first_name, email):
        first_name = ""
    greeting = f"Aloha {first_name}," if first_name else "Aloha,"
    access = _access(eligible)
    text = (f"{greeting}\n\nThis {date_label}, our MentorshipU community activities are:\n\n"
            # Glen, 2026-09-20, effective 2026-09-30: the free MasterClass first, Group
            # Coaching second. The hours come from app.py, where the events are published,
            # so the email cannot drift from the calendar.
            f"Free Wellness Whispering MasterClass: "
            f"{session_times(target_date, appmod.LIVE_MASTERCLASS_HOUR)}\n"
            f"Group Coaching: {session_times(target_date, appmod.LIVE_GROUP_COACHING_HOUR)}\n\n"
            f"{access}\n\nOpen the Live Calendar in your private MyHealingOasis portal to RSVP, "
            "add the sessions to your calendar, and receive your own private Zoom join link:\n\n"
            f"{portal_url}\n\nPlease do not share your private portal or join link.\n\n"
            "With aloha,\nDr. Glen Swartwout")
    body_html = _html_body(text, portal_url)
    if email and footer:
        # Appended AFTER html.escape so the anchor stays markup. GHL adds no
        # unsubscribe footer to conversations-API mail; this sender adds its own.
        from dashboard import unsubscribe as _un
        text = text + _un.footer_text(email, "weekly-live")
        body_html = body_html + _un.footer_html(email, "weekly-live")
    return text, body_html


EM_DASH_FORMS = ("—", "&mdash;", "&#8212;")


def _subject(target_date):
    return f"Wednesday live community sessions: {target_date.strftime('%B %-d')}"


# ---------------------------------------------------------------------------
# MasterClass-only mode (--masterclass-only). Glen, card 1603, 2026-12-28: the week of
# 29 December has one longer free MasterClass on a Tuesday, for everyone, and no Group
# Coaching. The wording is the approved copy in the vault,
# marketing/04 Copy/masterclass-invitation-2026-12-29/change.md (v4), word for word.
# Its join step is HELD there until the meeting process is confirmed; the text below is
# its "if it stays on Zoom through the portal" branch, so a full send also needs
# --join-step-confirmed. The greeting, the portal link and the footer are the template's.
# ---------------------------------------------------------------------------
MASTERCLASS_CAMPAIGN_PREFIX = "weekly-live-masterclass"


def _masterclass_start(target_date):
    return datetime(target_date.year, target_date.month, target_date.day,
                    appmod.LIVE_MASTERCLASS_HOUR, tzinfo=HST)


def _masterclass_subject(target_date):
    start = _masterclass_start(target_date)
    return (f"Free Wellness Whispering MasterClass: {target_date.strftime('%A, %B %-d')}, "
            f"{start.strftime('%-I %p')} Hawaii")


def _masterclass_copy(first_name, portal_url, eligible, target_date, email="", *,
                      footer=True):
    """The same arguments as _copy, so either can be handed to the send path. `eligible`
    changes nothing here: the one session is open to everyone."""
    start = _masterclass_start(target_date)
    fmt = lambda d: d.strftime("%-I:%M %p")
    pacific, eastern = (fmt(start.astimezone(zone)) for _label, zone in MAINLAND)
    if _built_from_address(first_name, email):
        first_name = ""
    greeting = f"Aloha {first_name}," if first_name else "Aloha,"
    text = (f"{greeting}\n\n"
            f"On {target_date.strftime('%A, %B %-d')}, I am teaching the free Wellness "
            "Whispering MasterClass.\n\n"
            f"It starts at {fmt(start)} Hawaii time, which is {pacific} Pacific and "
            f"{eastern} Eastern.\n\n"
            "This week it is one longer session for everyone in our community.\n\n"
            "Open the Live Calendar in your private MyHealingOasis portal to RSVP "
            "and get your own private Zoom join link:\n\n"
            f"{portal_url}\n\nPlease keep your portal link and your join link to yourself.\n\n"
            "With aloha,\nDr. Glen Swartwout")
    body_html = _html_body(text, portal_url)
    if email and footer:
        from dashboard import unsubscribe as _un
        text = text + _un.footer_text(email, "weekly-live")
        body_html = body_html + _un.footer_html(email, "weekly-live")
    return text, body_html


def _occurrence_start(occurrence_id):
    """The start a Zoom occurrence id encodes, or None. Zoom's recurring-meeting occurrence
    ids are the occurrence's start in epoch milliseconds, e.g. 1798588800000 for
    2026-12-29 14:00 HST."""
    raw = str(occurrence_id or "").strip()
    if not (raw.isdigit() and len(raw) == 13):
        return None
    return datetime.fromtimestamp(int(raw) / 1000, timezone.utc)


def _masterclass_gate(target_date, duration_min=None, check_occurrence_start=False):
    """The MasterClass half of _event_gate, with the same identity-safe checks, plus what
    the copy promises: free to everyone, at the advertised hour, for `duration_min`, on the
    stable free-masterclass Zoom series. Group Coaching is not required: there is none."""
    day = target_date.isoformat()
    with appmod.db.connect(appmod.LOG_DB) as cx:
        cx.row_factory = appmod.sqlite3.Row
        series = cx.execute(
            "SELECT series_key,zoom_meeting_id,registration_required,recurring "
            "FROM live_event_series WHERE series_key='free-masterclass'").fetchone()
        master = cx.execute(
            "SELECT id,start_ts,duration_min,price_cents,member_price_cents,zoom_meeting_id,"
            "zoom_occurrence_id,registration_required "
            "FROM masterclass_events WHERE lower(topic) LIKE '%wellness whispering%' "
            "AND start_ts LIKE ? ORDER BY id DESC LIMIT 1", (day + "%",)).fetchone()
    issues = []
    if (not series or not series["zoom_meeting_id"] or not series["registration_required"]
            or not series["recurring"]):
        issues.append("free-masterclass stable series missing")
    if not master:
        issues.append("MasterClass portal occurrence missing")
    else:
        if not master["zoom_occurrence_id"] or not master["registration_required"]:
            issues.append("MasterClass occurrence is not identity-safe")
        meeting = str(master["zoom_meeting_id"] or "").strip()
        if not meeting:
            issues.append("MasterClass has no Zoom meeting id")
        elif series and meeting != str(series["zoom_meeting_id"] or "").strip():
            issues.append("MasterClass Zoom meeting is not the free-masterclass series")
        if int(master["price_cents"] or 0) != 0 or int(master["member_price_cents"] or 0) != 0:
            issues.append("MasterClass is not free")
        if duration_min is None or int(master["duration_min"] or 0) != int(duration_min):
            issues.append(f"MasterClass duration is {master['duration_min']} minutes, "
                          f"expected {duration_min}")
        try:
            start = datetime.fromisoformat(str(master["start_ts"] or "")[:19])
        except ValueError:
            start = None
        expected = _masterclass_start(target_date).replace(tzinfo=None)
        if start != expected:
            issues.append(f"MasterClass starts at {master['start_ts']}, "
                          f"expected {expected.isoformat()}")
        if check_occurrence_start:
            # --occurrence-start: the portal row's date says nothing about which Zoom
            # occurrence it points at. Read the occurrence's own start from its id.
            encoded = _occurrence_start(master["zoom_occurrence_id"])
            wanted = _masterclass_start(target_date)
            if encoded is None:
                issues.append("MasterClass occurrence id is not a Zoom start timestamp, "
                              "so its date cannot be checked")
            elif encoded != wanted:
                issues.append("MasterClass Zoom occurrence starts at "
                              f"{encoded.astimezone(HST).isoformat()}, "
                              f"expected {wanted.isoformat()}")
    return {"ok": not issues, "issues": issues, "mode": "masterclass-only",
            "masterclass_event_id": master["id"] if master else None,
            "masterclass_meeting_id": master["zoom_meeting_id"] if master else "",
            "masterclass_occurrence_id": master["zoom_occurrence_id"] if master else ""}


def _mode(masterclass_only, duration_min=None, check_occurrence_start=False):
    """The subject, copy, gate and campaign id for a run. Names are looked up at call
    time, so the default mode calls exactly the functions it always called."""
    if masterclass_only:
        return {"subject": _masterclass_subject, "copy": _masterclass_copy,
                "gate": lambda d: _masterclass_gate(d, duration_min, check_occurrence_start),
                "prefix": MASTERCLASS_CAMPAIGN_PREFIX,
                "name": "Weekly Live MasterClass", "test_name": "Weekly Live MasterClass Test"}
    return {"subject": _subject, "copy": _copy, "gate": _event_gate,
            "prefix": "weekly-live-community", "name": "Weekly Live Community",
            "test_name": "Weekly Live Test"}


def _require_duration(args):
    """The gate checks the event's length against this, so it cannot be left to a default."""
    if getattr(args, "masterclass_only", False):
        duration = getattr(args, "duration", None)
        if not duration or int(duration) <= 0:
            raise RuntimeError("--masterclass-only needs --duration, the class length in "
                               "minutes, e.g. --duration 120")


def _campaign_for(masterclass_only, target_date):
    prefix = MASTERCLASS_CAMPAIGN_PREFIX if masterclass_only else "weekly-live-community"
    return f"{prefix}-{target_date.isoformat()}"


def _cross_mode_holds(target_date, masterclass_only):
    """How many people the OTHER mode's campaign for this date has sent or claimed.
    A MasterClass-only invitation and the weekly one for the same day must never both
    reach a person (review round 2), so a send refuses while this is above zero."""
    other = _campaign_for(not masterclass_only, target_date)
    marks = ",".join("?" * len(HOLD_STATES))
    try:
        with appmod.db.connect(appmod.LOG_DB) as cx:
            ledger = cx.execute(
                "SELECT COUNT(*) FROM weekly_live_invitation_recipients "
                f"WHERE campaign_id=? AND status IN ({marks})",
                (other, *HOLD_STATES)).fetchone()[0]
    except appmod.db.OperationalError:          # no ledger yet: nobody was sent anything
        ledger = 0
    try:
        with appmod.db.connect(appmod.LOG_DB) as cx:
            claims = cx.execute(
                "SELECT COUNT(*) FROM weekly_live_invitation_day_claims "
                "WHERE target_date=? AND campaign_id=?",
                (target_date.isoformat(), other)).fetchone()[0]
    except appmod.db.OperationalError:
        claims = 0
    return int(ledger or 0) + int(claims or 0)


def _refuse_cross_mode(args, target_date):
    masterclass_only = bool(getattr(args, "masterclass_only", False))
    held = _cross_mode_holds(target_date, masterclass_only)
    if not held:
        return
    other = _campaign_for(not masterclass_only, target_date)
    if args.send:
        raise RuntimeError(f"{other} has already sent or claimed {held} recipient(s) for "
                           "this date; refusing a second invitation for the same day")
    # A dry run reports it on its own line; its last line stays the usual report.
    print(json.dumps({"status": "DRY_RUN_CROSS_MODE_CONFLICT", "other_campaign": other,
                      "other_campaign_held": held}, sort_keys=True), flush=True)


def _require_join_step(args):
    """change.md holds the join step until the meeting process is confirmed. A dry run
    and a --test-to send need no confirmation; a full send does."""
    if (getattr(args, "masterclass_only", False) and args.send
            and not getattr(args, "join_step_confirmed", False)):
        raise RuntimeError("--masterclass-only --send needs --join-step-confirmed: the join "
                           "step in change.md is held until the meeting process is confirmed")


def _refuse_em_dash(subject, target_date, copy=None):
    """Glen, 2026-09-13: no em dashes in this invitation, subject or body.

    Checked once, before the event gate and before any contact is read, so a dry
    run fails too and no campaign can stop halfway. The sample uses a placeholder
    name and link because only the fixed wording is ours to control.
    """
    copy = copy or _copy
    parts = [subject]
    for eligible in (True, False):
        parts.extend(copy("Friend", f"{PORTAL_BASE}/portal/check", eligible,
                           target_date, "check@example.com"))
    for part in parts:
        if any(form in part for form in EM_DASH_FORMS):
            raise RuntimeError("em dash found in the invitation subject or copy; "
                               "use a colon, comma or full stop")


def _init_run_tables(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS weekly_live_invitation_runs (
        campaign_id TEXT PRIMARY KEY,target_date TEXT,campaign_name TEXT,subject TEXT,
        status TEXT,counts_json TEXT,started_at TEXT,updated_at TEXT)""")
    cx.execute("""CREATE TABLE IF NOT EXISTS weekly_live_invitation_recipients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,campaign_id TEXT,email TEXT,contact_id TEXT,
        message_id TEXT,status TEXT,error TEXT,queued_at TEXT,updated_at TEXT,
        UNIQUE(campaign_id,email))""")
    # One row per person per date, across both modes: the first campaign to claim a
    # person for a date owns them, so a weekly run and a MasterClass-only run for the same
    # day cannot both mail them, even when they run at once (review round 2).
    cx.execute("""CREATE TABLE IF NOT EXISTS weekly_live_invitation_day_claims (
        target_date TEXT NOT NULL,email TEXT NOT NULL,campaign_id TEXT NOT NULL,
        claimed_at TEXT,PRIMARY KEY(target_date,email))""")
    cx.commit()


def _claim_day(cx, target_date, campaign_id, email):
    """True when this campaign owns `email` for `target_date`: it claimed them now, or
    already had. The primary key makes the first claim win on either backend."""
    cx.execute("INSERT INTO weekly_live_invitation_day_claims "
               "(target_date,email,campaign_id,claimed_at) VALUES (?,?,?,?) "
               "ON CONFLICT(target_date,email) DO NOTHING",
               (target_date, email, campaign_id, _now()))
    cx.commit()
    row = cx.execute("SELECT campaign_id FROM weekly_live_invitation_day_claims "
                     "WHERE target_date=? AND email=?", (target_date, email)).fetchone()
    return bool(row) and row[0] == campaign_id


def _existing_status(cx, campaign_id, email):
    row = cx.execute(
        "SELECT status FROM weekly_live_invitation_recipients "
        "WHERE campaign_id=? AND email=?", (campaign_id, email)).fetchone()
    return (row[0] if row else "") or ""


def _record_recipient(cx, campaign_id, email, contact_id, message_id, status, error=""):
    now = _now()
    cx.execute(
        "INSERT INTO weekly_live_invitation_recipients "
        "(campaign_id,email,contact_id,message_id,status,error,queued_at,updated_at) "
        "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id,email) DO UPDATE SET "
        "contact_id=excluded.contact_id,message_id=excluded.message_id,"
        "status=excluded.status,error=excluded.error,updated_at=excluded.updated_at",
        (campaign_id, email, contact_id, message_id, status, error[:500],
         now if status == "queued" else None, now))
    cx.commit()


def _send(contact_id, subject, text, body_html, *, email_to="",
          scheduled_timestamp=None):
    body = {
        "type": "Email", "contactId": contact_id, "subject": subject,
        "html": body_html, "message": text, "emailFrom": FROM_ADDRESS,
    }
    if email_to:
        body["emailTo"] = email_to
    if scheduled_timestamp is not None:
        body["scheduledTimestamp"] = int(scheduled_timestamp)
    status, data = _api("POST", "/conversations/messages", GHL_MESSAGES_VERSION,
                        body, write=True)
    nested_message = data.get("message")
    if not isinstance(nested_message, dict):
        nested_message = {}
    message_id = (data.get("messageId") or data.get("id")
                  or nested_message.get("id") or "")
    return status, message_id, data


def _suppressed_for_invitation(cx, email, eligible):
    """True when this invitation must not go to `email`.

    A paying member or certified coach is still invited to the sessions they pay
    for, even after an unsubscribe recorded only as the People hub tag (Glen,
    2026-09-13). The same day he confirmed that a certification student carrying
    the GoHighLevel consent:unsubscribed tag is invited to those sessions. The
    waiver also covers the free MasterClass invitation for paying members (Glen,
    card 1739, 2026-12-30): "Should paying members who have unsubscribed still
    get the invitation to the free MasterClass? yes". Neither ruling decides a
    certification student or coach who is not a paying member, for the free
    MasterClass. Every suppression-table row still blocks: a hard bounce, a GHL
    do-not-disturb, and any opt-out row, including an unsubscribe clicked on this
    invitation itself (source unsubscribe-link:weekly-live)."""
    reason = email_suppression.suppression_reason(cx, email)
    if reason is None:
        return False
    if (reason == email_suppression.UNSUBSCRIBED_TAG
            and email_suppression.normalize(email) in eligible):
        return False
    return True


def run(args):
    target_date = datetime.fromisoformat(args.date).date()
    masterclass_only = bool(getattr(args, "masterclass_only", False))
    _require_duration(args)
    mode = _mode(masterclass_only, getattr(args, "duration", None),
                 bool(getattr(args, "occurrence_start", False)))
    campaign_id = f"{mode['prefix']}-{target_date.isoformat()}"
    campaign_name = f"{mode['name']} | {target_date.isoformat()}"
    subject = mode["subject"](target_date)
    _refuse_em_dash(subject, target_date, mode["copy"])
    _require_join_step(args)
    transport = _transport()
    # The hard rule: mail only what filter_audience.py returned, because it reads
    # both consent stores and this script reads neither fully. A send without the
    # list refuses before any contact is read.
    only_list = getattr(args, "only_list", None)
    if args.send and not only_list:
        raise RuntimeError("--send requires --only-list from live_invitation_allowlist.py")
    fingerprints = allowlist.decode(only_list) if only_list else None
    allowed = ((lambda email: allowlist.allows(fingerprints, email))
               if fingerprints is not None else None)
    gate = mode["gate"](target_date)
    if not gate["ok"]:
        raise RuntimeError("event safety gate failed: " + "; ".join(gate["issues"]))
    _refuse_cross_mode(args, target_date)
    if transport == "ses":
        if masterclass_only:
            return _run_ses(args, target_date, campaign_id, campaign_name, subject,
                            fingerprints, allowed, gate, masterclass_only=True)
        return _run_ses(args, target_date, campaign_id, campaign_name, subject,
                        fingerprints, allowed, gate)
    audience, tag_sets, paid, certification, missing_ghl = _build_audience(
        create_missing_contacts=args.send, allowed=allowed)
    built_total = len(audience)
    if allowed is not None:
        audience = {email: contact for email, contact in audience.items()
                    if allowed(email)}
    waived = paid | certification
    eligible = waived | _spend_set()
    counts = {"pb_member": len(tag_sets["pb:member"]),
              "e4l_account": len(tag_sets["e4l account"]),
              "certification": len(certification), "paid_full": len(paid),
              "deduplicated_total": built_total,
              "group_eligible": len(set(audience) & eligible),
              "missing_ghl_contact": len(missing_ghl),
              "suppressed": 0, "dnd": 0, "queued": 0,
              "failed": 0, "already_queued": 0, "portal_created_or_recovered": 0,
              "unknown": 0, "skipped_unknown": 0}
    if fingerprints is not None:
        counts.update({"allowlist_size": len(fingerprints),
                       "allowlist_matched": len(audience),
                       "allowlist_not_in_audience": len(fingerprints) - len(audience),
                       "outside_allowlist_skipped": built_total - len(audience)})
        if args.send and not audience:
            raise RuntimeError("no audience member matches the list; "
                               "check the list was built with the production key")
    # A consent-listed address the audience cannot reach is a person who will not be
    # invited. Since the board joined the audience there should be none, so any is
    # loud: the matched people are still mailed, and the run ends needs_attention.
    not_reached = counts.get("allowlist_not_in_audience", 0)
    if fingerprints is not None and args.dry_run:
        # A dry run creates no GHL contact. A listed member without one is created and
        # mailed by the real send, so it is not unreached (review round 1).
        counts["would_create_ghl_contact"] = len(missing_ghl)
        not_reached -= len(missing_ghl)
    problem = (f"{not_reached} address(es) on the consent list are not in the audience "
               "and were not mailed" if not_reached > 0 else "")
    if args.dry_run:
        with appmod.db.connect(appmod.LOG_DB) as cx:
            client_portal.init_client_portal_table(cx)
            counts["missing_portal"] = sum(1 for email in audience if not cx.execute(
                "SELECT 1 FROM client_portals WHERE lower(email)=?", (email,)).fetchone())
        print(json.dumps({"status": "DRY_RUN_NEEDS_ATTENTION" if problem else "DRY_RUN",
                          "campaign_id": campaign_id,
                          "campaign_name": campaign_name, "subject": subject,
                          "counts": counts, "event_gate": gate,
                          "problem": problem}, sort_keys=True))
        # A dry run reports a problem in its status, never in its exit code: a failed
        # dry run must not read as a blocked send and leave a week uninvited.
        return 0

    if missing_ghl:
        raise RuntimeError(f"{len(missing_ghl)} authoritative members have no GHL contact")
    with appmod.db.connect(appmod.LOG_DB) as cx:
        _init_run_tables(cx)
        # An SES run of this campaign may be waiting between steps (review round 1).
        _refuse_if_running(cx, campaign_id)
        cx.execute(
            "INSERT INTO weekly_live_invitation_runs "
            "(campaign_id,target_date,campaign_name,subject,status,counts_json,started_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET "
            "campaign_name=excluded.campaign_name,subject=excluded.subject,"
            "status=excluded.status,counts_json=excluded.counts_json,updated_at=excluded.updated_at",
            (campaign_id, target_date.isoformat(), campaign_name, subject, "sending",
             json.dumps(counts, sort_keys=True), _now(), _now()))
        cx.commit()
        sendable = []
        for email, contact in sorted(audience.items()):
            prior = _existing_status(cx, campaign_id, email)
            if prior in ("unknown", "sending"):
                # GHL may already have this message, or an SES run stopped mid-call
                # ("sending"). A person checks and changes the row; a re-run never guesses.
                counts["skipped_unknown"] += 1
                continue
            if prior in {"queued", "sent", "delivered", "opened", "clicked"}:
                counts["already_queued"] += 1
                continue
            if _suppressed_for_invitation(cx, email, waived):
                counts["suppressed"] += 1
                _record_recipient(cx, campaign_id, email, contact.get("id") or "", "",
                                  "suppressed")
                continue
            if _dnd_email(contact):
                counts["dnd"] += 1
                _record_recipient(cx, campaign_id, email, contact.get("id") or "", "", "dnd")
                continue
            sendable.append((email, contact))

        schedule_anchor = int(time.time())
        unknown_contact_id = None
        for batch_no, offset in enumerate(range(0, len(sendable), 100), start=1):
            batch = sendable[offset:offset + 100]
            scheduled_timestamp = (None if batch_no == 1 else
                                   schedule_anchor + (batch_no - 1) * 900)
            for email, contact in batch:
                token = client_portal.ensure_token(
                    cx, email, (contact.get("name") or
                                " ".join(filter(None, [contact.get("firstName"),
                                                       contact.get("lastName")]))))
                counts["portal_created_or_recovered"] += 1
                portal_url = portal_link(token)
                first = (contact.get("firstName") or "").strip()
                text, body_html = mode["copy"](first, portal_url, email in eligible,
                                               target_date, email)
                if any(bad in (text + body_html).lower()
                       for bad in ("practicebetter", "practice better", "skool", "zoom.us/")):
                    raise RuntimeError("deprecated or private destination found in invitation copy")
                status, message_id, response = _send(
                    contact.get("id") or "", subject, text, body_html,
                    email_to=email, scheduled_timestamp=scheduled_timestamp)
                if status == 0:
                    # No response: the message may be in GHL. Record it as unknown and
                    # stop, so nothing after it is sent on a connection that is failing.
                    counts["unknown"] += 1
                    unknown_contact_id = contact.get("id") or ""
                    _record_recipient(cx, campaign_id, email, unknown_contact_id, "",
                                      "unknown", f"no response: {json.dumps(response)[:300]}")
                    break
                if status < 400 and message_id:
                    counts["queued"] += 1
                    _record_recipient(cx, campaign_id, email, contact.get("id") or "",
                                      message_id, "queued")
                else:
                    counts["failed"] += 1
                    _record_recipient(
                        cx, campaign_id, email, contact.get("id") or "", message_id,
                        "failed", f"HTTP {status}: {json.dumps(response)[:350]}")
                time.sleep(0.3)
            print(json.dumps({"campaign_id": campaign_id, "batch": batch_no,
                              "batch_size": len(batch), "queued_total": counts["queued"],
                              "failed_total": counts["failed"], "time_hst":
                              datetime.now(HST).isoformat(), "scheduled_for_hst":
                              (datetime.fromtimestamp(scheduled_timestamp, HST).isoformat()
                               if scheduled_timestamp else "immediate")},
                             sort_keys=True), flush=True)
            if unknown_contact_id is not None:
                break

        if unknown_contact_id is not None:
            final = "stopped_unknown"
        else:
            final = ("verified_queued" if counts["failed"] == 0 and not problem
                     else "needs_attention")
        cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,updated_at=? "
                   "WHERE campaign_id=?",
                   (final, json.dumps(counts, sort_keys=True), _now(), campaign_id))
        cx.commit()
    print(json.dumps({"status": final, "campaign_id": campaign_id,
                      "campaign_name": campaign_name, "subject": subject,
                      "counts": counts, "event_gate": gate,
                      "sender": FROM_ADDRESS, "batch_size": 100,
                      "batch_interval_minutes": 15,
                      "unknown_contact_id": unknown_contact_id,
                      "problem": problem}, sort_keys=True))
    if final == "stopped_unknown":
        return 3
    return 0 if final == "verified_queued" else 2


# ---------------------------------------------------------------------------
# Amazon SES path. GoHighLevel is cancelled on 12 December 2026, so this path reads no
# GHL at all: the audience comes from the People hub's copy of the same two tags plus
# the app's own rosters, and the mail goes through dashboard/ses_mail.py.
#
# Off unless LIVE_INVITE_TRANSPORT=ses. Unset or empty keeps the GHL path above. Any
# other value refuses, so a typo can never pick a transport.
#
# The ledger is the same weekly_live_invitation_recipients table, keyed by campaign and
# address. Each person is claimed ("sending") and committed BEFORE the SES call, so a
# crash mid-call leaves a row that every later run, on either transport, skips.
#
# The send goes in steps, smallest first. Before each step after the first, the run
# waits, then counts SES complaints from this campaign's own recipients (the SNS events
# land in email_suppression as bounce_type 'complaint'). Above the threshold it halts.
# ---------------------------------------------------------------------------
TRANSPORT_ENV = "LIVE_INVITE_TRANSPORT"
TRANSPORTS = ("ghl", "ses")
STEPS_ENV = "LIVE_INVITE_STEPS"
STEP_WAIT_ENV = "LIVE_INVITE_STEP_WAIT_MINUTES"
COMPLAINT_MAX_ENV = "LIVE_INVITE_COMPLAINT_MAX"
DEFAULT_STEPS = (25, 100, 250)          # then everyone left, in one final step
DEFAULT_STEP_WAIT_MINUTES = 30.0
DEFAULT_COMPLAINT_MAX = 0.001           # 0.1%, the rate at which Amazon reviews an account
UNSUB_SCOPE = "weekly-live"
SES_PAUSE_SECONDS = 0.2
MAX_CONSECUTIVE_FAILURES = 5
# A row in one of these states means the person may already hold this invitation.
# No run mails them again on either transport.
HOLD_STATES = ("queued", "sent", "delivered", "opened", "clicked", "sending", "unknown")
# A row in one of these states may be claimed again: nothing went out.
RETRYABLE_STATES = ("failed", "suppressed", "dnd")


def _transport():
    raw = (os.environ.get(TRANSPORT_ENV) or "").strip().lower()
    if not raw:
        return "ghl"
    if raw not in TRANSPORTS:
        raise RuntimeError(f"{TRANSPORT_ENV} must be 'ghl' or 'ses'; refusing to guess")
    return raw


def _ramp_config(args):
    """(steps, wait_minutes, complaint_max) from the arguments, else the env, else defaults."""
    raw = getattr(args, "steps", None) or os.environ.get(STEPS_ENV) or ""
    if raw.strip():
        try:
            steps = [int(part) for part in raw.split(",") if part.strip()]
        except ValueError:
            raise RuntimeError("steps must be whole numbers, like 25,100,250")
        while steps and steps[-1] == 0:      # a trailing 0 means "the rest", as the default
            steps.pop()
        if not steps or any(step <= 0 for step in steps):
            raise RuntimeError("steps must be positive whole numbers, like 25,100,250")
        if steps != sorted(steps):
            raise RuntimeError("steps must go smallest first, like 25,100,250")
    else:
        steps = list(DEFAULT_STEPS)
    try:
        wait = getattr(args, "step_wait_minutes", None)
        wait = float(wait if wait is not None else
                     os.environ.get(STEP_WAIT_ENV) or DEFAULT_STEP_WAIT_MINUTES)
        cmax = getattr(args, "complaint_max", None)
        cmax = float(cmax if cmax is not None else
                     os.environ.get(COMPLAINT_MAX_ENV) or DEFAULT_COMPLAINT_MAX)
    except (TypeError, ValueError):
        raise RuntimeError("step wait and complaint threshold must be numbers")
    if wait < 0:
        raise RuntimeError("step wait cannot be negative")
    if not 0 <= cmax < 1:
        raise RuntimeError("complaint threshold is a fraction: 0.001 means 0.1%")
    return steps, wait, cmax


def _step_slices(total, steps):
    """[(start, end)] over `total` people: each listed step size, then one step with the rest."""
    out, start = [], 0
    for size in steps:
        if start >= total:
            return out
        out.append((start, min(total, start + size)))
        start += size
    if start < total:
        out.append((start, total))
    return out


def _hub_people():
    """{email: (first name, full name, tags)} from the People hub, one row per address."""
    # Shared with GET /api/console/people/by-tag, so the route and this sender agree.
    with appmod.db.connect(appmod.LOG_DB) as cx:
        return people_by_tag.hub_people(cx)


def _build_audience_local():
    """The GHL audience, read without GHL: the hub's copy of the two source tags (the
    hourly GHL sync wrote them), plus paid members, certification and the members board.
    A tag the hub holds nobody for refuses, because an empty set means the read failed."""
    hub = _hub_people()
    tag_sets = {}
    for tag in SOURCE_TAGS:
        tag_sets[tag] = set(people_by_tag.emails_with_tag(hub, tag))
        if not tag_sets[tag]:
            raise RuntimeError(f"the People hub holds nobody tagged {tag!r}; "
                               "refusing to build the audience")
    paid, certification = _authoritative_access_sets()
    board = _board_emails()
    everyone = set().union(*tag_sets.values()) | paid | certification | board
    everyone.discard("")
    audience = {}
    for email in everyone:
        first, name, _ = hub.get(email, ("", "", []))
        audience[email] = {"firstName": first, "name": name}
    return audience, tag_sets, paid, certification


def _record_suppressed(cx, campaign_id, email):
    """Write 'suppressed' only over no row or a retryable one, in one statement. A plain
    upsert could overwrite another run's 'sending' or 'sent' claim, and 'suppressed' is
    retryable, so a later run would mail that person again (review round 2)."""
    marks = ",".join("?" * len(RETRYABLE_STATES))
    now = _now()
    cx.execute(
        "INSERT INTO weekly_live_invitation_recipients "
        "(campaign_id,email,contact_id,message_id,status,error,queued_at,updated_at) "
        "VALUES (?,?,'','','suppressed','',NULL,?) ON CONFLICT(campaign_id,email) DO UPDATE SET "
        "status='suppressed',error='',updated_at=excluded.updated_at "
        f"WHERE weekly_live_invitation_recipients.status IN ({marks})",
        (campaign_id, email, now, *RETRYABLE_STATES))
    cx.commit()


def _claim(cx, campaign_id, email):
    """Mark this person 'sending' before any SES call, committed. True only for the one
    run that wins the row: an existing row in a hold state is never claimed again."""
    now = _now()
    cur = cx.execute(
        "INSERT INTO weekly_live_invitation_recipients "
        "(campaign_id,email,contact_id,message_id,status,error,queued_at,updated_at) "
        "VALUES (?,?,'','','sending','',NULL,?) ON CONFLICT(campaign_id,email) DO NOTHING",
        (campaign_id, email, now))
    won = cur.rowcount == 1
    if not won:
        marks = ",".join("?" * len(RETRYABLE_STATES))
        cur = cx.execute(
            "UPDATE weekly_live_invitation_recipients SET status='sending',error='',"
            f"updated_at=? WHERE campaign_id=? AND email=? AND status IN ({marks})",
            (now, campaign_id, email, *RETRYABLE_STATES))
        won = cur.rowcount == 1
    cx.commit()
    return won


def _ses_send_one(email, subject, text, body_html):
    """One invitation through SES. Returns (status, message_id, error) with status
    'sent', 'unknown' (SES may have it: never re-send) or 'failed' (surely not sent).
    The suppression check has already run, so ses_mail.send is told prechecked."""
    from dashboard import ses_mail
    try:
        result = ses_mail.send(None, email, subject, text, body_html, marketing=True,
                               scope=UNSUB_SCOPE, from_addr=FROM_ADDRESS,
                               reply_to=ses_mail.REPLY_TO, prechecked=True)
    except Exception as exc:
        return (ses_mail.failure_outcome(exc) or "failed"), "", type(exc).__name__
    if result.get("sent"):
        return "sent", result.get("message_id") or "", ""
    return "failed", "", f"not sent: {result.get('skipped') or 'no reason'}"


# Rows SES may have delivered. 'sending' and 'unknown' count: SES can accept a message
# whose reply was lost, and that person can complain (review round 2).
MAYBE_SENT = ("sent", "sending", "unknown")


def _campaign_reputation(cx, campaign_id):
    """{sent, complaints, hard_bounces} over this campaign's rows SES may have delivered."""
    email_suppression.init_table(cx)
    marks = ",".join("?" * len(MAYBE_SENT))
    sent = cx.execute("SELECT COUNT(*) FROM weekly_live_invitation_recipients "
                      f"WHERE campaign_id=? AND status IN ({marks})",
                      (campaign_id, *MAYBE_SENT)).fetchone()[0]
    by_type = {row[0]: row[1] for row in cx.execute(
        "SELECT s.bounce_type, COUNT(*) FROM weekly_live_invitation_recipients r "
        "JOIN email_suppression s ON s.email=lower(r.email) "
        f"WHERE r.campaign_id=? AND r.status IN ({marks}) "
        "AND s.bounce_type IN ('complaint','hard') "
        "GROUP BY s.bounce_type", (campaign_id, *MAYBE_SENT)).fetchall()}
    return {"sent": int(sent or 0), "complaints": int(by_type.get("complaint") or 0),
            "hard_bounces": int(by_type.get("hard") or 0)}


def _over_threshold(rep, complaint_max):
    return rep["sent"] > 0 and rep["complaints"] / rep["sent"] > complaint_max


def _touch_run(connect, campaign_id):
    """Refresh the run row's updated_at, so _refuse_if_running still sees a long run."""
    with connect() as cx:
        cx.execute("UPDATE weekly_live_invitation_runs SET updated_at=? WHERE campaign_id=?",
                   (_now(), campaign_id))
        cx.commit()


def _require_ses_on():
    from dashboard import ses_mail
    if not ses_mail.enabled():
        raise RuntimeError("SES is off here: SES_SEND_ENABLED and SES_CONFIGURATION_SET "
                           "must both be set")


def _send_and_record(connect, campaign_id, email, contact, waived, eligible, target_date,
                     subject, send_one, *, masterclass_only=False, claim_day=False):
    """Check, claim, build, send and record one person. Returns the row's final status,
    or 'held' when another run holds the row. claim_day also takes the person's one
    invitation for the date, shared by both modes; a --test-to send leaves it alone."""
    with connect() as cx:
        if _suppressed_for_invitation(cx, email, waived):
            _record_suppressed(cx, campaign_id, email)
            return ("held" if _existing_status(cx, campaign_id, email) in HOLD_STATES
                    else "suppressed")
        if claim_day and not _claim_day(cx, target_date.isoformat(), campaign_id, email):
            return "held"
        if not _claim(cx, campaign_id, email):
            return "held"
    try:
        # Anything raised before the SES call frees the claim: nothing went out.
        with connect() as cx:
            token = client_portal.ensure_token(cx, email, contact.get("name") or "")
            cx.commit()
        copy = _masterclass_copy if masterclass_only else _copy
        text, body_html = copy((contact.get("firstName") or "").strip(), portal_link(token),
                               email in eligible, target_date, email, footer=False)
        if any(bad in (text + body_html).lower()
               for bad in ("practicebetter", "practice better", "skool", "zoom.us/")):
            raise RuntimeError("deprecated or private destination found in invitation copy")
    except Exception as exc:
        with connect() as cx:
            _record_recipient(cx, campaign_id, email, "", "", "failed",
                              f"before send: {type(exc).__name__}")
        raise
    status, message_id, error = send_one(email, subject, text, body_html)
    with connect() as cx:
        _record_recipient(cx, campaign_id, email, "", message_id, status, error)
    return status


def _run_ses(args, target_date, campaign_id, campaign_name, subject, fingerprints,
             allowed, gate, *, send_one=None, sleep=None, masterclass_only=False):
    steps, wait_minutes, complaint_max = _ramp_config(args)
    send_one = send_one or _ses_send_one
    sleep = sleep or time.sleep
    if args.send:
        _require_ses_on()
    audience, tag_sets, paid, certification = _build_audience_local()
    built_total = len(audience)
    if allowed is not None:
        audience = {email: c for email, c in audience.items() if allowed(email)}
    waived = paid | certification
    eligible = waived | _spend_set()
    counts = {"pb_member": len(tag_sets["pb:member"]),
              "e4l_account": len(tag_sets["e4l account"]),
              "certification": len(certification), "paid_full": len(paid),
              "deduplicated_total": built_total, "audience": len(audience),
              "group_eligible": len(set(audience) & eligible),
              "suppressed": 0, "already_sent": 0, "skipped_unknown": 0, "would_send": 0,
              "sent": 0, "failed": 0, "unknown": 0, "held_by_other_run": 0,
              "complaints": 0, "hard_bounces": 0, "steps_done": 0,
              "no_first_name": sum(1 for c in audience.values()
                                   if not (c.get("firstName") or "").strip())}
    if fingerprints is not None:
        counts.update({"allowlist_size": len(fingerprints),
                       "allowlist_matched": len(audience),
                       "allowlist_not_in_audience": len(fingerprints) - len(audience),
                       "outside_allowlist_skipped": built_total - len(audience)})
        if args.send and not audience:
            raise RuntimeError("no audience member matches the list; "
                               "check the list was built with the production key")
    not_reached = counts.get("allowlist_not_in_audience", 0)
    problem = (f"{not_reached} address(es) on the consent list are not in the audience "
               "and were not mailed" if not_reached > 0 else "")
    connect = lambda: appmod.db.connect(appmod.LOG_DB)

    with connect() as cx:
        _init_run_tables(cx)
        sendable, suppressed_now = [], []
        for email in sorted(audience):
            prior = _existing_status(cx, campaign_id, email)
            if prior in ("unknown", "sending"):
                counts["skipped_unknown"] += 1
            elif prior in HOLD_STATES:
                counts["already_sent"] += 1
            elif _suppressed_for_invitation(cx, email, waived):
                counts["suppressed"] += 1
                suppressed_now.append(email)
            else:
                sendable.append(email)
        counts["would_send"] = len(sendable)
        plan = [end - start for start, end in _step_slices(len(sendable), steps)]
        if args.dry_run:
            print(json.dumps({"status": "DRY_RUN_NEEDS_ATTENTION" if problem else "DRY_RUN",
                              "transport": "ses", "campaign_id": campaign_id,
                              "subject": subject, "counts": counts, "step_sizes": plan,
                              "step_wait_minutes": wait_minutes,
                              "complaint_max": complaint_max,
                              "event_gate_ok": gate["ok"], "problem": problem},
                             sort_keys=True))
            return 0
        _refuse_if_running(cx, campaign_id)
        cx.execute(
            "INSERT INTO weekly_live_invitation_runs "
            "(campaign_id,target_date,campaign_name,subject,status,counts_json,started_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET "
            "campaign_name=excluded.campaign_name,subject=excluded.subject,"
            "status=excluded.status,counts_json=excluded.counts_json,updated_at=excluded.updated_at",
            (campaign_id, target_date.isoformat(), campaign_name, subject, "sending",
             json.dumps({**counts, "transport": "ses"}, sort_keys=True), _now(), _now()))
        cx.commit()
        for email in suppressed_now:
            _record_suppressed(cx, campaign_id, email)

    with connect() as cx:
        resumed = _campaign_reputation(cx, campaign_id)["sent"] > 0
    final, failures_in_a_row = None, 0
    try:
        for step_no, (start, end) in enumerate(_step_slices(len(sendable), steps), start=1):
            # A resumed run waits before its first step too: complaints from the earlier
            # run's last step get their full window before anyone new is mailed (round 2).
            if (step_no > 1 or resumed) and wait_minutes:
                _touch_run(connect, campaign_id)
                sleep(wait_minutes * 60)
                _touch_run(connect, campaign_id)
            with connect() as cx:
                rep = _campaign_reputation(cx, campaign_id)
            counts["complaints"], counts["hard_bounces"] = rep["complaints"], rep["hard_bounces"]
            if _over_threshold(rep, complaint_max):
                final = "halted_complaints"
                break
            for email in sendable[start:end]:
                status = _send_and_record(connect, campaign_id, email, audience[email], waived,
                                          eligible, target_date, subject, send_one,
                                          masterclass_only=masterclass_only,
                                          claim_day=True)
                if status == "held":
                    counts["held_by_other_run"] += 1
                    continue
                counts[status] = counts.get(status, 0) + 1
                if status == "unknown":
                    final = "stopped_unknown"
                    break
                failures_in_a_row = failures_in_a_row + 1 if status == "failed" else 0
                if failures_in_a_row >= MAX_CONSECUTIVE_FAILURES:
                    final = "stopped_failures"
                    break
                sleep(SES_PAUSE_SECONDS)
            counts["steps_done"] = step_no
            print(json.dumps({"campaign_id": campaign_id, "transport": "ses", "step": step_no,
                              "step_size": end - start, "sent_total": counts["sent"],
                              "failed_total": counts["failed"],
                              "complaints_before_step": rep["complaints"],
                              "time_hst": datetime.now(HST).isoformat()},
                             sort_keys=True), flush=True)
            if final:
                break
    except BaseException:
        # Any error mid-run: the row must not stay 'sending', or every re-run is refused
        # for three hours. The per-person claims still stop a second copy (round 1).
        with connect() as cx:
            cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,"
                       "updated_at=? WHERE campaign_id=?",
                       ("stopped_error", json.dumps({**counts, "transport": "ses"},
                                                    sort_keys=True), _now(), campaign_id))
            cx.commit()
        raise

    with connect() as cx:
        rep = _campaign_reputation(cx, campaign_id)
        counts["complaints"], counts["hard_bounces"] = rep["complaints"], rep["hard_bounces"]
        if final is None:
            final = ("verified_sent" if counts["failed"] == 0 and not problem
                     and counts["held_by_other_run"] == 0 else "needs_attention")
        cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,updated_at=? "
                   "WHERE campaign_id=?",
                   (final, json.dumps({**counts, "transport": "ses"}, sort_keys=True), _now(),
                    campaign_id))
        cx.commit()
    print(json.dumps({"status": final, "transport": "ses", "campaign_id": campaign_id,
                      "campaign_name": campaign_name, "subject": subject, "counts": counts,
                      "step_sizes": plan, "step_wait_minutes": wait_minutes,
                      "complaint_max": complaint_max, "sender": FROM_ADDRESS,
                      "problem": problem}, sort_keys=True))
    return {"verified_sent": 0, "needs_attention": 2, "stopped_unknown": 3,
            "halted_complaints": 4, "stopped_failures": 5}[final]


def _address_hash(email):
    import hashlib
    return hashlib.sha256(_email(email).encode()).hexdigest()[:12]


def run_test(args, *, send_one=None):
    """One invitation to one named address, through SES whatever the transport flag says,
    so SES can be proved before the flag moves. Its own campaign id, so the test never
    uses up that person's place in the real send. Prints a hash, never the address."""
    if not args.send:
        raise RuntimeError("--test-to needs --send")
    to = _email(args.test_to)
    if "@" not in to:
        raise RuntimeError("--test-to needs one email address")
    target_date = datetime.fromisoformat(args.date).date()
    masterclass_only = bool(getattr(args, "masterclass_only", False))
    _require_duration(args)
    mode = _mode(masterclass_only, getattr(args, "duration", None),
                 bool(getattr(args, "occurrence_start", False)))
    campaign_id = f"{mode['prefix']}-{target_date.isoformat()}-test"
    subject = mode["subject"](target_date)
    _refuse_em_dash(subject, target_date, mode["copy"])
    gate = mode["gate"](target_date)
    if not gate["ok"]:
        raise RuntimeError("event safety gate failed: " + "; ".join(gate["issues"]))
    _require_ses_on()
    paid, certification = _authoritative_access_sets()
    waived = paid | certification
    eligible = waived | _spend_set()
    first, name, _ = _hub_people().get(to, ("", "", []))
    connect = lambda: appmod.db.connect(appmod.LOG_DB)
    with connect() as cx:
        _init_run_tables(cx)
        cx.execute(
            "INSERT INTO weekly_live_invitation_runs "
            "(campaign_id,target_date,campaign_name,subject,status,counts_json,started_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET "
            "status=excluded.status,updated_at=excluded.updated_at",
            (campaign_id, target_date.isoformat(), f"{mode['test_name']} | {target_date}",
             subject, "test", "{}", _now(), _now()))
        cx.commit()
    status = _send_and_record(connect, campaign_id, to, {"firstName": first, "name": name},
                              waived, eligible, target_date, subject,
                              send_one or _ses_send_one, masterclass_only=masterclass_only)
    print(json.dumps({"status": f"TEST_{status.upper()}", "transport": "ses",
                      "campaign_id": campaign_id, "to_hash": _address_hash(to),
                      "group_eligible": to in eligible}, sort_keys=True))
    return 0 if status == "sent" else 2


# ---------------------------------------------------------------------------
# Correction, 2026-09-27. Glen: "corrected calendar link email yes".
# Sunday's invitation for 30 September linked portal Home, which shows no sessions and
# no Reserve or Join button. The correction goes ONLY to people that campaign reached,
# who are ALSO on a fresh consent list, re-checked for suppression and do-not-disturb,
# once each (its own campaign id and ledger), and only when the LIVE portal routes
# #calendar, so it cannot go out before the fix it points to.
# ---------------------------------------------------------------------------
REACHED = ("queued", "sent", "delivered", "opened", "clicked")


def _correction_subject(target_date):
    return f"Corrected link: the Live Calendar for Wednesday, {target_date.strftime('%B %-d')}"


def _greeting_name(first_name, email=""):
    """A usable first name, or "". Six contacts carry a tapped chip label as their name
    ("Sharper vision"); a name with a space, a digit or odd characters is not a name."""
    name = (first_name or "").strip()
    if _built_from_address(name, email):
        return ""
    if not (name and len(name) <= 20 and name.replace("-", "").replace("'", "").isalpha()):
        return ""
    return name.title() if name.isupper() else name


def _correction_copy(first_name, portal_url, eligible, target_date, email=""):
    name = _greeting_name(first_name, email)
    greeting = f"Aloha {name}," if name else "Aloha,"
    mc = session_times(target_date, appmod.LIVE_MASTERCLASS_HOUR)
    gc = session_times(target_date, appmod.LIVE_GROUP_COACHING_HOUR)
    if eligible:
        when = f"The sessions are on {target_date.strftime('%A, %B %-d')}."
        sessions = (f"Free Wellness Whispering MasterClass: {mc}\n"
                    f"Group Coaching: {gc}\n\n"
                    "Group Coaching is included with your certification or active full membership.")
    else:
        # Group Coaching is not open to this reader, so its time is not listed.
        when = f"The MasterClass is on {target_date.strftime('%A, %B %-d')}."
        sessions = f"Free Wellness Whispering MasterClass: {mc}"
    text = (f"{greeting}\n\nThe link in Sunday's email opened the home page of your portal, "
            "which does not show the live sessions. This link opens the Live Calendar, "
            "where you can reserve your spot and get your own private Zoom join link:\n\n"
            f"{portal_url}\n\n"
            f"{when}\n\n"
            f"{sessions}\n\nIf you already reserved your spot, you are all set.\n\n"
            "Please do not share your private portal or join link.\n\n"
            "With aloha,\nDr. Glen Swartwout")
    body_html = _html_body(text, portal_url)
    if email:
        from dashboard import unsubscribe as _un
        text = text + _un.footer_text(email, "weekly-live")
        body_html = body_html + _un.footer_html(email, "weekly-live")
    return text, body_html


def _live_portal_routes_calendar(fetch=None):
    """True only if the portal the link points at already routes #calendar."""
    fetch = fetch or (lambda url: urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30
    ).read().decode("utf-8", "replace"))
    try:
        page = fetch(f"{PORTAL_BASE}/static/client-portal.html")
    except Exception:
        return False
    return 'calendar: {panel:"calendar"' in page


def _lookup_contact(email):
    """The GHL contact for exactly this address, or None if GHL has none.

    Unlike _find_contact, a failed lookup RAISES. A 429 or 5xx read as "no contact"
    would drop someone the original reached, silently, while the run reported success.
    And the first search hit must really be this address."""
    status, data = _api("POST", "/contacts/search", GHL_CONTACTS_VERSION, {
        "locationId": os.environ["GHL_LOCATION_ID"], "pageLimit": 1,
        "filters": [{"field": "email", "operator": "eq", "value": email}],
    })
    if status == 0 or status >= 400:
        raise RuntimeError(f"GHL contact lookup failed ({status}); stopping the correction")
    rows = data.get("contacts") or data.get("items") or []
    row = rows[0] if rows else None
    return row if row and _email(row.get("email")) == _email(email) else None


def _refuse_if_running(cx, campaign_id, now=None):
    """Two correction jobs at once would both mail everyone: a launcher that timed out,
    then a re-launch. Refuse while another run of this campaign is 'sending'."""
    row = cx.execute("SELECT status, updated_at FROM weekly_live_invitation_runs "
                     "WHERE campaign_id=?", (campaign_id,)).fetchone()
    if not row or row[0] != "sending":
        return
    try:
        age = (now or datetime.now(timezone.utc)) - datetime.fromisoformat(row[1])
    except (TypeError, ValueError):
        age = timedelta(0)
    if age < timedelta(hours=3):
        raise RuntimeError(f"{campaign_id} is already sending (updated {row[1]}); "
                           "check that job before starting another")


def _reached(cx, campaign_id):
    rows = cx.execute("SELECT email FROM weekly_live_invitation_recipients "
                      "WHERE campaign_id=? AND status IN (" + ",".join("?" * len(REACHED)) + ")",
                      (campaign_id, *REACHED)).fetchall()
    return {_email(r[0]) for r in rows if _email(r[0])}


def run_correction(args, *, portal_check=None, find_contact=None, send=None, sleep=None):
    target_date = datetime.fromisoformat(args.date).date()
    original_id = f"weekly-live-community-{target_date.isoformat()}"
    campaign_id = original_id + "-correction"
    subject = _correction_subject(target_date)
    if any(bad in subject for bad in EM_DASH_FORMS):
        raise RuntimeError("em dash in the correction subject")
    only_list = getattr(args, "only_list", None)
    if not only_list:
        raise RuntimeError("--correction requires --only-list from live_invitation_allowlist.py")
    fingerprints = allowlist.decode(only_list)
    portal_ready = (portal_check or _live_portal_routes_calendar)()
    if not args.dry_run and not portal_ready:
        raise RuntimeError("the live portal does not route #calendar yet; "
                           "the correction would point at the same dead end")
    find_contact = find_contact or _lookup_contact
    send = send or _send
    sleep = sleep or time.sleep
    paid, certification = _authoritative_access_sets()
    waived = paid | certification
    eligible = waived | _spend_set()
    counts = {"reached_by_original": 0, "not_on_consent_list": 0, "suppressed": 0,
              "dnd": 0, "no_contact": 0, "already_queued": 0, "queued": 0,
              "failed": 0, "unknown": 0, "skipped_unknown": 0}
    with appmod.db.connect(appmod.LOG_DB) as cx:
        _init_run_tables(cx)
        reached = _reached(cx, original_id)
        counts["reached_by_original"] = len(reached)
        if not reached:
            raise RuntimeError(f"no recipients recorded for {original_id}")
        audience = sorted(e for e in reached if allowlist.allows(fingerprints, e))
        counts["not_on_consent_list"] = len(reached) - len(audience)
        if args.dry_run:
            print(json.dumps({"status": "DRY_RUN", "campaign_id": campaign_id,
                              "subject": subject, "counts": counts,
                              "would_check": len(audience),
                              "already_have_it": sum(1 for e in audience if
                                                     _existing_status(cx, campaign_id, e) in REACHED),
                              "suppressed_now": sum(1 for e in audience
                                                    if _suppressed_for_invitation(cx, e, waived)),
                              "group_eligible": len(set(audience) & eligible),
                              "portal_routes_calendar": portal_ready}, sort_keys=True))
            return 0
        _refuse_if_running(cx, campaign_id)
        cx.execute(
            "INSERT INTO weekly_live_invitation_runs "
            "(campaign_id,target_date,campaign_name,subject,status,counts_json,started_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET "
            "subject=excluded.subject,status=excluded.status,counts_json=excluded.counts_json,"
            "updated_at=excluded.updated_at",
            (campaign_id, target_date.isoformat(), f"Weekly Live Correction | {target_date}",
             subject, "sending", json.dumps(counts, sort_keys=True), _now(), _now()))
        cx.commit()
        sendable = []
        for email in audience:
            prior = _existing_status(cx, campaign_id, email)
            if prior == "unknown":
                counts["skipped_unknown"] += 1
                continue
            if prior in REACHED:
                counts["already_queued"] += 1
                continue
            if _suppressed_for_invitation(cx, email, waived):
                counts["suppressed"] += 1
                _record_recipient(cx, campaign_id, email, "", "", "suppressed")
                continue
            contact = find_contact(email)
            sleep(0.2)
            if not contact:
                counts["no_contact"] += 1
                continue
            if _dnd_email(contact):
                counts["dnd"] += 1
                _record_recipient(cx, campaign_id, email, contact.get("id") or "", "", "dnd")
                continue
            sendable.append((email, contact))
        anchor = int(time.time())
        stopped = None
        for batch_no, offset in enumerate(range(0, len(sendable), 100), start=1):
            batch = sendable[offset:offset + 100]
            when = None if batch_no == 1 else anchor + (batch_no - 1) * 900
            for email, contact in batch:
                token = client_portal.ensure_token(cx, email, contact.get("name") or "")
                text, body_html = _correction_copy((contact.get("firstName") or "").strip(),
                                                   portal_link(token), email in eligible,
                                                   target_date, email)
                if any(bad in (text + body_html).lower()
                       for bad in ("practicebetter", "practice better", "skool", "zoom.us/")):
                    raise RuntimeError("deprecated or private destination in correction copy")
                status, message_id, response = send(contact.get("id") or "", subject, text,
                                                    body_html, email_to=email,
                                                    scheduled_timestamp=when)
                if status == 0:
                    counts["unknown"] += 1
                    stopped = contact.get("id") or ""
                    _record_recipient(cx, campaign_id, email, stopped, "", "unknown",
                                      f"no response: {json.dumps(response)[:300]}")
                    break
                if status < 400 and message_id:
                    counts["queued"] += 1
                    _record_recipient(cx, campaign_id, email, contact.get("id") or "",
                                      message_id, "queued")
                elif status < 400:
                    # Accepted with no message id: it may be queued. Never re-mail them.
                    counts["unknown"] += 1
                    _record_recipient(cx, campaign_id, email, contact.get("id") or "", "",
                                      "unknown", f"2xx without id: {json.dumps(response)[:300]}")
                else:
                    counts["failed"] += 1
                    _record_recipient(cx, campaign_id, email, contact.get("id") or "",
                                      message_id, "failed",
                                      f"HTTP {status}: {json.dumps(response)[:350]}")
                sleep(0.3)
            if stopped is not None:
                break
        # Anyone the original reached but this run could not place is a person left out.
        final = ("stopped_unknown" if stopped is not None else
                 "verified_queued" if (counts["failed"] == 0 and counts["no_contact"] == 0
                                       and counts["unknown"] == 0)
                 else "needs_attention")
        cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,updated_at=? "
                   "WHERE campaign_id=?", (final, json.dumps(counts, sort_keys=True), _now(),
                                           campaign_id))
        cx.commit()
    print(json.dumps({"status": final, "campaign_id": campaign_id, "subject": subject,
                      "counts": counts, "unknown_contact_id": stopped}, sort_keys=True))
    return 3 if final == "stopped_unknown" else (0 if final == "verified_queued" else 2)


# ---------------------------------------------------------------------------
# Group Coaching change, one-off (--group-coaching-change-1614). Glen approved card 1614
# at 2026-12-28T19:20:08Z. The wording is the vault's
# marketing/04 Copy/group-coaching-change-email-2026-12-28/change.md, copied byte for byte
# to data/group-coaching-change-1614.md and pinned by md5: a changed file refuses.
#
# Audience: the registrants of the recurring "Group Coaching" Zoom meeting, read live,
# minus the host's and test addresses, minus the weekly invitation's own suppression gate.
# SES only, whatever LIVE_INVITE_TRANSPORT says. Same ledger tables, its own campaign id,
# and NO day claim, so it neither blocks nor is blocked by the MasterClass invitation.
# --dry-run or --send must be given, as in every mode. --send needs --expect-count and
# --expect-hashes matching the dry run's final list.
# ---------------------------------------------------------------------------
GCC_CAMPAIGN_ID = "group-coaching-change-2026-12-29"
GCC_CAMPAIGN_NAME = "Group Coaching Change | card 1614"
GCC_DATE = datetime(2026, 12, 29).date()
# The email announces the MasterClass at this time; after it the copy is wrong.
GCC_SEND_DEADLINE = datetime(2026, 12, 29, 14, 0, tzinfo=HST)
GCC_COPY_PATH = Path(__file__).resolve().parents[1] / "data" / "group-coaching-change-1614.md"
GCC_COPY_MD5 = "7e5ea26640bf9d5145d0ed60ccae6809"
GCC_GREETING = "Aloha {first name},"
GCC_SERIES_KEY = "group-coaching"
_GCC_SOURCE = {}


def _gcc_copy_source(path=None):
    """(subject, body template) from the pinned file. Refuses unless its md5 matches."""
    import hashlib
    path = Path(path or GCC_COPY_PATH)
    raw = path.read_bytes()
    digest = hashlib.md5(raw).hexdigest()
    if digest != GCC_COPY_MD5:
        raise RuntimeError(f"group coaching change copy md5 is {digest}, expected "
                           f"{GCC_COPY_MD5}; refusing to send unapproved wording")
    if digest in _GCC_SOURCE:
        return _GCC_SOURCE[digest]
    lines = raw.decode("utf-8").split("\n")
    filled = [i for i, line in enumerate(lines) if line.strip()]
    if len(filled) < 3 or not lines[filled[0]].startswith("#"):
        raise RuntimeError("group coaching change copy: first line is not a title")
    subject_line = lines[filled[1]]
    if not subject_line.startswith("Subject: "):
        raise RuntimeError("group coaching change copy: no Subject line after the title")
    if lines[filled[2]] != GCC_GREETING:
        raise RuntimeError("group coaching change copy: the body does not start "
                           f"with {GCC_GREETING!r}")
    subject = subject_line[len("Subject: "):].strip()
    template = "\n".join(lines[filled[2]:]).rstrip("\n")
    if "{" in template.replace(GCC_GREETING, "", 1) or "}" in template.replace(GCC_GREETING, "", 1):
        raise RuntimeError("group coaching change copy has a placeholder other than "
                           "{first name}")
    _GCC_SOURCE[digest] = (subject, template)
    return subject, template


def _gcc_subject(target_date=None):
    return _gcc_copy_source()[0]


def _gcc_copy(first_name, portal_url="", eligible=False, target_date=None, email="", *,
              footer=True):
    """The same arguments as _copy, so _refuse_em_dash can check it. Only the greeting
    varies: the weekly invitation's rule, a real first name or plain "Aloha,"."""
    _subject, template = _gcc_copy_source()
    first_name = (first_name or "").strip()
    if _built_from_address(first_name, email):
        first_name = ""
    greeting = f"Aloha {first_name}," if first_name else "Aloha,"
    text = template.replace(GCC_GREETING, greeting, 1)
    body_html = _html_body(text, None)
    if email and footer:
        from dashboard import unsubscribe as _un
        text = text + _un.footer_text(email, UNSUB_SCOPE)
        body_html = body_html + _un.footer_html(email, UNSUB_SCOPE)
    return text, body_html


def _sha8(email):
    import hashlib
    return hashlib.sha256((email or "").strip().lower().encode()).hexdigest()[:8]


def _gcc_host_addresses(meeting=None):
    """Glen's and Rae's own addresses, as the code already names them, plus the meeting's
    Zoom host and this email's own sender and reply-to."""
    from dashboard import customers as _cust
    from dashboard import ses_mail
    out = set(_cust._OWN_EMAILS) | set(email_suppression.INTERNAL_STAFF_ADDRESSES)
    out |= set(getattr(appmod, "_CONSOLE_OWNER_SCOPES", {}) or {})
    try:
        out |= set(appmod._console_owner_emails())
    except Exception:
        pass
    for value in (getattr(appmod, "EVOX_RAE_EMAIL", ""), os.environ.get("RAE_EMAIL", ""),
                  os.environ.get("GLEN_EMAIL", ""), os.environ.get("GLEN_CONSULT_EMAIL", ""),
                  os.environ.get("GLEN_ZOOM_USER", ""), ses_mail.REPLY_TO,
                  "drglen@mail.remedymatch.com", (meeting or {}).get("host_email") or ""):
        out.add(value)
    out = {_email(e) for e in out}
    out.discard("")
    return out


_GCC_TEST_WORD = re.compile(r"\btest\b", re.I)


def _gcc_is_test(email, *names):
    """A test registration: an address that can never be delivered or a known seed row
    (inbox._is_undeliverable), "test" as a word in a name ("Portal Test"), or "test" as a
    part of the address before the @ ("glen+test@", "zztest+x@")."""
    from dashboard import inbox as _inbox
    if _inbox._is_undeliverable(email):
        return True
    if any(_GCC_TEST_WORD.search(str(n or "")) for n in names):
        return True
    local = email.split("@", 1)[0]
    return any(part == "test" or part.startswith("zztest")
               for part in re.split(r"[.+_\-]", local))


def _gcc_registrants():
    """(registrants, meeting) for the recurring Group Coaching Zoom meeting, read live.
    The meeting id is the group-coaching series row's, the one the portal and the weekly
    gate use. Refuses unless Zoom confirms it is a recurring meeting named Group Coaching,
    distinct from the free MasterClass series."""
    from dashboard import zoom   # after `import app` at the top: gevent patches first
    with appmod.db.connect(appmod.LOG_DB) as cx:
        rows = {r[0]: str(r[1] or "").strip() for r in cx.execute(
            "SELECT series_key,zoom_meeting_id FROM live_event_series "
            "WHERE series_key IN ('group-coaching','free-masterclass')").fetchall()}
    meeting_id = rows.get(GCC_SERIES_KEY, "")
    if not meeting_id:
        raise RuntimeError("group-coaching series row has no Zoom meeting id")
    if meeting_id == rows.get("free-masterclass", ""):
        raise RuntimeError("Group Coaching and MasterClass share a Zoom meeting id")
    token = zoom.get_token(os.environ["ZOOM_ACCOUNT_ID"], os.environ["ZOOM_CLIENT_ID"],
                           os.environ["ZOOM_CLIENT_SECRET"])
    meeting = zoom.get_meeting(token, meeting_id)
    if str(meeting.get("meeting_id") or "") != meeting_id:
        raise RuntimeError("Zoom returned a different meeting than the series row names")
    if int(meeting.get("type") or 0) != 8:
        raise RuntimeError("the Group Coaching Zoom meeting is not a recurring meeting")
    if "group coaching" not in str(meeting.get("topic") or "").lower():
        raise RuntimeError("the group-coaching series meeting is not titled Group Coaching")
    return zoom.list_registrants(token, meeting_id), meeting


GCC_FILTER_ORDER = ("removed_no_valid_email", "removed_duplicate", "removed_host",
                   "removed_test", "removed_ses_suppression", "removed_email_optout",
                   "removed_ghl_dnd", "removed_hub_unsubscribe")
# Review round 2, card 1614: in this mode a hub unsubscribe excludes everyone, paid
# members and certification students included. The weekly modes keep their waiver.
GCC_NO_WAIVER = frozenset()
GCC_UNRESOLVED = ("unknown", "sending")


GCC_PAID_HUB_UNSUB_MESSAGE = "paid member removed by hub unsubscribe only: needs Glen"


def _gcc_block_reason(cx, email, hub_tags=None):
    """suppression_reason, but the hub unsubscribe is read from the COMBINED tags of every
    people row for the address (review round 3). suppression_reason reads one row, so a
    case-variant second row tagged unsubscribed was missed. Database errors raise."""
    email = _email(email)
    reason = email_suppression.suppression_reasons(cx, [email]).get(email)
    if reason is not None:
        return reason
    if hub_tags is None:
        hub_tags = []
        for row in cx.execute("SELECT tags FROM people WHERE lower(trim(email))=?",
                              (email,)).fetchall():
            hub_tags.extend(email_suppression._tags_of(row[0]))
    if email_suppression.has_unsubscribed_tag(hub_tags):
        return email_suppression.UNSUBSCRIBED_TAG
    return None


def _gcc_filter(cx, registrants, hosts, hub, paid=frozenset()):
    """[(email, hub first name)] in address order, and the counts. Filters run in the
    order of GCC_FILTER_ORDER; each person is counted by the first filter that removes
    them. The suppression filters are suppression_reason split by reason, with no
    paid-member waiver: any hub unsubscribe removes the person. Those removals are also
    split into paid (paid or certification, `paid`) and unpaid, for the report."""
    counts = {"registrants_before_filtering": len(registrants)}
    counts.update({key: 0 for key in GCC_FILTER_ORDER})
    hub_unsub = {"paid": [], "unpaid": []}
    kept, seen = [], set()
    for reg in registrants:
        email = _email(reg.get("email"))
        if not email:
            counts["removed_no_valid_email"] += 1
            continue
        if email in seen:
            counts["removed_duplicate"] += 1
            continue
        seen.add(email)
        if email in hosts:
            counts["removed_host"] += 1
            continue
        first, name, _tags = hub.get(email, ("", "", []))
        if _gcc_is_test(email, reg.get("first_name"), reg.get("last_name"), first, name):
            counts["removed_test"] += 1
            continue
        reason = _gcc_block_reason(cx, email, _tags)
        if reason is not None:
            key = {"optout": "removed_email_optout", "ghl-dnd": "removed_ghl_dnd",
                   email_suppression.UNSUBSCRIBED_TAG: "removed_hub_unsubscribe"
                   }.get(reason, "removed_ses_suppression")
            counts[key] += 1
            if key == "removed_hub_unsubscribe":
                hub_unsub["paid" if email in paid else "unpaid"].append(email)
            continue
        kept.append((email, first))
    kept.sort()
    for side in ("paid", "unpaid"):
        counts[f"removed_hub_unsubscribe_{side}"] = len(hub_unsub[side])
        counts[f"removed_hub_unsubscribe_{side}_sha256_8"] = sorted(
            _sha8(e) for e in hub_unsub[side])
    counts["final_count"] = len(kept)
    counts["no_first_name"] = sum(1 for _e, first in kept if not (first or "").strip())
    return kept, counts


def _gcc_unresolved(cx):
    """Rows of this campaign that may or may not have been sent: 'unknown' or 'sending'."""
    marks = ",".join("?" * len(GCC_UNRESOLVED))
    return int(cx.execute("SELECT COUNT(*) FROM weekly_live_invitation_recipients "
                          f"WHERE campaign_id=? AND status IN ({marks})",
                          (GCC_CAMPAIGN_ID, *GCC_UNRESOLVED)).fetchone()[0] or 0)


def _gcc_parse_hashes(raw):
    """The --expect-hashes list as a set. Commas or colons separate; each is 8 hex chars."""
    parts = [p.strip().lower() for p in re.split(r"[,:]", raw or "") if p.strip()]
    bad = [p for p in parts if not re.fullmatch(r"[0-9a-f]{8}", p)]
    if bad:
        raise RuntimeError(f"--expect-hashes holds {len(bad)} value(s) that are not "
                           "8-character hashes")
    if len(set(parts)) != len(parts):
        raise RuntimeError("--expect-hashes repeats a hash")
    return set(parts)


def _gcc_past_cutoff(clock):
    return clock() >= GCC_SEND_DEADLINE


# A row claimed but not sent because the cutoff passed between the claim and the send.
# Neither a hold state nor a retryable one: _claim never takes it again, so no rerun mails
# that person, and every rerun is refused anyway because the cutoff has passed.
GCC_CUTOFF_STATUS = "cutoff_unsent"


def _gcc_send_one_person(connect, email, first, waived, subject, send_one, clock):
    """Check, claim, build, send and record one person. No portal token and no day claim.
    Returns the row's final status, 'held' when another run holds the row, or 'cutoff'
    when the cutoff passed after the claim: nothing was sent and the row is marked."""
    with connect() as cx:
        if (_suppressed_for_invitation(cx, email, waived)
                or _gcc_block_reason(cx, email) is not None):
            _record_suppressed(cx, GCC_CAMPAIGN_ID, email)
            return ("held" if _existing_status(cx, GCC_CAMPAIGN_ID, email) in HOLD_STATES
                    else "suppressed")
        if not _claim(cx, GCC_CAMPAIGN_ID, email):
            return "held"
    try:
        text, body_html = _gcc_copy(first, "", False, GCC_DATE, email, footer=False)
        if any(bad in (text + body_html).lower()
               for bad in ("practicebetter", "practice better", "skool", "zoom.us/")):
            raise RuntimeError("deprecated or private destination found in the copy")
    except Exception as exc:
        with connect() as cx:
            _record_recipient(cx, GCC_CAMPAIGN_ID, email, "", "", "failed",
                              f"before send: {type(exc).__name__}")
        raise
    # Review round 4: the last check, after the claim was committed, right before SES.
    if _gcc_past_cutoff(clock):
        with connect() as cx:
            _record_recipient(cx, GCC_CAMPAIGN_ID, email, "", "", GCC_CUTOFF_STATUS,
                              "cutoff passed after the claim; not sent")
        return "cutoff"
    status, message_id, error = send_one(email, subject, text, body_html)
    with connect() as cx:
        _record_recipient(cx, GCC_CAMPAIGN_ID, email, "", message_id, status, error)
    return status


def run_group_coaching_change(args, *, send_one=None, sleep=None, clock=None):
    target_date = datetime.fromisoformat(args.date).date()
    if target_date != GCC_DATE:
        raise RuntimeError(f"--group-coaching-change-1614 is for --date {GCC_DATE}")
    subject, _template = _gcc_copy_source()
    _refuse_em_dash(subject, GCC_DATE, _gcc_copy)
    expect = getattr(args, "expect_count", None)
    clock = clock or (lambda: datetime.now(timezone.utc))
    if args.send:
        if expect is None:
            raise RuntimeError("--send needs --expect-count N, the dry run's final_count")
        if getattr(args, "expect_hashes", None) is None:
            raise RuntimeError("--send needs --expect-hashes, the dry run's expect_hashes")
        if _gcc_past_cutoff(clock):
            raise RuntimeError("the MasterClass this email announces has started; "
                               "refusing to send it now")
        _require_ses_on()
    steps, wait_minutes, complaint_max = _ramp_config(args)
    send_one = send_one or _ses_send_one
    sleep = sleep or time.sleep
    registrants, meeting = _gcc_registrants()
    hosts = _gcc_host_addresses(meeting)
    hub = _hub_people()
    waived = GCC_NO_WAIVER
    # Read only to report which hub-unsubscribed registrants are paid; it waives nothing.
    paid, certification = _authoritative_access_sets()
    connect = lambda: appmod.db.connect(appmod.LOG_DB)
    with connect() as cx:
        final_list, counts = _gcc_filter(cx, registrants, hosts, hub, paid | certification)
        _init_run_tables(cx)
        sendable = []
        counts["already_sent"] = 0
        # Review round 2: a row that may have been sent must be resolved by a person
        # before ANY send, so the whole run refuses while one exists.
        counts["unresolved_rows"] = _gcc_unresolved(cx)
        for email, first in final_list:
            prior = _existing_status(cx, GCC_CAMPAIGN_ID, email)
            if prior in HOLD_STATES:
                counts["already_sent"] += 1
            else:
                sendable.append((email, first))
    counts["would_send"] = len(sendable)
    plan = [end - start for start, end in _step_slices(len(sendable), steps)]
    report = {"transport": "ses", "campaign_id": GCC_CAMPAIGN_ID, "subject": subject,
              "counts": counts, "recipients_sha256_8": [_sha8(e) for e, _f in final_list],
              # The exact --expect-hashes value. render-script-job.py refuses commas in an
              # argument, so the colon form is the one to pass through that runner.
              "expect_hashes": ",".join(_sha8(e) for e, _f in final_list),
              "expect_hashes_render_runner": ":".join(_sha8(e) for e, _f in final_list),
              "step_sizes": plan, "step_wait_minutes": wait_minutes,
              "complaint_max": complaint_max, "sender": FROM_ADDRESS}
    if args.dry_run:
        print(json.dumps({"status": ("DRY_RUN_UNRESOLVED_ROWS" if counts["unresolved_rows"]
                                     else "DRY_RUN"), **report}, sort_keys=True))
        return 0
    if counts["unresolved_rows"]:
        print(json.dumps({"status": "refused_unresolved_rows",
                          "unresolved_rows": counts["unresolved_rows"],
                          "campaign_id": GCC_CAMPAIGN_ID,
                          "detail": f"{counts['unresolved_rows']} ledger row(s) are unknown "
                                    "or sending; resolve them before any send. "
                                    "Nobody was mailed."}, sort_keys=True), flush=True)
        return 6
    if (counts["removed_hub_unsubscribe_paid"]
            and getattr(args, "paid_hub_unsub_decided", None) != "exclude"):
        print(json.dumps({"status": "refused_paid_hub_unsubscribe",
                          "detail": GCC_PAID_HUB_UNSUB_MESSAGE,
                          "removed_hub_unsubscribe_paid":
                              counts["removed_hub_unsubscribe_paid"],
                          "campaign_id": GCC_CAMPAIGN_ID}, sort_keys=True), flush=True)
        print(GCC_PAID_HUB_UNSUB_MESSAGE, flush=True)
        return 8
    wanted = _gcc_parse_hashes(args.expect_hashes)
    have = {_sha8(e) for e, _f in final_list}
    if wanted != have:
        added, missing = sorted(have - wanted), sorted(wanted - have)
        raise RuntimeError("the final recipients differ from --expect-hashes: added "
                           f"{','.join(added) or 'none'}; missing "
                           f"{','.join(missing) or 'none'}; nobody was mailed")
    if int(expect) != counts["final_count"]:
        raise RuntimeError(f"--expect-count {expect} does not match the final count "
                           f"{counts['final_count']}; nobody was mailed")

    with connect() as cx:
        _refuse_if_running(cx, GCC_CAMPAIGN_ID)
        cx.execute(
            "INSERT INTO weekly_live_invitation_runs "
            "(campaign_id,target_date,campaign_name,subject,status,counts_json,started_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET "
            "campaign_name=excluded.campaign_name,subject=excluded.subject,"
            "status=excluded.status,counts_json=excluded.counts_json,updated_at=excluded.updated_at",
            (GCC_CAMPAIGN_ID, GCC_DATE.isoformat(), GCC_CAMPAIGN_NAME, subject, "sending",
             json.dumps({**counts, "transport": "ses"}, sort_keys=True), _now(), _now()))
        cx.commit()
        resumed = _campaign_reputation(cx, GCC_CAMPAIGN_ID)["sent"] > 0
    counts.update({"sent": 0, "failed": 0, "unknown": 0, "suppressed": 0,
                   "held_by_other_run": 0, "complaints": 0, "hard_bounces": 0,
                   "steps_done": 0, "left_unsent_at_cutoff": 0})
    final, failures_in_a_row = None, 0
    try:
        for step_no, (start, end) in enumerate(_step_slices(len(sendable), steps), start=1):
            if (step_no > 1 or resumed) and wait_minutes:
                _touch_run(connect, GCC_CAMPAIGN_ID)
                sleep(wait_minutes * 60)
                _touch_run(connect, GCC_CAMPAIGN_ID)
            if _gcc_past_cutoff(clock):
                final = "stopped_cutoff"
                counts["left_unsent_at_cutoff"] = len(sendable) - start
                break
            with connect() as cx:
                rep = _campaign_reputation(cx, GCC_CAMPAIGN_ID)
            counts["complaints"], counts["hard_bounces"] = rep["complaints"], rep["hard_bounces"]
            if _over_threshold(rep, complaint_max):
                final = "halted_complaints"
                break
            for index in range(start, end):
                email, first = sendable[index]
                if _gcc_past_cutoff(clock):
                    # Nobody after this point is claimed or marked: they stay unsent.
                    final = "stopped_cutoff"
                    counts["left_unsent_at_cutoff"] = len(sendable) - index
                    break
                status = _gcc_send_one_person(connect, email, first, waived, subject,
                                              send_one, clock)
                if status == "cutoff":
                    final = "stopped_cutoff"
                    counts["left_unsent_at_cutoff"] = len(sendable) - index
                    break
                if status == "held":
                    counts["held_by_other_run"] += 1
                    continue
                counts[status] = counts.get(status, 0) + 1
                if status == "unknown":
                    final = "stopped_unknown"
                    break
                failures_in_a_row = failures_in_a_row + 1 if status == "failed" else 0
                if failures_in_a_row >= MAX_CONSECUTIVE_FAILURES:
                    final = "stopped_failures"
                    break
                sleep(SES_PAUSE_SECONDS)
            counts["steps_done"] = step_no
            print(json.dumps({"campaign_id": GCC_CAMPAIGN_ID, "transport": "ses",
                              "step": step_no, "step_size": end - start,
                              "sent_total": counts["sent"], "failed_total": counts["failed"],
                              "complaints_before_step": rep["complaints"],
                              "time_hst": datetime.now(HST).isoformat()},
                             sort_keys=True), flush=True)
            if final:
                break
    except BaseException:
        with connect() as cx:
            cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,"
                       "updated_at=? WHERE campaign_id=?",
                       ("stopped_error", json.dumps({**counts, "transport": "ses"},
                                                    sort_keys=True), _now(), GCC_CAMPAIGN_ID))
            cx.commit()
        raise
    with connect() as cx:
        rep = _campaign_reputation(cx, GCC_CAMPAIGN_ID)
        counts["complaints"], counts["hard_bounces"] = rep["complaints"], rep["hard_bounces"]
        counts["unresolved_rows"] = _gcc_unresolved(cx)
        if final is None:
            final = ("verified_sent" if counts["failed"] == 0
                     and counts["held_by_other_run"] == 0
                     and counts["unresolved_rows"] == 0 else "needs_attention")
        cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,updated_at=? "
                   "WHERE campaign_id=?",
                   (final, json.dumps({**counts, "transport": "ses"}, sort_keys=True), _now(),
                    GCC_CAMPAIGN_ID))
        cx.commit()
    print(json.dumps({"status": final, **report, "counts": counts}, sort_keys=True))
    return {"verified_sent": 0, "needs_attention": 2, "stopped_unknown": 3,
            "halted_complaints": 4, "stopped_failures": 5, "stopped_cutoff": 7}[final]


# ---------------------------------------------------------------------------
# Card 1777, Glen approved 2026-12-30T21:19:20Z. The free MasterClass of Tuesday
# 29 December 2026 never opened: the host did not start it. This mode sends the approved
# apology to that occurrence's Zoom registrants, once each, through SES. The class has
# moved to Tuesday 5 January 2027 at 14:00 HST, which the copy names, so a real send
# first reads that occurrence back from Zoom and refuses unless it starts then.
#
# Zoom occurrence ids are the occurrence's ORIGINAL start. Both of these were moved from
# a Wednesday (e9eba1f4 moved the 30 Dec one), so their ids decode to Wednesdays:
# 1798675200000 is Wed 30 Dec and 1799280000000 is Wed 6 Jan. The gate therefore reads
# the occurrence's start_time from Zoom and never decodes the id.
# ---------------------------------------------------------------------------
MM_CAMPAIGN_ID = "masterclass-missed-2026-12-29-apology"
MM_CAMPAIGN_NAME = "MasterClass missed 29 Dec apology | card 1777"
MM_DATE = datetime(2026, 12, 29).date()
MM_COPY_PATH = Path(__file__).resolve().parents[1] / "data" / "masterclass-missed-2026-12-29.md"
MM_COPY_MD5 = "d08ebd8466dd68fe06e5e537376d3521"
MM_SUBJECT = "Tuesday, December 29 MasterClass did not open"
MM_GREETING = "Aloha {first_name},"
MM_LINK_PLACEHOLDER = "{portal link}"
MM_SERIES_MEETING_ID = "97681044460"
# The 29 Dec class that never opened. Kept for the record: Zoom lists the same series
# registrants with or without it, so the audience is chosen with --audience instead.
MM_MISSED_OCCURRENCE = "1798675200000"
MM_NEXT_OCCURRENCE = "1799280000000"        # the 5 Jan class the email names
MM_NEXT_EVENT_ROW = 21                      # masterclass_events row for 5 Jan
MM_NEXT_START = datetime(2027, 1, 5, 14, 0, tzinfo=HST)
# render-script-job.py refuses "@" in an argument, so the one test inbox is a constant.
TEST_INBOX = "emaryvanmerlin@gmail.com"
# A run that stopped part way, with no row left 'sending' or 'unknown', may be resumed
# with --resume, and only then. Any other prior run refuses a second one outright.
# 'sending' here is a run whose process died: _refuse_if_running still refuses one that
# was touched in the last three hours. A resume retries only people with no ledger row
# or a 'failed' row, never one sent, suppressed or left unsent at the cutoff.
MM_RESUMABLE = ("stopped_error", "stopped_failures", "needs_attention", "sending")
MM_RETRY_ON_RESUME = ("", "failed")
_MM_SOURCE = {}


def _mm_copy_source(path=None):
    """(subject, body template) from the pinned file. Refuses unless its md5 matches."""
    import hashlib
    raw = Path(path or MM_COPY_PATH).read_bytes()
    digest = hashlib.md5(raw).hexdigest()
    if digest != MM_COPY_MD5:
        raise RuntimeError(f"masterclass apology copy md5 is {digest}, expected "
                           f"{MM_COPY_MD5}; refusing to send unapproved wording")
    if digest in _MM_SOURCE:
        return _MM_SOURCE[digest]
    lines = raw.decode("utf-8").split("\n")
    if not lines[0].startswith("Subject: "):
        raise RuntimeError("masterclass apology copy: first line is not the Subject")
    subject = lines[0][len("Subject: "):].strip()
    body = [i for i, line in enumerate(lines) if line.strip() and i > 0]
    if not body or lines[body[0]] != MM_GREETING:
        raise RuntimeError(f"masterclass apology copy: the body does not start with "
                           f"{MM_GREETING!r}")
    template = "\n".join(lines[body[0]:]).rstrip("\n")
    rest = template.replace(MM_GREETING, "", 1).replace(MM_LINK_PLACEHOLDER, "", 1)
    if template.count(MM_LINK_PLACEHOLDER) != 1 or "{" in rest or "}" in rest:
        raise RuntimeError("masterclass apology copy: placeholders are not exactly "
                           "{first_name} and {portal link}")
    _MM_SOURCE[digest] = (subject, template)
    return subject, template


def _mm_copy(first_name, portal_url, eligible=False, target_date=None, email="", *,
             footer=True):
    """The same arguments as _copy. The greeting follows the weekly rule: a real first
    name, else plain "Aloha,". The link is the weekly Live Calendar link."""
    _subject, template = _mm_copy_source()
    first_name = (first_name or "").strip()
    if _built_from_address(first_name, email):
        first_name = ""
    greeting = f"Aloha {first_name}," if first_name else "Aloha,"
    text = template.replace(MM_GREETING, greeting, 1).replace(
        MM_LINK_PLACEHOLDER, portal_url or "", 1)
    body_html = _html_body(text, portal_url)
    if email and footer:
        from dashboard import unsubscribe as _un
        text = text + _un.footer_text(email, UNSUB_SCOPE)
        body_html = body_html + _un.footer_html(email, UNSUB_SCOPE)
    return text, body_html


def _mm_zoom():
    """(token, zoom module) after checking the free-masterclass series row names the
    expected Zoom meeting."""
    from dashboard import zoom   # after `import app` at the top: gevent patches first
    with appmod.db.connect(appmod.LOG_DB) as cx:
        row = cx.execute("SELECT zoom_meeting_id FROM live_event_series "
                         "WHERE series_key='free-masterclass'").fetchone()
    if not row or str(row[0] or "").strip() != MM_SERIES_MEETING_ID:
        raise RuntimeError("the free-masterclass series row does not name Zoom meeting "
                           f"{MM_SERIES_MEETING_ID}")
    token = zoom.get_token(os.environ["ZOOM_ACCOUNT_ID"], os.environ["ZOOM_CLIENT_ID"],
                           os.environ["ZOOM_CLIENT_SECRET"])
    return token, zoom


MM_AUDIENCES = ("zoom", "event20")
MM_MISSED_EVENT_ROW = 20                    # masterclass_events row for 29 Dec
MM_MISSED_START = datetime(2026, 12, 29, 14, 0)


def _mm_zoom_registrants(token, zoom):
    """Audience Z. Zoom returns the same registrants with or without an occurrence id
    (measured 2026-12-30: 48 either way), so this is the series-wide list."""
    return zoom.list_registrants(token, MM_SERIES_MEETING_ID)


def _mm_event_registrants():
    """Audience E: the portal's own RSVPs for the 29 Dec row, as registrant dicts.
    The name is used only by the test-registration filter, never for the greeting."""
    with appmod.db.connect(appmod.LOG_DB) as cx:
        rows = cx.execute("SELECT email, name FROM masterclass_registrations "
                          "WHERE event_id=? ORDER BY id", (MM_MISSED_EVENT_ROW,)).fetchall()
        event = cx.execute("SELECT start_ts FROM masterclass_events WHERE id=?",
                           (MM_MISSED_EVENT_ROW,)).fetchone()
    try:
        start = datetime.fromisoformat(str(event[0] or "")[:19]) if event else None
    except ValueError:
        start = None
    issues = ([] if start == MM_MISSED_START else
              [f"masterclass_events row {MM_MISSED_EVENT_ROW} is not the 29 Dec 14:00 class"])
    return [{"email": r[0], "first_name": r[1] or ""} for r in rows], issues


def _mm_addresses(registrants):
    out = {_email(r.get("email")) for r in registrants}
    out.discard("")
    return out


def _mm_read_hashes(path):
    """12-char sha256 prefixes, one per line; blank lines and # comments skipped."""
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if not re.fullmatch(r"[0-9a-f]{12}", line):
            raise RuntimeError("--check-hashes: every line must be a 12-character hash")
        out.append(line)
    return out


def _mm_date_gate(token, zoom):
    """Issues with the 5 Jan class the email names, [] when it is right. Reads the
    occurrence back from Zoom, and checks the portal row the Live Calendar shows."""
    issues = []
    meeting = zoom.get_meeting(token, MM_SERIES_MEETING_ID)
    if str(meeting.get("meeting_id") or "") != MM_SERIES_MEETING_ID:
        issues.append("Zoom returned a different meeting")
    occ = [o for o in meeting.get("occurrences") or []
           if str(o.get("occurrence_id") or "") == MM_NEXT_OCCURRENCE]
    if not occ:
        issues.append(f"Zoom occurrence {MM_NEXT_OCCURRENCE} not found")
    else:
        occ = occ[0]
        if str(occ.get("status") or "available").lower() == "deleted":
            issues.append(f"Zoom occurrence {MM_NEXT_OCCURRENCE} is deleted")
        try:
            start = datetime.fromisoformat(str(occ.get("start_time") or "")
                                           .replace("Z", "+00:00"))
        except ValueError:
            start = None
        if start is None or start.tzinfo is None or start != MM_NEXT_START:
            shown = start.astimezone(HST).isoformat() if start and start.tzinfo else start
            issues.append(f"Zoom occurrence {MM_NEXT_OCCURRENCE} starts at {shown}, "
                          f"expected {MM_NEXT_START.isoformat()}")
    with appmod.db.connect(appmod.LOG_DB) as cx:
        row = cx.execute("SELECT start_ts,zoom_meeting_id,zoom_occurrence_id FROM "
                         "masterclass_events WHERE id=?", (MM_NEXT_EVENT_ROW,)).fetchone()
    if not row:
        issues.append(f"masterclass_events row {MM_NEXT_EVENT_ROW} missing")
    else:
        try:   # read as _masterclass_gate reads start_ts: local HST, first 19 chars
            row_start = datetime.fromisoformat(str(row[0] or "")[:19])
        except ValueError:
            row_start = None
        if row_start != MM_NEXT_START.replace(tzinfo=None):
            issues.append(f"masterclass_events row {MM_NEXT_EVENT_ROW} starts at {row[0]}")
        if (str(row[1] or "").strip() != MM_SERIES_MEETING_ID
                or str(row[2] or "").strip() != MM_NEXT_OCCURRENCE):
            issues.append(f"masterclass_events row {MM_NEXT_EVENT_ROW} does not point at "
                          f"occurrence {MM_NEXT_OCCURRENCE}")
    return issues


MM_DROP_ORDER = ("dropped_no_valid_email", "dropped_duplicate", "dropped_host",
                 "dropped_test", "dropped_suppressed")


def _mm_filter(cx, registrants, hosts, hub, waived, paid):
    """([(email, first name)] in address order, counts). Each person is counted by the
    first reason that drops them. Suppression is the weekly invitation's own check,
    _suppressed_for_invitation, with its waiver: every suppression-table row blocks, and
    a hub unsubscribe tag alone is waived for paid members and certification."""
    counts = {"listed": len(registrants), "matched_to_contacts": 0}
    counts.update({key: 0 for key in MM_DROP_ORDER})
    reasons, dropped_paid = {}, []
    kept, seen = [], set()
    for reg in registrants:
        email = _email(reg.get("email"))
        if not email:
            counts["dropped_no_valid_email"] += 1
            continue
        if email in seen:
            counts["dropped_duplicate"] += 1
            continue
        seen.add(email)
        if email in hub:
            counts["matched_to_contacts"] += 1
        hub_first, hub_name, _tags = hub.get(email, ("", "", []))
        drop = None
        if email in hosts:
            drop = "dropped_host"
        elif _gcc_is_test(email, reg.get("first_name"), reg.get("last_name"),
                          hub_first, hub_name):
            drop = "dropped_test"
        elif _suppressed_for_invitation(cx, email, waived):
            drop = "dropped_suppressed"
            reason = email_suppression.suppression_reason(cx, email) or "unknown"
            reasons[reason] = reasons.get(reason, 0) + 1
        if drop:
            counts[drop] += 1
            if email in paid:
                dropped_paid.append(email)
            continue
        # Round 3: the hub's first name only, never Zoom's or the portal's. _mm_copy
        # then applies the weekly rule; anything else greets "Aloha,".
        kept.append((email, (hub_first or "").strip()))
    kept.sort()
    counts["dropped_suppressed_by_reason"] = dict(sorted(reasons.items()))
    counts["dropped_paid_sha256_12"] = sorted(_address_hash(e) for e in dropped_paid)
    counts["final_count"] = len(kept)
    counts["no_first_name"] = sum(1 for _e, f in kept if not f)
    return kept, counts


def _mm_ledger(cx):
    """(rows in a hold state, rows 'sending' or 'unknown', the run row's status)."""
    marks = ",".join("?" * len(HOLD_STATES))
    held = cx.execute("SELECT COUNT(*) FROM weekly_live_invitation_recipients "
                      f"WHERE campaign_id=? AND status IN ({marks})",
                      (MM_CAMPAIGN_ID, *HOLD_STATES)).fetchone()[0]
    unresolved = cx.execute("SELECT COUNT(*) FROM weekly_live_invitation_recipients "
                            "WHERE campaign_id=? AND status IN ('sending','unknown')",
                            (MM_CAMPAIGN_ID,)).fetchone()[0]
    row = cx.execute("SELECT status FROM weekly_live_invitation_runs WHERE campaign_id=?",
                     (MM_CAMPAIGN_ID,)).fetchone()
    return int(held or 0), int(unresolved or 0), (row[0] if row else "")


def _mm_past_cutoff(clock):
    return clock() >= MM_NEXT_START


def _mm_send_one(connect, email, first, waived, subject, send_one, clock, *, to=None,
                 record=True, portal_url=None):
    """Check, claim, build, send and record one person. With record=False (the test
    run) nothing is written: no claim, no ledger row, no portal token, and the mail goes
    to `to`. Returns the final status, 'held' when another run holds the row, or
    'cutoff' when 5 Jan 14:00 HST passed before the SES call: nothing was sent.

    Review round 2: suppression and the cutoff are checked again after the token and
    the render, immediately before send_one, so neither can change unseen in between."""
    with connect() as cx:
        if _suppressed_for_invitation(cx, email, waived):
            if record:
                _record_suppressed(cx, MM_CAMPAIGN_ID, email)
                return ("held" if _existing_status(cx, MM_CAMPAIGN_ID, email) in HOLD_STATES
                        else "suppressed")
            return "suppressed"
        if record and not _claim(cx, MM_CAMPAIGN_ID, email):
            return "held"
    try:
        if portal_url is None:
            with connect() as cx:
                token = client_portal.ensure_token(cx, email, "")
                cx.commit()
            portal_url = portal_link(token)
        # Round 3: rendered for the registrant (greeting rule against THEIR address);
        # only the delivery goes to `to`.
        text, body_html = _mm_copy(first, portal_url, False, MM_DATE, email,
                                   footer=False)
        if any(bad in (text + body_html).lower()
               for bad in ("practicebetter", "practice better", "skool", "zoom.us/")):
            raise RuntimeError("deprecated or private destination found in the copy")
    except Exception as exc:
        if record:
            with connect() as cx:
                _record_recipient(cx, MM_CAMPAIGN_ID, email, "", "", "failed",
                                  f"before send: {type(exc).__name__}")
        raise
    with connect() as cx:
        blocked = _suppressed_for_invitation(cx, email, waived)
        if blocked and record:
            # This run holds the row ('sending'), so it is ours to mark.
            _record_recipient(cx, MM_CAMPAIGN_ID, email, "", "", "suppressed",
                              "suppressed after the claim; not sent")
    if blocked:
        return "suppressed"
    if _mm_past_cutoff(clock):
        if record:
            with connect() as cx:
                _record_recipient(cx, MM_CAMPAIGN_ID, email, "", "", GCC_CUTOFF_STATUS,
                                  "cutoff passed after the claim; not sent")
        return "cutoff"
    status, message_id, error = send_one(to or email, subject, text, body_html)
    if record:
        with connect() as cx:
            _record_recipient(cx, MM_CAMPAIGN_ID, email, "", message_id, status, error)
    return status


def _mm_stored_link(cx, email):
    """The person's existing Live Calendar link, read only, or None if no token is stored.
    The test run uses this so it creates no portal for anyone."""
    from dashboard import notify_state as _ns
    token = _ns.get_state(cx, email).get("portal_token") or ""
    return portal_link(token) if token else None


def run_masterclass_missed(args, *, send_one=None, sleep=None, clock=None):
    """Dry run (default), --test-run, or --send. Prints counts only: never an address,
    a name or a link."""
    if datetime.fromisoformat(args.date).date() != MM_DATE:
        raise RuntimeError(f"--masterclass-missed-1777 is for --date {MM_DATE}")
    test_run = bool(getattr(args, "test_run", False))
    subject, _template = _mm_copy_source()
    if subject != MM_SUBJECT:
        raise RuntimeError("masterclass apology subject is not the approved one")
    _refuse_em_dash(subject, MM_DATE, _mm_copy)
    clock = clock or (lambda: datetime.now(timezone.utc))
    send_one = send_one or _ses_send_one
    sleep = sleep or time.sleep
    if (args.send or test_run) and _mm_past_cutoff(clock):
        raise RuntimeError("the 5 January class this email names has started; refusing")
    if args.send or test_run:
        _require_ses_on()
    steps, wait_minutes, complaint_max = _ramp_config(args)
    token, zoom = _mm_zoom()
    gate_issues = _mm_date_gate(token, zoom)
    if args.send and gate_issues:
        raise RuntimeError("5 January date gate failed: " + "; ".join(gate_issues))
    audience = getattr(args, "audience", None)
    if (args.send or test_run) and audience not in MM_AUDIENCES:
        raise RuntimeError("--send and --test-run need --audience zoom or "
                           "--audience event20")
    check_hashes = getattr(args, "check_hashes", None)
    if check_hashes and (args.send or test_run):
        raise RuntimeError("--check-hashes is for a dry run only")
    zoom_regs = _mm_zoom_registrants(token, zoom)
    event_regs, event_issues = _mm_event_registrants()
    if audience == "event20" and (args.send or test_run) and event_issues:
        raise RuntimeError("; ".join(event_issues))
    z_set, e_set = _mm_addresses(zoom_regs), _mm_addresses(event_regs)
    overlap = {"zoom_series": len(z_set), "event20": len(e_set),
               "event20_and_zoom": len(e_set & z_set),
               "event20_not_on_zoom": len(e_set - z_set)}
    hosts = _gcc_host_addresses()
    hub = _hub_people()
    paid, certification = _authoritative_access_sets()
    waived = paid | certification
    connect = lambda: appmod.db.connect(appmod.LOG_DB)
    resume = bool(getattr(args, "resume", False))
    per = {}
    with connect() as cx:
        _init_run_tables(cx)
        held, unresolved, run_status = _mm_ledger(cx)
        for name, regs in (("zoom", zoom_regs), ("event20", event_regs)):
            final_list, counts = _mm_filter(cx, regs, hosts, hub, waived, waived)
            sendable = [(e, f) for e, f in final_list
                        if (_existing_status(cx, MM_CAMPAIGN_ID, e) in MM_RETRY_ON_RESUME
                            if resume
                            else _existing_status(cx, MM_CAMPAIGN_ID, e) not in HOLD_STATES)]
            counts["would_send"] = len(sendable)
            per[name] = (sendable, counts)
    shown = audience or "zoom"
    sendable, counts = per[shown]
    counts.update({"already_in_ledger": held, "unresolved_rows": unresolved})
    report = {"campaign_id": MM_CAMPAIGN_ID, "transport": "ses", "subject": subject,
              "audience": audience, "counts": counts if audience else None,
              "audiences": {name: c for name, (_s, c) in per.items()},
              "audience_overlap": overlap, "event20_issues": event_issues,
              "already_in_ledger": held, "unresolved_rows": unresolved,
              "date_gate_ok": not gate_issues,
              "date_gate_issues": gate_issues, "run_status": run_status,
              "step_sizes": [e - s for s, e in _step_slices(len(sendable), steps)],
              "step_wait_minutes": wait_minutes, "complaint_max": complaint_max}

    if not args.send and not test_run:
        if check_hashes:
            e_hashes = {_address_hash(e) for e in e_set}
            print(json.dumps({"status": "HASH_CHECK", "in_event20": {
                h: ("yes" if h in e_hashes else "no")
                for h in _mm_read_hashes(check_hashes)}}, sort_keys=True), flush=True)
        print(json.dumps({"status": "DRY_RUN", **report}, sort_keys=True))
        return 0

    if test_run:
        # One rendered email, for the first would-send registrant who already has a
        # stored portal token, to TEST_INBOX only. Nothing is written anywhere.
        with connect() as cx:
            pick = next(((e, f, link) for e, f in sendable
                         for link in [_mm_stored_link(cx, e)] if link), None)
        if pick is None:
            raise RuntimeError("no would-send registrant has a stored portal token")
        email, first, link = pick
        status = _mm_send_one(connect, email, first, waived, "[TEST] " + subject, send_one,
                              clock, to=TEST_INBOX, record=False, portal_url=link)
        print(json.dumps({"status": f"TEST_{status.upper()}", "campaign_id": MM_CAMPAIGN_ID,
                          "registrant_sha256_12": _address_hash(email),
                          "first_name_present": bool(first),
                          "date_gate_ok": not gate_issues}, sort_keys=True))
        return 0 if status == "sent" else 2

    # The real send.
    if unresolved:
        raise RuntimeError(f"{unresolved} ledger row(s) are 'sending' or 'unknown'; "
                           "resolve them first. Nobody was mailed")
    # Review round 2: any prior run refuses, whatever it left in the ledger. Only an
    # interrupted one may go on, and only with --resume.
    if resume:
        if not run_status:
            raise RuntimeError(f"{MM_CAMPAIGN_ID} has no prior run: nothing to resume")
        if run_status not in MM_RESUMABLE:
            raise RuntimeError(f"{MM_CAMPAIGN_ID} run is {run_status!r}, not an "
                               "interrupted run; --resume refused. Nobody was mailed")
    elif run_status in MM_RESUMABLE:
        raise RuntimeError(f"{MM_CAMPAIGN_ID} run stopped as {run_status!r}; refusing a "
                           "second run. Pass --resume to finish it. Nobody was mailed")
    elif run_status or held:
        raise RuntimeError(f"{MM_CAMPAIGN_ID} already ran ({run_status or 'no run row'}, "
                           f"{held} send(s)); refusing a second run. Nobody was mailed")
    with connect() as cx:
        _refuse_if_running(cx, MM_CAMPAIGN_ID)
        cx.execute(
            "INSERT INTO weekly_live_invitation_runs "
            "(campaign_id,target_date,campaign_name,subject,status,counts_json,started_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(campaign_id) DO UPDATE SET "
            "status=excluded.status,counts_json=excluded.counts_json,updated_at=excluded.updated_at",
            (MM_CAMPAIGN_ID, MM_DATE.isoformat(), MM_CAMPAIGN_NAME, subject, "sending",
             json.dumps(counts, sort_keys=True), _now(), _now()))
        cx.commit()
    counts.update({"sent": 0, "failed": 0, "unknown": 0, "suppressed": 0,
                   "held_by_other_run": 0, "complaints": 0, "steps_done": 0})
    final, failures_in_a_row = None, 0
    try:
        for step_no, (start, end) in enumerate(_step_slices(len(sendable), steps), start=1):
            if (step_no > 1 or held) and wait_minutes:
                _touch_run(connect, MM_CAMPAIGN_ID)
                sleep(wait_minutes * 60)
                _touch_run(connect, MM_CAMPAIGN_ID)
            with connect() as cx:
                rep = _campaign_reputation(cx, MM_CAMPAIGN_ID)
            counts["complaints"] = rep["complaints"]
            if _over_threshold(rep, complaint_max):
                final = "halted_complaints"
                break
            if _mm_past_cutoff(clock):
                final = "stopped_cutoff"
                break
            for email, first in sendable[start:end]:
                status = _mm_send_one(connect, email, first, waived, subject, send_one,
                                      clock)
                if status == "cutoff":
                    final = "stopped_cutoff"
                    break
                if status == "held":
                    counts["held_by_other_run"] += 1
                    continue
                counts[status] = counts.get(status, 0) + 1
                if status == "unknown":
                    final = "stopped_unknown"
                    break
                failures_in_a_row = failures_in_a_row + 1 if status == "failed" else 0
                if failures_in_a_row >= MAX_CONSECUTIVE_FAILURES:
                    final = "stopped_failures"
                    break
                sleep(SES_PAUSE_SECONDS)
            counts["steps_done"] = step_no
            print(json.dumps({"campaign_id": MM_CAMPAIGN_ID, "step": step_no,
                              "sent_total": counts["sent"],
                              "failed_total": counts["failed"]}, sort_keys=True), flush=True)
            if final:
                break
    except BaseException:
        with connect() as cx:
            cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,"
                       "updated_at=? WHERE campaign_id=?",
                       ("stopped_error", json.dumps(counts, sort_keys=True), _now(),
                        MM_CAMPAIGN_ID))
            cx.commit()
        raise
    if final is None:
        final = ("verified_sent" if counts["failed"] == 0 and counts["held_by_other_run"] == 0
                 else "needs_attention")
    with connect() as cx:
        cx.execute("UPDATE weekly_live_invitation_runs SET status=?,counts_json=?,updated_at=? "
                   "WHERE campaign_id=?",
                   (final, json.dumps(counts, sort_keys=True), _now(), MM_CAMPAIGN_ID))
        cx.commit()
    print(json.dumps({"status": final, **report, "counts": counts}, sort_keys=True))
    return {"verified_sent": 0, "needs_attention": 2, "stopped_unknown": 3,
            "halted_complaints": 4, "stopped_failures": 5, "stopped_cutoff": 7}[final]


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--send", action="store_true")
    mode.add_argument("--test-run", dest="test_run", action="store_true",
                      help="with --masterclass-missed-1777: one rendered email to "
                           "TEST_INBOX only, nothing written")
    parser.add_argument("--date", required=True,
                        help="HST date, YYYY-MM-DD: a Wednesday, or any day with --masterclass-only")
    parser.add_argument("--masterclass-only", dest="masterclass_only", action="store_true",
                        help="one free MasterClass on --date, no Group Coaching (card 1603)")
    parser.add_argument("--duration", type=int, default=None,
                        help="with --masterclass-only: class length in minutes; the gate "
                             "refuses unless the event matches, e.g. 120")
    parser.add_argument("--occurrence-start", dest="occurrence_start", action="store_true",
                        help="with --masterclass-only: also check the Zoom occurrence id "
                             "encodes --date at the advertised hour (epoch ms)")
    parser.add_argument("--join-step-confirmed", dest="join_step_confirmed",
                        action="store_true",
                        help="with --masterclass-only --send: the held join step is confirmed")
    parser.add_argument("--correction", action="store_true",
                        help="send the Live Calendar link correction for --date's campaign")
    parser.add_argument("--only-list", dest="only_list", default=None,
                        help="fingerprints from live_invitation_allowlist.py; required with --send")
    parser.add_argument("--test-to", dest="test_to", default=None,
                        help="with --send: one invitation to this one address, through SES")
    parser.add_argument("--steps", default=None,
                        help=f"SES step sizes, smallest first, e.g. 25,100,250 (or {STEPS_ENV})")
    parser.add_argument("--step-wait-minutes", dest="step_wait_minutes", type=float,
                        default=None, help=f"SES wait before each later step ({STEP_WAIT_ENV})")
    parser.add_argument("--complaint-max", dest="complaint_max", type=float, default=None,
                        help=f"SES halt above this complaint fraction ({COMPLAINT_MAX_ENV})")
    parser.add_argument("--expect-transport", dest="expect_transport", choices=TRANSPORTS,
                        default=None, help="refuse unless the transport flag resolves to this")
    parser.add_argument("--group-coaching-change-1614", dest="group_coaching_change_1614",
                        action="store_true",
                        help="card 1614: the Group Coaching change email to the Group "
                             "Coaching Zoom registrants, through SES; --date 2026-12-29")
    parser.add_argument("--expect-count", dest="expect_count", type=int, default=None,
                        help="with --group-coaching-change-1614 --send: the dry run's "
                             "final_count; any other number refuses")
    parser.add_argument("--paid-hub-unsub-decided", dest="paid_hub_unsub_decided",
                        choices=("exclude",), default=None,
                        help="with --group-coaching-change-1614 --send: Glen decided that "
                             "paid members unsubscribed in the hub only are left out")
    parser.add_argument("--expect-hashes", dest="expect_hashes", default=None,
                        help="with --group-coaching-change-1614 --send: the dry run's "
                             "expect_hashes (commas or colons); any difference refuses")
    parser.add_argument("--masterclass-missed-1777", dest="masterclass_missed_1777",
                        action="store_true",
                        help="card 1777: the apology to the 29 Dec MasterClass registrants, "
                             "through SES; --date 2026-12-29")
    parser.add_argument("--audience", choices=("zoom", "event20"), default=None,
                        help="with --masterclass-missed-1777: who is mailed; required "
                             "for --send and --test-run, no default")
    parser.add_argument("--check-hashes", dest="check_hashes", default=None,
                        help="with --masterclass-missed-1777 --dry-run: a file of 12-char "
                             "sha256 prefixes; prints whether each is in event 20")
    parser.add_argument("--resume", action="store_true",
                        help="with --masterclass-missed-1777 --send: resume an interrupted run")
    args = parser.parse_args()
    try:
        if args.masterclass_missed_1777:
            if args.expect_transport and args.expect_transport != "ses":
                raise RuntimeError(f"--masterclass-missed-1777 sends through ses, "
                                   f"expected {args.expect_transport}")
            if (args.masterclass_only or args.correction or args.test_to or args.only_list
                    or args.group_coaching_change_1614 or args.expect_count is not None
                    or args.expect_hashes is not None
                    or args.paid_hub_unsub_decided is not None):
                raise RuntimeError("--masterclass-missed-1777 runs alone")
            raise SystemExit(run_masterclass_missed(args))
        if args.test_run or args.resume or args.audience or args.check_hashes:
            raise RuntimeError("--test-run, --resume, --audience and --check-hashes are "
                               "only for --masterclass-missed-1777")
        # The launcher passes this with --transport. A sender from before the SES path
        # rejects the unknown argument, so a job sent ahead of the deploy cannot quietly
        # run the GHL path instead.
        if args.group_coaching_change_1614:
            # This mode always sends through SES, whatever LIVE_INVITE_TRANSPORT says, so
            # --expect-transport is checked against the transport actually used.
            if args.expect_transport and args.expect_transport != "ses":
                raise RuntimeError(f"--group-coaching-change-1614 sends through ses, "
                                   f"expected {args.expect_transport}")
        elif args.expect_transport and _transport() != args.expect_transport:
            raise RuntimeError(f"transport is {_transport()}, expected {args.expect_transport}")
        if args.group_coaching_change_1614:
            if (args.masterclass_only or args.correction or args.test_to
                    or args.only_list):
                raise RuntimeError("--group-coaching-change-1614 runs alone: no "
                                   "--masterclass-only, --correction, --test-to or --only-list")
            raise SystemExit(run_group_coaching_change(args))
        if (args.expect_count is not None or args.paid_hub_unsub_decided is not None
                or args.expect_hashes is not None):
            raise RuntimeError("--expect-count, --expect-hashes and --paid-hub-unsub-decided "
                               "are only for --group-coaching-change-1614")
        if args.test_to:
            if args.correction:
                raise RuntimeError("--test-to cannot be combined with --correction")
            raise SystemExit(run_test(args))
        if args.correction and args.masterclass_only:
            raise RuntimeError("--correction cannot be combined with --masterclass-only")
        if args.correction and _transport() == "ses":
            raise RuntimeError("the correction sends through GHL only; it has no SES path")
        raise SystemExit(run_correction(args) if args.correction else run(args))
    except RuntimeError as exc:
        # Our own refusals: their wording holds no address or credential.
        print(json.dumps({"status": "FAILED", "error": str(exc)}), flush=True)
        raise
    except Exception as exc:
        # A database error's text can quote a row, and with it an address (round 2).
        # Print the type and where it was raised, never the message.
        import traceback
        where = [f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}"
                 for f in traceback.extract_tb(exc.__traceback__)]
        print(json.dumps({"status": "FAILED", "error": type(exc).__name__,
                          "where": where[-6:]}), flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
