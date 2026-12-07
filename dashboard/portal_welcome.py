"""Portal welcome email — once-per-member send guard + content builder.

Step 3 (#342) guaranteed every member a `people` row so self-login works.
This module tells a new member, once, that their portal is ready.

Pure / stdlib-only so it is offline-testable. The actual network send and the
join-flow hooks live in app.py (which has the GHL/SMTP + suppression context).
"""

import html
import re
from datetime import datetime


def mark_welcome_sent(cx, email):
    """Once-per-email guard. Ensures the `portal_welcome_sent` table exists,
    then INSERT OR IGNOREs the lowercased email.

    Returns True iff a row was newly inserted (first time → caller should send),
    False if the email was already present (already sent → skip). Idempotent;
    case-insensitive.
    """
    em = (email or "").strip().lower()
    if not em:
        return False
    cx.execute(
        "CREATE TABLE IF NOT EXISTS portal_welcome_sent ("
        "  email TEXT PRIMARY KEY,"
        "  sent_at TEXT"
        ")"
    )
    cur = cx.execute(
        "INSERT OR IGNORE INTO portal_welcome_sent (email, sent_at) VALUES (?, ?)",
        (em, datetime.utcnow().isoformat() + "Z"),
    )
    return cur.rowcount > 0


def release_welcome_sent(cx, email):
    """Undo mark_welcome_sent after a send that did not go out, so a later try can send.
    Used only by the console Add client route, which sends in the request and knows."""
    em = (email or "").strip().lower()
    if em:
        cx.execute("DELETE FROM portal_welcome_sent WHERE email=?", (em,))


def _first_name(name):
    n = (name or "").strip()
    if not n:
        return ""
    first = n.split()[0]
    # Guard against an email-as-name slipping through (e.g. "this.elf@gmail.com").
    if "@" in first or "." in first:
        return ""
    # Tidy all-lowercase records ("glen" -> "Glen") without disturbing names that
    # carry intentional internal casing ("McDonald", "deShawn" stay as stored).
    if first.islower():
        first = first[:1].upper() + first[1:]
    return first


NOTE_MAX_CHARS = 1000


def clean_note(note):
    """A staff welcome note as it will be sent: stripped, at most NOTE_MAX_CHARS, with
    Windows line endings and runs of blank lines folded. Empty means no note."""
    n = (note or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    n = re.sub(r"\n{3,}", "\n\n", n)
    return n[:NOTE_MAX_CHARS].strip()


def welcome_email_content(name, login_url, note=None):
    """Pure builder → (subject, text_body, html_body). Glen's voice; greets by
    first name when known, falls back to "there". Points to login_url
    (self-serve /portal/login). No token, no secret.

    note: an optional personal paragraph typed by staff in the console's Add client
    form. It goes in exactly as typed, right after the greeting, HTML-escaped in the
    HTML part. No note leaves the email exactly as it was.
    """
    first = _first_name(name)
    greeting = f"Aloha {first}," if first else "Aloha,"
    subject = "Your Healing Oasis portal is ready"
    note = clean_note(note)
    note_text = f"{note}\n\n" if note else ""
    note_html = ("<p>" + html.escape(note).replace("\n", "<br>") + "</p>") if note else ""

    text_body = (
        f"{greeting}\n\n"
        f"{note_text}"
        "Your personal Healing Oasis portal is ready. It's your private home for "
        "everything we do together — your Biofield Analysis reports, your remedy "
        "schedule, easy reordering, and your Ambassador links if you choose to share.\n\n"
        "Sign in anytime with just your email — no password to remember:\n\n"
        f"{login_url}\n\n"
        "Enter your email there and we'll send you a secure one-time link.\n\n"
        "With aloha,\n"
        "Dr. Glen & Rae\n"
        "Remedy Match LLC\n"
    )

    html_body = (
        f"<p>{greeting}</p>"
        f"{note_html}"
        "<p>Your personal Healing Oasis portal is ready. It's your private home for "
        "everything we do together — your Biofield Analysis reports, your remedy "
        "schedule, easy reordering, and your Ambassador links if you choose to share.</p>"
        "<p>Sign in anytime with just your email — no password to remember:</p>"
        f"<p><a href=\"{login_url}\">Open your portal</a></p>"
        f"<p style=\"color:#666;font-size:12px;\">Or paste this URL into your browser: {login_url}<br>"
        "Enter your email there and we'll send you a secure one-time link.</p>"
        "<p>With aloha,<br><b>Dr. Glen &amp; Rae</b><br>Remedy Match LLC</p>"
    )
    return subject, text_body, html_body
