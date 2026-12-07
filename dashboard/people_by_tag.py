"""Who holds a tag in the People hub.

One reader for two callers, so they cannot drift:
  - scripts/weekly_live_invitation.py, whose SES path builds its audience from the hub;
  - GET /api/console/people/by-tag, which marketing's filter_audience.py reads in place
    of GoHighLevel's contact search (GoHighLevel is cancelled 12 Dec 2026).

A tag matches as a whole tag, case and surrounding spaces ignored. An address counts
once, normalised the way the sender normalises it (scripts/live_invitation_allowlist).
Nothing here applies suppression: the sender and marketing each do that themselves.
"""

from dashboard.email_suppression import _tags_of
from scripts.live_invitation_allowlist import normalize_email

MAX_TAG_LENGTH = 200


def tag_key(tag):
    """The form a tag is compared in. Anything not a string matches nothing."""
    return tag.strip().lower() if isinstance(tag, str) else ""


def valid_tag(tag):
    """A tag a caller may ask for: a non-blank string, at most 200 characters, with no
    control characters."""
    return (isinstance(tag, str) and 0 < len(tag) <= MAX_TAG_LENGTH
            and bool(tag.strip()) and all(ch.isprintable() for ch in tag))


def holds_tag(tags, tag):
    key = tag_key(tag)
    return bool(key) and any(tag_key(t) == key for t in tags or [])


def hub_people(cx):
    """{email: (first name, full name, tags)}, one entry per normalised address. Rows
    whose address is unusable are left out. When two rows normalise to one address
    (people.email is unique only as written), their tags are combined, so a tag on
    either row counts; the names come from the lower id. Database errors propagate:
    an empty dict means an empty table."""
    rows = cx.execute(
        "SELECT email, first_name, name, tags FROM people ORDER BY id").fetchall()
    out = {}
    for row in rows:
        email = normalize_email(row[0])
        if not email:
            continue
        tags = _tags_of(row[3])
        if email in out:
            first, name, held = out[email]
            out[email] = (first, name, held + tags)
        else:
            out[email] = ((row[1] or "").strip(), (row[2] or "").strip(), tags)
    return out


def emails_with_tag(hub, tag):
    """Sorted addresses in `hub` (from hub_people) holding `tag`."""
    return sorted(email for email, (_, _, tags) in hub.items() if holds_tag(tags, tag))
