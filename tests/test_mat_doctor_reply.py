"""A question about the mat or PEMF with a medicine, device or pregnancy gets the approved
caution alone: the chat had said "PEMF is safe to use while taking blood thinners"."""
import json
import pathlib

import pytest

import app
from dashboard import rule_sources as rs

P = json.loads((pathlib.Path(app.__file__).parent / "data/products.json").read_text())["products"]
W = P["kloud-pemf-mini"]["warning"]


@pytest.mark.parametrize("q", [
    "I take blood thinners. Is PEMF okay for me?", "Is PEMF ok with warfarin?",
    "I have a pacemaker, can I use PEMF?", "I'm 14 weeks pregnant, would a PEMF mat ease my hips?",
    "I'm on medication for my heart, would the Kloud help?", "Can I use the Kloud mat with a stent?",
    "my son wears an insulin pump. would the Kloud Mini do him good?"])
def test_the_caution_is_the_whole_reply(q):
    r = app._scoped_reply(q, [], None)
    assert r.startswith("The caution on the product page for Kloud PEMF Mat (Mini) is:") and r.count(W) == 1
    assert len(r) < len(W) + 170


@pytest.mark.parametrize("q", [
    "Does the Kloud help my Parkinson's?", "What does PEMF do?", "How much is the Kloud? I take warfarin",
    "I take blood thinners. Is my BEMER pemf okay?", "I take blood thinners. What helps circulation?",
    "I'm pregnant, what helps cramps?", "PEMF and I have a pacemaker and crushing chest pain"])
def test_other_questions_keep_their_answer(q):
    assert app._mat_doctor_reply(q, []) == ""


def test_what_was_said_before_counts_once():
    q = "Is PEMF okay for me?"
    said = [("user", "I take blood thinners"), ("assistant", "Thank you.")]
    r = app._mat_doctor_reply(q, said)
    assert W in r and W in app._mat_doctor_reply(q, lambda: (said, False))
    assert app._mat_doctor_reply("and does PEMF help knees?", said + [("user", q), ("assistant", r)]) == ""
    mat = [("user", "Tell me about the Kloud mat."), ("assistant", "It is a PEMF mat.")]
    assert W in app._mat_doctor_reply("I take warfarin, would it be ok?", mat)
    assert app._mat_doctor_reply("I take warfarin. Is Bone Builder ok?", mat) == ""


def test_the_snippet_tag_never_shows():
    t = "Rest.\n**[AUTHORITATIVE] Brain Cleanse** and [AUTHORITATIVE \u2014 Glen's verified clinical position] Sleep [x](/y) [AUTHOR"
    want = "Rest.\n**Brain Cleanse** and Sleep [x](/y) [AUTHOR"
    assert rs.rewrite_text(t) == want
    for n in (1, 3, 7, 500):
        got = "".join(rs.rewrite_stream(t[i:i + n] for i in range(0, len(t), n)))
        assert " ".join(got.split()) == " ".join(want.split()), n
