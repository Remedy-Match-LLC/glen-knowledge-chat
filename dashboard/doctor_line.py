"""The one sentence added to an answer when a visitor mentions a child, a pregnancy or a
medical device (card #1297, approved 2026-12-16). Nothing else about the answer changes:
Glen, on hiding products for these visitors: "Give the best suggestions."

Asked about a son with an insulin pump, the chat suggested two products and named no
doctor (log 3617). A needless sentence costs little; a missing one is the harm. Only the
plain everyday cases are kept out: a parcel, a pet, a grown son, baby aspirin. Pure."""
import re

from dashboard.scoped_answers import norm

SENTENCE = "Please check with your doctor before using any product or device for this."

# Worn, implanted, or run at home for a condition. Read on norm(text): words, no marks.
DEVICE = re.compile(
    r" (?:pace ?maker|pacer |pacers |pace ?makers|defibrillator|icd |insulin pump|omnipod|"
    r"(?:wear|wears|wearing|on|has|have|with|uses?|using) (?:a |an |my |his |her |the )?pumps? (?!up|iron)|"
    r"(?:glucose|heart|holter) (?:monitor|sensor)|cgm |dexcom|(?:freestyle )?libre |cochlear|(?<!dental )implant|"
    r"medical device|heart device|nerve device|loop recorder|(?:heart|artificial|mechanical) valve|"
    r"(?:nerve|spinal|spine|cord|brain|bladder|vagus|vagal|sacral|gastric|electrical) stimulator|neurostim|"
    r"dbs |vns |shunt|stents? |cpap|bipap|hearing aid|feeding tube|port a cath|picc line|iuds? |"
    r"(?:metal|titanium|steel|surgical) (?:plate|rod|pin|screw|clip|implant)|(?:plates?|rods?|pins?|screws?) in my |"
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
    rf"| (?:im|i am|shes|hes|she is|he is|who is|whos) {_UNDER} (?=(?:and|with|what|can|but|is|has|who|so)\b|$)"
    rf"| {_UNDER} ?(?:y|yr|yrs|year|years|yo|m|mo|mos|month|months|week|weeks) ?(?:o|old|of age) |"
    rf" {_UNDER} ?yo ")
_GROWN = re.compile(
    r" (?:baby|low dose) aspirin | (?:no|without|never had|dont have) (?:any )?(?:kids|children) "
    r"| (?:kids|children|sons?|daughters?) (?:is |are |have |has )?(?:all )?(?:grown|adults?|moved out) "
    r"| (?:sons?|daughters?|nephews?|nieces?|grandsons?|granddaughters?) (?:who )?(?:is |are |turned |just turned |whos )?(?:1[89]|[2-9]\d) (?:years? old )?"
    r"| (?:1[89]|[2-9]\d) ?(?:yr|year|years)s? old (?:sons?|daughters?|nephews?|nieces?|grandsons?|granddaughters?) "
    r"| my (?:sons?|daughters?|kids|children) (?:bought|gave|told|sent|recommended|suggested|found|ordered|said) "
    rf"| {_UNDER} (?:yr|year|month|week)s? old (?:\w+ )?(?:dogs?|cats?|pups?|puppy|kittens?|horses?|bottles?|jars?|pets?|"
    r"injury|scar|surgery|car|house|product|supplement|prescription|order|invoice|wound|problem|stain) ")


def mentioned(text):
    q = norm(text)
    return bool(DEVICE.search(q) or PREGNANT.search(_PARCEL.sub(" ", q)) or CHILD.search(_GROWN.sub(" ", q)))


def line(query, answer):
    """"\\n\\n" and the sentence, or "" when it does not apply or the answer has it."""
    if not (answer or "").strip() or SENTENCE in " ".join(answer.split()) or not mentioned(query or ""):
        return ""
    return "\n\n" + SENTENCE
