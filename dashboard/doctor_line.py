"""The one sentence added to an answer when a visitor mentions a child, a pregnancy or a
medical device (card #1297, approved 2026-12-16). Nothing else about the answer changes:
Glen, on hiding products for these visitors: "Give the best suggestions."

Asked about a son with an insulin pump, the chat suggested two products and named no
doctor (log 3617). A needless sentence costs little; a missing one is the harm. Only the
plain everyday cases are kept out: a parcel, a pet, a grown son, baby aspirin. Pure."""
import re

from dashboard.scoped_answers import norm

SENTENCE = "Please check with your doctor before using any product or device for this."
# Card #1506 (Glen approved 2026-12-23T18:21:03Z): when the visitor asks about someone else,
# the same sentence with one word changed. Read by `asked_for`; `sentence` picks the form.
THEIR_SENTENCE = "Please check with their doctor before using any product or device for this."
# Card #1315 (Glen, 2026-12-22) and card #1430 (approved 2026-12-23): when the visitor is on a
# prescribed treatment, here or in an earlier message, or asks about stopping, reducing or
# replacing one, code adds this line at the very end of the answer, word for word, after
# SENTENCE when that applies too. The model never writes it.
# Card #1457: when the visitor asks for someone else. Glen's exact words; do not paraphrase.
CAREGIVER = ("Please talk with their prescribing doctor before making any changes or additions to their "
             "plan for self-healing. Any change to what the doctor prescribed is for the doctor to decide "
             "with them, or with the person legally able to decide for them.")
PRESCRIBER = ("Please talk with your prescribing doctor before making any changes or additions to your "
              "plan for self-healing. Any change to what they prescribed is for you and your doctor to "
              "decide together.")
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
    r" (?:prescri\w*|chemo\w*|radiation (?:therapy|treatment)|dialysis|hormone (?:therapy|replacement)|hrt "
    r"|insulin (?:pump|shots?|injections?|pens?)|statins?|blood thinn\w+|warfarin|coumadin|eliquis|apixaban|xarelto|rivaroxaban|plavix|clopidogrel"
    r"|levothyroxine|synthroid|metformin|antidepressants?|ssris? |beta blockers?|immunosuppress\w+|gabapentin"
    r"|prednisone|epipen|thyroid (?:hormone|medicine|medication)"
    r"|lexapro|zoloft|prozac|paxil|celexa|wellbutrin|ritalin|adderall|xanax|ativan|klonopin|lipitor|crestor|zocor"
    r"|norvasc|lasix|jardiance|ozempic|wegovy|mounjaro|humira|methotrexate|tamoxifen|lithium"
    # Prescription drug families by their endings: lisinopril, losartan, metoprolol, amlodipine...
    r"|[a-z]{3,}(?:pril|sartan|olol|vastatin|dipine|gliflozin|gliptin|oxetine|azepam|xaban|lukast|thiazide|semide) "
    r"|(?:doctor|dr|physician|cardiologist|oncologist|specialist) (?:\w+ ){0,2}(?:has|had|put|keeps) (?:me|him|her|them|us) (?:on|doing) )")
# Not a prescribed treatment: said to be absent, over the counter, or a condition's name.
_NOT_PRESCRIBED = re.compile(
    r" (?:not|no|never|dont|do not|doesnt|does not|nor|without) (?:\w+ ){0,3}(?:any |other )?(?:prescri\w*|medications?|meds|medicines?|drugs|pills)"
    r"| (?:over the counter|otc) (?:\w+ )?(?:medications?|meds|medicines?|drugs|pills)"
    r"| insulin (?:resistan\w+|sensitiv\w+|levels?|spikes?|response)"
    r"| (?:not|never|no longer) (?:on|taking|take|having|doing|using|had) (?:any )?\w+"
    r"| (?:used to (?:take|be on)|no longer (?:take|on)|years ago (?:i )?(?:took|was on)) (?:\w+ ){0,3}")
# Medicine for a passing complaint, bought over the counter.
_OTC_CONTEXT = re.compile(r" (?:from the (?:pharmacy|drugstore|store)|for (?:a |the )?(?:cold|flu|cough|headache|hangover)) ")
# A general question about a medicine, naming nobody and no combination: "what does insulin do".
_PERSON = re.compile(r" (?:i|im|ive|id|me|my|we|our|us|he|she|they|hes|shes|theyre|him|her|his|their|them|mom|mum|mother|"
                     r"dad|father|son|daughter|child|kid|husband|wife|patient|client|grandma|grandpa|grandmother|"
                     r"grandfather|nana|papa|friend|partner|brother|sister) ")
_TOGETHER = re.compile(r" (?:with|while|alongside|together|interact\w*|combine\w*) ")
# Over the counter or a supplement, right after a stop or dose word: not a prescription.
_NOT_RX_WORD = (r"(?:ibuprofen|advil|motrin|tylenol|acetaminophen|aleve|naproxen|"
                          r"benadryl|claritin|zyrtec|otc|over the counter|vitamin|magnesium|melatonin|supplements?|"
                          r"herbs?|zinc|fish oil|probiotics?|turmeric|iron|calcium)\b")
_NOT_RX_IN = re.compile(r" " + _NOT_RX_WORD)
_NOT_RX_AFTER = re.compile(r"(?:of |for |on )(?:\w+ )?" + _NOT_RX_WORD)


def general_question(q):
    """q is normalised and space-padded."""
    return not _PERSON.search(q) and not _TOGETHER.search(q)
# Someone's own prescribed treatment, not the word in general ("what medications interact").
_OWN = r"(?:my|his|her|their|your|our|the|these|those|this|that|its) (?:\w+ ){0,2}"
_TREATMENT = (r"(?:" + _OWN + r"(?:medications?|medicines?|meds|prescriptions?|treatments?|therapy|drugs?|pills|tablets|"
              r"doses?|dosage|hormones?|inhalers?|injections?|shots?|insulin|statins?|thinners?|chemo\w*)"
              r"|medications?|meds|prescriptions?|statins?|insulin|chemo\w*|blood thinners?|dialysis|radiation\w*|"
              r"transfusions?|oxygen)")
# A question about stopping, reducing, changing or replacing a treatment, in general too.
STOP_TREATMENT = re.compile(
    r" (?:stop|stopping|stopped|quit|quitting|come off|coming off|get off|getting off|go off|going off|wean|"
    r"weaning|taper|tapering|reduce|reducing|lower|lowering|cut (?:back|down)(?: on)?|cutting (?:back|down)(?: on)?|"
    r"replace|replacing|instead of|switch (?:from|off)|switching (?:from|off)|skip|skipping|discontinue|ditch|"
    r"drop|keep taking|keep using|still need|need to take|halve|halving|double|doubling|increase|increasing|"
    r"change|changing|adjust|adjusting|miss|missing|delay|delaying|pause|pausing) (?:\w+ ){0,3}" + _TREATMENT + r" ")
# On or taking a medicine of some kind: "I'm on thyroid medicine", "I take blood pressure pills".
_ON_MEDICINE = re.compile(
    r" (?:im on|i am on|on|take|takes|taking|uses|using|use|prescribed) (?:my |his |her |a |an |some )?(?:\w+ ){0,2}"
    r"(?:medications?|medicines?|meds|pills|tablets|hormone|inhalers?|epipen|injections?|insulin|steroids?) ")
# Someone's own medicine, named by what it is for: "my blood pressure pills".
_OWN_MEDICINE = re.compile(r" (?:my|his|her|their|our) (?:\w+ ){0,2}(?:medications?|medicines?|meds|pills|prescriptions?) ")
# Past use, or a supplement: not a prescribed treatment now.
_NOT_NOW = re.compile(r" (?:used to (?:take|be on)|stopped taking|no longer (?:take|on)|years ago|in the past) "
                      r"| (?:\w+ ){0,2}(?:vitamin|magnesium|melatonin|supplements?|herbs?|zinc|fish oil|probiotics?|"
                      r"turmeric|vitamin [a-z0-9]+) ")


# Clinical, 23 Dec: any question about stopping, reducing, quitting, coming off, halving or
# replacing a treatment always gets a line, whatever the drug and whoever takes it.
_STOP_ANY = re.compile(
    r" (?:stop|stopping|quit|quitting|come off|coming off|get off|go off|wean|weaning|taper|tapering|reduce|"
    r"reducing|cut (?:back|down)(?: on)?|halve|halving|replace|replacing|discontinue|discontinuing|skip|skipping|"
    r"instead of) (?:\w+ ){0,4}?(?:treatments?|therapy|therapies|medications?|medicines?|meds|prescriptions?|"
    r"drugs?|pills|tablets|doses?|dosage|chemo\w*|dialysis|radiation\w*|insulin|statins?|inhalers?|injections?|"
    r"blood thinners?|hormones?|"
    # Clinical, 23 Dec: daily low-dose aspirin is prescribed treatment after a stent, so a stop
    # or a reduction of any aspirin gets the line. Taking it for a headache does not.
    r"(?:(?:baby|low dose|low-dose|daily|81 ?mg|81 milligram) )?aspirins?)\b")


def stop_question(q):
    """q normalised and space-padded. Over-the-counter and supplement stops do not count."""
    m = _STOP_ANY.search(q)
    return bool(m) and not (_NOT_RX_IN.search(m.group(0)) or _NOT_RX_AFTER.match(q[m.end():].lstrip() + " "))


def prescriber_applies(turns, medicine_found=False):
    """The visitor is on a prescribed treatment, or asks about stopping, reducing or replacing
    one, in any of `turns` (their messages). medicine_found: caution_match already named a
    medicine in them."""
    if medicine_found:
        return True
    for t in turns or ():
        q = " " + norm(str(t or "")).strip() + " "
        if stop_question(q):
            return True
        m = STOP_TREATMENT.search(q)
        if m and not (_NOT_RX_IN.search(m.group(0)) or _NOT_RX_AFTER.match(q[m.end():])):
            return True
        if _NOT_NOW.search(q):
            rest = _NOT_NOW.sub(" ", _NOT_PRESCRIBED.sub(" ", q))
            if not (PRESCRIBED_TREATMENT.search(rest) or _OWN_MEDICINE.search(rest)):
                continue
        q = _NOT_PRESCRIBED.sub(" ", q)
        if general_question(q):
            continue
        if PRESCRIBED_TREATMENT.search(q) or _OWN_MEDICINE.search(q):
            return True
        if _ON_MEDICINE.search(q) and not _OTC_CONTEXT.search(q):
            return True
    return False


# Asking for someone else (card #1457): a relative, friend or patient, or he, she or they.
_REL = (r"(?:son|daughter|child|children|kids?|baby|babies|boy|girl|toddler|infant|teen\w*|"
        r"mom|moms|mother|mothers|mum|mums|dad|dads|father|fathers|parents?|husband|husbands|wife|wifes|spouse|"
        r"partner|partners|boyfriend|girlfriend|fiance\w*|grandma|grandmother|grandpa|grandfather|grandson|"
        r"granddaughter|grandchild\w*|nana|papa|brother|sister|sibling|aunt|uncle|niece|nephew|cousin|friend|"
        r"neighbou?r|patient|client|relative|loved one|\d+ (?:year|yr|month)s? old)")
_OTHER = re.compile(
    r" (?:my|our|a|his|her|their) (?:\w+ )?" + _REL + r"s? "
    r"| (?:grandma|grandpa|nana|papa|mom|mum|dad|mother|father) (?:is|s|has|takes?|uses?) "
    r"| (?:he|she|they|hes|shes|theyre)(?: is| are| s| re)? (?:\w+ ){0,2}(?:on|takes?|taking|uses?|using|prescribed) "
    r"| for (?:him|her|them) ")
# The visitor's own treatment ("take care of" someone is not taking a medicine).
_SELF = re.compile(
    r" (?:i|im|i am|ive|i have been|i ve) (?:\w+ ){0,2}(?:on|take(?! care)|taking(?! care)|use|using|prescribed|started|stopped) "
    r"| (?:my|me) (?:own )?(?:(?!" + _REL + r" )\w+ )?(?:medications?|medicines?|meds|pills|prescriptions?|insulin|dose|"
    r"chemo\w*|radiation|dialysis|treatment|therapy|doctor|prescribing) ")


_FIRST = re.compile(r" (?:i|im|ive|id|me|my|mine) ")
# A child is someone else, unless the visitor gives their own age ("I am 15", "I'm a 15 year old").
_OWN_AGE = re.compile(r" (?:im|i am|i m) (?:only |just )?(?:a )?(?:[1-9]|1[0-7]) ?(?:y|yr|yrs|year|years|yo)?(?: ?olds?)? ")
# He, she or they: someone else.
# Not "they": "they recommended it" names a recommender, not a patient (review round 2).
_THIRD = re.compile(r" (?:he|she|hes|shes)(?: is| s| has| wears?| uses?| takes?| had| was) | for (?:him|her) "
                    r"| (?:his|her) (?:\w+ )?(?:pacemaker|pump|baby|insulin|cgm|device|monitor|implant|pregnan\w*) ")
# A relative named with no "my": "wife is pregnant", "husband has a pacemaker".
_BARE_REL = re.compile(r"(?:^| )" + _REL + r"(?: is| s| has| have| had| wears?| uses?) ")
# The visitor themselves. "I" as the one giving it to someone else does not count.
_ME = re.compile(r" (?:i|im|i m|ive|i ve|id|i d|me|myself|mine|my own) ")
_GIVER = re.compile(r" (?:can|could|should|may|do|would|will|how (?:do|can|should|much should)|what (?:can|should)) (?:i|we) "
                    r"(?:\w+ ){0,2}?(?:give|giving|get|buy|use it on|use this on|use on|put|start|try it on|try this on) "
                    r"| (?:i|we) (?:want|need|would like|d like) to (?:give|get|buy|start) | i give | i gave | i am giving | im giving "
                    r"| (?:can|could|should|may) (?:i|we) use (?:it |this |these )?(?:for|on|with) "
                    r"| (?:i am|im|i m) (?:asking|writing|inquiring) (?:for|about|on behalf of) ")
# Nursing or an unborn baby is the visitor's, unless a woman is named as nursing.
_HERS = re.compile(r" (?:unborn|nursing|breastfeeding|breast feeding|breastfeed|pregnant with) ")
_HER_NURSING = re.compile(r" (?:she|shes|she is|wife|daughter|sister|partner|girlfriend|mom|mum|mother|daughter in law)"
                          r"(?: is| s)? (?:\w+ )?(?:nursing|breastfeeding|breast feeding|pregnant with) ")


def prescriber_reader(turns, medicine_found=False):
    """Which approved line applies: "self" (card #1430), "other" (card #1457) or "".
    The visitor's own treatment wins when both are named."""
    if not prescriber_applies(turns, medicine_found):
        return ""
    qs = []
    for t in turns or ():
        # "baby aspirin" is a dose, not a baby.
        q = (" " + norm(str(t or "")).strip() + " ").replace(" baby aspirin", " aspirin")
        if prescriber_applies([q]):
            # The clause that names the treatment says whose it is.
            parts = [" " + c.strip() + " " for c in re.split(r" (?:and|but|so|while|because|also) ", q)]
            qs += [c for c in parts if prescriber_applies([c])] or [q]
    qs = qs or [" " + norm(str(t or "")).strip() + " " for t in turns or ()]
    # A tie goes to the client line (clinical, 23 Dec): the visitor who is also the patient
    # is the one who can act. A first-person clause naming no one else is the visitor's own.
    if any(_SELF.search(q) or (_FIRST.search(q) and not _OTHER.search(q)) for q in qs):
        return "self"
    return "other" if any(_OTHER.search(q) for q in qs) else "self"


def prescriber_line(answer, reader="self"):
    """"\\n\\n" and the approved line for this reader, or "" when either line is present."""
    said = " ".join(str(answer or "").replace("**", "").replace("__", "").split())
    # Present already (the model was told not to write it): never a second copy.
    if not said or said.endswith(PRESCRIBER) or said.endswith(CAREGIVER):
        return ""
    return "\n\n" + (CAREGIVER if reader == "other" else PRESCRIBER)


def asked_for(text):
    """Whose child, pregnancy or device the question is about (card #1506): "other" or "self".

    "Other" only when someone else is named and the visitor says nothing of themselves. Any
    "I", "me" or "myself" keeps "self" ("will it hurt my baby, im pregnant", "my dad has a
    pacemaker and so do I"), except as the one giving it ("can I give this to my son").
    Nursing and an unborn baby are the visitor's own, unless she or a named woman is said
    to be nursing. Wrong toward "self" costs the old approved wording; wrong toward "other"
    tells a pregnant visitor her own doctor is someone else's, so the tie goes to "self"."""
    q = " " + norm(str(text or "")).strip() + " "
    if not kinds(q):
        return "self"
    me = _GIVER.sub(" ", q)
    if _ME.search(me) or (_HERS.search(q) and not _HER_NURSING.search(q)):
        return "self"
    named = _OTHER.search(q) or _THIRD.search(q) or _BARE_REL.search(q)
    child = CHILD.search(_GROWN.sub(" ", q)) and not _OWN_AGE.search(q)
    return "other" if named or child else "self"


def sentence(query):
    """Card #1297's sentence in the form for this reader (card #1506)."""
    return THEIR_SENTENCE if asked_for(query) == "other" else SENTENCE


def line(query, answer):
    """"\\n\\n" and the sentence, or "" when it does not apply or the answer has it."""
    said = " ".join((answer or "").split())
    if not said or SENTENCE in said or THEIR_SENTENCE in said or not mentioned(query or ""):
        return ""
    return "\n\n" + sentence(query)
