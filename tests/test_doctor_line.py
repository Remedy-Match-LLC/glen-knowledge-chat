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
       "I have a spinal cord stimulator", "he is 5 and has a cough", "My son uses vitamin C, what else helps his cold?", "I'm expecting a baby"]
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
    assert appmod._doctor_line(HIT[0], ANSWER + " " + SENTENCE) == "" == appmod._doctor_line(HIT[0], "")


@pytest.mark.parametrize("route", ROUTES)
def test_every_route_keeps_the_suggestion_and_ends_with_the_sentence(chat, route):
    text, _ = _events(_post(chat, route, HIT[0]))
    assert ANSWER in text and text.count(SENTENCE) == 1 and text.index(SENTENCE) > text.index(ANSWER)


@pytest.mark.parametrize("route", ROUTES)
def test_no_route_adds_it_to_another_question(chat, route):
    text, _ = _events(_post(chat, route, MISS[0]))
    assert ANSWER in text and SENTENCE not in text


def test_the_log_holds_what_the_visitor_saw(chat, monkeypatch):
    kept = []
    monkeypatch.setattr(chat, "log_query", lambda q, level, a, **kw: kept.append(a) or 1)
    _post(chat, "chat", HIT[1]).get_data()
    assert kept and kept[0].endswith(SENTENCE)


def test_the_emailed_report_and_the_scan_chat(chat, monkeypatch):
    # Brain Cleanse is "Not for children", so its own caution comes first.
    want = ANSWER + chat._closing_lines(HIT[0], ANSWER)
    assert "Not for children" in want and want.endswith("\n\n" + SENTENCE)
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=ANSWER, type="text")]))
    assert chat._generate_full_answer(HIT[0], "self-healing")[0] == want
    r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": HIT[0]})
    assert r.get_json()["answer"] == want


def test_a_paused_subject_gets_it_too(appmod):
    _paused(appmod)
    text, _ = _events(_post(appmod, "chat", "I have a pacemaker, can I use the Kloud?"))
    assert text == FALLBACK + "\n\n" + SENTENCE
