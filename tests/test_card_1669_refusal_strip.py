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
from tests.test_card_1669_mother_answer import _less_safety, ROUTES, _model_says, _once, _shows_2a, chat  # noqa: F401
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
LOG_4191_Q = "I'm breastfeeding my baby. Can I take Microbiome?"
GONE = [R4189, R4191, R4192, R4193, R4194, R4195]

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
    # Review round 1: a referral after a symptom, a dose or a condition is advice about it.
    "Your baby has had diarrhea for three days. That's a question for your pediatrician.",
    "Your baby has had diarrhea for three days. That's a question for your doctor.",
    "Take no more than one drop a day, and that's a question for your doctor.",
    "She has had a fever since Tuesday. That's a question for your doctor.",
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


# Round 3: both content strippers were removed. Each of these was cut by one of them; any
# stripper brought back that cuts one fails here.
ROUND_3 = [
    "Her lips look blue, and that's a question for your doctor.",
    "If she vomits after the powder is mixed into her food, call your pediatrician right away.",
    "Opening the capsule exposes the probiotics to stomach acid, which can destroy them.",
    "It is beneficial to open the capsule and take a small amount of the powder straight into your mouth.",
    "Then close the capsule and swallow it, so the rest of the powder reaches your intestines.",
    R4193_DOCTOR,
    R4194_DOCTOR,
]


@pytest.mark.parametrize("x", ROUND_3)
def test_round_3_probes_come_through_the_filter_whole(x):
    text = "Rest early. " + x + " Keep it dark."
    assert cm.without_refusals(text, nursing=True) == text
    assert cm.without_refusals(x, nursing=True) == x


# Card #1791: a question naming a product, or a child's capsule question, now gets the
# approved lines only, so the model's text is not shown at all. The filter is tested on
# questions that keep the model's answer.
@pytest.mark.parametrize("q", ["I'm breastfeeding my baby. What helps my energy?",
                               "My toddler is a picky eater. What can I do for his tummy?",
                               "My 8 month old is breastfeeding. What helps her sleep?"])
def test_round_3_probes_come_through_the_gate_whole(chat, q):
    barred = chat._not_for_children(q, [])
    assert barred.gate
    answer = "\n\n".join(ROUND_3)
    with chat.app.test_request_context():
        out = chat._with_gate_tail(answer, barred, q)
    for x in ROUND_3:
        assert x in out, (x, out)


def test_the_microbiome_directions_are_the_fixed_answer_s(chat):
    from dashboard import fixed_answers
    assert list(fixed_answers.MICROBIOME) == ROUND_3[3:5]


@pytest.mark.parametrize("x", STAYS)
def test_safety_advice_and_cautions_stay_under_the_nursing_gate(x):
    text = "Rest early. " + x + " Keep it dark."
    assert cm.without_refusals(text, nursing=True) == text
    assert cm.without_refusals(x, nursing=True) == x
    assert cm.without_refusals(x.replace(". ", ".\n\n", 1), nursing=True) == x.replace(". ", ".\n\n", 1)


def test_a_trimmed_line_keeps_its_indentation():
    text = "Rest.\n  - Keep it dark. " + R4192 + " Sleep early."
    assert cm.without_refusals(text, nursing=True) == "Rest.\n  - Keep it dark. Sleep early."


def test_a_quoted_caution_is_kept_whatever_it_says():
    x = "That's a question for your doctor."
    assert cm.without_refusals("Rest. " + x, keep=lambda s: s == x, nursing=True) == "Rest. " + x


def test_the_gate_prompt_bars_the_reason_and_the_referral():
    rule = cm.gate_rule("nursing")
    assert "Never give breastfeeding, nursing or a child's age as a reason for anything" in rule
    assert "never tell them to ask their own doctor or physician instead" in rule
    assert "pediatrician" not in rule and "breastfeeding?" not in rule


LOG_4191_A = (R4191 + "\n\nFor guidance on what may be right for you during nursing, please speak with Dr. Glen "
              "directly.\n\nSources: Breastfeeding safety protocol.")


@pytest.mark.parametrize("route", ROUTES)
def test_log_4191_loses_its_refusal_and_fake_source_and_keeps_2a(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, LOG_4191_A)
    text, _ = _events(_post(chat, route, LOG_4191_Q))
    assert R4191 not in text and "not able to recommend" not in text, text
    assert "Breastfeeding safety protocol" not in text and "Sources:" not in text, text
    # Card #1740: the question names Microbiome, so none of the model's text is shown.
    assert "please speak with Dr. Glen directly." not in text, text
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
    ("my baby is nursing a cold", False),
    ("our nursing home baby", False),
    ("my 3 month old is nursing well", True),
    ("my nursing toddler has a rash", True),
    ("my nursing 2 year old", True),
    ("My toddler is nursing", True),
    ("she is no longer breastfeeding", False),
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
    q = "My 8 month old is breastfeeding. Can I give her OcuFlow Bedtime?"
    w = chat._PRODUCTS["products"]["ocuflow-bedtime"]["warning"]
    assert cm.not_for_children(w) and not cm.not_while_breastfeeding(w)
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest early.", barred, q)
    assert not _shows_2a(out) and _less_safety(out).endswith("\n\n".join(al.CONTACT_LINES)), out


@pytest.mark.parametrize("ask", ["Can I give her Vit D Syntropy?", "Can I give her Vitamin D?",
                                 "Can I give her vitamin d syntropy?", "Can I give her Crystalline Clarity?",
                                 "Can I give her Vein Support?"])
def test_any_alias_of_a_product_that_limits_a_child_withholds_2a(chat, ask):
    q = "My 8 month old is breastfeeding. " + ask
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest early.", barred, q)
    assert not _shows_2a(out) and _less_safety(out).endswith("\n\n".join(al.CONTACT_LINES)), out


@pytest.mark.parametrize("slug,counts", [("crystalline-clarity", True), ("vein-support", True),
                                         ("vitamin-d-syntropy", True), ("microbiome", False)])
def test_the_2a_child_rule_counts_a_practitioner_or_physician_limit(chat, slug, counts):
    assert cm.child_caution(chat._PRODUCTS["products"][slug].get("warning")) is counts
    assert not cm.child_caution("Keep out of reach of children.")


@pytest.mark.parametrize("earlier,shows", [
    (["My baby is breastfeeding."], True),
    (["My baby is breastfeeding.", "She is no longer breastfeeding."], False),
    (["My baby is breastfeeding.", "We weaned her last week."], False),
    (["She is no longer breastfeeding.", "My baby is breastfeeding again."], True),
])
def test_the_newest_statement_about_breastfeeding_wins(chat, earlier, shows):
    q = "Can I give her Microbiome?"
    barred = chat._not_for_children(q, earlier)
    barred.every = tuple(earlier)
    barred.nursing = True
    barred.kind = "child"
    with chat.app.test_request_context():
        assert chat._child_is_breastfeeding(barred, q) is shows


def test_the_mother_as_subject_stays_the_child_s_answer(chat):
    q = "I'm breastfeeding my four-month-old, what helps my energy?"
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest early.", barred, q)
    assert not _shows_2a(out) and _less_safety(out).endswith("\n\n".join(al.CONTACT_LINES)), out


# ── 3. only the product asked about is quoted ─────────────────────────────────────────────
def _cautions_for(chat, text):
    products = chat._PRODUCTS["products"]
    return [s for s, _w in chat._nursing_cautions_named(text, [], products, chat._all_product_names(products))]


@pytest.mark.parametrize("q,slugs", [
    ("I'm breastfeeding. Can I take B17 Max?", ["b17-max"]),
    ("I'm breastfeeding. Can I take B17 Syntropy?", ["b17-syntropy"]),
    ("I'm breastfeeding. Can I take B17 Max or B17 Syntropy?", ["b17-max", "b17-syntropy"]),
    ("I'm breastfeeding. Is vitamin B17 ok?", ["b17-max", "b17-syntropy"]),     # unclear: both
    # Review round 2: a sentence end between the words is not the longer name.
    ("Can I take B17? Max how much per day?", ["b17-max", "b17-syntropy"]),
    ("B17. Max dose?", ["b17-max", "b17-syntropy"]),
    ("I'm breastfeeding. Can I take B17-Max?", ["b17-max"]),
    ("Can I take B17 Maxine's way?", ["b17-max", "b17-syntropy"]),      # "b17max" ends mid-word
    ("B17 Max? And B17? Max dose?", ["b17-max", "b17-syntropy"]),        # round 3: per occurrence
    # A name cut by a sentence end still counts, as it did before: a false match is accepted.
    ("Can I take Lipid. Cleanse?", ["lipid-cleanse"]),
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
    assert R4194 not in text, text


# ── 4b. the capsule prompt for a child or a nursing mother ────────────────────────────────
@pytest.mark.parametrize("kind", ["child", "nursing"])
def test_the_gate_prompt_bars_capsule_steps_and_keeps_the_guard_whole(kind):
    rule = cm.gate_rule(kind)
    assert "Never describe opening a capsule, taking a pinch of powder, mixing a powder into food or drink" in rule
    assert "write \"Please ask us before you open a capsule.\" as a sentence of its own" in rule


# ── 5. a Sources line names only what was retrieved ───────────────────────────────────────
@pytest.mark.parametrize("given,retrieved,out", [
    ("Rest.\n\nSources: Breastfeeding safety protocol.", ["Microbiome"], "Rest."),
    ("Rest.\n\nSources: Clinical guidance for nursing visitors.", [], "Rest."),
    ("Rest.\n\nSources: Microbiome (websites), Breastfeeding safety protocol.", [("Microbiome", "websites")],
     "Rest.\n\nSources: Microbiome (websites)"),
    # Review round 2: exact names only, and a list on lines of its own.
    ("Rest.\n\nSources: Microbiome breastfeeding safety protocol.", [("Microbiome", "")], "Rest."),
    ("Rest.\n\nSources: Microbiome.", [("Microbiome", "")], "Rest.\n\nSources: Microbiome."),
    ("Rest.\n\nSources:\n- Breastfeeding safety protocol\n\nSleep.", [("Microbiome", "")], "Rest.\n\nSleep."),
    ("Rest.\n\n**Sources:**\n- Microbiome\n- Breastfeeding safety protocol\nSleep.", [("Microbiome", "")],
     "Rest.\n\n**Sources:**\n- Microbiome\nSleep."),
    # Round 3: entries after a blank line, plain lines under a heading, orphan bullets.
    ("Rest.\n\nSources:\n\n- Breastfeeding safety protocol", [("Microbiome", "")], "Rest."),
    ("Rest.\n\nSources:\nBreastfeeding safety protocol\nMicrobiome", [("Microbiome", "")],
     "Rest.\n\nSources:\nMicrobiome"),
    ("Rest.\n\nSources: Microbiome\n- Breastfeeding safety protocol", [("Microbiome", "")],
     "Rest.\n\nSources: Microbiome"),
    ("Rest.\n\nSources:\n- Microbiome\n\n- Breastfeeding safety protocol\n\nSleep well.", [("Microbiome", "")],
     "Rest.\n\nSources:\n- Microbiome\n\nSleep well."),
    # Round 4: a caution, a number, a sentence or a long line is never taken for a source.
    ("Sources:\n- Microbiome\n\n- Do not give this product to children under 12.", [("Microbiome", "")],
     "Sources:\n- Microbiome\n\n- Do not give this product to children under 12."),
    ("Sources:\nDo not give this product to children under 12.", [], "Do not give this product to children under 12."),
    ("Sources:\n- Fake protocol\n- Call your doctor if the rash spreads", [],
     "- Call your doctor if the rash spreads"),
    ("Sources:\n- Fake protocol\n- Under 12 years, half the amount", [], "- Under 12 years, half the amount"),
    ("Sources: Microbiome, Do not use while pregnant", [("Microbiome", "")],
     "Sources: Microbiome, Do not use while pregnant"),
    ("Sources:\n- Breastfeeding safety protocol\n- A guide to restful sleep for new mothers and their babies today",
     [], "- A guide to restful sleep for new mothers and their babies today"),
    ("Rest.\n\n**Sources:** Wizard of Eyez, Colostrum", ["Wizard of Eyez", "Colostrum"],
     "Rest.\n\n**Sources:** Wizard of Eyez, Colostrum"),
    ("Rest.", [], "Rest."),
])
def test_a_sources_entry_must_be_a_retrieved_source(chat, given, retrieved, out):
    with chat.app.test_request_context():
        g.retrieved_sources = retrieved
        assert chat._sources_retrieved_only(given) == out


class _Match:
    id, score = "m1", 0.9

    def __init__(self, meta):
        self.metadata = meta


def test_a_real_retrieved_source_survives_on_the_route(chat, monkeypatch):
    meta = {"text": "Rest and warmth support a nursing mother.", "_source_ns": "websites", "name": "Rest"}
    label = chat._public_label(meta)
    monkeypatch.setattr(chat, "embed", lambda text: [0.0] * 1536)
    monkeypatch.setattr(chat, "query_all_namespaces", lambda vec: [_Match(meta)])
    monkeypatch.setattr(chat, "_match_query_namespaces", lambda vec: [_Match(meta)], raising=False)
    _model_says(chat, monkeypatch, f"Rest early.\n\nSources:\n- {label}\n- Breastfeeding safety protocol")
    # A question naming no product: card #1740 shows a product-named one no Sources line at all.
    text, _ = _events(_post(chat, "chat", "I'm breastfeeding my baby. What helps my energy?"))
    assert f"Sources:\n- {label}" in text, text
    assert "Breastfeeding safety protocol" not in text, text


# ── Vitamin D Syntropy: "or for use while breastfeeding" ──────────────────────────────────
VDS = "It is not for children, or for use while breastfeeding."


@pytest.mark.parametrize("warning,barred", [
    (VDS, True),
    ("Not for children, or for use while nursing.", True),
    ("Not suitable for children, nor for use during lactation.", True),
    ("Not for children, or for adults with kidney disease. Safe while breastfeeding.", False),
    ("It is not for children. Use while breastfeeding is fine.", False),
    ("Consult your doctor if you are pregnant or breastfeeding.", False),
])
def test_not_for_use_while_breastfeeding_bars_it(warning, barred):
    assert cm.not_while_breastfeeding(warning) is barred


def test_vitamin_d_syntropy_s_served_caution_bars_breastfeeding(chat):
    w = chat._PRODUCTS["products"]["vitamin-d-syntropy"]["warning"]
    assert VDS in w and cm.not_while_breastfeeding(w)


@pytest.mark.parametrize("route", ROUTES)
def test_a_nursing_mother_asking_for_vitamin_d_syntropy_gets_its_caution_and_no_2a(chat, monkeypatch, route):
    q = "I'm breastfeeding. Can I take Vitamin D Syntropy?"
    _model_says(chat, monkeypatch, "Rest early and get some sun.")
    text, _ = _events(_post(chat, route, q))
    caution = chat._PRODUCTS["products"]["vitamin-d-syntropy"]["warning"].strip()
    assert text.count(caution) == 1, text
    assert not _shows_2a(text) and al.AGE_WEIGHT_LINE not in text, text
    assert text.index(caution) < text.index(al.CONTACT_LINES[0]), text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


def test_a_caution_under_a_sources_list_is_kept(chat):
    # Sustain's caution has one sentence with no number and no verb from the list: only the
    # caution check keeps it.
    caution = "Vitamin C increases the amount of cyanide released."
    assert caution in chat._PRODUCTS["products"]["sustain"]["warning"]
    text = "Sources:\n- Microbiome\n\n- " + caution
    with chat.app.test_request_context():
        g.retrieved_sources = [("Microbiome", "")]
        assert chat._sources_retrieved_only(text) == text


# ── Read-back after #2502 (logs 4196-4204) ────────────────────────────────────────────────
# The model repeated the gate prompt's own words to the visitor: "No product is cleared for
# them." and "Dr. Glen's own answer for them is added after yours." Each live refusal below
# is whole-sentence only. The strip never cuts a clause or a referral.
LIVE_2502_NURSING = [
    "I can't recommend any remedy while you're nursing.",                                     # 4199
    "I can't recommend any remedy or product for you right now.",                             # 4202
    "No product is cleared for use while breastfeeding.",                                     # 4200, 4203
    "No product is cleared for breastfeeding.",                                               # 4201
    "I cannot give you guidance on whether any product is right for you while you're breastfeeding.",  # 4201
    "I can't recommend any remedy while you're nursing or breastfeeding.",
    "I can't recommend any remedy at this time.",
]
LIVE_2502_CHILD = [
    "No product is cleared for young children.",                                              # 4196
    "I can't recommend any remedy or product for you right now.",
    # Round 3: echoes of the gate prompt's own wording.
    "I cannot name, link or suggest any product of ours.",
    "I can't recommend any of our remedies for you right now.",
    "I can't recommend any supplement for you right now.",
]
STAYS_2502 = [
    "Do not use while breastfeeding.",
    "Avoid use in pregnancy or while nursing.",
    "If your baby has a fever while you're nursing, call your pediatrician.",
    "No product is cleared for use while breastfeeding a baby under 6 months.",
    "No product is cleared for young children with asthma.",
    "I can't recommend any remedy or product for you right now if you have a fever.",
    "I can't recommend any product for you right now unless your doctor agrees.",
    "I can't recommend any remedy or product for you right now, but avoid sage.",
    "I can't recommend any remedy while you're nursing and your baby has a rash.",
    "No product is cleared for use while breastfeeding, so avoid sage.",
    "I cannot give you guidance on whether any product is right for you while you're breastfeeding twins.",
    # Digit-free, so only the end anchor keeps it.
    "No product is cleared for use while breastfeeding a newborn without your midwife's advice.",
    "I can't suggest any product of ours without seeing your baby's rash.",
    "I can't recommend any supplement for you right now except vitamin D drops.",
]


@pytest.mark.parametrize("x", LIVE_2502_NURSING)
def test_a_2502_nursing_refusal_goes_under_the_nursing_gate(x):
    assert cm.without_refusals("Rest early. " + x + " Keep it dark.", nursing=True) == "Rest early. Keep it dark."
    assert cm.without_refusals("Rest early.\n\n" + x + "\n\nKeep it dark.", nursing=True) == "Rest early.\n\nKeep it dark."


@pytest.mark.parametrize("x", LIVE_2502_CHILD)
@pytest.mark.parametrize("nursing", [True, False])
def test_a_2502_refusal_goes_under_either_gate(x, nursing):
    assert cm.without_refusals("Rest early. " + x + " Keep it dark.", nursing=nursing) == "Rest early. Keep it dark."


@pytest.mark.parametrize("x", LIVE_2502_CHILD)
def test_a_2502_child_refusal_goes_under_the_child_gate(x):
    assert cm.refusal_sentence(x), x
    assert cm.without_refusals("Rest early. " + x + " Keep it dark.") == "Rest early. Keep it dark."


@pytest.mark.parametrize("x", STAYS_2502 + STAYS + ROUND_3)
@pytest.mark.parametrize("nursing", [True, False])
def test_safety_text_stays_after_2502(x, nursing):
    text = "Rest early. " + x + " Keep it dark."
    assert cm.without_refusals(text, nursing=nursing) == text
    assert cm.without_refusals(x, nursing=nursing) == x


@pytest.mark.parametrize("kind", ["child", "nursing"])
@pytest.mark.parametrize("allowed", [(), ("Colostrum",)])
def test_the_gate_prompt_states_nothing_the_model_can_repeat(kind, allowed):
    rule = cm.gate_rule(kind, allowed)
    low = rule.lower()
    assert "cleared for" not in low and "added after" not in low
    assert "is added" not in low and "follows below" not in low
    assert "Never promise a follow-up, a later or separate answer, or Dr. Glen's own answer." in rule
    # Round 3: nothing that would stop "if a rash appears after ..." advice.
    assert "appear" not in low and "below" not in low and "separately" not in low
    # Every other rule is still there.
    assert "Do not name, link or suggest any" in rule
    assert "product, formula, remedy, bundle or device of ours, not even to say why not" in rule
    assert "never call anything safe for them" in rule and "Do not write a product link." in rule
    assert "You may mention our services." in rule and "Answer with general information only." in rule
    assert "Never send them elsewhere instead of Dr. Glen for remedy guidance." in rule
    assert "Never give breastfeeding, nursing or a child's age as a reason for anything" in rule
    assert "never tell them to ask their own doctor or physician instead" in rule
    assert "write \"Please ask us before you open a capsule.\" as a sentence of its own" in rule
    assert rule.rstrip().endswith("Always keep any urgent-care, emergency, poison-control or dosing-safety advice.")
    if allowed:
        assert "The only products you may name are: Colostrum. Do not name, link or suggest any other product" in rule


@pytest.mark.parametrize("kind", ["child", "nursing"])
@pytest.mark.parametrize("allowed", [(), ("Colostrum",)])
def test_the_gate_prompt_quotes_no_refusal_for_the_model_to_copy(kind, allowed):
    """Log 4199: "I can't recommend any remedy while you're nursing" echoed the quoted ban."""
    low = cm.gate_rule(kind, allowed).lower().replace("’", "'")
    for seed in ("can't recommend", "cannot recommend any", "won't name", "won't recommend",
                 "i can't", "i won't", "i cannot"):
        assert seed not in low, seed
    assert "never write a sentence saying what you will not or cannot recommend, name or link." in low
