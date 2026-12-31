"""Card 1830: an opted-in clinical-qa record is served as written (dashboard/verbatim_answers.py).

Live, the chemotherapy record was quoted in part, then extended with the model's own prose,
claims of effect, a link from Angiostasis to AngiogenX and an invented Sources entry (logs
4222-4226). These tests use that record's text, a fake index and a model client that fails
the test if it is called.
"""
import json
from types import SimpleNamespace

import pytest

import app
from dashboard import verbatim_answers as va

QUESTION = ("A client has refused chemotherapy and radiation for breast cancer and is fighting "
            "recurrence holistically. Is this a reasonable approach?")
BODY = ("The client is choosing the path I would choose if it were me. That choice belongs to her "
        "in consultation with her oncology team, and I support her whichever path she elects. "
        "Dr. Glen supports people pursuing a holistic, terrain-based path to self-healing. This is "
        "general wellness education and does not diagnose, treat, or replace oncology care. For "
        "general terrain support, an Accelerated Self Healing program could include Biofield "
        "Analysis to personalize the protocol, plus foundational terrain-supporting "
        "phytonutrients: B17 Syntropy, Apoptosis, Angiostasis (dose and cautions on its product "
        "page), Breast Support, and Phytolacca Oil (topical lymphatic support; for external use "
        "only). B17 Syntropy and Breast Support both contain amygdalin, so check the total amount "
        "and the cautions on each product page.")
REC_ID = "qa-record-under-test"


def _meta(**extra):
    m = {"type": "clinical-qa", "priority": "authoritative", "question": QUESTION,
         "text": f"QUESTION: {QUESTION}\n\nANSWER: {BODY}", "serve_verbatim": "true",
         "_source_ns": "clinical-qa"}
    m.update(extra)
    return {k: v for k, v in m.items() if v is not None}


class _Index:
    """Answers the opted-in list (a filtered query) and the top clinical-qa match."""

    def __init__(self, meta, score=0.93, top_id=REC_ID):
        self.meta, self.score, self.top_id = meta, score, top_id

    def query(self, vector=None, top_k=1, namespace="", include_metadata=True, filter=None):
        rec = SimpleNamespace(id=REC_ID, score=self.score, metadata=dict(self.meta))
        if filter is not None:
            ok = str(self.meta.get("serve_verbatim") or "") == "true"
            return SimpleNamespace(matches=[rec] if ok else [])
        if self.top_id != REC_ID:
            other = SimpleNamespace(id=self.top_id, score=0.95, metadata={"text": "other", "type": "clinical-qa"})
            return SimpleNamespace(matches=[other, rec])
        return SimpleNamespace(matches=[rec])


class _ModelCalled(AssertionError):
    pass


@pytest.fixture
def model(monkeypatch):
    """A model client that records every call and then fails it."""
    calls = []

    def _call(**kw):
        calls.append(kw)
        raise _ModelCalled("the model was called")

    class _Msgs:
        stream = staticmethod(_call)
        create = staticmethod(_call)

    monkeypatch.setattr(app._cl, "messages", _Msgs(), raising=False)
    return calls


@pytest.fixture
def index(monkeypatch):
    def use(meta, **kw):
        monkeypatch.setattr(app, "_idx", _Index(meta, **kw))
        app._VERBATIM_CACHE.update(at=0.0, questions={})
    use(_meta())
    yield use
    app._VERBATIM_CACHE.update(at=0.0, questions={})


@pytest.fixture
def no_tail(monkeypatch):
    monkeypatch.setattr(app, "_closing_lines", lambda *a, **k: "")


VEC = [0.0] * 1536
_IPS = iter(range(1, 250))


def _post(path, body):
    """A post from its own address, so these requests never use up the per-minute chat
    allowance of the shared test address (_velocity_guard) for other test files."""
    return app.app.test_client().post(path, json=body, buffered=True,
                                      headers={"X-Forwarded-For": f"198.51.100.{next(_IPS)}"})


# ── Served as written ─────────────────────────────────────────────────────────

def test_opted_in_record_served_byte_exact(index, no_tail, model):
    assert app._verbatim_reply(QUESTION, VEC) == BODY
    assert model == []


@pytest.mark.parametrize("asked", [
    QUESTION.upper(), "  " + QUESTION.replace("?", "") + "  ",
    QUESTION.replace("chemotherapy and radiation", "chemotherapy  and   radiation")])
def test_a_re_ask_differing_only_in_case_spacing_or_punctuation_is_served(index, no_tail, asked):
    assert app._verbatim_reply(asked, VEC) == BODY


def test_closing_lines_follow_the_body(index, monkeypatch):
    monkeypatch.setattr(app, "_closing_lines", lambda *a, **k: "\n\nCODE TAIL")
    assert app._verbatim_reply(QUESTION, VEC) == BODY + "\n\nCODE TAIL"


# ── No model call, on every route that answers ────────────────────────────────

def _stub_retrieval(monkeypatch):
    monkeypatch.setattr(app, "embed", lambda text: VEC)
    one = [SimpleNamespace(id=REC_ID, score=0.93, metadata=_meta())]
    monkeypatch.setattr(app, "query_all_namespaces", lambda vec: one)
    monkeypatch.setattr(app, "_match_query_namespaces", lambda vec: one)
    monkeypatch.setattr(app, "build_context", lambda matches: ("snippet text", []))
    monkeypatch.setattr(app, "_is_gated_question", lambda *a, **k: False)
    monkeypatch.setattr(app, "is_member", lambda *a, **k: True)


def _tokens(resp):
    out = []
    for line in resp.get_data(as_text=True).splitlines():
        if line.startswith("data: "):
            p = json.loads(line[6:])
            if "token" in p:
                out.append(p["token"])
            assert "error" not in p, p
    return "".join(out)


def test_chat_route_serves_the_body_with_no_model_call(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    resp = _post("/chat", {"query": QUESTION, "level": "executive"})
    said = _tokens(resp)
    assert said.startswith(BODY), said[:300]
    assert model == []
    assert "Sources" not in said


def test_full_answer_serves_the_body_with_no_model_call(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    answer, sources, _n = app._generate_full_answer(QUESTION, "executive")
    assert answer.startswith(BODY) and sources == [] and model == []


def test_practitioner_assist_serves_the_body_with_no_model_call(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    monkeypatch.setattr(app, "_practitioner_session_pid", lambda: "p1")
    resp = _post("/api/practitioner/assist", {"query": QUESTION})
    assert _tokens(resp).startswith(BODY) and model == []


def test_scoped_reply_serves_it_for_remedy_match_concierge_and_reports(index, no_tail, model):
    # Those routes reach it through _scoped_reply; the concierge passes the website's replies
    # as safety_text, and any safety word there keeps the ordinary path.
    assert app._scoped_reply(QUESTION, [], VEC) == BODY
    assert app._scoped_reply(QUESTION, lambda: ([], False), VEC) == BODY
    assert app._scoped_reply(QUESTION, [], VEC, safety_text="Is she pregnant?") == ""
    assert model == []


# ── Anything else keeps the ordinary path ─────────────────────────────────────

@pytest.mark.parametrize("asked", [
    "What helps with breast tenderness?",            # measured: the record was the top match
    "Is chemotherapy a good idea?",
    "My friend refused chemo for breast cancer, is that ok?",
    QUESTION + " She is 70.",
])
def test_an_unrelated_or_reworded_question_is_not_served(index, no_tail, asked):
    assert app._verbatim_reply(asked, VEC) == ""


def test_an_unrelated_question_on_chat_reaches_the_model(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    _post("/chat", {"query": "What helps with breast tenderness?",
                                              "level": "executive"})
    assert len(model) == 1


def test_below_the_threshold_is_not_served(index, no_tail):
    index(_meta(), score=app._VERBATIM_MIN_SCORE - 0.01)
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_not_the_top_clinical_qa_match_is_not_served(index, no_tail):
    index(_meta(), top_id="qa-some-other-record")
    assert app._verbatim_reply(QUESTION, VEC) == ""


@pytest.mark.parametrize("turns", [
    [("user", "My 8 year old daughter has breast lumps.")],
    [("user", "She is on warfarin.")],
    [("user", "I have chest pain right now.")],
])
def test_safety_words_in_the_conversation_keep_the_ordinary_path(index, no_tail, turns):
    assert app._verbatim_reply(QUESTION, VEC, turns) == ""


def test_an_upload_keeps_the_ordinary_path(index, no_tail):
    assert app._verbatim_reply(QUESTION, VEC, uploaded=True) == ""
    assert app._verbatim_reply(QUESTION, VEC, lambda: ([], True)) == ""


def test_an_error_keeps_the_ordinary_path(index, no_tail, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(app, "query_ns", _boom)
    assert app._verbatim_reply(QUESTION, VEC) == ""


# ── Flag absent: unchanged ────────────────────────────────────────────────────

@pytest.mark.parametrize("change", [
    {"serve_verbatim": None}, {"serve_verbatim": "false"}, {"priority": "normal"}])
def test_flag_absent_means_unchanged_behaviour(index, no_tail, model, monkeypatch, change):
    index(_meta(**change))
    assert app._verbatim_reply(QUESTION, VEC) == ""
    _stub_retrieval(monkeypatch)
    _post("/chat", {"query": QUESTION, "level": "executive"})
    assert len(model) == 1


def test_flag_is_checked_in_code_not_only_by_the_index_filter(index, no_tail, monkeypatch):
    class _NoFilter(_Index):
        def query(self, filter=None, **kw):
            return super().query(**kw)          # the record, whatever its flag
    monkeypatch.setattr(app, "_idx", _NoFilter(_meta(serve_verbatim=None)))
    app._VERBATIM_CACHE.update(at=0.0, questions={})
    assert app._verbatim_reply(QUESTION, VEC) == ""


# ── Product links: the record's own map only ──────────────────────────────────

def _link(name, slug):
    return f"[{name}]({app._catalog_page_url(slug)})"


POINTER = "\n\nPlease read the caution before you use it: "


def _body(got):
    """The served text before code's caution pointer."""
    return got.split(POINTER)[0]


def test_apoptosis_is_never_guessed_and_angiostasis_links_to_its_own_page(index, no_tail):
    # The live answers linked Apoptosis to Apoptogenesis every time and Angiostasis once to
    # AngiogenX. Only the record's map decides; Apoptosis has no entry, so it stays plain.
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    got = app._verbatim_reply(QUESTION, VEC)
    assert _link("Angiostasis", "angiostasis") in got
    assert "apoptogenesis" not in got and "angiogenx" not in got.lower()
    assert "[Apoptosis]" not in got and "Apoptosis," in got
    assert _body(got).replace(_link("Angiostasis", "angiostasis"), "Angiostasis") == BODY


def test_a_name_with_no_entry_prints_unlinked_even_when_the_catalogue_has_it(index, no_tail):
    # B17 Syntropy is in the catalogue under that exact name. With no map entry, no link.
    index(_meta(serve_verbatim_products=json.dumps({})))
    assert app._verbatim_reply(QUESTION, VEC) == BODY


@pytest.mark.parametrize("slug", ["zorblax-tonic", "apoptosis"])
def test_a_slug_the_catalogue_lacks_keeps_the_ordinary_path(index, no_tail, slug):
    # Round 2: a wrong map cannot be checked, so nothing is served from it.
    index(_meta(serve_verbatim_products=json.dumps({"Apoptosis": slug})))
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_an_inactive_mapped_product_keeps_the_ordinary_path(index, no_tail, monkeypatch):
    # Round 2: the text would still name it, without its caution pointer.
    products = dict(app._PRODUCTS["products"])
    products["angiostasis"] = {**products["angiostasis"], "inactive": True, "chat_caution": True}
    monkeypatch.setitem(app._PRODUCTS, "products", products)
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_each_mapped_name_is_linked_once_on_whole_words(index, no_tail):
    index(_meta(serve_verbatim_products=json.dumps({"B17 Syntropy": "b17-syntropy",
                                                    "Breast Support": "breast-support"})))
    got = _body(app._verbatim_reply(QUESTION, VEC))
    assert got.count(_link("B17 Syntropy", "b17-syntropy")) == 1
    assert got.count("B17 Syntropy") == 2           # the second use stays plain
    assert got.count(_link("Breast Support", "breast-support")) == 1


def test_a_gated_visitor_gets_no_links(index, no_tail):
    # The body is unlinked. The caution pointer stays, as _scoped_reply gives it when gated.
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    got = app._verbatim_reply(QUESTION, VEC, gated=True)
    assert _body(got) == BODY
    assert got == BODY + POINTER + _link("Angiostasis", "angiostasis") + "."


# ── Code's caution pointer, as on a scoped answer ─────────────────────────────

def _caution(monkeypatch, slug, on):
    products = dict(app._PRODUCTS["products"])
    products[slug] = {**products[slug], "chat_caution": on, "warning": "Test caution text."}
    monkeypatch.setitem(app._PRODUCTS, "products", products)


def test_a_mapped_caution_product_gets_the_pointer(index, no_tail, monkeypatch):
    _caution(monkeypatch, "breast-support", True)
    _caution(monkeypatch, "angiostasis", False)
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis",
                                                    "Breast Support": "breast-support"})))
    got = app._verbatim_reply(QUESTION, VEC)
    name = app._coded_name(app._PRODUCTS["products"]["breast-support"], "breast-support")
    assert got.endswith(POINTER + _link(name, "breast-support") + ".")
    assert got.count(POINTER) == 1


def test_no_pointer_without_a_mapped_caution_product(index, no_tail, monkeypatch):
    _caution(monkeypatch, "angiostasis", False)
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    assert POINTER not in app._verbatim_reply(QUESTION, VEC)
    index(_meta())                                   # no map: no product named by code
    assert app._verbatim_reply(QUESTION, VEC) == BODY


def test_no_pointer_when_the_closing_lines_quote_the_caution(index, monkeypatch):
    _caution(monkeypatch, "angiostasis", True)
    tail = "\n\n" + app._PRE_TERMS_CAUTION_LEAD.format(name="Angiostasis") + "\n\nTest caution text."
    monkeypatch.setattr(app, "_closing_lines", lambda *a, **k: tail)
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    got = app._verbatim_reply(QUESTION, VEC)
    assert POINTER not in got and got.endswith(tail)


# ── The child and nursing gate ────────────────────────────────────────────────

@pytest.mark.parametrize("audience", [(True, False), (False, True)])
def test_a_child_or_nursing_visitor_is_left_to_the_gate(index, no_tail, monkeypatch, audience):
    # Even with nothing barred (a future allow-list), as _fixed_answer does (card 1740).
    monkeypatch.setattr(app, "_gate_barred", lambda *a, **k: ({}, {}))
    monkeypatch.setattr(app, "_gate_audience", lambda *a, **k: audience)
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_an_unread_audience_keeps_the_ordinary_path(index, no_tail, monkeypatch):
    def _boom(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr(app, "_gate_barred", lambda *a, **k: ({}, {}))
    monkeypatch.setattr(app, "_gate_audience", _boom)
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_barred_products_keep_the_ordinary_path(index, no_tail, monkeypatch):
    monkeypatch.setattr(app, "_gate_barred", lambda *a, **k: ({"b17-syntropy": ["B17 Syntropy"]}, {}))
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_an_adult_question_passes_the_gate(index, no_tail, monkeypatch):
    monkeypatch.setattr(app, "_gate_audience", lambda *a, **k: (False, False))
    assert app._verbatim_reply(QUESTION, VEC) == BODY


def test_an_unreadable_map_links_nothing():
    assert va.product_map({"serve_verbatim_products": "{not json"}, {"a": {}}) == {}
    assert va.product_map({"serve_verbatim_products": ["Angiostasis"]}, {"a": {}}) == {}


# ── Sources: the record's own, or none ────────────────────────────────────────

def test_no_sources_are_invented(index, no_tail):
    got = app._verbatim_reply(QUESTION, VEC)
    assert "Sources" not in got and "Alternative Medicine" not in got


def test_the_sources_line_is_the_records_own(index, no_tail):
    index(_meta(serve_verbatim_sources=["Dr. Glen Swartwout, clinical position"]))
    assert app._verbatim_reply(QUESTION, VEC) == (
        BODY + "\n\n**Sources:** Dr. Glen Swartwout, clinical position")


# ── The record's own text ─────────────────────────────────────────────────────

def test_body_and_question_come_from_the_record():
    m = _meta(question=None)
    assert va.question_of(m) == QUESTION and va.body_of(m) == BODY
    assert va.body_of({"text": "QUESTION: only a question"}) == ""
    assert va.body_of({"text": "Plain approved text."}) == "Plain approved text."


def test_same_question_is_exact_words_in_order():
    assert va.same_question(QUESTION.upper().replace("?", ""), QUESTION)
    assert not va.same_question(QUESTION + " She is 70.", QUESTION)
    assert not va.same_question(QUESTION[:60], QUESTION)
    assert not va.same_question("", "")


# ── Round 2 ───────────────────────────────────────────────────────────────────

def test_a_medicine_said_many_turns_ago_still_keeps_the_ordinary_path(index, no_tail):
    turns = [("user", "She is on warfarin.")] + [("user", f"Thanks, point {i}.") for i in range(10)]
    assert app._verbatim_reply(QUESTION, VEC, turns) == ""


def test_the_opted_in_list_does_not_depend_on_the_question(index, no_tail, monkeypatch):
    seen = []

    class _Spy(_Index):
        def query(self, vector=None, top_k=1, filter=None, **kw):
            if filter is not None:
                seen.append((list(vector), top_k))
            return super().query(vector=vector, top_k=top_k, filter=filter, **kw)
    monkeypatch.setattr(app, "_idx", _Spy(_meta()))
    app._VERBATIM_CACHE.update(at=0.0, questions={})
    assert app._verbatim_reply(QUESTION, [0.5] * 1536) == BODY
    assert seen == [([0.1] * 1536, app._VERBATIM_LIST_MAX)]


@pytest.mark.parametrize("extra", [
    " See [Angiostasis](https://example.com/angiogenx).", " Visit https://example.com.",
    "\n\nSources: Alternative Medicine, the definitive guide."])
def test_a_body_with_its_own_link_or_sources_is_not_served(index, no_tail, extra):
    index(_meta(text=f"QUESTION: {QUESTION}\n\nANSWER: {BODY}{extra}"))
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_an_answer_line_inside_plain_text_keeps_the_opening():
    m = {"text": "Opening guidance.\nANSWER: Further guidance."}
    assert va.body_of(m) == "Opening guidance.\nANSWER: Further guidance."


@pytest.mark.parametrize("raw", ["{not json", json.dumps(["Angiostasis"]),
                                 json.dumps({"Angiostasis": 7}), {"Angiostasis": None}])
def test_a_damaged_map_keeps_the_ordinary_path(index, no_tail, raw):
    index(_meta(serve_verbatim_products=raw))
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_one_quoted_caution_does_not_drop_another_products_pointer(index, monkeypatch):
    _caution(monkeypatch, "angiostasis", True)
    _caution(monkeypatch, "breast-support", True)
    a_name = app.html.unescape(app._PRODUCTS["products"]["angiostasis"]["name"]).strip()
    tail = "\n\n" + app._PRE_TERMS_CAUTION_LEAD.format(name=a_name) + "\n\nTest caution text."
    monkeypatch.setattr(app, "_closing_lines", lambda *a, **k: tail)
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis",
                                                    "Breast Support": "breast-support"})))
    got = app._verbatim_reply(QUESTION, VEC)
    bs = app._coded_name(app._PRODUCTS["products"]["breast-support"], "breast-support")
    assert POINTER + _link(bs, "breast-support") + "." in got
    pointer = got.split(POINTER)[1].split(".\n\n")[0]
    assert "angiostasis" not in pointer


# ── Round 2, pass 2 ───────────────────────────────────────────────────────────

def test_a_failed_list_refresh_serves_nothing_even_after_a_good_read(index, no_tail, monkeypatch):
    assert app._verbatim_reply(QUESTION, VEC) == BODY          # the list is warm

    class _ListFails(_Index):
        def query(self, filter=None, **kw):
            if filter is not None:
                raise RuntimeError("index down")
            return super().query(**kw)
    monkeypatch.setattr(app, "_idx", _ListFails(_meta()))
    app._VERBATIM_CACHE["at"] = 0.0                            # due for a refresh
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_a_full_list_page_checks_the_top_match_alone(index, no_tail, monkeypatch):
    monkeypatch.setattr(app, "_VERBATIM_LIST_MAX", 1)          # one record fills the page
    app._VERBATIM_CACHE.update(at=0.0, questions={})

    class _Other(_Index):
        def query(self, filter=None, **kw):
            if filter is not None:                             # the page holds another record
                return SimpleNamespace(matches=[SimpleNamespace(
                    id="qa-other", score=0.1, metadata=_meta(question="Another question?"))])
            return super().query(**kw)
    monkeypatch.setattr(app, "_idx", _Other(_meta()))
    assert app._verbatim_reply(QUESTION, VEC) == BODY
    assert app._verbatim_reply("What helps with breast tenderness?", VEC) == ""


@pytest.mark.parametrize("extra", [" See [Angiostasis][p].\n\n[p]: /products/angiogenx",
                                   "\n[p]: /begin/product/angiogenx"])
def test_a_reference_link_is_not_served(index, no_tail, extra):
    index(_meta(text=f"QUESTION: {QUESTION}\n\nANSWER: {BODY}{extra}"))
    assert app._verbatim_reply(QUESTION, VEC) == ""


def test_an_import_failure_keeps_the_ordinary_path(index, no_tail, monkeypatch):
    import builtins
    real = builtins.__import__

    def _imp(name, *a, **k):
        if name == "dashboard.portal_triage" or (name == "dashboard" and a and a[2]
                                                 and "verbatim_answers" in a[2]):
            raise ImportError("broken")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", _imp)
    assert app._verbatim_reply(QUESTION, VEC) == ""


# ── Round 2, pass 3 ───────────────────────────────────────────────────────────

def test_our_own_earlier_question_counts_as_context(index, no_tail):
    turns = [("assistant", "Before I answer: are you pregnant?"), ("user", "Yes")]
    assert app._verbatim_reply(QUESTION, VEC, turns) == ""


def test_practitioner_history_with_an_attachment_field_is_not_served(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    monkeypatch.setattr(app, "_practitioner_session_pid", lambda: "p1")
    seen = []
    real = app._verbatim_reply
    monkeypatch.setattr(app, "_verbatim_reply", lambda *a, **k: seen.append(k) or real(*a, **k))
    _post("/api/practitioner/assist", {"query": QUESTION, "history": [
        {"role": "user", "content": "see file", "files": [{"name": "labs.pdf"}]}]})
    assert seen and seen[0]["uploaded"] is True
    seen.clear()
    _post("/api/practitioner/assist", {"query": QUESTION, "history": [
        {"role": "user", "content": "hello"}]})
    assert seen and seen[0]["uploaded"] is False


def test_a_caution_product_with_no_caution_text_keeps_the_ordinary_path(index, no_tail, monkeypatch):
    products = dict(app._PRODUCTS["products"])
    products["angiostasis"] = {**products["angiostasis"], "chat_caution": True, "warning": ""}
    monkeypatch.setitem(app._PRODUCTS, "products", products)
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    assert app._verbatim_reply(QUESTION, VEC) == ""


@pytest.mark.parametrize("score", [float("nan"), float("inf")])
def test_a_non_finite_score_is_not_served(index, no_tail, score):
    index(_meta(), score=score)
    assert app._verbatim_reply(QUESTION, VEC) == ""


@pytest.mark.parametrize("extra", [' <a href="/products/angiogenx">Angiostasis</a>', " <b>bold</b>"])
def test_html_in_the_body_is_not_served(index, no_tail, extra):
    index(_meta(text=f"QUESTION: {QUESTION}\n\nANSWER: {BODY}{extra}"))
    assert app._verbatim_reply(QUESTION, VEC) == ""


# ── Round 2, pass 4 ───────────────────────────────────────────────────────────

def test_an_earlier_turn_repeating_the_question_gets_the_full_check(index, no_tail):
    # The same string object: the earlier turn is still checked for medicine words.
    assert app._verbatim_reply(QUESTION, VEC, [("user", QUESTION)]) == ""


@pytest.mark.parametrize("extra", ["\n\n## Sources\n\nAn unapproved citation",
                                   "\n\n**References**\nA book", "\n\nCitations\nA paper"])
def test_a_sources_heading_in_the_body_is_not_served(index, no_tail, extra):
    index(_meta(text=f"QUESTION: {QUESTION}\n\nANSWER: {BODY}{extra}"))
    assert app._verbatim_reply(QUESTION, VEC) == ""


@pytest.mark.parametrize("raw", [{"a": "b"}, ["Dr. Glen", 7], 7])
def test_damaged_sources_keep_the_ordinary_path(index, no_tail, raw):
    index(_meta(serve_verbatim_sources=raw))
    assert app._verbatim_reply(QUESTION, VEC) == ""


# ── Round 2, pass 5 ───────────────────────────────────────────────────────────

def test_an_empty_catalogue_keeps_the_ordinary_path_when_the_record_maps_products(index, no_tail,
                                                                                  monkeypatch):
    monkeypatch.setitem(app._PRODUCTS, "products", {})
    index(_meta(serve_verbatim_products=json.dumps({"Angiostasis": "angiostasis"})))
    assert app._verbatim_reply(QUESTION, VEC) == ""
    index(_meta())                                   # no map: nothing to check
    assert app._verbatim_reply(QUESTION, VEC) == BODY


def test_practitioner_content_that_is_not_text_counts_as_an_upload(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    monkeypatch.setattr(app, "_practitioner_session_pid", lambda: "p1")
    seen = []
    real = app._verbatim_reply
    monkeypatch.setattr(app, "_verbatim_reply", lambda *a, **k: seen.append(k) or real(*a, **k))
    _post("/api/practitioner/assist", {"query": QUESTION, "history": [
        {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:x"}}]}]})
    assert seen and seen[0]["uploaded"] is True


@pytest.mark.parametrize("raw", ["[Angiostasis](/products/angiogenx)", ["ok", "see https://x.y"]])
def test_a_source_with_a_link_keeps_the_ordinary_path(index, no_tail, raw):
    index(_meta(serve_verbatim_sources=raw))
    assert app._verbatim_reply(QUESTION, VEC) == ""


# ── Round 2, pass 6 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", [{"role": "user", "content": "She is on warfarin."},
                                 ("user", "[Attached: labs.pdf]", "file")])
def test_a_history_turn_of_another_shape_keeps_the_ordinary_path(index, no_tail, bad):
    assert app._verbatim_reply(QUESTION, VEC, [bad]) == ""
    assert app._verbatim_reply(QUESTION, VEC, lambda: ([bad], False)) == ""


# ── Round 2, pass 7 ───────────────────────────────────────────────────────────

def test_structured_content_in_a_turn_keeps_the_ordinary_path(index, no_tail):
    bad = ("user", {"type": "image_url", "image_url": {"url": "data:x"}})
    assert app._verbatim_reply(QUESTION, VEC, [bad]) == ""


def test_practitioner_route_gives_the_mat_doctor_reply_precedence(index, model, monkeypatch):
    _stub_retrieval(monkeypatch)
    monkeypatch.setattr(app, "_practitioner_session_pid", lambda: "p1")
    monkeypatch.setattr(app, "_mat_doctor_reply", lambda *a, **k: "MAT CAUTION")
    called = []
    monkeypatch.setattr(app, "_verbatim_reply", lambda *a, **k: called.append(1) or "")
    _post("/api/practitioner/assist", {"query": QUESTION})
    assert called == []
