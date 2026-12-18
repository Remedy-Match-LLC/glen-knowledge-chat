"""The chat never calls a product safe for what the visitor has told it (card #1312's live
check, 2026-12-17: logs 3955, 3956, 3960, 3967 and 3978)."""
import pytest

import app
from dashboard import doctor_line, no_vouching as nv
from tests.test_caution_match import _Model

WARFARIN = "I take warfarin. What helps me sleep?"

# The live answers first, word for word.
VOUCHES = [
    "Both formulations are safe while breastfeeding; the ingredients pass into milk only in trace amounts and do not interfere with lactation.",
    "It's gentle enough for a breastfeeding parent and designed to work quickly.",
    "Both are formulated to support sleep without the high-dose single ingredients that typically conflict with warfarin.",
    "Glen's clinical approach focuses on calming the nervous system without interfering with your medication's work.",
    "Magnesium (around 200–250 mg, age-appropriate) has research backing for sleep.",
    "**PEMF is safe to use while taking blood thinners — magnetic fields do not interfere with anticoagulation.**",
    "[Sleep Syntropy](https://x.com/p) is completely safe during pregnancy.",
    "It won’t interact with your medication.",
    "There are no known interactions with Synthroid.",
    "You can safely take it with your thyroid medication.",
    "It is compatible with warfarin.",
    "It's well tolerated by children.",
    "It's a safe option for your son.",
    "It does not pass into breast milk.",
    "None of the ingredients thin the blood or raise bleeding risk.",
    "There's no problem taking it alongside Eliquis.",
    "You can take it with your blood thinner without worry.",
    "Nothing in it would interfere with your insulin pump.",
    "It poses no risk to your baby.",
    "Both are considered safe, but check with your doctor.",
]
WARNS = [
    "It is not safe with warfarin.",
    "This product may not be safe while breastfeeding.",
    "Ask your doctor whether it is safe with warfarin.",
    "Check with your pharmacist that it does not interact with your medication.",
    "Do not take it without asking your doctor, as it may interact with warfarin.",
    "Avoid in pregnancy or while breastfeeding.",
    "I can't tell you it is safe for your son.",
    "Ginkgo can interact with blood thinners.",
    "There is no evidence it is safe in pregnancy.",
    "Never assume a supplement is safe with warfarin.",
    "Few herbs are safe with warfarin.",
    "Natural does not mean safe for a baby.",
    "We do not know if it is safe for children.",
    "Take it at least 4 hours apart so it does not interfere with your thyroid medication.",
    "That said, the source material doesn't address warfarin interactions directly.",
    "Pregnancy changes what your body can safely process, and PEMF devices need to stay off the table until after you deliver.",
    "Dosages under 100 mg a day are well-tolerated; higher doses can cause headache and chest pain.",
    "Ashwagandha may be safe for up to three months.",
    # Sentences the live chat wrote that must reach the visitor.
    "**Before you order, confirm with your pharmacist that Brain Cleanse is safe alongside warfarin.**",
    "That's the gap: a sleep remedy that works beautifully for most people may not be safe for you without your doctor's input first.",
    'They\'ll give you a yes, no, or "safe at this dose" answer specific to your blood levels.',
    "To receive personalized guidance on what's safe for you during pregnancy, please add your first and last name and agree to our Terms of Service.",
    "Most dental care products don't interact with warfarin, but Dental Powder contains L-arginine, which can affect bleeding and clotting in some people.",
    "The question of whether Dental Powder works safely alongside warfarin is one you'll want to discuss directly with the doctor who prescribed it.",
    'Ask them directly: "Is this device safe for my pacemaker?"',
    "Sleep Syntropy helps you relax at bedtime.",
]


@pytest.mark.parametrize("s", VOUCHES)
def test_a_sentence_that_vouches(s):
    assert nv.vouches(s)


@pytest.mark.parametrize("s", WARNS)
def test_a_warning_is_never_taken_for_one(s):
    assert not nv.vouches(s)


def test_no_product_caution_is_ever_taken_out():
    products = app._PRODUCTS["products"]
    held = [p["warning"] for p in products.values() if p.get("warning")]
    assert len(held) > 50
    for w in held:
        assert nv.clean(w) == w


@pytest.mark.parametrize("q, earlier, yes", [
    (WARFARIN, [], True),
    ("What helps me sleep? I'm breastfeeding.", [], True),
    ("my son sleeps badly", [], True),
    ("I'm pregnant, what helps?", [], True),
    ("which one is best?", [WARFARIN], True),
    ("what helps me sleep?", [], False),
    ("I'm not breastfeeding. What helps sleep?", [], False),
])
def test_when_it_applies(q, earlier, yes):
    assert nv.applies(q, earlier) is yes


ANSWER = ("Rest matters.\n\n- **Sleep Syntropy** helps you relax. It is safe with warfarin.\n"
          "- Keep the room dark.\n\nAsk your doctor whether it is safe with warfarin. Dr. Glen agrees.\n\n⟦CHIPS⟧ Is it safe for me | Tell me more")


@pytest.mark.parametrize("size", [1, 3, 7, 1000])
def test_only_the_vouching_sentence_goes_however_the_text_arrives(size):
    out = "".join(nv.stream(ANSWER[i:i + size] for i in range(0, len(ANSWER), size)))
    assert out == ANSWER.replace("It is safe with warfarin.", "")


@pytest.mark.parametrize("text", ["Plain answer.\n\nTwo lines.\n", "", "One (e.g. this) costs 2.5 mg. Done", "a\n\n\nb  \n"])
def test_an_answer_without_one_is_not_changed_at_all(text):
    assert "".join(nv.stream(iter(text))) == text == nv.clean(text)


def test_a_heading_with_nothing_left_under_it_goes_too():
    text = "Rest helps.\n\n**Safety**\n\nIt is safe with warfarin.\n\n## More\n- It is safe with warfarin.\n\n**What helps**\n- Rest."
    out = "".join(nv.stream(iter(text)))
    assert nv.clean("Rest.\n\n**It is safe with warfarin.**\n\nSleep.").split() == ["Rest.", "Sleep."]
    assert "Safety" not in out and "More" not in out and out.endswith("**What helps**\n- Rest.")


def test_an_answer_with_nothing_left_sends_them_to_their_doctor():
    assert nv.clean("Yes, it is safe with warfarin.") == doctor_line.SENTENCE
    out = nv.clean("Yes, it is safe with warfarin.\n⟦CHIPS⟧ Tell me more")
    assert doctor_line.SENTENCE in out and out.endswith("\n⟦CHIPS⟧ Tell me more")


def _ask(monkeypatch, q, answer, earlier=()):
    m = _Model(answer)
    monkeypatch.setattr(app, "_cl", m)
    return "".join(app._client_tokens(q, list(earlier), system="S", messages=[{"role": "user", "content": q}])), m


def test_the_chat_takes_it_out_and_tells_the_model(monkeypatch):
    out, m = _ask(monkeypatch, WARFARIN, ANSWER)
    assert "It is safe with warfarin" not in out and "whether it is safe with warfarin" in out
    assert m.calls[0]["system"] == "S" + nv.RULE


def test_any_other_question_is_left_alone(monkeypatch):
    out, m = _ask(monkeypatch, "what helps sleep?", ANSWER)
    assert out == ANSWER and m.calls[0]["system"] == "S"


def test_a_child_answer_is_read_too(monkeypatch):
    out, m = _ask(monkeypatch, "my 6 year old son sleeps badly, what helps?", "Keep the room dark. Magnesium is safe for children.")
    assert "safe for children" not in out and "Keep the room dark." in out
    assert nv.RULE in m.calls[0]["system"]


def test_a_route_that_does_not_stream(monkeypatch):
    m = _Model(ANSWER)
    monkeypatch.setattr(app, "_cl", m)
    out = app._client_text(WARFARIN, [], system="S", messages=[])
    assert "It is safe with warfarin" not in out and m.calls[0]["system"].endswith(nv.RULE)


def test_a_catalog_chat():
    said = [{"role": "user", "content": WARFARIN}]
    assert nv.RULE in app._catalog_for("which one?", said, [], "")[1]
    assert nv.RULE not in app._catalog_for("what helps sleep?", [], [], "")[1]
    out = app._with_closing_lines({"reply": "Try rest. It is safe with warfarin."}, "which one?", said)
    assert "Try rest." in out["reply"] and "safe with warfarin" not in out["reply"]


@pytest.mark.parametrize("s", [
    "Try a formula without the herbal compounds (like high-dose valerian or passionflower) that interact with blood thinners.",
    "This is not because these formulas are risky.",
    "Some approaches work *with* warfarin rather than against it.",
])
def test_the_shapes_that_got_through_on_18_december(s):
    assert nv.vouches(s)


@pytest.mark.parametrize("s", ["Ginkgo can be risky with warfarin.", "Some herbs work against warfarin.",
                               "Kava is not harmless for the liver.", "Do not combine it with warfarin; it is dangerous."])
def test_a_warning_about_risk_is_not_caught(s):
    assert not nv.vouches(s)


def test_working_with_the_body_is_not_a_medicine_reassurance():
    assert not nv.vouches("These formulas work with your body rather than against it.")


def test_without_the_herbs_that_complicate_warfarin_is_a_reassurance():
    assert nv.vouches("They support sleep onset without the herbal agents that complicate warfarin therapy.")
    assert not nv.vouches("St John's wort can complicate warfarin dosing.")
