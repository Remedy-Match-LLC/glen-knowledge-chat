"""GHL pipeline — RemedyMatch sub-account contacts grouped by stage.

Uses GHL v1 API (rest.gohighlevel.com) which auths via the legacy location-level
API key (JWT). The v2 API at services.leadconnectorhq.com requires a Private
Integration Token and is not used here.
"""

import os
import requests
from datetime import datetime, timezone
from .cache import cached, last_success

GHL_API_KEY = os.environ.get("GHL_API_KEY", "")  # Legacy location-level JWT
BASE = "https://rest.gohighlevel.com/v1"


# GoHighLevel is cancelled on 12 Dec 2026. GHL_OFF=1 (or true / yes) stops every network
# call the app makes to GHL. Each low-level request function checks ghl_off() itself, so
# a new caller of those functions is covered without knowing the switch exists. Callers
# then take the path they already take when GHL is unconfigured or failing.
from ghl_off_switch import GHL_OFF_ENV, is_off_value  # the one shared rule

GHL_OFF_REASON = "ghl-off"


def ghl_off() -> bool:
    """True when GHL_OFF is set to 1, true or yes (any case, spaces trimmed). The rule
    lives in ghl_off_switch.py, shared with the jobs that run without this package.
    Read on every call."""
    return is_off_value(os.environ.get(GHL_OFF_ENV))


# Senders whose only path is GHL unless an env key routes them elsewhere (review round 1).
# Each entry is (name, env key).
_SEQUENCE_FLAGS = (
    ("Welcome email (app copy)", "SEQ_WELCOME_ENABLED"),
    ("Scan reminder (app copy)", "SEQ_SCAN_REMINDER_ENABLED"),
    ("Reorder reminder (app copy)", "SEQ_REORDER_REMINDER_ENABLED"),
)
_SES_TRANSPORTS = (
    ("Tracking emails", "TRACKING_EMAIL_TRANSPORT"),
    ("Supplement review notice", "SUPPLEMENT_REVIEW_EMAIL_TRANSPORT"),
    ("Weekly live invitation", "LIVE_INVITE_TRANSPORT"),
)
_GHL_ONLY = (
    # A GHL workflow with no app copy and no switch. It stops under GHL_OFF.
    ("C2 nurture (GHL workflow, no app copy)", None),
)


def ghl_off_readiness():
    """Every sender that would go silent under GHL_OFF with the current environment.

    Returns a list of {"name", "env", "needs"}: names and env keys only, never a value.
    `needs` is what the key must be set to for a non-GHL path, or None when there is
    none. A sequence flag counts as on only when it is exactly "1", the rule
    dashboard.sequence_triggers uses. Reads the environment and nothing else."""
    out = []
    for name, key in _SEQUENCE_FLAGS:
        if os.environ.get(key, "") != "1":
            out.append({"name": name, "env": key, "needs": "1"})
    for name, key in _SES_TRANSPORTS:
        if (os.environ.get(key) or "").strip().lower() != "ses":
            out.append({"name": name, "env": key, "needs": "ses"})
    for name, key in _GHL_ONLY:
        out.append({"name": name, "env": key, "needs": None})
    return out


def _get(url, **kwargs):
    """requests.get to GHL, refused under GHL_OFF before any connection is made."""
    if ghl_off():
        raise RuntimeError(f"{GHL_OFF_REASON}: GoHighLevel is switched off")
    return requests.get(url, **kwargs)


def _headers():
    return {"Authorization": f"Bearer {GHL_API_KEY}",
            "Accept": "application/json"}


def _norm_name(s):
    """Lowercase, collapse whitespace, drop punctuation for name comparison."""
    import re
    return re.sub(r"[^a-z0-9 ]", "", (s or "").lower()).strip()


def find_contact_by_name(name, timeout=15):
    """Resolve a 'Shipped To' name to a GHL contact email + confidence.

    Uses the v1 search endpoint (`/contacts/?query=`), which — unlike the
    `?email=` param — actually filters server-side. Returns:

        {"email", "contact_id", "name", "confidence"}  or  None

    confidence:
        "high"   — exactly one candidate AND its name matches exactly (has email)
        "medium" — exactly one candidate with an email (name not exact)
        "low"    — multiple candidates; best-effort first one with an email
    The watcher prefills To: for high/medium and leaves it blank (needs_review)
    for low/none, so a fuzzy match never silently mails the wrong person.
    """
    name = (name or "").strip()
    if not name:
        return None
    try:
        r = _get(f"{BASE}/contacts/", headers=_headers(),
                         params={"query": name, "limit": 20}, timeout=timeout)
        r.raise_for_status()
        contacts = r.json().get("contacts", []) or []
    except Exception:
        return None

    target = _norm_name(name)
    with_email = [c for c in contacts if c.get("email")]
    if not with_email:
        return None

    def full_name(c):
        return _norm_name(
            c.get("contactName")
            or " ".join(filter(None, [c.get("firstName"), c.get("lastName")]))
        )

    exact = [c for c in with_email if full_name(c) == target]
    if len(exact) == 1:
        c = exact[0]
        return {"email": c["email"], "contact_id": c.get("id"),
                "name": c.get("contactName"), "confidence": "high"}
    if len(with_email) == 1:
        c = with_email[0]
        return {"email": c["email"], "contact_id": c.get("id"),
                "name": c.get("contactName"), "confidence": "medium"}
    # Ambiguous — return best exact-or-first, flagged low for human review.
    c = exact[0] if exact else with_email[0]
    return {"email": c["email"], "contact_id": c.get("id"),
            "name": c.get("contactName"), "confidence": "low"}


@cached("ghl.pipelines")
def pipelines():
    r = _get(f"{BASE}/pipelines/", headers=_headers(), timeout=15)
    r.raise_for_status()
    pls = r.json().get("pipelines", [])
    return {"pipelines": [{"id": p["id"], "name": p["name"],
                           "stages": [{"id": s["id"], "name": s["name"]}
                                      for s in p.get("stages", [])]}
                          for p in pls],
            "last_success": last_success("ghl.pipelines")}


# Pipelines retired from the business — hidden from the dashboard card (and the
# total) even though they may still exist with contacts in GHL. Matched as a
# case-insensitive substring of the pipeline name.
#   "mctb" → both "MCTB Sales Pipeline" and "MCTB Onboarding Pipeline", a defunct
#   2024 funnel (no recent activity; only 2 real client contacts).
_HIDDEN_PIPELINES = ("email paramedic", "mctb")


def _is_hidden(name):
    n = (name or "").strip().lower()
    return any(h in n for h in _HIDDEN_PIPELINES)


@cached("ghl.opportunities")
def opportunities_by_stage():
    """Returns total opportunity count for each pipeline, sorted highest first.

    Glen has 10+ pipelines. Showing one pipeline's stage breakdown buries the
    overall picture. This returns a ranked list so the dashboard widget shows
    every active pipeline at a glance. Retired pipelines (_HIDDEN_PIPELINES) are
    excluded.
    """
    if ghl_off():
        return {"empty": True, "message": "GoHighLevel is switched off (ghl-off)"}
    pls = [p for p in pipelines()["pipelines"] if not _is_hidden(p["name"])]
    if not pls:
        return {"empty": True, "message": "No pipelines configured in GHL"}

    pipeline_counts = []
    for pipe in pls:
        try:
            r = _get(f"{BASE}/pipelines/{pipe['id']}/opportunities",
                             headers=_headers(),
                             params={"limit": 100},
                             timeout=15)
            r.raise_for_status()
            opps = r.json().get("opportunities", [])
            pipeline_counts.append({"name": pipe["name"], "count": len(opps)})
        except Exception:
            # If one pipeline fails, skip it rather than fail the whole widget
            pipeline_counts.append({"name": pipe["name"], "count": None})

    pipeline_counts.sort(key=lambda x: (x["count"] is None, -(x["count"] or 0)))
    total = sum(p["count"] for p in pipeline_counts if p["count"] is not None)

    return {"pipelines": pipeline_counts,
            "total": total,
            "pipeline_count": len(pipeline_counts),
            "last_success": last_success("ghl.opportunities"),
            "as_of": datetime.now(timezone.utc).isoformat()}
