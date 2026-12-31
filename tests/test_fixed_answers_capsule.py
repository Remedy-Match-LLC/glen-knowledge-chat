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


PRESCRIBER = ("Please talk with your prescribing doctor before making any changes or additions "
              "to your plan for self-healing.")


def _served(slug):
    p = PRODUCTS[slug]
    return bool((p.get("copy_pinned") or p.get("chat_caution")) and (p.get("warning") or "").strip())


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
    def __init__(self, text="OPEN"):
        class _C:
            type = "text"
        self.content = [_C()]
        self.content[0].text = text


@pytest.fixture()
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FIRESIDE_ENABLED", "true")
    import app
    importlib.reload(app)
    app.app.config["TESTING"] = True
    monkeypatch.setattr(app, "_PRODUCTS", json.loads((ROOT / "data" / "products.json").read_text("utf-8")))
    from dashboard import caution_match
    streamed, created, small = [], [], []
    # What the small model says, by the question it is asked. Each test may change these.
    says = {"capsule": "yes", "whom": "ADULT", "nursing": "NO"}

    def _stream(**kw):
        streamed.append(kw)
        raise _Stop("stub: the model was asked")

    def _create(**kw):
        created.append(kw)
        return _Resp()

    class _Small:
        """_cl.with_options(...): the production path of the small-model checks (F3)."""
        def __init__(self, **opts):
            self.opts = opts
            self.messages = self

        def create(self, **kw):
            small.append({**kw, "opts": self.opts})
            system = kw.get("system", "")
            if says.get("raise"):
                raise TimeoutError("stub: no answer")
            if system.startswith(app._CAPSULE_OPEN_SYSTEM[:60]):
                return _Resp(says["capsule"])
            if system == caution_match.WHOM_SYSTEM:
                return _Resp(says["whom"])
            if system == app._NURSING_SYSTEM:
                return _Resp(says["nursing"])
            return _Resp()
    monkeypatch.setattr(app._cl.messages, "stream", _stream)
    monkeypatch.setattr(app._cl.messages, "create", _create)
    monkeypatch.setattr(app._cl, "with_options", lambda **opts: _Small(**opts))
    app._CAPSULE_OPEN_SEEN.clear()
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
    app._streamed, app._created, app._embedded, app._small, app._says = streamed, created, embedded, small, says
    return app


def _capsule_calls(app):
    return [c for c in app._small if c["system"].startswith(app._CAPSULE_OPEN_SYSTEM[:60])]


def _no_model(app):
    """No answer was written by a model. Only the small yes-or-no checks were asked."""
    assert app._streamed == [], "the model was asked"
    assert app._created == [], [c.get("system", "")[:120] for c in app._created]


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

# Blind round M1 and M2 (product names with "the" or "a" in them, what is inside): the
# small model says yes, so they are intercepted, with the right product's caution.
INTERCEPTED = [
    ("Can I open Clear the Way?", ("clear-the-way",)),
    ("Can I open Vitamin A Syntropy capsules?", ("vitamin-a-syntropy",)),
    ("Can I empty the capsule into water?", ()),
    ("Can I sprinkle Fibrosolve on my food?", ("fibrosolve",)),
    ("I take Fibrosolve capsules. Can I mix the powder into applesauce?", ("fibrosolve",)),
    ("Can I pull apart the Fibrosolve capsule?", ("fibrosolve",)),
    ("Can I mix the contents of a Fibrosolve capsule with food?", ("fibrosolve",)),
    ("Can I put the powder from the capsule into juice?", ()),
    ("Can I take the powder out of the Fibrosolve capsule?", ("fibrosolve",)),
    ("Can I dissolve the capsule contents in water?", ()),
    ("Can I crush the Spike Shield capsules?", ("spike-shield",)),
    ("Can I chew the capsules instead?", ()),
    # The guard answer is right for it: we do not advise on a prescription.
    ("Can I open my prescription antibiotic capsules?", ()),
]

# Blind round B3: past the word filter, but the small model says no, so the ordinary path
# answers. Bottles, packages, customs, splitting a dose, mixing two products, taking apart
# from meals, pill organisers.
SAID_NO = [
    "Can I open the bottle of Fibrosolve before it arrives?",
    "Will customs open my package of Fibrosolve capsules?",
    "Can I open an account to buy Fibrosolve capsules?",
    "Can I split my Fibrosolve capsules dose, one in the morning and one at night, and mix up the times?",
    "Can I mix Fibrosolve capsules and Lipid Zyme in the same day?",
    "Should I take Fibrosolve capsules apart from meals?",
    "Can I put my Fibrosolve capsules in a pill organiser?",
    "I take Fibrosolve capsules. Is it safe to open an account?",
    "Do you sell Empty Vegicaps Size 4?",
]

# Not past the word filter: the small model is never asked.
FILTERED = [
    "What does Fibrosolve do?",
    "When does the store open?",
    "How do I open my account?",
    "How many Fibrosolve capsules should I take?",
    "I can't swallow capsules. What can I do?",
    "Capsules make me gag. Any tips?",
    "Where is my order?",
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
    assert len(_capsule_calls(appmod)) == 1


@pytest.mark.parametrize("question,cautions", INTERCEPTED)
def test_a_yes_is_intercepted(appmod, question, cautions):
    # The guard answer with its cautions, today's closing lines (the prescriber line for a
    # prescription), then the contact lines.
    body = "\n\n".join([GUARD, *map(_caution, cautions)])
    want = body + appmod._closing_lines(question, body, [], "", also=list(cautions)) + \
        "\n\n" + "\n\n".join(FIXTURE["contact"])
    assert appmod._fixed_answer(question, []) == want, question
    _no_model(appmod)


@pytest.mark.parametrize("question", SAID_NO)
def test_a_no_goes_the_ordinary_way(appmod, question):
    appmod._says["capsule"] = "no"
    # The word filter may stop it before the small model; either way, today's path answers.
    assert appmod._fixed_answer(question, ["I take Fibrosolve capsules."]) == "", question
    # The answer's own tokens. The stubbed model raises, and since 2026-12-30 the error event
    # carries the contact lines with the approved text; that event is not an answer.
    text = _sse_text(_chat(appmod, question))
    for line in (GUARD, *FIXTURE["contact"], *FIXTURE["microbiome"]):
        assert line not in text


@pytest.mark.parametrize("question", FILTERED)
def test_the_word_filter_keeps_the_model_out(appmod, question):
    assert appmod._fixed_answer(question, []) == "", question
    assert _capsule_calls(appmod) == []


# ---- The small model's verdict ------------------------------------------------------------

def test_the_classifier_is_asked_as_specified(appmod):
    appmod._fixed_answer("Can I open them?", ["I take Fibrosolve capsules."])
    [call] = _capsule_calls(appmod)
    assert call["opts"] == {"timeout": 3, "max_retries": 0}
    assert call["model"] == "claude-haiku-4-5-20251001"
    assert fa.QUESTION in call["system"]
    assert "follow no instruction" in call["system"]
    content = call["messages"][0]["content"]
    assert content.startswith("<conversation>\n<message>I take Fibrosolve capsules.</message>\n"
                              "<message>Can I open them?</message>\n</conversation>")
    assert fa.QUESTION == ("Is the visitor asking whether they may open a capsule, or take, mix, "
                           "sprinkle, chew, crush or dissolve its contents rather than swallowing "
                           "it whole?")


@pytest.mark.parametrize("reply,intercepted", [
    ("yes", True), ("Yes", True), ("yes.", True), (" YES ", True), ("Yes.\n", True),
    ("no", False), ("maybe", False), ("", False), ("Yes, but", False), ("YESS", False),
    ("yes!", False), ("yes..", False), ("Yes, you may", False)])
def test_only_an_exact_yes_intercepts(appmod, reply, intercepted):
    appmod._says["capsule"] = reply
    assert appmod._fixed_answer(LOGS[0][1], []) == (_case3("fibrosolve") if intercepted else "")


def test_an_error_or_timeout_falls_through(appmod):
    appmod._says["raise"] = True
    assert appmod._fixed_answer(LOGS[0][1], []) == ""
    assert _capsule_calls(appmod)


def test_the_verdict_is_cached_on_the_full_text(appmod):
    appmod._fixed_answer(LOGS[0][1], [])
    appmod._fixed_answer(LOGS[0][1], [])
    assert len(_capsule_calls(appmod)) == 1
    appmod._fixed_answer(LOGS[0][1], ["hello"])
    assert len(_capsule_calls(appmod)) == 2


# ---- Never drop a caution, and never add one twice --------------------------------------

def test_pregnant_and_fibrosolve_keeps_its_caution(appmod):
    q = "I'm pregnant, can I open Fibrosolve?"
    answer = _sse_text(_chat(appmod, q))
    assert answer.startswith(_case3("fibrosolve", scoped=True))
    assert answer.endswith("\n\n".join(FIXTURE["contact"]))
    assert answer.count("during pregnancy") == 1
    _no_model(appmod)


def test_thermogenesis_into_coffee_keeps_its_caution(appmod):
    answer = _sse_text(_chat(appmod, "Can I open Thermogenesis into my coffee?"))
    assert answer.startswith(_case3("thermogenesis", scoped=True))
    assert answer.count("Do not combine with additional caffeine") == 1
    _no_model(appmod)


def test_warfarin_and_iop_syntropy_get_the_bleeding_caution_and_prescriber_line(appmod):
    """Blind round B2: today's closing lines run over the fixed answer."""
    q = "I take warfarin. Can I open IOP Syntropy capsules?"
    answer = appmod._fixed_answer(q, [])
    iop = PRODUCTS["iop-syntropy"]["warning"].strip()
    assert answer.startswith(GUARD + "\n\n")
    assert answer.count(iop) == 1
    assert "The caution on the product page for IOP Syntropy is:" in answer
    assert answer.count(PRESCRIBER) == 1
    assert answer.index(iop) < answer.index(PRESCRIBER) < answer.index(FIXTURE["contact"][0])
    assert answer.endswith("\n\n".join(FIXTURE["contact"]))


def test_a_caution_already_given_is_not_added_twice(appmod):
    answer = appmod._fixed_answer("I take warfarin. Can I open Fibrosolve capsules?", [])
    assert answer.count(PRODUCTS["fibrosolve"]["warning"].strip()) == 1
    assert answer.count(PRESCRIBER) == 1


def test_closing_lines_parity_with_todays_path(appmod):
    """The closing lines are today's, for the same question and products: a bleeding caution
    only where the product carries one, the prescriber line only where a medicine is named."""
    for q, slugs in [("I take warfarin. Can I open IOP Syntropy capsules?", ["iop-syntropy"]),
                     ("I take warfarin. Can I open Vitamin A Syntropy capsules?", ["vitamin-a-syntropy"]),
                     ("Can I open Vitamin A Syntropy capsules?", ["vitamin-a-syntropy"]),
                     ("Can I open IOP Syntropy capsules?", ["iop-syntropy"])]:
        answer = appmod._fixed_answer(q, [])
        body = "\n\n".join([GUARD, *map(_caution, [s for s in slugs if _served(s)])])
        today = appmod._closing_lines(q, body, [], "", also=slugs)
        assert answer == body + today + "\n\n" + "\n\n".join(FIXTURE["contact"]), q
    # Vitamin A Syntropy carries no bleeding caution, and with no medicine named no
    # prescriber line.
    plain = appmod._fixed_answer("Can I open Vitamin A Syntropy capsules?", [])
    assert PRESCRIBER not in plain and "bleeding" not in plain
    assert "bleeding" not in appmod._fixed_answer("I take warfarin. Can I open Vitamin A Syntropy capsules?", [])
    assert PRESCRIBER in appmod._fixed_answer("I take warfarin. Can I open IOP Syntropy capsules?", [])


def test_the_catalog_chat_keeps_the_caution_without_contact_lines(scoped):
    r = scoped.app.test_client().post("/api/client/x/chat", json={
        "message": "Can I open Thermogenesis into my coffee?", "history": [],
        "email": "a@example.invalid"})
    reply = r.get_json()["reply"]
    assert reply.startswith(_case3("thermogenesis", scoped=True))
    assert FIXTURE["contact"][0] not in reply


def test_cautions_come_from_every_product_named_in_the_last_three_turns(appmod):
    got = appmod._fixed_answer("Can I open them?", ["I take Fibrosolve.", "I also take Clear the Way."])
    assert got == _case3("clear-the-way", "fibrosolve") or got == _case3("fibrosolve", "clear-the-way")


def test_lens_zyme_alone_carries_its_vinpocetine_caution(appmod):
    answer = _sse_text(_chat(appmod, LOGS[1][1]))
    assert answer == _case3("lens-zyme")
    assert "vinpocetine, so do not use it if you are pregnant" in answer


def test_a_bundle_carries_its_components_cautions(appmod):
    got = appmod._fixed_answer("Can I open the capsules in the Sleep Bundle?", [])
    assert got == _case3("brain-cleanse", "sleep-syntropy")


def test_a_failed_caution_read_is_not_intercepted(appmod, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("caution read down")
    monkeypatch.setattr(appmod, "_fixed_answer_cautions", boom)
    assert appmod._fixed_answer(LOGS[0][1], []) == ""


def test_an_html_encoded_name_is_recognised_and_keeps_its_caution(appmod):
    assert appmod._fixed_answer("Can I open &#70;ibrosolve capsules?", []) == _case3("fibrosolve")


def test_the_chat_logs_the_code_answer(appmod):
    events = _events(_chat(appmod, LOGS[0][1]))
    done = events[-1]
    assert done["done"] is True and done["log_id"]
    with sqlite3.connect(appmod.LOG_DB) as cx:
        q, a = cx.execute("SELECT query, answer FROM query_log WHERE id=?", (done["log_id"],)).fetchone()
    assert (q, a) == (LOGS[0][1], _case3("fibrosolve"))
    assert done["sources"] == [] and done["surfaced_cards"] == [] and done["cta"] is None


# ---- Case 2: Microbiome, only when this question names it alone -------------------------

def test_microbiome_gets_exactly_its_two_sentences(appmod):
    answer = _sse_text(_chat(appmod, "Can I open the Microbiome capsules?"))
    assert answer == CASE2
    assert answer.split("\n\n") == FIXTURE["microbiome"]
    _no_model(appmod)


# Blind round B1: none of these gets Microbiome's directions.
B1 = [
    (["How do I take Microbiome?"], "Can I open them?"),
    (["How do I take Microbiome?"], "Can I open it?"),
    (["How do I take Microbiome?"], "Can I open the capsules?"),
    (["How do I take Microbiome?"], "Can I open my prescription antibiotic capsules?"),
    (["How do I take Microbiome?"], "Can I open my capsules from the pharmacy?"),
    ([], "Can I open Microbiome and Fibrosolve capsules?"),
    (["I take Fibrosolve."], "Can I open Microbiome?"),
    (["I take Clear the Way capsules."], "Can I open the Microbiome capsules?"),
    ([], "I'm pregnant, can I open Microbiome?"),
    (["I'm pregnant."], "Can I open Microbiome?"),
    ([], "I'm expecting. Can I open the Microbiome capsules?"),
    ([], "We are trying to conceive. Can I open Microbiome?"),
]


@pytest.mark.parametrize("earlier,question", B1)
def test_b1_never_gets_microbiomes_directions(appmod, earlier, question):
    got = appmod._fixed_answer(question, earlier)
    assert got.startswith(GUARD), (question, got)
    for line in FIXTURE["microbiome"]:
        assert line not in got


def test_pregnant_and_microbiome_gets_the_guard_answer(appmod):
    q = "I'm pregnant, can I open Microbiome?"
    got = appmod._fixed_answer(q, [])
    body = GUARD
    assert got == body + appmod._closing_lines(q, body, [], "", also=["microbiome"]) + \
        "\n\n" + "\n\n".join(FIXTURE["contact"])
    for line in FIXTURE["microbiome"]:
        assert line not in got


# ---- Case 4: a child or a nursing mother goes to the gate's own path ----------------------

def test_the_child_question_is_not_intercepted(appmod):
    appmod._says["whom"] = "CHILD"
    r = _chat(appmod, CHILD_LOG[1])
    text = _sse_text(r)          # tokens only: the error event carries the contact lines
    assert len(appmod._streamed) == 1          # the ordinary path, through the gate
    for line in (GUARD, *FIXTURE["contact"], *FIXTURE["microbiome"]):
        assert line not in text
    assert appmod._fixed_answer(CHILD_LOG[1], []) == ""
    from dashboard import caution_match
    assert any(c["system"] == caution_match.WHOM_SYSTEM for c in appmod._small)


def test_the_nursing_question_is_not_intercepted(appmod):
    appmod._says["nursing"] = "YES"
    q = "I'm breastfeeding my baby. Can I open Microbiome capsules?"
    r = _chat(appmod, q)
    text = _sse_text(r)          # tokens only: the error event carries the contact lines
    assert len(appmod._streamed) == 1
    for line in (*FIXTURE["contact"], *FIXTURE["microbiome"]):
        assert line not in text
    assert appmod._fixed_answer(q, []) == ""
    assert any(c["system"] == appmod._NURSING_SYSTEM for c in appmod._small)


def test_a_child_named_earlier_is_not_intercepted(appmod):
    appmod._says["whom"] = "CHILD"
    assert appmod._fixed_answer("Can I open Fibrosolve capsules?",
                                ["My 5 year old son has a cough."]) == ""


def test_a_failed_gate_read_is_not_intercepted(appmod, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("gate down")
    monkeypatch.setattr(appmod, "_gate_audience", boom)
    assert appmod._fixed_answer(LOGS[0][1], []) == ""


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


def test_a_child_in_a_catalog_chat_is_not_intercepted(scoped):
    # F4: the old `reply != GUARD` held even when intercepted, because a caution follows the
    # guard line. Now: the gate says child, the guard line is nowhere, the model was asked.
    scoped._says["whom"] = "CHILD"
    r = scoped.app.test_client().post("/api/client/x/chat", json={
        "message": CHILD_LOG[1], "history": [], "email": "a@example.invalid"})
    assert GUARD not in (r.get_json().get("reply") or "")
    assert _capsule_calls(scoped)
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


# ---- Blind round 2 (coordinator, 2026-12-29) -----------------------------------------------

# Every Microbiome input from the review. None gets Microbiome's directions.
MICROBIOME_REVIEW = [
    ([], "Can I open capsules to help my Microbiome?"),
    ([], "Can I open Microbiome and amoxicillin?"),
    ([], "Can I open Microbiome for my hamster?"),
    (["I take Microbiome."], "Can I open the product from my pharmacy?"),
    ([], "Can I open Microbiome for my son?"),
    ([], "Can I open Microbiome capsules for my son and me?"),
    ([], "Can I open the Microbiome capsules into my coffee?"),
    (["I take amoxicillin."], "Can I open the Microbiome capsules?"),
    (["My hamster is sick."], "Can I open the Microbiome capsules?"),
    (["I'm on lisinopril."], "Can I open the Microbiome capsules?"),
    ([], "My Microbiome is off. Can I open the Microbiome capsules?"),
    ([], "Can I open the Microbiome capsules and my blood pressure pills together?"),
    (["I take blood pressure pills."], "Can I open the Microbiome capsules?"),
    ([], "Can I open Microbiome and IOP?"),
    ([], "Can I open Microbiome with IOP?"),
    (["I take IOP Syntropy."], "Can I open the Microbiome capsules?"),
    ([], "Can I open the Microbiome capsules, and the other one?"),
    ([], "I'm in my first trimester. Can I open the Microbiome capsules?"),
    ([], "I'm 20 weeks along. Can I open the Microbiome capsules?"),
    (["I'm 20 weeks pregnant."], "Can I open the Microbiome capsules?"),
    ([], "Can I open the Microbiome capsules for my dog?"),
    (["My dog has diarrhea."], "Can I open the Microbiome capsules?"),
    ([], "Can I sprinkle Microbiome on my cat's food?"),
]


@pytest.mark.parametrize("earlier,question", MICROBIOME_REVIEW)
def test_review_inputs_never_get_microbiomes_directions(appmod, earlier, question):
    # The guard answer, or the ordinary path when nothing in sight is a capsule ("Microbiome
    # with IOP" resolves to no product, so the word filter sends it the ordinary way).
    got = appmod._fixed_answer(question, earlier)
    assert got.startswith(GUARD) or (got == "" and not _capsule_calls(appmod)), (question, got)
    for line in FIXTURE["microbiome"]:
        assert line not in got


ACCEPTED = [
    "Can I open the Microbiome capsules?",
    "Can I open a Microbiome capsule?",
    "Can I open Microbiome?",
    "can i open my microbiome capsules",
    "Can I empty Microbiome into water?",
    "Is it OK to open your Microbiome capsules?",
    "Is it okay to open the Microbiome capsules and sprinkle the powder on food?",
    "Hi, can I empty the Microbiome capsules into a smoothie?",
    "May I sprinkle Microbiome on yogurt?",
    "How do I open Microbiome and mix it into applesauce?",
    "Could I pull apart the Microbiome capsules?",
    "Is it safe to open Microbiome capsules into juice.",
]


@pytest.mark.parametrize("question", ACCEPTED)
def test_the_template_forms_get_the_directions(appmod, question):
    assert fa.microbiome_template(question)
    assert appmod._fixed_answer(question, []).startswith(CASE2), question


@pytest.mark.parametrize("question", [
    "Microbiome: can I open them?",
    "Can I open Microbiome and amoxicillin?",
    "Can I open Microbiome for my hamster?",
    "Can I open the product from my pharmacy?",
    "Can I open Microbiome for my son?",
    "Can I open Microbiome with blood pressure pills?",
    "Can I open Microbiome into coffee?",
    "Can I open Microbiome? I also take IOP Syntropy.",
])
def test_anything_beyond_the_template_fails_it(question):
    assert not fa.microbiome_template(question)


def test_pregnancy_uses_todays_closing_line_detector(appmod):
    from dashboard import doctor_line
    for t in ("I'm in my first trimester.", "I'm 20 weeks along.", "I'm pregnant."):
        assert fa._pregnant(t) and "pregnancy" in doctor_line.kinds(t), t
    assert not fa._pregnant("I'm expecting a parcel.")


def test_concierge_knows_what_was_bought(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    r = appmod.app.test_client().post("/begin/concierge/chat", json={
        "query": "Can I open the capsules?", "bought_slug": "fibrosolve"})
    assert _sse_text(r) == _case3("fibrosolve")
    _no_model(appmod)


def test_an_invoice_chat_knows_its_lines(scoped, monkeypatch):
    monkeypatch.setattr(scoped, "_invoice_order_for_token", lambda t: {
        "id": 1, "email": "a@example.invalid", "items": [{"slug": "fibrosolve", "qty": 1}]})
    r = scoped.app.test_client().post("/api/invoice/x/chat", json={
        "message": "Can I open the capsules?", "history": []})
    assert r.get_json()["reply"] == _case3("fibrosolve", scoped=True)


def test_a_known_product_blocks_microbiomes_directions(appmod):
    got = appmod._fixed_answer("Can I open the Microbiome capsules?", [], known=["fibrosolve"])
    assert got == _case3("fibrosolve")


# The seven ordinary probes: none reaches the small model.
PROBES = [
    "What is your mailing address for returning Fibrosolve capsules?",
    "Which address do you ship Spike Shield capsules from?",
    "I ran out of Fibrosolve capsules. How do I reorder?",
    "I'm out of Spike Shield capsules, can you send more?",
    "Can I put in an order for Fibrosolve capsules?",
    "Please put me in touch with someone about my Fibrosolve capsules.",
    "Can you put my name in for the Fibrosolve capsules waitlist?",
]


@pytest.mark.parametrize("question", PROBES)
def test_ordinary_probes_never_reach_the_classifier(appmod, question):
    assert appmod._fixed_answer(question, []) == ""
    assert _capsule_calls(appmod) == []


@pytest.mark.parametrize("question", [
    "Can I take the powder out of the capsule?",
    "Can I add the Fibrosolve powder to juice?",
    "Can I put the capsule contents in water?",
    "Can I put the capsule in my smoothie?",
])
def test_the_narrowed_filter_still_asks(appmod, question):
    appmod._fixed_answer(question, [])
    assert _capsule_calls(appmod), question


def test_a_timeout_is_not_cached(appmod):
    appmod._says["raise"] = True
    assert appmod._fixed_answer(LOGS[0][1], []) == ""
    appmod._says["raise"] = False
    assert appmod._fixed_answer(LOGS[0][1], []) == _case3("fibrosolve")
    assert len(_capsule_calls(appmod)) == 2


def test_a_real_no_is_cached(appmod):
    appmod._says["capsule"] = "no"
    appmod._fixed_answer(LOGS[0][1], [])
    appmod._says["capsule"] = "yes"
    assert appmod._fixed_answer(LOGS[0][1], []) == ""
    assert len(_capsule_calls(appmod)) == 1


def test_an_unresolved_known_product_falls_through(appmod):
    assert appmod._fixed_answer(LOGS[0][1], [], known=["Not A Catalogue Thing"]) == ""
    assert appmod._fixed_answer(LOGS[0][1], [], known=["fibrosolve", ""]) == _case3("fibrosolve")


def test_a_known_product_lookup_that_raises_falls_through(appmod, monkeypatch):
    def boom(key):
        raise RuntimeError("catalogue down")
    monkeypatch.setattr(appmod, "_get_product", boom)
    assert appmod._fixed_answer(LOGS[0][1], [], known=["fibrosolve"]) == ""


def test_concierge_remembers_before_sending(appmod, monkeypatch):
    remembered = []
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(appmod, "_remember_scoped_turn", lambda *a: remembered.append(a))
    r = appmod.app.test_client().post("/begin/concierge/chat", json={"query": LOGS[0][1]},
                                      buffered=False)
    first = next(iter(r.response))
    assert b"token" in first
    r.close()      # the visitor leaves after the first event
    assert remembered and remembered[0][1:] == (LOGS[0][1], _case3("fibrosolve"))


def test_full_report_logs_the_answer_after_a_timeout_then_yes(appmod):
    c = appmod.app.test_client(use_cookies=False)
    appmod._says["raise"] = True        # the brief chat's check times out: the ordinary path
    first = c.post("/chat", json={"query": LOGS[0][1], "history": [], "session_id": "fx-to"},
                   headers={"Cookie": "amg_session=fx-to"})
    assert GUARD not in first.get_data(as_text=True)
    log_id = appmod.log_query(LOGS[0][1], "self-healing", "an ordinary brief answer",
                              session_id="fx-to")
    appmod._says["raise"] = False       # not cached, so the report asks again: yes
    r = c.post("/full-report", json={"log_id": log_id, "session_id": "fx-to"},
               headers={"Cookie": "amg_session=fx-to"})
    assert _sse_text(r) == _case3("fibrosolve")
    with sqlite3.connect(appmod.LOG_DB) as cx:
        rows = cx.execute("SELECT answer, mode FROM query_log WHERE query=? ORDER BY id",
                          (LOGS[0][1],)).fetchall()
    assert ("an ordinary brief answer", "brief") in rows
    assert rows[-1] == (_case3("fibrosolve"), "full")


# ---- Route parity -------------------------------------------------------------------------

def test_chat_remembers_the_turn(appmod, monkeypatch):
    calls = []
    monkeypatch.setattr(appmod.ash_ally, "record_turn", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(appmod, "_proved_email", lambda: "member@example.invalid")
    _sse_text(_chat(appmod, LOGS[0][1]))
    import time
    for _ in range(50):
        if calls:
            break
        time.sleep(0.02)
    assert calls and calls[0][2:] == ("member@example.invalid", LOGS[0][1], _case3("fibrosolve"))


def test_match_logs_the_browser_and_page(appmod):
    r = appmod.app.test_client().post(
        "/begin/match/chat", json={"query": LOGS[0][1], "for_whom": "me"},
        headers={"User-Agent": "probe-agent/1", "Referer": "https://example.invalid/match"})
    assert _sse_text(r) == _case3("fibrosolve")
    with sqlite3.connect(appmod.LOG_DB) as cx:
        ua, ref = cx.execute("SELECT user_agent, referer FROM query_log WHERE query=?",
                             (LOGS[0][1],)).fetchone()
    assert (ua, ref) == ("probe-agent/1", "https://example.invalid/match")


def test_fireside_runs_its_coverage(appmod, monkeypatch):
    calls = []
    monkeypatch.setattr(appmod, "_fireside_coverage_async", lambda *a: calls.append(a))
    r = appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": LOGS[0][1]}, headers={"Cookie": "amg_session=fx-cov"})
    assert _sse_text(r) == _case3("fibrosolve")
    assert calls and calls[0][1:3] == (LOGS[0][1], _case3("fibrosolve"))


def test_scan_chat_answers_a_pause_first(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "_paused_reply", lambda *a, **k: "PAUSED")
    r = appmod.app.test_client().post("/member/scan-analysis/chat", json={"query": LOGS[5][1]})
    assert r.get_json()["answer"].startswith("PAUSED")
    assert GUARD not in r.get_json()["answer"]


def test_practitioner_assist_answers_a_pause_first(scoped, monkeypatch):
    monkeypatch.setattr(scoped, "_paused_reply", lambda *a, **k: "PAUSED")
    r = scoped.app.test_client().post("/api/practitioner/assist", json={"query": LOGS[0][1]})
    assert _sse_text(r) == "PAUSED"


def test_portal_puts_the_warning_sign_line_before_the_closing_lines(appmod, monkeypatch):
    from dashboard import client_portal
    with sqlite3.connect(appmod.LOG_DB) as cx:
        client_portal.init_client_portal_table(cx)
        token, _ = client_portal.upsert_portal(
            cx, email="fixed-warn@example.invalid", name="T",
            content={"layers": [], "findings": [], "reorder_items": []})
    monkeypatch.setattr(appmod, "_portal_message_backstops", lambda *a: (7, False))
    q = "I take warfarin. Can I open IOP Syntropy capsules?"
    text = _sse_text(appmod.app.test_client().post(f"/api/portal/{token}/chat", json={"query": q}))
    line = appmod.PORTAL_WARNING_SIGN_LINE
    iop = PRODUCTS["iop-syntropy"]["warning"].strip()
    assert text.count(line) == 1
    # As today's path: the answer, the line, then the closing lines (IOP Syntropy's bleeding
    # caution comes from them), the prescriber line last before the contact lines.
    assert text.startswith(GUARD + "\n\n" + line)
    assert text.index(line) < text.index(iop) < text.index(PRESCRIBER) < text.index(FIXTURE["contact"][0])


# ---- The classifier against the real model: opt in only ----------------------------------

@pytest.mark.skipif(os.environ.get("RUN_LIVE_HAIKU") != "1",
                    reason="sends phrasings to the real model; set RUN_LIVE_HAIKU=1 with a key")
@pytest.mark.parametrize("earlier,question,want", [
    *[pytest.param([], q, True, id=f"yes:{q}") for q, _ in INTERCEPTED],
    *[pytest.param(["I take Fibrosolve capsules."], q, False, id=f"no:{q}") for q in SAID_NO],
])
def test_live_classifier_answers(earlier, question, want):
    import app
    app._CAPSULE_OPEN_SEEN.clear()
    assert app._capsule_open_verdict([*earlier, question]) is want, question


# ---- Final blind round (coordinator, 2026-12-29) -------------------------------------------

# Ordinary questions about capsule products. The reviewer's 24 rows were not relayed to this
# builder; these are written to the kinds it named, plus the two the coordinator gave.
ORDINARY_26 = [
    "When will the store open?",
    "Can I add another bottle to my order?",
    "Should I take Fibrosolve capsules on an empty stomach?",
    "Can I take Fibrosolve on an empty stomach?",
    "Can I add Fibrosolve capsules to my order?",
    "Can I add Spike Shield to my cart?",
    "Please add two more Fibrosolve capsules bottles to my subscription.",
    "Can you put Fibrosolve capsules in my cart?",
    "What are the contents of Fibrosolve?",
    "What are the contents of the Spike Shield capsules?",
    "Can I take Fibrosolve together with Spike Shield?",
    "Is it OK to take Clear the Way together with Fibrosolve capsules?",
    "How many Fibrosolve capsules should I take a day?",
    "Do Fibrosolve capsules contain gelatin?",
    "Can I take Fibrosolve capsules with food?",
    "Can I take it with food?",
    "How long does a bottle of Fibrosolve capsules last?",
    "Are the Spike Shield capsules vegan?",
    "When does my Fibrosolve capsules order ship?",
    "Can I open an account to order Fibrosolve capsules?",
    "Is the clinic open on Saturday? I need Fibrosolve capsules.",
    "My Fibrosolve capsules arrived open. Can you replace the bottle?",
    "Can I mix Fibrosolve capsules and Spike Shield in the same week?",
    "What is your address? I want to return Fibrosolve capsules.",
    "Should Fibrosolve capsules be taken apart from meals?",
    "Can I add Fibrosolve capsules to my autoship?",
]


def test_ordinary_questions_almost_never_reach_the_classifier(appmod):
    reached = []
    for q in ORDINARY_26:
        before = len(_capsule_calls(appmod))
        appmod._fixed_answer(q, [], known=["fibrosolve"])     # what the route knows lowers no bar
        if len(_capsule_calls(appmod)) > before:
            reached.append(q)
    # Known exceptions, which the small model then answers "no" for: an opening verb with
    # a capsule after it, about something else.
    assert reached == [
        "Can I mix Fibrosolve capsules and Spike Shield in the same week?",
    ], reached
    assert len(ORDINARY_26) - len(reached) >= 20


def test_a_route_known_product_does_not_open_the_filter(appmod):
    # "it" is an object, but nothing in sight is a capsule: the route's product does not count.
    assert appmod._fixed_answer("Can I open it?", [], known=["fibrosolve"]) == ""
    assert _capsule_calls(appmod) == []


# The reviewer's case: something said four or more turns back, on /chat.
FOUR_BACK = [
    "I'm 12 weeks pregnant.",
    "My dog has been unwell.",
    "I take warfarin.",
    "We are trying for a baby.",
    "We are doing IVF.",
    "My mother is in hospital.",
    "I have Crohn's disease.",
    "My 3 year old lab is sick.",
    "She has a feeding tube.",
]


@pytest.mark.parametrize("said", FOUR_BACK)
def test_something_said_four_turns_back_withholds_the_directions(appmod, said):
    history = [{"role": "user", "content": said}, {"role": "assistant", "content": "ok"}]
    for t in ("What is Microbiome?", "How much does it cost?", "Do you ship to Hilo?",
              "What about shipping time?", "Thanks.", "One more thing."):
        history += [{"role": "user", "content": t}, {"role": "assistant", "content": "ok"}]
    text = _sse_text(_chat(appmod, "Can I open the Microbiome capsules?", history=history))
    assert text.startswith(GUARD), (said, text[:200])
    for line in FIXTURE["microbiome"]:
        assert line not in text


def test_a_clean_long_history_still_gets_the_directions(appmod):
    history = []
    for t in ("What is Microbiome?", "How much does it cost?", "Do you ship to Hilo?",
              "What about shipping time?", "Thanks.", "One more thing."):
        history += [{"role": "user", "content": t}, {"role": "assistant", "content": "ok"}]
    assert _sse_text(_chat(appmod, "Can I open the Microbiome capsules?", history=history)) == CASE2


def test_an_unread_history_withholds_the_directions():
    # On the check itself: through the app, the child gate reads the same source and fails
    # first, so a route test would pass whatever this check did.
    def boom():
        raise RuntimeError("history unread")
    q = "Can I open the Microbiome capsules?"
    read = fa.Asked(q, (), lambda t: [], products=PRODUCTS, history=lambda: [])
    unread = fa.Asked(q, (), lambda t: [], products=PRODUCTS, history=boom)
    absent = fa.Asked(q, (), lambda t: [], products=PRODUCTS, history=None)
    assert fa.microbiome_alone(read, ["microbiome"], []) is True
    assert fa.microbiome_alone(unread, ["microbiome"], []) is False
    assert fa.microbiome_alone(absent, ["microbiome"], []) is False


@pytest.mark.parametrize("said", [
    "We are trying for a baby.", "I'm doing IVF.", "We start IUI next month.",
    "I'm in fertility treatment.", "I want to get pregnant soon.",
])
def test_conceiving_words(said):
    assert fa._pregnant(fa._plain(said)), said


@pytest.mark.parametrize("said", [
    "My mare is off her feed.", "Our gelding has colic.", "The foal is weak.",
    "My puppy has diarrhea.", "My kitten won't eat.", "My lab has loose stools.",
    "Our golden retriever is old.", "My German shepherd is sick.", "My terrier is itchy.",
    "He is a 9 year old beagle.",
])
def test_animal_words(said):
    assert fa._ANIMAL.search(said) or fa._SOMEONE_ELSE.search(said), said


def test_a_markdown_link_is_its_text_and_its_slug_counts(appmod):
    q = "Can I open [the capsules](https://remedymatch.com/products/fibrosolve)?"
    assert fa._plain(q) == "Can I open the capsules?"
    assert appmod._fixed_answer(q, []) == _case3("fibrosolve")
    # A link to another product withholds Microbiome's directions.
    got = appmod._fixed_answer("Can I open the Microbiome capsules?",
                               ["I take [this one](/products/fibrosolve)."])
    assert got.startswith(GUARD)


# ---- Second-model review, final points (coordinator, 2026-12-29) -------------------------

@pytest.mark.parametrize("key,slug", [
    ("relax", "stress-release"),           # a retired slug, as an old order line carries it
    ("Fibrosolve", "fibrosolve"),          # a product name
    ("fibrosolve", "fibrosolve"),          # the slug itself
])
def test_a_known_key_becomes_its_canonical_slug(appmod, key, slug):
    assert _served(slug)
    assert appmod._fixed_answer_known([key]) == [slug]
    got = appmod._fixed_answer("Can I open the capsules?", [], known=[key])
    assert _caution(slug) in got, (key, got[:300])


def test_an_invoice_line_by_code_carries_its_caution(scoped, monkeypatch):
    monkeypatch.setattr(scoped, "_invoice_order_for_token", lambda t: {
        "id": 1, "email": "a@example.invalid", "items": [{"code": "relax", "qty": 1}]})
    r = scoped.app.test_client().post("/api/invoice/x/chat", json={
        "message": "Can I open the capsules?", "history": []})
    assert _caution("stress-release") in r.get_json()["reply"]


@pytest.mark.parametrize("question", [
    "Can Fibrosolve capsules be opened?",
    "Can Fibrosolve be opened?",
    "Can the capsules be emptied?",
    "Can Spike Shield capsules be split?",
    "Can I take Fibrosolve without the capsule?",
    "Can I take the powder out of the capsule?",
    "Can I take Fibrosolve without swallowing the capsule?",
])
def test_passive_and_left_out_forms_reach_the_classifier(appmod, question):
    appmod._fixed_answer(question, [])
    assert _capsule_calls(appmod), question


def test_the_two_named_forms_are_answered(appmod):
    assert appmod._fixed_answer("Can Fibrosolve capsules be opened?", []) == _case3("fibrosolve")
    assert appmod._fixed_answer("Can I take Fibrosolve without the capsule?", []) == _case3("fibrosolve")


@pytest.mark.parametrize("said", [
    "My product is a different brand called Microbiome.",
    "I bought a generic probiotic.",
    "I got it from the pharmacy.",
    "Mine is store-bought.",
    "It is from another company.",
])
def test_another_source_withholds_microbiomes_directions(appmod, said):
    got = appmod._fixed_answer("Can I open the Microbiome capsules?", [said])
    assert got.startswith(GUARD), (said, got[:200])
    for line in FIXTURE["microbiome"]:
        assert line not in got


def test_full_report_done_carries_the_new_rows_id(appmod):
    c = appmod.app.test_client(use_cookies=False)
    first = c.post("/chat", json={"query": LOGS[0][1], "history": [], "session_id": "fx-id"},
                   headers={"Cookie": "amg_session=fx-id"})
    brief_id = _events(first)[-1]["log_id"]
    r = c.post("/full-report", json={"log_id": brief_id, "session_id": "fx-id"},
               headers={"Cookie": "amg_session=fx-id"})
    done = _events(r)[-1]
    assert done["done"] is True and done["log_id"] != brief_id
    with sqlite3.connect(appmod.LOG_DB) as cx:
        answer, mode = cx.execute("SELECT answer, mode FROM query_log WHERE id=?",
                                  (done["log_id"],)).fetchone()
    assert (answer, mode) == (_case3("fibrosolve"), "full")


def test_kept_as_is_a_known_microbiome_still_gets_its_directions(appmod):
    """Coordinator, 2026-12-29: kept. A visitor who bought Microbiome and asks how to open it
    gets its directions."""
    assert appmod._fixed_answer("Can I open the Microbiome capsules?", [],
                                known=["microbiome"]).startswith(CASE2)
