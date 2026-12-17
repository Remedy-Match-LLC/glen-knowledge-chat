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
       "I use a nebulizer, what helps dry mouth?"]
MISS = ["What helps dry eyes?", "my 72 year old mother has cataracts", "what helps healthy kidneys", "I am 45 years old and tired",
        "does protein synthesis slow with age", "how much is Brain Cleanse"]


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
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=ANSWER, type="text")]))
    assert chat._generate_full_answer(HIT[0], "self-healing")[0] == ANSWER + "\n\n" + SENTENCE
    r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": HIT[0]})
    assert r.get_json()["answer"] == ANSWER + "\n\n" + SENTENCE


def test_a_paused_subject_gets_it_too(appmod):
    _paused(appmod)
    text, _ = _events(_post(appmod, "chat", "I have a pacemaker, can I use the Kloud?"))
    assert text == FALLBACK + "\n\n" + SENTENCE
