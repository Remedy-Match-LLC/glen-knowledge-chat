"""When an answer about the Kloud must carry its approved caution (card #1294, 2026-12-16).

Live that day, after the caution was already in the chat's knowledge, the chat told a man
with a pacemaker to lie on the mat, and gave a pregnant visitor and the parent of a son with
an insulin pump no caution. So code adds the caution; the model is not relied on.
Pure: the caller reads the products and the caution subjects."""
import re

from dashboard import doctor_line
from dashboard.scoped_answers import norm

MINI, MAXI = "kloud-pemf-mini", "kloud-pemf-maxi"
_NAME = re.compile(r"\bkloud\w*|\bcentropix\b|\bcloud (?:pemf|mat|mini|maxi)\b"
                   r"|\bpemf mats?\b", re.I)
_PEMF = re.compile(r"\bpemf\b|\bpulsed (?:electro)?magnetic\b", re.I)
# The caution says "a chronic degenerative disease". Not a caution subject in app.py: those
# also stop a scoped answer, and "does the Kloud help my Parkinson's?" should keep its
# answer and gain the caution.
_DEGENERATIVE = re.compile(r"degenerat|parkinson|alzheimer|dementia|multiple sclerosis|\bals\b"
                           r"|huntington|osteoarthrit|muscular dystrophy|neuropath"
                           r"|rheumatoid|\b(?:have|has|with|my) ms\b|macular|glaucoma|lupus", re.I)
# The caution says "if you take prescription medicine". No list of names is whole.
_MEDICINE = re.compile(
    r"blood thinner|anticoagul|warfarin|coumadin|eliquis|apixaban|xarelto|rivaroxaban|pradaxa|plavix|heparin"
    r"|antidepress|\bssris?\b|zoloft|sertraline|prozac|fluoxetine|lexapro|cymbalta|wellbutrin|xanax|ativan"
    r"|levothyrox|synthroid|lithium\b(?! batter)|methotrexate|ozempic|wegovy|mounjaro|semaglutide|tirzepatide"
    r"|\b(?:on|take|takes|taking|use|uses|using|inject\w*) insulin|metformin|beta.?blocker|atenolol|propranolol"
    r"|diuretic|digoxin|steroids?\b|humira|biologic|opioid|tramadol|oxycodone|seizure med|keppra|timolol|latanoprost", re.I)
_SAFETY = re.compile(r"\b(?:dangerous|danger|harm(?:ful|s|less)?|risks?|risky|unsafe|hurt (?:me|him|her|you|my|us)"
                     r"|who (?:should|shouldn t|should not|can t|cannot|must not)\b|precautions?|contraindic\w*|bad for)\b", re.I)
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


def touched(text):
    """What the caution names, beyond the caution subjects in app.py."""
    t = text or ""
    return bool(_DEGENERATIVE.search(t) or _MEDICINE.search(t) or doctor_line.DEVICE.search(norm(t))
                or doctor_line.PREGNANT.search(doctor_line._PARCEL.sub(" ", norm(t))))


# Another maker's machine, or a question about the shop: the ordinary answer stands.
_OTHER_MAKER = re.compile(r"\bbemer\b|\bhaelo\b|\bohmni|\bomnium\b|\bimrs\b|pulse ?cent(?:er|re)|higher ?dose|\boska\b"
                          r"|\bmagnawave\b|\bcuratron\b|\bflexpulse\b|\bsentient\b|\bswiss ?bionic", re.I)
_SHOP = re.compile(r"\b(?:price|cost|how much (?:is|are|does)|ship(?:ping|s|ped)?|deliver\w*|refund|return|warrant\w*"
                   r"|order|invoice|commission|affiliate|size|dimensions?)\b", re.I)


def about_the_mat(text):
    t = text or ""
    return bool((named(t) or (_PEMF.search(t) and not _OTHER_MAKER.search(t))) and not _SHOP.search(t))


def needs_doctor(text):
    """A medicine, a device or a pregnancy: what the caution sends to a doctor. A chronic
    disease is left out, so "does the Kloud help my Parkinson's?" keeps its answer."""
    t = text or ""
    return bool(_MEDICINE.search(t) or doctor_line.kinds(t) & {"device", "pregnancy"})


def asks_safety(text):
    return bool(_SAFETY.search(text or ""))


def staff_talk(meta):
    """A retrieved passage, not an approved entry, about the mat and a pacemaker. Three
    training talks go on from the cardiologist to how to lie on the mat."""
    t = str((meta or {}).get("text") or "")
    return ((meta or {}).get("priority") != "authoritative" and mentioned(t)
            and bool(_STAFF_TALK.search(t)))
