"""Card #1315 (Glen, 2026-12-22, "approved with changes"): the five-beat brief stays as it is,
and an answer that touches a medicine the visitor takes tells them to consult the prescriber.
The doctor sentence of card #1297 is not added on top of it."""
import hashlib

from dashboard import doctor_line
from dashboard.doctor_line import PRESCRIBER, SENTENCE
from tests.test_scoped_answers import appmod  # noqa: F401

# Beats 1-5 of _brief_synth_instruction() on origin/main b51d9fd3, before this change.
# Glen: "I see no reason to abandon the five-part pattern." A change here needs his yes.
_BEATS_SHA = "a23b2c388ef2304a51fcbf140465ed5b7485baf5f77954e48b36e416fe9d4ad1"


def _beats(text):
    return text[text.index("BRIEF — INCLUDE"):text.index("READINESS TRIAGE GOVERNS")]


def test_sentence_is_glens_wording():
    assert PRESCRIBER == ("Please consult your prescribing doctor about any changes or additions "
                          "to your plan for self-healing.")


def test_brief_asks_for_the_sentence_only_when_a_medicine_comes_up(appmod):  # noqa: F811
    instr = appmod._brief_synth_instruction()
    assert instr.count(PRESCRIBER) == 1
    rule = appmod._PRESCRIBER_RULE
    assert rule in instr
    assert "when the answer touches a medicine the visitor takes" in rule
    assert "When no medicine of theirs comes up, leave the sentence out." in rule
    assert "Never\n  tell them to stop, reduce or change a medicine" in rule
    assert "never imply that Dr. Glen treats\n  or prescribes" in rule


def test_five_beats_unchanged(appmod):  # noqa: F811
    beats = _beats(appmod._brief_synth_instruction())
    assert hashlib.sha256(beats.encode()).hexdigest() == _BEATS_SHA
    assert PRESCRIBER not in beats


def test_doctor_sentence_not_added_twice():
    q = "I have a stent and take Plavix, what helps my circulation?"
    assert doctor_line.mentioned(q)
    assert doctor_line.line(q, "Try Circulation Formula.") == "\n\n" + SENTENCE
    with_it = "Try Circulation Formula.\n\n" + PRESCRIBER
    assert doctor_line.line(q, with_it) == ""
    # Rewrapped by the stream, it is still the same sentence.
    assert doctor_line.line(q, with_it.replace(" any changes", "\nany changes")) == ""


def test_closing_lines_say_it_once(appmod):  # noqa: F811
    q = "I have a stent and take Plavix, what helps my circulation?"
    tail = appmod._closing_lines(q, "Try more greens.\n\n" + PRESCRIBER)
    assert SENTENCE not in tail
    assert appmod._closing_lines(q, "Try more greens.").endswith(SENTENCE)
