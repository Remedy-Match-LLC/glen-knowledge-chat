"""One sentence after the answer, and nothing taken away (cards #1296 and #1297)."""
import json
import types

import pytest

from dashboard.doctor_line import SENTENCE
from tests.test_scoped_answers import (FALLBACK, ROUTES, _events, _paused, _post,  # noqa: F401
                                       appmod)

ANSWER = "Try [Brain Cleanse](https://myhealingoasis.com/begin/product/brain-cleanse) at bedtime."
HIT = ["my son wears an insulin pump and gets awful sleep, what helps?", "what helps sleep? I have a pacemaker",
       "14 weeks pregnant, my hips ache", "my 6 yr old has eczema", "I use a CPAP, what helps dry mouth?",
       "what is good for my granddaughter's eyes", "I have a cochlear implant, what helps ringing?",
       "I use a nebulizer, what helps dry mouth?", "my wife is expecting, what helps nausea?", "I'm expecting",
       "what helps my little girl sleep", "my sons have hay fever", "my twins are 4, are vitamins ok for the kids",
       "my grandbaby has a rash", "I'm 16 and have acne", "I have a pacer", "I wear a pump for diabetes", "we are expecting twins",
       "can an 8yo take this", "is it ok for children?", "what helps my teenager focus", "my 10 month old is teething",
       "I have a spinal cord stimulator", "he is 5 and has a cough", "My son uses vitamin C, what else helps his cold?", "I'm expecting a baby", "what helps my 8 year old's eczema?"]
MISS = ["What helps dry eyes?", "my 72 year old mother has cataracts", "what helps healthy kidneys", "I am 45 years old and tired",
        "does protein synthesis slow with age", "how much is Brain Cleanse", "I am expecting a package today, where is it?",
        "is baby aspirin ok", "my son is 40 and has dry eyes", "no kids, what helps sleep", "my 6 year old dog limps",
        "I have a 10 year old bottle", "they are 5 dollars", "Is there a good immune stimulator?", "I have dental implants",
        "I'm expecting my Kloud to arrive Friday", "my daughter told me about you", "my kids are grown, what helps energy"]


@pytest.fixture()
def chat(appmod, monkeypatch):
    appmod._flagged = []

    class _Stream:
        text_stream = iter(())

        def __enter__(self):
            self.text_stream = iter([ANSWER[:20], ANSWER[20:]])
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: _Stream())
    return appmod


def test_who_gets_the_sentence(appmod):
    assert [q for q in HIT if not appmod._doctor_line(q, ANSWER)] == []
    assert [q for q in MISS if appmod._doctor_line(q, ANSWER)] == []
    from dashboard.doctor_line import CAREGIVER as PRESCRIBER   # a child: the caregiver form (card #1457)
    # HIT[0] is a child on insulin: the prescriber line still follows (card #1430).
    assert appmod._doctor_line(HIT[0], ANSWER + " " + SENTENCE) == "\n\n" + PRESCRIBER
    assert appmod._doctor_line(HIT[1], ANSWER + " " + SENTENCE) == "" == appmod._doctor_line(HIT[0], "")


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_keeps_the_suggestion_and_ends_with_the_sentence(chat, route):
    text, _ = _events(_post(chat, route, HIT[1]))
    assert ANSWER in text and text.count(SENTENCE) == 1 and text.index(SENTENCE) > text.index(ANSWER)


@pytest.mark.parametrize("route", ROUTES)
def test_no_route_suggests_a_not_for_children_product_for_a_child(chat, route):
    """Card #1311, 2026-12-17. The model here insists on Brain Cleanse both times. Since card
    #1444 the empty allow-list bars every product, and the sentence for that waits on card
    #1468, so the card #1311 reason is not added either."""
    from dashboard.caution_match import WHY
    text, _ = _events(_post(chat, route, HIT[0]))
    assert "Brain Cleanse" not in text and "brain-cleanse" not in text
    # A child on insulin: under the gate (card #1444) WHY is gone with the held-back product;
    # card #1297's sentence stays, then Glen's prescriber line last (cards #1430, #1457).
    from dashboard.doctor_line import CAREGIVER as PRESCRIBER   # a child: the caregiver form
    # Card #1791: the safety line ends every gated answer, after the prescriber line.
    from dashboard.child_nursing_allowlist import SAFETY_LINE
    assert text.count(WHY) == 0 and text.count(SENTENCE) == 1 and text.rstrip().endswith(PRESCRIBER + "\n\n" + SAFETY_LINE)


@pytest.mark.parametrize("route", ROUTES)
def test_no_route_adds_it_to_another_question(chat, route):
    text, _ = _events(_post(chat, route, MISS[0]))
    assert ANSWER in text and SENTENCE not in text


@pytest.mark.parametrize("route", ROUTES[:4])
def test_a_child_named_earlier_still_counts(chat, route):
    said = [{"role": "user", "content": "my 6 year old sleeps badly"}, {"role": "assistant", "content": "Tell me more."}]
    text, _ = _events(_post(chat, route, "what would help at bedtime?", said))
    assert "Brain Cleanse" not in text


@pytest.mark.parametrize("route,event", [("match", "match"), ("concierge", "suggestion"), ("portal", "suggestion")])
def test_no_button_offers_one_for_a_child(chat, monkeypatch, route, event):
    """The model picks "Vitamin D" and the page it resolves to is one for adults only."""
    pick = '{"matched": true, "suggest": true, "name": "Vitamin D Syntropy", "kind": "x", "why": "y"}'
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=pick, type="text")]))
    monkeypatch.setattr(chat, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(chat, "_resolve_complement", lambda n: {
        "slug": "vitamin-d-syntropy", "name": "Vitamin D", "in_catalog": True, "url": ""})
    sent = lambda q: [e[event] for e in _events(_post(chat, route, q))[1] if e.get(event)]
    assert sent("what helps dry eyes?")
    assert not sent("my son sleeps badly, what helps?")


def test_the_log_holds_what_the_visitor_saw(chat, monkeypatch):
    kept = []
    monkeypatch.setattr(chat, "log_query", lambda q, level, a, **kw: kept.append(a) or 1)
    _post(chat, "chat", HIT[1]).get_data()
    assert kept and kept[0].endswith(SENTENCE)


def test_the_emailed_report_and_the_scan_chat(chat, monkeypatch):
    # Brain Cleanse's own caution names pregnancy, so it comes first.
    want = ANSWER + chat._closing_lines(HIT[2], ANSWER)
    assert "Avoid in pregnancy" in want and want.endswith("\n\n" + SENTENCE)
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=ANSWER, type="text")]))
    assert chat._generate_full_answer(HIT[2], "self-healing")[0] == want
    r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": HIT[2]})
    assert r.get_json()["answer"] == want
    for said in (chat._generate_full_answer(HIT[0], "self-healing")[0],
                 chat.app.test_client().post("/member/scan-analysis/chat", json={"query": HIT[0]}).get_json()["answer"]):
        # HIT[0] is a child on insulin: the prescriber line comes last (card #1430).
        from dashboard.doctor_line import CAREGIVER as PRESCRIBER   # a child: the caregiver form (card #1457)
        from dashboard.child_nursing_allowlist import SAFETY_LINE   # card #1791: last of all
        assert "Brain Cleanse" not in said and SENTENCE in said and said.endswith(PRESCRIBER + "\n\n" + SAFETY_LINE)


def test_a_paused_subject_gets_it_too(appmod):
    _paused(appmod)
    text, _ = _events(_post(appmod, "chat", "I have a pacemaker, can I use the Kloud?"))
    assert text == FALLBACK + "\n\n" + SENTENCE
