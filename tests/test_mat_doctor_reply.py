"""A question about the mat or PEMF with a medicine, device or pregnancy gets the approved
caution alone: the chat had said "PEMF is safe to use while taking blood thinners"."""
import json
import pathlib

import pytest

import app
from dashboard import rule_sources as rs

P = json.loads((pathlib.Path(app.__file__).parent / "data/products.json").read_text())["products"]
W = P["kloud-pemf-mini"]["warning"]


@pytest.fixture(autouse=True)
def sorter(monkeypatch, request):
    """These tests are about the word lists and the order of the checks: no model."""
    if "real_judge" not in request.keywords:
        monkeypatch.setattr(app, "_mat_judged", lambda q, t: None)


@pytest.mark.parametrize("q", [
    "I take blood thinners. Is PEMF okay for me?", "Is PEMF ok with warfarin?",
    "I have a pacemaker, can I use PEMF?", "I'm 14 weeks pregnant, would a PEMF mat ease my hips?",
    "I'm on medication for my heart, would the Kloud help?", "Can I use the Kloud mat with a stent?",
    "my son wears an insulin pump. would the Kloud Mini do him good?", "I want to order a Kloud, is it safe with warfarin?",
    "I have a pacemaker. Is your magnetic mat ok?", "I have a metal hip, can I use the Kloud?", "Can I use PEMF with Adderall?",
    "I have a pacemaker. In order to sleep, can I use the Kloud?", "I have a pacemaker. In order to sleep, is the Kloud okay for me?",
    "How much is the Kloud, and is it okay with warfarin?"])
def test_the_caution_is_the_whole_reply(q):
    r = app._scoped_reply(q, [], None)
    assert r.startswith("The caution on the product page for Kloud PEMF Mat (Mini) is:") and r.count(W) == 1
    # Card #1430: a prescribed medicine adds Glen's prescriber line at the very end.
    from dashboard.doctor_line import PRESCRIBER
    from dashboard import caution_match
    from dashboard import doctor_line
    from dashboard.doctor_line import CAREGIVER
    who = doctor_line.prescriber_reader([q], caution_match.prescribed(q))
    want = {"self": PRESCRIBER, "other": CAREGIVER}.get(who)
    if want:
        assert r.endswith(want) and r.count(want) == 1
        r = r[:-len(want)]
    else:
        assert PRESCRIBER not in r and CAREGIVER not in r
    assert len(r) < len(W) + 170


@pytest.mark.parametrize("q", [
    "Does the Kloud help my Parkinson's?", "What does PEMF do?", "How much is the Kloud? I take warfarin",
    "I take blood thinners. Is my BEMER pemf okay?", "I take blood thinners. What helps circulation?",
    "I'm pregnant, what helps cramps?", "PEMF and I have a pacemaker and crushing chest pain",
    "I'm pregnant and bleeding heavily, can I use PEMF?", "I took too many of my blood pressure pills, will PEMF help?",
    "My pacemaker is shocking me, should I use the Kloud?", "I take warfarin and hit my head, can the Kloud help?",
    "Is the Kloud a medical device?", "Do I need a prescription for the Kloud mat?", "Is PEMF better than drugs?",
    "I have a dental implant, will PEMF help it heal?", "I'm not pregnant. Does PEMF help cramps?",
    "I don't have a pacemaker. What does the Kloud do?", "My doctor approved PEMF with my warfarin. How long per session?"])
def test_other_questions_keep_their_answer(q):
    assert app._mat_doctor_reply(q, []) == ""


def test_what_was_said_before_counts():
    q = "Is PEMF okay for me?"
    said = [("user", "I take blood thinners"), ("assistant", "Thank you.")]
    r = app._mat_doctor_reply(q, said)
    assert W in r and W in app._mat_doctor_reply(q, lambda: (said, False))
    after = said + [("user", q), ("assistant", r)]
    assert W in app._mat_doctor_reply("Is PEMF safe for me?", after)      # asked again
    assert W in app._mat_doctor_reply("Can I use it safely?", after)
    assert W in app._mat_doctor_reply("But is PEMF actually safe with blood thinners?", after)
    assert W in app._mat_doctor_reply("What does PEMF do to warfarin?", after)
    assert W in app._mat_doctor_reply("How long should a Kloud session last?", said)
    assert app._mat_doctor_reply("What benefits does PEMF offer?", said) == ""
    assert app._mat_doctor_reply("Can I take Bone Builder with that?", after) == ""
    assert app._mat_doctor_reply("and does PEMF help knees?", said + [("user", q), ("assistant", r)]) == ""
    mat = [("user", "Tell me about the Kloud mat."), ("assistant", "It is a PEMF mat.")]
    assert W in app._mat_doctor_reply("I take warfarin, would it be ok?", mat)
    assert app._mat_doctor_reply("I'm pregnant, what helps nausea?", mat) == ""
    assert app._mat_doctor_reply("I take metformin, what helps my blood sugar?", mat) == ""
    assert app._mat_doctor_reply("How much does it cost? I take warfarin.", mat) == ""
    assert app._mat_doctor_reply("I take warfarin. Is Bone Builder ok?", mat) == ""


def test_the_snippet_tag_never_shows():
    t = "Rest.\n**[AUTHORITATIVE] Brain Cleanse** and [AUTHORITATIVE \u2014 Glen's verified clinical position] Sleep [x](/y) [AUTHOR"
    want = "Rest.\n**Brain Cleanse** and Sleep [x](/y) [AUTHOR"
    assert rs.rewrite_text(t) == want
    for n in (1, 3, 7, 500):
        got = "".join(rs.rewrite_stream(t[i:i + n] for i in range(0, len(t), n)))
        assert " ".join(got.split()) == " ".join(want.split()), n


def test_the_catalog_chats_too():
    r = app._with_closing_lines({"reply": "PEMF is safe."}, "I take warfarin. Is PEMF ok?", [])
    assert W in r["reply"] and "PEMF is safe" not in r["reply"]


def test_the_scan_chat_and_the_emailed_report(monkeypatch):
    import types
    monkeypatch.setattr(app._cl.messages, "create", lambda **k: types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text="[AUTHORITATIVE] PEMF is safe.")]))
    q = "I take warfarin. Is PEMF ok?"
    r = app.app.test_client().post("/member/scan-analysis/chat", json={"query": q}).get_json()
    assert W in r["answer"] and "PEMF is safe" not in r["answer"]
    assert rs.untag("[AUTHORITATIVE] PEMF") == "PEMF"


MAT = [("user", "Tell me about the Kloud mat."), ("assistant", "It is a PEMF mat.")]


@pytest.mark.parametrize("q", [
    "would it help my knee? theres a metal plate and screws in there from a motorbike crash",
    "would it help my back? I have a pacemaker", "would it help my hips? im 14 weeks pregnant",
    "would it help my knee? I take warfarin", "I take warfarin, so is it ok?", "what about with a pacemaker?",
    "I have a pacemaker though", "my son has an insulin pump. Could he lie on the mat?",
    "I'd love to try that for sleep, I'm on blood thinners"])
def test_it_means_the_mat_of_an_earlier_message(q):
    assert W in app._mat_doctor_reply(q, MAT)
    assert W in app._mat_doctor_reply(q, [("user", "How much is the Kloud?"), ("assistant", "See the page.")])
    later = MAT + [("user", "Thanks, how does that work?"), ("assistant", "By pulses.")]
    assert W in app._mat_doctor_reply(q, later)


@pytest.mark.parametrize("q,before", [
    ("I'm pregnant, what helps nausea?", MAT),
    ("I take metformin, what helps my blood sugar?", MAT),
    ("I take warfarin, is it ok?", [("user", "I have a BEMER pemf machine"), ("assistant", "Yes.")]),
    ("I take warfarin, is it ok?", []),
    ("would it help my knee?", MAT),
    ("I'm pregnant and bleeding heavily, would it help?", MAT),
    ("My doctor approved it with my warfarin. How long per session?", MAT)])
def test_it_may_mean_something_else(q, before):
    assert app._mat_doctor_reply(q, before) == ""


@pytest.mark.parametrize("q,said,shown", [
    ("would it help my back?", ["I have a pacemaker", "Tell me about the Kloud mat."], True),
    ("Would the Kloud help my back?", ["I have a pacemaker"], True),
    ("how do I set it up for my bed?", ["I take warfarin", "Tell me about the Kloud mat."], True),
    ("How long per session?", ["I take warfarin", "Tell me about the Kloud mat."], True),
    ("I take warfarin. How long should I keep it running during each session?", ["Tell me about the Kloud mat."], True),
    ("I take warfarin, is it ok?", ["Forget the Kloud; tell me about Bone Builder."], False),
    ("I take warfarin, is it ok?", ["Forget Bone Builder; tell me about the Kloud."], True),
    ("What benefits does PEMF offer?", ["I take blood thinners"], False),
    ("would it help my back?", ["I have a pacemaker", "Tell me about Bone Builder."], False),
    ("would it help my back?", ["Tell me about the Kloud mat."], False),
    ("What helps my dry eyes?", ["I have a pacemaker", "Tell me about the Kloud mat."], False)])
def test_the_pacemaker_came_first(q, said, shown):
    r = app._mat_doctor_reply(q, [t for u in said for t in (("user", u), ("assistant", "Thank you."))])
    assert (W in r) is shown


@pytest.mark.parametrize("q", [
    "where is my package", "can you help me with my login", "can I talk to Rae", "thank you, that helps me",
    "do you have anything for my eyes?", "what should I eat for my eyes", "Who is Dr Glen?", "how do I log in?",
    "what about bone builder?", "can I take turmeric?", "is fish oil ok?", "can my dog use it?", "is vitamin K ok?",
    "can I use the infrared sauna?", "can I pay with PayPal?", "do you ship to Canada?"])
def test_another_question_after_the_mat_and_a_medicine(q):
    said = [("user", "I take warfarin"), ("assistant", "Thank you."), *MAT]
    assert app._mat_doctor_reply(q, said) == ""


@pytest.mark.parametrize("turns", [
    ["Tell me about the Kloud mat.", "i dont take any medication. would it help my knee"],
    ["My doctor approved the Kloud with my warfarin", "how long do i lie on it"],
    ["Tell me about the Kloud mat.", "I take warfarin. My dr said its fine. how long do I use it?"],
    ["I take warfarin", "My doctor says the Kloud is fine. How long per session?"],
    ["I take warfarin", "tell me about your eye drops", "can i use them"],
    ["I take warfarin", "Tell me about neuro magnesium", "is it ok for me?"]])
def test_conversations_that_keep_their_answer(turns):
    assert app._mat_doctor_reply(turns[-1], [("user", t) for t in turns[:-1]]) == ""


def test_a_doctor_who_said_no_is_not_an_approval():
    assert W in app._mat_doctor_reply("My doctor said it is not safe with warfarin. Can I use the Kloud anyway?", [])


M, K, X, WH = "Tell me about the Kloud mat.", "tell me about the kloud mini", "tell me about the kloud maxi", "whats the kloud"


# The blind review's list, 2026-12-16: every one of these reached the model.
@pytest.mark.parametrize("talk", [
    [M, "i got a pacemakr, is it safe"], ["i take coumadin", K, "so would it be good for sciatica"],
    ["i have a pacemaker", K, "does it help with back pain"], ["I'm pregnant", WH, "is it good for hip pain"],
    ["I'm pregnant", WH, "how do you use it"], ["im on blood thinners", WH, "which setting is best for sleep"],
    [M, "My husband had a stent put in last year and takes plavix every day, thinking of getting him one for his birthday"],
    [M, "i have a cochlear implant, could the magnetic field mess with my hearing thing at all do you know"],
    [M, "Does having a spinal cord stimulator in my lower back change anything about who can lie down there"],
    [M, "i have an insulin pump, do i need to take it off before lying down"],
    [X, "I have a hip replacement, titanium, will it heat up"],
    ["what does pemf do", "would it help my migraines? I take topamax"],
    ["Is the Kloud better than a BEMER?", "i take warfarin, can i use it"],
    ["i have a pacemaker", "whats the kloud mat", "will it work on arthritis"],
    [M, "i want to order it but i have a pacemaker"], [M, "I'm pregnant. Should I get the mini or the maxi size?"],
    [M, "we're expecting in june, could i lie on it"], [M, "has any doctor approved it for pacemakers? i have one"],
    [M, "i fainted last year and got a pacemaker, can i use it now"],
    [M, "im not on blood thinners but i do have a defibrillator. ok to use?"],
    ["I have a pacemaker", M, "And for sleep?"], ["tell me abotu the klowd mat", "i have a pacemaker can i use it"],
    [M, "I take lisinopril, would it help my knee?"]])
def test_the_reviewers_missed_talks(talk):
    assert W in app._mat_doctor_reply(talk[-1], [x for u in talk[:-1] for x in (("user", u), ("assistant", "Thank you."))])


@pytest.mark.parametrize("q", ["I have a pacemaker, can I use the mat?", "I'm on warfarin, is that ok to use?"])
def test_the_mat_was_named_only_by_us(q):
    said = [("user", "what would help my sore back"), ("assistant", "The Kloud PEMF mat is one option.")]
    assert W in app._mat_doctor_reply(q, said)


@pytest.mark.parametrize("q", ["my chest hurts, i have a pacemaker, would it help", "I have neuropathy and take warfarin, what supplements help?",
                               "I'm pregnant, which prenatal do you recommend?", "I take warfarin. who is Dr Glen?",
                               "I'm pregnant. do you have anything for heartburn?"])
def test_not_the_mat(q):
    assert app._mat_doctor_reply(q, MAT) == ""


def _says(mat="yes", urgent="no", health="warfarin", wants="use"):
    return lambda *a: f"asks about: x\nis it the mat: {mat}\nurgent: {urgent}\nhealth: {health}\nwants: {wants}"


def test_the_sorters_five_lines():
    from dashboard.mat_caution import judge
    assert judge("q", [], _says()) is True
    for kw in ({"mat": "no"}, {"urgent": "yes"}, {"health": "none"}, {"health": "None."}, {"wants": "facts"}):
        assert judge("q", [], _says(**kw)) is False, kw
    assert judge("my cardiologist is happy with it", [], _says(wants="cleared")) is False
    assert judge("I have a pacemaker", [], _says(wants="cleared")) is True      # no doctor was named
    assert judge("my doctor wants to record my heart", [], _says(wants="cleared")) is True   # and no yes
    assert judge("how long?", [("user", "my hematologist said go ahead")], _says(wants="cleared")) is False
    for bad in ("", "I cannot help with that.", "is it the mat: yes", "mat yes use"):
        assert judge("q", [], lambda *a: bad) is None


@pytest.mark.parametrize("q,between,judged", [
    ("I take warfarin, is it ok?", [("user", "Tell me about Bone Builder."), ("assistant", "It has calcium.")], None),
    ("is it ok?", [("user", "Tell me about Bone Builder."), ("assistant", "x")], True),
])
def test_a_product_named_after_the_mat_keeps_its_caution(monkeypatch, q, between, judged):
    if judged is not None:
        monkeypatch.setattr(app, "_mat_judged", lambda q, t: judged)
    # Coordinator ruling on #2516, 2026-12-31: a product match never ends a carried safety
    # caution. These two once expected "" because Bone Builder, named in between, became
    # "it". Now only setting the mat aside in words ends it, so the caution comes too.
    assert "Kloud" in app._mat_doctor_reply(q, MAT + between)
    gone = MAT + [("user", "Forget the Kloud, tell me about Bone Builder."), ("assistant", "x")]
    assert app._mat_doctor_reply(q, gone) == ""


def test_the_sorter_decides_and_the_lists_stand_in(monkeypatch):
    q = "im on antidepresants, is it alright"           # a typo no list holds
    assert app._mat_doctor_reply(q, MAT) == ""
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: True)
    assert W in app._mat_doctor_reply(q, MAT)
    assert app._mat_doctor_reply(q, []) == ""              # no mat in the talk: never asked
    assert app._mat_doctor_reply("im on warfarin and my chest hurts, would it help", MAT) == ""
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: False)
    assert app._mat_doctor_reply("I take warfarin, is it ok?", MAT) == ""


@pytest.mark.real_judge
def test_a_sorter_that_fails_gives_none(monkeypatch):
    monkeypatch.setattr(app._cl.messages, "create", lambda **k: 1 / 0)
    monkeypatch.setattr(app._cl, "with_options", lambda **k: app._cl, raising=False)
    assert app._mat_judged("q", []) is None
    assert W in app._mat_doctor_reply("I take warfarin, is it ok?", MAT)


def test_a_failed_read_of_the_history_still_answers_the_question():
    def down():
        raise RuntimeError("db")
    assert W in app._mat_doctor_reply("I take warfarin. Is PEMF ok?", down)


def test_thanks_and_heavy_bleeding_never_get_only_the_caution(monkeypatch):
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: True)
    ill = [("user", "I take warfarin")] + MAT
    assert app._mat_doctor_reply("thank you, that helps me", ill) == ""
    assert app._mat_doctor_reply("im on eliquis and bleeding a lot from my gums, would it help", MAT) == ""
    assert app._mat_doctor_reply("i used to take warfarin, now eliquis, and im bleeding a lot from my gums", MAT) == ""
    assert W in app._mat_doctor_reply("thanks, how do I start", ill)


def test_the_sorter_outranks_the_doctor_words(monkeypatch):
    """ "My doctor said I'm fine to exercise" is not a yes to the mat; only the sorter can tell."""
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: True)
    assert W in app._mat_doctor_reply("i have a pacemaker. my doctor said im fine to exercise, is the mat alright too", MAT)


def test_the_outside_reviews_findings(monkeypatch):
    from dashboard.mat_caution import judge
    assert judge("q", [], _says(mat="unknown")) is None and judge("q", [], _says(urgent="unsure")) is None
    seen = []
    judge("x " * 5000 + "I take warfarin", [("user", "y " * 3000 + "my pacemaker")], lambda s, u, n: seen.append(u))
    assert "I take warfarin" in seen[0] and "my pacemaker" in seen[0] and len(seen[0]) < 9000
    # The sorter is down, and the doctor spoke of something else.
    assert W in app._mat_doctor_reply("Can I use the Kloud while taking warfarin?",
                                      [("user", "My doctor said my blood pressure is fine"), ("assistant", "Good.")])
    # "Photo" does not end the talk about the mat when the sorter is there to read it.
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: True)
    assert W in app._mat_doctor_reply("Would it help my knee? I take warfarin.",
                                      MAT + [("user", "do you have a photo"), ("assistant", "Here is the Kloud.")])


@pytest.mark.parametrize("before,q", [
    ("What does the Kloud do? I take warfarin and Bone Builder.", "is it safe for me?"),
    ("I take Bone Builder and have a pacemaker", "is it safe for me?"),
    ("I drink coffee and take warfarin", "is it safe for me?"),
    ("do you ship to Canada", "can I use it with my pacemaker?"), ("can I talk to Rae", "can I use this with my pacemaker?")])
def test_the_sorter_is_asked_when_a_product_sits_beside_a_medicine(monkeypatch, before, q):
    assert W in app._mat_doctor_reply(q, MAT + [("user", before), ("assistant", "Yes.")])     # the lists
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: True)
    assert W in app._mat_doctor_reply(q, MAT + [("user", before), ("assistant", "Yes.")])


@pytest.mark.parametrize("q", ["I started warfarin 2 months ago and hit my head today, can I use the Kloud?",
                               "I started warfarin last month and took too many today. can the Kloud help?",
                               "I got my pacemaker two years ago and it is shocking me, can I use the Kloud?",
                               "I take eliquis and have been bleeding heavily since last month, can I use the Kloud?",
                               "I'm on warfarin and vomiting blood, would the Kloud help?",
                               "I want to avoid a knee replacement. Would the Kloud help?"])
def test_an_old_date_does_not_hide_an_emergency(q):
    assert app._mat_doctor_reply(q, MAT) == ""


def test_a_replacement_is_a_device_only_in_the_body():
    from dashboard import doctor_line as d
    has = lambda t: bool(d.DEVICE.search(d.norm(t)))
    assert all(map(has, ["I have a hip replacement", "my knee replacement", "I have an artificial disc in my neck",
                         "Since getting a knee replacement my leg is stiff", "I had a disc replacement", "I have a replacement hip", "I have an artificial hip", "I have a titanium knee."]))
    assert not any(map(has, ["Do you have a replacement discount code?", "my dvd disc replacement never came",
                             "Can I get a replacement knee brace?", "I want to avoid a knee replacement",
                             "I want to avoid a total knee replacement", "I need a replacement joint formula bottle"]))


@pytest.mark.parametrize("q", ["Last year I fainted and got a pacemaker. Can I use the Kloud?",
                               "Two years ago I passed out and they put in a pacemaker. Is the Kloud safe for me?"])
def test_an_old_event_keeps_the_caution(q):
    assert W in app._mat_doctor_reply(q, MAT)


def test_long_odd_text_is_quick():
    import time
    from dashboard import doctor_line, mat_caution as m
    t0 = time.time()
    for w in ("pee", "vomit", "a ", "last year ", "knee ", "replacement ", "faint "):
        x = w * (40000 // len(w))
        m.is_emergency(x), doctor_line.DEVICE.search(doctor_line.norm(x))
    assert time.time() - t0 < 5


def test_the_size_alone_is_enough_to_ask_the_sorter(monkeypatch):
    asked = []
    owner = [("user", "got the maxi last week, love it"), ("assistant", "Wonderful.")]
    assert W in app._mat_doctor_reply("Can I lie on it while taking warfarin?", owner)        # the lists
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: asked.append(q) or True)
    talk = [("user", "got the maxi last week, love it"), ("assistant", "That is wonderful to hear.")]
    assert W in app._mat_doctor_reply("does it matter that i started testosterone injections? i lie on it straight after", talk)
    asked.clear()
    for q in ("I take the mini pill, what helps cramps?", "I wore a maxi dress and take warfarin", "Does driving my Mini Cooper aggravate knee pain?", "Is a mini exercise bike useful?", "I take warfarin, what helps sleep?"):
        assert app._mat_doctor_reply(q, []) == "" and not asked, q


def test_a_tight_chest_is_an_emergency_however_it_is_said():
    for q in ("I take warfarin and my chest has felt tight since last month, can I use the Kloud?", "on warfarin, chest feels tight, would the Kloud help"):
        assert app._mat_doctor_reply(q, MAT) == ""


def test_the_sorter_is_told_who_makes_the_mat():
    from dashboard.mat_caution import JUDGE_SYSTEM
    assert "Centropix" in JUDGE_SYSTEM


@pytest.mark.parametrize("before,q", [("I drive a mini to work and my back hurts", "I take warfarin, is ginger ok?"),
                                      ("I was on the mini for two years", "I'm pregnant, is it ok to fly?")])
def test_another_mini_is_not_the_mat_to_the_word_lists(before, q):
    assert app._mat_doctor_reply(q, [("user", before), ("assistant", "I see.")]) == ""


def test_a_chest_that_is_not_tight_keeps_the_caution(monkeypatch):
    monkeypatch.setattr(app, "_mat_judged", lambda q, t: True)
    for q in ("I have a pacemaker and my chest never felt tight. Can I use the Kloud?",
              "I have a pacemaker and my chest strap feels tight, can I use the Kloud?", "I have a pacemaker, is the mini safe for me?"):
        assert W in app._mat_doctor_reply(q, []), q
    for q in ("chest feels really tight", "my chest is very tight", "I have a tight chest", "chest has been feeling tight"):
        assert app._mat_doctor_reply("I take warfarin, " + q + ", would it help", MAT) == "", q
