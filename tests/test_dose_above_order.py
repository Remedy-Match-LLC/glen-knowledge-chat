"""The dose above Order (Glen, 2026-12-30): "show the dose on the page, not just in the
caution panel."

A record opts in with `dose_visible: true`. Its `directions` then show in a line directly
above the Order button, open with no click. Every other record's page data is unchanged.
Sustain, Vital Energy Be and Rise & Shine opt in. Their approved wording (card 1832) is
tested in test_card_1832_sacramental_lines.py.
"""
import importlib
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPTED = ("sustain", "vital-energy-be", "rise--shine")
KEY = "dose_above_order"


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    # The generated card is a model call. Stubbed, so every page loads in milliseconds
    # and the same way twice.
    monkeypatch.setattr(a, "_product_card", lambda p: {})
    monkeypatch.setattr(a, "_product_how", lambda p: "")
    return a


def _page(a, slug):
    r = a.app.test_client().get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200 and r.is_json
    d = r.get_json()
    assert isinstance(d["sections"], list) and d["sections"]
    return d


def _catalog():
    return json.loads((ROOT / "data" / "products.json").read_text())["products"]


# ── Server ─────────────────────────────────────────────────────────────────────

def test_only_the_three_opt_in():
    cat = _catalog()
    assert sorted(s for s, p in cat.items() if p.get("dose_visible") is True) == sorted(OPTED)
    # Their approved wording (card 1832) is asserted word for word in
    # test_card_1832_sacramental_lines.py.


def test_opted_product_passes_the_field_through(appmod, monkeypatch):
    rec = appmod._PRODUCTS["products"]["sustain"]
    monkeypatch.setitem(rec, "directions", "Take one scoop daily.")
    # Sustain's own label (card 1832) is taken off to test the unlabelled record.
    monkeypatch.delitem(rec, "directions_label", raising=False)
    assert _page(appmod, "sustain")[KEY] == {"directions": "Take one scoop daily."}
    monkeypatch.setitem(rec, "directions_label", "Directions: ")
    assert _page(appmod, "sustain")[KEY] == {"directions": "Take one scoop daily.",
                                             "directions_label": "Directions: "}


def test_empty_directions_send_an_empty_field(appmod, monkeypatch):
    for s in OPTED:
        monkeypatch.setitem(appmod._PRODUCTS["products"][s], "directions", "")
        monkeypatch.delitem(appmod._PRODUCTS["products"][s], "directions_label",
                            raising=False)
        assert _page(appmod, s)[KEY] == {"directions": ""}, s


@pytest.mark.parametrize("val", [False, "true", 1, None])
def test_only_a_literal_true_opts_in(appmod, monkeypatch, val):
    rec = appmod._PRODUCTS["products"]["sustain"]
    monkeypatch.setitem(rec, "directions", "Take one scoop daily.")
    monkeypatch.setitem(rec, "dose_visible", val)
    assert KEY not in _page(appmod, "sustain")


def test_product_with_directions_but_no_opt_in_gets_no_field(appmod):
    cat = appmod._PRODUCTS["products"]
    withdirs = [s for s, p in cat.items()
                if (p.get("directions") or "").strip() and p.get("dose_visible") is not True]
    assert len(withdirs) > 100
    d = _page(appmod, "dental-powder")
    assert "dental-powder" in withdirs and KEY not in d
    # The What's inside slot still carries its directions.
    ing = next(s for s in d["sections"] if s["id"] == "ingredients")
    assert ing["body"]["directions"]


def test_opting_in_adds_exactly_one_key(appmod, monkeypatch):
    """For a product with directions, turning the flag on changes nothing in the page data
    but the one new key. So a page without the flag is byte for byte what it was."""
    slug = "dental-powder"
    before = _page(appmod, slug)
    monkeypatch.setitem(appmod._PRODUCTS["products"][slug], "dose_visible", True)
    after = _page(appmod, slug)
    extra = after.pop(KEY)
    assert extra["directions"] == appmod._PRODUCTS["products"][slug]["directions"]
    assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)


def test_every_other_product_is_unchanged(appmod, monkeypatch):
    """Every product but the three: no new key, and opting it in would add only that key.
    So the rest of each page's data is exactly what the route served before."""
    cat = appmod._PRODUCTS["products"]
    others = [s for s in cat if s not in OPTED and not s.startswith("_")]
    assert len(others) > 500
    c = appmod.app.test_client()
    seen = 0
    for s in others:
        r = c.get(f"/begin/product-page-data/{s}")
        if r.status_code != 200:
            continue
        # A retired slug serves its survivor's record, so the flag goes on that one.
        tgt = appmod._superseded(s)
        if tgt in OPTED:
            continue
        seen += 1
        before = r.get_data()
        assert KEY not in r.get_json(), s
        monkeypatch.setitem(cat[tgt], "dose_visible", True)
        after = c.get(f"/begin/product-page-data/{s}").get_json()
        monkeypatch.delitem(cat[tgt], "dose_visible")
        assert after.pop(KEY)["directions"] == str(cat[tgt].get("directions") or ""), s
        assert json.dumps(after, sort_keys=True) == json.dumps(json.loads(before),
                                                               sort_keys=True), s
        # Unflagged again, the bytes match the first response.
        assert c.get(f"/begin/product-page-data/{s}").get_data() == before, s
    assert seen > 500


# ── The page's own JS, run in node with a tiny DOM ─────────────────────────────

_DOM = r"""
function node(t){return {tag:t,kids:[],attrs:{},className:'',id:'',textContent:'',
  style:{},hidden:false,
  setAttribute:function(k,v){this.attrs[k]=v},appendChild:function(c){this.kids.push(c)}}}
var document={createElement:function(t){return node(t)},
  createTextNode:function(x){return {tag:'#text',text:x}}};
function flat(n){ if(n.tag==='#text') return n.text;
  return (n.textContent||'') + n.kids.map(flat).join(''); }
// Every accordion is collapsed; its body is a kid of the accordion node.
function buildAccordion(sec){ var a=node('div'); a.className='sp-accordion collapsed';
  a.secId=sec.id; return a; }
"""


def _src():
    return (ROOT / "static" / "begin-product.html").read_text()


def _fn(src, start, end):
    s = src[src.index(start):]
    return s[:s.index(end)]


def _node(js, *args):
    if not shutil.which("node"):
        pytest.skip("node not installed")
    r = subprocess.run(["node", "-e", js, *args], capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def _render(data):
    """Run the page's real section loop, renderDoseLine and buildCtaBlock, and report the
    container's top-level children in order."""
    src = _src()
    js = (_DOM
          + _fn(src, "function renderDoseLine", "// ── Build persistent CTA block")
          + _fn(src, "function buildCtaBlock", "function renderIncludes")
          + r"""
    var data = JSON.parse(process.argv[1]);
    var container = node('div'); var openSet = [], ctaUrl = '/begin/buy/x';
    var mironAssets = [], mironStory = [];
    """
          + _fn(src, "(data.sections || []).forEach(function(sec){", "renderFounding(data);")
          + r"""
    console.log(JSON.stringify(container.kids.map(function(k){
      return {cls:k.className, id:k.id, text:flat(k), hidden:!!k.hidden,
              display:(k.style||{}).display||''};
    })));
    """)
    return _node(js, json.dumps(data))


def _data(appmod, slug, monkeypatch, directions=None, label=None):
    rec = appmod._PRODUCTS["products"][slug]
    if directions is not None:
        monkeypatch.setitem(rec, "directions", directions)
    if label is not None:
        monkeypatch.setitem(rec, "directions_label", label)
    else:
        # An unlabelled record, whatever the live one carries (card 1832).
        monkeypatch.delitem(rec, "directions_label", raising=False)
    return _page(appmod, slug)


def test_line_is_visible_directly_above_order(appmod, monkeypatch):
    d = _data(appmod, "sustain", monkeypatch, directions="Take one scoop daily.")
    kids = _render(d)
    i = next(n for n, k in enumerate(kids) if k["cls"] == "sp-cta-wrap")
    dose = kids[i - 1]
    assert dose["id"] == "sp-dose" and dose["cls"] == "sp-dose-wrap"
    assert dose["text"] == "Suggested use: Take one scoop daily."
    # A top-level block of the page, never inside a collapsed accordion, and not hidden.
    assert "accordion" not in dose["cls"] and not dose["hidden"] and dose["display"] == ""
    assert sum(1 for k in kids if k["id"] == "sp-dose") == 1
    # The line is not inside any section: no accordion carries the text.
    assert all("Take one scoop" not in k["text"] for k in kids if "accordion" in k["cls"])


def test_line_uses_the_records_own_label(appmod, monkeypatch):
    d = _data(appmod, "sustain", monkeypatch, directions="Take one scoop daily.",
              label="Directions: ")
    dose = next(k for k in _render(d) if k["id"] == "sp-dose")
    assert dose["text"] == "Directions: Take one scoop daily."


@pytest.mark.parametrize("label,shown", [
    ("", "Suggested use: "),
    ("   ", "Suggested use: "),
    ("Directions:", "Directions: "),
    ("Directions: ", "Directions: "),
    ("  Directions:   ", "Directions: "),
])
def test_label_is_never_blank_and_joins_with_one_space(appmod, monkeypatch, label, shown):
    d = _data(appmod, "sustain", monkeypatch, directions="Take one scoop daily.",
              label=label)
    dose = next(k for k in _render(d) if k["id"] == "sp-dose")
    assert dose["text"] == shown + "Take one scoop daily."


def test_no_line_when_directions_are_empty(appmod, monkeypatch):
    for s in OPTED:
        monkeypatch.setitem(appmod._PRODUCTS["products"][s], "directions", "")
        kids = _render(_page(appmod, s))
        assert not any(k["id"] == "sp-dose" for k in kids), s
        assert any(k["cls"] == "sp-cta-wrap" for k in kids), s


def test_no_line_for_a_product_that_does_not_opt_in(appmod):
    d = _page(appmod, "dental-powder")
    assert next(s for s in d["sections"] if s["id"] == "ingredients")["body"]["directions"]
    kids = _render(d)
    assert not any(k["id"] == "sp-dose" for k in kids)
    assert any(k["cls"] == "sp-cta-wrap" for k in kids)


def test_whats_inside_still_prints_directions(appmod, monkeypatch):
    d = _data(appmod, "sustain", monkeypatch, directions="Take one scoop daily.")
    body = next(s for s in d["sections"] if s["id"] == "ingredients")["body"]
    fn = _fn(_src(), "function renderIngredientsBody", "function renderComparisonBody")
    js = _DOM + fn + r"""
    var w=renderIngredientsBody(JSON.parse(process.argv[1]));
    console.log(JSON.stringify(w.kids.filter(function(k){
      return k.className==='sp-ing-directions'}).map(flat)));
    """
    assert _node(js, json.dumps(body)) == ["Suggested use: Take one scoop daily."]
