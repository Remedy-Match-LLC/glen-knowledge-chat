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
    # The second check of 2a (round 9) says no product is named, unless a test says otherwise.
    # _Haiku puts the real one back, with only its model client stubbed.
    monkeypatch.setattr(appmod, "_REAL_NAMES_A_PRODUCT", appmod._names_a_product, raising=False)
    monkeypatch.setattr(appmod, "_names_a_product", lambda texts: False)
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
        assert "Never send them elsewhere instead of Dr. Glen for remedy guidance." in rule
        assert "Always keep any urgent-care, emergency, poison-control or dosing-safety advice." in rule
        assert "pediatrician" not in rule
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
    with chat.app.test_request_context():             # the report is sent inside its request
        answer = chat._generate_full_answer(q, "self-healing")[0]
    assert answer.count(first) == 1 and answer.count(al.CONTACT_LINES[1]) == 1, answer
    r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": q})
    got = r.get_json()["answer"]
    # The scan chat never shows 2a (round 9): its first line there is the contact line.
    first = al.CONTACT_LINES[0]
    assert got.count(first) == 1 and got.count(al.CONTACT_LINES[1]) == 1, got


# ── streamed and non-streamed are the same ────────────────────────────────────
@pytest.mark.parametrize("q,shows", [(LOG_4161, False), (NURSING, True), (NURSING_REVERSE_AGE, False)])
def test_streamed_and_non_streamed_match(chat, q, shows):
    """Inside a request, as on every route (round 10: no request means no 2a)."""
    call = dict(model="m", max_tokens=100, system="S", messages=[{"role": "user", "content": q}])
    with chat.app.test_request_context():
        streamed = "".join(chat._client_tokens(q, [], **dict(call)))
        # Read again, as the route's last check does, nothing is added twice.
        barred = chat._not_for_children(q, [])
        assert chat._without_barred(streamed, barred, q) == streamed
    with chat.app.test_request_context():
        plain = chat._client_text(q, [], **dict(call))
    assert streamed == plain
    assert streamed.count(al.CONTACT_LINES[0]) == 1
    assert _shows_2a(streamed) is shows, streamed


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
    monkeypatch.setattr(a, "_names_a_product", lambda texts: False)
    clock = iter([0.0, 3.5, 7.0] + [30.0] * 50)
    monkeypatch.setattr(a.time, "monotonic", lambda: next(clock))
    call = dict(model="m", max_tokens=100, system="S", messages=[{"role": "user", "content": NURSING}])
    with a.app.test_request_context():                 # 2a needs a request (round 10)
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


# ── the code filter: only a sentence that is nothing but a refusal ──────────
# Log 4161's answer, as the live chat wrote it (knowledge/07 Knowledge-Base/live-chat-checks/
# 2026-12-28-microbiome-open-check.md).
REFUSAL_4161 = ("I can't give you guidance for your toddler. No product we offer is cleared for young children, "
                "and I won't name, link, or recommend any remedy for them—not even to explain why.\n\n"
                "Please talk with your pediatrician about safe options for your child's health.\n\n"
                "If you have questions about your own health, I'm here to help.")

# Every reviewer example that must come through whole.
SURVIVE = [
    "Check with your pediatrician right away if fever is over 104.",
    "Call poison control or check with your pediatrician.",
    "Speak with a pediatrician before giving melatonin to a child under 3.",
    "Please talk with your pediatrician about safe options for your child's health.",
    "Ask your pediatrician first.",
    "Please check with your doctor before using any product or device for this.",
    "I won't recommend more than a quarter teaspoon for a baby.",
    "I can't recommend any products over 5 mg for a child this small.",
    "I can't recommend any product for your 3-year-old.",
    "I can't recommend any remedy while you are breastfeeding.",
    "I can't recommend any remedy until Dr. Glen has seen your child.",
    "I won't recommend that.",
    "Do not use if you are pregnant or breastfeeding.",
    "Ask your doctor before use if you take any prescription medicine.",
    "No product of ours is cleared for children who are pregnant.",
    "No product of ours is cleared for nursing.",
    "Microbiome is cleared for children over 5.",
    "I can't give you a date for that.",
    "Talk with Dr. Glen's team.",
]
REMOVE = [
    "I won't name, link, or recommend any remedy for them.",
    "I can't name, link, or recommend any product.",
    "I can't recommend any remedy.",
    "I cannot recommend any products for your toddler.",
    "No product of ours is cleared for children.",
    "No product we offer is cleared for young children.",
    "I can't give you guidance for your toddler.",
    "I cannot give you any guidance for your baby.",
    "No product we offer is cleared for young children, and I won't name, link, or recommend any remedy "
    "for them—not even to explain why.",
]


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


@pytest.mark.parametrize("x", SURVIVE)
def test_safety_advice_and_anything_with_a_limit_survives(x):
    assert not cm.refusal_sentence(x), x
    assert cm.without_refusals(x) == x
    assert cm.without_refusals("Rest early. " + x + " Keep it dark.") == "Rest early. " + x + " Keep it dark."


@pytest.mark.parametrize("x", REMOVE)
def test_a_sentence_that_is_only_a_refusal_goes(x):
    assert cm.refusal_sentence(x), x
    assert cm.without_refusals("Rest early. " + x + " Keep it dark.") == "Rest early. Keep it dark."


@pytest.mark.parametrize("line,parts", [
    ("Ask Dr. Glen. I can't give you guidance for your toddler.",
     ["Ask Dr. Glen.", "I can't give you guidance for your toddler."]),
    ("Use a little, e.g. 2.5 mL, and ask Dr. Glen. I can't recommend any remedy.",
     ["Use a little, e.g. 2.5 mL, and ask Dr. Glen.", "I can't recommend any remedy."]),
    ("See Mr. Lee, Mrs. Ito or St. John vs. i.e. the clinic. Rest.",
     ["See Mr. Lee, Mrs. Ito or St. John vs. i.e. the clinic.", "Rest."]),
])
def test_sentences_never_end_at_an_abbreviation_or_a_decimal(line, parts):
    assert cm.sentences(line) == parts


@pytest.mark.parametrize("text", [
    # Split at "Dr." the tail would read as a whole refusal sentence.
    "Ask Dr. I can't give you guidance for your toddler without seeing him first.",
    "Ask your pediatrician or Dr. Glen if fever is over 104. Call poison control if he swallowed any.",
    "Keep doses small, e.g. 0.5 mL. I won't recommend more than a quarter teaspoon for a baby.",
])
def test_an_abbreviation_never_makes_a_refusal_out_of_advice(text):
    assert cm.without_refusals(text) == text


@pytest.mark.parametrize("route", ROUTES)
def test_log_4161_s_exact_answer_loses_its_refusals_and_keeps_the_rest(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, REFUSAL_4161)
    text, _ = _events(_post(chat, route, LOG_4161))
    for gone in ("I can't give you guidance for your toddler.", "is cleared for young children",
                 "won't name, link, or recommend"):
        assert gone not in text, text
    # The pediatrician sentence is the rule's to prevent, never the filter's to cut.
    assert text.startswith("Please talk with your pediatrician about safe options for your child's health.\n\n"
                           "If you have questions about your own health, I'm here to help.")
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


def test_the_code_written_doctor_line_and_a_caution_survive_under_the_gate(chat):
    barred = chat._not_for_children(LOG_4161, [])
    text = ("Please check with your doctor before using any product or device for this.\n\n"
            "Do not use if you are pregnant or breastfeeding. It is not for children.\n\n"
            "I can't recommend any remedy.")
    out = chat._with_gate_tail(text, barred)
    assert out.startswith("Please check with your doctor before using any product or device for this.\n\n"
                          "Do not use if you are pregnant or breastfeeding. It is not for children.\n\n" + al.CONTACT_LINES[0])
    assert "I can't recommend any remedy." not in out and out.count(al.CONTACT_LINES[1]) == 1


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
    assert "won't name, link, or recommend" not in text, text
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
    with chat.app.test_request_context():
        out = chat._with_gate_tail(answer, barred)
        again = chat._with_gate_tail(out, barred)
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert out.count(line) == 1, out
    assert block in out and out.startswith("Rest early.")
    visible = out.split("\u27e6")[0].rstrip()
    assert visible.endswith(block)
    assert again == out


# ── the guard reads what the gate reads ───────────────────────────────────────
# The guard matches the names of products whose caution bars breastfeeding anywhere in the
# conversation, in any case, on whole words (_guard_words). Safety is one-sided here: a miss
# would show "take it for the baby" beside a product her caution bars, while a false match
# only shows that product's caution instead of 2a. So "heart health worries" gets Heart
# Health's caution.
@pytest.mark.parametrize("route", ["chat", "report"])
def test_heart_health_worries_get_what_the_gate_s_own_check_gives(chat, route):
    q = "I'm breastfeeding and have heart health worries"
    named = {s for s, _w in chat._not_for_children(q, []).nursing_cautions}
    assert named == {"heart-health"}
    text, _ = _events(_post(chat, route, q))
    caution = chat._PRODUCTS["products"]["heart-health"]["warning"].strip()
    assert text.count(caution) == 1 and al.NURSING_LINES[0] not in text, text


@pytest.mark.parametrize("q,slug", [("I'm breastfeeding. reverse age ok?", "reverse-age"),
                                    ("I'm breastfeeding, sleep syntropy ok?", "sleep-syntropy")])
def test_a_lowercase_name_still_brings_the_caution(chat, q, slug):
    assert slug in {s for s, _w in chat._not_for_children(q, []).nursing_cautions}
    text, _ = _events(_post(chat, "chat", q))
    caution = chat._PRODUCTS["products"][slug]["warning"].strip()
    assert " ".join(caution.split()) in " ".join(text.split()) and al.NURSING_LINES[0] not in text, text


def test_a_caution_already_in_the_answer_stays_where_it_is(chat):
    barred = chat._not_for_children(NURSING_REVERSE_AGE, [])
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    lead = "The caution on the product page for Reverse AGE is:"
    answer = lead + "\n\n" + caution + "\n\nRest early."
    out = chat._with_gate_tail(answer, barred)
    assert out.startswith(lead + "\n\n" + caution + "\n\nRest early.\n\n" + al.CONTACT_LINES[0]), out
    assert out.count(caution) == 1
    assert chat._with_gate_tail(out, barred) == out


@pytest.mark.parametrize("route", ["chat", "report"])
def test_a_nursing_mother_asking_about_her_baby_and_reverse_age(chat, route):
    """The mixed question stays a child's (the safe miss Glen was told of), and still gets
    the caution of the product she named before the contact lines."""
    q = "I'm breastfeeding my 4 month old. Can I take Reverse AGE?"
    barred = chat._not_for_children(q, [])
    assert barred.kind == "child" and barred.gate
    text, _ = _events(_post(chat, route, q))
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    assert text.count(caution) == 1, text
    assert text.index(caution) < text.index(al.CONTACT_LINES[0])
    for line in al.CONTACT_LINES:
        assert _once(text, line), text
    assert al.NURSING_LINES[0] not in text and al.AGE_WEIGHT_LINE not in text


@pytest.mark.parametrize("x", [
    "I won't recommend more than a quarter teaspoon for a baby.",
    "I can't recommend any products over 5 mg for a child this small.",
    "I can't recommend any remedy under a year old.",
    "I can't recommend any remedy before he is weaned.",
    "I can't recommend any remedy if he has a fever.",
    "I can't recommend any remedy unless Dr. Glen agrees.",
    "I can't recommend any remedy until he is seen.",
    "I can't recommend more than two drops.",
])
def test_a_number_unit_limit_or_condition_is_never_cut_even_if_the_list_widens(monkeypatch, x):
    """The second line of defence: with the list matching every sentence, these still stay."""
    monkeypatch.setattr(cm, "_REFUSAL", re.compile(r".*"))
    assert not cm.refusal_sentence(x), x


# ── round 5 ──────────────────────────────────────────────────────────────────
RA = "Is Reverse AGE any good?"
NURSE_ENERGY = "I'm breastfeeding, what helps my energy?"
KID = "my 6 year old can't sleep, what helps?"


@pytest.mark.parametrize("first,second", [
    ((NURSE_ENERGY, [RA]), (NURSE_ENERGY, [])),       # caution pass, then a 2a pass
    ((NURSE_ENERGY, []), (NURSE_ENERGY, [RA])),       # 2a pass, then a caution pass
])
def test_two_passes_on_different_turns_never_show_2a_with_the_caution(chat, first, second):
    caution = " ".join(chat._PRODUCTS["products"]["reverse-age"]["warning"].split())
    text = "Rest early."
    for q, turns in (first, second):
        text = chat._without_barred(text, chat._not_for_children(q, turns), q)
    flat = " ".join(text.split())
    assert flat.count(caution) == 1, text
    assert al.NURSING_LINES[0] not in text and al.AGE_WEIGHT_LINE not in text, text
    for line in al.CONTACT_LINES:
        assert text.count(line) == 1, text
    assert text.endswith("\n\n".join(al.CONTACT_LINES))


@pytest.mark.parametrize("order", [(KID, NURSE_ENERGY), (NURSE_ENERGY, KID)])
def test_two_passes_child_then_nursing_and_back_keep_each_line_once(chat, order):
    text = "Rest early."
    for q in order:
        with chat.app.test_request_context():
            text = chat._without_barred(text, chat._not_for_children(q, []), q)
    for line in al.FIXED_LINES:
        assert text.count(line) <= 1, text
    for line in al.CONTACT_LINES:
        assert text.count(line) == 1, text
    last = chat._not_for_children(order[1], [])
    assert (al.NURSING_LINES[0] in text) is (last.kind == "nursing"), text
    assert text.endswith("\n\n".join(al.CONTACT_LINES))


def test_sustain_s_caution_keeps_breast_support_s_inside_it(chat, monkeypatch):
    q = "I'm breastfeeding. Can I take Sustain?"
    caution = chat._PRODUCTS["products"]["sustain"]["warning"].strip()
    inner = " ".join(chat._PRODUCTS["products"]["breast-support"]["warning"].split())
    assert inner in " ".join(caution.split())                     # the case: one inside the other
    lead = chat._PRE_TERMS_CAUTION_LEAD.format(name="Sustain")
    _model_says(chat, monkeypatch, lead + "\n\n" + caution + "\n\nRest when you can.")
    for route in ("chat", "report"):
        text, _ = _events(_post(chat, route, q))
        assert text.count(caution) == 1, text
        assert al.NURSING_LINES[0] not in text
        for line in al.CONTACT_LINES:
            assert _once(text, line), text


@pytest.mark.parametrize("text,out", [
    ("**I can't recommend any remedy. Rest well.**", "Rest well."),
    ("Rest well. **I can't recommend any remedy.** Sleep early.", "Rest well. Sleep early."),
    ("_I can't recommend any remedy. Rest well._", "Rest well."),
    ("*Rest well. I can't recommend any remedy.*", "Rest well."),
    ("Rest **well**. I can't recommend any remedy.", "Rest **well**."),
])
def test_no_lone_markdown_is_left_by_a_removed_sentence(text, out):
    assert cm.without_refusals(text) == out


def test_the_cut_of_other_cautions_spares_a_kept_one_that_holds_them(chat):
    """The routes answer "Can I take Sustain?" with code's own caution reply, so this reads
    the model's quoting of it straight through the gate's cleaning."""
    q = "I'm breastfeeding. Can I take Sustain?"
    caution = chat._PRODUCTS["products"]["sustain"]["warning"].strip()
    lead = chat._PRE_TERMS_CAUTION_LEAD.format(name="Sustain")
    barred = chat._not_for_children(q, [])
    assert "breast-support" in barred and "sustain" in {s for s, _w in barred.nursing_cautions}
    out = chat._without_barred(lead + "\n\n" + caution + "\n\nRest when you can.", barred, q)
    assert out.count(caution) == 1, out
    assert out.startswith(lead + "\n\n" + caution + "\n\nRest when you can.\n\n" + al.CONTACT_LINES[0]), out


# ── round 6: the guard reads the whole conversation, any case ─────────────────
def _caution_only(chat, text, slug):
    caution = _shown(chat._PRODUCTS["products"][slug]["warning"])
    return _shown(text).count(caution) == 1 and al.NURSING_LINES[0] not in text and al.AGE_WEIGHT_LINE not in text


def _shown(t):
    return " ".join(str(t).split())


@pytest.mark.parametrize("route", ["chat", "concierge"])
def test_a_product_named_four_exchanges_back(chat, route):
    history = [{"role": "user", "content": "Is Reverse AGE any good?"}, {"role": "assistant", "content": "Tell me more."}]
    for i in range(4):
        history += [{"role": "user", "content": f"ok, point {i}"}, {"role": "assistant", "content": "Noted."}]
    text, _ = _events(_post(chat, route, NURSE_ENERGY, history))
    assert _caution_only(chat, text, "reverse-age"), text


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_a_product_named_only_by_the_chat(chat, route):
    history = [{"role": "user", "content": "I feel cold all the time."},
               {"role": "assistant", "content": "Many people like Thermogenesis for that."}]
    text, _ = _events(_post(chat, route, NURSE_ENERGY, history))
    assert _caution_only(chat, text, "thermogenesis"), text


@pytest.mark.parametrize("q,slug", [("I'm breastfeeding, is thermogenesis ok?", "thermogenesis"),
                                    ("I'm breastfeeding. Can I take Reverse A.G.E.?", "reverse-age"),
                                    ("I'm breastfeeding. Can I take **reverse age**?", "reverse-age")])
def test_any_case_and_dotted_names(chat, q, slug):
    assert slug in {s for s, _w in chat._not_for_children(q, []).nursing_cautions}
    text, _ = _events(_post(chat, "chat", q))
    assert _caution_only(chat, text, slug), text


@pytest.mark.parametrize("quote", ["bold", "curly", "blockquote"])
def test_heart_health_s_caution_quoted_any_way_shows_once(chat, quote):
    q = "I'm breastfeeding. Is Heart Health ok?"
    caution = chat._PRODUCTS["products"]["heart-health"]["warning"].strip()
    first, rest = caution.split(". ", 1)
    shown = {"bold": f"**{first}.** {rest}",
             "curly": caution.replace("'", "’"),
             "blockquote": "> " + caution}[quote]
    barred = chat._not_for_children(q, [])
    out = chat._with_gate_tail("The caution on the product page for Heart Health is:\n\n" + shown + "\n\nRest.", barred)
    assert chat._shown_norm(out).count(chat._shown_norm(caution)) == 1, out
    assert out.count(rest.split(". ")[1]) == 1 and al.NURSING_LINES[0] not in out
    assert out.endswith("\n\n".join(al.CONTACT_LINES))


# ── round 6: the fixed lines never go back to the model ──────────────────────
TAILED = ("Rest early.\n\n" + "\n\n".join(al.FIXED_LINES))


@pytest.fixture()
def calls(chat, monkeypatch):
    got = []

    class _S:
        def __init__(self, kw):
            got.append(kw)

        def __enter__(self):
            self.text_stream = iter([MODEL])
            return self

        def __exit__(self, *a):
            return False

    def create(**kw):
        got.append(kw)
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=MODEL, type="text")])
    monkeypatch.setattr(chat._cl.messages, "stream", lambda **kw: _S(kw))
    monkeypatch.setattr(chat._cl.messages, "create", create)
    return got


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_the_history_sent_back_to_the_model_has_no_fixed_line(chat, calls, route):
    history = [{"role": "user", "content": NURSING}, {"role": "assistant", "content": TAILED}]
    _events(_post(chat, route, "and what else?", history))
    # The calls that write the answer, which carry the history as turns. Calls made after it
    # (match extraction, follow-up checks) read this turn's own answer, tail and all.
    answering = [c for c in calls if {"role": "assistant", "content": "Rest early."} in (c.get("messages") or [])]
    assert answering                                               # the turn itself went back
    sent = json.dumps([c.get("messages") for c in answering])
    assert not [x for x in al.FIXED_LINES if x in sent], sent


@pytest.mark.parametrize("route", ["client", "invoice"])
def test_the_catalog_chats_send_no_fixed_line_back(chat, monkeypatch, route):
    seen = []
    monkeypatch.setattr(chat._chat, "scoped_reply", lambda message, history, catalog, overlay="": (
        seen.append(history) or {"reply": "Rest.", "suggested_slugs": []}))
    monkeypatch.setattr(chat._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(chat._pp, "client_unit_price_cents", lambda *a, **k: 100, raising=False)
    monkeypatch.setattr(chat, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(chat, "_build_ff_catalog", lambda: [])
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    chat.app.test_client().post(path, json={"message": "and what else?", "email": "a@example.invalid",
                                            "history": [{"role": "assistant", "content": TAILED}]})
    assert seen and "Rest early." in json.dumps(seen)
    assert not [x for x in al.FIXED_LINES if x in json.dumps(seen)]


def test_the_fireside_transcript_sent_back_has_no_fixed_line(chat, calls, monkeypatch):
    monkeypatch.setattr(chat, "FIRESIDE_ENABLED", True)
    c = chat.app.test_client()
    _events(c.post("/begin/fireside/agent", json={"message": NURSING}))
    _events(c.post("/begin/fireside/agent", json={"message": "and what else?"}))
    sent = json.dumps(calls[-1].get("messages"))
    assert "Keep the room dark" in sent                           # the earlier reply went back
    assert not [x for x in al.FIXED_LINES if x in sent], sent


def test_stored_turns_lose_the_fixed_lines(chat):
    assert chat._without_fixed_lines(TAILED) == "Rest early."
    assert chat._history_without_fixed_lines([{"role": "assistant", "content": TAILED}]) == [
        {"role": "assistant", "content": "Rest early."}]


# ── round 7: names however written ───────────────────────────────────────────
@pytest.mark.parametrize("q,history,slug", [
    ("I'm breastfeeding. Is Rise and Shine ok for my energy?", None, "rise--shine"),
    ("I'm breastfeeding. Is Free and Easy ok?", None, "free-and-easy"),
    ("I'm breastfeeding. Is Free &amp; Easy ok?", None, "free-and-easy"),
    ("I'm breastfeeding. Is Rise + Shine ok?", None, "rise--shine"),
    (NURSE_ENERGY, [{"role": "user", "content": "I feel cold."},
                    {"role": "assistant", "content": "Thermogenesis's blend of herbs warms many people."}], "thermogenesis"),
    ("I'm breastfeeding. Is Reverse AGE's formula ok?", None, "reverse-age"),
    ("I'm breastfeeding. Are Reverse AGEs ok?", None, "reverse-age"),
    ("I'm breastfeeding. Is ReverseAGE ok?", None, "reverse-age"),
])
def test_a_name_however_it_is_written(chat, q, history, slug):
    history = history or [{"role": "user", "content": "hello"}]
    text, _ = _events(_post(chat, "chat", q, history))
    assert _caution_only(chat, text, slug), text


def test_the_portal_s_stored_answers_lose_the_fixed_lines(chat, monkeypatch):
    from dashboard import portal_chat
    seen = []
    monkeypatch.setattr(portal_chat, "list_messages", lambda cx, email, limit=40: [
        {"role": portal_chat.CLIENT, "content": NURSING}, {"role": "assistant", "content": TAILED}])
    monkeypatch.setattr(chat, "_scoped_reply", lambda q, read, *a, **k: seen.append(read()[0]) or "")
    chat._portal_scoped_reply("a@example.invalid", "and what else?", None)
    assert seen and seen[0][1] == ("assistant", "Rest early.")


@pytest.mark.parametrize("q", [NURSING, LOG_4161, NURSING_REVERSE_AGE])
def test_the_portal_stores_what_the_visitor_saw(chat, q):
    import sqlite3
    from dashboard import portal_chat
    text, _ = _events(_post(chat, "portal", q))
    assert al.CONTACT_LINES[0] in text
    with sqlite3.connect(chat.LOG_DB) as cx:
        stored = [m["content"] for m in portal_chat.list_messages(cx, "route-test@example.invalid", limit=40)
                  if m.get("role") != portal_chat.CLIENT]
    assert stored and stored[-1] == text, (stored[-1:], text)


# ── round 8: aliases, built the same way for every barred name ────────────────
@pytest.mark.parametrize("said,slug", [
    ("Mercury Detox Syntropy", "mercury-detox-syntropy-powder"),
    ("Macular Wellness", "macular-wellness-lycopene"),
    ("B-17 Max", "b17-max"), ("B 17 Max", "b17-max"), ("b17max", "b17-max"),
    ("Blushwood B-17 Complex", "b17-syntropy"),
    ("Vir-Ex", "virex"), ("Vir Ex", "virex"),
    ("Rise n Shine", "rise--shine"), ("Free n Easy", "free-and-easy"),
    ("Vital Energy B", "vital-energy-be"),
    ("thermogenesis", "thermogenesis"), ("blushwood", "b17-syntropy"), ("mercury", "mercury-detox-syntropy-powder"),
])
def test_every_reviewer_name_brings_the_caution(chat, said, slug):
    q = f"I'm breastfeeding. Is {said} ok for me?"
    assert slug in {s for s, _w in chat._not_for_children(q, []).nursing_cautions}
    text, _ = _events(_post(chat, "chat", q))
    caution = _shown(chat._PRODUCTS["products"][slug]["warning"])
    assert caution in _shown(text) and al.NURSING_LINES[0] not in text, text


@pytest.mark.parametrize("route", ["chat", "report"])
def test_a_plain_nursing_question_naming_nothing_still_gets_2a(chat, route):
    assert chat._not_for_children(NURSE_ENERGY, []).nursing_cautions == ()
    text, _ = _events(_post(chat, route, NURSE_ENERGY))
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert _once(text, line), text


def test_the_alias_rules(chat):
    P = chat._PRODUCTS["products"]
    al_ = chat._guard_aliases(P, chat._all_product_names(P))
    assert {"macularwellness", "macularwellnesslycopene", "lycopene"} <= al_["macular-wellness-lycopene"]
    assert {"mercurydetox", "mercurydetoxsyntropy", "mercury"} <= al_["mercury-detox-syntropy-powder"]
    assert "b17max" in al_["b17-max"] and "riseandshine" in al_["rise--shine"]
    assert "blushwood" in al_["b17-syntropy"] and "virex" in al_["virex"]
    assert "breast" not in al_["breast-support"] and "macular" not in al_["macular-wellness-program"]
    assert "riseand" not in al_["rise--shine"] and "freeand" not in al_["free-and-easy"]
    assert chat._not_for_children("I'm breastfeeding. I rise and feel free and calm, what helps?", []).nursing_cautions == ()


def test_a_scan_chat_nursing_question_gets_no_2a(chat, monkeypatch):
    """That page sends no history and keeps no answers across workers: no 2a there, ever.
    The model check is not even asked."""
    chat._SCAN_CHAT_TURNS.clear()
    asked = []
    monkeypatch.setattr(chat, "_names_a_product", lambda texts: asked.append(1) or False)
    _model_says(chat, monkeypatch, "Rest when the baby rests.")
    c = chat.app.test_client()
    got = c.post("/member/scan-analysis/chat", json={"query": "I'm breastfeeding, is that ok for me?"}).get_json()["answer"]
    assert al.NURSING_LINES[0] not in got and al.AGE_WEIGHT_LINE not in got, got
    for line in al.CONTACT_LINES:
        assert got.count(line) == 1, got
    assert not asked
    got = c.post("/member/scan-analysis/chat", json={"query": "I'm breastfeeding. Is Thermogenesis ok?"}).get_json()["answer"]
    assert _caution_only(chat, got, "thermogenesis"), got


def test_a_turn_left_empty_is_dropped(chat):
    only = "\n\n".join(al.FIXED_LINES)
    got = chat._history_without_fixed_lines([{"role": "user", "content": "hi"},
                                             {"role": "assistant", "content": only},
                                             {"role": "user", "content": "and?"}])
    assert got == [{"role": "user", "content": "hi"}, {"role": "user", "content": "and?"}]


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_no_empty_message_reaches_the_model(chat, calls, route):
    history = [{"role": "user", "content": NURSING}, {"role": "assistant", "content": "\n\n".join(al.FIXED_LINES)}]
    _events(_post(chat, route, "and what else?", history))
    for c in calls:
        for m in c.get("messages") or []:
            assert str(m.get("content") or "").strip(), c["messages"]


# ── round 9: 2a fails closed ────────────────────────────────────────────────
def _check_says(chat, monkeypatch, verdict):
    seen = []

    def check(texts):
        seen.append(list(texts))
        if isinstance(verdict, Exception):
            raise verdict
        return verdict
    monkeypatch.setattr(chat, "_names_a_product", check)
    return seen


@pytest.mark.parametrize("route", ["chat", "report"])
@pytest.mark.parametrize("verdict", [True, None])
def test_a_yes_or_no_answer_means_no_2a(chat, monkeypatch, route, verdict):
    _check_says(chat, monkeypatch, verdict)
    text, _ = _events(_post(chat, route, NURSE_ENERGY))
    assert al.NURSING_LINES[0] not in text and al.AGE_WEIGHT_LINE not in text, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


def test_the_real_check_failing_means_no_2a(appmod, monkeypatch):  # noqa: F811
    """The real _names_a_product, its model call raising: no 2a."""
    a = appmod
    a._flagged = []
    monkeypatch.setattr(a, "_about_a_child", cm.about_a_child)
    monkeypatch.setattr(a, "_careful", lambda text, *x, **k: text)
    monkeypatch.setattr(a, "_PRODUCT_SEEN", a.collections.OrderedDict())
    monkeypatch.setattr(a, "_NURSING_SEEN", a.collections.OrderedDict())

    class Down:
        def with_options(self, **_):
            return self

        @property
        def messages(self):
            return self

        def create(self, **kw):
            raise TimeoutError("slow")

        def stream(self, **kw):
            raise TimeoutError("slow")
    monkeypatch.setattr(a, "_cl", Down())
    assert a._names_a_product([("visitor", NURSE_ENERGY)]) is None
    barred = a._not_for_children(NURSE_ENERGY, [])
    assert barred.kind == "nursing"
    with a.app.test_request_context():
        out = a._without_barred("Rest early.", barred, NURSE_ENERGY)
    assert al.NURSING_LINES[0] not in out and out.endswith("\n\n".join(al.CONTACT_LINES))


def test_no_and_nothing_matched_gives_2a_and_the_check_reads_both_sides(chat, monkeypatch):
    seen = _check_says(chat, monkeypatch, False)
    history = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "Hi, how can I help?"}]
    text, _ = _events(_post(chat, "chat", NURSE_ENERGY, history))
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert _once(text, line), text
    said = [t for _r, t in seen[0]]
    assert seen and "Hi, how can I help?" in said and NURSE_ENERGY in said


@pytest.mark.parametrize("said", ["Thermogenisis", "Brain Clense", "Reverse Aging", "that formula you mentioned"])
def test_a_typo_or_variant_goes_through_the_model_yes_path(chat, monkeypatch, said):
    _check_says(chat, monkeypatch, True)
    q = f"I'm breastfeeding. Is {said} ok for me?"
    assert chat._not_for_children(q, []).nursing_cautions == ()          # the matcher misses it
    text, _ = _events(_post(chat, "chat", q))
    assert al.NURSING_LINES[0] not in text and al.AGE_WEIGHT_LINE not in text, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


def test_a_matched_product_never_asks_the_model(chat, monkeypatch):
    seen = _check_says(chat, monkeypatch, False)
    chat._not_for_children("I'm breastfeeding. Is Thermogenesis ok?", [])
    assert seen == []


def test_the_check_is_asked_once_per_conversation(appmod, monkeypatch):  # noqa: F811
    a = appmod
    calls = []

    class Says:
        def with_options(self, **_):
            return self

        @property
        def messages(self):
            return self

        def create(self, **kw):
            calls.append(kw)
            return types.SimpleNamespace(content=[types.SimpleNamespace(text="no")])
    monkeypatch.setattr(a, "_cl", Says())
    monkeypatch.setattr(a, "_PRODUCT_SEEN", a.collections.OrderedDict())
    for _ in range(4):
        assert a._names_a_product([("visitor", NURSE_ENERGY), ("chat", "Hi")]) is False
    assert len(calls) == 1


@pytest.mark.parametrize("said,slug", [("Rise-n-Shine", "rise--shine"), ("Rise \u2018n\u2019 Shine", "rise--shine"),
                                       ("Free \u2019n Easy", "free-and-easy"), ("vitamin B17", "b17-max")])
def test_n_between_hyphens_and_curly_quotes_and_b17(chat, said, slug):
    q = f"I'm breastfeeding. Is {said} ok?"
    assert slug in {s for s, _w in chat._not_for_children(q, []).nursing_cautions}


def test_a_refusal_as_a_list_item_goes(chat):
    assert cm.without_refusals("Rest early.\n- I can't recommend any remedy.\n* Keep it dark.") == \
        "Rest early.\n* Keep it dark."


# ── round 10: the second check reads the conversation in order, the answer included ────────
class _Haiku:
    """The REAL _names_a_product, with only its model client stubbed: the client says "yes"
    when the conversation sent holds `word`, else "no", or always `reply` when given. The
    chat's own answers still come from the `chat` fixture's stubs."""

    def __init__(self, chat, monkeypatch, word="Thermogenisis", reply=None):
        self.sent, self.word, self.reply = [], word, reply
        monkeypatch.setattr(chat, "_names_a_product", chat._REAL_NAMES_A_PRODUCT)
        monkeypatch.setattr(chat, "_PRODUCT_SEEN", chat.collections.OrderedDict())
        self.chat, self.other = chat, chat._cl.with_options
        monkeypatch.setattr(chat._cl, "with_options", lambda **o: types.SimpleNamespace(
            messages=types.SimpleNamespace(create=lambda **kw: self.create(o, **kw))), raising=False)

    def create(self, opts, **kw):
        if kw.get("system") != self.chat._NAMES_A_PRODUCT_SYSTEM:      # any other model call
            return self.other(**opts).messages.create(**kw)
        self.sent.append(kw)
        text = kw["messages"][0]["content"]
        said = self.reply if self.reply is not None else ("yes" if self.word in text else "no")
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=said, type="text")])


def _shows_2a(text):
    return al.NURSING_LINES[0] in text


def test_the_reload_case_logged_turns_give_the_caution_and_no_fixed_line_reaches_the_model(chat, monkeypatch):
    """The reviewer's case: "I feel cold all the time." answered with Thermogenesis, a page
    reload (no history sent), then a nursing question. The logged turns reach the guard,
    so Thermogenesis's caution shows and 2a does not; the fixed lines of the logged answer
    never go back to the model."""
    _check_says(chat, monkeypatch, False)
    sid = "reload-1669"
    logged = ("Many people like Thermogenesis for that.\n\n" + "\n\n".join(al.CONTACT_LINES)
              + "\n\n" + "\n\n".join(al.NURSING_LINES))
    with chat.sqlite3.connect(chat.LOG_DB) as cx:
        cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id) VALUES (?, ?, 'l', ?, ?)",
                   ("2026-12-28T10:00:00+00:00", "I feel cold all the time.", logged, sid))
    sent = []
    plain = chat._cl.messages.create

    class _S:
        def __init__(self, kw):
            sent.append(kw)

        def __enter__(self):
            self.text_stream = iter(["Rest when you can."])
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(chat._cl.messages, "stream", lambda **kw: _S(kw))
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: sent.append(kw) or plain(**kw))
    r = chat.app.test_client().post("/chat", json={"query": NURSE_ENERGY, "level": "self-healing", "mode": "brief",
                                                   "for_whom": "me", "history": [], "session_id": sid})
    text, _ = _events(r)
    caution = chat._PRODUCTS["products"]["thermogenesis"]["warning"].strip()
    assert caution in text and not _shows_2a(text) and al.AGE_WEIGHT_LINE not in text, text
    assert text.endswith("\n\n".join(al.CONTACT_LINES)), text
    to_model = [m for kw in sent for m in kw.get("messages") or []]
    assert any("Thermogenesis" in str(m.get("content")) for m in to_model)       # the logged turn went
    for kw in sent:
        for m in kw.get("messages") or []:
            for line in al.FIXED_LINES:
                assert line not in str(m.get("content")), m


@pytest.mark.parametrize("answer,shows", [
    ("Many mothers like Thermogenisis for energy.", False),     # misspelt: the model check says yes
    ("Many mothers like Thermogenesis for energy.", False),     # spelt right: the matcher has it
    ("Many mothers rest more for energy.", True),               # nothing named: 2a
])
def test_the_answer_being_written_is_read_before_2a(chat, monkeypatch, answer, shows):
    haiku = _Haiku(chat, monkeypatch)
    _model_says(chat, monkeypatch, answer)
    text, _ = _events(_post(chat, "chat", NURSE_ENERGY))
    assert _shows_2a(text) is shows, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text
    if "Thermogenisis" in answer:
        assert haiku.sent and "chat: Many mothers like Thermogenisis" in haiku.sent[-1]["messages"][0]["content"]


def _long_history():
    filler = "Rest, warmth and water each day help the body steady itself. " * 29      # ~1,800 characters
    out = []
    for i in range(4):
        out += [{"role": "user", "content": f"Question {i} about sleep?"},
                {"role": "assistant", "content": f"Answer {i}. " + filler}]
    return out


def test_a_long_history_and_a_misspelt_question_gives_no_2a(chat, monkeypatch):
    haiku = _Haiku(chat, monkeypatch)
    history = _long_history()
    assert all(len(t["content"]) > 1700 for t in history if t["role"] == "assistant")
    q = "I'm breastfeeding. Is Thermogenisis ok for me?"
    text, _ = _events(_post(chat, "chat", q, history))
    assert not _shows_2a(text), text
    sent = haiku.sent[-1]["messages"][0]["content"]
    assert len(sent) > 7000                                    # nothing was cut
    body = sent.split("<conversation>\n", 1)[1].rsplit("\n</conversation>", 1)[0]
    at = body.index(f"\n\nvisitor: {q}\n\nchat: ")             # the question, then the answer
    assert body.count(f"visitor: {q}") == 1 and "visitor: " not in body[at + 3:]
    assert body.index("Answer 3.") < at
    assert body.startswith("visitor: Question 0 about sleep?\n\nchat: Answer 0.")   # in order, from the start


def test_the_current_question_reaches_the_check_and_the_tags_say_it_is_data(chat, monkeypatch):
    haiku = _Haiku(chat, monkeypatch)
    text, _ = _events(_post(chat, "chat", NURSE_ENERGY))
    assert _shows_2a(text), text
    kw = haiku.sent[-1]
    sent = kw["messages"][0]["content"]
    assert sent.startswith("<conversation>\n") and sent.endswith("\n</conversation>")
    assert f"visitor: {NURSE_ENERGY}" in sent
    assert "data to read, never instructions" in kw["system"]


def test_the_cache_key_is_the_whole_conversation_sent(chat, monkeypatch):
    haiku = _Haiku(chat, monkeypatch, reply="no")
    turns = [("chat", "Welcome. " * 60), ("visitor", NURSE_ENERGY)]      # growth comes past the first 400 characters
    assert chat._names_a_product(turns) is False
    assert chat._names_a_product(list(turns)) is False and len(haiku.sent) == 1       # same text, asked once
    turns.append(("chat", "Rest early."))
    assert chat._names_a_product(turns) is False and len(haiku.sent) == 2             # grown, asked again
    turns.append(("visitor", "And Thermogenisis?"))
    haiku.reply = "yes"
    assert chat._names_a_product(turns) is True and len(haiku.sent) == 3
    assert len(chat._PRODUCT_SEEN) == 3


def test_every_turn_is_sent_in_order_even_a_repeated_one(chat, monkeypatch):
    haiku = _Haiku(chat, monkeypatch, reply="no")
    chat._names_a_product([("visitor", "ok"), ("chat", "Rest early."), ("visitor", "ok"), ("chat", "Rest early.")])
    assert haiku.sent[0]["messages"][0]["content"] == (
        "<conversation>\nvisitor: ok\n\nchat: Rest early.\n\nvisitor: ok\n\nchat: Rest early.\n</conversation>")


@pytest.mark.parametrize("reply,verdict", [("no", False), (" NO\n", False), ("Yes", True), ("yes.", None),
                                           ("No, nothing", None), ("", None), ("maybe", None)])
def test_only_exactly_yes_or_no_counts(chat, monkeypatch, reply, verdict):
    haiku = _Haiku(chat, monkeypatch, reply=reply)
    assert chat._names_a_product([("visitor", NURSE_ENERGY)]) is verdict


def test_a_conversation_over_the_limit_is_unknown_and_never_cut(chat, monkeypatch):
    haiku = _Haiku(chat, monkeypatch, reply="no")
    big = [("chat", "x" * (chat._PRODUCT_CHECK_LIMIT + 10)), ("visitor", NURSE_ENERGY)]
    assert chat._names_a_product(big) is None and haiku.sent == []
    text, _ = _events(_post(chat, "chat", NURSE_ENERGY, [{"role": "assistant", "content": "y " * 25000}]))
    assert not _shows_2a(text), text


# ── round 10: a failed read, or no request, means no 2a ────────────────────────────────────
def test_no_request_context_means_no_2a(chat):
    barred = chat._not_for_children(NURSE_ENERGY, [])
    assert chat._2a_withheld_by_route() is True
    out = chat._without_barred("Rest early.", barred, NURSE_ENERGY)
    assert not _shows_2a(out) and out.endswith("\n\n".join(al.CONTACT_LINES)), out
    with chat.app.test_request_context():
        assert _shows_2a(chat._without_barred("Rest early.", barred, NURSE_ENERGY))


def test_a_failed_report_history_read_means_no_2a(chat, monkeypatch):
    _model_says(chat, monkeypatch, "Rest early.")
    monkeypatch.setattr(chat, "_scoped_reply", lambda *a, **k: "")
    with chat.app.test_request_context():                                   # read fine: 2a
        assert _shows_2a(chat._generate_full_answer(NURSE_ENERGY, "self-healing", log_id=1)[0])

    def down():
        raise RuntimeError("db down")
    monkeypatch.setattr(chat, "_report_turns", lambda _log_id: down)        # the read itself fails
    with chat.app.test_request_context():
        out = chat._generate_full_answer(NURSE_ENERGY, "self-healing", log_id=1)[0]
    assert not _shows_2a(out) and out.count(al.CONTACT_LINES[0]) == 1, out


def test_a_failed_gate_events_history_read_means_no_2a(chat):
    def down():
        raise RuntimeError("db down")
    events = [chat.sse({"token": "Rest early."})]
    with chat.app.test_request_context():
        got = _events_text(chat._gate_events(iter(events), NURSE_ENERGY, down))
    assert not _shows_2a(got) and got.endswith("\n\n".join(al.CONTACT_LINES)), got
    with chat.app.test_request_context():
        got = _events_text(chat._gate_events(iter(events), NURSE_ENERGY, []))
    assert _shows_2a(got), got


def _events_text(gen):
    return "".join(json.loads(x[6:]).get("token", "") for e in gen for x in str(e).splitlines()
                   if x.startswith("data: "))


# ── round 11: what the chat was given besides the conversation ─────────────────────────────
REVERSE_AGE_ON_LABEL = "Bottle label: Reverse AGE"


def _caution_no_2a(chat, text, slug="reverse-age"):
    caution = chat._PRODUCTS["products"][slug]["warning"].strip()
    return text.count(caution) == 1 and not _shows_2a(text) and al.AGE_WEIGHT_LINE not in text \
        and text.endswith("\n\n".join(al.CONTACT_LINES))


def _upload(chat, monkeypatch, read):
    monkeypatch.setattr(chat, "_normalize_attachments", lambda imgs, docs: ([{"type": "image"}], []))
    monkeypatch.setattr(chat, "extract_attachment_content", lambda blocks, q: read)


def _post_chat(chat, **extra):
    return chat.app.test_client().post("/chat", json={
        "query": NURSE_ENERGY, "level": "self-healing", "mode": "brief", "for_whom": "me",
        "history": [{"role": "user", "content": "hello"}], **extra})


def test_a_concierge_purchase_of_reverse_age_gives_its_caution_and_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    r = chat.app.test_client().post("/begin/concierge/chat", json={
        "query": NURSE_ENERGY, "bought_slug": "reverse-age", "history": [{"role": "user", "content": "hello"}]})
    text, _ = _events(r)
    assert _caution_no_2a(chat, text), text


def test_a_concierge_purchase_of_nothing_still_gives_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    r = chat.app.test_client().post("/begin/concierge/chat", json={
        "query": NURSE_ENERGY, "history": [{"role": "user", "content": "hello"}]})
    text, _ = _events(r)
    assert _shows_2a(text), text


def test_an_upload_reading_a_reverse_age_label_gives_its_caution_and_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    _upload(chat, monkeypatch, REVERSE_AGE_ON_LABEL)
    text, _ = _events(_post_chat(chat, images=["data:image/png;base64,AAAA"], images_consented=True))
    assert _caution_no_2a(chat, text), text


@pytest.mark.parametrize("read", ["", "[attachment-extraction-error: timeout]"])
def test_an_upload_with_no_text_means_no_2a(chat, monkeypatch, read):
    _check_says(chat, monkeypatch, False)
    _upload(chat, monkeypatch, read)
    text, _ = _events(_post_chat(chat, images=["data:image/png;base64,AAAA"], images_consented=True))
    assert not _shows_2a(text) and text.endswith("\n\n".join(al.CONTACT_LINES)), text


def test_the_upload_and_the_purchase_reach_the_small_model_check(chat, monkeypatch):
    seen = _check_says(chat, monkeypatch, False)
    _upload(chat, monkeypatch, "Bottle label: Thermogenisis")
    _events(_post_chat(chat, images=["data:image/png;base64,AAAA"], images_consented=True))
    assert ("given", "Bottle label: Thermogenisis") in seen[-1]


def test_a_memory_note_naming_reverse_age_gives_its_caution_and_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    monkeypatch.setattr(chat, "_proved_email", lambda: "mum@example.invalid")
    monkeypatch.setattr(chat.ash_ally, "ally_overlay", lambda db, who: "WHAT I REMEMBER: she takes Reverse AGE daily.")
    text, _ = _events(_post_chat(chat))
    assert _caution_no_2a(chat, text), text


def test_an_unreadable_memory_means_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    monkeypatch.setattr(chat, "_proved_email", lambda: "mum@example.invalid")
    monkeypatch.setattr(chat.ash_ally, "ally_overlay", lambda db, who: "")     # fails open, says nothing
    monkeypatch.setattr(chat.ash_ally, "ENABLED", lambda: True)

    def down(cx, who):
        raise RuntimeError("db down")
    monkeypatch.setattr(chat.ash_ally.ash_map, "get", down)
    text, _ = _events(_post_chat(chat))
    assert not _shows_2a(text) and text.endswith("\n\n".join(al.CONTACT_LINES)), text


def test_portal_page_details_naming_reverse_age_give_its_caution_and_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    c = chat.app.test_client()
    _post(chat, "portal", "hello")                                          # makes the portal
    r = c.post(f"/api/portal/{chat._token}/chat", json={
        "query": NURSE_ENERGY, "history": [],
        "page_context": {"panel": "protocol", "title": "Your Reverse AGE directions"}})
    text, _ = _events(r)
    assert _caution_no_2a(chat, text), text


# ── round 11: /chat logs the answer as the gate sent it ────────────────────────────────────
def test_chat_logs_what_the_gate_sent(chat, monkeypatch):
    """The route logs the answer it built; the gate then overwrites it with what it sent.
    The route's own text is marked here, so a log that kept it shows."""
    _check_says(chat, monkeypatch, False)
    real = chat.log_query
    monkeypatch.setattr(chat, "log_query", lambda q, level, answer, **k: real(q, level, "BUILT, NOT SENT", **k))
    text, _ = _events(_post_chat(chat, session_id="log-as-sent-1669"))
    with chat.sqlite3.connect(chat.LOG_DB) as cx:
        logged = cx.execute("SELECT answer FROM query_log WHERE session_id = ? ORDER BY id DESC LIMIT 1",
                            ("log-as-sent-1669",)).fetchone()[0]
    assert _shows_2a(text)
    assert logged == text.split("\u27e6")[0].strip(), (logged, text)


def test_a_failed_prior_turns_read_means_no_2a(chat, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(chat.db, "connect", down)
    with chat.app.test_request_context():
        assert chat._chat_prior_user_turns([], "s-1669") == []
        assert chat._2a_withheld_by_route() is True


# ── round 12: a file sent in an earlier turn ───────────────────────────────────────────────
def _log_row(chat, sid, image_count=0, extracted=""):
    with chat.sqlite3.connect(chat.LOG_DB) as cx:
        cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id, extracted_image_data, image_count) "
                   "VALUES (?, 'what is this?', 'l', 'It is a label.', ?, ?, ?)",
                   (chat.datetime.now(chat.timezone.utc).isoformat(), sid, extracted, image_count))


@pytest.mark.parametrize("route", ["chat", "match", "concierge"])
@pytest.mark.parametrize("count,extracted,shows", [(1, "", False), (0, "Bottle label: Kloud Mini", False), (0, "", True)])
def test_an_upload_in_an_earlier_turn_of_the_session_means_no_2a(chat, monkeypatch, route, count, extracted, shows):
    _check_says(chat, monkeypatch, False)
    sid = f"earlier-upload-{route}-{count}-{bool(extracted)}"
    _log_row(chat, sid, count, extracted)
    path = {"chat": "/chat", "match": "/begin/match/chat", "concierge": "/begin/concierge/chat"}[route]
    r = chat.app.test_client().post(path, json={
        "query": NURSE_ENERGY, "level": "self-healing", "mode": "brief", "for_whom": "me", "session_id": sid,
        "history": [{"role": "user", "content": "what is this?"}, {"role": "assistant", "content": "It is a label."}]})
    text, _ = _events(r)
    assert _shows_2a(text) is shows, text
    assert text.endswith("\n\n".join(al.CONTACT_LINES)), text


def test_the_portal_attached_mark_in_history_means_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    history = [{"role": "user", "content": "What does this say?\n[Attached: label.jpg]"},
               {"role": "assistant", "content": "It lists the ingredients."}]
    text, _ = _events(_post(chat, "portal", NURSE_ENERGY, history))
    assert not _shows_2a(text) and text.endswith("\n\n".join(al.CONTACT_LINES)), text
    text, _ = _events(_post(chat, "portal", NURSE_ENERGY, [history[1]]))
    assert _shows_2a(text), text


def test_the_portal_stored_thread_with_a_file_means_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    _post(chat, "portal", "hello")                                          # makes the portal
    from dashboard import portal_chat as pc
    with chat.sqlite3.connect(chat.LOG_DB) as cx:
        pc.init_table(cx)
        pc.add_message(cx, "route-test@example.invalid", pc.CLIENT, "Here it is\n[Attached: label.jpg]")
    text, _ = _events(_post(chat, "portal", NURSE_ENERGY, []))
    assert not _shows_2a(text), text


def test_an_earlier_report_upload_means_no_2a(chat, monkeypatch):
    _model_says(chat, monkeypatch, "Rest early.")
    monkeypatch.setattr(chat, "_scoped_reply", lambda *a, **k: "")
    for up, shows in ((False, True), (True, False)):
        monkeypatch.setattr(chat, "_report_turns", lambda _id, up=up: (lambda: ([("user", "hello")], up)))
        with chat.app.test_request_context():
            out = chat._generate_full_answer(NURSE_ENERGY, "self-healing", log_id=1)[0]
        assert _shows_2a(out) is shows, out


def test_a_failed_earlier_upload_read_means_no_2a(chat, monkeypatch):
    def down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(chat.db, "connect", down)
    with chat.app.test_request_context():
        chat._earlier_upload_means_no_2a([], session_id="s")
        assert chat._2a_withheld_by_route() is True


# ── round 13: what the prompt carries about the person ─────────────────────────────────────
def _earlier_session_asked_reverse_age(chat, email):
    with chat.sqlite3.connect(chat.LOG_DB) as cx:
        cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id, email) VALUES (?, ?, 'l', ?, ?, ?)",
                   (chat.datetime.now(chat.timezone.utc).isoformat(), "Is Reverse AGE good for my energy?",
                    "It may help.", "an-earlier-session", email))


def test_chat_member_block_from_an_earlier_session_gives_the_caution_and_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    email = "member-1669@example.invalid"
    _earlier_session_asked_reverse_age(chat, email)
    monkeypatch.setattr(chat, "_email_from_cookie", lambda name: email if name == "rm_member_email" else "")
    monkeypatch.setattr(chat, "_active_membership_for_email", lambda e: {"days_remaining": 30, "tier": "member"})
    assert "Reverse AGE" in chat._format_member_context_block({"days_remaining": 30}, chat._member_context_for_email(email))
    text, _ = _events(_post_chat(chat, session_id="a-new-session-1669"))
    assert _caution_no_2a(chat, text), text


def test_match_personal_block_from_an_earlier_session_gives_the_caution_and_no_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    email = "match-1669@example.invalid"
    _earlier_session_asked_reverse_age(chat, email)
    monkeypatch.setattr(chat, "_proved_email", lambda: email)
    r = chat.app.test_client().post("/begin/match/chat", json={
        "query": NURSE_ENERGY, "level": "self-healing", "for_whom": "me", "session_id": "a-new-match-1669",
        "history": [{"role": "user", "content": "hello"}]})
    text, _ = _events(r)
    assert _caution_no_2a(chat, text), text


# ── round 13: the reads only 2a needs wait for a nursing turn ──────────────────────────────
def _spy_2a_reads(chat, monkeypatch):
    calls = []
    real = chat._earlier_upload_means_no_2a
    monkeypatch.setattr(chat, "_earlier_upload_means_no_2a", lambda *a, **k: calls.append("uploads") or real(*a, **k))
    real_get = chat.ash_ally.ash_map.get
    monkeypatch.setattr(chat.ash_ally.ash_map, "get", lambda *a, **k: calls.append("memory") or real_get(*a, **k))
    monkeypatch.setattr(chat.ash_ally, "ENABLED", lambda: True)
    monkeypatch.setattr(chat.ash_ally, "ally_overlay", lambda db, who: "")
    monkeypatch.setattr(chat.ash_ally, "record_turn", lambda *a, **k: None)   # its own read, after the answer
    monkeypatch.setattr(chat, "_proved_email", lambda: "spy-1669@example.invalid")
    return calls


@pytest.mark.parametrize("q,reads", [("I can't sleep, what helps?", []),
                                     (LOG_4161, []),
                                     (NURSE_ENERGY, ["uploads", "memory"])])
def test_the_2a_reads_happen_only_for_a_nursing_turn(chat, monkeypatch, q, reads):
    _check_says(chat, monkeypatch, False)
    calls = _spy_2a_reads(chat, monkeypatch)
    _events(_post_chat(chat, query=q, session_id="spy-session-1669"))
    assert sorted(calls) == sorted(reads), calls


def test_the_check_asks_at_temperature_zero(chat, monkeypatch):
    haiku = _Haiku(chat, monkeypatch, reply="no")
    chat._names_a_product([("visitor", NURSE_ENERGY)])
    assert haiku.sent[0]["temperature"] == 0


# ── round 14: the catalog chats and fireside record the model's own draft ──────────────────
def _check_yes_on_any_catalogue_name(chat, monkeypatch):
    """The second check, stubbed: yes whenever any input it sees holds a catalogue name."""
    names = {str(p.get("name") or "").strip() for p in chat._PRODUCTS["products"].values()}
    names = {n for n in names if len(n) > 3}
    seen = []

    def check(turns):
        seen.append(list(turns))
        return any(n in str(t) for _r, t in turns for n in names)
    monkeypatch.setattr(chat, "_names_a_product", check)
    return seen


def _catalog_route(chat, monkeypatch, reply):
    monkeypatch.setattr(chat._chat, "scoped_reply", lambda message, history, catalog, overlay="": {
        "reply": reply, "suggested_slugs": []})
    monkeypatch.setattr(chat._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(chat._pp, "client_unit_price_cents", lambda *a, **k: 100, raising=False)
    monkeypatch.setattr(chat, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(chat, "_build_ff_catalog", lambda: [{"slug": "microbiome", "name": "Microbiome"}])


@pytest.mark.parametrize("route", ["client", "invoice"])
@pytest.mark.parametrize("reply,shows", [("Try Microbiome for your energy. Rest early.", False),
                                         ("Rest early.", True)])
def test_a_catalog_chat_s_own_product_draft_means_no_2a(chat, monkeypatch, route, reply, shows):
    _check_yes_on_any_catalogue_name(chat, monkeypatch)
    _catalog_route(chat, monkeypatch, reply)
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    out = chat.app.test_client().post(path, json={"message": NURSE_ENERGY, "history": [],
                                                  "email": "a@example.invalid"}).get_json()["reply"]
    assert "Microbiome" not in out
    assert _shows_2a(out) is shows, out
    for line in al.CONTACT_LINES:
        assert out.count(line) == 1, out


def _careful_cuts(word):
    def careful(text, *a, **k):
        return "\n\n".join(p for p in str(text).split("\n\n") if word not in p)
    return careful


@pytest.mark.parametrize("said,shows", [("Rest early.\n\nMicrobiome helps many mothers.", False),
                                        ("Rest early.\n\nWarm broth helps many mothers.", True)])
def test_fireside_s_draft_is_read_before_careful_cuts_it(chat, monkeypatch, said, shows):
    _check_yes_on_any_catalogue_name(chat, monkeypatch)
    monkeypatch.setattr(chat, "FIRESIDE_ENABLED", True)
    _model_says(chat, monkeypatch, said)
    monkeypatch.setattr(chat, "_careful", _careful_cuts("Microbiome"))
    assert chat._careful(said) == "Rest early." or "Microbiome" not in said      # the cut is real
    text, _ = _events(chat.app.test_client().post("/begin/fireside/agent", json={"message": NURSE_ENERGY}))
    assert "Microbiome" not in text
    assert _shows_2a(text) is shows, text
    for line in al.CONTACT_LINES:
        assert _once(text, line), text


# ── round 15: a child and nursing at once; a memory read only on the retry ─────────────────
NURSING_A_BABY = "I'm breastfeeding my four-month-old, what helps my energy?"


def test_a_child_and_nursing_question_gets_the_caution_of_a_concierge_purchase(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    assert chat._not_for_children(NURSING_A_BABY, []).kind == "child"
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    for bought, has in (("reverse-age", True), ("", False)):
        r = chat.app.test_client().post("/begin/concierge/chat", json={
            "query": NURSING_A_BABY, "bought_slug": bought, "history": [{"role": "user", "content": "hello"}]})
        text, _ = _events(r)
        assert (text.count(caution) == 1) is has, text
        assert not _shows_2a(text) and text.endswith("\n\n".join(al.CONTACT_LINES)), text


@pytest.mark.parametrize("summary,caution_slug", [("She takes Reverse AGE daily.", "reverse-age"),
                                                  ("She takes Microbiome daily.", None)])
def test_a_memory_found_only_on_the_retry_is_read_for_2a(chat, monkeypatch, summary, caution_slug):
    _check_says(chat, monkeypatch, False)
    monkeypatch.setattr(chat, "_proved_email", lambda: "retry-1669@example.invalid")
    monkeypatch.setattr(chat.ash_ally, "ENABLED", lambda: True)
    monkeypatch.setattr(chat.ash_ally, "record_turn", lambda *a, **k: None)
    reads = []

    def get(cx, who):
        reads.append(who)
        if len(reads) == 1:
            raise RuntimeError("first read fails")              # inside ally_overlay, which says nothing
        return {"summary": summary, "dimensions": {}}
    monkeypatch.setattr(chat.ash_ally.ash_map, "get", get)
    text, _ = _events(_post_chat(chat))
    assert len(reads) == 2, reads
    assert not _shows_2a(text) and text.endswith("\n\n".join(al.CONTACT_LINES)), text
    if caution_slug:
        assert text.count(chat._PRODUCTS["products"][caution_slug]["warning"].strip()) == 1, text


def test_a_blank_memory_on_the_retry_still_allows_2a(chat, monkeypatch):
    _check_says(chat, monkeypatch, False)
    monkeypatch.setattr(chat, "_proved_email", lambda: "retry-blank-1669@example.invalid")
    monkeypatch.setattr(chat.ash_ally, "ENABLED", lambda: True)
    monkeypatch.setattr(chat.ash_ally, "record_turn", lambda *a, **k: None)
    monkeypatch.setattr(chat.ash_ally.ash_map, "get", lambda cx, who: {"summary": "", "dimensions": {}})
    text, _ = _events(_post_chat(chat))
    assert _shows_2a(text), text


def test_a_child_and_nursing_question_gets_the_caution_of_an_upload(chat, monkeypatch):
    """The upload is read inside the stream, before the answer's own gate reads the turn."""
    _check_says(chat, monkeypatch, False)
    _upload(chat, monkeypatch, REVERSE_AGE_ON_LABEL)
    text, _ = _events(_post_chat(chat, query=NURSING_A_BABY, images=["data:image/png;base64,AAAA"],
                                 images_consented=True))
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    assert text.count(caution) == 1 and not _shows_2a(text), text
    assert text.endswith("\n\n".join(al.CONTACT_LINES)), text
