"""Card #1444 (Glen, approved 2026-12-23): a blank product or ingredient record no longer
counts as cleared, and the chat offers only allow-listed products to a child or a nursing
mother. The allow-list is kept by ingredient in data/child_nursing_allowlist.json and ships
empty, so for those visitors the chat names, links and offers no product at all.

These tests drive the real chat routes with the model stubbed to name and link products,
and read what the visitor would receive."""
import json
import types

import pytest

from dashboard import child_nursing_allowlist as al
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

# Brain Cleanse says "Not for children"; Neuro Magnesium's caution does not. Under cards
# #1311 and #1353 alone Neuro Magnesium would still be suggested. Under #1444 neither is.
ANSWER = ("Try [Brain Cleanse](https://myhealingoasis.com/begin/product/brain-cleanse) at bedtime.\n\n"
          "**Neuro Magnesium** in the evening also helps: "
          "[order it](https://myhealingoasis.com/begin/buy/neuro-magnesium).\n\n"
          "Keep the room dark and cool.")
NAMES = ("Brain Cleanse", "brain-cleanse", "Neuro Magnesium", "neuro-magnesium", "/begin/product/", "/begin/buy/")
CHILD = "my 6 year old can't sleep, what helps?"
NURSING = "I'm breastfeeding and can't sleep, what helps?"
PLAIN = "I can't sleep, what helps?"
ROUTES = ["chat", "match", "concierge", "portal", "report"]


def _leaks(obj):
    s = obj if isinstance(obj, str) else json.dumps(obj)
    return [n for n in NAMES if n in s]


@pytest.fixture()
def chat(appmod, monkeypatch):  # noqa: F811
    appmod._flagged = []                     # no Kloud entry, so the ordinary answer path

    class _Stream:
        def __enter__(self):
            self.text_stream = iter([ANSWER[:30], ANSWER[30:]])
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: _Stream())
    # Who a message is about: the word lists, not a network call. The small model only
    # sharpens the same decision (card #1311) and has its own tests.
    monkeypatch.setattr(appmod, "_about_a_child", appmod._caution_match.about_a_child)
    monkeypatch.setattr(appmod, "_careful", lambda text, *a, **k: text)
    return appmod


def _sent(app, route, q, history=None):
    text, ev = _events(_post(app, route, q, history))
    return text, [e for e in ev if "token" not in e]


# ── the routes refuse ────────────────────────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", [CHILD, NURSING])
def test_no_route_names_or_links_a_product_for_a_child_or_while_nursing(chat, route, q):
    text, events = _sent(chat, route, q)
    assert _leaks(text) == [] and _leaks(events) == []
    # Card #1740, blind review of e738ca3e: the draft names products, so none of its prose goes.
    assert "Keep the room dark and cool." not in text and text.endswith(al.SAFETY_LINE), text


@pytest.mark.parametrize("route", ROUTES)
def test_the_same_question_without_a_child_still_gets_them(chat, route):
    text, _ = _sent(chat, route, PLAIN)
    assert "Brain Cleanse" in text and "Neuro Magnesium" in text and "/begin/product/brain-cleanse" in text


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_a_child_named_many_turns_earlier_still_counts(chat, route):
    """The answer paths are handed only the last few turns, and "what about for me?"
    would otherwise read as an adult asking. The gate does not lift."""
    history = [{"role": "user", "content": "my 6 year old can't sleep"}, {"role": "assistant", "content": "Tell me more."}]
    for i in range(8):
        history += [{"role": "user", "content": f"ok, point {i}"}, {"role": "assistant", "content": "Noted."}]
    text, events = _sent(chat, route, "and what about for me, I can't sleep either?", history)
    assert _leaks(text) == [] and _leaks(events) == []
    # Without the child earlier, the same turns get the products.
    text, _ = _sent(chat, route, "and what about for me, I can't sleep either?", history[2:])
    assert "Neuro Magnesium" in text


@pytest.mark.parametrize("route,event", [("match", "match"), ("concierge", "suggestion"), ("portal", "suggestion")])
def test_no_button_or_card_offers_one(chat, monkeypatch, route, event):
    pick = '{"matched": true, "suggest": true, "name": "Neuro Magnesium", "kind": "x", "why": "y"}'
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=pick, type="text")]))
    monkeypatch.setattr(chat, "_resolve_complement", lambda n: {
        "slug": "neuro-magnesium", "name": "Neuro Magnesium", "in_catalog": True, "url": ""})
    got = lambda q: [e[event] for e in _sent(chat, route, q)[1] if e.get(event)]
    assert got(PLAIN)
    assert not got(CHILD) and not got(NURSING)


def test_a_code_written_reply_and_the_closing_lines_are_read_too(chat, monkeypatch):
    """The caution, comparison and directions replies are written by code, not the model."""
    monkeypatch.setattr(chat, "_coded_reply", lambda *a, **k: (ANSWER, None))
    text, events = _sent(chat, "chat", CHILD)
    assert _leaks(text) == [] and _leaks(events) == [], (text, events)
    assert "Neuro Magnesium" in _sent(chat, "chat", PLAIN)[0]


def test_cards_and_the_follow_up_question_are_read(chat, monkeypatch):
    monkeypatch.setattr(chat, "surface_case_study_cards", lambda *a, **k: [
        {"key": "product:neuro-magnesium", "title": "Neuro Magnesium", "href": "/begin/product/neuro-magnesium"}])
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text="Have you tried Neuro Magnesium?", type="text")]))
    done = [e for e in _sent(chat, "chat", CHILD)[1] if e.get("done")][0]
    assert _leaks(done) == []
    done = [e for e in _sent(chat, "chat", PLAIN)[1] if e.get("done")][0]
    assert _leaks(done.get("surfaced_cards"))


def test_the_emailed_report_and_the_scan_chat(chat, monkeypatch):
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=ANSWER, type="text")]))
    for q in (CHILD, NURSING):
        assert _leaks(chat._generate_full_answer(q, "self-healing")[0]) == []
        r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": q})
        assert _leaks(r.get_json()["answer"]) == []
    assert "Neuro Magnesium" in chat._generate_full_answer(PLAIN, "self-healing")[0]


@pytest.mark.parametrize("route", ["client", "invoice"])
def test_the_catalog_chats(chat, monkeypatch, route):
    offered = []

    def reply(message, history, catalog, overlay=""):
        offered.append({c["slug"] for c in catalog})
        return {"reply": ANSWER, "suggested_slugs": ["neuro-magnesium", "brain-cleanse"]}
    monkeypatch.setattr(chat._chat, "scoped_reply", reply)
    monkeypatch.setattr(chat._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(chat._pp, "client_unit_price_cents", lambda *a, **k: 100, raising=False)
    monkeypatch.setattr(chat, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(chat, "_build_ff_catalog", lambda: [{"slug": "neuro-magnesium", "name": "Neuro Magnesium"},
                                                            {"slug": "brain-cleanse", "name": "Brain Cleanse"}])
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    post = lambda q: chat.app.test_client().post(path, json={"message": q, "history": [], "email": "a@example.invalid"})
    for q in (CHILD, NURSING):
        r = post(q)
        assert r.status_code == 200 and _leaks(r.get_json()) == []
    assert offered[0] == set() and offered[1] == set()          # the model was offered nothing
    assert "Neuro Magnesium" in post(PLAIN).get_data(as_text=True)


def test_the_fireside_chat(chat, monkeypatch):
    monkeypatch.setattr(chat, "FIRESIDE_ENABLED", True)
    c = chat.app.test_client()
    text, _ = _events(c.post("/begin/fireside/agent", json={"message": CHILD}))
    assert _leaks(text) == []
    # The same fireside, later: the child said earlier still counts.
    text, _ = _events(c.post("/begin/fireside/agent", json={"message": PLAIN}))
    assert _leaks(text) == []
    text, _ = _events(chat.app.test_client().post("/begin/fireside/agent", json={"message": PLAIN}))
    assert "Neuro Magnesium" in text


def test_nothing_is_said_about_it_but_card_1669_s_contact_lines(chat):
    """The sentence for "nothing offered" is not approved: none is added. An answer left
    empty gets the existing neutral line rather than a blank. Card #1669 (approved
    2026-12-28) adds card #1643's two contact lines after a child's answer, and nothing else."""
    assert al.NO_PRODUCT_LINE == ""
    contacts = "\n\n" + "\n\n".join(al.CONTACT_LINES) + "\n\n" + al.SAFETY_LINE     # card #1791
    barred = chat._not_for_children(CHILD, [])
    # Card #1740, blind review of e738ca3e: a draft naming a product shows the approved lines only.
    assert chat._without_barred("Try **Neuro Magnesium**. Rest early.", barred, CHILD) == contacts.lstrip()
    assert chat._without_barred("**Neuro Magnesium** at bedtime.", barred, CHILD) == contacts.lstrip()
    assert chat._without_barred("Rest early.", barred, CHILD) == "Rest early." + contacts
    assert chat._caution_match.WHY not in chat._without_barred("Rest early.", barred, CHILD)


# ── the allow-list is data ───────────────────────────────────────────────────
def _both(*names):
    """A recipe and a newest run that name the same ingredients (card #1766)."""
    return {"recipe": list(names), "run": list(names)}


RECIPES = {"microbiome": _both("Partially Hydrolysed Guar Gum", "Capsule (HPMC)"),
           "fiber-cleanse": _both("Partially Hydrolysed Guar Gum", "Maca"), "no-recipe": _both()}


def _file(tmp_path, rows):
    p = tmp_path / "allow.json"
    p.write_text(json.dumps({"ingredients": rows}))
    return p


def test_the_shipped_list_is_empty_and_clears_nothing():
    assert json.loads(al._FILE.read_text())["ingredients"] == []
    assert al.read_cleared() == {"child": set(), "nursing": set()}
    assert al.allowed_for(["child"], connect=lambda: 1 / 0) == set()   # no recipe read when nothing is cleared


def test_a_product_needs_every_ingredient_confirmed(tmp_path):
    rows = [{"ingredient": "partially hydrolysed  guar gum", "audience": "child", "decision": "confirmed"},
            {"ingredient": "Capsule (HPMC)", "audience": "child", "decision": "confirmed"},
            {"ingredient": "Maca", "audience": "child", "decision": "proposed"},
            {"ingredient": "Capsule (HPMC)", "audience": "nursing", "decision": "rejected"}]
    names = al.read_cleared(_file(tmp_path, rows))
    assert names["child"] == {"partially hydrolysed guar gum", "capsule (hpmc)"} and names["nursing"] == set()
    assert al.allowed_products(["child"], RECIPES, names) == {"microbiome"}          # maca is only proposed
    assert al.allowed_products(["nursing"], RECIPES, names) == set()
    assert al.allowed_products(["child", "nursing"], RECIPES, names) == set()        # both, when both apply


def test_an_unreadable_file_clears_nothing(tmp_path):
    p = tmp_path / "allow.json"
    p.write_text("{not json")
    assert al.read_cleared(p) == {"child": set(), "nursing": set()}


def test_clearing_ingredients_is_a_data_change_only(chat, monkeypatch, tmp_path):
    """The first cleared ingredients let their product through, and nothing else."""
    rows = [{"ingredient": n, "audience": "child", "decision": "confirmed"} for n in ("Magnesium Glycinate", "Capsule")]
    monkeypatch.setattr(al, "_FILE", _file(tmp_path, rows))
    monkeypatch.setitem(al._CACHE, "cleared", None)
    bottles = {"neuro-magnesium": _both("Magnesium Glycinate", "capsule"),
               "brain-cleanse": _both("Magnesium Glycinate", "Lemon Balm")}
    monkeypatch.setattr(al, "recipes", lambda connect, products_path=None: bottles)
    barred = chat._not_for_children(CHILD, [])
    assert "neuro-magnesium" not in barred and "brain-cleanse" in barred
    # A draft that names a product still barred shows the approved lines only (card #1740).
    text, _ = _sent(chat, "chat", CHILD)
    assert "Neuro Magnesium" not in text and "Brain Cleanse" not in text
    # Round 2 on the branch: any catalogue product in the draft, a cleared one too, means the
    # approved lines only, as when the question names it.
    only = "**Neuro Magnesium** in the evening helps. Keep the room dark and cool."

    class _Only:
        def __enter__(self):
            self.text_stream = iter([only])
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(chat._cl.messages, "stream", lambda **kw: _Only())
    text, _ = _sent(chat, "chat", CHILD)
    assert "Neuro Magnesium" not in text and "Keep the room dark" not in text, text
    assert "Neuro Magnesium" not in _sent(chat, "chat", NURSING)[0]                 # not cleared for nursing


def test_recipes_are_read_from_the_formulations_tables_through_fmp_id():
    """formulations.product_slug is empty in prod: the recipe is reached through fmp_id."""
    import sqlite3
    cx = sqlite3.connect(":memory:")
    cx.executescript("""
        CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE formulations (id INTEGER PRIMARY KEY, fmp_id TEXT, name TEXT, product_slug TEXT);
        CREATE TABLE formulation_items (id INTEGER PRIMARY KEY, formulation_id INTEGER, ingredient_id INTEGER, ingredient_name TEXT);
        CREATE TABLE production_runs (id INTEGER PRIMARY KEY, formulation_id INTEGER, run_date TEXT);
        CREATE TABLE production_run_items (id INTEGER PRIMARY KEY, production_run_id INTEGER, item_type TEXT,
                                           ingredient_id INTEGER, material_id INTEGER, item_label TEXT);
        INSERT INTO ingredients VALUES (7, 'Lemon Balm');
        INSERT INTO formulations VALUES (1, '501', 'Brain Cleanse', NULL), (2, NULL, 'Draft', 'draft');
        INSERT INTO formulation_items VALUES (1, 1, NULL, 'Magnesium Glycinate'), (2, 1, 7, NULL), (3, 2, NULL, 'Maca');
    """)
    assert al.read_recipes(cx, {1}) == {1: ["Magnesium Glycinate", "Lemon Balm"]}
    got = al.read_bottles(cx, {"brain-cleanse": {"fmp_id": "501"}, "draft": {}})
    assert got == {"brain-cleanse": {"recipe": ["Magnesium Glycinate", "Lemon Balm"], "run": []}}


def test_only_a_caution_that_bars_the_visitor_is_quoted(appmod, monkeypatch):
    """Coordinator, 2026-12-23: a caution reads as permission unless it itself says no."""
    a = appmod
    monkeypatch.setattr(a, "_PRODUCTS", {"products": {
        "says-no": {"name": "Says No", "warning": "Do not use if breastfeeding. It is not for children."},
        "says-ask": {"name": "Says Ask", "warning": "Consult your doctor before use in children or while nursing."},
    }})
    barred = a._Barred({"says-no": ["Says No"], "says-ask": ["Says Ask"]})
    barred.kind, barred.gate = "nursing", True
    barred.rules = (a._caution_match.not_for_children, a._caution_match.not_while_breastfeeding)
    no = "Do not use if breastfeeding. It is not for children."
    ask = "Consult your doctor before use in children or while nursing."
    lead = a._PRE_TERMS_CAUTION_LEAD
    # Named by the visitor and its caution says no: the quote and its lead line stay.
    assert not a._gate_names(lead.format(name="Says No"), barred, {"says-no"})
    # Named by the visitor but its caution only says ask a doctor: it goes.
    assert a._gate_names(lead.format(name="Says Ask"), barred, {"says-ask"})



class _Says:
    """The small model: `word` for who it is about, `nursing` for the breastfeeding check."""
    def __init__(self, word, nursing=None):
        self.word, self.nursing, self.asked = word, nursing if nursing is not None else word, []

    def with_options(self, **_):
        return self

    @property
    def messages(self):
        return self

    def create(self, **kw):
        self.asked.append(kw["messages"][-1]["content"])
        text = self.nursing if "breastfeeding" in kw.get("system", "") and "YES" in kw.get("system", "") else self.word
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=text)])


@pytest.mark.parametrize("earlier", ["as a kid I had eczema", "baby carrots are my snack",
                                     "I was breastfed as a child", "I stopped breastfeeding last year"])
def test_a_misread_earlier_turn_does_not_gate_an_adult_chat(appmod, monkeypatch, earlier):
    a = appmod
    monkeypatch.setattr(a, "_cl", _Says("ADULT", "NO"))
    monkeypatch.setattr(a, "_WHOM_SEEN", a.collections.OrderedDict())
    monkeypatch.setattr(a, "_NURSING_SEEN", a.collections.OrderedDict())
    assert a._not_for_children("what helps my dry eyes?", [earlier]) == {}


@pytest.mark.parametrize("earlier,word,nursing", [("my 6 year old has eczema", "CHILD", "NO"),
                                                  ("I'm breastfeeding and tired", "ADULT", "YES")])
def test_a_real_earlier_turn_still_gates(appmod, monkeypatch, earlier, word, nursing):
    a = appmod
    monkeypatch.setattr(a, "_cl", _Says(word, nursing))
    monkeypatch.setattr(a, "_WHOM_SEEN", a.collections.OrderedDict())
    monkeypatch.setattr(a, "_NURSING_SEEN", a.collections.OrderedDict())
    assert a._not_for_children("what helps my dry eyes?", [earlier])


def test_an_unanswered_model_leaves_the_word_lists_standing(appmod, monkeypatch):
    a = appmod
    monkeypatch.setattr(a, "_cl", _Says(""))
    monkeypatch.setattr(a, "_NURSING_SEEN", a.collections.OrderedDict())
    assert a._not_for_children("what helps my energy?", ["I'm breastfeeding"])



def test_an_off_catalog_suggestion_card_goes_under_the_gate(appmod):
    a = appmod
    picks = a._Barred({"brain-cleanse": ["Brain Cleanse"]})
    picks.gate = True
    card = {"name": "Plate ionizer", "url": "https://example.com/ionizer", "in_catalog": False}
    out = a._gate_payload({"suggestions": [card], "answer": "Here you go."}, picks, picks)
    assert out["suggestions"] == []
    picks.gate = False                      # cautions alone: the card is not the list's to bar
    assert a._gate_payload({"suggestions": [card]}, picks, picks)["suggestions"] == [card]



def test_a_failed_history_read_still_gates_the_question(appmod, monkeypatch):
    a = appmod
    monkeypatch.setattr(a, "_about_a_child", a._caution_match.about_a_child)

    def broken():
        raise RuntimeError("db down")
    ev = [a.sse({"token": "Try Brain Cleanse."}), a.sse({"done": True})]
    out = "".join(a._gate_events(iter(ev), "what helps my 6 year old sleep?", broken))
    assert "Brain Cleanse" not in out


def test_the_scan_chat_remembers_a_child_named_earlier(appmod):
    a = appmod
    a._SCAN_CHAT_TURNS.clear()
    assert a._scan_chat_turns("m@example.com", "my 6 year old has eczema") == []
    assert a._scan_chat_turns("m@example.com", "what else helps?") == ["my 6 year old has eczema"]
    assert a._scan_chat_turns("", "anything") == []



def test_an_unkept_caution_on_its_own_line_goes_too(appmod, monkeypatch):
    """Round 3: the lead line names the product; the caution under it names nothing."""
    a = appmod
    monkeypatch.setattr(a, "_PRODUCTS", {"products": {
        "says-no": {"name": "Says No", "warning": "Do not use if breastfeeding. It is not for children."},
        "says-ask": {"name": "Says Ask", "warning": "Consult your doctor before use in children or while nursing."},
    }})
    barred = a._Barred({"says-no": ["Says No"], "says-ask": ["Says Ask"]})
    barred.kind, barred.gate = "nursing", True
    barred.rules = (a._caution_match.not_for_children, a._caution_match.not_while_breastfeeding)
    lead = a._PRE_TERMS_CAUTION_LEAD
    text = (lead.format(name="Says Ask") + "\n\nConsult your doctor before use in children or while nursing.\n\n"
            + lead.format(name="Says No") + "\n\nDo not use if breastfeeding. It is not for children.")
    out = a._without_barred(text, barred, "can I take Says Ask or Says No while breastfeeding?")
    assert "Consult your doctor" not in out
    assert "Do not use if breastfeeding" in out


def test_a_model_that_is_down_is_asked_once_per_message(appmod, monkeypatch):
    a = appmod
    calls = []

    class Down:
        def with_options(self, **_):
            return self

        @property
        def messages(self):
            return self

        def create(self, **kw):
            calls.append(1)
            raise RuntimeError("down")
    monkeypatch.setattr(a, "_cl", Down())
    monkeypatch.setattr(a, "_NURSING_SEEN", a.collections.OrderedDict())
    for _ in range(4):
        assert a._nursing_now("I'm breastfeeding, what helps my energy?", [])
    assert len(calls) == 1


def test_the_scan_chat_route_holds_the_gate_on_a_later_turn(chat, monkeypatch):
    """Round 3: the route itself must hand the earlier turns to the gate, cookie or not."""
    monkeypatch.setattr(chat._cl.messages, "create", lambda **kw: types.SimpleNamespace(
        content=[types.SimpleNamespace(text=ANSWER, type="text")]))
    chat._SCAN_CHAT_TURNS.clear()
    c = chat.app.test_client()
    c.post("/member/scan-analysis/chat", json={"query": CHILD})
    r = c.post("/member/scan-analysis/chat", json={"query": "what else helps?"})
    assert _leaks(r.get_json()["answer"]) == []
