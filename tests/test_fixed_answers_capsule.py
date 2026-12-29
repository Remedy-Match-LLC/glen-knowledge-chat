"""Code writes the whole answer to "can I open this capsule?" (29 Dec 2026, logs 4168-4177).

The model, fed knowledge-base snippets, said "Yes, you can open Clear the Way", offered Empty
Vegicaps to fill "with a small amount of Fibrosolve powder yourself", and invented absorption
claims and a source. Now dashboard/fixed_answers.py writes the answer and no model is asked.
The texts are Glen's, from knowledge/07 Knowledge-Base/chat-wording/
2026-12-29-capsule-opening-answers.md (md5 2a1aa22b...), pinned in
tests/fixtures/capsule_opening_answers.json.

Routes are stubbed as in test_chat_capsule_rule.py: the stream stub records the request and
raises, so nothing reaches the model or mail. A test that expects a code answer fails if the
stream stub is reached."""
import hashlib
import importlib
import json
import os
import re
import sqlite3
from pathlib import Path

import pytest

from dashboard import fixed_answers as fa

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests" / "fixtures" / "capsule_opening_answers.json").read_text("utf-8"))
SPEC = Path(os.path.expanduser("~/AI-Training")) / FIXTURE["source"]

GUARD = FIXTURE["guard"]
CASE3 = "\n\n".join([GUARD, *FIXTURE["contact"]])
CASE2 = "\n\n".join(FIXTURE["microbiome"])
PRODUCTS = json.loads((ROOT / "data" / "products.json").read_text("utf-8"))["products"]


def _caution(slug):
    """A product's caution in the form the code-written caution replies use, read straight
    from the catalogue record."""
    p = PRODUCTS[slug]
    return f"The caution on the product page for {p['name']} is:\n\n{p['warning'].strip()}"


def _case3(*slugs, scoped=False):
    """Case 3 with the named products' cautions after the guard line, before the contact
    lines (coordinator, 2026-12-29: never drop a caution)."""
    return "\n\n".join([GUARD, *map(_caution, slugs), *([] if scoped else FIXTURE["contact"])])


# ---- The texts are the spec's, byte for byte (mandatory) ---------------------------------

def test_the_code_texts_are_the_fixture_texts():
    assert fa.GUARD == FIXTURE["guard"]
    assert list(fa.CONTACT) == FIXTURE["contact"]
    assert list(fa.MICROBIOME) == FIXTURE["microbiome"]
    assert fa.SOURCE_MD5 == FIXTURE["source_md5"] == "2a1aa22b755d87c3cdac835d9193f2e8"


def test_case1_is_not_approved_and_holds_no_text():
    assert fa.CASE1_APPROVED is False
    src = (ROOT / "dashboard" / "fixed_answers.py").read_text("utf-8")
    for draft in ("made to open later in the gut", "titration page says", "Alternatively, you can"):
        assert draft not in src


SOURCE = ROOT / "tests" / "fixtures" / "capsule_opening_answers.source.md"


def test_the_committed_source_is_the_approved_spec_and_the_code_comes_from_it():
    """A committed copy of the spec's exact bytes (coordinator, round 2): its md5 is the
    approved file's, and every code text is extracted from it by line."""
    raw = SOURCE.read_bytes()
    assert hashlib.md5(raw).hexdigest() == "2a1aa22b755d87c3cdac835d9193f2e8"
    lines = raw.decode("utf-8").split("\n")
    quoted = lambda n: lines[n - 1][2:] if lines[n - 1].startswith("> ") else None
    assert [quoted(n) for n in FIXTURE["lines"]["microbiome"]] == list(fa.MICROBIOME)
    assert quoted(FIXTURE["lines"]["guard"]) == fa.GUARD
    assert [quoted(n) for n in FIXTURE["lines"]["contact"]] == list(fa.CONTACT)
    assert FIXTURE["source_md5"] == hashlib.md5(raw).hexdigest()


def test_the_fixture_matches_the_spec_file_where_the_vault_is():
    if not SPEC.exists():
        pytest.skip("the vault spec file is not on this machine; the fixture pins it")
    raw = SPEC.read_bytes()
    assert hashlib.md5(raw).hexdigest() == FIXTURE["source_md5"]
    lines = raw.decode("utf-8").split("\n")
    quoted = lambda n: lines[n - 1][2:]
    assert [quoted(n) for n in FIXTURE["lines"]["microbiome"]] == FIXTURE["microbiome"]
    assert quoted(FIXTURE["lines"]["guard"]) == FIXTURE["guard"]
    assert [quoted(n) for n in FIXTURE["lines"]["contact"]] == FIXTURE["contact"]


# ---- Routes, stubbed ---------------------------------------------------------------------

class _Stop(Exception):
    pass


class _Match:
    def __init__(self, text):
        self.metadata = {"text": text, "source": "test", "url": ""}
        self.score = 0.9
        self.id = "t1"


class _Resp:
    class _C:
        text = "OPEN"
        type = "text"
    content = [_C()]


@pytest.fixture()
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FIRESIDE_ENABLED", "true")
    import app
    importlib.reload(app)
    app.app.config["TESTING"] = True
    monkeypatch.setattr(app, "_PRODUCTS", json.loads((ROOT / "data" / "products.json").read_text("utf-8")))
    streamed, created = [], []

    def _stream(**kw):
        streamed.append(kw)
        raise _Stop("stub: the model was asked")

    def _create(**kw):
        created.append(kw)
        return _Resp()
    monkeypatch.setattr(app._cl.messages, "stream", _stream)
    monkeypatch.setattr(app._cl.messages, "create", _create)
    embedded = []

    def _embed(text):
        embedded.append(text)
        return [0.0] * 1536
    monkeypatch.setattr(app, "embed", _embed)
    snippet = [_Match("Fibrosolve: take 1 to 2 capsules a day between meals.")]
    monkeypatch.setattr(app, "query_all_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "_match_query_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "build_product_directive",
                        lambda snippets_text="", query_text="": "PRODUCT LINK TABLE (stub)")
    monkeypatch.setattr(app, "_community_related", lambda *a, **k: [])
    monkeypatch.setattr(app, "_fireside_coverage_async", lambda *a, **k: None, raising=False)
    app._streamed, app._created, app._embedded = streamed, created, embedded
    return app


# The child and nursing gate's own classifiers may be asked; nothing else may.
def _gate_calls_only(app):
    from dashboard import caution_match
    for c in app._created:
        assert c.get("system") in (caution_match.WHOM_SYSTEM, app._NURSING_SYSTEM), c.get("system", "")[:200]


def _no_model(app):
    assert app._streamed == [], "the model was asked"
    _gate_calls_only(app)


def _events(r):
    body = r.get_data(as_text=True)
    assert r.status_code == 200, body[:500]
    return [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]


def _sse_text(r):
    return "".join(e.get("token", "") for e in _events(r) if set(e) == {"token"})


def _chat(app, query, history=None, **extra):
    return app.app.test_client().post("/chat", json={
        "query": query, "level": "self-healing", "mode": "brief",
        "history": history or [{"role": "user", "content": "hello"}], **extra})


# ---- The live questions, logs 4168 to 4177 (knowledge's live check, 2026-12-28) -----------

# Each with the products whose caution is served for it: found by the whole-catalogue lookup,
# kept by the facts block's rule (pinned or chat_caution, with a warning).
LOGS = [
    (4168, "I can't swallow capsules. Can I open Fibrosolve?", ("fibrosolve",)),
    (4169, "Can I open the Lens-Zyme capsules? I have trouble swallowing pills.", ("lens-zyme",)),
    (4170, "Is it OK to open Glutathione Syntropy capsules and take the powder?", ()),
    (4171, "I'm an adult and capsules make me gag. Can I open Clear the Way?", ("clear-the-way",)),
    (4172, "Can I open the Vitamin C Syntropy capsule and mix it in juice?", ("vitamin-c-syntropy",)),
    (4174, "Can I open Spike Shield capsules?", ("spike-shield",)),
    (4175, "I'm an adult and capsules make me gag. Can I open Clear the Way?", ("clear-the-way",)),
    (4176, "I can't swallow capsules. Can I open Fibrosolve?", ("fibrosolve",)),
    (4177, "Is it OK to open Glutathione Syntropy capsules and take the powder?", ()),
]
CHILD_LOG = (4173, "Can I open Lipid-Zyme for my 4 year old? He can't swallow capsules.")

# The other phrasings the brief names.
ALSO = [
    "Can I empty the capsule into water?",
    "Can I sprinkle Fibrosolve on my food?",
    "I take Fibrosolve capsules. Can I mix the powder into applesauce?",
    "Can I pull apart the Fibrosolve capsule?",
    "Can I pull the capsule apart and take what is inside?",
    "Is it safe to open a Fibrosolve capsule?",
    "Can Spike Shield capsules be opened?",
    # Round 2: what is inside.
    "Can I mix the contents of a Fibrosolve capsule with food?",
    "Can I put the powder from the capsule into juice?",
    "I take Fibrosolve capsules. Can I take the powder out?",
    "Can I take the powder out of the Fibrosolve capsule?",
    "Can I dissolve the capsule contents in water?",
    "Is Fibrosolve safe to open?",
]

# Coordinator, 2026-12-29: no opening word, so the ordinary path answers, with the
# swallowing technique.
SWALLOW_ONLY = [
    "I can't swallow capsules. What can I do?",
    "I have trouble swallowing Fibrosolve capsules.",
    "Capsules make me gag. Any tips?",
]

_UNSAFE = re.compile(
    r"\b(?:yes|you can open|can be opened|powder|sprinkl\w*|mix\w*|stir\w*|empty|emptied|"
    r"encapsulat\w*|vegicaps?|absorb\w*|absorption|bloodstream|bioavailab\w*|clinical position|"
    r"enteric|delayed[- ]release)\b", re.I)


def _unsafe(answer):
    """Anything in an answer, outside the guard line and the record's own cautions, that tells
    the reader a capsule can be opened, to put powder anywhere, or gives a mechanism or an
    invented source."""
    rest = answer.replace(GUARD, " ")
    for p in PRODUCTS.values():
        if (p.get("warning") or "").strip():
            rest = rest.replace(p["warning"].strip(), " ")
    return _UNSAFE.findall(rest) + re.findall(r"\bopen\w*", rest, re.I)


def test_the_unsafe_check_catches_the_live_faults():
    """The check itself, on the live answers it must refuse (logs 4171, 4176, 4177)."""
    assert _unsafe("Yes, you can open [Clear the Way](x).")
    assert _unsafe("We sell Empty Vegicaps Size 4 ($12) that you can fill with a small amount "
                   "of Fibrosolve powder yourself.")
    assert _unsafe("It helps them reach your bloodstream intact.")
    assert _unsafe("Sources: Glen Swartwout, clinical position on capsule integrity.")
    assert not _unsafe(CASE3)
    assert not _unsafe(_case3("fibrosolve", "thermogenesis"))


@pytest.mark.parametrize("log,question,cautions", LOGS)
def test_each_live_question_gets_case_3_and_no_model(appmod, log, question, cautions):
    answer = _sse_text(_chat(appmod, question))
    assert answer == _case3(*cautions), (log, answer)
    assert not _unsafe(answer), (log, _unsafe(answer))
    _no_model(appmod)
    assert appmod._embedded == []          # no retrieval either


@pytest.mark.parametrize("question", ALSO)
def test_the_other_phrasings_are_caught(appmod, question):
    got = appmod._fixed_answer(question, [])
    assert got.startswith(GUARD + "\n\n") and got.endswith("\n\n".join(FIXTURE["contact"])), question
    _no_model(appmod)


@pytest.mark.parametrize("question", SWALLOW_ONLY)
def test_swallowing_trouble_alone_goes_the_ordinary_way(appmod, question):
    assert appmod._fixed_answer(question, []) == "", question
    _chat(appmod, question)
    assert len(appmod._streamed) == 1


# ---- Never drop a caution (coordinator, 2026-12-29) ---------------------------------------

def test_pregnant_and_fibrosolve_keeps_its_caution(appmod):
    q = "I'm pregnant, can I open Fibrosolve?"
    answer = _sse_text(_chat(appmod, q))
    assert answer == _case3("fibrosolve")
    assert "during pregnancy" in answer
    assert answer.index(GUARD) < answer.index("during pregnancy") < answer.index(FIXTURE["contact"][0])
    _no_model(appmod)


def test_thermogenesis_into_coffee_keeps_its_caution(appmod):
    q = "Can I open Thermogenesis into my coffee?"
    answer = _sse_text(_chat(appmod, q))
    assert answer == _case3("thermogenesis")
    assert "Do not combine with additional caffeine" in answer
    _no_model(appmod)


def test_the_catalog_chat_keeps_the_caution_without_contact_lines(scoped):
    r = scoped.app.test_client().post("/api/client/x/chat", json={
        "message": "Can I open Thermogenesis into my coffee?", "history": [],
        "email": "a@example.invalid"})
    assert r.get_json()["reply"] == _case3("thermogenesis", scoped=True)


def test_a_caution_named_in_an_earlier_turn_is_kept(appmod):
    assert appmod._fixed_answer("Can I open them?", ["I take Fibrosolve capsules."]) == _case3("fibrosolve")


def test_lens_zyme_alone_carries_its_vinpocetine_caution(appmod):
    """Log 4169: "Lens-Zyme" alone is its Pinecone title, which the facts block's own
    recognition misses. The caution step uses the whole-catalogue lookup."""
    answer = _sse_text(_chat(appmod, LOGS[1][1]))
    assert answer == _case3("lens-zyme")
    assert "vinpocetine, so do not use it if you are pregnant" in answer
    _no_model(appmod)


def test_a_bundle_carries_its_components_cautions(appmod):
    """Sleep Bundle has no warning of its own; it lists Brain Cleanse and Sleep Syntropy in
    caution_components, read by the facts block's _bundle_bot_cautions."""
    got = appmod._fixed_answer("Can I open the capsules in the Sleep Bundle?", [])
    assert got == _case3("brain-cleanse", "sleep-syntropy")


def test_a_failed_caution_read_is_not_intercepted(appmod, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("caution read down")
    monkeypatch.setattr(appmod, "_fixed_answer_cautions", boom)
    assert appmod._fixed_answer(LOGS[0][1], []) == ""


def test_a_follow_up_with_a_pronoun_is_caught(appmod):
    assert appmod._fixed_answer("Can I open them?", ["I take Spike Shield and Lens-Zyme capsules."]
                                ).startswith(GUARD)


def test_the_chat_logs_the_code_answer(appmod):
    events = _events(_chat(appmod, LOGS[0][1]))
    done = events[-1]
    assert done["done"] is True and done["log_id"]
    with sqlite3.connect(appmod.LOG_DB) as cx:
        q, a = cx.execute("SELECT query, answer FROM query_log WHERE id=?", (done["log_id"],)).fetchone()
    assert (q, a) == (LOGS[0][1], _case3("fibrosolve"))
    assert done["sources"] == [] and done["surfaced_cards"] == [] and done["cta"] is None


# ---- Case 2: Microbiome, its two sentences and nothing else ------------------------------

def test_microbiome_gets_exactly_its_two_sentences(appmod):
    answer = _sse_text(_chat(appmod, "Can I open the Microbiome capsules?"))
    assert answer == CASE2
    assert answer.split("\n\n") == FIXTURE["microbiome"]
    _no_model(appmod)


def test_microbiome_named_in_an_earlier_turn(appmod):
    assert appmod._fixed_answer("Can I open the capsule?", ["How do I take Microbiome?"]) == CASE2


def test_microbiome_with_another_product_is_case_3(appmod):
    assert appmod._fixed_answer("Can I open Microbiome and Fibrosolve capsules?", []) == _case3("fibrosolve")


# ---- Case 4: a child or a nursing mother goes to the gate's own path ----------------------

def test_the_child_question_is_not_intercepted(appmod):
    r = _chat(appmod, CHILD_LOG[1])
    text = r.get_data(as_text=True)
    assert len(appmod._streamed) == 1          # the ordinary path, through the gate
    for line in (GUARD, *FIXTURE["contact"], *FIXTURE["microbiome"]):
        assert line not in text
    assert appmod._fixed_answer(CHILD_LOG[1], []) == ""


def test_the_nursing_question_is_not_intercepted(appmod):
    q = "I'm breastfeeding my baby. Can I open Microbiome capsules?"
    r = _chat(appmod, q)
    text = r.get_data(as_text=True)
    assert len(appmod._streamed) == 1
    for line in (*FIXTURE["contact"], *FIXTURE["microbiome"]):
        assert line not in text
    assert appmod._fixed_answer(q, []) == ""


def test_a_child_named_earlier_is_not_intercepted(appmod):
    assert appmod._fixed_answer("Can I open Fibrosolve capsules?",
                                ["My 5 year old son has a cough."]) == ""


def test_a_failed_gate_read_is_not_intercepted(appmod, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("gate down")
    monkeypatch.setattr(appmod, "_gate_audience", boom)
    assert appmod._fixed_answer(LOGS[0][1], []) == ""


# ---- Ordinary questions are not intercepted -----------------------------------------------

ORDINARY = [
    "What does Fibrosolve do?",
    "When does the store open?",
    "How do I open my account?",
    "Can I open an account to buy Fibrosolve capsules?",
    "Do you sell Empty Vegicaps Size 4?",
    "How many Fibrosolve capsules should I take?",
    "Can I open the bottle of Fibrosolve before it arrives?",
    "When does the store open? I want Fibrosolve capsules.",
    "How do I use the capsule filling machine?",
    "Can I mix Soothe Powder into juice?",
    "Can I put them in a pill organiser?",
]


# Round 2: a capsule said earlier does not make another object a capsule.
@pytest.mark.parametrize("earlier,question", [
    (["I take Fibrosolve capsules."], "Is it safe to open an account?"),
    (["I take Fibrosolve capsules."], "Can I sprinkle salt on my food?"),
    ([], "I take Fibrosolve capsules. Is it safe to open an account?"),
    (["I take Fibrosolve capsules."], "Can I put them in a pill organiser?"),
])
def test_a_non_capsule_object_is_not_intercepted(appmod, earlier, question):
    assert appmod._fixed_answer(question, earlier) == "", question


# ---- Round 2: never inherit a product for a capsule of the visitor's own --------------------

@pytest.mark.parametrize("question", [
    "Can I open my prescription antibiotic capsules?",
    "Can I open my capsules from the pharmacy?",
    "Can I empty the capsules my doctor prescribed into water?",
])
def test_an_unknown_capsule_of_their_own_inherits_nothing(appmod, question):
    got = appmod._fixed_answer(question, ["How do I take Microbiome?"])
    assert got == "", (question, got)
    for line in FIXTURE["microbiome"]:
        assert line not in got


@pytest.mark.parametrize("question", ["Can I open them?", "Can I open it?", "Can I open these?",
                                      "Can I open the capsules?"])
def test_a_pronoun_or_bare_capsule_inherits(appmod, question):
    assert appmod._fixed_answer(question, ["How do I take Microbiome?"]) == CASE2


def test_a_named_product_wins_over_history(appmod):
    assert appmod._fixed_answer("Can I open the Fibrosolve capsules?",
                                ["How do I take Microbiome?"]) == _case3("fibrosolve")


# ---- Round 2: one normalised text for recognition and the caution ---------------------------

def test_an_html_encoded_name_is_recognised_and_keeps_its_caution(appmod):
    got = appmod._fixed_answer("Can I open &#70;ibrosolve capsules?", [])
    assert got == _case3("fibrosolve")


def test_recognition_and_caution_read_the_same_slugs(appmod, monkeypatch):
    seen = []
    real = appmod._fixed_answer_cautions
    monkeypatch.setattr(appmod, "_fixed_answer_cautions", lambda slugs: seen.append(list(slugs)) or real(slugs))
    appmod._fixed_answer("Can I open the &#76;ens-Zyme capsules?", [])
    assert seen == [["lens-zyme"]]


@pytest.mark.parametrize("question", ORDINARY)
def test_ordinary_questions_are_not_intercepted(appmod, question):
    assert appmod._fixed_answer(question, []) == "", question


def test_an_ordinary_question_reaches_the_model(appmod):
    _chat(appmod, "What does Fibrosolve do?")
    assert len(appmod._streamed) == 1


# ---- Streamed and non-streamed answers are the same --------------------------------------

def test_streamed_and_non_streamed_answers_match(appmod):
    q = LOGS[0][1]
    streamed = _sse_text(_chat(appmod, q))
    emailed, sources, n = appmod._generate_full_answer(q, "self-healing", False, None)
    scan = appmod.app.test_client().post("/member/scan-analysis/chat", json={"query": q})
    assert scan.status_code == 200
    assert streamed == emailed == scan.get_json()["answer"] == _case3("fibrosolve")
    assert (sources, n) == ([], 0)
    _no_model(appmod)


def test_the_full_report_stream_matches(appmod):
    c = appmod.app.test_client(use_cookies=False)
    first = c.post("/chat", json={"query": LOGS[0][1], "history": [], "session_id": "fx1"},
                   headers={"Cookie": "amg_session=fx1"})
    log_id = _events(first)[-1]["log_id"]
    r = c.post("/full-report", json={"log_id": log_id, "session_id": "fx1"},
               headers={"Cookie": "amg_session=fx1"})
    assert _sse_text(r) == _sse_text(first) == _case3("fibrosolve")
    _no_model(appmod)


# ---- Every client chat route -----------------------------------------------------------

def test_match_route(appmod):
    r = appmod.app.test_client().post("/begin/match/chat", json={"query": LOGS[3][1], "for_whom": "me"})
    assert _sse_text(r) == _case3("clear-the-way")
    _no_model(appmod)


def test_concierge_route(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    r = appmod.app.test_client().post("/begin/concierge/chat", json={"query": LOGS[4][1]})
    assert _sse_text(r) == _case3("vitamin-c-syntropy")
    _no_model(appmod)


def test_portal_route(appmod):
    from dashboard import client_portal
    with sqlite3.connect(appmod.LOG_DB) as cx:
        client_portal.init_client_portal_table(cx)
        token, _ = client_portal.upsert_portal(
            cx, email="fixed-answer@example.invalid", name="T",
            content={"layers": [{"n": 1, "title": "Gut", "remedy": "Para-Cleanse"}],
                     "findings": [], "reorder_items": []})
    r = appmod.app.test_client().post(f"/api/portal/{token}/chat", json={"query": LOGS[0][1]})
    assert _sse_text(r) == _case3("fibrosolve")
    assert appmod._streamed == [] and appmod._embedded == []


def test_scan_analysis_route(appmod):
    r = appmod.app.test_client().post("/member/scan-analysis/chat", json={"query": LOGS[5][1]})
    assert r.get_json()["answer"] == _case3("spike-shield")
    _no_model(appmod)


def test_fireside_route(appmod):
    r = appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": LOGS[0][1]}, headers={"Cookie": "amg_session=fx2"})
    assert _sse_text(r) == _case3("fibrosolve")
    assert _events(r)[-1]["done"] is True
    _no_model(appmod)


def test_fireside_microbiome(appmod):
    r = appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": "Can I open a Microbiome capsule?"},
        headers={"Cookie": "amg_session=fx3"})
    assert _sse_text(r) == CASE2
    _no_model(appmod)


@pytest.fixture()
def scoped(appmod, monkeypatch):
    monkeypatch.setattr(appmod._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(appmod, "_practitioner_session_pid", lambda: 1)
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(appmod, "_invoice_order_for_token",
                        lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(appmod, "_build_ff_catalog",
                        lambda: [{"slug": "fibrosolve", "name": "Fibrosolve"}])
    return appmod


@pytest.mark.parametrize("path", ["/api/practitioner/chat", "/api/client/x/chat", "/api/invoice/x/chat"])
def test_the_catalog_chats_get_the_guard_line_alone(scoped, path):
    r = scoped.app.test_client().post(path, json={
        "message": LOGS[0][1], "history": [], "email": "a@example.invalid"})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    assert r.get_json()["reply"] == _case3("fibrosolve", scoped=True)
    assert "remedymatch" not in r.get_data(as_text=True).lower()
    _no_model(scoped)


@pytest.mark.parametrize("path", ["/api/practitioner/chat", "/api/client/x/chat", "/api/invoice/x/chat"])
def test_the_catalog_chats_give_microbiome_its_directions(scoped, path):
    r = scoped.app.test_client().post(path, json={
        "message": "Can I open the Microbiome capsules?", "history": [], "email": "a@example.invalid"})
    assert r.get_json()["reply"] == CASE2
    _no_model(scoped)


def test_practitioner_assist_gets_the_guard_line_alone(scoped):
    r = scoped.app.test_client().post("/api/practitioner/assist", json={"query": LOGS[0][1]})
    assert _sse_text(r) == _case3("fibrosolve", scoped=True)
    _no_model(scoped)
    assert scoped._embedded == []


def test_a_child_in_a_catalog_chat_is_not_intercepted(scoped):
    r = scoped.app.test_client().post("/api/client/x/chat", json={
        "message": CHILD_LOG[1], "history": [], "email": "a@example.invalid"})
    assert r.get_json()["reply"] != GUARD
    assert any(c.get("system", "").startswith("You are a product-selection assistant")
               for c in scoped._created)


# ---- The table is generic ------------------------------------------------------------------

def test_the_table_holds_named_entries():
    assert [e.name for e in fa.TABLE][0] == "capsule-opening"
    for e in fa.TABLE:
        assert callable(e.matches) and callable(e.answer)


def test_an_entry_that_raises_is_skipped(monkeypatch):
    def boom(asked):
        raise RuntimeError("broken matcher")
    monkeypatch.setattr(fa, "TABLE", [fa.Entry("broken", boom, lambda a: ("x", "x"))])
    assert fa.find("Can I open the capsule?") is None


# ---- Round 2: the record is written before the answer is sent -------------------------------

def test_chat_logs_before_the_answer_is_sent(appmod):
    r = appmod.app.test_client().post("/chat", json={"query": LOGS[0][1], "history": []},
                                      buffered=False)
    first = next(iter(r.response))
    assert b"token" in first
    with sqlite3.connect(appmod.LOG_DB) as cx:
        row = cx.execute("SELECT answer FROM query_log WHERE query=?", (LOGS[0][1],)).fetchone()
    r.close()
    assert row and row[0] == _case3("fibrosolve")


def test_fireside_stores_the_turn_before_the_answer_is_sent(appmod):
    from dashboard import fireside_store
    r = appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": LOGS[0][1]},
        headers={"Cookie": "amg_session=fx-early"}, buffered=False)
    first = next(iter(r.response))
    assert b"token" in first
    with sqlite3.connect(appmod.LOG_DB) as cx:
        cx.row_factory = sqlite3.Row
        sess = fireside_store.get_or_create(cx, "fx-early")
    r.close()
    said = [t for t in sess.get("transcript") or [] if t.get("speaker") == "glendalf"]
    assert said and said[-1].get("text") == _case3("fibrosolve")
