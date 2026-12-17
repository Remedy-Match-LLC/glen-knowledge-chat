"""When an answer about the Kloud must carry its approved caution (card #1294, 2026-12-16).

Live that day, after the caution was already in the chat's knowledge, the chat told a man
with a pacemaker to lie on the mat, and gave a pregnant visitor and the parent of a son with
an insulin pump no caution. So code adds the caution; the model is not relied on.
Pure: the caller reads the products and the caution subjects."""
import re

from dashboard import doctor_line
from dashboard.scoped_answers import norm

MINI, MAXI = "kloud-pemf-mini", "kloud-pemf-maxi"
_NAME = re.compile(r"\bkl(?:ou|ow|uo|o)d\w*|\bcentropix\b|\bcloud (?:pemf|mat|mini|maxi)\b"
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
    r"|insulin shots?|benzodiaz|klonopin|entresto|multaq|flecainide|topamax|topiramate"
    # Endings that only medicines have: losartan, atorvastatin, omeprazole, lisinopril.
    r"|\b\w{3,}(?:sartan|olol|statin|prazole|oxetine|triptan|gliptin|gliflozin|cycline|zepam|zolam|lukast|parin|xaban)\b|\b\w{4,}pril\b|timolol|latanoprost", re.I)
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
_DOCTOR_SAID = re.compile(
    r"(?<!any )(?<!which )(?<!ask a )(?<!ask my )\b(?:doctor|doc|dr|cardiologist|physician|midwife|ob|obgyn) (?:has |already |just )?(?:approved|cleared|ok\w*|agreed"
    r"|(?:said|says|told me|thinks) (?!(?:not|no|never)\b)(?:(?!not\b|isn|don|shouldn|can t)\w+ ){0,6}(?:ok\w*|fine|yes|safe|all right))", re.I)
# An emergency is not a question about a mat.
_EMERGENCY = re.compile(r"bleeding (?:heavily|a lot|badly)|heavy bleeding|too many|overdos|hit my head|head injury|shocking me"
                        r"|shocked me|passed out|faint(?:ed|ing)|can t breathe|cannot breathe|chest (?:hurts|pain|is tight|feels tight|tightness)|no movement|stopped moving|suicid", re.I)
# Words that hold a medicine or a device and state none.
_NOT_STATED = re.compile(
    r"\b(?:not|never|no longer|isn ?t|aren ?t) (?:currently )?(?:pregnant|on (?:any )?\w+|taking (?:any )?\w+)"
    r"|\b(?:don ?t|do not|doesn ?t|does not|didn ?t) (?:have|take|use|wear) (?:a |an |any )?(?:\w+ )?\w+"
    r"|\b(?:no|without) (?:any )?(?:pacemakers?|implants?|devices?|medicines?|medications?|meds|prescriptions?|drugs)"
    r"|\b(?:is|are|as) (?:\w+ ){0,4}medical devices?|\bneed an? (?:prescription|doctor s)|\b(?:better than|instead of|vs|versus|or) (?:\w+ )?(?:drugs|pills|medicines?|medications?)"
    r"|\b(?:dental|tooth|breast|hair) implants?", re.I)


def stated(text):
    """The text without those words, for reading what the visitor takes or has."""
    return _NOT_STATED.sub(" ", re.sub(r"[\u2019'`]", "", text or "").replace("-", " "))


_MONEY = re.compile(r"\b(?:price|cost|how much (?:is|are|does)|shipping|refund|warrant\w*|invoice|commission|affiliate)\b", re.I)
_LONG_AGO = re.compile(r"\b(?:last (?:year|month|summer|winter|spring|fall)|(?:years?|months?) ago|used to|back in)\b", re.I)


def is_emergency(text):
    t = re.sub(r"[\u2019'`-]", " ", text or "")
    return bool(_EMERGENCY.search(t) and not _LONG_AGO.search(t))


def not_the_caution(text):
    """About the shop, another maker's machine, an emergency, or already cleared by a doctor."""
    t = text or ""
    # "I want to order it but I have a pacemaker" is not only about the shop.
    shop = (_MONEY if needs_doctor(stated(t)) else _SHOP).search(t) and not _USE_OK.search(t)
    return bool(shop or (_OTHER_MAKER.search(t) and not named(t)) or is_emergency(t) or doctor_approved(t))


# "would it help my back", "can I use this", "is that ok": the mat of an earlier message.
_POINTS_BACK = re.compile(
    r"\b(?:would|will|does|do|did|can|could|should|may|might|is|are|if|use|using|used|try|trying|on|with|about|get|getting|buy"
    r"|buying|like|want|of|for|keep|keeping|put|leave|turn|run|running|set|start|own|have) (?:it|this|that|the (?:mat|mini|maxi|device))\b"
    r"|\b(?:it|this) (?:would|will|can|could|is|s|be|work|help|safe|ok|okay|interfere|affect|bother)\b", re.I)
# How it is used, or the rest of an unfinished question: "what about with a pacemaker?".
_USE_OF_IT = re.compile(r"\b(?:how (?:long|often|many times)|sessions?|settings?|(?:which|what) (?:mode|level|program)|lie on|lay on|sleep on|every (?:day|night))\b"
                        r"|^ *(?:and |but |so |ok |hmm )*(?:what|how) (?:about|if)\b|^ *(?:and|even|also|but) (?:with|if|on|for)\b", re.I)
_ONLY_STATES = re.compile(r"^ *(?:oh |but |and |also |well |btw |just so you know )*(?:i|im|my \w+|she|he|we) ?(?:m |am |have|has|had|got|take|takes|wear|wears|use|uses|s |is |on )"
                          r"[^?]{0,60}$", re.I)
# Something else is asked about, named without the mat.
_ELSE = re.compile(
    r"\bvitamins?\b|turmeric|curcumin|fish oil|omega|magnesium|iodine|\bherbs?\b|\bteas?\b|coffee|prenatal|supplements?\b"
    r"|\bdrops?\b|capsules?|powder|sauna|\btens\b|red light|\blaser\b|ionizer|\bwater\b|\bfoods?\b|\beat\b|\bdiet\b|massage|acupuncture"
    r"|package|parcel|arriv|paypal|zelle|log ?in|password|account|phone|call you|talk to|discount|coupon|picture|photo"
    r"|biofield|\bscan\b|dr ?\.? ?glen|\brae\b|\bdogs?\b|\bcats?\b|canada|where (?:can|do) i (?:buy|get)", re.I)
_ASKS_WHAT_HELPS = re.compile(r"\bwhat(?:s| is| else| would| can| should| do)?\b[^.?!]{0,25}\b(?:helps?|good|take|recommend|use for|best)\b"
                              r"|\b(?:do you have|have you got|is there) (?:anything|something)\b", re.I)
_THANKS = re.compile(r"^\W*(?:thanks|thank you|thx|ty|great|ok thanks|got it)\b(?!.*\?)", re.I | re.S)


def points_back(text):
    """A question about what was named before: it says "it", asks how it is used, or only
    adds a fact ("I have a pacemaker though"). Anything else named is the subject."""
    t = re.sub(r"[\u2019'`]", " ", text or "")
    if _ELSE.search(t) or _THANKS.search(t):
        return False
    return bool(_POINTS_BACK.search(t) or _USE_OF_IT.search(t) or _ONLY_STATES.search(t))


def something_else(text):
    return bool(_ELSE.search(text or ""))


def asks_something_else(text):
    """Something other than the mat is asked about."""
    t = re.sub(r"[\u2019'`]", " ", text or "")
    return bool(_ELSE.search(t) or _THANKS.search(t) or (_ASKS_WHAT_HELPS.search(t) and not _POINTS_BACK.search(t)))


def doctor_approved(text):
    return bool(_DOCTOR_SAID.search(re.sub(r"[\u2019'`-]", " ", text or "")))


def last_mention(text):
    """Where the mat or PEMF is last named, or -1."""
    return max([m.start() for rx in (_NAME, _PEMF) for m in rx.finditer(text or "")] or [-1])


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
