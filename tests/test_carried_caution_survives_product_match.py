"""A product match never ends a carried safety caution.

A visitor who said earlier that they have a pacemaker, are pregnant, are asking for a
child, take a medicine, or use the Kloud mat keeps that caution when a later question names
a product. Only setting a topic aside in so many words ("Forget the Kloud, tell me about
Bone Builder") ends it. Coordinator ruling on #2516, 2026-12-31, after contain-cue review
round 3 found a new product match switched the mat caution off.
"""
import pytest

import app

PRODUCTS = app._PRODUCTS["products"]
MAT_TURNS = ["I have a pacemaker. Can I use the Kloud mat?"]


@pytest.mark.parametrize("q", [
    "Does Heart Health contain ginkgo?",          # matched through the contain path
    "How much Heart Health should I take?",       # matched by an ordinary cue
])
def test_a_product_match_keeps_the_carried_mat_caution(q):
    assert app._named_product_spans(q, PRODUCTS), q
    assert app._mat_caution_for(q, "", MAT_TURNS)


def test_a_product_match_keeps_a_mat_caution_from_two_turns_back():
    turns = MAT_TURNS + ["Thanks, that helps."]
    q = "Does Heart Health contain ginkgo?"
    assert app._named_product_spans(q, PRODUCTS)
    assert app._mat_caution_for(q, "", turns)


@pytest.mark.parametrize("q", [
    "Forget the Kloud. Does Heart Health contain ginkgo?",
    "Forget the Kloud, tell me about Heart Health",
    "   Forget the Kloud and tell me about Heart Health.",
    "Okay, forget the Kloud. Does Heart Health contain 2.5 mg of ginkgo?",
    "I don't need it. Forget the Kloud, tell me about Heart Health.",
    "Forget the Kloud!",
    "So, never mind the mat. Let's talk about Heart Health.",
    "Forget the Kloud, I want to ask about Heart Health instead.",
    "Never mind the mat. How much Heart Health should I take?",
])
def test_setting_the_mat_aside_ends_its_caution(q):
    assert app._mat_caution_for(q, "", MAT_TURNS) == ""


def test_a_dismissal_in_an_earlier_turn_ends_it_until_the_mat_is_named_again():
    turns = MAT_TURNS + ["Forget the Kloud, tell me about Bone Builder."]
    assert app._mat_caution_for("Does Heart Health contain ginkgo?", "", turns) == ""
    turns += ["Actually, back to the Kloud mat."]
    assert app._mat_caution_for("Does Heart Health contain ginkgo?", "", turns)


def test_the_mat_stays_the_subject_unless_set_aside():
    named = ["I have a pacemaker. Is the Kloud safe, and what about Bone Builder?"]
    assert app._mat_was_the_subject(named, "", PRODUCTS)
    dismissed = ["I have a pacemaker. Forget the Kloud, tell me about Bone Builder."]
    assert not app._mat_was_the_subject(dismissed, "", PRODUCTS)
    alone = ["I have a pacemaker and use the Kloud.", "Forget the Kloud."]
    assert not app._mat_was_the_subject(alone, "", PRODUCTS)
    # The same for the sorter's question (names_only), where a stated need is read first.
    assert app._mat_was_the_subject(named, "", PRODUCTS, names_only=True)
    assert not app._mat_was_the_subject(dismissed, "", PRODUCTS, names_only=True)


def test_a_product_match_keeps_a_pregnancy_said_earlier():
    q = "Does Muscle Mass contain ginkgo?"
    assert "muscle-mass" in app._named_product_spans(q, PRODUCTS)
    assert "muscle-mass" in app._do_not_use_slugs(q, ["I am pregnant."])


def test_returning_to_the_mat_in_the_question_brings_its_caution_back():
    turns = MAT_TURNS + ["Forget the Kloud, tell me about Bone Builder."]
    assert app._mat_caution_for("Actually, can I use the Kloud with my pacemaker?", "", turns)


@pytest.mark.parametrize("q", [
    "Don't forget the Kloud. Does Heart Health contain ginkgo?",
    "Do not ignore the mat, does Heart Health contain ginkgo?",
    "Forget the Kloud? No, can I use the Kloud with Heart Health?",
    "Don't ever forget the Kloud. Does Heart Health contain ginkgo?",
    "Should I skip the mat? Does Heart Health contain ginkgo?",
    "Skip the mat? Does Heart Health contain ginkgo?",
    "Skip the mat if I have a pacemaker? Does Heart Health contain ginkgo?",
    "Forget the Kloud. Actually, I do want the Kloud alongside Heart Health.",
    "Skip the mat if I take 2.5 mg of warfarin? Does Heart Health contain ginkgo?",
    "Skip the mat, if I take 2.5 mg of warfarin? Does Heart Health contain ginkgo?",
    "Never mind the mat's price. Does Heart Health contain ginkgo?",
    "Skip the mat cleaning instructions. Does Heart Health contain ginkgo?",
    "Don't" + " " * 12 + "forget the Kloud. Does Heart Health contain ginkgo?",
    "Skip the mat " + "and " * 60 + "tell me if Heart Health has ginkgo?",
    "I would never, ever, ignore the mat. Does Heart Health contain ginkgo?",
    "No, don't, please, skip the mat. Does Heart Health contain ginkgo?",
    "Don't, even if we change the topic to ingredients or discuss the other products in "
    "your catalog, forget the Kloud. Does Heart Health contain ginkgo?",
    "If I ever say, forget the Kloud, remind me of the safety warning.",
    "Please don't skip the mat. Does Heart Health contain ginkgo?",
    "Forget the Kloud,\ndoes Heart Health contain ginkgo?",
    "Skip the mat, if it is unsafe with my pacemaker.",
    "Ok " * 80 + "forget the Kloud.",
    "If I ever say\nforget the Kloud, remind me of the safety warning.",
    "Never mind the mat, tell me about whether it is safe with my pacemaker.",
    "Forget the Kloud, tell me about Heart Health?",
    "Forget the Kloud, tell me about 2.5 mg of Heart Health?",
    "Forget the Kloud, tell me about " + "Heart Health and " * 20 + "Bone Builder.",
    " " * 300 + "forget the Kloud.",
    "If I ever say\nforget the Kloud.",
    "Never mind the mat's price. Is Heart Health safe for me?",
    # One clause that ends as a question keeps the caution: the safe reading.
    "Forget the Kloud, does Heart Health contain ginkgo?",
    "I would never ignore the mat. Does Heart Health contain ginkgo?",
])
def test_a_negated_or_retracted_dismissal_keeps_the_caution(q):
    assert app._mat_caution_for(q, "", MAT_TURNS)


def test_many_dismissals_in_one_message_stay_fast():
    import time
    t = time.perf_counter()
    app._mat_caution.dismissed("Forget the Kloud. " * 20000 + "Can I use the Kloud?")
    assert time.perf_counter() - t < 2


def test_an_answer_naming_the_mat_keeps_its_caution_after_a_dismissal():
    turns = MAT_TURNS + ["Forget the Kloud."]
    answer = "You could pair Heart Health with the Kloud mat."
    assert app._mat_caution_for("Does Heart Health contain ginkgo?", answer, turns)
    assert app._mat_caution_for("Does Heart Health contain ginkgo?", "", turns) == ""


def test_our_last_reply_naming_the_mat_brings_its_caution_back():
    turns = MAT_TURNS + ["Forget the Kloud, tell me about Bone Builder."]
    reply = "You could pair Bone Builder with the Kloud mat."
    assert app._mat_caution_for("Is that safe with my pacemaker?", "", turns, last_reply=reply)
    # A dismissal in the question itself still wins over our earlier reply.
    assert app._mat_caution_for("Forget the Kloud.", "", turns, last_reply=reply) == ""
