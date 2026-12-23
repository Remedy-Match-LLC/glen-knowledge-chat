"""Cards #1312 and #1311 (2026-12-17): a suggested product's caution shows for a medicine, a
condition or breastfeeding it names, and a product that is not for children is not suggested
for a child."""
import contextlib
import json
import pathlib
from types import SimpleNamespace

import inspect
import types

import anthropic
import pytest

import app
from dashboard import caution_match as cm

P = json.loads((pathlib.Path(app.__file__).parent / "data/products.json").read_text())["products"]
W = {s: p.get("warning") or "" for s, p in P.items()}


@pytest.fixture(autouse=True)
def _every_product_cleared(monkeypatch):
    """Card #1444 put an ingredient allow-list in front of these cautions, and ships it
    empty, so every product is barred for a child or while nursing. These tests read the
    caution layer behind it, so here every product is cleared. tests/test_child_nursing_gate.py
    reads the allow-list itself."""
    monkeypatch.setattr(app._allowlist, "allowed_for",
                        lambda audiences, connect, path=None: set((app._PRODUCTS or {}).get("products") or {}))


@pytest.mark.parametrize("q,slug,shown", [
    ("I take warfarin, what helps me sleep?", "brain-cleanse", True),
    ("My husband is on Eliquis. Sleep ideas?", "sleep-syntropy", True),
    ("I am breastfeeding, what helps me sleep?", "brain-cleanse", True),
    ("I'm nursing my baby and exhausted", "sleep-syntropy", True),
    ("I have an overactive thyroid, what can help me sleep?", "thyroid-support", True),
    ("I have Graves' disease", "brain-cleanse", True),
    ("I take levothyroxine", "gastrozyme", True),
    ("I'm on lisinopril", "brain-cleanse", True),
    ("I take sertraline", "cinnamon-blue", True),
    ("I have lupus", "stress-release", True),
    ("I had breast cancer", "bone-builder", True),
    ("fatty liver here", "sleep-syntropy", True),
    ("I have kidney disease", "neuro-magnesium", True),
    ("I'm allergic to pineapple", "scar-silk", True),
    ("I have type 2 diabetes", "nerve-pulse", True),
    ("I have gallstones", "macular-wellness-lycopene", True),
    ("knee surgery next week", "brain-cleanse", True),
    ("I take metformin", "free-and-easy", True),
    ("I take levetiracetam", "neuro-magnesium", True),
    ("I have hypothyroidism", "thyroid-support", True),
    ("I have hyperthyroidism", "thyroid-support", True),
    ("Tirosint daily", "gastrozyme", True),
    ("I have thyriod trouble", "gastrozyme", True),
    ("6 weeks postpartum and nursing", "brain-cleanse", True),
    ("is it ok for nursing?", "brain-cleanse", True),
    ("I am brestfeeding", "brain-cleanse", True),
    ("exclusively pumping, so tired", "brain-cleanse", True),
    ("I have high BP", "virex", True),
    ("I take Diovan", "virex", True),
    ("I take wafarin", "clear-the-way", True),
    ("on elequis", "clear-the-way", True),
    ("I take anti-depressants", "cinnamon-blue", True),
    ("I have CKD", "neuro-magnesium", True),
    ("I have hep C", "brain-cleanse", True),
    ("I have RA", "stress-release", True),
    ("my MS is flaring", "stress-release", True),
    ("I take CellCept", "immune-modulation", True),
    ("my sugar is high", "nerve-pulse", True),
    ("I take Unisom", "brain-cleanse", True),
    ("Can I take this instead of my thyroid medication?", "gastrozyme", True),
    ("I can't sleep without my medication", "neuro-magnesium", True),
    ("I'm not taking warfarin with food", "clear-the-way", True),
    ("I didn't have surgery yet, it's next week", "brain-cleanse", True),
    ("I have no energy since my thyroid surgery", "gastrozyme", True),
    ("I have no thyroid", "gastrozyme", True),
    ("I don't have much energy and take warfarin, what helps?", "clear-the-way", True),
    ("I don't have diabetes and take warfarin", "clear-the-way", True),
    ("I never have energy and take levothyroxine", "gastrozyme", True),
    ("I take Seroquel", "neuro-magnesium", True),
    ("I don't have a thyroid", "gastrozyme", True),
    ("No luck with sleep, I take warfarin", "clear-the-way", True),
    # The caution does not name it, or the visitor did not say it.
    ("I'm not diabetic", "nerve-pulse", False),
    ("I don't have diabetes or thyroid problems", "thyroid-support", False),
    ("I prefer plant medicine", "neuro-magnesium", False),
    ("I don't like taking medicine", "neuro-magnesium", False),
    ("I'm a transplant from Ohio", "nerve-pulse", False),
    ("My period of insomnia is long", "lipid-zyme", False),
    ("I broke my glasses", "angiogenx", False),
    ("something natural instead of drugs", "neuro-magnesium", False),
    ("I take lisinopril", "clear-the-way", False),
    ("I'm allergic to peanuts", "scar-silk", False),
    ("I have gout", "brain-cleanse", False),
    ("What helps me sleep?", "brain-cleanse", False),
    ("I don't take any medications. What helps sleep?", "brain-cleanse", False),
    ("I don't have diabetes, just tired", "nerve-pulse", False),
    ("no thyroid problems, just tired", "gastrozyme", False),
    ("I want natural medicine for better sleep", "brain-cleanse", False),
    ("Can I order in April?", "brain-cleanse", False),
    ("My mother is in a nursing home and I sleep badly", "brain-cleanse", False),
    ("I run marathons and my lithium battery died", "neuro-magnesium", False),
])
def test_the_caution_names_what_they_said(q, slug, shown):
    assert W[slug]
    assert cm.touched(q, W[slug]) is shown
    assert (W[slug] in app._closing_lines(q, f"Try [it](/begin/product/{slug}).")) is shown


def test_the_caution_comes_alone_for_a_medicine():
    """No doctor sentence, and nothing about the medicine: only the approved caution."""
    t = app._closing_lines("I take warfarin, what helps me sleep?", "Brain Cleanse at bedtime.")
    # Card #1430: a visitor on a prescribed medicine also gets Glen's prescriber line, last.
    from dashboard.doctor_line import PRESCRIBER
    assert t == ("\n\n" + app._PRE_TERMS_CAUTION_LEAD.format(name="Brain Cleanse") + "\n\n"
                 + W["brain-cleanse"] + "\n\n" + PRESCRIBER)


def test_every_word_of_the_older_list_is_known_here():
    """app._CAUTION_SUBJECT_WORDS reads the same words for a named product."""
    skip = {"pregnan", "implanted device", "child", "alcohol", "caffeine", "injur"}
    # Too wide alone: "nursing home", "bleeding gums", "how do drugs work", a dental implant.
    plain = {"nursing", "bleeding", " operation", "implant", " drugs ", " my drug", " a drug for", " pills "}
    missed = [(k, w) for k, words in app._CAUTION_SUBJECT_WORDS.items() if k not in skip
              for w in words if len(w.strip()) > 4 and w not in plain and not cm.subjects(f"I have {w} now")]
    assert missed == []


def test_which_products_are_not_for_children():
    got = {s for s, w in W.items() if cm.not_for_children(w) and not P[s].get("inactive")}
    assert {"brain-cleanse", "sleep-syntropy", "ocuflow-bedtime", "moisturize", "clarity", "bone-builder", "thyroid-support",
            "b17-max", "b17-syntropy", "thermogenesis", "blood-cleanse", "vitamin-d-syntropy", "glucose-tolerance",
            "vitreous-vitality", "mercury-detox-syntropy-powder"} <= got
    assert not got & {"crystalline-clarity", "vein-support", "dental-powder", "nerve-pulse", "kloud-pemf-mini", "neuro-magnesium"}


@pytest.mark.parametrize("q,earlier,yes", [
    ("my son wears an insulin pump and sleeps badly, what helps?", [], True),
    ("what helps a 9 year old sleep?", [], True),
    ("I'm 15 and can't sleep. What helps me?", [], True),
    ("what would help him at bedtime?", ["my son sleeps badly"], True),
    ("which product?", ["my son sleeps badly"], True),
    ("Please help me. My daughter can't sleep", [], True),
    ("something for me to give my son", [], True),
    ("What helps my son's sleep?", [], True),
    ("What is good for my daughter's eczema?", [], True),
    ("what helps my toddler's constipation?", [], True),
    ("What helps my 8 year old sleep?", [], True),
    ("What helps my 8 year old's eczema?", [], True),
    ("I have a 9 year old who can't sleep. What helps?", [], True),
    ("I have a toddler who won't sleep", [], True),
    ("I have a son with ADHD, what helps focus?", [], True),
    ("I need something to improve my child's sleep", [], True),
    ("I need something for my 5 year old to sleep", [], True),
    ("I'm a teenager, what helps me sleep", [], True),
    ("my ten year old can't sleep", [], True),
    ("my preteen has acne", [], True),
    ("can I try that tonight?", ["my 6 year old can't sleep"], True),
    ("Can I use it every night?", ["my 6 year old can't sleep"], True),
    ("I've tried magnesium already. What else is there?", ["my 6 year old can't sleep"], True),
    ("I have tried that. What else?", ["my 6 year old can't sleep"], True),
    ("what can I give her for colic? I'm breastfeeding my baby", [], True),
    ("I'm looking for something natural", ["my son is 8 and can't sleep"], True),
    ("I'm worried, what helps with sleep?", ["my son is 8 and can't sleep"], True),
    ("I'm not sure. What do you recommend?", ["my son is 8 and can't sleep"], True),
    ("I'm ready to order, which one?", ["my son is 8 and can't sleep"], True),
    ("ok my husband agrees, what do you suggest?", ["my son is 8 and can't sleep"], True),
    ("how much would he take?", ["my son is 8 and can't sleep"], True),
    ("I have two kids with eczema, what helps?", [], True),
    ("I'm 45 and my son can't sleep. What helps?", [], True),
    ("My kids keep me up at night and I can't sleep. What helps?", [], False),
    ("I'm 45 with two children, what can I take for sleep?", [], False),
    ("My husband and I are trying for a baby. What supports fertility?", [], False),
    ("I've had eczema since I was a kid, what helps?", [], False),
    ("What helps sleep?", ["I have two kids"], False),
    ("what about me? I sleep badly too", ["my son sleeps badly"], False),
    ("and what helps me sleep?", ["my son sleeps badly"], False),
    ("My toddler wakes me at night, what helps me sleep?", [], False),
    ("which one is best?", ["My toddler wakes me at night, what helps me sleep?"], False),
    ("my son is 40 and sleeps badly", [], False),
    ("he is 40 actually", ["my son sleeps badly"], False),
    ("my mom is 70 and can't sleep", ["my son sleeps badly"], False),
    ("Breastfeeding my baby, what supports energy?", [], False),
    ("Mom of 3 kids, exhausted. What helps energy?", [], False),
    ("my adult son can't sleep", [], False),
    ("my son in law can't sleep", [], False),
    ("my daughter-in-law has MS", [], False),
    ("My son passed away, grief, what helps?", [], False),
    ("what helps sleep?", [], False),
])
def test_about_a_child(q, earlier, yes):
    assert cm.about_a_child(q, earlier) is yes


def test_the_list_holds_bundles_and_leaves_out_what_they_asked_about():
    b = app._not_for_children("my son sleeps badly")
    assert {"brain-cleanse", "sleep-syntropy", "sleep-bundle"} <= set(b) or "Sleep Bundle" in sum(b.values(), [])
    assert "neuro-magnesium" not in b
    for q, earlier in (("is Brain Cleanse ok for my son?", []), ("is brain cleanse ok for my son?", []),
                       ("why not?", ["is Brain Cleanse ok for my son?"]),
                       ("what are the side effects?", ["is Brain Cleanse ok for my son?"]),
                       ("Can he have 1 capsule?", ["is Brain Cleanse ok for my son?"]),
                       ("how much would he take?", ["is Brain Cleanse ok for my son?", "why not?"])):
        b = app._not_for_children(q, earlier)
        assert "brain-cleanse" not in b and "sleep-syntropy" in b, q
        assert "Sleep Bundle" in sum(b.values(), []), q              # it was not asked about
    assert "brain-cleanse" in app._not_for_children("what else helps him?", ["is Brain Cleanse ok for my son?"])
    assert "brain-cleanse" in app._not_for_children("is there something else like it for him?", ["is Brain Cleanse ok for my son?"])
    assert "clarity" not in app._not_for_children("is clarity ok for my son?")
    assert "clarity" not in app._not_for_children("Can my son have Clarity?")
    assert "clarity" not in app._not_for_children("Clarity?", ["my son can't focus"])
    assert "moisturize" not in app._not_for_children("is moisturize ok for my daughter?")
    assert "clarity" in app._not_for_children("my son needs mental clarity for school")
    assert app._not_for_children("what helps sleep?") == {}
    assert app._barred_pick("is Brain Cleanse ok for my son?", [], "Brain Cleanse", "brain-cleanse")   # no button


def _barred():
    """The child list, read inside a test, where every product is cleared (card #1444)."""
    return app._not_for_children("my son sleeps badly")


@pytest.mark.parametrize("text,named", [
    ("BrainCleanse", True), ("*Brain* Cleanse", True), ("Brain\nCleanse", True), ("brain-cleanse", True),
    ("Moisturize is a great fit for him.", True), ("Blushwood B17 Complex", True), ("try **Clarity** daily", True),
    ("the [page](/begin/buy/sleep-syntropy)", True), ("give him Clarity at noon", True), ("Sleep Synergy", True),
    ("For focus:\n- Clarity, 2 capsules daily", True), ("1. Clarity", True), ("Clarity and Neuro Magnesium both fit.", True),
    ("- Moisturize \u2013 1 capsule", True), ("\u27e6CHIPS\u27e7 Clarity | Rest", True), ("Try CLARITY for sleep.", True),
    ("Moisturize his skin after a bath.", False), ("Clarity of mind comes with sleep.", False),
    ("Neuro Magnesium cleanses the brain.", False), ("vitamin D from sunshine", False),
])
def test_names_one_of(text, named):
    assert app._names_one_of(text, _barred()) is named


@pytest.mark.parametrize("text,left", [
    ("Neuro Magnesium is a calming choice for evenings.\n\n**Brain Cleanse**\nTake 2 capsules at bedtime.",
     "Neuro Magnesium is a calming choice for evenings."),
    ("Keep it dark. You could also use Brain Cleanse. Take 2 capsules of it at bedtime.\n\nWalk outside daily.",
     "Keep it dark.\n\nWalk outside daily."),
    ("1. **Brain Cleanse**\n   - 2 capsules at bedtime\n2. **Neuro Magnesium**\n   - 1 scoop",
     "2. **Neuro Magnesium**\n   - 1 scoop"),
    ("Dr. Glen likes Brain Cleanse for sleep.", ""),
    ("- Neuro Magnesium\n- Brain Cleanse\nTake 2 capsules daily.\nRest early.", "- Neuro Magnesium\nRest early."),
    ("For sleep, I'd avoid Brain Cleanse. Instead try Neuro Magnesium at bedtime with a dark room.",
     "Instead try Neuro Magnesium at bedtime with a dark room."),
    ("### Options\n- Brain Cleanse\n- Neuro Magnesium\n- Chamomile tea\n\nHow old is he?",
     "### Options\n- Neuro Magnesium\n- Chamomile tea\n\nHow old is he?"),
    ("| a | b |\n| Brain Cleanse | 2 |\n| Neuro Magnesium | 1 |", "| a | b |\n| Neuro Magnesium | 1 |"),
    ("Brain Cleanse is calming.\nFor sleep, begin with half a teaspoon.\nRest early.", "Rest early."),
    ("### Brain Cleanse\nCalms the brain.\n- 2 capsules\n\n### Rest\nGo to bed early.", "### Rest\nGo to bed early."),
    ("Dr. Glen likes a dark room. Brain Cleanse helps.", "Dr. Glen likes a dark room."),
    ("Rest.\n\n⟦CHIPS⟧ Brain Cleanse | A routine | Not sure", "Rest.\n\n⟦CHIPS⟧ A routine | Not sure"),
    ("Rest.\n\n⟦CTA⟧ action | /begin/buy/brain-cleanse | Order", "Rest."),
])
def test_what_is_taken_out_goes_whole(text, left):
    barred = _barred()
    assert cm.without(text, lambda t: app._names_one_of(t, barred)) == left


class _Model:
    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []
        self.messages = self

    def stream(self, **kw):
        self.calls.append(kw)
        text = self.answers.pop(0)

        class _S:
            text_stream = iter([text[:5], text[5:]])
            __enter__ = lambda s: s
            __exit__ = lambda s, *a: False
        return _S()

    def create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(content=[SimpleNamespace(text=self.answers.pop(0))])


CALL = dict(model="m", max_tokens=9, system="SYS", messages=[{"role": "user", "content": "q"}])
KID, GOOD, BAD = "my son sleeps badly, any tips?", "Try Neuro Magnesium at bedtime.", "Keep the room dark. Brain Cleanse at bedtime helps.\n- **Sleep Syntropy**: gentle.\n\n⟦CTA⟧ x"


@pytest.fixture(autouse=True)
def _no_judge(monkeypatch):
    """These tests count the answer's own model calls. The vouch judge (card #1353) makes its
    own, and has its own tests in test_vouch_judge*.py."""
    monkeypatch.setattr(app, "_careful", lambda text, ask_again=None, **k: app._no_vouching.clean(text))


def run(monkeypatch, q, *answers):
    m = _Model(*answers)
    monkeypatch.setattr(app, "_cl", m)
    return list(app._client_tokens(q, [], **CALL)), m.calls


def test_a_good_child_answer_is_asked_once_with_the_rule(monkeypatch):
    out, calls = run(monkeypatch, KID, GOOD)
    assert out == [GOOD] and len(calls) == 1
    out, _ = run(monkeypatch, "my son sleeps badly. What helps?", GOOD)
    assert "".join(out) == GOOD + "\n\n" + cm.WHY        # code says why when the model did not
    assert "Brain Cleanse" in calls[0]["system"] and cm.WHY in calls[0]["system"]


def test_why_is_not_said_when_nothing_was_suggested(monkeypatch):
    out, _ = run(monkeypatch, "my son sleeps badly, what helps?", "That sounds hard. How long has this been going on?")
    assert cm.WHY not in out[0]
    out, _ = run(monkeypatch, "What causes ear infections in children?", "Fluid behind the eardrum.")
    assert cm.WHY not in out[0]


def test_a_bad_child_answer_is_asked_again(monkeypatch):
    out, calls = run(monkeypatch, KID, BAD, GOOD)
    assert "".join(out) == GOOD
    assert calls[1]["messages"][-2]["content"] == BAD and len(CALL["messages"]) == 1


def test_a_bad_answer_twice_loses_the_product_and_keeps_the_marker(monkeypatch):
    out, _ = run(monkeypatch, KID, BAD, BAD)
    assert "".join(out) == "Keep the room dark.\n\n" + cm.WHY + "\n\n⟦CTA⟧ x"


def test_any_other_question_streams_as_before(monkeypatch):
    out, calls = run(monkeypatch, "what helps sleep?", BAD)
    assert out == [BAD[:5], BAD[5:]] and calls == [CALL]


def test_a_route_that_does_not_stream(monkeypatch):
    monkeypatch.setattr(app, "_cl", _Model(BAD, GOOD))
    assert "Brain Cleanse" not in app._client_text(KID, [], **CALL)
    monkeypatch.setattr(app, "_cl", _Model(BAD))
    assert app._client_text("what helps sleep?", [], **CALL) == BAD


def test_a_catalog_chat_is_not_offered_them():
    cat = [{"slug": "brain-cleanse"}, {"slug": "neuro-magnesium"}]
    got, extra = app._catalog_for("my son sleeps badly", [], cat, "O")
    assert got == cat[1:] and extra.startswith("O") and cm.WHY in extra
    assert app._catalog_for("I sleep badly", [], cat, "O") == (cat, "O")


def test_the_word_they_used_is_found_in_the_caution():
    assert cm.touched("I have glaucoma", "Do not use if you have glaucoma.")
    assert cm.touched("I have epilepsy", "Not for anyone with epilepsy.")
    assert not cm.touched("I have glaucoma", "Keep the bottle closed.")


def test_a_slow_first_answer_ends_at_a_whole_sentence(monkeypatch):
    class Slow:
        messages = property(lambda self: self)
        def stream(self, **kw):
            @contextlib.contextmanager
            def cm_():
                yield SimpleNamespace(text_stream=iter(["Keep the room dark. ", "Then try a w", "arm bath."]))
            return cm_()
    clock = iter(range(0, 1000, 7))
    monkeypatch.setattr(app.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(app, "_cl", Slow())
    out = "".join(app._client_tokens(KID, [], limit=12, **CALL))
    assert out.startswith("Keep the room dark.") and "try a w" not in out


def test_a_slow_or_failed_second_answer_leaves_the_first_one_cleaned(monkeypatch):
    m = _Model(BAD)                                                     # asked again, it fails
    monkeypatch.setattr(app, "_cl", m)
    out = "".join(app._client_tokens(KID, [], **CALL))
    assert out.startswith("Keep the room dark.") and "Cleanse" not in out
    clock = iter(range(0, 1000, 10))
    monkeypatch.setattr(app.time, "monotonic", lambda: next(clock))
    out, calls = run(monkeypatch, KID, BAD, GOOD)
    out, calls = run(monkeypatch, KID, BAD, GOOD)
    # A page with no limit of its own still gets 18 s (card #1353): this clock moves 10 s a
    # call, so there is no time to ask again and the first answer is cleaned.
    assert len(calls) == 1 and "Cleanse" not in "".join(out)
    m = _Model(BAD, GOOD)
    monkeypatch.setattr(app, "_cl", m)
    out = "".join(app._client_tokens(KID, [], limit=14, **CALL))
    assert len(m.calls) == 1 and out.startswith("Keep the room dark.") and "Cleanse" not in out


def test_a_catalog_chat_reply_is_checked_too():
    r = app._with_closing_lines({"reply": "Try Brain Cleanse at bedtime for him.", "suggested_slugs": ["brain-cleanse"]},
                                "my son is 9 and sleeps badly, what helps?", [])
    assert "Brain Cleanse" not in r["reply"] and r["suggested_slugs"] == [] and cm.WHY in r["reply"]


def test_a_picked_product_is_judged_by_the_page_it_resolves_to():
    q = "my son can't sleep, what helps?"
    assert app._barred_pick(q, [], "Vitamin D", "vitamin-d-syntropy", "", "")
    assert app._barred_pick(q, [], "Thyroid", "", "https://x/begin/product/thyroid-support", "")
    assert not app._barred_pick(q, [], "Neuro Magnesium", "neuro-magnesium", "", "")
    assert not app._barred_pick("what helps me sleep?", [], "Vitamin D", "vitamin-d-syntropy")


class _Small:
    """The small model, answering `word`; it counts what it was asked."""
    def __init__(self, word):
        self.word, self.asked, self.messages = word, [], self

    def with_options(self, **k):
        return self

    def create(self, **k):
        inspect.signature(anthropic.resources.messages.Messages.create).bind(None, **k)   # the real library takes it
        self.asked.append(k["messages"][0]["content"])
        if isinstance(self.word, Exception):
            raise self.word
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=self.word)])


@pytest.fixture
def small(monkeypatch):
    def use(word):
        m = _Small(word)
        monkeypatch.setattr(app, "_cl", m)
        monkeypatch.setattr(app, "_WHOM_SEEN", app.collections.OrderedDict())
        return m
    return use


@pytest.mark.parametrize("q", [
    "My son is 18 months old and not sleeping. What helps?", "my daughter is 22 months, what helps?",
    "my son told me he can't sleep, what helps?", "my twins are 4 and don't sleep, what helps?",
    "Mom of 3 here. My youngest can't sleep, what helps?", "I'm a mom of a 6 year old with sleep problems. What helps?",
    "I have two kids. They have trouble sleeping. What helps them?", "After having a baby my thyroid is off, what helps?",
    "I have a 3 year old and I'm so tired. What helps my energy?", "I'm 62 and had my daughter at 40. What helps dry eyes?"])
def test_the_small_model_decides_who_it_is_about(small, q):
    m = small("CHILD")
    assert "brain-cleanse" in app._not_for_children(q)
    app._not_for_children(q, offers=True)
    assert len(m.asked) == 1 and q in m.asked[0]            # once for one answer
    small("ADULT")
    assert app._not_for_children(q) == {}


def test_it_is_not_asked_when_nobody_young_is_mentioned(small):
    m = small("CHILD")
    assert app._not_for_children("I am 62 with glaucoma, what helps?", ["my eyes are dry"]) == {} and m.asked == []


@pytest.mark.parametrize("word", ["I need to read through", "", RuntimeError("down")])
def test_the_word_lists_answer_when_it_does_not(small, word):
    small(word)
    assert app._not_for_children("my 8 year old can't sleep, what helps?")
    assert app._not_for_children("I'm 45 with two children, what can I take for sleep?") == {}


def test_an_earlier_message_is_shown_to_it_in_order(small):
    m = small("CHILD")
    app._not_for_children("what helps?", ["my son is 8", "he is tired"])
    assert m.asked[0].index("my son is 8") < m.asked[0].index("he is tired") < m.asked[0].index("what helps?")


@pytest.mark.parametrize("q,name,yes", [
    ("Would Clarity work for my daughter?", "Clarity", True), ("Could Clarity help my son focus?", "Clarity", True),
    ("how many capsules of Clarity for a 9 year old?", "Clarity", True), ("I bought Clarity, can my son take it?", "Clarity", True),
    ("I ordered Moisturize for my daughter. How much should she take?", "Moisturize", True),
    ("Will Moisturize help my daughter's dry skin?", "Moisturize", True), ("what's in Clarity? my son needs focus", "Clarity", True),
    ("he needs mental clarity", "Clarity", False), ("what will moisturize his skin", "Moisturize", False)])
def test_a_one_word_product_asked_about_by_name(q, name, yes):
    assert cm.asked_about(q, name) is yes


def test_an_answer_with_nothing_left_still_asks_something():
    b = app._not_for_children("my 8 year old can't sleep, what helps?")
    out = app._without_barred("**Brain Cleanse** at bedtime.", b, "my 8 year old can't sleep, what helps?")
    assert out == cm.WHY + " " + cm.ASK_MORE


def test_not_pregnant_or_nursing_is_neither():
    assert cm.said("I am not pregnant or nursing") == set() and cm.said("I am nursing") != set()


@pytest.mark.parametrize("q", [
    "My 18 month old won't sleep. What helps?", "my 24 month old has eczema", "she is 30 months old", "my 5th grader can't focus",
    "my kindergartener is anxious", "my little brother can't sleep", "I'm in 8th grade and can't sleep", "anything for someone under 12?",
    "my keiki has a cough", "my daugher can't sleep", "my daugter has acne", "my granson is anxious", "my godson can't sleep"])
def test_every_ordinary_way_to_mention_a_child_is_asked_about(small, q):
    m = small("CHILD")
    assert app._not_for_children(q) and len(m.asked) == 1


def test_a_long_message_keeps_its_question(small):
    m = small("CHILD")
    app._not_for_children("My story. " * 400 + "My daughter is 8 and can't sleep, what helps her?")
    assert "what helps her?" in m.asked[0] and m.asked[0].count("My story") > 50


def test_a_toddler_in_months_gets_the_child_caution():
    from dashboard import doctor_line
    for q in ("My 18 month old won't sleep", "my son is 20 months old", "my daughter is 24 months"):
        assert "child" in doctor_line.kinds(q), q
    assert "child" not in doctor_line.kinds("I have had floaters for 18 months")
    for q in ("Is Brain Cleanse ok for my 5th grader?", "my little brother can't sleep", "my keiki has a cough",
              "my daugher can't sleep", "what helps with teething?", "my kindergartener is anxious"):
        assert "child" in doctor_line.kinds(q), q
    for q in ("My injury is 18 months old", "my dog is 18 months old", "I have an 18 month old dog", "my 30 year old house",
              "my brother can't sleep", "my sister has glaucoma"):
        assert "child" not in doctor_line.kinds(q), q


def test_more_ways_to_mention_a_child_are_asked_about():
    for q in ("I'm in high school and can't sleep", "mi niño no duerme", "mi hija no duerme", "my firstborn is anxious"):
        assert cm.may_be_young(q), q
