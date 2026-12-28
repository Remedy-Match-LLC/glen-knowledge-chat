"""Infoceutical product pages show no "What this does" intro until replacement wording lands
(Glen, card #1301, 2026-12-28). The page stays up and buyable, and the saved drafts stay."""
import json
import pathlib
import shutil
import sqlite3
import subprocess

import pytest

import app
from dashboard import sales_pages as sp

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRODUCTS = json.loads((ROOT / "data/products.json").read_text())["products"]
ACTIVE = [s for s, p in PRODUCTS.items()
          if "infoceutical" in (p.get("name") or "").lower() and not p.get("inactive")]
AI_INTRO = "MB 4 carries encoded field information."
CARD_INTRO = "Card intro sentence"


@pytest.fixture
def drafts(monkeypatch):
    """The section writer is on, every page has a saved intro draft, and the page is a draft."""
    state = {"state": "draft"}
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", True)
    monkeypatch.setattr(sp, "get_section", lambda cx, slug, sec: AI_INTRO if sec == "intro" else None)
    monkeypatch.setattr(sp, "get_page", lambda cx, slug: dict(state))
    monkeypatch.setattr(app, "_product_card", lambda p: {"description": f"{CARD_INTRO}. More."})
    return state


def page(slug):
    return app.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()


def ids(d):
    return [s["id"] for s in d["sections"]]


def test_every_active_infoceutical_is_held():
    assert len(ACTIVE) == 83
    assert all(app._intro_held(PRODUCTS[s]) for s in ACTIVE)
    assert not any(app._intro_held(p) for s, p in PRODUCTS.items() if s not in ACTIVE
                   and not p.get("inactive"))


@pytest.mark.parametrize("slug", ["mb4-cch", "night", "source"])
def test_held_page_has_no_intro_and_stays_buyable(drafts, slug):
    d = page(slug)
    assert "intro" not in ids(d)
    text = json.dumps(d)
    assert AI_INTRO not in text and CARD_INTRO not in text
    assert "cta" in ids(d) and "description" in ids(d)
    buy = app.app.test_client().get(f"/begin/product-data/{slug}").get_json()
    assert buy["price_cents"] and "intro" not in buy


def test_held_without_the_section_writer(monkeypatch):
    """With drafts off, the intro would be the generated card's first sentence."""
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", False)
    monkeypatch.setattr(app, "_product_card", lambda p: {"description": f"{CARD_INTRO}. More."})
    d = page("mb4-cch")
    assert "intro" not in ids(d) and CARD_INTRO not in json.dumps(d) and "cta" in ids(d)


def test_other_products_keep_their_intro(drafts):
    intro = next(s for s in page("pollen-power")["sections"] if s["id"] == "intro")
    assert intro["body"] == AI_INTRO and intro["ai"] == "cached"


def test_only_glens_written_intro_shows_even_on_an_approved_page(drafts, monkeypatch):
    # A sales page marked approved hides its intro too: rejuv and ed15-pancreas-driver- are
    # (card #1301, coordinator ruling 2026-12-28).
    drafts["state"] = "approved"
    assert "intro" not in ids(page("night")) and AI_INTRO not in json.dumps(page("night"))
    drafts["state"] = "draft"
    # So does a pinned intro, and an intro in page_text.
    rec = app._PRODUCTS["products"]["night"]
    monkeypatch.setitem(rec, "copy_pinned", ["directions", "intro"])
    monkeypatch.setitem(rec, "intro", "Glen's intro.")
    assert next(s for s in page("night")["sections"] if s["id"] == "intro")["body"] == "Glen's intro."
    monkeypatch.setitem(rec, "copy_pinned", ["directions"])
    monkeypatch.setitem(rec, "page_text", {"intro": "Glen's page intro."})
    assert next(s for s in page("night")["sections"] if s["id"] == "intro")["body"] == "Glen's page intro."


def test_no_draft_served_or_written_by_direct_request(drafts):
    c = app.app.test_client()
    assert c.get("/begin/product-page-gen/mb4-cch/intro").status_code == 404
    r = c.get("/begin/product-page-gen/pollen-power/intro")
    assert r.status_code == 200 and AI_INTRO in r.get_data(as_text=True)


def test_the_page_never_reads_a_section_by_position():
    """Nothing in the page takes sections[0] or any other index as the intro."""
    import re
    html = (ROOT / "static/begin-product.html").read_text()
    assert not re.search(r"sections\s*\[\s*\d", html)
    assert not re.search(r"secs\s*\[\s*\d", html)


def test_availability_is_what_it_was_before_the_hold(drafts, monkeypatch):
    """Everything the page reads to sell the product is unchanged; only the intro went."""
    held = page("mb4-cch")
    monkeypatch.setattr(app, "_intro_held", lambda p: False)
    before = page("mb4-cch")
    assert {k: v for k, v in held.items() if k != "sections"} == \
        {k: v for k, v in before.items() if k != "sections"}
    assert held["sections"] == [s for s in before["sections"] if s["id"] != "intro"]
    assert ids(before)[0] == "intro"
    for k in ("waitlist_only", "out_of_stock_line", "enquiry", "pickup_only_line"):
        assert not held.get(k), k


def test_the_held_product_goes_into_a_basket(monkeypatch, tmp_path):
    from dashboard import cart_store as CS
    path = str(tmp_path / "log.db")
    monkeypatch.setattr(app, "LOG_DB", path)
    monkeypatch.setattr(app, "_PORTAL_CART_ENABLED", True)
    cx = sqlite3.connect(path)
    CS.init_cart_tables(cx)
    cx.close()
    r = app.app.test_client().post("/api/cart/add", json={"slug": "mb4-cch", "qty": 1})
    body = r.get_json()
    assert r.status_code == 200 and body["ok"] is True
    assert [(i["slug"], i["available"]) for i in body["items"]] == [("mb4-cch", True)]


RENDER = r"""
var all = [];
function el(tag){
  var e = {tag: tag, id: '', children: [], className: '', textContent: '', innerHTML: '',
    style: {}, attrs: {}, listeners: {}, href: '', src: '', alt: '', title: '',
    classList: {add: function(){}, remove: function(){}, toggle: function(){},
                contains: function(){ return false; }},
    setAttribute: function(k, v){ this.attrs[k] = String(v); },
    getAttribute: function(k){ return this.attrs[k]; },
    appendChild: function(c){ c.parentNode = this; this.children.push(c); return c; },
    insertBefore: function(c){ c.parentNode = this; this.children.push(c); return c; },
    addEventListener: function(t, fn){ this.listeners[t] = fn; },
    querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
  all.push(e);
  return e;
}
var absent = {'buy-actions': 1, 'view-cart-style': 1, 'sp-includes': 1};
var document = {
  title: '', head: el('head'),
  createElement: el, createTextNode: function(t){ return el('#text'); },
  createDocumentFragment: function(){ return el('#frag'); },
  getElementById: function(id){
    for (var i = 0; i < all.length; i++) if (all[i].id === id) return all[i];
    if (absent[id]) return null;
    var e = el('div'); e.id = id; e.parentNode = el('div'); return e;
  },
  querySelector: function(){ return el('div'); }, querySelectorAll: function(){ return []; }};
var window = {location: {origin: '', hash: '', pathname: '/begin/product/' + SLUG}};
var location = window.location;
function fetch(){ return new Promise(function(){}); }
function setInterval(){ return 0; }
function setTimeout(){ return 0; }
var BASE = '', slug = SLUG, CART_ENABLED = true, CART_PAGE_ENABLED = false;
function show(){} function hide(){} function rememberOpen(){} function streamSection(){}
function stub(){ return el('div'); }
var renderDescriptionBody = stub, renderVideoBody = stub, renderIngredientsBody = stub,
    renderComparisonBody = stub, renderResearchBody = stub, renderReviewsBody = stub,
    renderImagesBody = stub, renderRelatedBody = stub, renderSynergistsBody = stub,
    renderCtaBody = stub;
INTRO
BLOCK
renderProduct(DATA);
var box = document.getElementById('sp-sections');
function find(n, f){ if (f(n)) return n; for (var i = 0; i < (n.children || []).length; i++){
  var r = find(n.children[i], f); if (r) return r; } return null; }
var buy = find(box, function(n){ return n.id === 'buy-actions'; });
console.log(JSON.stringify({
  secs: box.children.map(function(c){ return c.attrs['data-sec'] || c.id || c.tag; }),
  order: buy && buy.children.filter(function(c){ return c.tag === 'a'; }).map(function(c){
    return [c.textContent, c.href]; }),
  cart: buy && buy.children.filter(function(c){ return c.attrs['data-cart-add']; }).map(function(c){
    return [c.textContent, c.attrs['data-cart-add']]; })}));
"""


def render(data, slug, monkeypatch):
    """Run the served page's own renderer (renderProduct and everything it calls) under node."""
    if not shutil.which("node"):
        pytest.skip("node not installed")
    monkeypatch.setattr(app, "_PORTAL_CART_ENABLED", True)
    html = app.app.test_client().get(f"/begin/product/{slug}").get_data(as_text=True)
    start = html.index("    function buildSectionBody(")
    end = html.index("    // A link ending #caution")
    js = (RENDER.replace("SLUG", json.dumps(slug)).replace("DATA", json.dumps(data))
          .replace("INTRO", html[html.index("    function renderIntroBody("):
                                 html.index("    function renderDescriptionBody(")])
          .replace("BLOCK", html[start:end]))
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_page_renders_without_an_intro_and_can_be_bought(drafts, monkeypatch):
    d = page("mb4-cch")
    got = render(d, "mb4-cch", monkeypatch)
    assert "intro" not in got["secs"] and "buy-actions" in got["secs"]
    # The first child is the "Generated from Dr. Glen's knowledge base" line.
    assert got["secs"] == ["p"] + [("buy-actions" if s == "cta" else s) for s in ids(d)]
    assert got["order"] == [["Order", "/begin/buy/mb4-cch"]]
    assert got["cart"] == [["Add to cart", "mb4-cch"]]
    # The harness sees an intro when one is served.
    monkeypatch.setattr(app, "_intro_held", lambda p: False)
    assert render(page("mb4-cch"), "mb4-cch", monkeypatch)["secs"][:2] == ["p", "intro"]
