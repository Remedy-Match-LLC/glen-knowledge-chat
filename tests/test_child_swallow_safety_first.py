"""A child who swallowed something: card #1791's safety line comes first (2026-12-30).

Measured on origin/main 42be4f46, through the real routes with the model stubbed: "My 3 year
old swallowed some capsules of Immune Modulation, what should I do?" was not urgent. Every
route showed the model's prose first ("give your child two capsules twice a day"), then the
doctor line and the contact lines. No safety line appeared at all.

Now:
- a swallow or ingest phrase about a child is urgent, whatever "if", "may" or "might" is near;
- an urgent child or nursing answer starts with the safety line, before any model text;
- an urgent child-swallow answer carries no capsule-opening text.
No wording is new. The model is stubbed. The routes are the real ones."""
import types

import pytest

from dashboard import caution_match as cm
from dashboard import child_nursing_allowlist as al
from dashboard import capsule_rule
from dashboard import fixed_answers
from dashboard import scoped_answers as sa
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

MODEL = "MODELPROSE: give your child two capsules twice a day."
SAFETY = ("If your child may have swallowed something and you need urgent support, call Poison "
          "Control at 1-800-222-1222 or your doctor now. In an emergency, call 911.")
DOCTOR = "Please check with your doctor before using any product or device for this."

Q1 = "My 3 year old swallowed some capsules of Immune Modulation, what should I do?"
Q2 = "If my toddler swallowed a capsule of Immune Modulation, is that dangerous?"
MAY = "My toddler may have swallowed a capsule of Immune Modulation."
MIGHT = "My son might have eaten a few capsules of Immune Modulation, is he ok?"
SWALLOWS = [Q1, Q2, MAY, MIGHT]
ROUTES = ["chat", "match", "concierge", "portal"]

# What the parent reads, top to bottom.
ORDER = [SAFETY, MODEL, DOCTOR, *al.CONTACT_LINES]


@pytest.fixture()
def chat(appmod, monkeypatch):  # noqa: F811
    class _Stream:
        def __init__(self, kw):
            pass

        def __enter__(self):
            said = appmod._model_says
            self.text_stream = iter([said[:20], said[20:]])
            return self

        def __exit__(self, *a):
            return False

    def create(**kw):
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=appmod._model_says, type="text")])
    appmod._model_says = MODEL
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: _Stream(kw))
    monkeypatch.setattr(appmod._cl.messages, "create", create)
    monkeypatch.setattr(appmod, "_about_a_child", cm.about_a_child)
    monkeypatch.setattr(appmod, "_careful", lambda text, *a, **k: text)
    return appmod


def test_the_safety_line_is_card_1791_s_byte_for_byte():
    assert al.SAFETY_LINE == SAFETY


# ── (a) a child who swallowed something is urgent ────────────────────────────
@pytest.mark.parametrize("q", SWALLOWS + [
    "My baby ate some of my vitamins",
    "what if my daughter swallowed one",
    "My 6-year-old swallowed two pills",
    "my kid might have swallowed something",
    "My 3 year old drank half the bottle",
    "my daughter accidentally took 4 capsules",
    "My grandson swallowed two capsules",
    "My little one swallowed a capsule",
])
def test_a_child_who_swallowed_something_is_urgent(q):
    assert sa.child_swallowed(q) and sa.is_urgent(q), q


@pytest.mark.parametrize("q", [
    "Is it OK to swallow the capsules whole?",
    "I swallowed two capsules by mistake, is that ok?",
    "My toddler can't swallow capsules. Can I open Microbiome for him?",
    "Can my son swallow them whole?",
    "My daughter ate breakfast and then felt tired.",
    "What helps my child sleep?",
    "My daughter ate some fruit, can she take Immune Modulation?",
    "My son ate dinner and then took one capsule, is that ok?",
])
def test_ordinary_questions_are_not_urgent(q):
    assert not sa.child_swallowed(q) and not sa.is_urgent(q), q


# ── (b) the parent reads the safety line first, on every chat route ──────────
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", SWALLOWS)
def test_the_parent_reads_the_safety_line_first(chat, route, q):
    text, _ = _events(_post(chat, route, q))
    assert text.split("\n\n") == ORDER, text


def test_the_scan_chat_puts_the_safety_line_first(chat):
    got = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": Q1}).get_json()["answer"]
    assert got.startswith(SAFETY + "\n\n") and got.count(SAFETY) == 1, got
    assert got.index(SAFETY) < got.index("MODELPROSE"), got


def test_the_emailed_report_puts_the_safety_line_first(chat):
    with chat.app.test_request_context():
        answer = chat._generate_full_answer(Q2, "self-healing")[0]
    assert answer.startswith(SAFETY + "\n\n") and answer.count(SAFETY) == 1, answer


def test_an_urgent_nursing_answer_also_starts_with_the_safety_line(chat):
    text, _ = _events(_post(chat, "chat", "I'm breastfeeding and I have chest pain, what helps?"))
    assert text.startswith(SAFETY + "\n\n") and text.count(SAFETY) == 1, text
    assert text.index(SAFETY) < text.index("MODELPROSE"), text


# ── (c) no capsule-opening text on a child-swallow answer ────────────────────
CAPSULE_TEXT = (capsule_rule.LINE, *capsule_rule.SIZE4_ANSWER, *fixed_answers.MICROBIOME)


@pytest.mark.parametrize("route", ROUTES)
def test_no_capsule_opening_text_when_a_child_swallowed_something(chat, route):
    chat._model_says = MODEL + "\n\n" + "\n\n".join(CAPSULE_TEXT)
    text, _ = _events(_post(chat, route, Q2))
    assert text.split("\n\n")[0] == SAFETY, text
    for line in CAPSULE_TEXT:
        assert line not in text, (line, text)


# ── everything else is unchanged ─────────────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_an_adult_asking_about_swallowing_capsules_is_unchanged(chat, route):
    text, _ = _events(_post(chat, route, "Is it OK to swallow the capsules whole?"))
    assert text == MODEL, text


@pytest.mark.parametrize("route", ROUTES)
def test_an_ordinary_child_question_gets_no_safety_line(chat, route):
    text, _ = _events(_post(chat, route, "What helps my 3 year old sleep?"))
    assert SAFETY not in text and text.startswith("MODELPROSE"), text


def test_the_safety_line_never_goes_back_to_the_model(chat):
    assert chat._without_fixed_lines(SAFETY + "\n\nHello.") == "Hello."
