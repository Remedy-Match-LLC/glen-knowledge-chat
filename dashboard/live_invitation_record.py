"""The weekly live invitation's own send record, read for the Mac-side checks.

`scripts/weekly_live_invitation.py` writes one row per person per campaign in
weekly_live_invitation_recipients, on both transports (GHL writes 'queued', SES writes
'sending' then 'sent'). `check_week_sent.py` and `check_invitation_delivery.py` used to
sample GoHighLevel, which is cancelled on 12 December 2026. They read this instead,
through GET /api/console/live-invitation.

Read only. A database error raises, so the route answers 500 and the gate reads
CANNOT TELL. An error read as "no record" would permit a second send.
"""
from __future__ import annotations

import re
from datetime import date

from dashboard import email_suppression as es

# The person holds the invitation, or a send was accepted.
REACHED = ("queued", "sent", "delivered", "opened", "clicked")
# The send may have gone out. Never re-sent, and counted as sent by the gate.
UNCERTAIN = ("sending", "unknown")

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def campaign_id_for(target):
    """'weekly-live-community-YYYY-MM-DD', the sender's own id. ValueError on a bad date."""
    text = str(target or "").strip()
    if not _DATE.match(text):
        raise ValueError("date must be YYYY-MM-DD")
    date.fromisoformat(text)
    return f"weekly-live-community-{text}"


def summary(cx, target, *, rows=False):
    """Counts for one Wednesday's campaign; per-person rows only when asked.

    `rows` carries addresses, for check_invitation_delivery.py's git-ignored file. The
    counts never do."""
    campaign_id = campaign_id_for(target)
    run = cx.execute(
        "SELECT status, started_at, updated_at, counts_json FROM weekly_live_invitation_runs "
        "WHERE campaign_id=?", (campaign_id,)).fetchone()
    found = cx.execute(
        "SELECT email, status FROM weekly_live_invitation_recipients WHERE campaign_id=?",
        (campaign_id,)).fetchall()
    by_status = {}
    for _, status in found:
        key = str(status or "") or "blank"
        by_status[key] = by_status.get(key, 0) + 1
    out = {
        "ok": True,
        "campaign_id": campaign_id,
        "run": None,
        "recipients": len(found),
        "by_status": by_status,
        "reached": sum(by_status.get(s, 0) for s in REACHED),
        "uncertain": sum(by_status.get(s, 0) for s in UNCERTAIN),
    }
    if run:
        counts = str(run[3] or "")
        out["run"] = {"status": run[0] or "", "started_at": str(run[1] or ""),
                      "updated_at": str(run[2] or ""),
                      "transport": "ses" if '"transport": "ses"' in counts else "ghl"}
    if rows:
        reasons = es.suppression_reasons(cx, [r[0] for r in found])
        out["rows"] = [{"email": es.normalize(r[0]), "status": str(r[1] or ""),
                        "suppression": reasons.get(es.normalize(r[0])) or ""}
                       for r in found]
    return out
