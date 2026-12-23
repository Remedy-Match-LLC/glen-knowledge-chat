"""Card #1506 (Glen approved 2026-12-23T18:21:03Z): card #1297's sentence says "their doctor"
when the visitor asks about someone else, and stays "your doctor" when they ask for
themselves. One word, nothing else."""
import pytest

from dashboard import doctor_line as d

YOURS = "Please check with your doctor before using any product or device for this."
THEIRS = "Please check with their doctor before using any product or device for this."


def test_the_two_sentences_differ_by_one_word():
    assert d.SENTENCE == YOURS and d.THEIR_SENTENCE == THEIRS


@pytest.mark.parametrize("q", [
    "my son wears an insulin pump, what helps him sleep?",
    "my daughter is pregnant, what helps her nausea?",
    "is this safe for a 6 year old?",
    "can kids take this?",
    "my wife is expecting, can she take it?",
    "my husband has a pacemaker, is PEMF ok?",
    "grandma has a pacemaker, is PEMF ok for her?",
    "my baby is teething",
    # Review round 2.
    "Is this safe for my wife while pregnant?",
    "she is pregnant, what helps?",
    "my 3yo has a cough",
    "for my mom, she has a pacemaker",
    "my daughter is 14 and pregnant",
])
def test_someone_else_gets_their_doctor(q):
    assert d.asked_for(q) == "other"
    assert d.line(q, "Some answer.") == "\n\n" + THEIRS


@pytest.mark.parametrize("q", [
    "I am pregnant, is Nerve Pulse ok?",
    "I have a pacemaker, can I use the Kloud?",
    "what can I take, I have a CGM",
    "I am 15, can I take this?",
    "i am 16 and pregnant",
    "we are expecting, what should I take?",
    # Both: a tie goes to the visitor, as with the prescriber line.
    "I am pregnant and my son has an insulin pump",
    # Review round 2.
    "I am a 15 year old, can I take this?",
    "I am pregnant; my husband has a pacemaker. Can I take this?",
    "I'm 7 months pregnant",
    "I have a pacemaker and so does my dad",
])
def test_the_visitor_themselves_gets_your_doctor(q):
    assert d.asked_for(q) == "self"
    assert d.line(q, "Some answer.") == "\n\n" + YOURS


@pytest.mark.parametrize("already", [YOURS, THEIRS])
def test_never_a_second_copy_in_either_form(already):
    assert d.line("my son has an insulin pump", "Answer. " + already) == ""
    assert d.line("I have a pacemaker", "Answer. " + already) == ""


def test_no_child_pregnancy_or_device_adds_nothing():
    assert d.line("what helps my husband sleep?", "Some answer.") == ""
    assert d.sentence("what helps my husband sleep?") == YOURS
