"""Find a tracking email's recipient by NAME, from the app's own records.

This replaces the GoHighLevel name search, which goes when GHL is cancelled on 12 Dec
2026. people-08's check of 7 Dec 2026: a tracking draft said "No email on file" for a
client whose address the People hub had, because the watcher never read the hub or E4L.

Order:
  1. The People hub, through dashboard.customers.find_people, the console picker's
     reader over the live `people` table.
  2. E4L account holders, through dashboard.biofield_e4l.search_clients, the intake
     picker's reader over e4l.db.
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
from dashboard import tracking_recipient as _trc

# find_people orders by order count and stops at its limit. When it returns this many
# rows, a same-name person may lie beyond the cut, so the answer cannot be trusted.
_HUB_LIMIT = 500
_E4L_LIMIT = 500


def _words(name):
    return _trc._name_words(name or "")


def _search_key(label):
    """What the readers' LIKE search is given: the longest run of letters in the
    label's last word. A broad key on purpose: the exact-name filter runs after, and a
    narrow key would miss a second person spelled "Lena  Marsh" or "O Brien", and then
    one match would look unique. "O'BRIEN" -> "brien"."""
    import re
    last = _trc._ascii(label).split()[-1] if label.split() else ""
    runs = re.findall(r"[a-z]+", last)
    return max(runs, key=len) if runs else ""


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
    groups = _e4l.search_clients(_search_key(label), limit=_E4L_LIMIT)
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


def find_by_name(cx, label):
    """The recipient for a ship-to name, from the People hub, then E4L. Never raises."""
    label = (label or "").strip()
    label_words = _words(label)
    if len(label_words) < 2 or len(_search_key(label)) < 2:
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
        return _result(None, "lookup-failed", "E4L",
                       f"E4L could not be read: {type(exc).__name__}")
    return _decide(emails, truncated, "E4L", label)
