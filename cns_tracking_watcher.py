#!/usr/bin/env python3
"""CNS tracking watcher — draft customer tracking emails from USPS Click-N-Ship.

Flow (mirrors the E4L Gmail watcher):
  1. Search Glen's mailbox for unprocessed "USPS - Click-N-Ship(R) Payment
     Confirmation" emails from noreply-ecns@usps.com.
  2. Parse each into shipments (tracking #, recipient, address).
  3. Find each recipient: the ship-to address (board orders, then FileMaker), and by
     name the People hub, then E4L (dashboard/tracking_name_lookup.py). GHL is no
     longer read.
  4. Send high-confidence tracking notices through GHL or Amazon SES, chosen by
     TRACKING_EMAIL_TRANSPORT (unset = GHL, as before). Fuzzy/unresolved matches stay
     Gmail drafts for human review.
  5. Record tracking, scheduled delivery, notification audit, and the safe order
     link in shipments so re-runs never double-send.

DEFAULT IS DRY-RUN: prints what it would do and mutates nothing (no drafts, no
DB writes). Pass --live to actually create drafts.

Run against the app database for real matching (in production it runs inside the web
container, through POST /api/cron/cns-tracking):
    doppler run -- python3 cns_tracking_watcher.py            # dry-run
    doppler run -- python3 cns_tracking_watcher.py --live     # create drafts

Auth: needs a Gmail token with gmail.readonly + gmail.compose at
~/.config/google/token.json (mint via scripts/gmail_tracking_auth.py).
"""

from __future__ import annotations

# Gevent must monkey-patch BEFORE ssl/socket are imported. The live run imports
# `app` (for the harvest→onboard helpers), whose own monkey.patch_all() then runs
# after googleapiclient/requests have already pulled in ssl — which recurses to a
# RecursionError on Python 3.12+ (see conftest.py / gevent issue #1016). Patching
# here, first, makes app's later patch_all() a no-op. Guarded + best-effort so the
# watcher still runs if gevent is absent.
try:
    from gevent import monkey
    if not monkey.is_module_patched("ssl"):
        monkey.patch_all()
except ImportError:
    pass

import argparse
import base64
import os
import sqlite3
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dashboard.tracking import (
    parse_cns_confirmation,
    build_tracking_email,
    init_tracking_schema,
    record_shipment,
    shipment_exists,
    shipment_by_tracking,
    link_shipment_to_orders,
    normalize_delivery_date,
)

# Confidence tiers we trust enough to email the customer without a human glance.
#   "high"      — exactly one GHL contact whose name matches the ship-to EXACTLY
#   "harvested" — a single email precision-parsed from the order confirmation
# "medium" (single but fuzzy GHL match) and "low"/none stay drafts for review, so
# --auto-send never mails a guessed recipient.
AUTO_SEND_CONFIDENCES = ("high", "harvested", "address-board", "address-fmp", "hub", "e4l")

# Name-lookup answers that name a recipient. "hub" and "e4l" are one exact-name record
# in the People hub or E4L (dashboard/tracking_name_lookup.py), and take the place GHL's
# exact match ("high") had. "medium" survives for callers that still pass GHL-shaped
# matches; it drafts.
NAME_CONFIDENCES = ("high", "medium", "hub", "e4l")
# Name-lookup answers that must not be guessed past: several people with the name and
# different emails, or a source that could not be read.
NAME_UNRESOLVED = ("conflict", "lookup-failed")

# Which service sends an auto-send tracking email. Unset or "ghl" is GoHighLevel, as
# before. "ses" is Amazon SES. Anything else sends nothing and drafts every email.
TRANSPORT_ENV = "TRACKING_EMAIL_TRANSPORT"
TRANSPORTS = ("ghl", "ses")
# The display name the GHL path has always passed. GHL ignores it and uses the
# location's sender; SES uses it with SES_FROM or ses_mail.DEFAULT_FROM.
FROM_NAME = "Dr. Glen Swartwout"


def transport():
    """'ghl' or 'ses' from TRACKING_EMAIL_TRANSPORT. Raises on any other value."""
    raw = (os.environ.get(TRANSPORT_ENV) or "").strip().lower()
    if not raw:
        return "ghl"
    if raw not in TRANSPORTS:
        raise ValueError(f"{TRANSPORT_ENV} must be 'ghl' or 'ses'")
    return raw

GMAIL_QUERY = 'from:noreply-ecns@usps.com subject:"Payment Confirmation"'
TOKEN_PATH = Path(os.environ.get(
    "GMAIL_TOKEN_PATH", str(Path.home() / ".config" / "google" / "token.json")))
SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
]


def _db_path():
    base = os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent))
    return str(Path(base) / "chat_log.db")


def _iso_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


# ── Gmail plumbing (thin; the testable logic is handle_confirmation) ─────────

def gmail_service(token_path=TOKEN_PATH):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds.expired and creds.refresh_token:
        # Never save: the file is shared, and saving narrows its scopes for every job.
        creds.refresh(Request())
    return build("gmail", "v1", credentials=creds)


def _extract_html(payload):
    """Walk a Gmail message payload and return the first text/html body."""
    if payload.get("mimeType") == "text/html":
        data = payload.get("body", {}).get("data")
        if data:
            return base64.urlsafe_b64decode(data).decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        html = _extract_html(part)
        if html:
            return html
    return ""


def build_raw(subject, html, text, to=None):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    if to:
        msg["To"] = to
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    return base64.urlsafe_b64encode(msg.as_bytes()).decode()


def make_draft_fn(service):
    def draft_fn(to, subject, html, text):
        raw = build_raw(subject, html, text, to=to)
        res = service.users().drafts().create(
            userId="me", body={"message": {"raw": raw}}).execute()
        return res.get("id")
    return draft_fn


def make_ghl_send_fn():
    """Send through the client's GHL contact and return its conversation message id."""
    from dashboard import ghl_email
    def send_fn(to, subject, html, text):
        res = ghl_email.send_via_ghl(
            to, subject, html=html, text=text, from_name="Dr. Glen Swartwout")
        return res.get("id")
    send_fn.channel = "ghl"
    return send_fn


class _Lent:
    """Lends the watcher's open connection to ses_mail.deliver for its suppression
    check without closing it."""
    def __init__(self, cx):
        self.cx = cx

    def __enter__(self):
        return self.cx

    def __exit__(self, *exc):
        return False


def make_ses_send_fn():
    """Send through Amazon SES. Returns ses_mail.deliver's (outcome, message_id):
    "ses" sent, "unknown" may have been sent, "suppressed", or None when SES surely
    sent nothing. Transactional: no unsubscribe footer, so the wording is unchanged.
    The caller has already run the full suppression check and claimed the shipments
    rows. There is no fallback to another channel."""
    from dashboard import ses_mail

    def send_fn(cx, to, subject, html, text):
        return ses_mail.deliver(lambda: _Lent(cx), to, subject, text, html,
                                marketing=False, from_name=FROM_NAME)
    send_fn.channel = "ses"
    return send_fn


def make_send_fn(name):
    return make_ses_send_fn() if name == "ses" else make_ghl_send_fn()


def make_gmail_search_fn(service):
    """Return search(query) -> [{'sender','body'}] over the connected mailbox."""
    def _plain(payload):
        if payload.get("mimeType", "").startswith("text/"):
            data = payload.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data).decode("utf-8", "replace")
        for p in payload.get("parts", []) or []:
            t = _plain(p)
            if t:
                return t
        return ""
    def search(query):
        q = query  # caller passes the ship-to name; harvest widens as needed
        listing = service.users().messages().list(
            userId="me", q=q, maxResults=10).execute()
        out = []
        for m in listing.get("messages", []):
            full = service.users().messages().get(
                userId="me", id=m["id"], format="full").execute()
            headers = {h["name"].lower(): h["value"]
                       for h in full.get("payload", {}).get("headers", [])}
            out.append({"sender": headers.get("from", ""),
                        "body": _plain(full.get("payload", {}))})
        return out
    return search


def make_harvest_fn(gmail_search):
    from dashboard.order_harvest import harvest_buyer
    return lambda name: harvest_buyer(gmail_search, name)


def make_persist_contact():
    """Upsert the harvested buyer into GHL; onboard ONLY genuine new storefront
    buyers (source 'neworder' AND newly created). Returns {contact_id, onboarded}."""
    from app import ghl_upsert_contact, ghl_add_to_pipeline, ghl_enroll_workflow
    def persist(identity, ship_to_name):
        tag = ("source:gk-purchase" if identity.get("source") == "neworder"
               else "source:phone-email-order")
        # The app's own welcome (GHL December cut, item 3) is decided first, from the
        # app's hub, so a GHL outage cannot lose it. One decision covers both GHL paths:
        # the trigger tag held back and the direct enrolment skipped (review round 2).
        app_welcome = {"owned": False}
        if identity.get("source") == "neworder":
            from dashboard import sequence_triggers as _st
            app_welcome = _st.start_welcome_for_buyer_now(identity["email"])
        owned = bool(app_welcome.get("owned"))
        cid, created, err = ghl_upsert_contact(
            identity["email"], first_name=identity.get("first") or "",
            last_name=identity.get("last") or "", phone=identity.get("phone") or "",
            source_tag=tag, extra_tags=["tracking-harvest"],
            hold_back_welcome=owned)
        onboarded = False
        if owned:
            # The pipeline card is kept, as ghl_onboard_contact keeps it (review round 1).
            if not err and cid and created:
                _opp, e_pipe = ghl_add_to_pipeline(cid, ship_to_name, identity["email"])
                if e_pipe:
                    print(f"[tracking-harvest] pipeline add failed: {e_pipe}", flush=True)
            return {"contact_id": cid,
                    "onboarded": app_welcome.get("welcome") == "enrolled"}
        if not err and cid and identity.get("source") == "neworder" and created:
            _opp, e_pipe = ghl_add_to_pipeline(cid, ship_to_name, identity["email"])
            _wf, e_wf = ghl_enroll_workflow(cid)
            onboarded = not e_wf          # workflow enroll is what actually onboards
            if e_pipe or e_wf:
                print(f"[tracking-harvest] onboarding partial for {identity['email']}: "
                      f"pipeline_err={e_pipe} workflow_err={e_wf}", flush=True)
        return {"contact_id": cid, "onboarded": onboarded}
    return persist


# ── Core decision logic (pure of Gmail/GHL; unit-tested) ─────────────────────

def handle_confirmation(html, msg_id, cx, find_contact, draft_fn,
                        harvest_fn=None, persist_contact=None, send_fn=None,
                        auto_send=False, dry_run=True, link_orders=False,
                        address_resolve=None):
    """Process one confirmation email's HTML. Returns a list of per-shipment
    result dicts. In dry-run, no drafts/sends/GHL writes/DB writes happen.

    When auto_send is on (and a send_fn is supplied), a recipient resolved at an
    AUTO_SEND_CONFIDENCES tier is emailed outright (status 'sent') instead of
    drafted. Fuzzy ('medium') and unresolved ('low'/none) recipients always draft,
    so an uncertain match is never auto-mailed."""
    parsed = parse_cns_confirmation(html)
    results = []
    fresh = []
    for s in parsed["shipments"]:
        if shipment_exists(cx, s["tracking"]):
            result = {"tracking": s["tracking"],
                      "recipient": s["recipient_name"],
                      "action": "skipped (already processed)"}
            # Backfill order links for confirmations processed before this feature
            # shipped. This never creates another draft or customer email.
            if link_orders and not dry_run:
                row = shipment_by_tracking(cx, s["tracking"])
                try:
                    shipment_id = row["id"] if hasattr(row, "keys") else row[0]
                    resolved = (row["resolved_email"] if hasattr(row, "keys")
                                else row[5])
                    linked = link_shipment_to_orders(
                        cx, shipment_id, s, resolved_email=(resolved or ""))
                    result["order_link"] = linked
                except Exception as exc:
                    result["order_link"] = {"status": "error", "order_ids": [],
                                            "reason": str(exc)}
            results.append(result)
            continue
        fresh.append(s)

    # Glen, 2026-10-14: "Please consolidate tracking number emails when going to the same
    # address the same day." He chose "same checkout": the boxes of one confirmation that
    # go to one address and one person become ONE email listing every number, sent as
    # soon as now. Fukushima's 6 boxes on 2026-10-14 had made 6 drafts. The recipient is
    # resolved once per name at an address, and the groups are formed after resolution so
    # two names that resolve to one email still get one email.
    resolved_for = {}
    groups = {}
    for s in fresh:
        rkey = (_addr_key(s), _norm(s["recipient_name"]))
        if rkey not in resolved_for:
            resolved_for[rkey] = _resolve(s, find_contact, address_resolve, harvest_fn)
        r = resolved_for[rkey]
        # The confidence is in the key: a box resolved with less certainty never rides
        # along on another box's auto-send (review round 2).
        gkey = (rkey[0], r["conf"],
                ("to", r["to"].strip().lower()) if r["to"] else ("name", rkey[1]))
        groups.setdefault(gkey, {"r": r, "shipments": []})["shipments"].append(s)

    for g in groups.values():
        results.extend(_notify_group(g["r"], g["shipments"], parsed, msg_id, cx, draft_fn,
                                     persist_contact, send_fn, auto_send, dry_run,
                                     link_orders))
    return results


def _norm(value):
    return " ".join(str(value or "").lower().split())


def _addr_key(s):
    """One address however the label spells it. Falls back to the printed address block
    when the label has no street or ZIP, so two unparsed labels never merge by accident."""
    from dashboard import tracking_recipient as _trc
    z, sk = _trc.zip5(s.get("zip")), _trc.street_key(s.get("street"))
    if z and sk:
        return ("addr", z, sk)
    return ("block", _norm(s.get("address_block")), _norm(s.get("recipient_name")))


def _resolve(s, find_contact, address_resolve, harvest_fn):
    """Who this box goes to: {to, conf, ghl_contact_id, review_reason, harvested,
    path, addr_failed}.

    `path` says how far the drop-ship hold may trust the answer: 'dropship' (a
    drop-ship order at the address), 'own' (a board order whose own name agrees with
    the label), or 'other' (anything else, including every name-only fallback)."""
    try:
        match = find_contact(s["recipient_name"])
    except Exception as exc:
        match = {"email": None, "confidence": "lookup-failed",
                 "reason": f"name lookup failed: {type(exc).__name__}"}
    conf = match["confidence"] if match else "none"
    to = match["email"] if (match and conf in NAME_CONFIDENCES) else None
    ghl_contact_id = (match or {}).get("contact_id")
    name_source = (match or {}).get("source") or "the name match"

    # The SHIP-TO ADDRESS comes first (Glen, 2026-09-22): a board order at the
    # address, else a FileMaker client there whose name agrees. See
    # dashboard/tracking_recipient.py. A name-only match (People hub, then E4L) then
    # counts only when it names the same email; FileMaker against the name match with
    # different emails is a conflict of equal standing and goes to review. The board
    # outranks the name match.
    review_reason = ""
    addr = None
    addr_failed = False
    to_client = False
    prac_name = ""
    path = "other"
    if address_resolve is not None:
        try:
            addr = address_resolve(s)
        except Exception as exc:
            addr = None
            addr_failed = True
            review_reason = f"address lookup failed: {type(exc).__name__}"
    ghl_email = (to or "").strip().lower() or None
    if addr and addr.get("email"):
        a_email = addr["email"]
        if addr.get("source") == "fmp" and ghl_email and ghl_email != a_email:
            to, conf = None, "conflict"
            review_reason = f"FileMaker has {a_email}, {name_source} has {ghl_email}"
        elif addr.get("source") == "fmp" and conf in NAME_UNRESOLVED:
            # FileMaker has the standing of a name match, not of a board order, and its
            # name test is loose. It does not settle a name that several people carry,
            # or one a source could not read (review round 2).
            to, conf = None, "conflict"
            review_reason = (f"FileMaker has {a_email}; "
                             f"{(match or {}).get('reason') or 'name not settled'}")
        else:
            to, conf = a_email, f"address-{addr.get('source')}"
            if addr.get("dropship"):
                path = "dropship"
                to_client = bool(addr.get("to_client"))
                prac_name = "" if to_client else (addr.get("prac_name") or "")
            elif addr.get("source") == "board" and addr.get("name_agrees"):
                path = "own"
            if ghl_email != a_email:
                ghl_contact_id = None      # that GHL contact is someone else
    elif addr and addr.get("conflict"):
        to, conf = None, "conflict"
        review_reason = addr.get("reason") or "several people at the address"
    elif conf in NAME_UNRESOLVED:
        # Several people carry this name with different emails, or a name source could
        # not be read, and the address settled nothing. Never guessed: no harvest, which
        # is name-only and would pick one of them.
        to, conf = None, "conflict"
        review_reason = review_reason or (match or {}).get("reason") or "name not settled"

    # No confident match of any kind: try a precision-safe harvest from order
    # emails. Never after a conflict: harvest is name-only and would pick a side.
    harvested = None
    if to is None and conf != "conflict" and harvest_fn is not None:
        try:
            harvested = harvest_fn(s["recipient_name"])
        except Exception as exc:
            # One failing search must not stop every other box in the checkout; this one
            # goes to review with the reason (review round 2).
            harvested = None
            review_reason = review_reason or f"order-email search failed: {type(exc).__name__}"
        if harvested and harvested.get("email"):
            to = harvested["email"]
            conf = "harvested"
    return {"to": to, "conf": conf, "ghl_contact_id": ghl_contact_id,
            "review_reason": review_reason, "harvested": harvested,
            "path": path, "addr_failed": addr_failed, "to_client": to_client,
            "prac_name": prac_name}


def _dropship_hold(r, shipments, cx):
    """(held, reason) for one email about to go out.

    Glen, 2026-10-21: "Give them the option, with fallback being no emails." A
    drop-ship client gets mail from us only when the practitioner's switch is on.
    When the watcher cannot prove a parcel is not a held client's, it drafts: a wrong
    send is the failure that matters, and an extra draft is cheap. The holds are read
    here, right before the send, so a switch turned off mid-run holds the next email."""
    from dashboard import tracking_recipient as _trc
    to = (r.get("to") or "").strip().lower()
    if not to:
        return False, ""
    holds = _trc.dropship_holds(cx)
    if holds is None:
        return True, "Held: the drop-ship list could not be read."
    if r.get("addr_failed"):
        return True, f"Held: {r.get('review_reason') or 'address lookup failed'}."
    path = r.get("path") or "other"
    if path == "dropship" and not r.get("to_client"):
        # A drop-ship going to its practitioner, unless that practitioner is herself
        # another practitioner's held client at this very address.
        hit = [h for s in shipments for h in _trc.holds_at_address(holds, s)
               if h["client"] and h["client"] == to]
    elif path == "own":
        # The board order is this person's own purchase, not a drop-ship, and the label
        # names its buyer by the strict match. Glen's rule covers drop-ship orders, not
        # a person's own purchases, so a former drop-ship client's own order still
        # sends, even to a held email.
        hit = []
    else:
        # Every name-only fallback, a board order that does not name the label, and a
        # drop-ship going to its client: a second practitioner's hold still applies.
        hit = [h for s in shipments for h in _trc.holds_touching(holds, s, to)]
    if not hit:
        return False, ""
    orders = ", ".join(sorted({f"#{h['order_id']}" for h in hit}))
    return True, f"Held: drop-ship client, switch off (order {orders})."


def _notify_group(r, shipments, parsed, msg_id, cx, draft_fn, persist_contact, send_fn,
                  auto_send, dry_run, link_orders):
    """One email (sent or drafted) for every box in the group; one shipments row each."""
    to, conf = r["to"], r["conf"]
    ghl_contact_id, harvested = r["ghl_contact_id"], r["harvested"]
    review_reason = r["review_reason"]
    first = shipments[0]
    numbers = [s["tracking"] for s in shipments]

    # A held parcel is drafted, never sent, with no recipient at all: one click in
    # Gmail must not mail the client, nor tell a practitioner about a stranger. The
    # draft and the shipments row carry the reason. No GHL contact is made either.
    guarded, hold_reason = _dropship_hold(r, shipments, cx)
    if guarded:
        to = None
        conf, ghl_contact_id, harvested = "dropship-held", None, None
        review_reason = hold_reason

    # Auto-send only high-confidence recipients; everything else drafts.
    send_eligible = (auto_send and to is not None and not guarded
                     and conf in AUTO_SEND_CONFIDENCES)
    status = ("sent" if send_eligible else
              "drafted" if to else "needs_review")
    # A drop-ship going to its practitioner greets the practitioner and names the
    # client. Glen, 2026-11-02: the practitioner "has the email contact".
    to_prac = (not guarded and r.get("path") == "dropship" and not r.get("to_client"))
    email = build_tracking_email(numbers if len(numbers) > 1 else numbers[0],
                                 (r.get("prac_name") or None) if to_prac
                                 else first["recipient_name"],
                                 resolved_email=to,
                                 hold_note=hold_reason if guarded else None,
                                 for_client=first["recipient_name"] if to_prac else None)

    draft_id = None
    onboarded = False
    notification_error = None
    channel = getattr(send_fn, "channel", "ghl") if send_fn is not None else None
    # Boxes whose shipments row was written before an SES send: tracking -> row id.
    claimed = {}
    claim_errors = {}

    def _draft(addr):
        return draft_fn(to=addr, subject=email["subject"], html=email["html"],
                        text=email["text"])

    if dry_run:
        verb = "would send" if send_eligible else "would draft"
        action = f"{verb} (harvested)" if conf == "harvested" else verb
    else:
        if harvested and conf == "harvested" and persist_contact is not None:
            # This writes the harvested buyer to GHL. After GHL is cancelled it fails,
            # and that must not stop the tracking email (review round 3).
            try:
                pc = persist_contact(harvested, first["recipient_name"]) or {}
            except Exception as exc:
                print(f"[cns-tracking] contact save failed: {type(exc).__name__}", flush=True)
                pc = {}
            ghl_contact_id = pc.get("contact_id") or ghl_contact_id
            onboarded = bool(pc.get("onboarded"))
        if send_eligible and send_fn is not None and channel == "ses":
            status, action, draft_id, notification_error = _send_via_ses(
                cx, send_fn, to, email, shipments, parsed, msg_id, conf, ghl_contact_id,
                _draft, claimed, claim_errors)
        elif send_eligible and send_fn is not None:
            try:
                draft_id = send_fn(to=to, subject=email["subject"],
                                   html=email["html"], text=email["text"])
                action = "sent via GHL"
            except Exception as exc:
                # Never substitute a different outbound channel. Keep a Gmail
                # draft for review and audit the GHL failure for operations.
                notification_error = f"{type(exc).__name__}: {exc}"
                draft_id = _draft(to)
                status = "send_failed"
                action = "drafted (GHL send failed)"
        else:
            status = "drafted" if to else "needs_review"  # never sent
            draft_id = _draft(to)
            action = "drafted"
    if len(numbers) > 1:
        action += f" (one email for {len(numbers)} boxes)"
    sent_channel = (channel or "ghl") if status == "sent" else None

    results = []
    for s in shipments:
        order_link = None
        record_error = None
        if not dry_run:
            if status == "skipped":
                shipment_id = None
            elif s["tracking"] in claimed:
                # Written before the SES send and updated after it.
                shipment_id = claimed[s["tracking"]]
                record_error = claim_errors.get(s["tracking"])
            else:
                # One box's failed write must not leave the boxes after it unrecorded:
                # the next run would mail those again (review round 1). Each box is
                # written alone.
                try:
                    shipment_id = record_shipment(
                        cx, tracking_number=s["tracking"], order_uuid=parsed["order_uuid"],
                        recipient_name=s["recipient_name"],
                        address_block=s["address_block"],
                        resolved_email=to, match_confidence=conf,
                        ghl_contact_id=ghl_contact_id,
                        draft_id=draft_id, status=status, source_msg_id=msg_id,
                        scheduled_delivery_date=normalize_delivery_date(
                            s.get("delivery_date")),
                        notification_channel=sent_channel,
                        notification_sent_at=(_iso_now() if status == "sent" else None),
                        notification_error=notification_error,
                        hold_reason=(hold_reason if guarded else None))
                except Exception as exc:
                    shipment_id = None
                    record_error = f"{type(exc).__name__}: {exc}"
                    try:
                        cx.rollback()      # on Postgres a failed INSERT blocks the next one
                    except Exception:
                        pass
                if s["tracking"] in claim_errors:
                    record_error = claim_errors[s["tracking"]]

            if link_orders and shipment_id is not None:
                try:
                    order_link = link_shipment_to_orders(
                        cx, shipment_id, s, resolved_email=to or "")
                except Exception as exc:
                    # Tracking delivery is more important than the order-board join;
                    # preserve the shipment/email and surface the linking error.
                    order_link = {"status": "error", "order_ids": [],
                                  "reason": str(exc)}

        results.append({"tracking": s["tracking"], "recipient": s["recipient_name"],
                        "to": to or "(blank — needs review)", "confidence": conf,
                        "status": status, "action": action, "draft_id": draft_id,
                        "onboarded": onboarded, "boxes_in_email": len(numbers),
                        "scheduled_delivery_date": normalize_delivery_date(
                            s.get("delivery_date")),
                        "notification_channel": sent_channel,
                        "notification_error": notification_error,
                        "review_reason": review_reason,
                        "record_error": record_error,
                        "order_link": order_link if not dry_run else None})
    return results


def _suppression_reason(cx, to):
    """The app's full suppression answer for one address: bounces, complaints,
    opt-outs (GHL DND imports included) and the hub's consent:unsubscribed tag.
    suppression_reasons raises on a database error, where suppression_reason would
    read it as "not blocked", so an unreadable list stops the send."""
    from dashboard import email_suppression as _es
    key = _es.normalize(to)
    return _es.suppression_reasons(cx, [key]).get(key)


def _send_via_ses(cx, send_fn, to, email, shipments, parsed, msg_id, conf,
                  ghl_contact_id, draft, claimed, claim_errors):
    """One tracking email through SES. Returns (status, action, draft_id, error).

    1. The full suppression check. A blocked or unreadable address is not sent; the
       email is drafted with no recipient, so one click in Gmail cannot send it.
    2. Record first. Every box's shipments row is written as 'sending' and committed
       before SES is called. A re-run skips a recorded tracking number, so a crash
       after the send can never mail the person twice. If any box cannot be recorded,
       nothing is sent.
    3. The send. 'unknown' (SES may have taken it) counts as sent and is never
       drafted or retried. None (SES surely sent nothing) drafts with the recipient,
       as a GHL failure does. There is no fallback to another channel.
    4. The rows are updated to the outcome. If that write fails they stay 'sending',
       which a re-run also skips."""
    try:
        reason = _suppression_reason(cx, to)
    except Exception as exc:
        try:
            cx.rollback()
        except Exception:
            pass
        return ("send_failed", "drafted (suppression check failed)", draft(None),
                f"suppression check failed: {type(exc).__name__}")
    if reason:
        return ("suppressed", "drafted without recipient (suppressed)", draft(None),
                f"suppressed: {reason}")

    claim_failed = None
    already = False
    for s in shipments:
        try:
            sid = record_shipment(
                cx, tracking_number=s["tracking"], order_uuid=parsed["order_uuid"],
                recipient_name=s["recipient_name"], address_block=s["address_block"],
                resolved_email=to, match_confidence=conf, ghl_contact_id=ghl_contact_id,
                draft_id=None, status="sending", source_msg_id=msg_id,
                scheduled_delivery_date=normalize_delivery_date(s.get("delivery_date")),
                notification_channel="ses", notification_sent_at=None,
                notification_error=None, hold_reason=None)
        except Exception as exc:
            sid = None
            claim_failed = f"{type(exc).__name__}: {exc}"
            try:
                cx.rollback()
            except Exception:
                pass
        if sid is None:
            # Another run recorded this box first (or the write failed, which on
            # Postgres can be that same race). That run may have sent the email.
            already = claim_failed is None
            claim_failed = claim_failed or "tracking number already recorded by another run"
            break
        claimed[s["tracking"]] = sid

    want_draft = None        # None: no draft. Otherwise the To: for the draft ("" = blank).
    mid = None
    if claim_failed:
        # Never an addressed draft: the other run may have mailed the person, and one
        # click on an addressed draft would mail them again (review round 2).
        status, error = "send_failed", f"not sent: {claim_failed}"
        if already and not claimed:
            # The other run owns this checkout: write nothing, draft nothing.
            status, action, want_draft = "skipped", "skipped (another run recorded it)", None
        else:
            action, want_draft = "drafted without recipient (not recorded, so not sent)", ""
    else:
        try:
            outcome, mid = send_fn(cx, to=to, subject=email["subject"],
                                   html=email["html"], text=email["text"])
        except Exception as exc:
            # deliver never raises by contract. If it does, the message may be out.
            outcome, mid = "unknown", None
            print(f"[cns-tracking] SES send raised: {type(exc).__name__}", flush=True)
        if outcome == "ses":
            status, action, error = "sent", "sent via SES", None
        elif outcome == "unknown":
            status, action, mid = "sent", "sent via SES (outcome unknown)", None
            error = "SES outcome unknown: it may have been delivered; never resend"
        elif outcome == "suppressed":
            status, action, mid = "suppressed", "drafted without recipient (suppressed)", None
            error, want_draft = "suppressed: SES transactional block", ""
        else:
            status, action, mid = "send_failed", "drafted (SES sent nothing)", None
            error, want_draft = "SES sent nothing (switched off, refused or unreachable)", to

    try:
        cx.rollback()   # deliver's reads may leave a Postgres transaction aborted
    except Exception:
        pass

    def _settle(draft_id, err):
        for tn in list(claimed):
            try:
                cx.execute(
                    "UPDATE shipments SET status = ?, draft_id = ?, notification_channel = ?, "
                    "notification_sent_at = ?, notification_error = ? "
                    "WHERE tracking_number = ? AND status = 'sending'",
                    (status, draft_id, "ses" if status == "sent" else None,
                     _iso_now() if status == "sent" else None, err, tn))
                cx.commit()
            except Exception as exc:
                claim_errors[tn] = (f"outcome not recorded, row left 'sending': "
                                    f"{type(exc).__name__}")
                try:
                    cx.rollback()
                except Exception:
                    pass

    # The outcome is written before any draft, so a draft that fails cannot leave a row
    # 'sending' with neither an email nor a draft behind it (review round 2).
    _settle(mid, error)
    draft_id = mid
    if want_draft is not None:
        try:
            draft_id = draft(want_draft or None)
        except Exception as exc:
            error = f"{error}; draft failed: {type(exc).__name__}"
            draft_id = None
        if draft_id is not None or error:
            for tn in list(claimed):
                try:
                    cx.execute("UPDATE shipments SET draft_id = ?, notification_error = ? "
                               "WHERE tracking_number = ?", (draft_id, error, tn))
                    cx.commit()
                except Exception:
                    try:
                        cx.rollback()
                    except Exception:
                        pass
    return status, action, draft_id, error


# ── Runner (shared by the CLI and the Render cron endpoint) ──────────────────

def run_watch(*, live=False, auto_send=False, days=14, max_messages=25,
              db_file=None, service=None, log=None):
    """Scan Click-N-Ship confirmations and notify recipients. Returns a summary dict.

    The CLI passes nothing for `service` and builds one from the token file. The
    web endpoint passes a service built from the durable oauth_tokens store, so the
    cron never needs a token file of its own. `log` receives one line per shipment;
    the CLI passes `print`, the endpoint passes None to stay quiet.
    """
    dry_run = not live
    if log is None:
        def log(_msg):
            return None

    # GHL is no longer read for the recipient (cancelled 12 Dec 2026). The name step
    # reads the People hub, then E4L, on the run's own connection (built below).
    from dashboard import tracking_name_lookup as _tnl

    # The transport for auto-sends. A bad value sends nothing: every email drafts.
    try:
        transport_name = transport()
    except ValueError as exc:
        transport_name = None
        log(f"{exc}; nothing will be sent, every email drafts")
    # GHL_OFF with the GHL transport: GHL was the only auto-send path, so every email is
    # drafted for review instead. TRACKING_EMAIL_TRANSPORT=ses is the route that sends.
    from dashboard.ghl import ghl_off as _ghl_off
    ghl_off_skip = transport_name == "ghl" and _ghl_off()
    if ghl_off_skip:
        transport_name = None
        log("ghl-off: GoHighLevel is switched off; nothing will be sent, every email drafts")

    svc = service or gmail_service()
    draft_fn = make_draft_fn(svc) if not dry_run else (lambda **k: None)
    send_fn = (make_send_fn(transport_name)
               if (not dry_run and auto_send and transport_name) else None)
    harvest_fn = make_harvest_fn(make_gmail_search_fn(svc))
    persist_contact = None if dry_run else make_persist_contact()

    # Which mailbox this actually read. Without it a wrong-account token looks
    # identical to a genuinely empty inbox: both report zero confirmations.
    try:
        mailbox = svc.users().getProfile(userId="me").execute().get("emailAddress")
    except Exception:  # noqa: BLE001 - identification only, never fail the run
        mailbox = None

    q = f"{GMAIL_QUERY} newer_than:{days}d"
    listing = svc.users().messages().list(
        userId="me", q=q, maxResults=max_messages).execute()
    msg_ids = [m["id"] for m in listing.get("messages", [])]

    from dashboard import db
    db_file = db_file or _db_path()
    mode = "DRY-RUN" if dry_run else ("LIVE+AUTO-SEND" if auto_send else "LIVE")
    log(f"{mode} | {len(msg_ids)} confirmation "
        f"email(s) in last {days}d | db={db_file}\n")

    totals = {}
    shipments = 0
    lookup_stats = {}
    with db.connect(db_file) as cx:
        init_tracking_schema(cx)
        for mid in msg_ids:
            msg = svc.users().messages().get(
                userId="me", id=mid, format="full").execute()
            html = _extract_html(msg.get("payload", {}))
            from dashboard import tracking_recipient as _trc
            for r in handle_confirmation(html, mid, cx,
                                         lambda name, _cx=cx: _tnl.find_by_name(
                                             _cx, name, stats=lookup_stats),
                                         draft_fn, harvest_fn=harvest_fn,
                                         persist_contact=persist_contact,
                                         send_fn=send_fn, auto_send=auto_send,
                                         dry_run=dry_run, link_orders=True,
                                         address_resolve=lambda s, _cx=cx:
                                             _trc.resolve_by_address(_cx, s)):
                shipments += 1
                totals[r["action"]] = totals.get(r["action"], 0) + 1
                log(f"  [{r.get('confidence','-'):>6}] {r['recipient']:<22} "
                    f"{r['tracking']}  -> {r.get('to','')}  ({r['action']})")
                link = r.get("order_link")
                if link:
                    log(f"           order-link: {link['status']} "
                        f"{link.get('order_ids') or ''} — {link.get('reason','')}")

    e4l_absent = lookup_stats.get("e4l_absent", 0)
    if e4l_absent:
        # Once per run, a count only. Printed so the cron's container log has it.
        print(f"[cns-tracking] e4l.db absent on this host: E4L skipped for "
              f"{e4l_absent} name lookup(s)", flush=True)
    return {"mode": mode, "dry_run": dry_run, "auto_send": bool(auto_send),
            "e4l_absent_lookups": e4l_absent,
            "days": days, "mailbox": mailbox, "emails": len(msg_ids),
            "shipments": shipments, "actions": totals, "db": db_file,
            "transport": transport_name or ("ghl-off" if ghl_off_skip else "invalid")}


# ── Entry point ──────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true",
                    help="actually create Gmail drafts + record (default: dry-run)")
    ap.add_argument("--auto-send", action="store_true",
                    help="email high-confidence + harvested recipients through GHL, or "
                         "SES when TRACKING_EMAIL_TRANSPORT=ses; fuzzy/unresolved and "
                         "failed sends stay drafts")
    ap.add_argument("--days", type=int, default=14,
                    help="how many days back to scan (default 14)")
    ap.add_argument("--max", type=int, default=25, help="max emails to scan")
    ap.add_argument("--db", default=None, help="override chat_log.db path")
    args = ap.parse_args()

    summary = run_watch(live=args.live, auto_send=args.auto_send, days=args.days,
                        max_messages=args.max, db_file=args.db, log=print)

    totals = summary["actions"]
    print("\nSummary:", ", ".join(f"{k}: {v}" for k, v in totals.items() if v))
    if summary["dry_run"]:
        print("Dry-run only — no drafts created, nothing recorded. "
              "Re-run with --live when the matches look right.")


if __name__ == "__main__":
    main()
