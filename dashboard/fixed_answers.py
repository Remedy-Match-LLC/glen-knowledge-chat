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

The routes call app._fixed_answer, which also hands a child or a nursing mother back to the
child and nursing gate (case 4): no entry here answers for them.

Capsule texts are copied byte for byte from
knowledge/07 Knowledge-Base/chat-wording/2026-12-29-capsule-opening-answers.md
(md5 2a1aa22b755d87c3cdac835d9193f2e8). tests/fixtures/capsule_opening_answers.json holds
the same texts and that md5, and tests/test_fixed_answers_capsule.py compares them.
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
    """One question, as the matchers see it. `resolve(text)` gives the catalogue slugs a
    text names, through the app's own product resolver. `scoped` is a practitioner, client
    or invoice chat, which may name no Remedy Match address."""
    query: str
    earlier: tuple
    resolve: Callable
    scoped: bool = False
    products: dict = None
    cautions: Callable = None


@dataclass(frozen=True)
class Entry:
    name: str
    matches: Callable
    answer: Callable


@dataclass(frozen=True)
class Hit:
    name: str
    case: str
    text: str


def find(query, earlier=(), resolve=lambda text: [], scoped=False, products=None, cautions=None):
    """The first entry that matches, as a Hit, or None. Never raises: a failure is None,
    and the chat answers as it did before. `products` is the catalogue, {slug: product}.
    `cautions()` gives the caution paragraphs the chat would have served for the products
    named, verbatim and in the code-written form; an entry never drops one."""
    asked = Asked(str(query or ""), tuple(str(t or "") for t in earlier or ()), resolve, scoped,
                  products or {}, cautions)
    for entry in TABLE:
        try:
            if entry.matches(asked):
                case, text = entry.answer(asked)
                if text:
                    return Hit(entry.name, case, text)
        except Exception as e:  # noqa: BLE001 - never break chat
            print(f"[fixed-answer] {entry.name} skipped: {e!r}", flush=True)
    return None


# ---- Capsule opening ------------------------------------------------------------------------

_CAP = r"(?:capsules?|caps|vegicaps?|softgels?|gel ?caps?|pills?)"
# Not "Empty Vegicaps Size 4" or a "capsule filling machine": those are products.
_CAPWORD = re.compile(r"(?<!empty )\b" + _CAP + r"\b(?!\s+(?:filling|machine))", re.I)
# What an opening verb is about when it is not a capsule: "open my account".
_NOT_A_CAPSULE = re.compile(
    r"^(?:(?:the|a|an|my|your|our|this|that|new|online|free|another)\s+){0,2}"
    r"(?:account|accounts|page|pages|link|links|site|website|store|shop|portal|cart|basket|"
    r"order|orders|email|emails|mail|message|app|file|files|pdf|attachment|door|window|"
    r"bottle|bottles|jar|jars|lid|lids|box|boxes|package|packet|parcel|tab|tabs|chat|form|"
    r"course|video|ticket|session|report|invoice|mind|heart|eyes?|mouth|on|at|until|till|"
    r"tomorrow|today|now|hours?|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.I)
_PRONOUN = re.compile(r"^(?:it|them|one|this|that|these|those|each|both)\b", re.I)
# The opening verbs. The words after one say what is opened.
_OPEN = re.compile(
    r"\b(?P<verb>open|opens|opened|opening|empty|empties|emptied|emptying|split|splits|splitting|"
    r"(?:break|breaking|crack|cracking|cut|cutting|pop|popping|twist|twisting)\s+open)\b\s*"
    r"(?P<obj>[^.?!,;:\n]*)", re.I)
_ASKS = [
    # "can they be opened", "is it safe to open", "ok to empty"
    re.compile(r"\b(?:be|been|being|get|gets)\s+(?:opened|emptied|split|pulled apart|broken open)\b", re.I),
    re.compile(r"\b(?:ok|okay|fine|safe|alright|all right|possible|allowed|good|bad|better)\s+"
               r"(?:idea\s+)?to\s+(?:open|empty|split)\b", re.I),
    # "pull apart", "pull the capsule apart", "twist it apart", "separate the halves"
    re.compile(r"\b(?:pull|pulls|pulled|pulling|twist|twists|twisting|break|breaking)\s+"
               r"(?:\S+\s+){0,3}?apart\b", re.I),
    re.compile(r"\bseparat\w*\s+(?:\S+\s+){0,3}?(?:halves|two parts|two pieces)\b", re.I),
    # "sprinkle", "mix the powder into", "stir it into juice", "put the contents in"
    re.compile(r"\bsprinkl\w*", re.I),
    re.compile(r"\b(?:mix|mixes|mixing|stir|stirs|stirring|dissolve|dissolving|blend|blending|"
               r"put|putting|add|adding|pour|pouring|empty|emptying|tip|tipping|shake|shaking)\s+"
               r"(?:\S+\s+){0,3}?(?:powder|contents|it|them)\s+"
               r"(?:in|into|on|onto|over|with|out)\b", re.I),
    re.compile(r"\b(?:powder|contents)\s+(?:inside|out of|from|in)\b", re.I),
    re.compile(r"\b(?:take|taking|use|using|eat|eating|swallow|swallowing|get|getting)\s+"
               r"(?:just\s+|only\s+)?(?:the\s+)?(?:powder|contents)\b", re.I),
    # "Can't swallow capsules" on its own is not an opening intent: it goes the ordinary way,
    # which keeps the swallowing-technique answer (coordinator, 2026-12-29).
]


def _plain(text):
    """The text with markup gone, curly quotes made plain and contractions closed up
    ("can't" is "cant"). Case is kept: a one-word product name needs its capital."""
    s = html.unescape(str(text or "")).replace("’", "'").replace("‘", "'")
    s = re.sub(r"\]\([^)]*\)", "]", s)
    s = re.sub(r"[*_`#>\[\]]+", " ", s)
    s = re.sub(r"(?<=\w)'(?=t\b)", "", s)
    return re.sub(r"\s+", " ", s)


# "Empty" is a verb only with one of these after it: "Empty Vegicaps Size 4" is a product.
_EMPTY_OBJ = re.compile(r"^(?:the|a|an|one|my|your|its|their|this|these|those|it|them|each|out|"
                        r"some|all|half|both)\b", re.I)


def _is_capsule(asked, slug):
    product = (asked.products or {}).get(slug)
    return (capsule_copy.capsule_kind(slug, product) is not None
            or slug in capsule_rule.SIZE4_SLUGS)


def _subject(asked):
    """The slugs this question is about: those the question names, else those of the latest
    earlier turn that names any (the last three turns only)."""
    named = list(dict.fromkeys(asked.resolve(_plain(asked.query)) or []))
    if named:
        return named, True
    for turn in reversed(asked.earlier[-3:]):
        named = list(dict.fromkeys(asked.resolve(_plain(turn)) or []))
        if named:
            return named, False
    return [], False


def _opens_a_capsule(verb, obj, asked, anchored):
    """The words after an opening verb name a capsule, a capsule product, or a pronoun for
    one. "open my account" and "the store opens at nine" do not."""
    obj = obj.strip()
    if not obj or _NOT_A_CAPSULE.match(obj):
        return False
    if verb.lower().startswith("empt") and not _EMPTY_OBJ.match(obj):
        return False
    words = obj.split()
    window = " ".join(words[:6])
    if _CAPWORD.search(window):
        return True
    if _PRONOUN.match(window):
        return anchored
    return any(_is_capsule(asked, s) for s in (asked.resolve(window) or []))


def asks_about_opening(asked):
    """The visitor asks about opening a capsule or taking what is inside one. Not being able
    to swallow one is not enough on its own. A capsule must be in sight: a capsule word in
    this message or the three before it, or a capsule product named. Unsure is no."""
    q = _plain(asked.query)
    said = " ".join([*(_plain(t) for t in asked.earlier[-3:]), q])
    slugs, _ = _subject(asked)
    anchored = bool(_CAPWORD.search(said)) or any(_is_capsule(asked, s) for s in slugs)
    if any(_opens_a_capsule(m.group("verb"), m.group("obj"), asked, anchored) for m in _OPEN.finditer(q)):
        return True
    return anchored and any(p.search(q) for p in _ASKS)


def capsule_case(asked):
    """"microbiome" (case 2), "drcaps" (case 1) or "other" (case 3)."""
    slugs, _ = _subject(asked)
    if slugs == ["microbiome"]:
        return "microbiome"
    if slugs and all(s in capsule_rule.SIZE4_SLUGS for s in slugs):
        return "drcaps"
    return "other"


def _cautions(asked):
    """The caution paragraphs for the products named. A failed read raises, so the entry
    is skipped and the chat answers the ordinary way: a caution is never silently lost."""
    return list(asked.cautions() or []) if asked.cautions else []


def capsule_answer(asked):
    case = capsule_case(asked)
    if case == "microbiome":
        return "2-microbiome", "\n\n".join((*MICROBIOME, *_cautions(asked)))
    if case == "drcaps" and CASE1_APPROVED:      # pragma: no cover - not approved yet
        raise NotImplementedError("case 1 waits for Glen's approval of its lead-in")
    label = "1-drcaps-as-3" if case == "drcaps" else "3-other"
    # Never drop a caution (coordinator, 2026-12-29): after the guard line, before the
    # contact lines. The practitioner, client and invoice chats may name no Remedy Match
    # address, so they get no contact lines.
    return label, "\n\n".join((GUARD, *_cautions(asked), *(() if asked.scoped else CONTACT)))


TABLE = [
    Entry("capsule-opening", asks_about_opening, capsule_answer),
]
