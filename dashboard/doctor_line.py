"""The one sentence added to an answer when a visitor mentions a child, a pregnancy or a
medical device (card #1297, approved 2026-12-16). Nothing else about the answer changes:
Glen, on hiding products for these visitors: "Give the best suggestions."

Asked about a son with an insulin pump, the chat suggested two products and named no
doctor (log 3617). A needless sentence costs little; a missing one is the harm. Only the
plain everyday cases are kept out: a parcel, a pet, a grown son, baby aspirin. Pure."""
import re

from dashboard.scoped_answers import norm

SENTENCE = "Please check with your doctor before using any product or device for this."
# Card #1315 (Glen, 2026-12-22) and card #1430 (approved 2026-12-23): when the visitor is on a
# prescribed treatment, here or in an earlier message, or asks about stopping, reducing or
# replacing one, code adds this line at the very end of the answer, word for word, after
# SENTENCE when that applies too. The model never writes it.
PRESCRIBER = ("Please talk with your prescribing doctor before making any changes or additions to your "
              "plan for self-healing. Any change to what they prescribed is for you and your doctor to "
              "decide together.")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_LINE_MARK = re.compile(r"(?m)^[ \t]*(?:>[ \t]*)*(?:(?:[-*+\u2022]|\d+[.)])[ \t]+)?")
# An instruction to go to them, not a mention: "your prescribing doctor selected Plavix" is not one.
_CONSULT = re.compile(
    r"\b(?:consult|consulting|check with|checking with|talk (?:it |this |that )?(?:over )?(?:with|to)|"
    r"speak (?:with|to)|ask|discuss (?:\w+ ){0,3}with|run (?:\w+ ){0,3}by) (?:\w+ ){0,3}prescribing doctor\b")


def names_prescriber(text):
    """The text tells them to consult their prescribing doctor, however it is marked up:
    bold, italics, links, block quotes, list bullets and line breaks are read through."""
    plain = _LINE_MARK.sub("", _LINK.sub(r"\1", str(text or "")))
    plain = plain.replace("**", " ").replace("__", " ").replace("_", " ").replace("*", " ")
    return bool(_CONSULT.search(" ".join(plain.lower().split())))


# Worn, implanted, or run at home for a condition. Read on norm(text): words, no marks.
DEVICE = re.compile(
    r" (?:pace ?maker|pace ?ma?ke?r|pacer |pacers |pace ?makers|defibrillator|icd |insulin pump|omnipod|"
    r"(?:wear|wears|wearing|on|has|have|with|uses?|using|and) (?:a |an |my |his |her |the )?pumps? (?!up|iron)|"
    r"(?:glucose|heart|holter) (?:monitor|sensor)|cgm |dexcom|(?:freestyle )?libre |cochlear|(?<!dental )implant|"
    r"medical device|heart device|nerve device|loop recorder|(?:heart|artificial|mechanical) valve|"
    r"(?:nerve|spinal|spine|cord|brain|bladder|vagus|vagal|sacral|gastric|electrical) stimulator|neurostim|"
    r"dbs |vns |shunt|stents? |cpap|bipap|hearing aid|feeding tube|port a cath|picc line|iuds? |"
    r"(?:metal|titanium|steel|surgical) (?:plate|rod|pin|screw|clip|implant|hip|knee|joint|shoulder)|(?:plates?|rods?|pins?|screws?) in my |"
    # Had, not planned; and not a brace, a bottle, or a DVD.
    r"(?<!avoid )(?<!avoid a )(?<!avoid a total )(?<!need a )(?<!need a total )(?<!needs a )(?<!instead of a )"
    r"(?:(?:hip|knee|shoulder|joint)|(?<!dvd )(?<!cd )disc) replacement|"
    r"(?:artificial|titanium) (?:hip|knee|shoulder|joint|disc)s? (?!brace|support|pad|sleeve|strap|cushion|cover|wrap)|"
    r"(?:have|has|had|got|with|my|his|her|two) (?:a |an )?replacement (?:hip|knee|shoulder)s? (?!brace|support|pad|sleeve|strap|cushion|cover|wrap)|"
    r"oxygen (?:concentrator|tank)|nebuli|ventilator|dialysis|catheter|ostomy|colostomy|prosthe|tens unit)")

PREGNANT = re.compile(
    r" (?:pregnan|preggers|preggo|trimester|(?:weeks|months) along|expecting (?:a |our |my |another |twins)"
    r"(?:first |second |third |new )?(?:baby|child|boy|girl|little|twins|$)?"
    r"|(?:im|i am|were|we are|shes|she is|wife is|daughter is|sister is|partner is|girlfriend is) expecting (?="
    r"(?:and|what|can|is|should|so|but|or|in|soon|twins|our|this (?:spring|summer|fall|winter))?\b|$))")
# A parcel is expected too. Not "a baby".
_PARCEL = re.compile(r" expecting (?:(?:a|an|my|our|the|it|to|some|delivery|you|your|more|better|this|that) )"
                     r"(?!(?:\w+ )?(?:baby|child|boy|girl|little one|twins|spring|summer|fall|winter) )")

_UNDER = r"(?:[1-9]|1[0-7])"
CHILD = re.compile(
    r" (?:child|children|kids?|kiddos?|toddlers?|infants?|bab(?:y|ies)|newborns?|teens?|teenagers?|teenage|"
    r"grand(?:child|children|kids?|sons?|daughters?|bab(?:y|ies))|nephews?|nieces?|little (?:girl|boy|one|guy)s?|"
    r"(?:step)?(?:sons?|daughters?)) "
    r"| (?:my|our|a|his|her|their) (?:little |baby |younger )(?:brothers?|sisters?) | keikis? | (?:my|our|a|his|her|their) (?:\w+ )?(?:\w+ graders?|kindergart\w+|preschoolers?|firstborn|preemie) "
    r"| (?:my|our|his|her) (?:daugh?ter|dauther|daugher|daugter|granson|gran(?:d)?daugter|todler|toddlar)s? | teething "
    r"| my (?:boys?|girls?) (?!friend)| my (?:twins|triplets|youngest) "
    rf"| (?:im|i am|shes|hes|she is|he is|who is|whos) {_UNDER} (?=(?:and|with|what|can|but|is|has|who|so)\b|$)"
    rf"| {_UNDER} ?(?:y|yr|yrs|year|years|yo|m|mo|mos|month|months|week|weeks) ?(?:o|olds?|of age) |"
    rf" {_UNDER} ?yo | (?:1[89]|[23]\d) ?(?:months?|mos?) ?(?:olds?|of age) "
    r"| (?:sons?|daughters?|baby|boy|girl|he|she|grandson|granddaughter) (?:is |s )?(?:only |just |now )?(?:1[89]|[23]\d) months ")
_GROWN = re.compile(
    r" (?:baby|low dose) aspirin | (?:no|without|never had|dont have) (?:any )?(?:kids|children) "
    r"| (?:kids|children|sons?|daughters?) (?:is |are |have |has )?(?:all )?(?:grown|adults?|moved out) "
    r"| (?:sons?|daughters?|nephews?|nieces?|grandsons?|granddaughters?) (?:who )?(?:is |are |turned |just turned |whos )?(?:1[89]|[2-9]\d) (?!months?|mos?|weeks?|wks?|days?)(?:years? old )?"
    r"| (?:1[89]|[2-9]\d) ?(?:yr|year|years)s? old (?:sons?|daughters?|nephews?|nieces?|grandsons?|granddaughters?) "
    r"| my (?:sons?|daughters?|kids|children) (?:bought|gave|told|sent|recommended|suggested|found|ordered|said) (?!(?:(?:to )?(?:me|us) )?(?:that )?(?:he|she|they|his|her|their) )"
    r"| (?:dogs?|cats?|pupp(?:y|ies)|kittens?|horses?|bottles?|jars?|pets?|injury|scar|surgery|car|house|wound|problem|stain) (?:is |are )?\d\d? (?:month|year|week)s? old "
    rf"| \d\d? (?:yr|year|month|week)s? old (?:\w+ )?(?:dogs?|cats?|pups?|puppy|kittens?|horses?|bottles?|jars?|pets?|"
    r"injury|scar|surgery|car|house|product|supplement|prescription|order|invoice|wound|problem|stain) ")


def kinds(text):
    """Which of "device", "pregnancy" and "child" the visitor mentions."""
    q = norm(text)
    found = {"device": DEVICE.search(q), "pregnancy": PREGNANT.search(_PARCEL.sub(" ", q)),
             "child": CHILD.search(_GROWN.sub(" ", q))}
    return {k for k, m in found.items() if m}


def mentioned(text):
    return bool(kinds(text))


# What a product's caution says about each. "Keep out of reach of children" is storage.
_STORAGE = re.compile(r"keep out of (?:the )?reach of children", re.I)
_IN_CAUTION = {"child": re.compile(r"child|under 18|adolescent|teen", re.I),
               "pregnancy": re.compile(r"pregnan", re.I),
               "device": re.compile(r"implant|pacemaker|defibrillator|medical device|insulin pump", re.I)}
_INSULIN = re.compile(r" (?:insulin|omnipod|glucose|cgm |dexcom|(?:freestyle )?libre )")


def caution_touched(query, warning):
    """The product's caution names a child, a pregnancy or a device the visitor mentions."""
    w = _STORAGE.sub(" ", warning or "")
    # Each message on its own line: "grown" in one must not cancel a child in another.
    said = [t for t in str(query or "").split("\n") if t.strip()]
    return (any(_IN_CAUTION[k].search(w) for t in said for k in kinds(t))
            or "blood sugar" in w.lower() and any(_INSULIN.search(norm(t)) and mentioned(t) for t in said))


# A prescribed treatment the medicine lists in caution_match do not name.
PRESCRIBED_TREATMENT = re.compile(
    r" (?:prescri\w*|medications?|meds |chemo\w*|radiation (?:therapy|treatment)|dialysis|hormone (?:therapy|replacement)|hrt "
    r"|insulin|statins?|blood thinn\w+|warfarin|coumadin|eliquis|apixaban|xarelto|rivaroxaban|plavix|clopidogrel"
    r"|levothyroxine|synthroid|metformin|antidepressants?|ssris? |beta blockers?|immunosuppress\w+)")
_TREATMENT = (r"(?:medications?|medicines?|meds|prescriptions?|treatments?|therapy|therapies|drugs?|pills|"
              r"tablets|doses?|dosage|statins?|insulin|chemo\w*|thinners?|inhalers?|injections?|shots?)")
# A question about stopping, reducing or replacing a treatment, in general too.
STOP_TREATMENT = re.compile(
    r" (?:stop|stopping|stopped|quit|quitting|come off|coming off|get off|getting off|go off|going off|wean|"
    r"weaning|taper|tapering|reduce|reducing|lower|lowering|cut (?:back|down)|cutting (?:back|down)|replace|"
    r"replacing|instead of|switch (?:from|off)|switching (?:from|off)|skip|skipping|discontinue|ditch|drop|"
    r"without|need|needing|less) (?:\w+ ){0,4}" + _TREATMENT + r" ")


def prescriber_applies(turns, medicine_found=False):
    """The visitor is on a prescribed treatment, or asks about stopping, reducing or replacing
    one, in any of `turns` (their messages). medicine_found: caution_match already named a
    medicine in them."""
    if medicine_found:
        return True
    for t in turns or ():
        q = " " + norm(str(t or "")).strip() + " "
        if PRESCRIBED_TREATMENT.search(q) or STOP_TREATMENT.search(q):
            return True
    return False


def prescriber_line(answer):
    """"\\n\\n" and PRESCRIBER, or "" when the answer already ends with it."""
    said = " ".join(str(answer or "").split())
    return "" if not said or said.endswith(PRESCRIBER) else "\n\n" + PRESCRIBER


def line(query, answer):
    """"\\n\\n" and the sentence, or "" when it does not apply or the answer has it."""
    said = " ".join((answer or "").split())
    if not said or SENTENCE in said or names_prescriber(answer) or not mentioned(query or ""):
        return ""
    return "\n\n" + SENTENCE
