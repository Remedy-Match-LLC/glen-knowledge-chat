"""A model's own reply ("I'm unable to write compliant copy") is never served as product text.

Found in production 2026-12-16 on about 60 saved texts. The openings below are real ones.
"""
import json
import types

import pytest

from dashboard import product_content as pc
from dashboard.model_reply import is_model_reply

REPLIES = [
    "I appreciate you sharing this material, but I'm unable to write compliant copy for this product as presented.",
    "I appreciate you sharing this material, but I’m unable to write compliant copy for this product.",
    "I cannot write this copy in the requested voice and format.",
    "I notice the page copy provided contains only the product name, price, and ingredient list, with no "
    "descriptive copy explaining what this formula supports.",
    "I appreciate your trust in this formula, and I want to be direct: the page copy you've provided contains "
    "language that doesn't align with dietary supplement regulations.",
    "You've shared the ingredient list, but the page copy appears incomplete, it cuts off mid-sentence.",
    "I need the product description for Miracle Tree to write accurate, grounded copy. Please provide the details.",
    "I'd be happy to write sales-page copy for ES3, but I need more information about how this product works. "
    "Could you please provide:",
    "I appreciate you sharing this, but I need to let you know: this isn't a Functional Formulation product.",
    "This is not a dietary supplement product and cannot be described using structure-function language.",
    "I appreciate your interest in ET16, though I need to be direct with you: the supplied material describes "
    "this product using other frameworks.",
    "I'm sorry, but I can't assist with that request.",
    "I can't help with this one.",
    "I'm not comfortable writing this copy.",
    "I must decline to write this.",
    "I can\u2019t write marketing text for this supplement.",
    "The page copy does not include enough detail to write a How it works section.",
    "No product description was provided. Please paste it and I'll write the copy.",
    "I apologize, but this request falls outside what I can do.",
    "\n\n**I appreciate you sharing this, but I need to be direct: this is a hat.**",
    "I don't have sufficient product page copy to create accurate content for Scar Soft Drink.",
]
COPY = [
    "I appreciate how frustrating it can feel when you're seeking support for your body's natural renewal.",
    "I appreciate that you're looking for support in managing your exposure to environmental substances.",
    "I appreciate your situation. Many people feel the effects of oxidative stress throughout their body.",
    "L-Carnosine is a naturally occurring dipeptide powder supplied in a 30-gram violet glass bottle.",
    "The page copy notes that C15 has become increasingly scarce in contemporary diets.",
    "Bone Builder supplies the exact mineral form your body uses to make bone.",
    "If you cannot tolerate dairy, the minerals here give your body what it needs to build bone.",
    "You know that feeling when you need more energy. The formula provides B vitamins.",
    "Please provide the delivery address at checkout.",
    "Please share the full ingredient list with your doctor before taking this supplement.",
    "Have you caught yourself thinking, I'm unable to focus the way I used to?",
    "'I can't find anything to help with my dry eyes', you are not alone.",
    "Many people tell me, 'I need more energy to provide for my family.'",
    "I formulated this because I cannot recommend what most stores offer.",
    "I want to be transparent: this formula contains soy.",
    "We cannot describe every use here. I can't recommend it highly enough.",
    "", None,
]


@pytest.mark.parametrize("text", REPLIES)
def test_a_reply_is_recognised(text):
    assert is_model_reply(text)


@pytest.mark.parametrize("text", COPY)
def test_ordinary_copy_is_kept(text):
    assert not is_model_reply(text)


def test_a_saved_reply_is_blanked_and_not_asked_for_again(monkeypatch):
    saved = {"how_it_works": {"text": REPLIES[0]}, "learn_more": {"markdown": REPLIES[2]},
             "card": {"description": REPLIES[9], "ingredients": ["Zinc 5 mg"], "benefits": ["Supports calm", REPLIES[0]]}}
    monkeypatch.setattr(pc, "_cache_get", lambda s, k: {"content": saved[k], "sources": [], "generated_at": "2026-01-01"})

    def boom(*a, **k):
        raise AssertionError("a saved reply must not start a new generation")
    monkeypatch.setattr(pc, "_page_text", boom)
    p = {"slug": "x", "name": "X"}
    assert pc.get_or_generate(p, "how_it_works")["content"] == {"text": ""}
    assert pc.get_or_generate(p, "learn_more")["content"] == {"markdown": ""}
    assert pc.get_or_generate(p, "card")["content"] == {
        "description": "", "ingredients": ["Zinc 5 mg"], "benefits": ["Supports calm"]}
    assert saved["how_it_works"]["text"] == REPLIES[0]      # the saved row is not edited


def test_a_new_reply_is_saved_but_not_returned(monkeypatch):
    put = []
    monkeypatch.setattr(pc, "_cache_get", lambda s, k: None)
    monkeypatch.setattr(pc, "_cache_put", lambda *a: put.append(a))
    monkeypatch.setattr(pc, "_page_text", lambda p: {"text": "X. Price: $70."})
    monkeypatch.setattr(pc, "_generate_how_it_works", lambda p, page: {"text": REPLIES[3]})
    assert pc.get_or_generate({"slug": "x", "name": "X"}, "how_it_works")["content"] == {"text": ""}
    assert put[0][2] == {"text": REPLIES[3]}


@pytest.fixture
def site(tmp_path, monkeypatch):
    import app
    from dashboard import sales_pages as sp
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", True)
    monkeypatch.setattr(app, "_product_card", lambda p: {})
    monkeypatch.setattr(app, "_product_how", lambda p: "")
    return app, sp, app.app.test_client()


SLUG = "free-and-easy"      # intro, description and research are not pinned


def _save(app, sp, section, text):
    with app.db.connect(app.LOG_DB) as cx:
        sp.upsert_section(cx, SLUG, section, text)


def _section(client, sid):
    return next(s for s in client.get(f"/begin/product-page-data/{SLUG}").get_json()["sections"] if s["id"] == sid)


def test_the_product_page_hides_a_saved_reply(site):
    app, sp, client = site
    _save(app, sp, "intro", REPLIES[6])
    _save(app, sp, "research", REPLIES[7])
    _save(app, sp, "description", "Nine botanicals for an easy flow.")
    intro, research = _section(client, "intro"), _section(client, "research")
    assert "I need the product description" not in json.dumps(intro) and "ai" not in intro
    assert research["body"]["how_it_works"] == "" and "ai" not in research
    assert _section(client, "description")["body"] == "Nine botanicals for an easy flow."


def _tokens(client, section):
    raw = client.get(f"/begin/product-page-gen/{SLUG}/{section}").get_data(as_text=True)
    ev = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ")]
    assert ev[-1].get("done")
    return "".join(e.get("token", "") for e in ev)


def test_the_stream_never_sends_a_saved_reply(site):
    app, sp, client = site
    _save(app, sp, "intro", REPLIES[6])
    assert _tokens(client, "intro") == ""


@pytest.mark.parametrize("text, shown", [
    (REPLIES[0] + " Here is why. " + "The page describes outcomes outside the rules. " * 12, False),
    (REPLIES[6], False),
    ("\n\n" + "I appreciate you sharing this, but I need to be direct: this is a hat. " * 11, False),
    ("This product has a long story behind it, told over many years. " * 6 + REPLIES[0], False),
    ("Short copy for a calm day.", True),
    ("Nine botanicals work together to support an easy flow through the day. " * 9, True),
])
def test_a_new_text_is_streamed_only_when_it_is_copy(site, monkeypatch, text, shown):
    app, sp, client = site

    class _Stream:
        text_stream = [text[i:i + 7] for i in range(0, len(text), 7)]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(app, "_cl", types.SimpleNamespace(
        messages=types.SimpleNamespace(stream=lambda **k: _Stream())))
    assert _tokens(client, "intro") == (text if shown else "")
    with app.db.connect(app.LOG_DB) as cx:
        assert sp.get_section(cx, SLUG, "intro") == text.strip()   # kept, so it is not asked for again


def test_the_learn_page_hides_a_saved_reply(site, monkeypatch):
    app, sp, client = site
    monkeypatch.setattr(pc, "_cache_get", lambda s, k: {"content": {"markdown": REPLIES[0]}, "sources": [],
                                                        "generated_at": "2026-01-01"})
    assert client.get("/begin/learn-data/shark-essence").get_json()["markdown"] == ""


@pytest.mark.parametrize("how, pending, made", [("", True, True), ("", False, False), ("Text.", False, True)])
def test_a_pending_research_section_has_somewhere_to_stream(how, pending, made):
    """The page starts a stream only when it finds the paragraph (blind review: a hidden
    reply left about 50 research sections empty for good)."""
    import pathlib
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("node not installed")
    page = pathlib.Path(pc.__file__).parent.parent.joinpath("static/begin-product.html").read_text()
    start = page.index("    function renderResearchBody(")
    fn = page[start:page.index("\n    }\n", start) + 7]
    js = """
      var made = 0, slug = 'x';
      function el(){ return {setAttribute:function(k){ if (k === 'data-ai-text') made++; }, appendChild:function(){}}; }
      var document = {createDocumentFragment: el, createElement: el, createTextNode: el};
    """ + fn + f"renderResearchBody({{how_it_works: {json.dumps(how)}}}, {json.dumps(pending)}); console.log(made);"
    assert subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip() == str(int(made))
    assert "renderResearchBody(sec.body, sec.ai === 'pending')" in page
