"""The free e-book sign-up: is this a person, which site did they use, and the email.

Why (card #1329, Glen 2026-12-17: "Okay, do that, everything you said."): a bot typed
strangers' addresses into the one-box forms. The email named no site and had no
unsubscribe, so readers marked it as spam and Amazon put our sending account under review.

Email wording: marketing's v2 of 2026-11-14, with Glen's answers of 2026-12-17
("Macular Regeneration", "a free first look").
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request

from dashboard import unsubscribe as un

TOKEN_FIELD = "cf-turnstile-response"
TRAP_FIELD = "ebook_ref_code"           # people never see it, so it arrives empty
SECRET_ENV = "EBOOK_TURNSTILE_SECRET"
REFUSE_ENV = "EBOOK_FORM_CHECK"         # "on" refuses; anything else only logs
VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

# The label a form sends, and the site its reader was really on. An unknown label is never
# repeated: anyone can post anything here, and it would land in mail signed by Glen.
SITES = {
    "healingglaucoma.com": "healingglaucoma.com",
    "macularegeneration.com": "macularegeneration.com",
    "refreshingvision.com": "refreshingvision.com",
    "eyehealingcenter.com": "eyehealingcenter.com",
    "dryeyelab.com": "eyehealingcenter.com",
    "cataractlab.com": "eyehealingcenter.com",
}


def site_for(meta, source_site=""):
    """The site to name in the email: the one the form said, else the book's own."""
    label = str(source_site or "").strip().lower()
    label = label[4:] if label.startswith("www.") else label
    return SITES.get(label) or SITES[meta["site"]]


def refusing():
    return os.environ.get(REFUSE_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def check_person(token, ip="", opener=urllib.request.urlopen):
    """(answer, site) from Cloudflare about one sign-up. The answer is "pass", "fail",
    "missing" (no token), "error" (no usable answer) or "no-secret"; the site is where the
    visitor really was, on a pass. Never raises."""
    secret = os.environ.get(SECRET_ENV, "").strip()
    if not secret:
        return "no-secret", None
    if not token:
        return "missing", None
    data = {"secret": secret, "response": str(token)[:2048]}
    if ip and "/" not in ip:
        data["remoteip"] = ip
    try:
        with opener(urllib.request.Request(
                VERIFY_URL, data=urllib.parse.urlencode(data).encode()), timeout=5) as r:
            got = json.load(r)
        codes = {str(c) for c in got.get("error-codes") or []}
        host = str(got.get("hostname") or "").lower()
    except Exception as e:  # noqa: BLE001
        print(f"[ebook-form] no usable answer: {type(e).__name__}", flush=True)
        return "error", None
    if codes & {"missing-input-secret", "invalid-input-secret", "internal-error", "bad-request"}:
        return "error", None            # our setup or theirs, not the visitor
    site = SITES.get(host[4:] if host.startswith("www.") else host)
    return ("pass", site) if got.get("success") is True and site else ("fail", None)


def refusal(outcome):
    """(error, status) when refusing is on, else None. Without an answer it stays shut: a
    missing secret must not open the form."""
    if not refusing() or outcome == "pass":
        return None
    return ("human_check", 403) if outcome in ("fail", "missing") else ("try_later", 503)


def message(email, meta, source_site, url):
    """(subject, body) of the library email."""
    book = meta["book"]
    return (
        f"{book}: read or listen to a free first look",
        f"Aloha,\n\nThis address was entered on {site_for(meta, source_site)} to ask for a free "
        f"first look at {book}.\n\nHere is your free library link:\n\n{url}\n\n"
        "You can read it or listen to it there, whenever it suits you.\n\n"
        "Reply anytime with questions.\n\nWith aloha,\n\nDr. Glen and Rae\n\n"
        "If you did not ask for it, you can ignore this email.\n\n"
        "To stop free book emails like this one, unsubscribe here: "
        f"{un.unsubscribe_url(email, un.FREE_BOOKS)}\n\n"
        "To stop all marketing email from us, unsubscribe here: "
        f"{un.unsubscribe_url(email, un.GLOBAL)}\n\n{un.POSTAL}")
