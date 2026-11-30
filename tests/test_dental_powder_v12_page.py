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

# The expected copy below is copied word for word from the approved text, v4:
# platform/reviews/2026-11-29-dental-v12/approved-copy.md (the same words as
# marketing/04 Copy/dental-powder-v12-page-2026-11-29/change.md v4). CI cannot read the
# vault, so the constants stay here. A change to the approved copy must be made in both.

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


def _payloads(a):
    """The three JSON payloads, each checked for status and shape before its words, so a
    broken route cannot pass the word check with an empty or error body (round 2)."""
    c = a.app.test_client()
    out = {}
    r = c.get(f"/begin/product-page-data/{SLUG}")
    assert r.status_code == 200 and r.is_json
    d = r.get_json()
    assert d["slug"] == SLUG and isinstance(d["sections"], list) and d["sections"]
    out["page"] = d
    r = c.get(f"/begin/product-data/{SLUG}")
    assert r.status_code == 200 and r.is_json
    d = r.get_json()
    assert d["slug"] == SLUG and d["description"] == "\n\n".join(INTRO_LINES)
    out["buy"] = d
    r = c.get(f"/begin/learn-data/{SLUG}")
    assert r.status_code == 200 and r.is_json
    d = r.get_json()
    assert d["slug"] == SLUG and d["name"] == "Dental Powder"
    assert d["markdown"] == "\n\n".join(INTRO_LINES) and d["sources"] == []
    out["learn"] = d
    return out


def test_no_v11_word_anywhere_in_any_payload(appmod):
    for name, d in _payloads(appmod).items():
        text = json.dumps(d).lower()
        for w in GONE:
            assert w not in text, (name, w)
        assert "the research" not in text and "full research" not in text, name
        assert "/begin/learn/" not in text, name


def test_the_buy_page_hides_research_and_keeps_breaks(appmod):
    d = _payloads(appmod)["buy"]
    assert d["research_hidden"] is True
    assert d["learn_url"] == "" and d["how_it_works"] == ""
    assert d["description_keep_breaks"] is True


def test_hidden_research_keeps_old_text_off_the_buy_page(appmod, monkeypatch):
    # Even if a writer leaves v11 research text in the record, a hidden research section
    # sends none of it to the buy page.
    rec = appmod._PRODUCTS["products"][SLUG]
    monkeypatch.setitem(rec, "how_it_works", V11_RESEARCH)
    d = appmod.app.test_client().get(f"/begin/product-data/{SLUG}").get_json()
    assert d["how_it_works"] == "" and d["research_hidden"] is True


def test_the_learn_page_goes_to_the_product_page(appmod):
    c = appmod.app.test_client()
    r = c.get(f"/begin/learn/{SLUG}")
    assert r.status_code == 302
    assert r.headers["Location"].endswith(f"/begin/product/{SLUG}")
    # Another product keeps its research page.
    assert c.get("/begin/learn/bone-builder").status_code == 200
    d = c.get("/begin/product-data/bone-builder").get_json()
    assert d["learn_url"] == "/begin/learn/bone-builder" and "research_hidden" not in d


@pytest.mark.parametrize("bad", [
    "research", 5, None, {"research": True}, [{"id": "research"}], [["research"]],
    [None, 3, ""], True])
def test_a_malformed_hide_list_hides_nothing_and_never_500s(appmod, monkeypatch, bad):
    rec = appmod._PRODUCTS["products"][SLUG]
    monkeypatch.setitem(rec, "hide_sections", bad)
    c = appmod.app.test_client()
    d = c.get(f"/begin/product-page-data/{SLUG}")
    assert d.status_code == 200
    ids = [s["id"] for s in d.get_json()["sections"]]
    assert "research" in ids and "comparison" in ids
    b = c.get(f"/begin/product-data/{SLUG}")
    assert b.status_code == 200 and "research_hidden" not in b.get_json()
    assert c.get(f"/begin/learn/{SLUG}").status_code == 200
    assert c.get(f"/begin/learn-data/{SLUG}").status_code == 200


def test_junk_in_the_hide_list_is_skipped_and_the_strings_still_hide(appmod, monkeypatch):
    rec = appmod._PRODUCTS["products"][SLUG]
    monkeypatch.setitem(rec, "hide_sections", [{"x": 1}, ["y"], None, 7, "research",
                                               "comparison"])
    r = appmod.app.test_client().get(f"/begin/product-page-data/{SLUG}")
    assert r.status_code == 200
    ids = [s["id"] for s in r.get_json()["sections"]]
    assert "research" not in ids and "comparison" not in ids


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


V11_RESEARCH = "Boswellia (frankincense) and myrrh calm the gums; K2 directs calcium."
V11_LEARN = "## The research\n\nBentonite, probiotic flora and vitamin K2 (MK-4)."
V11_BENEFITS = ["Probiotic flora for the mouth", "Vitamin K2 for remineralizing"]


def test_the_real_rebuild_restores_the_page(appmod, monkeypatch, tmp_path):
    """scripts/apply_enrichment.py main(), the real rebuild, run on copies of the three
    data files. The record starts as v11 with legacy research, benefits and learn text and
    no pins (round 2). The rebuilt record is then served by the real routes."""
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import apply_enrichment as ae
    approved = json.loads((ROOT / "data" / "products.json").read_text())["products"][SLUG]
    doc = json.loads((ROOT / "data" / "products.json").read_text())
    legacy = {k: approved[k] for k in ("name", "qbo_item_id", "price_cents", "pinecone_title",
                                       "bottle_type", "fmp_id", "qty_pricing")}
    legacy.update(how_it_works=V11_RESEARCH, learn_markdown=V11_LEARN, benefits=V11_BENEFITS,
                  warning="If you take a blood thinner such as warfarin, consult your "
                          "physician before use, because vitamin K affects it.",
                  chat_caution=True, intro="Old intro with MSM and K2.")
    doc["products"][SLUG] = legacy
    paths = {}
    for attr, src, body in (("PRODUCTS", "products.json", json.dumps(doc)),
                            ("CLEAN", "products-enrich-clean.json", None),
                            ("CORRECTIONS", "products-manual-corrections.json", None)):
        dst = tmp_path / src
        dst.write_text(body if body is not None else (ROOT / "data" / src).read_text())
        monkeypatch.setattr(ae, attr, str(dst))
        paths[attr] = dst
    ae.main()
    rebuilt = json.loads(paths["PRODUCTS"].read_text())["products"][SLUG]
    assert rebuilt["price_cents"] == 7000
    for k in ("ingredients", "intro", "description", "directions", "directions_label",
              "warning", "chat_caution", "copy_pinned", "hide_sections", "related_exclude",
              "ingredients_source", "how_it_works", "benefits", "learn_markdown"):
        assert rebuilt[k] == approved[k], k
    # The rebuilt record, served: every page is the approved one.
    rebuilt["slug"] = SLUG
    monkeypatch.setitem(appmod._PRODUCTS["products"], SLUG, rebuilt)
    pay = _payloads(appmod)
    for name, d in pay.items():
        text = json.dumps(d).lower()
        for w in GONE:
            assert w not in text, (name, w)
    assert pay["buy"]["price_cents"] == 7000 and pay["buy"]["benefits"] == []
    assert _section(pay["page"], "caution")["body"] == "\n".join(CAUTION_LINES)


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


def _buy_src():
    return (ROOT / "static" / "begin-buy.html").read_text()


_BUY_DOM = r"""
var els = {};
function el(id){ return els[id] || (els[id] = {id:id, attrs:{}, textContent:'',
  classes:[], classList:{add:function(c){els[id].classes.push(c)}},
  setAttribute:function(k,v){this.attrs[k]=v}}); }
var removed = [];
var sections = {removeChild:function(c){ removed.push(c.id); }};
el('acc-research').parentNode = sections;
var document = {getElementById:function(id){ return el(id); }};
var slug = 'dental-powder';
"""


def test_buy_page_js_removes_research_and_keeps_breaks(appmod):
    d = _payloads(appmod)["buy"]
    src = _buy_src()
    brk = _fn(src, "// An approved description keeps its line breaks",
              "show('product');")
    res = _fn(src, "// A record that hides its research loses the whole section",
              "// Toggling always allowed")
    js = _BUY_DOM + "var p = JSON.parse(process.argv[1]);\n" + brk + res + r"""
    console.log(JSON.stringify({removed: removed, desc: (els['p-desc']||{classes:[]}).classes,
      href: (els['learn-more']||{attrs:{}}).attrs.href || '',
      teaser: (els['t-research']||{}).textContent || ''}));
    """
    out = _node(js, json.dumps(d))
    assert out == {"removed": ["acc-research"], "desc": ["p-breaks"], "href": "", "teaser": ""}
    assert ".p-desc.p-breaks{ white-space:pre-line; }" in src
    # The section it removes is the one holding both research phrases.
    sec = src[src.index('id="acc-research"'):]
    sec = sec[:sec.index("</div>\n        </div>")]
    assert "The research" in sec and "Open the full research" in sec
    # Another product keeps the section and its link.
    other = appmod.app.test_client().get("/begin/product-data/bone-builder").get_json()
    out = _node(js, json.dumps(other))
    assert out["removed"] == [] and out["href"] == "/begin/learn/bone-builder"
    assert out["teaser"] == "Studies behind the key ingredients"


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
