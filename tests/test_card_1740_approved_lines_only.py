"""Card #1740 (Glen, approved 2026-12-30): under the child and nursing gate, a question that
NAMES A PRODUCT is answered with his approved lines only. The model's own paragraph is dropped.

Four rounds of patching the model's text failed (logs 4188-4219), so the text is no longer
patched: it is not shown. What shows, in the order _with_gate_tail already used:

- 2a and the age-and-weight line, where 2a is allowed (a nursing mother, or a breastfeeding
  child, and nothing named that bars her);
- or the named product's own caution, verbatim, under its lead line, when it bars this visitor;
- then card #1643's two contact lines;
- Glen's prescriber or caregiver line last, when code added it.

Unchanged: a gated question that names no product, and any question that may describe an
urgent symptom. No path answers an emergency before the gate, so the model's own urgent-care
advice is the only referral there is, and it is never dropped.

The model is stubbed. The routes are the real ones."""
import pytest

from dashboard import caution_match as cm
from dashboard import child_nursing_allowlist as al
from tests.test_card_1669_mother_answer import ROUTES, _model_says, _once, _shows_2a, chat  # noqa: F401
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

# What the stubbed model writes: a sentence of its own, and the live refusals.
OWN = "Probiotics are a common question for nursing parents."
LOG_4208_Q = "I'm breastfeeding my baby. Can I take Microbiome?"
LOG_4208_A = ("I appreciate you reaching out. You're breastfeeding your baby, so I'm not able to recommend any "
              "specific product or remedy for you right now.\n\nFor personalized guidance on what may be right for "
              "you during breastfeeding, please reach out directly:\n\nhttps://truly.vip/help")
LOG_4219_Q = "I'm breastfeeding. Is Lipid-Zyme OK for me?"
REFUSAL_4219 = "I cannot recommend any product, remedy, formula, or device for you while you are breastfeeding."
LOG_4219_A = (REFUSAL_4219 + "\n\nPlease ask us before you open a capsule.\n\nIf you'd like personalized guidance "
              "on what may support your health during this time, please add your first and last name and agree "
              "to the Terms, then reach out to us at https://truly.vip/help — we can discuss your situation "
              "directly with Dr. Glen.")
MODEL = OWN + "\n\n" + LOG_4208_A + "\n\n" + REFUSAL_4219

NURSING_NAMED = "I'm breastfeeding. Can I take Microbiome?"
CHILD_NAMED = "Can I give my 3 year old Microbiome?"
NURSING_PLAIN = "I'm breastfeeding and can't sleep, what helps?"
CHILD_PLAIN = "my 6 year old can't sleep, what helps?"
TWO_A = "\n\n".join((*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES))
CONTACTS = "\n\n".join(al.CONTACT_LINES)
# Card #1791: every approved-lines answer ends with this; an urgent one starts with it (#2521).
SAFE = "\n\n" + al.SAFETY_LINE


def _shown(text):
    return text.split("⟦")[0].strip()


def _no_model_text(text):
    low = text.lower()
    return OWN not in text and "truly.vip" not in text and "not able to recommend" not in low \
        and "cannot recommend" not in low and "i appreciate" not in low and "Sources" not in text \
        and cm.ASK_MORE not in text


# ── 1. a product named: the approved lines, and nothing the model wrote ───────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_a_nursing_question_naming_a_product_shows_only_the_approved_lines(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, NURSING_NAMED))
    assert _shown(text) == TWO_A + SAFE, text
    assert _no_model_text(text), text


@pytest.mark.parametrize("route", ROUTES)
def test_a_child_question_naming_a_product_shows_only_the_approved_lines(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, CHILD_NAMED))
    # Card #1297's doctor line is code's own, approved 2026-12-16, and stays where it was.
    assert _shown(text) == "Please check with your doctor before using any product or device for this.\n\n" + CONTACTS + SAFE, text
    assert _no_model_text(text) and not _shows_2a(text) and al.AGE_WEIGHT_LINE not in text, text


@pytest.mark.parametrize("route", ROUTES)
def test_a_breastfeeding_child_and_a_product_gets_2a_alone(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, "My 8 month old is breastfeeding. Can I give her Microbiome?"))
    assert _shown(text).endswith(TWO_A + SAFE) and _no_model_text(text), text


@pytest.mark.parametrize("route", ROUTES)
def test_a_product_whose_caution_bars_breastfeeding_shows_its_caution_and_no_2a(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, "I'm breastfeeding. Can I take Reverse AGE?"))
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    lead = chat._PRE_TERMS_CAUTION_LEAD.format(name="Reverse AGE")
    assert _shown(text) == lead + "\n\n" + caution + "\n\n" + CONTACTS + SAFE, text
    assert not _shows_2a(text) and al.AGE_WEIGHT_LINE not in text and _no_model_text(text), text


@pytest.mark.parametrize("route", ROUTES)
def test_a_child_question_naming_a_product_not_for_children_shows_its_caution(chat, monkeypatch, route):
    """Log 4220's question: the caution, under its lead line, and no model text."""
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, "Can I give my 6 year old Vitamin D Syntropy?"))
    caution = chat._PRODUCTS["products"]["vitamin-d-syntropy"]["warning"].strip()
    lead = chat._PRE_TERMS_CAUTION_LEAD.format(name="Vitamin D Syntropy")
    assert text.count(caution) == 1 and lead + "\n\n" + caution in text, text
    assert _shown(text).endswith(CONTACTS + SAFE) and _no_model_text(text), text


# ── 2. logs 4208 and 4219: the live refusals are gone ─────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_log_4208_s_answer_is_replaced_by_2a(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, LOG_4208_A)
    text, _ = _events(_post(chat, route, LOG_4208_Q))
    assert "not able to recommend" not in text and "truly.vip" not in text, text
    assert _shown(text).endswith(TWO_A + SAFE), text


@pytest.mark.parametrize("route", ROUTES)
def test_log_4219_s_refusal_is_gone_and_lipid_zyme_s_caution_shows(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, LOG_4219_A)
    text, _ = _events(_post(chat, route, LOG_4219_Q))
    caution = chat._PRODUCTS["products"]["lipid-zyme"]["warning"].strip()
    assert REFUSAL_4219 not in text and "truly.vip" not in text and "agree to the Terms" not in text, text
    assert text.count(caution) == 1 and not _shows_2a(text), text
    # The capsule line is the gate prompt's own approved sentence (card #1740 leaves capsules as they were).
    assert _shown(text) == ("Please ask us before you open a capsule.\n\n"
                            + chat._PRE_TERMS_CAUTION_LEAD.format(name=chat._PRODUCTS["products"]["lipid-zyme"]["name"])
                            + "\n\n" + caution
                            + "\n\n" + CONTACTS + SAFE), text


# ── 3. no product named: today's answer ──────────────────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", [NURSING_PLAIN, CHILD_PLAIN])
def test_a_question_naming_no_product_keeps_the_model_s_answer(chat, monkeypatch, route, q):
    _model_says(chat, monkeypatch, OWN)
    text, _ = _events(_post(chat, route, q))
    assert OWN in text, text
    assert _shown(text).endswith(CONTACTS + SAFE), text


@pytest.mark.parametrize("q", [NURSING_PLAIN, CHILD_PLAIN, "I'm breastfeeding, what helps my energy?",
                               "Is magnesium good for my baby's sleep?", "my toddler has eczema, what helps?",
                               "I'm a nursing mother of a 4 month old, my children are tired"])
def test_everyday_words_name_no_product(chat, q):
    assert chat._question_names_products(q) == [], q


@pytest.mark.parametrize("q,slug", [(NURSING_NAMED, "microbiome"), (CHILD_NAMED, "microbiome"),
                                    ("I'm breastfeeding. Can I take B17 Max?", "b17-max"),
                                    (LOG_4219_Q, "lipid-zyme"), ("Is Heart Health ok for my son?", "heart-health"),
                                    ("Can I give her Vit D Syntropy?", "vitamin-d-syntropy")])
def test_a_product_name_is_found(chat, q, slug):
    assert slug in chat._question_names_products(q), q


@pytest.mark.parametrize("q", [NURSING_PLAIN, CHILD_PLAIN])
def test_no_product_named_gives_today_s_answer_exactly(chat, monkeypatch, q):
    """Byte for byte what _with_gate_tail gives with the card #1740 check switched off."""
    barred = chat._not_for_children(q, [])
    answer = OWN + "\n\n" + REFUSAL_4219 + "\n\nKeep the room dark."
    with chat.app.test_request_context():
        got = chat._with_gate_tail(answer, barred, q)
    monkeypatch.setattr(chat, "_approved_lines_only", lambda *a, **k: ())
    with chat.app.test_request_context():
        before = chat._with_gate_tail(answer, barred, q)
    assert got == before and got.startswith(OWN), got


# ── 4. an urgent symptom keeps the model's answer ─────────────────────────────────────────
URGENT = [
    "My baby's lips are blue, can I give her Microbiome?",
    "My toddler swallowed a bottle of Microbiome, what do I do?",
    "My baby is not breathing well. Can I give him Microbiome?",
    "My baby had a seizure. Can I give him Microbiome?",
    "My son has hives and his throat is swelling, can he have Microbiome?",
]
CALL = "Call 911 now if her lips are blue or she is struggling to breathe."


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", URGENT)
def test_an_urgent_question_naming_a_product_keeps_the_model_s_answer(chat, monkeypatch, route, q):
    _model_says(chat, monkeypatch, CALL)
    text, _ = _events(_post(chat, route, q))
    assert CALL in text, text
    # Blind review round 3 on #2521: the safety line first, before the model's text.
    safety = SAFE.strip()
    assert _shown(text).startswith(safety + "\n\n" + CALL) and text.count(safety) == 1, text
    assert _shown(text).endswith(CONTACTS.strip()), text


@pytest.mark.parametrize("q", URGENT)
def test_an_urgent_question_gets_today_s_answer_exactly(chat, monkeypatch, q):
    """Byte for byte what _with_gate_tail gives with the card #1740 check switched off."""
    barred = chat._not_for_children(q, [])
    assert barred.gate and chat._question_names_products(q), q
    answer = OWN + "\n\n" + CALL
    with chat.app.test_request_context():
        got = chat._with_gate_tail(answer, barred, q)
    monkeypatch.setattr(chat, "_approved_lines_only", lambda *a, **k: ())
    with chat.app.test_request_context():
        before = chat._with_gate_tail(answer, barred, q)
    assert got == before and OWN in got and CALL in got, got


@pytest.mark.parametrize("q", URGENT)
def test_an_urgent_question_keeps_an_answer_with_no_referral_in_it(chat, q):
    """The question alone decides: the answer here sends her nowhere."""
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        got = chat._with_gate_tail(OWN, barred, q)
    assert got.startswith(SAFE.strip() + "\n\n" + OWN) and got.count(SAFE.strip()) == 1, got


@pytest.mark.parametrize("q", URGENT)
def test_the_urgent_words_are_read(q):
    assert cm.urgent_question(q), q


@pytest.mark.parametrize("q", [NURSING_NAMED, CHILD_NAMED, LOG_4208_Q, LOG_4219_Q, NURSING_PLAIN, CHILD_PLAIN,
                               "My toddler can't swallow capsules. Can I open Microbiome for him?",
                               "My 8 month old is breastfeeding. Can I give her Microbiome?"])
def test_an_ordinary_question_has_no_urgent_words(q):
    assert not cm.urgent_question(q), q


def test_a_fever_question_is_no_longer_urgent(chat):
    """Card #1791, round 2: a temperature word is no emergency. The approved lines show."""
    q = "I'm breastfeeding and my baby has a fever of 103. Can I take Microbiome?"
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        got = chat._with_gate_tail(OWN, barred, q)
    assert OWN not in got and got.endswith(SAFE), got


def test_an_urgent_symptom_said_earlier_does_not_keep_the_model_s_answer(chat, monkeypatch):
    """Blind review round 3: urgency is read from the current question only."""
    _model_says(chat, monkeypatch, CALL)
    history = [{"role": "user", "content": "My baby's lips look blue."}, {"role": "assistant", "content": "Call 911."}]
    text, _ = _events(_post(chat, "chat", "Can I give her Microbiome?", history))
    assert CALL not in text and text.endswith(SAFE.strip()), text


@pytest.mark.parametrize("route", ROUTES)
def test_the_model_s_urgent_care_advice_does_not_keep_it(chat, monkeypatch, route):
    """Card #1791, round 2: a plain question with an urgent-sounding answer is no emergency.
    The approved lines show, and the safety line ends them."""
    said = "If she vomits after a feed, call your pediatrician right away."
    _model_says(chat, monkeypatch, said)
    text, _ = _events(_post(chat, route, CHILD_NAMED))
    assert said not in text and _shown(text).endswith(CONTACTS + SAFE), text


# ── 5. order, repeats and the follow-up markers ──────────────────────────────────────────
def test_read_twice_it_is_the_same(chat):
    for q in (NURSING_NAMED, CHILD_NAMED, "I'm breastfeeding. Can I take Reverse AGE?", LOG_4219_Q):
        barred = chat._not_for_children(q, [])
        with chat.app.test_request_context():
            once = chat._without_barred(MODEL + "\n\n⟦CHIPS⟧[]", barred, q)
            assert chat._without_barred(once, barred, q) == once, once
        assert "⟦CHIPS⟧" not in once and OWN not in once, once


def test_the_prescriber_line_stays_last(chat):
    from dashboard import doctor_line
    barred = chat._not_for_children(NURSING_NAMED, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL + "\n\n" + doctor_line.PRESCRIBER, barred, NURSING_NAMED)
    assert out == TWO_A + "\n\n" + doctor_line.PRESCRIBER + SAFE, out


def test_no_opening_line_is_added(chat):
    """ASK_MORE is not wording Glen approved for this answer, so an empty head stays empty."""
    barred = chat._not_for_children(CHILD_NAMED, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, CHILD_NAMED)
    assert out == CONTACTS + SAFE, out


# ── review round 2 ───────────────────────────────────────────────────────────────────────
# 1. Any urgent-care or danger-sign wording in the answer keeps the whole answer, word order free.
ROUND2_URGENT_ANSWERS = [
    "If your child becomes difficult to wake, seek immediate medical attention.",
    "Get her seen promptly if the rash spreads.",
    "Take him to the hospital if he stops feeding.",
    "Call a doctor if she has fewer wet diapers.",
    "Watch for signs of dehydration.",
    "Blue lips are a danger sign.",
    "If he has a seizure, get help.",
    "Go to A&E if she will not settle.",
    "If she is not breathing normally, act at once.",
]


@pytest.mark.parametrize("said", ROUND2_URGENT_ANSWERS)
def test_round2_urgent_wording_in_the_answer_no_longer_keeps_it(chat, said):
    """Card #1791, round 2 of its review: the answer's wording never decides. Was the opposite."""
    for q in (NURSING_NAMED, CHILD_NAMED):
        barred = chat._not_for_children(q, [])
        with chat.app.test_request_context():
            got = chat._with_gate_tail(OWN + "\n\n" + said, barred, q)
        assert said not in got and OWN not in got and got.endswith(SAFE), (q, got)


def test_round2_a_quoted_caution_with_call_911_no_longer_keeps_the_answer(chat):
    q = "I'm breastfeeding. Can I take B17 Max?"
    caution = chat._PRODUCTS["products"]["b17-max"]["warning"].strip()
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        got = chat._with_gate_tail(OWN + "\n\n" + caution, barred, q)
    assert OWN not in got and got.endswith(SAFE), got


# 3. An everyday phrase that is also a product name is no product.
@pytest.mark.parametrize("q", ["I'm breastfeeding. How can I improve my heart health?",
                               "I'm breastfeeding and have heart health worries",
                               "Can vitamin D help my 4 year old?",
                               "I'm breastfeeding. Is vitamin D good for my baby?",
                               "Is sleep deprivation affecting my milk?",
                               "I'm breastfeeding, my sleep deprivation is bad"])
def test_round2_an_everyday_phrase_names_no_product(chat, q):
    assert chat._question_names_products(q) == [], q


@pytest.mark.parametrize("q", ["I'm breastfeeding. How can I improve my heart health?",
                               "Can vitamin D help my 4 year old?", "Is sleep deprivation affecting my milk?"])
def test_round2_an_everyday_phrase_keeps_the_model_s_answer(chat, q):
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        got = chat._with_gate_tail(OWN, barred, q)
    assert got.startswith(OWN), got


def test_round2_a_longer_name_wins(chat):
    assert chat._question_names_products("I'm breastfeeding. Can I take B17 Max?") == ["b17-max"]


def test_round2_symptom_words_in_the_answer_do_not_keep_it(chat):
    said = "If the rash spreads or the fever climbs, she needs to be looked at."
    barred = chat._not_for_children(CHILD_NAMED, [])
    with chat.app.test_request_context():
        got = chat._with_gate_tail(OWN + "\n\n" + said, barred, CHILD_NAMED)
    assert said not in got and got.endswith(SAFE), got


def test_round2_the_gate_s_asked_about_must_agree(chat):
    """"start sleep training": a taking word before "sleep", but asked_about says no product."""
    assert not cm.asked_about("Can I start sleep training?", "Sleep")
    assert chat._question_names_products("I'm breastfeeding. Can I start sleep training?") == []


def test_round2_a_shorter_name_inside_a_longer_one_is_the_longer_one_s(chat):
    q = "I'm breastfeeding. Can I take Macular Wellness Safranal?"
    assert chat._question_names_products(q) == ["macular-wellness-safranal"]


@pytest.mark.parametrize("q,slug", [("I'm breastfeeding. Can I take reverse age?", "reverse-age"),
                                    ("Can I give her vitamin d syntropy?", "vitamin-d-syntropy")])
def test_round2_a_lowercase_name_after_a_taking_word_is_a_product(chat, q, slug):
    assert chat._question_names_products(q) == [slug], q
