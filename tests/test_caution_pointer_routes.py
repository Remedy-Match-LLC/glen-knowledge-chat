"""Card #1842 (Glen, approved 2026-12-30): after an answer about a product whose caution the
chat was given, code adds a pointer that lists the caution's subjects as bullets. The model is
stubbed to leave the caution out. The routes are the real ones."""
import json
import types

import pytest

from dashboard import caution_match as cm
from dashboard import caution_subjects as cs
from dashboard import child_nursing_allowlist as al
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

Q = "What is Nerve Pulse good for?"
MODEL = "Nerve Pulse supports healthy nerve signalling. Take it with food."
SLUG = "nerve-pulse"
ROUTES = ["chat", "match", "concierge", "portal", "report"]


def _warning(app):
    return app._PRODUCTS["products"][SLUG]["warning"].strip()


def _pointer(app):
    return cs.pointer("Nerve Pulse", _warning(app))


@pytest.fixture()
def chat(appmod, monkeypatch):  # noqa: F811
    appmod._flagged = []
    appmod._model = [MODEL]

    class _Stream:
        def __init__(self, kw):
            pass

        def __enter__(self):
            t = appmod._model[0]
            self.text_stream = iter([t[:20], t[20:]])
            return self

        def __exit__(self, *a):
            return False

    def create(**kw):
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=appmod._model[0], type="text")])
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: _Stream(kw))
    monkeypatch.setattr(appmod._cl.messages, "create", create)
    monkeypatch.setattr(appmod, "_about_a_child", cm.about_a_child)
    monkeypatch.setattr(appmod, "_careful", lambda text, *a, **k: text)
    return appmod


def _after_the_answer(text, pointer):
    return text.count(pointer) == 1 and text.index(MODEL) < text.index(pointer) and "\n\n" + pointer in text


@pytest.mark.parametrize("route", ROUTES)
def test_the_streaming_routes_add_the_pointer_at_the_end(chat, route):
    text, events = _events(_post(chat, route, Q))
    assert _warning(chat) not in text
    assert _after_the_answer(text, _pointer(chat)), text
    # Sent as the last token, once the model's text is done.
    tokens = [e["token"] for e in events if "token" in e]
    assert _pointer(chat) in tokens[-1]


def test_the_emailed_report_adds_it(chat):
    with chat.app.test_request_context():
        answer = chat._generate_full_answer(Q, "self-healing")[0]
    assert _after_the_answer(answer, _pointer(chat)), answer


def test_the_scan_chat_adds_it(chat):
    got = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": Q}).get_json()["answer"]
    assert _after_the_answer(got, _pointer(chat)), got


@pytest.mark.parametrize("route", ["client", "invoice"])
def test_the_catalog_chats_add_it(chat, monkeypatch, route):
    monkeypatch.setattr(chat._chat, "scoped_reply", lambda message, history, catalog, overlay="": {
        "reply": MODEL, "suggested_slugs": []})
    monkeypatch.setattr(chat._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(chat, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(chat, "_build_ff_catalog", lambda: [{"slug": SLUG, "name": "Nerve Pulse"}])
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    reply = chat.app.test_client().post(path, json={"message": Q, "history": [], "email": "a@example.invalid"}).get_json()["reply"]
    assert _after_the_answer(reply, _pointer(chat)), reply


def test_a_follow_up_carries_the_product(chat):
    history = [{"role": "user", "content": Q}, {"role": "assistant", "content": MODEL}]
    text, _ = _events(_post(chat, "chat", "How much should I take?", history))
    assert text.count(_pointer(chat)) == 1, text


def test_no_product_named_no_pointer(chat):
    text, _ = _events(_post(chat, "chat", "What helps nerves?"))
    assert "has a caution about:" not in text


def test_one_block_per_product_in_the_order_named(chat):
    chat._model[0] = "Both can help."
    text, _ = _events(_post(chat, "concierge", "Should I take Nerve Pulse or Brain Cleanse?"))
    other = cs.pointer("Brain Cleanse", chat._PRODUCTS["products"]["brain-cleanse"]["warning"])
    assert text.count(_pointer(chat)) == 1 and text.count(other) == 1, text
    assert text.index(_pointer(chat)) < text.index(other)


def test_the_chat_s_compare_answer_already_holds_both_cautions_so_no_pointer(chat):
    text, _ = _events(_post(chat, "chat", "Should I take Nerve Pulse or Brain Cleanse?"))
    other = chat._PRODUCTS["products"]["brain-cleanse"]["warning"].strip()
    assert text.count(_warning(chat)) == 1 and text.count(other) == 1, text
    assert "has a caution about:" not in text, text


# ── no duplicate ──────────────────────────────────────────────────────────────
def test_a_caution_the_model_quoted_in_full_gets_no_pointer(chat):
    chat._model[0] = MODEL + "\n\nCaution: " + _warning(chat)
    text, _ = _events(_post(chat, "chat", Q))
    assert "has a caution about:" not in text and text.count(_warning(chat)) == 1


def test_the_full_caution_code_appends_replaces_the_pointer(chat):
    """A visitor on warfarin: the existing append writes the caution in full; no pointer too."""
    q, a = "I'm pregnant. What does Nerve Pulse do?", MODEL
    with chat.app.test_request_context():
        tail = chat._closing_lines(q, a)
        assert chat._suggested_cautions_tail(q, a)               # the full-text append still runs
    assert tail.count(_warning(chat)) == 1 and "has a caution about:" not in tail, tail


def test_the_full_caution_append_on_a_route_has_no_pointer(chat):
    text, _ = _events(_post(chat, "concierge", "I'm pregnant. What does Nerve Pulse do?"))
    assert text.count(_warning(chat)) == 1 and "has a caution about:" not in text, text


def test_a_pointer_already_in_the_answer_is_not_added_again(chat):
    chat._model[0] = MODEL + "\n\n" + _pointer(chat)
    text, _ = _events(_post(chat, "chat", Q))
    assert text.count(_pointer(chat)) == 1


# ── the child and nursing gate is unchanged ───────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_the_gate_s_approved_lines_are_unchanged(chat, route, monkeypatch):
    chat._model[0] = "Keep a steady bedtime."
    text, _ = _events(_post(chat, route, "I'm breastfeeding. Can I take Nerve Pulse?"))
    # Byte for byte what the route gives with no pointer code at all.
    real = chat._caution_pointer_tail
    monkeypatch.setattr(chat, "_caution_pointer_tail", lambda *a, **k: "")
    before, _ = _events(_post(chat, route, "I'm breastfeeding. Can I take Nerve Pulse?"))
    monkeypatch.setattr(chat, "_caution_pointer_tail", real)
    assert text == before, (text, before)
    assert _no_part_of_a_pointer(text), text
    assert text.count(_warning(chat)) == 1
    assert text.rstrip().endswith("\n\n".join(al.CONTACT_LINES)), text


def _no_part_of_a_pointer(text):
    return not any(x in text for x in ("has a caution about:", "\u2022", cs.POINTER_CLOSE))


def test_a_child_gets_no_pointer(chat):
    chat._model[0] = "Keep a steady bedtime."
    text, _ = _events(_post(chat, "chat", "My 6 year old can't sleep. Is Nerve Pulse ok for him?"))
    assert _no_part_of_a_pointer(text), text


@pytest.mark.parametrize("q", ["My 6 year old can't sleep. Is Nerve Pulse ok for him?",
                               "I'm breastfeeding. Can I take Nerve Pulse?"])
def test_under_the_gate_code_writes_no_pointer_at_all(chat, q):
    """Not even one a later pass would cut: its bullets would be left behind."""
    with chat.app.test_request_context():
        assert chat._caution_pointer_tail(q, "Keep a steady bedtime.") == ""
        assert chat._caution_pointer_tail("What is Nerve Pulse good for?", "Keep a steady bedtime.")


def test_a_failure_never_breaks_the_answer(chat, monkeypatch):
    monkeypatch.setattr(chat._caution_subjects, "pointer", lambda *a: 1 / 0)
    text, _ = _events(_post(chat, "chat", Q))
    assert MODEL in text and "has a caution about:" not in text


# ── the product page ─────────────────────────────────────────────────────────
def _caution_row(app, slug):
    d = app.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    return [s for s in d["sections"] if s["id"] == "caution"]


def test_the_caution_row_previews_its_subjects_and_stays_collapsed(appmod):  # noqa: F811
    row, = _caution_row(appmod, SLUG)
    assert row["teaser"] == ("Antidepressants, blood thinners, pregnancy or breastfeeding, seizures, "
                             "blood sugar or diabetes, surgery, children")
    assert row["default_open"] is False and row["body"] == _warning(appmod)


def test_a_caution_with_no_subject_has_no_preview(appmod):  # noqa: F811
    row, = _caution_row(appmod, "phytolacca-americana-oil-roll-on")
    assert "teaser" not in row


def test_the_page_shows_the_preview_as_the_row_s_subtitle():
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "static/begin-product.html").read_text()
    sw = src[src.index("switch(sec.id){\n          case 'description': teaser"):]
    sw = sw[:sw.index("btn.appendChild(teaser);")]
    assert "default:            teaser.textContent = (typeof sec.teaser === 'string') ? sec.teaser : '';" in sw
    assert "teaser.className = 'acc-teaser';" in src            # the subtitle style the other rows use
    assert json.dumps("Tell others how it worked for you")[1:-1] in sw


# ── round 2 ───────────────────────────────────────────────────────────────────
def _tail(app, q, a):
    with app.app.test_request_context():
        return app._caution_pointer_tail(q, a)


def _p(app, slug):
    p = app._PRODUCTS["products"][slug]
    return cs.pointer(p["name"], p["warning"])


LZ, SS, VI = "Lens-Zyme Brunescense Buster", "Stone Solvent", "Vitality"


def _both(app, *slugs):
    return "".join("\n\n" + _p(app, s) for s in slugs)


def test_a_shared_caution_quoted_bare_covers_nobody_however_it_is_labelled(chat):
    """Round 2 found a new mislabel for every rule that guessed from labels. A caution text
    several products share now covers none of them unless code wrote it under its lead."""
    p = chat._PRODUCTS["products"]
    w = p["stone-solvent"]["warning"]
    assert p["lens-zyme"]["warning"].strip() == w.strip()
    q = f"{LZ} or {SS}?"
    for answer in (f"Caution: {w}", f"{SS} caution: {w}", f"Caution: {w} That is for {SS}.",
                   f"{LZ} caution (not {SS}): {w}", f"{SS} is gentle. {VI} caution (excerpt): {w}",
                   f"{SS}: {w}\n\n{LZ}: {w}"):
        assert _tail(chat, q, "Both are fine.\n\n" + answer) == _both(chat, "lens-zyme", "stone-solvent"), answer
    assert _tail(chat, f"{LZ} or Nerve Pulse?", f"Caution: {w} That is for {SS}.") == _both(
        chat, "lens-zyme", SLUG)


def test_a_caution_code_wrote_under_its_lead_covers_exactly_that_product(chat):
    p = chat._PRODUCTS["products"]
    lead = chat._PRE_TERMS_CAUTION_LEAD
    q = f"{LZ} or {SS}?"
    one = "\n\n" + lead.format(name=SS) + "\n\n" + p["stone-solvent"]["warning"]
    two = one + "\n\n" + lead.format(name=LZ) + "\n\n" + p["lens-zyme"]["warning"]
    assert _tail(chat, q, "Fine." + one) == _both(chat, "lens-zyme")
    assert _tail(chat, q, "Fine." + two) == ""
    # A lead for the other product does not cover this one.
    wrong = "\n\n" + lead.format(name=LZ) + "\n\n" + p["stone-solvent"]["warning"]
    assert _tail(chat, q, "Fine." + wrong) == _both(chat, "stone-solvent")


def test_a_short_caution_inside_a_longer_one_keeps_its_pointer(chat):
    p = chat._PRODUCTS["products"]
    assert " ".join(p["lens-zyme"]["warning"].split()) in " ".join(p["vitality"]["warning"].split())
    q = f"{LZ} or {VI}?"
    for answer in (f"{VI}.\n\n" + p["vitality"]["warning"],
                   f"{VI}: " + p["vitality"]["warning"] + f"\n\nAgain, for {VI}: " + p["vitality"]["warning"],
                   f"{LZ} caution: " + p["lens-zyme"]["warning"] + f"\n\n{VI} caution: " + p["vitality"]["warning"]):
        assert _tail(chat, q, answer) == _both(chat, "lens-zyme"), answer


def test_a_lone_product_s_unique_caution_quoted_anywhere_covers_it(chat):
    assert sum(" ".join(_warning(chat).split()) in " ".join(str(x.get("warning") or "").split())
               for x in chat._PRODUCTS["products"].values()) == 1
    assert _tail(chat, Q, "Caution: " + _warning(chat)) == ""


def test_one_gate_line_quoted_in_an_ungated_answer_keeps_the_pointer(chat):
    for line in (*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES):
        assert _tail(chat, Q, MODEL + "\n\n" + line) == "\n\n" + _pointer(chat), line
    # The gate decides, never the words: the whole fixed block quoted is still no gate.
    block = "\n\n".join((*al.NURSING_LINES, al.AGE_WEIGHT_LINE, *al.CONTACT_LINES))
    assert _tail(chat, Q, MODEL + "\n\n" + block) == "\n\n" + _pointer(chat)


def test_a_caution_or_pointer_quoted_with_markdown_is_still_found(chat):
    w = _warning(chat)
    bold = w.replace("St. John's wort", "**St. John's wort**", 1)
    assert bold != w and _tail(chat, Q, MODEL + "\n\n> " + bold) == ""
    assert _tail(chat, Q, MODEL + "\n\n" + _pointer(chat).replace("Antidepressants", "**Antidepressants**")) == ""



def test_a_failure_with_a_closed_log_still_never_breaks_the_answer(chat, monkeypatch):
    import builtins
    monkeypatch.setattr(chat._caution_subjects, "pointer", lambda *a: 1 / 0)
    monkeypatch.setattr(builtins, "print", lambda *a, **k: 1 / 0)
    with chat.app.test_request_context():
        assert chat._caution_pointer_tail(Q, MODEL) == ""
