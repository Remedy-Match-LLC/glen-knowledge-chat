"""Card #1315 (Glen, 2026-12-22, "approved with changes"): the five-beat brief stays as it is,
and an answer that touches a medicine the visitor takes tells them to consult the prescriber.
The doctor sentence of card #1297 is not added on top of it."""
import hashlib

import pytest

from dashboard import doctor_line
from dashboard.doctor_line import CAREGIVER, PRESCRIBER, SENTENCE
from tests.test_scoped_answers import appmod  # noqa: F401

# Beats 1-5 of _brief_synth_instruction() on origin/main b51d9fd3, before this change.
# Glen: "I see no reason to abandon the five-part pattern." A change here needs his yes.
_BEATS_SHA = "a23b2c388ef2304a51fcbf140465ed5b7485baf5f77954e48b36e416fe9d4ad1"


def _beats(text):
    return text[text.index("BRIEF — INCLUDE"):text.index("READINESS TRIAGE GOVERNS")]


def test_sentence_is_glens_wording():
    # Card #1430 (approved 2026-12-23): clinical's two sentences, word for word.
    assert PRESCRIBER == ("Please talk with your prescribing doctor before making any changes or "
                          "additions to your plan for self-healing. Any change to what they "
                          "prescribed is for you and your doctor to decide together.")


@pytest.mark.parametrize("q", [
    "My doctor has me doing physical therapy twice a week", "Can I halve my dose?",
    "my mom takes lisinopril", "can I come off prednisone", "I am on Eliquis", "I take insulin",
    "I take medications for my heart", "I'm on gabapentin", "I'm on thyroid medicine",
    "I take blood pressure pills", "should I keep taking my pills?", "can I come off my thyroid hormone",
    "my kid uses an EpiPen", "could this replace my medication?"])
def test_more_ways_to_say_a_prescribed_treatment(q):
    from dashboard import caution_match
    assert caution_match.prescribed(q) or doctor_line.prescriber_applies([q])


@pytest.mark.parametrize("q", [
    "I am not taking any medication", "I only take over-the-counter medication",
    "What is insulin resistance?", "is baby aspirin ok", "I take ibuprofen", "how do I stop snacking",
    "I eat less sugar now", "What medications interact with turmeric?", "Do any medications deplete magnesium?",
    "I need some treatments for acne", "I need therapy for my knee", "can I sleep without pills",
    "should I drop my daily dose of vitamin D", "skip a dose of magnesium?",
    "how do I increase my dose of vitamin C", "I take melatonin"])
def test_not_a_prescribed_treatment(q):
    from dashboard import caution_match
    assert not (caution_match.prescribed(q) or doctor_line.prescriber_applies([q]))


def test_the_line_is_never_added_twice_even_bolded():
    assert doctor_line.prescriber_line("A.\n\n**" + PRESCRIBER + "**") == ""
    assert doctor_line.prescriber_line("A.\n\n" + CAREGIVER, "other") == ""


def test_a_line_written_mid_answer_still_gets_the_line_last():
    """Review: present but not last is not enough; the approved line must end the answer."""
    assert doctor_line.prescriber_line("A.\n\n" + PRESCRIBER + "\n\nCaution: x") == "\n\n" + PRESCRIBER


@pytest.mark.parametrize("q,who", [
    ("Can someone stop dialysis?", "self"), ("Can I halve my dose? I take vitamin D.", "self"),
    ("I take vitamin D and my mom takes lisinopril", "other"),
    ("My chemotherapy is ongoing; my mom takes warfarin", "self"),
    ("Can I reduce my dose of ibuprofen?", ""), ("Should I stop my OTC medication?", ""),
    ("What are chemotherapy and radiation therapy?", ""), ("I am not on chemotherapy", ""),
    ("I used to take gabapentin", ""), ("should I drop my daily dose of vitamin D", ""),
])
def test_review_round_two_cases(q, who):
    from dashboard import caution_match
    assert doctor_line.prescriber_reader([q], caution_match.prescribed(q)) == who


def test_a_failed_medicine_list_still_picks_the_caregiver_form(appmod, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(appmod._caution_match, "prescribed", boom)
    assert appmod._doctor_line("My mom takes lisinopril", "A.").endswith(CAREGIVER)


def test_every_form_carries_the_guard_and_never_the_line(appmod):  # noqa: F811
    """Card #1430: code adds the line, so the model never sees it. It is told the guard."""
    rule = appmod._PRESCRIBER_RULE
    flat = " ".join(rule.split())
    assert "should stop, reduce, replace, skip or delay a prescribed medicine or treatment" in flat
    assert "Never imply that Dr. Glen treats or prescribes." in flat
    assert "Do not write a sentence sending them to their prescribing doctor" in flat
    assert PRESCRIBER not in rule
    instr = appmod._brief_synth_instruction()
    assert rule in instr and PRESCRIBER not in instr


def test_five_beats_unchanged(appmod):  # noqa: F811
    beats = _beats(appmod._brief_synth_instruction())
    assert hashlib.sha256(beats.encode()).hexdigest() == _BEATS_SHA
    assert PRESCRIBER not in beats


def test_card_1297_sentence_keeps_its_place_beside_the_prescriber_line():
    """Review round 2: the earlier approved sentence is not dropped for the new line."""
    q = "I have a stent and take Plavix, what helps my circulation?"
    assert doctor_line.line(q, "Try Circulation Formula.") == "\n\n" + SENTENCE
    assert doctor_line.line(q, "Try Circulation Formula.\n\n" + PRESCRIBER) == "\n\n" + SENTENCE


def test_doctor_sentence_kept_when_only_a_doctor_is_named():
    q = "I have a stent and take Plavix, what helps my circulation?"
    assert doctor_line.line(q, "Ask your doctor about it.") == "\n\n" + SENTENCE


def test_closing_lines_end_with_the_approved_line_for_a_medicine(appmod):  # noqa: F811
    q = "I have a stent and take Plavix, what helps my circulation?"
    tail = appmod._closing_lines(q, "Try more greens.")
    # The stent keeps card #1297's sentence; the prescriber line comes last.
    assert tail == "\n\n" + SENTENCE + "\n\n" + PRESCRIBER
    # Already at the end: not added again.
    assert PRESCRIBER not in appmod._closing_lines(q, "Try more greens.\n\n" + SENTENCE + "\n\n" + PRESCRIBER)


@pytest.mark.parametrize("turns", [
    ["I take metformin. What helps energy?"],
    ["What helps energy?", "I'm on a statin by the way"],            # an earlier turn
    ["Can I stop my blood pressure meds if I take this?"],            # stopping, in general
    ["Could this replace my medication?"],
    ["Is it ok to cut back on my insulin?"],
    ["My doctor prescribed levothyroxine."],
    ["I'm on chemo."],
])
def test_the_line_follows_a_prescribed_treatment_or_a_question_about_stopping(appmod, turns):  # noqa: F811
    *prior, q = turns
    assert appmod._closing_lines(q, "Some answer.", prior).endswith(PRESCRIBER)


@pytest.mark.parametrize("q", ["What helps me sleep?", "Is magnesium good for cramps?",
                               "How do I stop snacking at night?"])
def test_no_line_without_a_prescribed_treatment(appmod, q):  # noqa: F811
    assert PRESCRIBER not in appmod._closing_lines(q, "Some answer.", [])


def test_the_line_repeats_on_a_later_turn(appmod):  # noqa: F811
    prior = ["I take warfarin.", "Thanks."]
    assert appmod._closing_lines("And should I stop it?", "Some answer.", prior).endswith(PRESCRIBER)


def test_a_failed_check_adds_the_line(appmod, monkeypatch):  # noqa: F811
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(appmod._doctor_line_mod, "prescriber_reader", boom)
    assert appmod._doctor_line("anything", "Some answer.").endswith(PRESCRIBER)


def _origin_long_form(is_logged_in, note):
    """_long_form_synth_instr as it was on origin/main b51d9fd3, before card #1315."""
    ns = {"_SOURCED_PRODUCT_NOTE": note}
    exec(_ORIGIN_LONG_FORM, ns)
    return ns["_long_form_synth_instr"](is_logged_in)


_ORIGIN_LONG_FORM = '''
def _long_form_synth_instr(is_logged_in):
    if is_logged_in:
        return (
            "Produce the BREAK & REBUILD LONG-FORM response — follow the "
            "6-step arc described in the system prompt (opening insight -> Justify the "
            "false belief -> Break -> Rebuild -> Journey -> The one thing + "
            "next step). Do NOT print a 'Hook' label; the opening insight is just "
            "the first line. Glen's voice, not Brunson's; practitioner-clinical, "
            "no hype. List sources at the end. "
            + _SOURCED_PRODUCT_NOTE + " "
            "If the question implies a single hidden assumption a brief answer would "
            "credit-then-question, make breaking THAT assumption the central belief "
            "you break and rebuild."
        )
    return (
        "Produce the EXTENDED FORMAT response — full clinical depth, "
        "mechanism, dosage ranges, supporting citations, edge cases. "
        + _SOURCED_PRODUCT_NOTE + " "
        "List sources at the end. "
        "If the question implies a single hidden assumption a brief answer would "
        "credit-then-question, make breaking THAT assumption the central belief "
        "you break and rebuild."
    )
'''


@pytest.mark.parametrize("logged_in", [True, False])
def test_long_form_carries_the_rule_and_is_otherwise_unchanged(appmod, logged_in):  # noqa: F811
    got = appmod._long_form_synth_instr(logged_in)
    assert PRESCRIBER not in got
    rule = appmod._PRESCRIBER_RULE
    assert got.endswith("\n\n" + rule)
    before = got[:-len("\n\n" + rule)]
    assert before == _origin_long_form(logged_in, appmod._SOURCED_PRODUCT_NOTE)


@pytest.mark.parametrize("long_form", [True, False])
def test_caution_answer_carries_the_rule(appmod, monkeypatch, long_form):  # noqa: F811
    monkeypatch.setattr(appmod, "_caution_subjects_asked", lambda *a, **k: True)
    for name in ("_caution_openings", "_not_on_label_lines", "_label_caffeine_lines"):
        monkeypatch.setattr(appmod, name, lambda *a, **k: [])
    got = appmod._caution_synth_instr("I take warfarin, what helps sleep?", [], long_form=long_form)
    assert appmod._PRESCRIBER_RULE in got and PRESCRIBER not in got


@pytest.mark.parametrize("long_form", [True, False])
def test_protocol_answer_carries_the_rule(appmod, monkeypatch, long_form):  # noqa: F811
    monkeypatch.setattr(appmod, "_has_protocol_source", lambda *a, **k: True)
    got = appmod._protocol_synth_instr(["x"], long_form=long_form)
    assert appmod._PRESCRIBER_RULE in got and PRESCRIBER not in got


def test_every_form_routes_through_one_rule(appmod):  # noqa: F811
    q = "I take Plavix, what helps circulation?"
    for mode, logged in (("brief", False), ("full", False), ("full", True)):
        assert appmod._PRESCRIBER_RULE in appmod._chat_synth_instr(q, [], mode, logged)


# ---- Card #1457: the caregiver form, Glen's exact words ----


def test_caregiver_wording_is_exact():
    assert CAREGIVER == (
        "Please talk with their prescribing doctor before making any changes or additions to their "
        "plan for self-healing. Any change to what the doctor prescribed is for the doctor to decide "
        "with them, or with the person legally able to decide for them.")


@pytest.mark.parametrize("q,who", [
    ("my mom takes lisinopril", "other"), ("my son wears an insulin pump", "other"),
    ("she is on eliquis", "other"), ("can my dad come off his statin?", "other"),
    ("I am on Eliquis", "self"), ("I take metformin and my husband takes warfarin", "self"),
    ("I stopped taking my lisinopril last week, is that ok?", "self"),
    ("Can I take turmeric with my blood pressure pills?", "self"),
    ("Is Brain Cleanse ok with metformin?", "self"),
    ("do steroids hurt the eyes?", ""), ("what does insulin do", ""),
    ("should I take medicines from the pharmacy for a cold", ""),
    # Review round 3.
    ("I've been on Lexapro for two years", "self"), ("Grandpa is on Coumadin", "other"),
    ("I take care of my mother who is on Eliquis", "other"),
    ("my mom's medications include lisinopril", "other"),
    ("I'm asking for a friend who takes Zoloft", "other"), ("my 8 year old is on Ritalin", "other"),
    ("She's on chemo, what can help her nausea?", "other"),
    ("I'm on Eliquis and my husband takes metformin", "self"), ("my wife and I both take statins", "self"),
    ("which medications cause hair loss?", ""), ("do statins deplete CoQ10?", ""),
    ("what is prednisone used for", ""), ("I take Advil for my back", ""),
    ("my son takes Tylenol for fever", ""), ("my mom wants to stop snacking", ""),
])
def test_who_the_line_is_for(q, who):
    from dashboard import caution_match
    assert doctor_line.prescriber_reader([q], caution_match.prescribed(q)) == who


def test_a_caregiver_gets_the_caregiver_line_last_and_only_once(appmod):
    tail = appmod._closing_lines("my mom takes lisinopril, what helps her sleep?", "Try chamomile.")
    assert tail.endswith("\n\n" + CAREGIVER) and PRESCRIBER not in tail
    assert appmod._doctor_line("my mom takes lisinopril", "A.\n\n" + CAREGIVER) == ""


def test_an_earlier_turn_about_someone_else_carries_the_caregiver_line(appmod):
    tail = appmod._doctor_line("what about sleep?", "Try chamomile.", ["my dad is on warfarin"])
    assert tail == "\n\n" + CAREGIVER


@pytest.mark.parametrize("q,who", [
    ("Is it safe to stop treatment?", "self"), ("Can I quit my therapy?", "self"),
    ("should I come off the meds", "self"), ("can I halve the dose", "self"),
    ("My metformin causes nausea and my mom takes warfarin", "self"),
    ("can my dad come off his statin?", "other"),
    ("how do I stop snacking", ""), ("should I drop my daily dose of vitamin D", ""),
    ("Can I reduce my dose of ibuprofen?", ""),
])
def test_clinical_rules_of_23_december(q, who):
    """A stopping question always gets a line; a tie goes to the client line."""
    from dashboard import caution_match
    assert doctor_line.prescriber_reader([q], caution_match.prescribed(q)) == who


@pytest.mark.parametrize("q,who", [
    ("should I stop my baby aspirin", "self"), ("can I stop taking aspirin after my stent", "self"),
    ("can I cut back on my 81 mg aspirin", "self"), ("can my dad come off his low dose aspirin", "other"),
    ("I take aspirin for a headache", ""), ("should I stop my fish oil", ""), ("is baby aspirin ok", ""),
])
def test_stopping_aspirin_is_a_prescribed_treatment_question(q, who):
    """Clinical, 23 Dec: after a stent, daily low-dose aspirin is prescribed treatment."""
    from dashboard import caution_match
    assert doctor_line.prescriber_reader([q], caution_match.prescribed(q)) == who
