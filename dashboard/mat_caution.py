"""When an answer about the Kloud must carry its approved caution (card #1294, 2026-12-16).

Live that day, after the caution was already in the chat's knowledge, the chat told a man
with a pacemaker to lie on the mat, and gave a pregnant visitor and the parent of a son with
an insulin pump no caution. So code adds the caution; the model is not relied on.
Pure: the caller reads the products and the caution subjects."""
import re

MINI, MAXI = "kloud-pemf-mini", "kloud-pemf-maxi"
_NAME = re.compile(r"\bklouds?\b|\bcentropix\b|\bcloud (?:pemf|mat|mini|maxi)\b"
                   r"|\bpemf (?:mats?|pads?|devices?|machines?|beds?|mattress(?:es)?)\b", re.I)
_PEMF = re.compile(r"\bpemf\b|\bpulsed (?:electro)?magnetic\b", re.I)
# The caution says "a chronic degenerative disease". Not a caution subject in app.py: those
# also stop a scoped answer, and "does the Kloud help my Parkinson's?" should keep its
# answer and gain the caution.
_DEGENERATIVE = re.compile(r"degenerat|parkinson|alzheimer|dementia|multiple sclerosis|\bals\b"
                           r"|huntington|osteoarthrit|muscular dystrophy|neuropath", re.I)
# Carried from an earlier message: they stay true of the person asking.
STANDING = ("implanted device", "transplant", "pregnan")
_STAFF_TALK = re.compile(r"pace ?maker|defibrillat|cardiolog", re.I)


def named(text):
    """(slug, (start, end)) for the mat a text names, else None. One mat is enough: both
    carry the same caution."""
    m = _NAME.search(text or "")
    if not m:
        return None
    big = re.search(r"\bmaxi\b", text, re.I) and not re.search(r"\bmini\b", text, re.I)
    return (MAXI if big else MINI), m.span()


def mentioned(text):
    return bool(named(text) or _PEMF.search(text or ""))


def degenerative(text):
    return bool(_DEGENERATIVE.search(text or ""))


def staff_talk(meta):
    """A retrieved passage, not an approved entry, about the mat and a pacemaker. Three
    training talks go on from the cardiologist to how to lie on the mat."""
    t = str((meta or {}).get("text") or "")
    return ((meta or {}).get("priority") != "authoritative" and mentioned(t)
            and bool(_STAFF_TALK.search(t)))
