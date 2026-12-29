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
    `scoped`: a practitioner, client-code or invoice chat, which names no Remedy Match address."""
    query: str
    earlier: tuple
    resolve: Callable
    scoped: bool = False
    products: dict = None
    cautions: Callable = None
    classify: Callable = None
    closing: Callable = None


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
         classify=None, closing=None):
    """The first entry that matches, as a Hit, or None. Never raises: a failure is None,
    and the chat answers as it did before. See Asked for the callables."""
    asked = Asked(_plain(query), tuple(_plain(t) for t in earlier or ()), resolve, scoped,
                  products or {}, cautions, classify, closing)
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
# The pre-filter: broad on purpose. The small model decides.
_OPENING_WORDS = re.compile(
    r"\b(?:open\w*|empt\w*|sprinkl\w*|mix\w*|dissolv\w*|crush\w*|chew\w*|powder\w*|contents?|"
    r"apart|out of|without the capsule|add\w*(?:\s+\S+){0,5}?\s+to|put\w*(?:\s+\S+){0,5}?\s+in(?:to)?)\b",
    re.I)
# Coordinator and knowledge, 2026-12-29: a pregnant visitor never gets Microbiome's
# opening directions.
_PREGNANT = re.compile(r"\b(?:pregnan\w*|expecting|trying to conceive)\b", re.I)

QUESTION = ("Is the visitor asking whether they may open a capsule, or take, mix, sprinkle, "
            "chew, crush or dissolve its contents rather than swallowing it whole?")


def _is_capsule(asked, slug):
    product = (asked.products or {}).get(slug)
    return (capsule_copy.capsule_kind(slug, product) is not None
            or slug in capsule_rule.SIZE4_SLUGS)


def _named(asked, text):
    return list(dict.fromkeys(asked.resolve(text) or []))


@dataclass(frozen=True)
class _Seen:
    slugs: tuple          # every catalogue product named now and in the last three turns
    microbiome: bool      # case 2 applies


def passes_prefilter(asked):
    """An opening word in the question, and a capsule, a pill or a catalogue capsule product
    in it or the last three turns."""
    if not _OPENING_WORDS.search(asked.query):
        return False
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
    caps_now = [s for s in now if _is_capsule(asked, s)]
    caps_before = {s for s in before if _is_capsule(asked, s)}
    pregnant = any(_PREGNANT.search(t) for t in [asked.query, *asked.earlier])
    # Microbiome's directions only when this question names Microbiome and no other capsule
    # product is named in it or in the last three turns. Never by inheritance, never in
    # pregnancy.
    microbiome = caps_now == ["microbiome"] and caps_before <= {"microbiome"} and not pregnant
    return _Seen(tuple(dict.fromkeys(now + before)), microbiome)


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


def capsule_answer(asked, seen):
    case = capsule_case(seen, asked)
    if case == "microbiome":
        body = "\n\n".join((*MICROBIOME, *_cautions(asked, seen.slugs)))
        return "2-microbiome", body + _closing(asked, body, seen.slugs)
    if case == "drcaps" and CASE1_APPROVED:      # pragma: no cover - not approved yet
        raise NotImplementedError("case 1 waits for Glen's approval of its lead-in")
    label = "1-drcaps-as-3" if case == "drcaps" else "3-other"
    # The guard line, the cautions verbatim, today's closing lines, then the contact lines.
    # The practitioner, client-code and invoice chats may name no Remedy Match address, so
    # they get no contact lines.
    body = "\n\n".join((GUARD, *_cautions(asked, seen.slugs)))
    body += _closing(asked, body, seen.slugs)
    return label, "\n\n".join((body, *(() if asked.scoped else CONTACT)))


TABLE = [
    Entry("capsule-opening", asks_about_opening, capsule_answer),
]
