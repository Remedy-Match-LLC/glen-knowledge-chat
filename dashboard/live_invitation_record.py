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


# Any campaign the sender writes: lowercase letters, digits and hyphens, ending in the
# Wednesday it is for. ASCII digits only, matched whole, so no trailing newline slips by.
_CAMPAIGN = re.compile(r"[a-z0-9][a-z0-9-]*-([0-9]{4}-[0-9]{2}-[0-9]{2})")
CAMPAIGN_ID_MAX = 80


def campaign_date(campaign_id):
    """The ISO date a campaign id ends in. ValueError unless the id is strictly valid."""
    text = campaign_id if isinstance(campaign_id, str) else ""
    m = _CAMPAIGN.fullmatch(text)
    if not m or len(text) > CAMPAIGN_ID_MAX:
        raise ValueError("campaign_id must be lowercase letters, digits and hyphens, "
                         f"at most {CAMPAIGN_ID_MAX} characters, ending in YYYY-MM-DD")
    try:
        date.fromisoformat(m.group(1))
    except ValueError:
        raise ValueError("campaign_id must end in a valid date") from None
    return m.group(1)


def begin_snapshot(cx):
    """Open one read-only snapshot, so several reads see the same moment.

    db.connect gives a plain sqlite3 connection, or on Postgres a pooled psycopg
    connection, not autocommit, whose setup was committed and whose first statement
    opens a READ COMMITTED transaction. SET TRANSACTION as that first statement makes
    it REPEATABLE READ, READ ONLY. On SQLite an explicit BEGIN holds one read
    snapshot until the context manager's commit. Call it before any other statement."""
    from dashboard import db
    if db.backend_of(cx) == "postgres":
        cx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    else:
        cx.execute("BEGIN")


def campaign_record(cx, campaign_id, *, rows=False):
    """summary_for_campaign() plus `claims` and `recorded`, for ?campaign_id and all=1.

    A day claim is evidence too: the sender claims a person before it mails them. So
    `recorded` is true when a run, a recipient row or a claim exists."""
    out = summary_for_campaign(cx, campaign_id, rows=rows)
    out["claims"] = int(cx.execute(
        "SELECT COUNT(*) FROM weekly_live_invitation_day_claims WHERE campaign_id=?",
        (campaign_id,)).fetchone()[0])
    out["recorded"] = bool(out["run"] or out["recipients"] or out["claims"])
    return out


def campaigns_on(cx, target):
    """Every campaign_id with a run, a recipient row or a day claim for this date.

    Runs and claims carry target_date; recipient rows carry only the id, whose suffix is
    the date. A database error raises, so the caller never reads "none" from a failure."""
    campaign_date("x-" + str(target or ""))      # the same date check, ValueError if bad
    found = set()
    for sql, arg in (
            ("SELECT DISTINCT campaign_id FROM weekly_live_invitation_runs "
             "WHERE target_date=?", target),
            ("SELECT DISTINCT campaign_id FROM weekly_live_invitation_recipients "
             "WHERE campaign_id LIKE ?", "%-" + target),
            ("SELECT DISTINCT campaign_id FROM weekly_live_invitation_day_claims "
             "WHERE target_date=?", target)):
        for (cid,) in cx.execute(sql, (arg,)).fetchall():
            if cid:
                found.add(str(cid))
    return sorted(found)


def summary(cx, target, *, rows=False):
    """Counts for one Wednesday's community campaign; per-person rows only when asked.

    `rows` carries addresses, for check_invitation_delivery.py's git-ignored file. The
    counts never do."""
    return summary_for_campaign(cx, campaign_id_for(target), rows=rows)


def summary_for_campaign(cx, campaign_id, *, rows=False):
    """summary() for any campaign id. The caller validates the id."""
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
