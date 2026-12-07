"""Find a tracking email's recipient by NAME, from the app's own records.

This replaces the GoHighLevel name search, which goes when GHL is cancelled on 12 Dec
2026. people-08's check of 7 Dec 2026: a tracking draft said "No email on file" for a
client whose address the People hub had, because the watcher never read the hub or E4L.

Order:
  1. The People hub, through dashboard.customers.find_people, the console picker's
     reader over the live `people` table.
  2. E4L account holders, through dashboard.biofield_e4l.search_clients, the intake
     picker's reader over e4l.db. When e4l.db is absent on this host (production has
     no copy until /api/console/e4l/db-sync runs) this step is skipped. When it is
     present but unreadable, the name goes to review.
The first source with an exact name match decides. A later source is never consulted
to break a tie in an earlier one.

A match is the label's whole name, normalised (case, accents, punctuation), against the
record's whole name or its first and last name. A one-word label matches nothing.

A name that two or more records carry with different emails is never guessed. It comes
back as a conflict with the count, and the watcher keeps the parcel for review.

Returns None (no match), or a dict:
  {"email", "confidence": "hub" | "e4l", "source", "reason"}
  {"email": None, "confidence": "conflict", "source", "reason"}
  {"email": None, "confidence": "lookup-failed", "source", "reason"}
`contact_id` is always None: there is no GHL contact any more.
"""
import os

from dashboard import tracking_recipient as _trc

# find_people orders by order count and stops at its limit. When it returns this many
# rows, a same-name person may lie beyond the cut, so the answer cannot be trusted.
_HUB_LIMIT = 2000
_E4L_LIMIT = 2000


def _words(name):
    return _trc._name_words(name or "")


# Letters a stored name may carry with an accent the label never has: USPS prints
# "MUNOZ" for "Muñoz". SQL LIKE does not fold accents, so these become "_".
_ACCENTABLE = set("aeioucn")


def _search_key(label):
    """The LIKE pattern given to the readers, read from the end of the label's last run
    of letters: accentable letters become "_", and letters are taken until two plain
    ones are in. "O'BRIEN" -> "br___", "MUNOZ" -> "m___z", "QUILL" -> "ll".

    Broad on purpose. _same_name treats "O'Brien", "OBrien" and "O Brien" as one name,
    and "Muñoz" as "Munoz", so the search must find every such spelling; a narrow key
    would find one and call it unique (review rounds 1 and 2). The exact-name filter
    runs after, and a result at the limit is read as "cannot tell", never as unique."""
    import re
    runs = re.findall(r"[a-z]+", _trc._ascii(label))
    if not runs:
        return ""
    out, plain = [], 0
    for ch in reversed(runs[-1]):
        if ch in _ACCENTABLE:
            out.append("_")
        else:
            out.append(ch)
            plain += 1
        if plain >= 2:
            break
    if plain == 0:
        # "Ono", "Coe", "III": every letter accentable, so the pattern would be all
        # wildcards. Search the word as printed instead (review round 3).
        return runs[-1]
    return "".join(reversed(out))


def _same_name(label_words, *names):
    """Whole names equal once case, accents, spaces and punctuation are gone, so
    "O'Brien", "OBrien" and "O Brien" are one name."""
    want = "".join(label_words)
    return any("".join(_words(n)) == want for n in names if (n or "").strip())


def _result(email, confidence, source, reason):
    return {"email": email, "confidence": confidence, "source": source,
            "reason": reason, "contact_id": None}


def _rollback(cx):
    try:
        cx.rollback()
    except Exception:
        pass


def _hub_matches(cx, label, label_words):
    """(emails, truncated) for People hub rows whose name is the label's name."""
    from dashboard import customers as _cu
    saved = getattr(cx, "row_factory", None)
    try:
        rows = _cu.find_people(cx, _search_key(label), limit=_HUB_LIMIT)
    finally:
        # find_people sets a sqlite3.Row factory on the connection it is lent. The
        # watcher's own reads on this connection must see what they saw before.
        try:
            cx.row_factory = saved
        except Exception:
            pass
    emails = set()
    for r in rows:
        if _same_name(label_words, r.get("name"),
                      f"{r.get('first_name') or ''} {r.get('last_name') or ''}"):
            em = (r.get("email") or "").strip().lower()
            if em and "@" in em:
                emails.add(em)
    return emails, len(rows) >= _HUB_LIMIT


def _e4l_matches(label, label_words):
    from dashboard import biofield_e4l as _e4l
    # search_clients answers [] for a missing or broken e4l.db, which would read as
    # "nobody has this name" and let the name-only harvest guess (review round 1).
    # Prove the database is there and readable first; this raises when it is not.
    path = _e4l._db_path()
    if not os.path.exists(path):
        # No copy on this host. Production has none until /api/console/e4l/db-sync
        # runs, so the step is skipped and the watcher falls through to orders,
        # FileMaker and the harvest, as before E4L was added.
        return None, False
    ecx = _e4l._connect_ro(path)
    if ecx is None:
        raise OSError("e4l.db exists but cannot be opened")
    try:
        # The same tables search_clients reads, which answers [] on any error.
        ecx.execute("SELECT c.name, c.email, (SELECT MAX(s.scan_date) FROM e4l_scans s "
                    "WHERE s.client_id = c.client_id) FROM e4l_clients c LIMIT 1").fetchall()
    finally:
        ecx.close()
    groups = _e4l.search_clients(_search_key(label), db_path=path, limit=_E4L_LIMIT)
    emails = set()
    for g in groups:
        if _same_name(label_words, g.get("name")):
            for e in g.get("emails") or []:
                em = (e.get("email") or "").strip().lower()
                if em and "@" in em:
                    emails.add(em)
    return emails, len(groups) >= _E4L_LIMIT


def _decide(emails, truncated, source, label):
    if truncated:
        return _result(None, "lookup-failed", source,
                       f"too many {source} records match {label!r} to be sure")
    if len(emails) == 1:
        return _result(next(iter(emails)), "hub" if source == "People hub" else "e4l",
                       source, f"one {source} record named {label!r}")
    if len(emails) > 1:
        return _result(None, "conflict", source,
                       f"{len(emails)} people in {source} are named {label!r}, "
                       f"with different emails")
    return None


def find_by_name(cx, label, stats=None):
    """The recipient for a ship-to name, from the People hub, then E4L. Never raises.

    stats, when given, counts lookups that skipped E4L because e4l.db is absent on this
    host (stats["e4l_absent"]), so the caller can log it once per run."""
    label = (label or "").strip()
    label_words = _words(label)
    if len(label_words) < 2 or not _search_key(label):
        return None
    try:
        emails, truncated = _hub_matches(cx, label, label_words)
    except Exception as exc:
        # On Postgres the failed read aborts the transaction the watcher writes on next.
        _rollback(cx)
        return _result(None, "lookup-failed", "People hub",
                       f"People hub could not be read: {type(exc).__name__}")
    found = _decide(emails, truncated, "People hub", label)
    if found:
        return found
    try:
        emails, truncated = _e4l_matches(label, label_words)
    except Exception as exc:
        # Present but unreadable or broken: never guessed past.
        return _result(None, "lookup-failed", "E4L",
                       f"E4L could not be read: {type(exc).__name__}")
    if emails is None:
        if stats is not None:
            stats["e4l_absent"] = stats.get("e4l_absent", 0) + 1
        return None
    return _decide(emails, truncated, "E4L", label)
