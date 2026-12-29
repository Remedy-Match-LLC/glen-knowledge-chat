"""Zoom Server-to-Server OAuth + meeting registration helpers. Stdlib-only."""
import json, base64, re, urllib.error, urllib.request, urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

_TOKEN_CACHE = {}  # client_id -> (token, expiry_epoch)


def get_token(account_id, client_id, client_secret, *, _now=None):
    import time
    now = _now if _now is not None else time.time()
    cached = _TOKEN_CACHE.get(client_id)
    if cached and cached[1] > now:
        return cached[0]
    url = "https://zoom.us/oauth/token?" + urllib.parse.urlencode(
        {"grant_type": "account_credentials", "account_id": account_id})
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    req = urllib.request.Request(url, data=b"", method="POST",
                                 headers={"Authorization": f"Basic {basic}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    tok = d["access_token"]
    _TOKEN_CACHE[client_id] = (tok, now + int(d.get("expires_in", 3600)) - 300)
    return tok


def create_meeting(token, *, host, topic, start_iso, duration_min,
                   timezone="Pacific/Honolulu", waiting_room=True,
                   registration_required=False, opener=None, recurrence=None):
    opener = opener or urllib.request.urlopen
    settings = {"waiting_room": waiting_room, "join_before_host": False}
    if registration_required:
        # approval_type=0 means registration is required and automatically approved.
        # Each approved registrant receives an individual join_url from Zoom.
        settings["approval_type"] = 0
        if recurrence:
            # Register once for the series and use the same private join URL for
            # every occurrence.  Weekly event rows still retain occurrence IDs
            # for participant-report reconciliation.
            settings["registration_type"] = 1
    body = {"topic": topic, "type": 8 if recurrence else 2, "start_time": start_iso,
            "duration": int(duration_min), "timezone": timezone,
            "settings": settings}
    if recurrence:
        body["recurrence"] = recurrence
    req = urllib.request.Request(
        f"https://api.zoom.us/v2/users/{host}/meetings",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with opener(req, timeout=30) as r:
        d = json.load(r)
    return {"join_url": d.get("join_url"), "meeting_id": str(d.get("id") or ""),
            "start_url": d.get("start_url"),
            "registration_url": d.get("registration_url"),
            "type": d.get("type"), "occurrences": d.get("occurrences") or []}


def get_meeting(token, meeting_id, *, opener=None):
    """Return the meeting metadata needed to recover weekly occurrences."""
    opener = opener or urllib.request.urlopen
    encoded_id = urllib.parse.quote(str(meeting_id or "").strip(), safe="")
    req = urllib.request.Request(
        f"https://api.zoom.us/v2/meetings/{encoded_id}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    with opener(req, timeout=30) as r:
        d = json.load(r)
    return {"meeting_id": str(d.get("id") or meeting_id or ""),
            "topic": d.get("topic") or "", "host_email": d.get("host_email") or "",
            "registration_url": d.get("registration_url") or "",
            "type": d.get("type"), "occurrences": d.get("occurrences") or [],
            "settings": d.get("settings") or {}}


def _zoom_http_error(exc, action):
    detail = ""
    try:
        detail = (json.loads(exc.read().decode() or "{}") or {}).get("message") or ""
    except Exception:
        detail = ""
    return RuntimeError("Zoom refused %s (HTTP %s)%s" % (
        action, exc.code, (": " + detail) if detail else ""))


def update_occurrence(token, meeting_id, occurrence_id, start_iso, duration_min,
                      *, timezone="Pacific/Honolulu", opener=None):
    """Move ONE occurrence of a recurring meeting. Returns the HTTP status.

    Zoom answers 204 with no body. A 204 is not proof the occurrence moved:
    Zoom's developer forum has reports of a 204 that changed nothing, so the
    caller must re-read the meeting with get_meeting and look for it.
    `start_iso` is sent as given; an ISO string ending in Z is UTC.
    """
    opener = opener or urllib.request.urlopen
    meeting_id = str(meeting_id or "").strip()
    occurrence_id = str(occurrence_id or "").strip()
    if not meeting_id or not occurrence_id:
        raise ValueError("meeting_id and occurrence_id are required")
    body = {"start_time": start_iso, "duration": int(duration_min),
            "timezone": timezone}
    url = (f"https://api.zoom.us/v2/meetings/{urllib.parse.quote(meeting_id, safe='')}"
           "?" + urllib.parse.urlencode({"occurrence_id": occurrence_id}))
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="PATCH",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with opener(req, timeout=30) as r:
            return int(getattr(r, "status", 0) or getattr(r, "code", 0) or 204)
    except urllib.error.HTTPError as exc:
        raise _zoom_http_error(exc, "the occurrence update") from exc


def list_registrants(token, meeting_id, *, occurrence_id="", opener=None):
    """Every approved registrant of a meeting (or one occurrence), all pages."""
    opener = opener or urllib.request.urlopen
    encoded_id = urllib.parse.quote(str(meeting_id or "").strip(), safe="")
    out, page = [], ""
    while True:
        query = {"page_size": 300}
        if occurrence_id:
            query["occurrence_id"] = str(occurrence_id)
        if page:
            query["next_page_token"] = page
        req = urllib.request.Request(
            f"https://api.zoom.us/v2/meetings/{encoded_id}/registrants?"
            + urllib.parse.urlencode(query),
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
        with opener(req, timeout=30) as r:
            d = json.load(r)
        out.extend(d.get("registrants") or [])
        page = d.get("next_page_token") or ""
        if not page:
            return out


def delete_meeting(token, meeting_id, *, opener=None):
    """Delete a whole meeting. Returns the HTTP status (Zoom answers 204)."""
    opener = opener or urllib.request.urlopen
    encoded_id = urllib.parse.quote(str(meeting_id or "").strip(), safe="")
    req = urllib.request.Request(
        f"https://api.zoom.us/v2/meetings/{encoded_id}", method="DELETE",
        headers={"Authorization": f"Bearer {token}"})
    try:
        with opener(req, timeout=30) as r:
            return int(getattr(r, "status", 0) or getattr(r, "code", 0) or 204)
    except urllib.error.HTTPError as exc:
        raise _zoom_http_error(exc, "the meeting delete") from exc


def occurrence_id_for(meeting, target_start, *, timezone="Pacific/Honolulu"):
    """Pick the Zoom occurrence matching one concrete local start time."""
    target = target_start
    if target.tzinfo is None:
        target = target.replace(tzinfo=ZoneInfo(timezone))
    target = target.astimezone(ZoneInfo(timezone)).replace(second=0, microsecond=0)
    for occurrence in meeting.get("occurrences") or []:
        raw = occurrence.get("start_time") or ""
        if not raw:
            continue
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.astimezone(ZoneInfo(timezone)).replace(second=0, microsecond=0) == target:
            return str(occurrence.get("occurrence_id") or "")
    return ""


class RegistrantError(RuntimeError):
    """A Zoom add-registrant failure, carrying Zoom's OWN explanation.

    urllib raises a bare HTTPError whose body is never read, so the reason Zoom
    refused was thrown away and the logs showed only "HTTP Error 400: Bad
    Request". Keeping the message is what turns an opaque failure into one an
    operator can act on.
    """


class RegistrantRateLimited(RegistrantError):
    """Zoom's per-registrant daily cap: THREE add-registrant calls per email per
    day, resetting at GMT midnight. Distinct because the remedy is the opposite
    of the usual one -- retrying is exactly what must not be advised."""


def add_meeting_registrant(token, *, meeting_id, email, first_name,
                           last_name="", occurrence_id="", opener=None):
    """Register one attendee and return Zoom's private registrant join link."""
    opener = opener or urllib.request.urlopen
    meeting_id = str(meeting_id or "").strip()
    email = str(email or "").strip().lower()
    if not meeting_id or "@" not in email:
        raise ValueError("meeting_id and email are required")
    # Zoom refuses a registrant with no last name (HTTP 400 "The parameter is required:
    # last_name"), so a one-word name failed every Reserve click. A full stop stands in
    # here only, never in our own records (Glen, 2026-10-15). The first name is
    # stripped before its fallback, so spaces alone never reach Zoom as a blank.
    body = {"email": email,
            "first_name": ((first_name or "").strip()
                           or email.split("@", 1)[0].strip() or "Guest"),
            "last_name": (last_name or "").strip() or "."}
    if occurrence_id:
        body["occurrence_ids"] = str(occurrence_id)
    encoded_id = urllib.parse.quote(meeting_id, safe="")
    req = urllib.request.Request(
        f"https://api.zoom.us/v2/meetings/{encoded_id}/registrants",
        data=json.dumps(body).encode(), method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        with opener(req, timeout=30) as r:
            d = json.load(r)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = (json.loads(exc.read().decode() or "{}") or {}).get("message") or ""
        except Exception:
            detail = ""
        text = "Zoom refused the registration (HTTP %s)%s" % (
            exc.code, (": " + detail) if detail else "")
        if exc.code == 429 or "rate limit" in detail.lower():
            raise RegistrantRateLimited(text) from exc
        raise RegistrantError(text) from exc
    return {"registrant_id": str(d.get("registrant_id") or ""),
            "join_url": d.get("join_url") or "",
            "start_time": d.get("start_time") or "",
            "topic": d.get("topic") or ""}


def meeting_id_from_url(value):
    """Extract a numeric Zoom meeting id from common web join URLs."""
    raw = str(value or "").strip()
    match = re.search(r"(?:/j/|/wc/join/)(\d{9,11})(?:\D|$)", raw)
    return match.group(1) if match else ""
