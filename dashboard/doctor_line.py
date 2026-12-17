"""The one sentence added to an answer when a visitor mentions a child, a pregnancy or a
medical device (card #1297). Nothing else about the answer changes: Glen, 2026-12-16, on
hiding products for these visitors: "Give the best suggestions."

Asked about a son with an insulin pump, the chat suggested two products and named no
doctor (log 3617). Pure: the app passes its own child and pregnancy check."""
from dashboard.scoped_answers import _YOUNG, _has, norm

SENTENCE = "Please check with your doctor before using any product or device for this."

# Start of a word, so "pacemakers" counts. Worn or implanted, or run at home for a condition.
_DEVICES = ("pacemaker", "pace maker", "defibrillator", "icd ", "insulin pump", "glucose monitor", "cgm ",
            "dexcom", "freestyle libre", "cochlear", "implant", "medical device", "heart device",
            "heart monitor", "loop recorder", "heart valve", "stimulator", "neurostim", "shunt", "stent ",
            "stents ", "cpap", "hearing aid", "feeding tube", "port a cath", "iud ", "metal plate", "metal rod",
            "metal screw", "metal pin", "oxygen concentrator", "omnipod", "nebuli", "ventilator",
            "dialysis", "catheter", "ostomy ", "colostomy", "prosthe", "picc line", "tens unit", "vns ")
_OTHER = ("grandchild", "grandson", "granddaughter", "grandkid", "newborn", "kiddo", "nephew", "niece",
          "trimester", "weeks along", "months along", "im expecting", "i am expecting", "expecting a baby")


def _device(q):
    # "icd " and the like must end the word; the rest may run on.
    return any((" " + d) in q for d in _DEVICES)


def mentioned(text, app_check=lambda t: False):
    q = norm(text)
    return _device(q) or _has(q, _OTHER) or bool(_YOUNG.search(q)) or bool(app_check(text))


def line(query, answer, app_check=lambda t: False):
    """"\\n\\n" and the sentence, or "" when it does not apply or the answer has it."""
    if not (answer or "").strip() or SENTENCE in answer or not mentioned(query or "", app_check):
        return ""
    return "\n\n" + SENTENCE
