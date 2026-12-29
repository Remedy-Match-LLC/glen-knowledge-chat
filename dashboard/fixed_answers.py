"""Answers code writes whole, with no model call (29 Dec 2026, live fault, logs 4168-4177).

Asked whether a capsule can be opened, the model, fed knowledge-base snippets, kept writing
unsafe or invented sentences: "Yes, you can open Clear the Way", Empty Vegicaps to "fill with
a small amount of Fibrosolve powder yourself", absorption claims, and a source called
"clinical position on capsule integrity". Prompt rules failed, and so did filters that delete
sentences, because they deleted safety text. So for a question in TABLE, code writes the
whole answer and the model is not asked.

TABLE holds named entries. Each has a matcher and an answer builder. The capsule-opening
entry is the first; card 1685 (a dose question with no approved answer) is meant to be the
next. A matcher that is unsure says no, and the chat answers as it did before.

The capsule matcher is two steps (coordinator, 2026-12-29, after regex detection failed to
converge over two review rounds). A broad, cheap word filter, then one small-model question
(app._capsule_open_verdict). Only its "yes" intercepts; "no", an error or a timeout leaves the
question to the ordinary path.

The routes call app._fixed_answer, which also hands a child or a nursing mother back to the
child and nursing gate (case 4): no entry here answers for them.

Capsule texts are copied byte for byte from
knowledge/07 Knowledge-Base/chat-wording/2026-12-29-capsule-opening-answers.md
(md5 2a1aa22b755d87c3cdac835d9193f2e8). tests/fixtures/capsule_opening_answers.source.md is
a committed copy of those bytes; tests/test_fixed_answers_capsule.py hashes it and extracts
the texts from it.

Each question and earlier turn is normalised once (_plain: HTML decoded, markup gone, quotes
made plain). Product recognition and the caution lookup both read the slugs found in that
one text, so they cannot disagree.
"""
import html
import re
from dataclasses import dataclass
from typing import Callable

from dashboard import capsule_copy, capsule_rule

SOURCE_MD5 = "2a1aa22b755d87c3cdac835d9193f2e8"

# Case 2: Microbiome's approved pinned directions, verbatim and alone (spec lines 30 and 32).
MICROBIOME = (
    "It is beneficial to open the capsule and take a small amount of the powder straight into your mouth.",
    "Then close the capsule and swallow it, so the rest of the powder reaches your intestines.",
)
# Case 3: the guard line (spec line 36), then card 1643's two contact lines (lines 40 and 42).
GUARD = "Please ask us before you open a capsule."
CONTACT = (
    "To reach Dr. Glen's team, email support@remedymatch.com.",
    "If you would rather talk, or get no reply, call our office at (808) 217-9647 (Hawai'i time).",
)

# Case 1 (an adult asking about a DRcaps product) has a new lead-in that Glen has not
# approved. Until he does, case 1 serves case 3's answer. No case 1 text is held here.
CASE1_APPROVED = False


@dataclass(frozen=True)
class Asked:
    """One question, as the matchers see it, normalised once by _plain.
    `resolve(text)`: the catalogue slugs a text names (the gate's whole-catalogue lookup).
    `classify(turns)`: the small model's verdict on the last turn, True, False or None.
    `cautions(slugs)`: the caution paragraphs for those products.
    `closing(text, slugs)`: the closing lines today's path adds (app._closing_lines).
    `scoped`: a practitioner, client-code or invoice chat, which names no Remedy Match address.
    `known`: catalogue slugs the route already knows the visitor has or is looking at (the
    concierge's purchase, the portal protocol, an invoice's lines). Their cautions are given.
    `before_closing`: a line the route puts before the closing lines, as its ordinary path
    does (the portal's warning-sign line)."""
    query: str
    earlier: tuple
    resolve: Callable
    scoped: bool = False
    products: dict = None
    cautions: Callable = None
    classify: Callable = None
    closing: Callable = None
    known: tuple = ()
    before_closing: str = ""


@dataclass(frozen=True)
class Entry:
    """`matches(asked)` gives a truthy state when the entry answers, else a falsy one;
    `answer(asked, state)` gives (case label, text)."""
    name: str
    matches: Callable
    answer: Callable


@dataclass(frozen=True)
class Hit:
    name: str
    case: str
    text: str
    slugs: tuple = ()


def _plain(text):
    """The one normalised form of a text: HTML decoded ("&#70;ibrosolve" is "Fibrosolve"),
    links and markup gone, curly quotes made plain, contractions closed up ("can't" is
    "cant"), spaces collapsed. Case is kept: a one-word product name needs its capital."""
    s = html.unescape(str(text or "")).replace("’", "'").replace("‘", "'")
    s = re.sub(r"\]\([^)]*\)", "]", s)
    s = re.sub(r"[*_`#>\[\]]+", " ", s)
    s = re.sub(r"(?<=\w)'(?=t\b)", "", s)
    return re.sub(r"\s+", " ", s).strip()


def find(query, earlier=(), resolve=lambda text: [], scoped=False, products=None, cautions=None,
         classify=None, closing=None, known=(), before_closing=""):
    """The first entry that matches, as a Hit, or None. Never raises: a failure is None,
    and the chat answers as it did before. See Asked for the callables."""
    asked = Asked(_plain(query), tuple(_plain(t) for t in earlier or ()), resolve, scoped,
                  products or {}, cautions, classify, closing,
                  tuple(dict.fromkeys(s for s in known or () if s)), before_closing or "")
    for entry in TABLE:
        try:
            state = entry.matches(asked)
            if state:
                case, text = entry.answer(asked, state)
                if text:
                    return Hit(entry.name, case, text, tuple(getattr(state, "slugs", ()) or ()))
        except Exception as e:  # noqa: BLE001 - never break chat
            print(f"[fixed-answer] {entry.name} skipped: {e!r}", flush=True)
    return None


# ---- Capsule opening ------------------------------------------------------------------------

_CAP = r"(?:capsules?|caps|vegicaps?|softgels?|gel ?caps?|pills?|tablets?)"
_CAPWORD = re.compile(r"\b" + _CAP + r"\b", re.I)
# The pre-filter: broad on purpose, with word boundaries ("add" is never "address"). The
# small model decides.
_OPENING_WORDS = re.compile(
    r"\b(?:open\w*|empt\w*|sprinkl\w*|mix\w*|dissolv\w*|crush\w*|chew\w*|powder\w*|contents?|apart|"
    r"out of (?:the |a |one |my |its |their |each )?" + _CAP + r"|without the capsule|together with|"
    r"add(?:s|ed|ing)?(?:\s+\S+){0,5}?\s+to|"
    # "put … in" only when what is put is a powder, the contents or a capsule.
    r"put(?:s|ting)?\s+(?:(?:the|a|some|my|its|that|this|one|all|\w+'s)\s+)?(?:\w+\s+){0,2}?"
    r"(?:powder|contents?|" + _CAP + r")(?:\s+\S+){0,4}?\s+in(?:to)?)\b",
    re.I)

QUESTION = ("Is the visitor asking whether they may open a capsule, or take, mix, sprinkle, "
            "chew, crush or dissolve its contents rather than swallowing it whole?")

# ---- Case 2, Microbiome: an allow list (second-model review, 2026-12-29) ---------------
# The current question must be one of these shapes and nothing else. Any extra word ("and
# amoxicillin", "for my hamster", "the product from my pharmacy") fails, and the guard
# answer is given.
_FOODS = (r"(?:water|juice|food|smoothie|yogurt|yoghurt|applesauce|apple sauce|oatmeal|milk|"
          r"porridge|cereal|kefir|pudding|honey)")
MICROBIOME_TEMPLATE = re.compile(
    r"(?:(?:hi|hello|hey|aloha|(?:dear )?dr\.? glen)[,!.]?\s+)?"
    r"(?:(?:can|may|should|could) (?:i|we)|is it (?:ok|okay|safe|alright|fine) to|how do (?:i|we))\s+"
    r"(?:open|empty|pull apart|sprinkle|mix|dissolve)\s+"
    r"(?:(?:the|my|your|a|one)\s+)?microbiome(?:\s+capsules?)?"
    r"(?:,?\s+(?:and\s+)?(?:sprinkle|mix|put|stir)(?:\s+(?:it|them|the powder|the contents))?)?"
    r"(?:\s+(?:in|into|on|onto|with)\s+(?:(?:a|an|some|my)\s+)?" + _FOODS + r")?"
    r"\s*[?.]?")


def microbiome_template(question):
    """The whole question, case-insensitive and trimmed, fits the template."""
    q = re.sub(r"\s+", " ", str(question or "")).strip().lower()
    return bool(MICROBIOME_TEMPLATE.fullmatch(q))


_MICROBIOME_PHRASE = re.compile(
    r"\b(?:the\s+|your\s+|these\s+|those\s+|my\s+)?microbiome\s+(?:capsules?|caps)\b", re.I)
# What, in the last three turns, could be the capsule meant instead.
_SOMETHING_ELSE = re.compile(
    r"\b(?:" + _CAP[3:-1] + r"|medicines?|medications?|meds|drugs?|antibiotics?|"
    r"probiotics?|prescriptions?|prescribed|rx|supplements?|vitamins?|other|another|both|either)\b",
    re.I)
_ANIMAL = re.compile(
    r"\b(?:dogs?|doggy|pupp(?:y|ies)|pups?|cats?|kitt(?:en|ens|y)|pets?|horses?|ponies|pony|"
    r"foals?|birds?|parrots?|rabbits?|bunn(?:y|ies)|goats?|cows?|calf|calves|sheep|pigs?|"
    r"chickens?|hens?|ducks?|hamsters?|gerbils?|guinea pigs?|ferrets?|mice|mouse|rats?|"
    r"chinchillas?|hedgehogs?|lizards?|reptiles?|snakes?|turtles?|tortoises?|fish|livestock|"
    r"animals?|vets?|veterinar\w*|canine|feline|equine)\b", re.I)


_CONCEIVING = re.compile(r"\btrying to (?:conceive|get pregnant|have a baby)\b", re.I)


def _pregnant(text):
    """The detector today's closing-line code uses (dashboard/doctor_line.py), plus trying to
    conceive, which the coordinator named in the round before and that detector does not see."""
    from dashboard import doctor_line
    return "pregnancy" in doctor_line.kinds(text) or bool(_CONCEIVING.search(text))


def microbiome_alone(asked, now, before):
    """Microbiome's own directions apply: the question fits MICROBIOME_TEMPLATE, nothing in
    the last three turns or the route could be the capsule meant, she is not pregnant, and
    no animal is involved. When unsure, False, and the guard answer is given."""
    q = asked.query
    if not microbiome_template(q):
        return False
    recent = [q, *asked.earlier[-3:]]
    if any(s != "microbiome" for s in [*now, *before, *asked.known]):
        return False
    if any(_SOMETHING_ELSE.search(_MICROBIOME_PHRASE.sub(" ", t)) for t in asked.earlier[-3:]):
        return False
    if any(_pregnant(t) for t in [q, *asked.earlier]):
        return False
    return not any(_ANIMAL.search(t) for t in recent)


def _is_capsule(asked, slug):
    product = (asked.products or {}).get(slug)
    return (capsule_copy.capsule_kind(slug, product) is not None
            or slug in capsule_rule.SIZE4_SLUGS)


def _named(asked, text):
    return list(dict.fromkeys(asked.resolve(text) or []))


@dataclass(frozen=True)
class _Seen:
    slugs: tuple          # every catalogue product named now, in the last three turns, or known
    microbiome: bool      # case 2 applies


def passes_prefilter(asked):
    """An opening word in the question, and a capsule, a pill or a catalogue capsule product
    in it, the last three turns or what the route knows."""
    if not _OPENING_WORDS.search(asked.query):
        return False
    if any(_is_capsule(asked, s) for s in asked.known):
        return True
    for t in [asked.query, *asked.earlier[-3:]]:
        if _CAPWORD.search(t) or any(_is_capsule(asked, s) for s in _named(asked, t)):
            return True
    return False


def asks_about_opening(asked):
    """A _Seen when the small model says yes, else None."""
    if not passes_prefilter(asked) or not asked.classify:
        return None
    if asked.classify([*asked.earlier[-3:], asked.query]) is not True:
        return None
    now = _named(asked, asked.query)
    before = [s for t in asked.earlier[-3:] for s in _named(asked, t)]
    microbiome = microbiome_alone(asked, now, before)
    slugs = list(dict.fromkeys([*now, *before, *asked.known, *(["microbiome"] if microbiome else [])]))
    return _Seen(tuple(slugs), microbiome)


def capsule_case(seen, asked):
    """"microbiome" (case 2), "drcaps" (case 1) or "other" (case 3)."""
    if seen.microbiome:
        return "microbiome"
    caps = [s for s in seen.slugs if _is_capsule(asked, s)]
    if caps and all(s in capsule_rule.SIZE4_SLUGS for s in caps):
        return "drcaps"
    return "other"


def _cautions(asked, slugs):
    """The caution paragraphs for the products named. A failed read raises, so the entry is
    skipped and the chat answers the ordinary way: a caution is never silently lost."""
    return list(asked.cautions(list(slugs)) or []) if asked.cautions else []


def _closing(asked, text, slugs):
    """Today's closing lines over the answer, given its products: bleeding cautions, the
    prescriber line and the like. A caution already in the text is not added again."""
    return asked.closing(text, list(slugs)) if asked.closing else ""


def _before_closing(asked):
    return "\n\n" + asked.before_closing if asked.before_closing else ""


def capsule_answer(asked, seen):
    case = capsule_case(seen, asked)
    if case == "microbiome":
        body = "\n\n".join((*MICROBIOME, *_cautions(asked, seen.slugs)))
        tail = _closing(asked, body, seen.slugs)
        # Today's closing-line code saw a medicine, a condition or a caution subject in what
        # the visitor said ("I take amoxicillin"). A word list cannot be complete, and that
        # code is the one that already reads for them, so its finding sends the guard answer.
        if not tail:
            return "2-microbiome", body + _before_closing(asked)
        case = "other"
    if case == "drcaps" and CASE1_APPROVED:      # pragma: no cover - not approved yet
        raise NotImplementedError("case 1 waits for Glen's approval of its lead-in")
    label = "1-drcaps-as-3" if case == "drcaps" else "3-other"
    # The guard line, the cautions verbatim, today's closing lines, then the contact lines.
    # The practitioner, client-code and invoice chats may name no Remedy Match address, so
    # they get no contact lines.
    body = "\n\n".join((GUARD, *_cautions(asked, seen.slugs)))
    body += _before_closing(asked) + _closing(asked, body, seen.slugs)
    return label, "\n\n".join((body, *(() if asked.scoped else CONTACT)))


TABLE = [
    Entry("capsule-opening", asks_about_opening, capsule_answer),
]
