#!/usr/bin/env python3
"""Move ONE occurrence of the recurring free MasterClass Zoom series. DRY RUN BY DEFAULT.

Glen, cards 1603 and 1607, 2026-12-28: this week's free Wellness Whispering
MasterClass moves from Wednesday 30 Dec 14:00 HST to Tuesday 29 Dec, 14:00 to
16:00 HST (120 minutes). There is no Group Coaching session on 30 Dec.

Why an occurrence move and not a new meeting: the portal's private join links
(`/api/portal/<token>/calendar/register`) and the weekly invitation's
`_event_gate` both need the event linked to the recurring "free-masterclass"
series (live_event_series) with a Zoom occurrence id. A one-off meeting, which
is what `/api/console/masterclass` creates, has neither.

    python3 scripts/move_masterclass_occurrence.py --from 2026-12-30 --to 2026-12-29 \\
        --start 14:00 --duration 120 --event-id 20            # dry run
    ... --apply                                               # Zoom first, then the DB

--apply order: PATCH the occurrence in Zoom, re-read the meeting and find the
occurrence at the new time (its id is READ BACK, never assumed), then write the
masterclass_events row, its calendar_events mirror and the Group Coaching hide
in one transaction. It refuses, and writes nothing, if the read-back does not
show the move. It is idempotent: once everything is in place it prints
"already done" and exits 0. If Zoom moved but the DB write never landed, a
rerun skips the PATCH and finishes the DB step.

Prints no client data: registrations are counted, join links fingerprinted.

--probe is a separate scratch test that touches NO app table. It creates a new
recurring meeting "TEST probe, delete me" with the free-masterclass series'
settings, registers --probe-email, moves the first occurrence by one day with
the same PATCH, re-reads the occurrence id and the registrant's join link,
prints both before and after, and deletes the meeting.

Exit codes: 0 done, dry run, or nothing to do. 2 refused, nothing changed by
this run. 3 moved (this run or before), but the join links the portal stores
(live_event_series_registrations for free-masterclass, masterclass_registrations
for the event) differ from Zoom's registrants, or Zoom would not list them.
"""
import argparse
import hashlib
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

HST = ZoneInfo("Pacific/Honolulu")
SERIES_SLUG = "free-masterclass"
PROBE_TOPIC = "TEST probe, delete me"


class Refused(RuntimeError):
    """The state is not one this script knows how to move safely."""


# ── small helpers ───────────────────────────────────────────────────────────

def _one(cx, sql, params=()):
    cur = cx.execute(sql, params)
    row = cur.fetchone()
    if row is None:
        return None
    if hasattr(row, "keys"):
        return {k: row[k] for k in row.keys()}
    return dict(zip((c[0] for c in cur.description), row))


def _all(cx, sql, params=()):
    cur = cx.execute(sql, params)
    rows = cur.fetchall()
    out = []
    for row in rows:
        if hasattr(row, "keys"):
            out.append({k: row[k] for k in row.keys()})
        else:
            out.append(dict(zip((c[0] for c in cur.description), row)))
    return out


def _table_exists(cx, table):
    from dashboard import db
    return db.column_exists(cx, table, "id")


def _fingerprint(url):
    return hashlib.sha256((url or "").encode()).hexdigest()[:12]


def _naive(dt):
    return dt.replace(tzinfo=None).isoformat(timespec="seconds")


def _utc_z(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _occurrences(meeting):
    """Live occurrences as (local HST start, occurrence dict), deleted ones dropped."""
    out = []
    for occ in meeting.get("occurrences") or []:
        if (occ.get("status") or "").lower() == "deleted" or not occ.get("start_time"):
            continue
        try:
            start = datetime.fromisoformat(occ["start_time"].replace("Z", "+00:00"))
        except ValueError:
            continue
        out.append((start.astimezone(HST).replace(second=0, microsecond=0), occ))
    return out


def _occurrence_at(meeting, when):
    for start, occ in _occurrences(meeting):
        if start == when:
            return occ
    return None


# ── reading the current state ───────────────────────────────────────────────

def read_state(cx, zoom, token, *, event_id, from_date, to_date, start, duration,
               from_start=None, group_start=time(15, 0)):
    """Everything the dry run prints and --apply needs. Pure read."""
    from_start = from_start or start
    old_at = datetime.combine(from_date, from_start, tzinfo=HST)
    new_at = datetime.combine(to_date, start, tzinfo=HST)
    new_end = new_at + timedelta(minutes=duration)

    series = _one(cx, "SELECT series_key,zoom_meeting_id,registration_required,recurring "
                      "FROM live_event_series WHERE series_key=?", (SERIES_SLUG,))
    if not series or not series.get("zoom_meeting_id"):
        raise Refused(f"{SERIES_SLUG} series row missing")
    if not series.get("registration_required") or not series.get("recurring"):
        raise Refused(f"{SERIES_SLUG} series is not registration-required and recurring")
    meeting_id = str(series["zoom_meeting_id"]).strip()

    event = _one(cx, "SELECT id,topic,start_ts,duration_min,zoom_meeting_id,"
                     "zoom_occurrence_id,registration_required "
                     "FROM masterclass_events WHERE id=?", (event_id,))
    if not event:
        raise Refused(f"masterclass_events {event_id} not found")
    if "wellness whispering" not in (event.get("topic") or "").lower():
        raise Refused(f"masterclass_events {event_id} is not the Wellness Whispering MasterClass")
    if str(event.get("zoom_meeting_id") or "").strip() != meeting_id:
        raise Refused(f"masterclass_events {event_id} is not linked to the {SERIES_SLUG} series")
    if not event.get("registration_required"):
        raise Refused(f"masterclass_events {event_id} is not registration-required")

    meeting = zoom.get_meeting(token, meeting_id)
    occ_old = _occurrence_at(meeting, old_at)
    occ_new = _occurrence_at(meeting, new_at)

    cal = _one(cx, 'SELECT id,start,"end",status,zoom_occurrence_id FROM calendar_events '
                   "WHERE google_event_id=?", (f"masterclass-{event_id}",))
    # Exactly ONE row: the group-coaching series occurrence at this exact start.
    # A hidden one counts, so a rerun after the hide still finds it.
    gc_series = _one(cx, "SELECT zoom_meeting_id FROM live_event_series WHERE series_key=?",
                     ("group-coaching",))
    gc_meeting = str((gc_series or {}).get("zoom_meeting_id") or "").strip()
    if not gc_meeting:
        raise Refused("group-coaching series row missing")
    gc_start = _naive(datetime.combine(from_date, group_start, tzinfo=HST))
    gc_rows = _all(cx, 'SELECT id,summary,start,status FROM calendar_events '
                       "WHERE lower(summary) LIKE '%group coaching%' AND start=? "
                       "AND zoom_meeting_id=? AND status IN ('visible','hidden') "
                       "ORDER BY id", (gc_start, gc_meeting))
    if len(gc_rows) != 1:
        raise Refused(f"{len(gc_rows)} group-coaching series rows at {gc_start}, need exactly 1")
    groups = [g for g in gc_rows if g["status"] == "visible"]

    regs = {"masterclass_registrations": None, "portal_event_registrations": None,
            "series_registrations": None}
    if _table_exists(cx, "masterclass_registrations"):
        rows = _all(cx, "SELECT zoom_registrant_id,zoom_join_url,zoom_occurrence_id "
                        "FROM masterclass_registrations WHERE event_id=?", (event_id,))
        regs["masterclass_registrations"] = {
            "rows": len(rows),
            "with_registrant_id": sum(1 for r in rows if r.get("zoom_registrant_id")),
            "with_join_url": sum(1 for r in rows if r.get("zoom_join_url")),
            "occurrence_ids": sorted({str(r.get("zoom_occurrence_id") or "") for r in rows}),
        }
    if _table_exists(cx, "portal_event_registrations"):
        row = _one(cx, "SELECT COUNT(*) AS n FROM portal_event_registrations "
                       "WHERE event_key=?", (f"masterclass-{event_id}",))
        regs["portal_event_registrations"] = int(row["n"]) if row else 0
    if _table_exists(cx, "live_event_series_registrations"):
        row = _one(cx, "SELECT COUNT(*) AS n FROM live_event_series_registrations "
                       "WHERE series_key=?", (SERIES_SLUG,))
        regs["series_registrations"] = int(row["n"]) if row else 0

    # Zoom-side state.
    if occ_old and not occ_new:
        zoom_state = "pending"
        old_id = str(occ_old.get("occurrence_id") or "")
        row_id = str(event.get("zoom_occurrence_id") or "")
        if row_id and row_id != old_id:
            raise Refused("the event row's occurrence id does not match Zoom's "
                          f"occurrence at {old_at:%a %d %b %H:%M}")
    elif occ_new and not occ_old:
        if int(occ_new.get("duration") or 0) != int(duration):
            raise Refused(f"Zoom has an occurrence at {new_at:%a %d %b %H:%M} but it is "
                          f"{occ_new.get('duration')} min, not {duration}")
        zoom_state = "moved"
    elif occ_new and occ_old:
        raise Refused("Zoom has occurrences at BOTH the old and the new time")
    else:
        raise Refused(f"Zoom has no occurrence at {old_at:%a %d %b %H:%M} or "
                      f"{new_at:%a %d %b %H:%M} HST")

    new_occ_id = str(occ_new.get("occurrence_id") or "") if occ_new else ""
    db_done = (zoom_state == "moved"
               and event.get("start_ts") == _naive(new_at)
               and int(event.get("duration_min") or 0) == int(duration)
               and str(event.get("zoom_occurrence_id") or "") == new_occ_id
               and not groups
               and (cal is None or (cal.get("start") == _naive(new_at)
                                    and cal.get("end") == _naive(new_end))))
    if zoom_state == "moved" and not db_done:
        if event.get("start_ts") not in (_naive(old_at), _naive(new_at)):
            raise Refused(f"event row start {event.get('start_ts')} is neither the old "
                          "nor the new time")
    if zoom_state == "pending" and event.get("start_ts") != _naive(old_at):
        raise Refused(f"event row start {event.get('start_ts')} is not {_naive(old_at)}")

    return {"meeting_id": meeting_id, "meeting": meeting, "event": event,
            "old_at": old_at, "new_at": new_at, "new_end": new_end,
            "duration": int(duration), "occ_old": occ_old, "occ_new": occ_new,
            "zoom_state": zoom_state, "db_done": db_done, "calendar_row": cal,
            "group_rows": groups, "group_row": gc_rows[0], "registrations": regs}


def stored_links(cx, event_id):
    """The join links the portal SERVES: [(source, registrant id, email, link)].

    These are the baseline, never a Zoom listing taken this run. A rerun after
    a partial apply reads Zoom after the move, so a Zoom-to-Zoom comparison
    would see no change even when every link rotated.
    """
    out = []
    if _table_exists(cx, "live_event_series_registrations"):
        for r in _all(cx, "SELECT zoom_registrant_id,email,zoom_join_url "
                          "FROM live_event_series_registrations WHERE series_key=?",
                      (SERIES_SLUG,)):
            if r.get("zoom_join_url"):
                out.append(("series", str(r.get("zoom_registrant_id") or ""),
                            (r.get("email") or "").strip().lower(), r["zoom_join_url"]))
    if _table_exists(cx, "masterclass_registrations"):
        for r in _all(cx, "SELECT zoom_registrant_id,email,zoom_join_url "
                          "FROM masterclass_registrations WHERE event_id=?", (event_id,)):
            if r.get("zoom_join_url"):
                out.append(("event", str(r.get("zoom_registrant_id") or ""),
                            (r.get("email") or "").strip().lower(), r["zoom_join_url"]))
    return out


def compare_links(cx, zoom, token, meeting_id, occurrence_id, event_id, out=print):
    """Stored links against Zoom's current registrants. True if all match.

    Matched by registrant id, then by email. Prints counts and fingerprints only.
    """
    stored = stored_links(cx, event_id)
    try:
        listed = zoom.list_registrants(token, meeting_id, occurrence_id=occurrence_id)
    except Exception:
        out(f"join links NOT compared: Zoom would not list registrants. "
            f"{len(stored)} stored links unchecked.")
        return False
    by_id = {str(r.get("id") or r.get("registrant_id") or ""): r for r in listed}
    by_email = {(r.get("email") or "").strip().lower(): r for r in listed}
    counts = {"series": [0, 0, 0], "event": [0, 0, 0]}   # same, changed, missing
    for source, rid, email, link in stored:
        z = (by_id.get(rid) if rid else None) or by_email.get(email)
        if z is None:
            counts[source][2] += 1
            out(f"  {source} link {_fingerprint(link)}: registrant not in Zoom")
        elif (z.get("join_url") or "") == link:
            counts[source][0] += 1
        else:
            counts[source][1] += 1
            out(f"  {source} link {_fingerprint(link)} -> Zoom {_fingerprint(z.get('join_url'))}")
    for source, label in (("series", f"{SERIES_SLUG} series"), ("event", f"event {event_id}")):
        same, changed, missing = counts[source]
        out(f"stored {label} join links vs Zoom: {same} unchanged, {changed} changed, "
            f"{missing} not found in Zoom")
    return all(c[1] == 0 and c[2] == 0 for c in counts.values())


def describe(state, out=print):
    e, regs = state["event"], state["registrations"]
    occ = state["occ_old"] or state["occ_new"] or {}
    out(f"Zoom series {SERIES_SLUG}: meeting ...{state['meeting_id'][-4:]}")
    out(f"  current occurrence: id {occ.get('occurrence_id')} at "
        f"{(state['old_at'] if state['occ_old'] else state['new_at']):%a %Y-%m-%d %H:%M} HST, "
        f"{occ.get('duration')} min, status {occ.get('status') or 'n/a'}")
    out(f"  Zoom state: {state['zoom_state']}"
        + ("" if state["zoom_state"] == "pending" else " (occurrence already at the new time)"))
    after_occ = (str(state["occ_new"].get("occurrence_id")) if state["occ_new"]
                 else "<read back from Zoom after the PATCH>")
    out(f"masterclass_events {e['id']}:")
    out(f"  before: start_ts {e['start_ts']}, duration_min {e['duration_min']}, "
        f"zoom_occurrence_id {e['zoom_occurrence_id']}")
    out(f"  after:  start_ts {_naive(state['new_at'])}, duration_min {state['duration']}, "
        f"zoom_occurrence_id {after_occ}")
    cal = state["calendar_row"]
    if cal:
        out(f"calendar_events {cal['id']} (masterclass-{e['id']}):")
        out(f"  before: start {cal['start']}, end {cal['end']}, status {cal['status']}")
        out(f"  after:  start {_naive(state['new_at'])}, end {_naive(state['new_end'])}")
    else:
        out(f"calendar_events masterclass-{e['id']}: none (nothing to update)")
    if state["group_rows"]:
        for g in state["group_rows"]:
            out(f"Group Coaching to hide: calendar_events {g['id']} at {g['start']} "
                f"(status {g['status']} -> hidden)")
    else:
        g = state["group_row"]
        out(f"Group Coaching calendar_events {g['id']} at {g['start']}: already hidden")
    mr = regs["masterclass_registrations"]
    if mr is None:
        out(f"registrations on event {e['id']}: table missing")
    else:
        out(f"registrations on event {e['id']}: {mr['rows']} rows, "
            f"{mr['with_registrant_id']} with a Zoom registrant id, "
            f"{mr['with_join_url']} with a join link, "
            f"occurrence ids on them: {mr['occurrence_ids']}")
    def _n(v):
        return "table missing" if v is None else v
    out(f"portal_event_registrations masterclass-{e['id']}: {_n(regs['portal_event_registrations'])}")
    out(f"{SERIES_SLUG} series registrations: {_n(regs['series_registrations'])}")


# ── applying ────────────────────────────────────────────────────────────────

def write_db(cx, state, new_occ_id):
    """One transaction: the event row, its calendar mirror, the Group Coaching hide."""
    e = state["event"]
    try:
        cx.execute("UPDATE masterclass_events SET start_ts=?, duration_min=?, "
                   "zoom_occurrence_id=? WHERE id=?",
                   (_naive(state["new_at"]), state["duration"], new_occ_id, e["id"]))
        cal = state["calendar_row"]
        if cal:
            if cal.get("zoom_occurrence_id"):
                cx.execute('UPDATE calendar_events SET start=?, "end"=?, '
                           "zoom_occurrence_id=? WHERE id=?",
                           (_naive(state["new_at"]), _naive(state["new_end"]),
                            new_occ_id, cal["id"]))
            else:
                cx.execute('UPDATE calendar_events SET start=?, "end"=? WHERE id=?',
                           (_naive(state["new_at"]), _naive(state["new_end"]), cal["id"]))
        # The same single-row hide as PATCH /api/calendar/<id> (action "hide").
        # NOT the /suppress route: that hides every Wednesday 15:00 Group Coaching.
        for g in state["group_rows"]:
            cx.execute("UPDATE calendar_events SET status='hidden' WHERE id=?", (g["id"],))
        cx.commit()
    except Exception:
        cx.rollback()
        raise


def run(cx, zoom, token, args, out=print):
    from_date = date.fromisoformat(args.from_date)
    to_date = date.fromisoformat(args.to_date)
    start = time.fromisoformat(args.start)
    from_start = time.fromisoformat(args.from_start) if args.from_start else None
    kw = dict(event_id=args.event_id, from_date=from_date, to_date=to_date,
              start=start, duration=args.duration, from_start=from_start,
              group_start=time.fromisoformat(args.group_start))
    try:
        state = read_state(cx, zoom, token, **kw)
    except Refused as exc:
        out(f"REFUSED: {exc}. Nothing changed.")
        return 2
    describe(state, out)

    if state["db_done"]:
        out("already done: Zoom and the database both show the move. Nothing to move.")
        ok = compare_links(cx, zoom, token, state["meeting_id"],
                           state["occ_new"].get("occurrence_id"), state["event"]["id"], out)
        return 0 if ok else 3

    if not args.apply:
        occ_now = state["occ_old"] or state["occ_new"]
        compare_links(cx, zoom, token, state["meeting_id"],
                      occ_now.get("occurrence_id"), state["event"]["id"], out)
        out("[dry run] nothing changed. Re-run with --apply to move it.")
        return 0

    if state["zoom_state"] == "pending":
        status = zoom.update_occurrence(
            token, state["meeting_id"], state["occ_old"]["occurrence_id"],
            _utc_z(state["new_at"]), state["duration"])
        out(f"Zoom PATCH occurrence {state['occ_old']['occurrence_id']}: HTTP {status}")
    else:
        out("Zoom already moved: skipping the PATCH, finishing the database step.")

    # Read back. A 204 is not proof.
    meeting = zoom.get_meeting(token, state["meeting_id"])
    occ_new = _occurrence_at(meeting, state["new_at"])
    occ_left = _occurrence_at(meeting, state["old_at"])
    if (not occ_new or occ_left
            or int(occ_new.get("duration") or 0) != state["duration"]
            or not occ_new.get("occurrence_id")):
        out("READ-BACK FAILED: Zoom does not show one occurrence at "
            f"{state['new_at']:%a %Y-%m-%d %H:%M} HST for {state['duration']} min "
            "with the old one gone. The database was NOT changed. Check Zoom before rerunning.")
        return 2
    new_occ_id = str(occ_new["occurrence_id"])
    out(f"read back: occurrence {new_occ_id} at {state['new_at']:%a %Y-%m-%d %H:%M} HST, "
        f"{occ_new.get('duration')} min"
        + (" (same id as before)" if state["occ_old"] and
           str(state["occ_old"].get("occurrence_id")) == new_occ_id else ""))

    write_db(cx, state, new_occ_id)
    row = _one(cx, "SELECT start_ts,duration_min,zoom_occurrence_id FROM masterclass_events "
                   "WHERE id=?", (state["event"]["id"],))
    if (row["start_ts"] != _naive(state["new_at"])
            or int(row["duration_min"]) != state["duration"]
            or str(row["zoom_occurrence_id"]) != new_occ_id):
        out("DATABASE READ-BACK FAILED: the event row does not show the move.")
        return 2
    out(f"database: event {state['event']['id']} moved, "
        f"{len(state['group_rows'])} Group Coaching row(s) hidden.")

    ok = compare_links(cx, zoom, token, state["meeting_id"], new_occ_id,
                       state["event"]["id"], out)
    if not ok:
        out("JOIN LINKS DIFFER from what the portal serves. Investigate before class.")
    return 0 if ok else 3


# ── probe ───────────────────────────────────────────────────────────────────

def probe(zoom, token, *, host, email, start_at, out=print):
    """Scratch test on a throwaway meeting. Touches no app table. Always deletes it."""
    recurrence = {"type": 2, "repeat_interval": 1,
                  "weekly_days": str((start_at.isoweekday() % 7) + 1), "end_times": 3}
    # The same settings the bootstrap gives the free-masterclass series.
    meeting = zoom.create_meeting(
        token, host=host, topic=PROBE_TOPIC,
        start_iso=start_at.replace(tzinfo=None).isoformat(timespec="seconds"),
        duration_min=60, waiting_room=False, registration_required=True,
        recurrence=recurrence)
    meeting_id = meeting.get("meeting_id")
    if not meeting_id:
        out("probe: Zoom created no meeting id. Nothing to delete.")
        return 2
    out(f"probe meeting ...{str(meeting_id)[-4:]} created, topic {PROBE_TOPIC!r}")
    code = 0
    try:
        reg = zoom.add_meeting_registrant(token, meeting_id=meeting_id, email=email,
                                          first_name="Probe", last_name="Test")
        before_url = reg.get("join_url") or ""
        registrant_id = reg.get("registrant_id") or ""
        m1 = zoom.get_meeting(token, meeting_id)
        occs = sorted(_occurrences(m1), key=lambda p: p[0])
        if not occs:
            out("probe: the new meeting has no occurrences.")
            return 2
        first_at, first = occs[0]
        moved_at = first_at + timedelta(days=1)
        out(f"before: occurrence {first.get('occurrence_id')} at "
            f"{first_at:%a %Y-%m-%d %H:%M} HST, join link {_fingerprint(before_url)}")
        status = zoom.update_occurrence(token, meeting_id, first.get("occurrence_id"),
                                        _utc_z(moved_at), 60)
        out(f"PATCH occurrence: HTTP {status}")
        m2 = zoom.get_meeting(token, meeting_id)
        moved = _occurrence_at(m2, moved_at)
        still = _occurrence_at(m2, first_at)
        regs = zoom.list_registrants(token, meeting_id)
        mine = [r for r in regs if str(r.get("id") or "") == registrant_id
                or (r.get("email") or "").lower() == email.lower()]
        after_url = (mine[0].get("join_url") or "") if mine else ""
        on_moved = []
        if moved:
            on_moved = zoom.list_registrants(token, meeting_id,
                                             occurrence_id=moved.get("occurrence_id"))
        out(f"after:  occurrence {moved.get('occurrence_id') if moved else 'NONE'} at "
            f"{moved_at:%a %Y-%m-%d %H:%M} HST"
            + ("; old time STILL present" if still else "")
            + f", join link {_fingerprint(after_url) if mine else 'registrant NOT FOUND'}")
        out("occurrence id: " + ("unchanged" if moved and str(moved.get("occurrence_id"))
                                 == str(first.get("occurrence_id")) else "CHANGED or missing"))
        out("join link: " + ("unchanged" if mine and after_url == before_url
                             else "CHANGED or missing"))
        out(f"registrant listed on the moved occurrence: "
            f"{'yes' if any((r.get('email') or '').lower() == email.lower() for r in on_moved) else 'no'}")
        out(f"Now check the {email} inbox for any Zoom email about the time change.")
        if not moved or still or not mine:
            code = 3
    finally:
        try:
            zoom.delete_meeting(token, meeting_id)
            out(f"probe meeting ...{str(meeting_id)[-4:]} deleted")
        except Exception as exc:  # noqa: BLE001
            out(f"probe meeting ...{str(meeting_id)[-4:]} NOT deleted ({exc}). Delete it by hand.")
            code = 2
    return code


def _next_probe_start(now):
    """10:00 HST on the first Thursday at least a week out: clear of the live classes."""
    d = (now + timedelta(days=7)).date()
    d += timedelta(days=(3 - d.weekday()) % 7)
    return datetime.combine(d, time(10, 0), tzinfo=HST)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--from", dest="from_date", default="2026-12-30")
    ap.add_argument("--to", dest="to_date", default="2026-12-29")
    ap.add_argument("--start", default="14:00", help="new start, HST")
    ap.add_argument("--from-start", default="", help="old start, HST (default: --start)")
    ap.add_argument("--duration", type=int, default=120)
    ap.add_argument("--group-start", default="15:00",
                    help="start of the one Group Coaching row to hide, HST, on --from")
    ap.add_argument("--event-id", type=int, default=20)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True)
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--probe", action="store_true",
                      help="scratch test on a throwaway meeting; touches no app table")
    ap.add_argument("--probe-email", default="")
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    os.environ["NO_BACKGROUND_SCHEDULER"] = "1"
    from dashboard import zoom
    token = zoom.get_token(os.environ["ZOOM_ACCOUNT_ID"], os.environ["ZOOM_CLIENT_ID"],
                           os.environ["ZOOM_CLIENT_SECRET"])
    if args.probe:
        # No app import: importing app runs its seeds and migrations against LOG_DB, and
        # the probe must touch no app table, wherever it is run from.
        if "@" not in (args.probe_email or ""):
            print("--probe needs --probe-email")
            return 2
        return probe(zoom, token, host=os.environ.get("GLEN_ZOOM_USER", "me"),
                     email=args.probe_email, start_at=_next_probe_start(datetime.now(HST)))
    import app as appmod
    from dashboard import db
    with db.connect(appmod.LOG_DB) as cx:
        return run(cx, zoom, token, args)


if __name__ == "__main__":
    sys.exit(main())
