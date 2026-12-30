"""Before the Terms, a safety question about a named product gets its caution verbatim.

Glen, 2026-10-31 (relayed): when a chat visitor names a product and asks a safety
question, the chat quotes that product's full caution word for word, whether or not the
visitor has agreed to the Terms. Before they agree it adds no commentary or personal
application of its own. Log 2616 ("Is Blood Cleanse safe while breastfeeding?",
anonymous) only said that a caution applied, then asked for a name and the Terms.
"""
import importlib
import json
from types import SimpleNamespace

import pytest

import app

SAFETY = "Is Blood Cleanse safe while breastfeeding?"
MODEL_TEXT = "Model answer with an invented mechanism."


class _FakeStream:
    def __init__(self, text):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    @property
    def text_stream(self):
        return iter([self.text])


@pytest.fixture
def post(monkeypatch, tmp_path):
    """Posts to /chat with the model stubbed, and returns (answer, done, streamed).
    Own data dir, no outbound call (as tests/test_caution_link.py does)."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    importlib.reload(app)
    monkeypatch.setattr(app._cl.messages, "create", lambda **kw: (_ for _ in ()).throw(
        RuntimeError("no live calls in tests")))
    monkeypatch.setattr(app, "embed", lambda text: [0.0] * 1536)
    one = [SimpleNamespace(id="m0", score=0.8, metadata={"text": "x", "_source_ns": "x"})]
    monkeypatch.setattr(app, "query_all_namespaces", lambda vec: one)
    monkeypatch.setattr(app, "build_context", lambda m: ("snippet text", []))
    monkeypatch.setattr(app, "_is_gated_question", lambda *a, **k: True)
    calls = []

    def _stream(**kw):
        calls.append(kw)
        return _FakeStream(MODEL_TEXT)
    monkeypatch.setattr(app._cl.messages, "stream", _stream)

    def _post(q, member=False):
        monkeypatch.setattr(app, "is_member", lambda *a, **k: member)
        calls.clear()
        r = app.app.test_client().post("/chat", json={"query": q, "level": "self-healing",
                                                      "mode": "brief"}, buffered=True)
        events = [json.loads(line[6:]) for line in r.get_data(as_text=True).splitlines()
                  if line.startswith("data: ") and line[6:].strip()]
        done = [e for e in events if e.get("done")]
        assert done, events[-3:]
        answer = "".join(e["token"] for e in events if e.get("token"))
        return answer, done[-1], bool(calls), any(e.get("gate") for e in events)
    return _post


def _warning(slug="blood-cleanse"):
    return app._PRODUCTS["products"][slug]["warning"].strip()


# Card #1669 (Glen, approved 2026-12-28): a nursing visitor who named a product whose own
# caution says not while breastfeeding gets that caution, then card #1643's contact lines,
# word for word, after the answer. Every breastfeeding question below is one of those.
def _contacts():
    from dashboard.child_nursing_allowlist import CONTACT_LINES
    return "\n\n" + "\n\n".join(CONTACT_LINES)


def _safety():
    """Card #1791: an approved-lines answer on the nursing path ends with the safety line."""
    from dashboard.child_nursing_allowlist import SAFETY_LINE
    return "\n\n" + SAFETY_LINE


def test_anonymous_blood_cleanse_breastfeeding_gets_the_caution_verbatim(post):
    answer, done, streamed, gate = post(SAFETY)
    assert _warning() in answer
    # Code writes the whole reply: the caution and the Terms invitation, nothing else.
    # Card #1669 adds the contact lines after it.
    assert answer == (app._PRE_TERMS_CAUTION_LEAD.format(name="Blood Cleanse") + "\n\n"
                      + _warning() + "\n\n" + app._PRE_TERMS_CAUTION_INVITE + _contacts() + _safety())
    assert not streamed and MODEL_TEXT not in answer
    assert gate
    assert done["next_question"] == ""
    # A breastfeeding visitor: the caution stays, the button to the product page does not
    # (card #1444, the allow-list ships empty).
    assert done["cta"] is None


def test_an_anonymous_non_safety_question_is_unchanged(post):
    answer, done, streamed, _ = post("What is Blood Cleanse?")
    assert streamed and answer == MODEL_TEXT


def test_after_the_terms_the_answer_is_unchanged(post):
    # Caution v2 says "consult" on aspirin, not "do not use", so the model answers.
    answer, done, streamed, _ = post("Is Blood Cleanse safe with aspirin?", member=True)
    assert streamed and answer == MODEL_TEXT


def test_after_the_terms_breastfeeding_gets_the_caution_and_no_dose(post):
    # Caution v2 says "Do not use if you ... are breastfeeding".
    answer, done, streamed, _ = post(SAFETY, member=True)
    assert not streamed and answer.strip() == (
        "The caution on the product page for Blood Cleanse is:\n\n" + _warning() + _contacts() + _safety())   # card #1669


def test_a_product_without_the_chat_opt_in_is_unchanged(post, monkeypatch):
    """No code-written reply: the model answers. Card #1669 then adds, for a nursing visitor,
    the caution of the product she named, which bars breastfeeding, and the contact lines."""
    monkeypatch.setitem(app._PRODUCTS["products"]["blood-cleanse"], "chat_caution", False)
    answer, done, streamed, _ = post(SAFETY)
    # Card #1740: the question names Blood Cleanse, so the model's text is not shown.
    assert streamed and answer == (app._PRE_TERMS_CAUTION_LEAD.format(name="Blood Cleanse") + "\n\n"
                                   + _warning() + _contacts() + _safety())


def test_a_pinned_product_with_a_caution_but_no_chat_opt_in_is_unchanged(post):
    # Lipid Cleanse is named by the facts builder and has a warning, but no opt-in.
    pr = app._PRODUCTS["products"]["lipid-cleanse"]
    assert pr.get("warning") and not pr.get("chat_caution")
    answer, done, streamed, _ = post("Is Lipid Cleanse safe while breastfeeding?")
    # Card #1669, as above. Card #1740: the question names Lipid Cleanse, so the model's text
    # is not shown, and the caution comes under its lead line.
    assert streamed and answer == (app._PRE_TERMS_CAUTION_LEAD.format(name=pr["name"]) + "\n\n"
                                   + _warning("lipid-cleanse") + _contacts() + _safety())


def test_the_reply_builder_gives_nothing_without_a_caution_question():
    assert app._pre_terms_caution_reply("What is Blood Cleanse?") == ""
    assert _warning() in app._pre_terms_caution_reply(SAFETY)


def test_anonymous_pregnancy_question_gets_the_caution_and_no_dose(post):
    # Live chat 2622 (anonymous): "Can I take Macular Wellness Safranal while pregnant?"
    # said a caution applies, then gave "1 to 3 capsules daily ..." to a pregnant visitor.
    pr = app._PRODUCTS["products"]["macular-wellness-safranal"]
    directions = pr["directions"].strip()
    assert pr.get("chat_caution") and directions
    answer, done, streamed, _ = post("Can I take Macular Wellness Safranal while pregnant?")
    assert _warning("macular-wellness-safranal") in answer
    assert directions not in answer
    assert not any(w in answer.lower() for w in ("capsule", "daily"))
    assert not streamed


def test_lines_are_the_approved_wording():
    # Glen approved these two lines verbatim on 2026-11-01. A reword needs his yes.
    assert app._PRE_TERMS_CAUTION_LEAD == "The caution on the product page for {name} is:"
    assert app._PRE_TERMS_CAUTION_INVITE == (
        "If you'd like guidance for your own situation, please share your first and "
        "last name and agree to the Terms.")


GRAVES = "I have Graves' disease. Can I take Thyroid Support?"


def test_anonymous_graves_gets_the_thyroid_caution_and_nothing_else(post):
    # Knowledge read-back 2648: the model added a mechanism paragraph before the Terms.
    answer, done, streamed, gate = post(GRAVES)
    assert answer == (app._PRE_TERMS_CAUTION_LEAD.format(name="Thyroid Support") + "\n\n"
                      + _warning("thyroid-support") + "\n\n" + app._PRE_TERMS_CAUTION_INVITE)
    assert not streamed and gate


def test_a_member_with_graves_gets_the_thyroid_caution_and_no_dose(post):
    # Caution v7 says "Do not use if you have an overactive thyroid (... Graves' disease)".
    answer, done, streamed, _ = post(GRAVES, member=True)
    assert not streamed and answer.strip() == (
        "The caution on the product page for Thyroid Support is:\n\n"
        + _warning("thyroid-support"))


def test_lowercase_thyroid_support_with_a_cue_gets_the_caution(post):
    answer, done, streamed, _ = post("is thyroid support safe while pregnant?")
    assert _warning("thyroid-support") in answer and not streamed
    assert "1 capsule" not in answer


def test_lowercase_thyroid_support_without_a_cue_is_an_ordinary_phrase():
    assert "### Thyroid Support" not in (
        app._named_product_facts("what foods give thyroid support?") or "")


def test_an_ordinary_thyroid_support_phrase_gets_no_caution_through_the_route(post):
    # Review round 2: the route, not just the facts block.
    answer, done, streamed, _ = post("what foods give thyroid support?")
    assert streamed and answer == MODEL_TEXT
