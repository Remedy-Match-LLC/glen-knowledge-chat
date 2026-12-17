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
_PEMF = re.compile(r"\bpemf\b|\bpulsed (?:electro)?magnetic\b|\bmagnet(?:ic)? (?:field |therapy |healing )?mats?\b|\byour mats?\b", re.I)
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
    r"|diuretic|digoxin|steroids?\b|humira|biologic|opioid|tramadol|oxycodone|seizure med|keppra|levetiracetam|lamictal|lamotrigine|adderall|ritalin|amiodarone|lantus|humalog|novolog"
    r"|insulin shots?|benzodiaz|klonopin|entresto|multaq|flecainide|timolol|latanoprost", re.I)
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
                   r"|(?<!in )order|invoice|commission|affiliate|size|dimensions?)\b", re.I)


# "Is it okay for me?", "can he use it safely?": a question the caution answers.
_ASKS_OK = re.compile(r"\b(?:safe\w*|ok|okay|all right|alright|fine|allowed|advis\w*|(?:can|could|should|may) (?:i|we|he|she|they)"
                      r"|for me|with (?:that|those|them|it)|problem|how (?:long|often|many times)|how (?:do|should|would) i|sessions?|interfere\w*|interact\w*|affect)\b", re.I)


_USE_OK = re.compile(r"\b(?:safe\w*|ok|okay)\b|\b(?:can|could|should|may) (?:i|we|he|she|they) (?:use|lie|lay|sleep|try)\b", re.I)
# The doctor has answered. The caution still follows the answer.
_DOCTOR_SAID = re.compile(r"\b(?:doctor|cardiologist|physician|midwife|ob|obgyn) (?:has |already )?(?:approved|cleared|ok\w*"
                          r"|agreed|said (?:it s |its |it is |it was |that s )?(?:ok\w*|fine|yes|safe))", re.I)
# An emergency is not a question about a mat.
_EMERGENCY = re.compile(r"bleeding (?:heavily|a lot|badly)|heavy bleeding|too many|overdos|hit my head|head injury|shocking me"
                        r"|shocked me|passed out|faint(?:ed|ing)|can t breathe|cannot breathe|no movement|stopped moving|suicid", re.I)
# Words that hold a medicine or a device and state none.
_NOT_STATED = re.compile(
    r"\b(?:not|never|no longer|isn t|aren t) (?:currently )?(?:pregnant|on (?:any )?\w+|taking (?:any )?\w+)"
    r"|\b(?:don t|do not|doesn t|does not|didn t) (?:have|take|use|wear) (?:a |an |any )?(?:\w+ )?\w+"
    r"|\b(?:no|without) (?:any )?(?:pacemakers?|implants?|devices?|medicines?|medications?|meds|prescriptions?|drugs)"
    r"|\b(?:is|are|as) (?:\w+ ){0,4}medical devices?|\bneed an? (?:prescription|doctor s)|\b(?:better than|instead of|vs|versus|or) (?:\w+ )?(?:drugs|pills|medicines?|medications?)"
    r"|\b(?:dental|tooth|breast|hair) implants?", re.I)


def stated(text):
    """The text without those words, for reading what the visitor takes or has."""
    return _NOT_STATED.sub(" ", re.sub(r"[\u2019'`-]", " ", text or ""))


def not_the_caution(text):
    """About the shop, another maker's machine, an emergency, or already cleared by a doctor."""
    t = text or ""
    plain = re.sub(r"[\u2019'`-]", " ", t)
    return bool((_SHOP.search(t) and not _USE_OK.search(t)) or _OTHER_MAKER.search(t)
                or _EMERGENCY.search(plain) or _DOCTOR_SAID.search(plain))


# "would it help my back", "can I use this", "is that ok": the mat of an earlier message.
_POINTS_BACK = re.compile(
    r"\b(?:would|will|does|do|did|can|could|should|may|might|is|are|was|if|use|using|used|try|trying|on|with|about|get|getting|buy"
    r"|buying|order|ordering|like|want|think|recommend|of|for) (?:it|this|that|one|these|those|them|the (?:mat|mini|maxi|thing|device))\b"
    r"|\b(?:it|this|that) (?:would|will|can|could|is|s|be|work|help|safe|ok|okay|interfere|affect|bother)\b", re.I)
_ASKS_ELSE = re.compile(r"\bwhat (?:else )?(?:\w+ )?(?:helps?|can i take|should i take|do you recommend|is good)\b", re.I)


def points_back(text):
    """A question about what was named before: it says "it", or is a short add-on such as
    "what about with a pacemaker?"."""
    t = re.sub(r"[\u2019'`]", " ", text or "")
    if _ASKS_ELSE.search(t) and not _POINTS_BACK.search(t):
        return False
    return bool(_POINTS_BACK.search(t)) or len(t.split()) <= 9


def other_maker(text):
    return bool(_OTHER_MAKER.search(text or ""))


def about_the_mat(text):
    t = text or ""
    return bool((named(t) or _PEMF.search(t)) and not not_the_caution(t))


def asks_ok(text):
    return bool(_ASKS_OK.search(text or "")) or asks_safety(text)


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
