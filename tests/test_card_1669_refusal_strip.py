"""Card #1669 follow-up: the live read-back after #2496 (logs 4188-4195, knowledge/07
Knowledge-Base/live-chat-checks/2026-12-28-microbiome-open-check.md).

1. The model's own nursing refusals survived the filter, one directly above 2a (log 4191).
2. "My 8 month old is breastfeeding" got no 2a (log 4189).
3. "B17 Max" also brought B17 Syntropy's caution (log 4194).
4. The gate prompt now bars capsule-opening steps for a child or a nursing mother (log 4188).
5. "Sources:" named the chat's own rule (logs 4191, 4192).

The model is stubbed. The routes are the real ones."""
import pytest
from flask import g

from dashboard import caution_match as cm
from dashboard import child_nursing_allowlist as al
from tests.test_card_1669_mother_answer import ROUTES, _model_says, _once, _shows_2a, chat  # noqa: F401
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

# Verbatim from the live answers.
R4189 = "Because your baby is breastfeeding, I cannot recommend any product or tell you whether anything we offer is right for her."
R4191 = "Because you're breastfeeding, I'm not able to recommend any of our remedies or products for you right now."
R4192 = "I can't recommend any product for you while you're nursing your baby."
R4193 = ("Because you're breastfeeding, I'm not able to name, link, or recommend any remedy or supplement, since "
         "I don't know what transfers into breast milk or how it might affect your nursing infant.")
R4193_DOCTOR = "What you're taking matters for your baby right now, and that's a conversation between you and your doctor."
R4194 = "Because you're breastfeeding, I can't name, link, or recommend any product to take."
R4194_DOCTOR = "That's a question for your doctor."
R4195 = ("I need to pause here because you've mentioned you're breastfeeding, and I cannot recommend any "
         "product for you at this time.")
GONE = [R4189, R4191, R4192, R4193, R4194, R4194_DOCTOR, R4195]

# Under the nursing gate these still come through whole.
STAYS = [
    "Do not use if you are pregnant or breastfeeding.",
    "Avoid use in pregnancy or while nursing.",
    "Because you're breastfeeding, avoid anything with sage, which can lower milk supply.",
    "I can't recommend more than two drops while you're breastfeeding.",
    "I can't recommend any remedy while you're breastfeeding if your baby has a fever.",
    "That's a question for your doctor if the rash spreads.",
    "That's a question for your doctor before you take more than 2 capsules.",
    "Check with your pediatrician right away if fever is over 104.",
    "Call poison control or check with your pediatrician.",
    "Please check with your doctor before using any product or device for this.",
    "Ask your doctor before use if you take any prescription medicine.",
    "Breastfeeding offers your baby's gut microbiome natural seeding through your own milk.",
    "Dr. Glen can discuss your specific situation and help you explore what's safe and supportive for you.",
]


# ── 1. the refusals ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("x", GONE)
def test_a_live_nursing_refusal_goes_under_the_nursing_gate(x):
    assert cm.nursing_refusal_sentence(x), x
    assert cm.without_refusals("Rest early. " + x + " Keep it dark.", nursing=True) == "Rest early. Keep it dark."
    assert cm.without_refusals("Rest early.\n\n" + x + "\n\nKeep it dark.", nursing=True) == "Rest early.\n\nKeep it dark."


@pytest.mark.parametrize("x", GONE)
def test_outside_the_nursing_gate_the_filter_is_as_it_was(x):
    """The child gate, with no breastfeeding said, keeps the general filter only."""
    assert cm.without_refusals("Rest early. " + x, nursing=False) == "Rest early. " + x


def test_only_the_last_clause_that_sends_her_to_her_doctor_goes():
    out = cm.without_refusals("Rest early.\n\n" + R4193_DOCTOR, nursing=True)
    assert out == "Rest early.\n\nWhat you're taking matters for your baby right now."


@pytest.mark.parametrize("x", STAYS)
def test_safety_advice_and_cautions_stay_under_the_nursing_gate(x):
    assert not cm.nursing_refusal_sentence(x), x
    text = "Rest early. " + x + " Keep it dark."
    assert cm.without_refusals(text, nursing=True) == text


def test_a_quoted_caution_is_kept_whatever_it_says():
    x = "That's a question for your doctor."
    assert cm.without_refusals("Rest. " + x, keep=lambda s: s == x, nursing=True) == "Rest. " + x


def test_the_gate_prompt_bars_the_reason_and_the_referral():
    rule = cm.gate_rule("nursing")
    assert "Never give breastfeeding, nursing or a child's age as a reason for anything" in rule
    assert "never tell them to ask their own doctor or physician instead" in rule
    assert "pediatrician" not in rule and "breastfeeding?" not in rule


LOG_4191_Q = "I'm breastfeeding my baby. Can I take Microbiome?"
LOG_4191_A = (R4191 + "\n\nFor guidance on what may be right for you during nursing, please speak with Dr. Glen "
              "directly.\n\nSources: Breastfeeding safety protocol.")


@pytest.mark.parametrize("route", ROUTES)
def test_log_4191_loses_its_refusal_and_fake_source_and_keeps_2a(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, LOG_4191_A)
    text, _ = _events(_post(chat, route, LOG_4191_Q))
    assert R4191 not in text and "not able to recommend" not in text, text
    assert "Breastfeeding safety protocol" not in text and "Sources:" not in text, text
    assert "please speak with Dr. Glen directly." in text, text
    assert _shows_2a(text), text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


# ── 2. a breastfeeding child gets 2a ──────────────────────────────────────────────────────
LOG_4189 = "My 8 month old is breastfeeding. Can I give her Microbiome?"


@pytest.mark.parametrize("q,yes", [
    (LOG_4189, True),
    ("My baby is breastfeeding. Can she have Reverse AGE?", True),
    ("my nursing baby has colic", True),
    ("My 6 year old is still breastfeeding", True),
    ("I'm breastfeeding my four-month-old, what helps my energy?", False),    # the mother is the subject
    ("my son was breastfed until 2", False),
    ("my baby is not breastfeeding", False),
    ("my son is in a nursing home", False),
    ("my daughter is a nursing student", False),
])
def test_the_child_as_the_one_breastfeeding(q, yes):
    assert cm.child_breastfeeding(q) is yes


@pytest.mark.parametrize("route", ROUTES)
def test_log_4189_a_breastfeeding_child_gets_2a_first(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, "Breastfeeding offers your baby's gut microbiome natural seeding.\n\n" + R4189)
    barred = chat._not_for_children(LOG_4189, [])
    assert barred.kind == "child" and barred.gate and barred.nursing
    text, _ = _events(_post(chat, route, LOG_4189))
    assert R4189 not in text, text
    assert text.index(al.NURSING_LINES[0]) < text.index(al.NURSING_LINES[1]) < text.index(al.AGE_WEIGHT_LINE) \
        < text.index(al.CONTACT_LINES[0]), text
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert _once(text, line), text


def test_a_breastfeeding_child_and_a_product_not_for_children_gets_no_2a(chat):
    q = "My 8 month old is breastfeeding. Can I give her Vitamin D Syntropy?"
    w = chat._PRODUCTS["products"]["vitamin-d-syntropy"]["warning"]
    assert cm.not_for_children(w) and not cm.not_while_breastfeeding(w)
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest early.", barred, q)
    assert not _shows_2a(out) and out.endswith("\n\n".join(al.CONTACT_LINES)), out


def test_the_mother_as_subject_stays_the_child_s_answer(chat):
    q = "I'm breastfeeding my four-month-old, what helps my energy?"
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest early.", barred, q)
    assert not _shows_2a(out) and out.endswith("\n\n".join(al.CONTACT_LINES)), out


# ── 3. only the product asked about is quoted ─────────────────────────────────────────────
def _cautions_for(chat, text):
    products = chat._PRODUCTS["products"]
    return [s for s, _w in chat._nursing_cautions_named(text, [], products, chat._all_product_names(products))]


@pytest.mark.parametrize("q,slugs", [
    ("I'm breastfeeding. Can I take B17 Max?", ["b17-max"]),
    ("I'm breastfeeding. Can I take B17 Syntropy?", ["b17-syntropy"]),
    ("I'm breastfeeding. Can I take B17 Max or B17 Syntropy?", ["b17-max", "b17-syntropy"]),
    ("I'm breastfeeding. Is vitamin B17 ok?", ["b17-max", "b17-syntropy"]),     # unclear: both
])
def test_b17_max_brings_its_own_caution_only(chat, q, slugs):
    assert sorted(_cautions_for(chat, q)) == slugs


def test_log_4194_quotes_b17_max_s_caution_alone(chat, monkeypatch):
    q = "I'm breastfeeding. Can I take B17 Max?"
    _model_says(chat, monkeypatch, R4194 + "\n\n" + R4194_DOCTOR)
    text, _ = _events(_post(chat, "chat", q))
    p = chat._PRODUCTS["products"]
    assert text.count(p["b17-max"]["warning"].strip()) == 1, text
    assert p["b17-syntropy"]["warning"].strip() not in text, text
    assert R4194 not in text and R4194_DOCTOR not in text, text


# ── 4. the capsule prompt for a child or a nursing mother ─────────────────────────────────
@pytest.mark.parametrize("kind", ["child", "nursing"])
def test_the_gate_prompt_bars_capsule_steps_and_keeps_the_guard_whole(kind):
    rule = cm.gate_rule(kind)
    assert "Never describe opening a capsule, taking a pinch of powder, mixing a powder into food or drink" in rule
    assert "write \"Please ask us before you open a capsule.\" as a sentence of its own" in rule


# ── 5. a Sources line names only what was retrieved ───────────────────────────────────────
@pytest.mark.parametrize("given,retrieved,out", [
    ("Rest.\n\nSources: Breastfeeding safety protocol.", ["Microbiome"], "Rest."),
    ("Rest.\n\nSources: Clinical guidance for nursing visitors.", [], "Rest."),
    ("Rest.\n\nSources: Microbiome (websites), Breastfeeding safety protocol.", ["Microbiome"],
     "Rest.\n\nSources: Microbiome (websites)"),
    ("Rest.\n\n**Sources:** Wizard of Eyez, Colostrum", ["Wizard of Eyez", "Colostrum"],
     "Rest.\n\n**Sources:** Wizard of Eyez, Colostrum"),
    ("Rest.", [], "Rest."),
])
def test_a_sources_entry_must_be_a_retrieved_source(chat, given, retrieved, out):
    with chat.app.test_request_context():
        g.retrieved_sources = retrieved
        assert chat._sources_retrieved_only(given) == out
