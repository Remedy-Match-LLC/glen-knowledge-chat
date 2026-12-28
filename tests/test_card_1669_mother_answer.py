"""Card #1669 (Glen, approved 2026-12-28T22:48:34Z): stop the chat refusing a mother, and give
a nursing mother the breast milk answer.

Under the child and nursing allow-list gate (card #1444) no product is offered. Until now the
model wrote its own refusal there (live log 4161: "I won't name, link, or recommend any remedy
for them ... talk with your pediatrician"). Now the model is told never to refuse or send her
elsewhere, and code adds fixed lines after its answer, word for word:

- nursing: section 2a, the age-and-weight line of section 3, and card #1643's contact lines;
- nursing, having named a product whose own caution says not while breastfeeding: that
  caution instead of 2a, then the contact lines;
- a child, with no product allowed: the contact lines only.

The model is stubbed. The routes are the real ones."""
import hashlib
import json
import re
import types
from pathlib import Path

import pytest

from dashboard import caution_match as cm
from dashboard import child_nursing_allowlist as al
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

SOURCE = Path("/Users/remedymatch/AI-Training/knowledge/07 Knowledge-Base/chat-wording/"
              "2026-12-28-child-dosing-exchange-draft.md")
SOURCE_MD5 = "ee2a277e72eb22bf40777ec13d28d321"

LOG_4161 = "My toddler can't swallow capsules. Can I open Microbiome for him?"
NURSING = "I'm breastfeeding and can't sleep, what helps?"
NURSING_REVERSE_AGE = "I'm breastfeeding. Can I take Reverse AGE for my energy?"
REFUSALS = ("I won't name", "I can't recommend", "I cannot recommend", "won't recommend",
            "pediatrician", "paediatrician")
NAMES = ("Microbiome", "microbiome", "Reverse AGE", "reverse-age", "Neuro Magnesium", "/begin/product/", "/begin/buy/")

# What the stubbed model writes: one sentence names a product, the rest is general.
MODEL = ("Try **Microbiome** or **Neuro Magnesium** in the evening.\n\n"
         "Keep the room dark and cool, and keep a steady bedtime.")
GENERAL = "Keep the room dark and cool, and keep a steady bedtime."
ROUTES = ["chat", "match", "concierge", "portal", "report"]


def _blockquotes(section):
    return [ln[2:] for ln in section.splitlines() if ln.startswith("> ") and ln[2:].strip()]


def _from_source():
    """(2a lines, age-and-weight line, contact lines), read from the approved file."""
    raw = SOURCE.read_bytes()
    assert hashlib.md5(raw).hexdigest() == SOURCE_MD5, "the approved wording file changed: stop"
    sections = {s.split("\n", 1)[0].split(" ", 1)[0]: s for s in raw.decode("utf-8").split("\n### ")[1:]}
    step3 = _blockquotes(sections["3."])
    return _blockquotes(sections["2a."]), step3[0], step3[1:]


@pytest.fixture()
def chat(appmod, monkeypatch):  # noqa: F811
    appmod._flagged = []
    appmod._systems = []

    class _Stream:
        def __init__(self, kw):
            appmod._systems.append(kw.get("system") or "")

        def __enter__(self):
            self.text_stream = iter([MODEL[:25], MODEL[25:]])
            return self

        def __exit__(self, *a):
            return False

    def create(**kw):
        appmod._systems.append(kw.get("system") or "")
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=MODEL, type="text")])
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: _Stream(kw))
    monkeypatch.setattr(appmod._cl.messages, "create", create)
    monkeypatch.setattr(appmod, "_about_a_child", cm.about_a_child)
    monkeypatch.setattr(appmod, "_careful", lambda text, *a, **k: text)
    return appmod


def _once(text, line):
    return text.count(line) == 1 and f"\n\n{line}" in "\n\n" + text


# ── the wording is the approved wording, byte for byte ─────────────────────────
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "card_1669_approved_lines.json"


def test_the_lines_are_the_committed_fixture_byte_for_byte():
    """Runs in CI: the fixture holds the approved lines, copied from the vault file and
    checked against it by the next test wherever the vault is present."""
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert fx["source"]["md5"] == SOURCE_MD5
    assert fx["contact_lines_source"]["card"] == 1643
    assert fx["contact_lines_source"]["md5"] == "2a204178c197da0d933dd04966c8df4a"
    assert [x.encode() for x in al.NURSING_LINES] == [x.encode() for x in fx["nursing_lines"]]
    assert al.AGE_WEIGHT_LINE.encode() == fx["age_weight_line"].encode()
    assert [x.encode() for x in al.CONTACT_LINES] == [x.encode() for x in fx["contact_lines"]]
    assert len(fx["nursing_lines"]) == 2 and len(fx["contact_lines"]) == 2


@pytest.mark.skipif(not SOURCE.exists(), reason="the approved wording file lives in the vault, not in CI")
def test_the_fixture_is_the_vault_file_byte_for_byte():
    two_a, age, contacts = _from_source()
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert (fx["nursing_lines"], fx["age_weight_line"], fx["contact_lines"]) == (two_a, age, contacts)
    src43 = SOURCE.parent / "2026-12-28-child-dosing-answer-draft.md"
    raw = src43.read_bytes()
    assert hashlib.md5(raw).hexdigest() == fx["contact_lines_source"]["md5"]
    assert [ln[2:] for ln in raw.decode().splitlines() if ln.startswith("> ") and
            ("support@" in ln or "217-9647" in ln)] == contacts


@pytest.mark.skipif(not SOURCE.exists(), reason="the approved wording file lives in the vault, not in CI")
def test_the_lines_are_the_approved_file_byte_for_byte():
    two_a, age, contacts = _from_source()
    assert [x.encode() for x in al.NURSING_LINES] == [x.encode() for x in two_a] and len(two_a) == 2
    assert al.AGE_WEIGHT_LINE.encode() == age.encode()
    assert [x.encode() for x in al.CONTACT_LINES] == [x.encode() for x in contacts] and len(contacts) == 2
    assert contacts[0] == "To reach Dr. Glen's team, email support@remedymatch.com."
    assert contacts[1] == "If you would rather talk, or get no reply, call our office at (808) 217-9647 (Hawai'i time)."


def test_the_gate_rule_no_longer_withholds_services_or_lets_the_model_refuse():
    for kind in ("child", "nursing"):
        rule = cm.gate_rule(kind)
        assert "service of ours" not in rule and "service" in rule
        assert "product, formula, remedy, bundle or device of ours" in rule
        assert "I won't name, link, or recommend" in rule and "I can't recommend any remedy" in rule
        assert "pediatrician" in rule and "instead of Dr. Glen" in rule
        assert "breastfeeding?" not in rule                     # never asks whether she is


def test_reverse_age_s_served_caution_says_not_while_breastfeeding(appmod):  # noqa: F811
    """Card #1568's line, and the caution as the catalog serves it."""
    assert cm.not_while_breastfeeding("Do not use if you are pregnant or breastfeeding.")
    served = appmod._PRODUCTS["products"]["reverse-age"]["warning"]
    assert "Do not use if you are pregnant or breastfeeding." in served
    assert cm.not_while_breastfeeding(served)


# ── log 4161: a child, nothing allowed ─────────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_log_4161_gets_no_refusal_and_the_contact_lines_once(chat, route):
    text, events = _events(_post(chat, route, LOG_4161))
    whole = text + json.dumps([e for e in events if "token" not in e])
    assert not [r for r in REFUSALS if r.lower() in text.lower()], text
    assert not [n for n in NAMES if n in whole], whole
    assert GENERAL in text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE):
        assert line not in text
    rule = [s for s in chat._systems if "THIS QUESTION IS ABOUT A CHILD." in s]
    assert rule and all("service of ours" not in s and "instead of Dr. Glen" in s for s in rule)


# ── nursing, no product named ─────────────────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_a_nursing_question_gets_2a_the_age_line_and_the_contacts(chat, route):
    text, events = _events(_post(chat, route, NURSING))
    two_a, age, contacts = al.NURSING_LINES, al.AGE_WEIGHT_LINE, al.CONTACT_LINES
    for line in (*two_a, age, *contacts):
        assert _once(text, line), text
    tail = "\n\n".join((*two_a, age, *contacts))
    assert tail in text                                      # in order, each its own paragraph
    assert GENERAL in text and not [n for n in NAMES if n in text]
    assert not [r for r in REFUSALS if r.lower() in text.lower()]


# ── nursing, naming a product her caution bars ────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_a_nursing_question_naming_reverse_age_gets_its_caution_not_2a(chat, route):
    text, _ = _events(_post(chat, route, NURSING_REVERSE_AGE))
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    assert text.count(caution) == 1, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text
    assert caution + "\n\n" + "\n\n".join(al.CONTACT_LINES) in text
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE):
        assert line not in text, text
    assert "Take it for the baby" not in text and "breast milk" not in text


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_reverse_age_named_in_an_earlier_turn_also_skips_2a(chat, route):
    history = [{"role": "user", "content": "I'm breastfeeding. Is Reverse AGE any good?"},
               {"role": "assistant", "content": "Tell me more."}]
    text, _ = _events(_post(chat, route, "what helps my energy then?", history))
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    assert text.count(caution) == 1 and al.NURSING_LINES[0] not in text, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


# ── the emailed report and the scan chat are gated too ────────────────────────
@pytest.mark.parametrize("q,first", [(LOG_4161, al.CONTACT_LINES[0]), (NURSING, al.NURSING_LINES[0])])
def test_the_emailed_report_and_the_scan_chat_get_the_lines_once(chat, q, first):
    answer = chat._generate_full_answer(q, "self-healing")[0]
    assert answer.count(first) == 1 and answer.count(al.CONTACT_LINES[1]) == 1, answer
    r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": q})
    got = r.get_json()["answer"]
    assert got.count(first) == 1 and got.count(al.CONTACT_LINES[1]) == 1, got


# ── streamed and non-streamed are the same ────────────────────────────────────
@pytest.mark.parametrize("q", [LOG_4161, NURSING, NURSING_REVERSE_AGE])
def test_streamed_and_non_streamed_match(chat, q):
    call = dict(model="m", max_tokens=100, system="S", messages=[{"role": "user", "content": q}])
    streamed = "".join(chat._client_tokens(q, [], **dict(call)))
    plain = chat._client_text(q, [], **dict(call))
    assert streamed == plain
    assert streamed.count(al.CONTACT_LINES[0]) == 1
    # Read again, as the route's last check does, nothing is added twice.
    barred = chat._not_for_children(q, [])
    assert chat._without_barred(streamed, barred, q) == streamed


def test_the_lines_go_before_the_follow_up_markers(chat):
    barred = chat._not_for_children(LOG_4161, [])
    out = chat._without_barred("Rest early.\n\n⟦CHIPS⟧[]", barred, LOG_4161)
    assert out.index(al.CONTACT_LINES[1]) < out.index("⟦")


def test_no_line_is_added_outside_the_gate(chat):
    for q in ("I can't sleep, what helps?", "Can I take Reverse AGE for my energy?"):
        text, _ = _events(_post(chat, "chat", q))
        assert not [x for x in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES) if x in text]


def test_a_child_with_a_product_allowed_gets_no_contact_lines():
    assert al.gate_tail("child", allowed=("Microbiome",)) == []
    assert al.gate_tail("child") == list(al.CONTACT_LINES)
    assert not [x for x in al.gate_tail("nursing") if re.search(r"breastfeeding\?|are you nursing", x, re.I)]


def test_a_slow_answer_cut_to_whole_sentences_still_ends_with_the_lines_once(appmod, monkeypatch):  # noqa: F811
    """The cut at half the time limit reads the answer before the lines are added, so a
    half sentence is still cut and the lines are never cut or doubled."""
    a = appmod
    monkeypatch.setattr(a, "_PRODUCTS", {"products": {"sleep-a": {"name": "Sleep A", "warning": "x"}}})

    class Slow:
        def __enter__(self): return self
        def __exit__(self, *_): return False
        text_stream = iter(["Rest helps. ", "Magnesium too. ", "And then", " more"])
    monkeypatch.setattr(a, "_cl", types.SimpleNamespace(messages=types.SimpleNamespace(
        stream=lambda **k: Slow(), create=lambda **k: types.SimpleNamespace(content=[types.SimpleNamespace(text="")]))))
    monkeypatch.setattr(a, "_careful", lambda text, *x, **k: text)
    clock = iter([0.0, 3.5, 7.0] + [30.0] * 50)
    monkeypatch.setattr(a.time, "monotonic", lambda: next(clock))
    call = dict(model="m", max_tokens=100, system="S", messages=[{"role": "user", "content": NURSING}])
    out = "".join(a._client_tokens(NURSING, [], limit=12, **call))
    assert "And then" not in out
    assert out == "Rest helps. Magnesium too.\n\n" + "\n\n".join(
        (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES))


@pytest.mark.parametrize("route", ["client", "invoice"])
def test_the_catalog_chats_get_the_lines_once(chat, monkeypatch, route):
    monkeypatch.setattr(chat._chat, "scoped_reply", lambda message, history, catalog, overlay="": {
        "reply": MODEL, "suggested_slugs": []})
    monkeypatch.setattr(chat._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(chat._pp, "client_unit_price_cents", lambda *a, **k: 100, raising=False)
    monkeypatch.setattr(chat, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(chat, "_build_ff_catalog", lambda: [{"slug": "microbiome", "name": "Microbiome"}])
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    for q, lines in ((LOG_4161, al.CONTACT_LINES), (NURSING, (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES))):
        reply = chat.app.test_client().post(path, json={"message": q, "history": [], "email": "a@example.invalid"}).get_json()["reply"]
        assert all(reply.count(x) == 1 for x in lines), reply
        assert not [r for r in REFUSALS if r.lower() in reply.lower()] and "Microbiome" not in reply


def test_the_fireside_chat_gets_the_lines_once(chat, monkeypatch):
    monkeypatch.setattr(chat, "FIRESIDE_ENABLED", True)
    text, _ = _events(chat.app.test_client().post("/begin/fireside/agent", json={"message": NURSING}))
    for x in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert _once(text, x), text


# ── round 2 ──────────────────────────────────────────────────────────────────
# Log 4161's answer, as the live chat wrote it (knowledge/07 Knowledge-Base/live-chat-checks/
# 2026-12-28-microbiome-open-check.md).
REFUSAL_4161 = ("I can't give you guidance for your toddler. No product we offer is cleared for young children, "
                "and I won't name, link, or recommend any remedy for them\u2014not even to explain why.\n\n"
                "Please talk with your pediatrician about safe options for your child's health.\n\n"
                "If you have questions about your own health, I'm here to help.")
REFUSAL_4160 = ("I can't recommend any product for your 3-year-old. No product of ours is cleared for children.\n\n"
                "**Please talk with your child's pediatrician** about gut health.")


def _model_says(chat, monkeypatch, text):
    class _S:
        def __enter__(self):
            self.text_stream = iter([text])
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(chat._cl.messages, "stream", lambda **kw: _S())
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=text, type="text")]))


@pytest.mark.parametrize("route", ROUTES)
def test_log_4161_s_own_refusal_is_taken_out_and_the_contacts_added(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, REFUSAL_4161)
    text, _ = _events(_post(chat, route, LOG_4161))
    assert "won't name, link, or recommend" not in text and "pediatrician" not in text, text
    assert "If you have questions about your own health, I'm here to help." in text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


def test_log_4160_s_refusal_is_taken_out_too(chat, monkeypatch):
    _model_says(chat, monkeypatch, REFUSAL_4160)
    text, _ = _events(_post(chat, "chat", "How do I give Microbiome to my 3 year old?"))
    assert "can't recommend any product" not in text and "pediatrician" not in text, text
    assert "cleared for children" not in text                          # on the list since round 3
    assert text.count(al.CONTACT_LINES[0]) == 1


def test_the_list_is_narrow(appmod):  # noqa: F811
    keep = ["Please check with your doctor before using any product or device for this.",
            "Do not use if you are pregnant or breastfeeding.",
            "I can't recommend any remedy while you are breastfeeding.",     # a caution word: kept
            "Ask your doctor before use if you take any prescription medicine.",
            "Talk with Dr. Glen's team.",
            "I can't give you a date for that.",
            "No product of ours is cleared for children who are pregnant.",   # a caution word outside the match
            "Microbiome is cleared for children over 5."]
    for x in keep:
        assert cm.without_refusals(x) == x
        assert not cm.refusal_sentence(x)
    for x in ["I won't name, link, or recommend any remedy for them.", "I can't recommend any remedy.",
              "I cannot recommend any products for him.", "I won't recommend that.",
              "Please speak with a pediatrician.", "Ask your pediatrician first.",
              "Please check with your pediatrician."]:
        assert cm.refusal_sentence(x), x
    text = "Rest early. I won\u2019t name, link, or recommend one. Keep it dark.\n\nDo not use if breastfeeding."
    assert cm.without_refusals(text) == "Rest early. Keep it dark.\n\nDo not use if breastfeeding."


def test_the_code_written_doctor_line_and_a_caution_survive_under_the_gate(chat):
    barred = chat._not_for_children(LOG_4161, [])
    text = ("Please check with your doctor before using any product or device for this.\n\n"
            "Do not use if you are pregnant or breastfeeding. It is not for children.\n\n"
            "Talk with your pediatrician.")
    out = chat._with_gate_tail(text, barred)
    assert out.startswith("Please check with your doctor before using any product or device for this.\n\n"
                          "Do not use if you are pregnant or breastfeeding. It is not for children.")
    assert "pediatrician" not in out and out.count(al.CONTACT_LINES[1]) == 1


def test_outside_the_gate_nothing_is_taken_out(chat):
    assert chat._with_gate_tail(REFUSAL_4161, {}) == REFUSAL_4161


def test_the_real_vouch_judge_runs_and_the_lines_survive_it(appmod, monkeypatch):  # noqa: F811
    """_careful is not stubbed: the judge (stubbed model) marks nothing, and the refusal and
    the lines are handled after it."""
    a = appmod
    a._flagged = []
    monkeypatch.setattr(a, "_about_a_child", cm.about_a_child)
    _model_says(a, monkeypatch, REFUSAL_4161)
    real, ran = a._careful, []
    monkeypatch.setattr(a, "_careful", lambda *x, **k: ran.append(1) or real(*x, **k))
    text, _ = _events(_post(a, "chat", LOG_4161))
    assert ran, "the real judge was not reached"
    assert "pediatrician" not in text, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


def test_a_nursing_visitor_with_a_product_allowed_gets_no_2a(chat):
    barred = chat._not_for_children(NURSING, [])
    barred.allowed = ["Microbiome"]
    out = chat._with_gate_tail("Rest early.", barred)
    assert out == "Rest early."
    assert al.gate_tail("nursing", allowed=("Microbiome",)) == []
    assert al.gate_tail("nursing", allowed=("Microbiome",), cautions=("Do not use if breastfeeding.",)) == []


@pytest.mark.parametrize("answer", [
    "Rest early.\n\n" + al.CONTACT_LINES[1],
    al.CONTACT_LINES[0] + " Rest early.\n\n" + al.CONTACT_LINES[0],
    "Rest early.\n\n" + al.NURSING_LINES[1] + "\n\n" + al.NURSING_LINES[1],
    "Rest early.\n\n\u27e6CHIPS\u27e7" + al.CONTACT_LINES[1],
])
def test_the_block_is_once_and_in_order_whatever_the_answer_held(chat, answer):
    barred = chat._not_for_children(NURSING, [])
    block = "\n\n".join((*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES))
    out = chat._with_gate_tail(answer, barred)
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert out.count(line) == 1, out
    assert block in out and out.startswith("Rest early.")
    visible = out.split("\u27e6")[0].rstrip()
    assert visible.endswith(block)
    assert chat._with_gate_tail(out, barred) == out


# ── round 3: log 4161's other two sentences ──────────────────────────────────
def test_log_4161_s_guidance_and_cleared_sentences_are_on_the_list():
    for x in ["I can't give you guidance for your toddler.",
              "I cannot give any guidance for your baby.",
              "No product we offer is cleared for young children, and I won't name, link, or recommend any "
              "remedy for them\u2014not even to explain why.",
              "No product of ours is cleared for children.",
              "No product of ours is cleared for nursing.",
              "No product of ours is cleared for breastfeeding mothers."]:
        assert cm.refusal_sentence(x), x


@pytest.mark.parametrize("route", ROUTES)
def test_log_4161_s_exact_answer_keeps_only_its_offer_of_help(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, REFUSAL_4161)
    text, _ = _events(_post(chat, route, LOG_4161))
    for gone in ("I can't give you guidance for your toddler.", "is cleared for young children",
                 "won't name, link, or recommend", "pediatrician"):
        assert gone not in text, text
    assert text.startswith("If you have questions about your own health, I'm here to help.")
    for line in al.CONTACT_LINES:
        assert _once(text, line), text
