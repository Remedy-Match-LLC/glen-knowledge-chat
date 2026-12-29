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
    """One question, as the matchers see it, normalised once by _plain. `resolve(text)`
    gives the catalogue slugs a text names, through the app's own product resolver.
    `cautions(slugs)` gives the caution paragraphs for those slugs. `scoped` is a
    practitioner, client-code or invoice chat, which may name no Remedy Match address."""
    query: str
    earlier: tuple
    resolve: Callable
    scoped: bool = False
    products: dict = None
    cautions: Callable = None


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


def find(query, earlier=(), resolve=lambda text: [], scoped=False, products=None, cautions=None):
    """The first entry that matches, as a Hit, or None. Never raises: a failure is None,
    and the chat answers as it did before. `products` is the catalogue, {slug: product}.
    `cautions(slugs)` gives the caution paragraphs the chat would have served for those
    products, verbatim and in the code-written form; an entry never drops one."""
    asked = Asked(_plain(query), tuple(_plain(t) for t in earlier or ()), resolve, scoped,
                  products or {}, cautions)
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
#
# The detector looks for an opening act: a verb (open, empty, split, pull apart, mix, sprinkle,
# dissolve, take ... out) and what it acts on. The object decides, so "open an account" and
# "sprinkle salt" never count, whatever was said before. An object is one of:
#   product  - it names a catalogue capsule product ("Clear the Way", "the Fibrosolve capsule")
#   bare     - a capsule with nothing else said about it ("the capsules", "a capsule")
#   pronoun  - "it", "them", "these", or the bare contents ("the powder") of one
#   own      - a capsule of its own the catalogue does not know ("my prescription antibiotic
#              capsules", "my capsules from the pharmacy"): unsure, so the chat answers as before
# The product a bare or pronoun object is about may come from the last three turns. An own
# object never inherits one.

_CAP = r"(?:capsules?|caps|vegicaps?|softgels?|gel ?caps?|pills?)"
# Not "Empty Vegicaps Size 4" or a "capsule filling machine": those are products.
_CAPWORD = re.compile(r"(?<!empty )\b" + _CAP + r"\b(?!\s+(?:filling|machine))", re.I)
_CONTENTS = re.compile(r"^(?:(?:some|a little|a bit|half|part|all|most)\s+of\s+)?(?:the\s+|its\s+|their\s+)?"
                       r"(?:powder|contents|content|what is inside|whats inside|what's inside|"
                       r"stuff inside)\b", re.I)
_DET = {"the", "a", "an", "my", "your", "our", "these", "those", "this", "that", "one", "of",
        "each", "some", "all", "both", "half", "its", "their", "his", "her", "two", "few"}
# What an opening verb acts on when it is not a capsule: "open my account".
_NOT_A_CAPSULE = re.compile(
    r"^(?:(?:the|a|an|my|your|our|this|that|new|online|free|another|some)\s+){0,2}"
    r"(?:account|accounts|page|pages|link|links|site|website|store|shop|portal|cart|basket|"
    r"order|orders|email|emails|mail|message|app|file|files|pdf|attachment|door|window|"
    r"bottle|bottles|jar|jars|lid|lids|box|boxes|package|packet|parcel|tab|tabs|chat|form|"
    r"course|video|ticket|session|report|invoice|mind|heart|eyes?|mouth|on|at|until|till|"
    r"tomorrow|today|now|hours?|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    re.I)
_PRONOUN = re.compile(r"^(?:it|them|they|these|those|this|that|one|each|both)\b", re.I)
# After a capsule word, these start a phrase that makes it a capsule of its own.
_OWN_TAIL = re.compile(r"^(?:from|that|which|prescribed|i|we|you|my|our|he|she|they)\b", re.I)
_CLAUSE = r"(?P<obj>[^.?!,;:\n]*)"
# Opening verbs, then the object.
_OPEN = re.compile(
    r"\b(?P<verb>open|opens|opened|opening|empty|empties|emptied|emptying|split|splits|splitting|"
    r"(?:break|breaking|crack|cracking|cut|cutting|pop|popping|twist|twisting)\s+open|"
    r"(?:pull|pulls|pulled|pulling|twist|twists|twisting|take|taking|break|breaking)\s+apart)\b\s*"
    + _CLAUSE, re.I)
# "pull the capsule apart", "twist it open"
_APART = re.compile(
    r"\b(?:pull|pulls|pulled|pulling|twist|twists|twisting|break|breaking|take|taking)\s+"
    r"(?P<obj>(?:[^\s.?!,;:]+\s+){1,5}?)(?:apart|open)\b", re.I)
# What is inside: mix, stir, dissolve, sprinkle, put, pour ... the powder or the contents.
_CONTENTS_VERB = re.compile(
    r"\b(?P<verb>mix|mixes|mixing|stir|stirs|stirring|dissolve|dissolves|dissolving|blend|"
    r"blending|put|putting|add|adding|pour|pours|pouring|tip|tipping|shake|shaking|sprinkle|"
    r"sprinkles|sprinkling|empty|emptying|scoop|scooping|remove|removing)\b\s*" + _CLAUSE, re.I)
# "take the powder out", "get the contents out of": taking is opening only with "out".
_TAKE_OUT = re.compile(
    r"\b(?:take|taking|get|getting|tip|tipping|shake|shaking|pour|pouring|scoop|scooping)\s+"
    r"(?P<obj>(?:[^\s.?!,;:]+\s+){0,4}?)out\b(?:\s+(?:of|from)\s+(?P<src>[^.?!,;:\n]*))?", re.I)
# "Can Spike Shield capsules be opened?", "Is Fibrosolve safe to open?": the object comes first.
_BEFORE = re.compile(
    r"(?P<obj>[^.?!,;:\n]*?)\s*\b(?:(?:be|been|being|get|gets)\s+(?:opened|emptied|split|pulled apart|"
    r"broken open)|(?:ok|okay|fine|safe|alright|possible|allowed)\s+to\s+(?:open|empty|split))\s*(?=[.?!,;:\n]|$)",
    re.I)
_WEAK_CONTENTS_VERBS = ("put", "add", "tip", "shak", "scoop", "remov")
_LEAD = re.compile(r"^(?:(?:is|are|can|could|should|would|will|do|does|may|might|it|i|we)\s+)+", re.I)


def _is_capsule(asked, slug):
    product = (asked.products or {}).get(slug)
    return (capsule_copy.capsule_kind(slug, product) is not None
            or slug in capsule_rule.SIZE4_SLUGS)


@dataclass(frozen=True)
class _Seen:
    kind: str           # "product", "bare", "pronoun" or "own"
    slugs: tuple = ()


def _capsule_np(asked, words):
    """What a phrase holding a capsule word is: product, bare or own. The words before the
    capsule word, less determiners, must be empty (bare) or a catalogue name (product)."""
    text = " ".join(words)
    m = _CAPWORD.search(text)
    before = [w for w in text[:m.start()].split() if w.lower() not in _DET]
    after = text[m.end():].strip()
    if before:
        slugs = tuple(s for s in (asked.resolve(" ".join(before)) or []) if _is_capsule(asked, s))
        return _Seen("product", slugs) if slugs else _Seen("own")
    if _OWN_TAIL.match(after):
        return _Seen("own")
    return _Seen("bare")


def _object(asked, obj, contents_ok=False):
    """What an opening verb acts on, as a _Seen, or None when it is not a capsule."""
    obj = obj.strip()
    if not obj or _NOT_A_CAPSULE.match(obj):
        return None
    words = obj.split()[:8]
    window = " ".join(words)
    if contents_ok and _CONTENTS.match(window):
        # "the powder from the capsule", "the contents of a Fibrosolve capsule": the source
        # decides. Bare contents are a pronoun for a capsule in sight.
        rest = _CONTENTS.sub("", window, count=1).strip()
        src = re.match(r"^(?:of|from|in|inside|out of)\s+(.*)$", rest, re.I)
        if src:
            seen = _object(asked, src.group(1))
            return seen if seen else None
        return _Seen("pronoun")
    if _PRONOUN.match(window):
        return _Seen("pronoun")
    cap = _CAPWORD.search(window)
    head = window[:cap.end()].split() if cap else []
    if cap and len(head) <= 6:
        return _capsule_np(asked, head + window[cap.end():].split()[:3])
    # A capsule product named straight after the verb: "open Clear the Way".
    slugs = tuple(s for s in (asked.resolve(window) or []) if _is_capsule(asked, s))
    if slugs and asked.resolve(" ".join(words[:4])):
        return _Seen("product", slugs)
    return None


def _acts(asked):
    """Every opening act in the question, as _Seen objects."""
    q = asked.query
    seen = []
    for m in _OPEN.finditer(q):
        verb = m.group("verb").lower()
        obj = m.group("obj")
        # "Empty" is a verb only with a determiner after it: "Empty Vegicaps Size 4".
        if verb.startswith("empt") and not re.match(r"^(?:the|a|an|one|my|your|its|their|this|"
                                                    r"these|those|it|them|each|out|some|all|"
                                                    r"half|both)\b", obj.strip(), re.I):
            continue
        seen.append(_object(asked, obj, contents_ok=verb.startswith("empt")))
    for m in _APART.finditer(q):
        seen.append(_object(asked, m.group("obj")))
    for m in _CONTENTS_VERB.finditer(q):
        verb, obj = m.group("verb").lower(), m.group("obj").strip()
        if verb.startswith("empt") and not re.match(r"^(?:the|its|their|out)\b", obj, re.I):
            continue
        # "Put them in a pill organiser" is not opening: these verbs count only with the
        # powder or the contents as their object.
        if verb.startswith(_WEAK_CONTENTS_VERBS) and not _CONTENTS.match(obj):
            continue
        seen.append(_object(asked, obj, contents_ok=True))
    for m in _TAKE_OUT.finditer(q):
        obj, src = m.group("obj"), m.group("src")
        if _CONTENTS.match(obj.strip()):
            seen.append(_object(asked, src) if src else _Seen("pronoun"))
        else:
            seen.append(_object(asked, obj))
    for m in _BEFORE.finditer(q):
        seen.append(_object(asked, _LEAD.sub("", m.group("obj").strip()) or "it"))
    return [x for x in seen if x]


def _capsule_in_sight(asked):
    """A capsule word, or a capsule product, in this question or the three turns before."""
    for t in [asked.query, *asked.earlier[-3:]]:
        if _CAPWORD.search(t) or any(_is_capsule(asked, s) for s in asked.resolve(t) or []):
            return True
    return False


def _inherited(asked):
    """The products of the latest of the last three earlier turns that names any."""
    for turn in reversed(asked.earlier[-3:]):
        named = list(dict.fromkeys(asked.resolve(turn) or []))
        if named:
            return tuple(named)
    return ()


def asks_about_opening(asked):
    """The products this question is about, as a _Seen, when it asks about opening a capsule
    or taking what is inside one; None otherwise. Not being able to swallow one is not
    enough on its own. A capsule of the visitor's own the catalogue does not know falls
    through. Unsure is no."""
    acts = _acts(asked)
    if not acts:
        return None
    named = tuple(dict.fromkeys(asked.resolve(asked.query) or []))
    if any(a.kind == "product" for a in acts):
        return _Seen("product", named or tuple(s for a in acts for s in a.slugs))
    if any(a.kind == "own" for a in acts):
        return None
    if named:
        # The question names the product, beside "the capsules" or "it".
        return _Seen("product", named)
    if any(a.kind == "bare" for a in acts):
        return _Seen("bare", _inherited(asked))
    # Only a pronoun or bare contents: a capsule must be in sight.
    return _Seen("pronoun", _inherited(asked)) if _capsule_in_sight(asked) else None


def capsule_case(slugs):
    """"microbiome" (case 2), "drcaps" (case 1) or "other" (case 3)."""
    slugs = list(slugs)
    if slugs == ["microbiome"]:
        return "microbiome"
    if slugs and all(s in capsule_rule.SIZE4_SLUGS for s in slugs):
        return "drcaps"
    return "other"


def _cautions(asked, slugs):
    """The caution paragraphs for the products the answer is about. A failed read raises,
    so the entry is skipped and the chat answers the ordinary way: a caution is never
    silently lost."""
    return list(asked.cautions(list(slugs)) or []) if asked.cautions else []


def capsule_answer(asked, seen):
    case = capsule_case(seen.slugs)
    if case == "microbiome":
        return "2-microbiome", "\n\n".join((*MICROBIOME, *_cautions(asked, seen.slugs)))
    if case == "drcaps" and CASE1_APPROVED:      # pragma: no cover - not approved yet
        raise NotImplementedError("case 1 waits for Glen's approval of its lead-in")
    label = "1-drcaps-as-3" if case == "drcaps" else "3-other"
    # Never drop a caution (coordinator, 2026-12-29): after the guard line, before the
    # contact lines. The practitioner, client-code and invoice chats may name no Remedy
    # Match address, so they get no contact lines.
    return label, "\n\n".join((GUARD, *_cautions(asked, seen.slugs),
                               *(() if asked.scoped else CONTACT)))


TABLE = [
    Entry("capsule-opening", asks_about_opening, capsule_answer),
]
