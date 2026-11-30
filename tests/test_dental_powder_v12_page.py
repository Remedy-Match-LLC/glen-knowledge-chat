"""Dental Powder's v12 store page text, Glen 2026-11-29 platform tab: "yes" to putting
marketing's v12 Dental Powder text live.

Copy: marketing/04 Copy/dental-powder-v12-page-2026-11-29/change.md (v4). Each section
is checked word for word against the real routes, and the page's own JS is run in node
for the two lines it labels or breaks.
"""
import importlib
import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SLUG = "dental-powder"

INTRO_LINES = [
    "Dental Powder is a leave-in tooth powder built on nanocrystalline hydroxyapatite, "
    "the mineral that makes up tooth enamel.",
    "Each scoop also carries L-arginine and zinc with vitamin D3.",
    "Plant extracts and monk fruit round out the formula.",
    "Brush with one scoop on a damp toothbrush and leave it in, or as guided.",
    "One 30 g jar holds about 300 scoops.",
]
INGREDIENTS = [
    ("Hydroxyapatite, nanocrystalline (synthetic)", "56.1 mg"),
    ("L-arginine", "15 mg"),
    ("Peppermint 10:1 (Mentha piperita)", "5 mg"),
    ("Galla chinensis (Wu Bei Zi)", "5 mg"),
    ("Potassium nitrate", "5 mg"),
    ("Mogroside V (monk fruit), 50%", "4 mg"),
    ("Zinc malate", "2.5 mg (zinc 0.8 mg)"),
    ("Clove, organic", "2 mg"),
    ("Neem, azadirachtin 30%", "2 mg"),
    ("Magnolol and honokiol (magnolia), 98%", "1.5 mg"),
    ("Bamboo silica (Bambusa arundinacea), 70%", "1.5 mg"),
    ("Vitamin D3", "200 IU (from 0.4 mg of a 500,000 IU/g premix)"),
]
DIRECTIONS = ("Sacramental Healing use: Brush with one scoop (100 mg) on a damp toothbrush. "
              "Do not rinse, or as guided.")
CAUTION_LINES = [
    "Contains L-arginine.",
    "Do not apply directly to an active cold sore.",
    "Do not use if you are pregnant or breastfeeding.",
    "Keep out of reach of children.",
    "If you are allergic to clove or magnolia, please do not use it.",
]
GONE = ("warfarin", "vitamin k", "k2", "frankincense", "myrrh", "probiotic", "bentonite",
        "blood thinner", "boswellia", "msm", "microbiome", "159.55")


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    # The generated card and research text are what the old page fell back to. Give them
    # v11 words, so a section that still reads them fails the word check below.
    old = {"description": "Old v11 text with K2, myrrh and probiotic flora.",
           "ingredients": [{"name": "Vitamin K2 (MK-4)", "dose": "45 mcg"}],
           "benefits": ["Frankincense and bentonite benefits"]}
    monkeypatch.setattr(a, "_product_card", lambda p: old)
    monkeypatch.setattr(a, "_product_how", lambda p: "Boswellia (frankincense), myrrh, K2.")
    return a


def _page(a):
    return a.app.test_client().get(f"/begin/product-page-data/{SLUG}").get_json()


def _section(d, sid):
    return next((s for s in d["sections"] if s["id"] == sid), None)


def test_intro_and_overview_are_the_five_lines(appmod):
    d = _page(appmod)
    assert _section(d, "intro")["body"] == "\n\n".join(INTRO_LINES)
    desc = _section(d, "description")
    assert desc["title"] == "Overview"
    assert desc["body"] == "\n\n".join(INTRO_LINES)
    assert desc.get("keep_breaks") is True
    # Pinned, so no AI draft replaces either one.
    assert "ai" not in _section(d, "intro") and "ai" not in desc


def test_whats_inside_is_the_twelve_lines_and_the_directions(appmod):
    body = _section(_page(appmod), "ingredients")["body"]
    assert [(i["name"], i["dose"]) for i in body["ingredients"]] == INGREDIENTS
    assert body["directions"] == DIRECTIONS
    assert body["directions_label"] == "Directions: "


def test_research_and_comparison_are_hidden(appmod):
    ids = [s["id"] for s in _page(appmod)["sections"]]
    assert "research" not in ids and "comparison" not in ids
    assert ids[:2] == ["intro", "description"] and "caution" in ids and "cta" in ids


def test_another_product_keeps_research_and_comparison(appmod):
    # Per slug only: a page without hide_sections is unchanged.
    d = appmod.app.test_client().get("/begin/product-page-data/bone-builder").get_json()
    ids = [s["id"] for s in d["sections"]]
    assert "research" in ids and "comparison" in ids


def test_caution_is_the_five_lines(appmod):
    assert _section(_page(appmod), "caution")["body"] == "\n".join(CAUTION_LINES)


def test_no_v11_word_anywhere_in_either_payload(appmod):
    c = appmod.app.test_client()
    for url in (f"/begin/product-page-data/{SLUG}", f"/begin/product-data/{SLUG}",
                f"/begin/learn-data/{SLUG}"):
        text = json.dumps(c.get(url).get_json()).lower()
        for w in GONE:
            assert w not in text, (url, w)


def test_buy_page_payload(appmod):
    d = appmod.app.test_client().get(f"/begin/product-data/{SLUG}").get_json()
    assert d["price_cents"] == 7000
    assert d["description"] == "\n\n".join(INTRO_LINES)
    assert d["how_it_works"] == "" and d["benefits"] == []
    assert [(i["name"], i["dose"]) for i in d["ingredients"]] == INGREDIENTS


def test_dental_regen_powder_is_not_recommended(appmod, monkeypatch):
    from dashboard import related_store
    monkeypatch.setattr(appmod, "_RELATED_PRODUCTS_ENABLED", True)
    # Every source offers it: a hand pick, the harvested list and the semantic match.
    monkeypatch.setattr(related_store, "load_manual",
                        lambda s=None: ["dental-regen-powder", "bone-builder"])
    monkeypatch.setattr(related_store, "load_harvested", lambda s=None: ["dental-regen-powder"])
    monkeypatch.setattr(appmod, "_related_semantic",
                        lambda s, k=12: ["dental-regen-powder", "pure-msm"])
    rel = _section(_page(appmod), "related")
    assert rel is not None
    shown = [c["slug"] for c in rel["body"]["featured"] + rel["body"]["more"]]
    assert "dental-regen-powder" not in shown
    assert [c["slug"] for c in rel["body"]["featured"]] == ["bone-builder"]


def test_the_exclusion_is_this_page_only():
    from dashboard.related_products import resolve_related
    prods = {"a": {}, "dental-regen-powder": {}}
    r = resolve_related("x", manual=["dental-regen-powder"], harvested=[], semantic=[],
                        products=prods)
    assert r["featured"] == ["dental-regen-powder"]


def test_chat_caution_is_the_new_lines(appmod):
    block = appmod.named_product_facts_block("How do I take Dental Powder?")
    assert "### Dental Powder" in block
    assert block.count("Caution: " + "\n".join(CAUTION_LINES)) == 1
    assert f"Directions: {DIRECTIONS}" in block
    low = block.lower()
    for w in GONE:
        assert w not in low, w


def test_a_pregnancy_question_links_the_caution(appmod):
    q = "Can I use Dental Powder while pregnant?"
    block = appmod.named_product_facts_block(q)
    link = appmod._CAUTION_LINK_LINE.format(name="Dental Powder",
                                            where=appmod._CAUTION_LINK_WHERE)
    assert block.count(link) == 1
    assert "has no caution on its product page" not in block


def test_the_replay_restores_the_page():
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import apply_enrichment as ae
    cat = json.loads((ROOT / "data" / "products.json").read_text())["products"]
    corr = json.loads((ROOT / "data" / "products-manual-corrections.json").read_text())
    rec = json.loads(json.dumps(cat[SLUG]))
    # What a rebuild from the old enrichment would leave: v11 ingredients and no pins.
    clean = json.loads((ROOT / "data" / "products-enrich-clean.json").read_text())[SLUG]
    stale = {"name": rec["name"], "ingredients": clean["ingredients"],
             "description": clean["description"]}
    products = {SLUG: stale}
    ae.apply_corrections(products, corr)
    for k in ("ingredients", "intro", "description", "directions", "directions_label",
              "warning", "chat_caution", "copy_pinned", "hide_sections", "related_exclude",
              "ingredients_source"):
        assert products[SLUG][k] == rec[k], k
    assert rec["price_cents"] == 7000


def test_copy_rules():
    rec = json.loads((ROOT / "data" / "products.json").read_text())["products"][SLUG]
    text = json.dumps(rec, ensure_ascii=False)
    assert "—" not in text
    assert DIRECTIONS.endswith(", or as guided.")
    for line in INTRO_LINES + CAUTION_LINES + [n for n, _ in INGREDIENTS]:
        assert not any(w.isupper() and len(w) > 3
                       for w in line.replace(",", " ").split()), line


# ── The page's own JS, run in node with a tiny DOM ─────────────────────────────

_DOM = r"""
function node(t){return {tag:t,kids:[],attrs:{},className:'',textContent:'',
  setAttribute:function(k,v){this.attrs[k]=v},appendChild:function(c){this.kids.push(c)}}}
var document={createElement:function(t){return node(t)},
  createTextNode:function(x){return {tag:'#text',text:x}}};
function flat(n){ if(n.tag==='#text') return n.text;
  return (n.textContent||'') + n.kids.map(flat).join(''); }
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


def test_page_js_shows_the_directions_line_as_written(appmod):
    body = _section(_page(appmod), "ingredients")["body"]
    fn = _fn(_src(), "function renderIngredientsBody", "function renderComparisonBody")
    js = _DOM + fn + r"""
    var w=renderIngredientsBody(JSON.parse(process.argv[1]));
    var d=w.kids.filter(function(k){return k.className==='sp-ing-directions'}).map(flat);
    console.log(JSON.stringify(d));
    """
    assert _node(js, json.dumps(body)) == [f"Directions: {DIRECTIONS}"]
    # A record with no label keeps "Suggested use: ".
    body.pop("directions_label")
    assert _node(js, json.dumps(body)) == [f"Suggested use: {DIRECTIONS}"]


def test_page_js_breaks_the_caution_into_lines(appmod):
    sec = _section(_page(appmod), "caution")
    fn = _fn(_src(), "function buildSectionBody", "// ── Build accordion DOM")
    js = _DOM + fn + r"""
    var p=buildSectionBody(JSON.parse(process.argv[1]));
    console.log(JSON.stringify({cls:p.className, text:p.textContent}));
    """
    out = _node(js, json.dumps(sec))
    assert out["text"] == "\n".join(CAUTION_LINES)
    assert "sp-breaks" in out["cls"].split() and "sp-ing-warning" in out["cls"].split()
    assert ".sp-breaks{ white-space:pre-line; }" in _src()
