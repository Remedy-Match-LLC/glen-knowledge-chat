"""Studio Black Friday 2026: a Studio app buyer claims Dr. Glen's three-door offer.

Design: marketing tab, ~/AI-Training/marketing/04 Copy/black-friday-2026/capture-design.md.
Glen approved the flow on 2026-11-12. On the same day he replaced the Studio order
number with the purchase date and plan, because Studio's Transactions table has no
order-number column. Rae matches each claim to a line in that table by date and plan.

The page asks for name, email, the date they bought the app (17 to 27 Nov 2026) and
the plan, plus one list opt-in tick box. One claim per email: a second submission
updates the date and plan and never resends the offer email.

The last day to buy a door is the claim's Hawaii date plus 14 days. Claims close after
Sunday 6 December 2026, Hawaii time.

The offer email is released: Glen typed "send it" for marketing's copy in the marketing
tab on 12 Nov 2026. Setting OFFER_SUBJECT or OFFER_TEXT back to None
holds it again, whatever any flag says.

Pure apart from the connection it is handed. The mail send is injected.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

SOURCE = "studio_bf_2026"
HAWAII = ZoneInfo("Pacific/Honolulu")
BOUGHT_FIRST = date(2026, 11, 17)
BOUGHT_LAST = date(2026, 11, 27)
LAST_CLAIM_DAY = date(2026, 12, 6)     # claims close after this Hawaii day
DAYS_TO_BUY = 14
PLANS = {"3mo": "3 months", "1yr": "1 year"}
STATUSES = ("pending", "confirmed", "rejected")
NAME_MAX = 120
EMAIL_MAX = 254

# Marketing's copy, word for word from ~/AI-Training/marketing/04 Copy/black-friday-2026/
# emails-and-posts.md ("The offer email"). Glen typed "send it" in the marketing tab, 12 Nov 2026.
# "{name}" and "{last_day}" are filled in.
OFFER_SUBJECT = 'Your thank-you offer from Dr. Glen'
OFFER_TEXT = """\
Aloha {name},

Thank you for choosing my Accelerated Self Healing app.

Here is my thank-you offer.

You have two weeks to take it up, until {last_day}.

Each choice is at the regular price, with gifts added.

Please pay with the email address this message came to, so your gifts reach you.

One month of membership is $100.

It comes with a second month free and a Biocompatible Nightlight.

It is a single payment that does not renew.

https://illtowell.com/prepay?renew=1mo

The annual membership is $1,000.

It comes with a Biocompatible Nightlight and a Therapeutic Nightlight.

On this page, press "Pay up front".

https://illtowell.com/prepay?renew=12mo

The household annual membership is $1,497.

It covers the people in your household and comes with the same two nightlights.

If you are already a paid member, your $100 credit brings it to $1,397.

On this page, press "Choose household annual".

https://illtowell.com/membership

A first Biofield Analysis is $300.

It includes a month of membership.

It also comes with a second month free, a Biocompatible Nightlight and two Wicking Toothbrushes.

Start with the free scan and intake at https://illtowell.com/begin/scan

You pay the $300 after the scan and intake.

The nightlights and toothbrushes come in the box with your first or next product order.

Aloha,

Dr. Glen
"""

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# The name is mailed to whatever address was typed, from Glen's domain, before Rae
# checks the claim. So a name may not carry a link or an address: no "@", no "/", no
# "www", and nothing shaped like a domain ("evil.example"). "Mary J. Smith" still passes.
_NAME_LINK_RE = re.compile(r"[@/\\<>]|www|[a-z0-9-]\.[a-z]{2,}", re.IGNORECASE)
# Spelled-out links and protocol words.
_NAME_WORD_RE = re.compile(r"\b(dot|http|https)\b", re.IGNORECASE)


def _name_looks_like_a_message(name):
    """True when a name could carry a link, a phone number or hidden text.
    Checked on the NFKC form, so fullwidth letters and Unicode dots count as plain.
    Digits are refused, which also stops phone numbers and IP addresses.
    Invisible format characters (zero-width, right-to-left override) are refused."""
    import unicodedata
    if any(unicodedata.category(ch) == "Cf" for ch in name):
        return True
    norm = unicodedata.normalize("NFKC", name).replace("\u3002", ".")
    if any(ch.isdigit() for ch in norm):
        return True
    spaced_dot = re.search(r"[^\W\d_]\s+\.\s+[^\W\d_]{2,}", norm)   # "evil . com"
    return bool(_NAME_LINK_RE.search(norm) or _NAME_WORD_RE.search(norm) or spaced_dot)


def _now():
    return datetime.now(timezone.utc)


def hawaii_day(now=None):
    return (now or _now()).astimezone(HAWAII).date()


def is_open(now=None):
    return hawaii_day(now) <= LAST_CLAIM_DAY


def last_day_to_buy(claim_day):
    return claim_day + timedelta(days=DAYS_TO_BUY)


def day_label(d):
    """'Sunday 20 December', the way the offer email writes [last day to buy]."""
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B')}"


def clean_claim(data, today=None):
    """{name, email, bought_on (date), plan, list_optin} from a form body, or raise
    ValueError with a message the page can show. A purchase date after today, Hawaii
    time, is refused (review round 1).

    list_optin is only what the form said. Anyone can type any address, so a later
    list email must not rely on it alone: the second PR confirms it first (round 1)."""
    data = data if isinstance(data, dict) else {}
    name = " ".join(str(data.get("name") or "").split())
    email = str(data.get("email") or "").strip().lower()
    if not name:
        raise ValueError("Please enter your name.")
    if len(name) > NAME_MAX:
        raise ValueError("Please shorten your name.")
    if _name_looks_like_a_message(name):
        raise ValueError("Please enter just your name.")
    if len(email) > EMAIL_MAX or not _EMAIL_RE.match(email):
        raise ValueError("Please enter a valid email address.")
    try:
        bought = date.fromisoformat(str(data.get("bought_on") or "").strip())
    except ValueError:
        raise ValueError("Please choose the date you bought the app.")
    if not (BOUGHT_FIRST <= bought <= BOUGHT_LAST):
        raise ValueError("The offer is for apps bought from 17 to 27 November 2026.")
    if bought > (today or hawaii_day()):
        raise ValueError("That date is still to come. Please choose the day you bought the app.")
    plan = str(data.get("plan") or "").strip()
    if plan not in PLANS:
        raise ValueError("Please choose your plan: 3 months or 1 year.")
    return {"name": name, "email": email, "bought_on": bought, "plan": plan,
            "list_optin": data.get("list_optin") in (True, "on", "true", "1", 1)}


def ensure_tables(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS studio_bf_claims(
        email TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        bought_on TEXT NOT NULL,
        plan TEXT NOT NULL,
        list_optin INTEGER NOT NULL DEFAULT 0,
        claimed_on TEXT NOT NULL,
        last_day_to_buy TEXT NOT NULL,
        source TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending',
        status_by TEXT,
        status_at TEXT,
        offer_sent_at TEXT,
        offer_outcome TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL)""")


def save_claim(cx, claim, now=None):
    """Insert a first claim, or update the date and plan of a repeat one while Rae
    has not yet checked it. Once she confirms or rejects it, a repeat changes nothing,
    since anyone who knows the address can submit (review round 3). The name and the
    claim day, and so the last day to buy, come from the first claim. A tick in the
    box is kept once given. Returns (row, is_new)."""
    ensure_tables(cx)
    now = now or _now()
    stamp = now.isoformat(timespec="seconds")
    day = hawaii_day(now)
    em, bought = claim["email"], claim["bought_on"].isoformat()
    # ON CONFLICT: two workers taking the same first claim cannot both insert.
    cur = cx.execute(
        "INSERT INTO studio_bf_claims(email, name, bought_on, plan, list_optin, "
        "claimed_on, last_day_to_buy, source, status, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?, 'pending', ?,?) ON CONFLICT(email) DO NOTHING",
        (em, claim["name"], bought, claim["plan"], 1 if claim["list_optin"] else 0,
         day.isoformat(), last_day_to_buy(day).isoformat(), SOURCE, stamp, stamp))
    is_new = cur.rowcount == 1
    if not is_new:
        cx.execute(
            "UPDATE studio_bf_claims SET bought_on=?, plan=?, "
            "list_optin=CASE WHEN ?=1 THEN 1 ELSE list_optin END, updated_at=? "
            "WHERE email=? AND status='pending'",
            (bought, claim["plan"], 1 if claim["list_optin"] else 0, stamp, em))
    cx.commit()
    return get_claim(cx, em), is_new


_COLS = ("email", "name", "bought_on", "plan", "list_optin", "claimed_on",
         "last_day_to_buy", "source", "status", "status_by", "status_at",
         "offer_sent_at", "offer_outcome", "created_at", "updated_at")


def _row(r):
    d = dict(zip(_COLS, r))
    d["list_optin"] = bool(d["list_optin"])
    d["plan_label"] = PLANS.get(d["plan"], d["plan"])
    d["last_day_label"] = day_label(date.fromisoformat(d["last_day_to_buy"]))
    return d


def get_claim(cx, email):
    r = cx.execute(f"SELECT {', '.join(_COLS)} FROM studio_bf_claims WHERE email=?",
                   ((email or "").strip().lower(),)).fetchone()
    return _row(r) if r else None


def list_claims(cx):
    """Every claim, newest first, for Rae's list."""
    ensure_tables(cx)
    rows = cx.execute(f"SELECT {', '.join(_COLS)} FROM studio_bf_claims "
                      "ORDER BY created_at DESC, email").fetchall()
    return [_row(r) for r in rows]


def set_status(cx, email, status, by, now=None):
    """Rae's check against Studio's Transactions table. Returns the row, or None when
    no claim has this email."""
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    ensure_tables(cx)
    em = (email or "").strip().lower()
    cur = cx.execute("UPDATE studio_bf_claims SET status=?, status_by=?, status_at=? "
                     "WHERE email=?",
                     (status, (by or "")[:80], (now or _now()).isoformat(timespec="seconds"),
                      em))
    cx.commit()
    return get_claim(cx, em) if cur.rowcount else None


def offer_message(row):
    """(subject, text) for this claim, or None while the copy is held."""
    if not OFFER_SUBJECT or not OFFER_TEXT:
        return None
    fill = {"name": row["name"], "last_day": row["last_day_label"]}
    return OFFER_SUBJECT.format(**fill), OFFER_TEXT.format(**fill)


def claim_offer_send(cx, email, now=None):
    """Mark the offer as sending to this email, before the send, so it goes once.
    True when this caller should send. A mark is only ever freed by a send that surely
    sent nothing: one interrupted mid-call stays "sending" in Rae's list, because SES
    may have taken it (review round 3)."""
    cur = cx.execute("UPDATE studio_bf_claims SET offer_sent_at=?, offer_outcome='sending' "
                     "WHERE email=? AND offer_outcome IS NULL AND status <> 'rejected'",
                     ((now or _now()).isoformat(timespec="seconds"),
                      (email or "").strip().lower()))
    cx.commit()
    return cur.rowcount == 1


def record_offer_outcome(cx, email, outcome):
    """What the send did. None means it surely sent nothing, so the mark is freed and
    a later claim or the console's send-pending action tries again. Anything else,
    "unknown" included, is kept, so a send SES may have taken is never repeated."""
    em = (email or "").strip().lower()
    if outcome is None:
        cx.execute("UPDATE studio_bf_claims SET offer_sent_at=NULL, offer_outcome=NULL "
                   "WHERE email=? AND offer_outcome='sending'", (em,))
    else:
        cx.execute("UPDATE studio_bf_claims SET offer_outcome=? WHERE email=?",
                   (str(outcome)[:20], em))
    cx.commit()


def pending_offer_emails(cx):
    """Claims whose offer has never been tried, such as those made while the copy was
    held. They are sent from the console once it is released. A claim Rae rejected is
    never sent."""
    ensure_tables(cx)
    rows = cx.execute("SELECT email FROM studio_bf_claims WHERE offer_outcome IS NULL "
                      "AND status <> 'rejected' ORDER BY created_at").fetchall()
    return [r[0] for r in rows]
