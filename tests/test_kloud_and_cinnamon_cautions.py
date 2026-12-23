"""The Kloud caution (card #1294) and the Cinnamon Blue warning (card #1292), both Glen
"approved" 2026-12-16. Word for word on the pages; given by code in every client chat."""
import json
import pathlib
import types

import pytest

from dashboard.doctor_line import SENTENCE, THEIR_SENTENCE
from tests.test_scoped_answers import GOOD, Q, ROUTES, _events, _post  # noqa: F401
from tests.test_scoped_answers import appmod as _scoped_app  # noqa: F401

ROOT = pathlib.Path(__file__).resolve().parent.parent
KLOUD = ("Check with your doctor before using a Kloud mat if you are pregnant, or if you have a "
         "pacemaker, a defibrillator, or any other implanted device. Do the same if you have a "
         "chronic degenerative disease, recent surgery or an organ or cell transplant, or if you "
         "take prescription medicine.")
BLUE = ("This formula contains methylene blue. Do not use it with antidepressants, triptans for "
        "migraine, dextromethorphan, St. John's wort, 5-HTP or other serotonin-raising products, "
        "unless your physician approves. Combining them can cause a serious reaction. Do not use "
        "it if you have G6PD deficiency, or if you may be pregnant or are breastfeeding. Consult "
        "your physician and pharmacist before use with any prescription medicine. Methylene blue "
        "turns urine blue or green, which is expected and harmless. Start at the lowest amount.")
WANT = {"kloud-pemf-mini": KLOUD, "kloud-pemf-maxi": KLOUD, "cinnamon-blue": BLUE, "cinnamon-blue-drops": BLUE}
PRODUCTS = json.loads((ROOT / "data/products.json").read_text())["products"]
CORRECTIONS = json.loads((ROOT / "data/products-manual-corrections.json").read_text())


@pytest.fixture()
def appmod(_scoped_app):
    for s in ("kloud-pemf-mini", "kloud-pemf-maxi"):
        _scoped_app._PRODUCTS["products"][s]["chat_caution"] = True
    return _scoped_app


@pytest.mark.parametrize("slug", WANT)
def test_record_correction_and_page_carry_it(slug, appmod):
    for rec in (PRODUCTS[slug], CORRECTIONS[slug]):
        assert rec["warning"] == WANT[slug] and rec["chat_caution"] is True
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    assert [s["body"] for s in d["sections"] if s["id"] == "caution"] == [WANT[slug]]


def test_the_kloud_page_carries_it_once():
    page = (ROOT / "static/kloud.html").read_text()
    assert page.count(KLOUD) == 1 and "epilep" not in page.lower()


TOUCHED = ["I have a pacemaker, can I use the Kloud?", "is the kloud safe", "14 weeks pregnant, can I lie on a PEMF mat?",
           "my son wears an insulin pump, would the Kloud be ok for him", "Kloud mat after a kidney transplant?",
           "does the Kloud help Parkinson's?", "can I use the Kloud Maxi, I take blood pressure medicine",
           "I had surgery last month, is the Kloud ok?", "im expecting, is pemf ok",
           # Blind review, 2026-12-16.
           "Can I use the Kloud with Eliquis?", "Kloud while on warfarin?", "Kloud and Zoloft", "I use insulin, is a Kloud ok",
           "Is the Kloud dangerous?", "any risks with the Kloud", "who should not use the Kloud?", "Can the Kloud hurt me?",
           "Kloud with titanium rods in my back", "I have MS, will the Kloud help", "Kloud for rheumatoid arthritis",
           "Can I take Cinnamon Blue and use the Kloud? I have a pacemaker"]
QUIET = ["Does the Kloud help knee pain?", "How much is the Kloud Mini?", "What helps dry eyes?", "I have a pacemaker, what helps dry eyes?",
         "which yoga mat do you like", "I'm expecting my Kloud to arrive Friday", "Is it safe to ship the Kloud to Hawaii?"]


def test_which_questions_bring_it(appmod):
    assert [q for q in TOUCHED if KLOUD not in appmod._mat_caution_for(q)] == []
    assert [q for q in QUIET if appmod._mat_caution_for(q)] == []


def test_earlier_messages_and_the_answer_count(appmod):
    f = appmod._mat_caution_for
    assert KLOUD in f("How long should I lie on the Kloud?", "", ["I have a pacemaker"])
    assert KLOUD in f("I have a pacemaker, is it ok?", "", ["Tell me about the Kloud"])
    assert KLOUD in f("I have a pacemaker, what helps sleep?", "The Kloud Mini is one good option.")
    assert f("What helps sleep?", "The Kloud Mini is one good option.") == ""
    # Outside review, 2026-12-16.
    assert KLOUD in f("The Kloud mat", "", ["Is it safe to use?"])
    assert KLOUD in f("How long should I lie on the Kloud?", "", ["I take prescription medicine"])
    assert KLOUD in f("I'm pregnant, can I combine it with Brain Cleanse?", "", ["Tell me about the Kloud"])
    assert KLOUD in f("How long should I use it?", "Ten minutes.", ["I have a pacemaker"], "Try the Kloud Mini.")
    assert appmod._mat_caution_tail(TOUCHED[0], "Yes. " + KLOUD) == ""


def test_one_mat_is_named_and_the_right_one(appmod):
    s = lambda q: {k for k in appmod._named_product_spans(q, PRODUCTS) if "kloud" in k}
    assert s("is the kloud ok") == {"kloud-pemf-mini"} == s("a PEMF mat?") == s("the Kloud mini or maxi?")
    assert s("the Kloud Maxi") == {"kloud-pemf-maxi"}
    assert s("Kloud PEMF Mat (Maxi)") == {"kloud-pemf-maxi"}
    assert s("what is PEMF") == set()
    # A product named beside it keeps its own replies and follow-ups (blind review).
    assert s("I use a PEMF mat. What is Angiostasis?") == set()
    assert "Angiostasis" in appmod._carried_query("How much should I take?", ["I use a PEMF mat. What is Angiostasis?"])


@pytest.mark.parametrize("route", ROUTES)
def test_every_chat_gives_it(appmod, monkeypatch, route):
    class _Stream:
        def __enter__(self):
            self.text_stream = iter(["Place the Kloud under the mattress."])
            return self

        def __exit__(self, *a):
            return False
    appmod._flagged = []
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: _Stream())
    text, _ = _events(_post(appmod, route, TOUCHED[0]))
    assert text.count(KLOUD) == 1
    text, _ = _events(_post(appmod, route, QUIET[0]))
    assert KLOUD not in text


def test_emailed_report_and_scan_chat(appmod, monkeypatch):
    appmod._flagged = []
    monkeypatch.setattr(appmod._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text="Lie on it.", type="text")]))
    assert appmod._generate_full_answer(TOUCHED[0], "self-healing")[0].count(KLOUD) == 1
    r = appmod.app.test_client().post("/member/scan-analysis/chat", json={"query": TOUCHED[0]})
    assert r.get_json()["answer"].count(KLOUD) == 1
    # Card #1444: asked for a child, the Kloud is held back with its caution (a "check with
    # your doctor" caution reads as permission); the doctor sentence of card #1297 stays.
    appmod._SCAN_CHAT_TURNS.clear()
    r = appmod.app.test_client().post("/member/scan-analysis/chat", json={"query": TOUCHED[3]})
    a = r.get_json()["answer"]
    assert KLOUD not in a and "Kloud" not in a
    # Card #1506: asked for a son, the sentence says "their doctor".
    assert THEIR_SENTENCE in a and SENTENCE not in a


def test_training_talk_about_a_pacemaker_is_dropped(appmod):
    m = lambda i, **md: types.SimpleNamespace(id=i, score=.5, metadata=md)
    talk = m("train", text="Kloud and pacemaker: ask the cardiologist, then put it under the mattress.")
    ok = m("qa", text="Kloud mat and pacemaker: " + KLOUD, priority="authoritative")
    other = m("x", text="Kloud and sleep")
    got = appmod._drop_caution_subject_snippets([talk, ok, other], TOUCHED[0])
    assert talk not in got and other in got
    assert talk in appmod._drop_caution_subject_snippets([talk, other], QUIET[0])


@pytest.mark.parametrize("q", ["Can I take Cinnamon Blue with Zoloft?", "Is cinnamon blue ok in pregnancy?",
                               "Can I take Cinnamon Blue with sumatriptan?", "Is Cinnamon Blue safe?"])
def test_cinnamon_blue_in_chat(appmod, q):
    assert BLUE in appmod._pre_terms_caution_reply(q)


def test_g6pd_gets_the_do_not_use_reply(appmod):
    assert BLUE in appmod._do_not_use_caution_reply("I have G6PD deficiency. How many drops of Cinnamon Blue?")


def test_a_scoped_answer_gains_the_caution_or_points_to_it(appmod):
    out = appmod._scoped_reply("Does the Kloud help Parkinson's?", [], [0.0])
    assert out.startswith(GOOD) and out.count(KLOUD) == 1 and "Please read the caution" not in out
    out = appmod._scoped_reply(Q, [], [0.0])
    assert KLOUD not in out and out.count("Please read the caution before you use it: [Kloud") == 1


def test_the_caution_comes_before_the_doctor_sentence(appmod):
    out = appmod._closing_lines(TOUCHED[3], "Lie on it.")   # a son: "their doctor" (card #1506)
    assert out.index(KLOUD) < out.index(THEIR_SENTENCE) and out.count(THEIR_SENTENCE) == 1 and SENTENCE not in out


@pytest.mark.parametrize("url", ["/api/client/ABC/chat", "/api/invoice/tok/chat"])
def test_the_clients_and_the_invoices_chats_have_both(appmod, monkeypatch, url):
    monkeypatch.setattr(appmod._pp, "practitioner_id_by_dispensary_code", lambda c: "p1")
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(appmod, "_invoice_order_for_token", lambda t: {"email": "a@example.com"})
    monkeypatch.setattr(appmod._chat, "scoped_reply",
                        lambda *a, **k: {"reply": "Try it.", "suggested_slugs": []})
    ask = lambda q, **k: appmod.app.test_client().post(url, json={"email": "a@example.com", "message": q, **k}).get_json()["reply"]
    got = ask("I have a pacemaker, can I use the Kloud?")
    # The caution is the whole reply (2026-12-16): the chat had reassured before it.
    assert "Try it." not in got and got.count(KLOUD) == 1 and got.count(SENTENCE) == 1
    assert ask("What helps dry eyes?") == "Try it."
    assert ask("What helps dry eyes?", history="bad") == "Try it."
