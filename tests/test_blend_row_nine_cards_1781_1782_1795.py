"""The Bioavailability Blend row text on eight products, and on no others.

Glen approved the text on cards 1781, 1782 and 1795 (2026-12-30) for nine products. B17 Max
was taken out of this change on 2026-12-30 until its new intro is approved, so its record
stays byte-identical to origin/main. Nous Energy is in: production found the blend in runs
22, 81, 119, 173 and 190. Its corrections entry, note included, is untouched.
Stress Release gets no blend row and no text. Immune Intelligence Powder gets nothing added.
The shared row text comes from the ingredient page, keyed by slug, so it would reach every
product that lists the blend (about 25, at four different doses). The text is therefore held
per product in `approved_rows` (dashboard/approved_rows.py).

Perfect Skin's caution opens with Nous Energy's vinpocetine sentence, byte for byte.
"""
import copy
import hashlib
import importlib
import json
import os
import shutil

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
# The printed line. One string, approved_rows[].note: Glen's ruling on card 1828 replaces it.
TEXT = "Bioavailability Blend, 34.5 mg"
# The card 1782 sentence, held off the page until card 1828 is ruled.
OLD_SENTENCE = "sunflower phosphatide extract"
BLEND = {"name": "Bioavailability Blend", "dose": "34.5 mg"}
NINE = ["vital-energy-be", "nous-energy", "perfect-skin", "macular-wellness-safranal",
        "spike-shield", "rise--shine", "spleen-support", "macular-wellness-crocin"]
# The six that had no blend row. Vital Energy Be and Rise & Shine already listed it.
ADDED = ["nous-energy", "perfect-skin", "macular-wellness-safranal", "spike-shield",
         "spleen-support", "macular-wellness-crocin"]
HELD = ["b17-max"]
EXCLUDED = ["stress-release", "immune-intelligence-powder"] + HELD
# Lists the blend at 34.5 mg but is outside the nine: proves the text is per product.
OUTSIDE = "thermogenesis"
PREFIX = "This formula contains vinpocetine, so do not use it if you are pregnant or could become pregnant. "

# sha256 of each record as it stands on origin/main e4675278, before this change
# (json.dumps sort_keys=True, ensure_ascii=False).
BEFORE = {
    "vital-energy-be": "b9ade411c749efb3a187d4c5366e9362312e50eb1bffb5d7dd43a5789ec60f55",
    "nous-energy": "219e5023e9f7b73eef93ca2ca6bfcae4445b1ed5711ecb0a15dc0c9c8ae7319a",
    "perfect-skin": "49148a07a2f4663f4fec124cdccd561df373b775d5209aa33dc708ff037f4832",
    "macular-wellness-safranal": "2f7ae095d89dd3c852a40413d0b0c5c72b1c3858f2a086a7c299b2545d09acfa",
    "spike-shield": "adc2d620dae14ebf71a5dac2c0bb7843f2bb664c984699df2886b36b86e79bee",
    "rise--shine": "b81eadac38a4dcd4d0de474de797358a6fe5e638a2cafce6d1ae3655571fe35e",
    "spleen-support": "2ff65f0f9b4c45bb4c1dd6a93ee432e67348dba8a59f59fad2dc0ee1ab3178c5",
    "macular-wellness-crocin": "329ef7f40d6fd3b783b4eeaf8d2462fb285eb1f4a104b1eb0cfdf33419ed7361",
    "b17-max": "b071e65d197aa31123298e6efddd05bfddc62c339a01d748c3c679d84cf1f6c6",
    "stress-release": "9e226b4545096ebc28d6f5474a078205281d68368d3607f2825e2a31983f0cf8",
    "immune-intelligence-powder": "465f94068ea1f9344688549e3842caa9f17e6efe976997daaf88a45d2cbf6197",
    "breast-support": "2596878d62abdab43db6034dc27a4cd85b4460a1ba7fd05a2fb779a8a1a9138a",
}
CORR_BEFORE = {
    "perfect-skin": "1fd536fbb096177cbf8ca7ad0c5fe2e2d761958c6362f6268b56b5a5b3651296",
}
# sha256 of each untouched record's raw text, as on origin/main e4675278.
RAW_UNTOUCHED = {
    ("products.json", "b17-max"): "31420efc7e324e1252bd754a4f901ab1f0545cb561b446f2e9ac971b5eebe7ef",
    ("products.json", "breast-support"): "e9a0ce808e1a30013e438ace261079c1708e192726a5e513787dcc6b3ec9aed7",
    ("products.json", "stress-release"): "0a40b34f0775369095912d6c9f1b856074f41d5564a616c92825ada236c1ec93",
    ("products.json", "immune-intelligence-powder"): "9cf47abe04b7a1d6cdd1ad4f61e07a78900f7dbc2b883772a52586e82c8b9992",
    ("products-manual-corrections.json", "nous-energy"): "1ffa6f064f14f1ec4cd9729cc9a382dd62757804b7abb530c5bcdbc5519b4c11",
    ("products-manual-corrections.json", "b17-max"): "e973d6e475b7491ad17425efc8788c07164c9a6e0b4404e0f52d7fff5dfa25d1",
    ("products-manual-corrections.json", "breast-support"): "3c78f19dc260ac2a4ed481521ce7bb8b74412602553d900cdb00443f07594da2",
    ("products-manual-corrections.json", "stress-release"): "05e8e6b930ca59d8b8a52f448adbfa3849913752f131f03958b05a4e351bd884",
    ("products-manual-corrections.json", "immune-intelligence-powder"): "fad5f04d93d9a33aca0deb582fa5953f78b336a93d7c8837aa4ef01d3aec7cd2",
    ("products-manual-corrections.json", "spike-shield"): "da8bc6e746f1fff4c232c783fab6dc02f8f9fa072a9d01bcce0501baaf75d075",
}
# Card 1871 (Glen, 2026-12-31) replaced the amygdalin caution on Rise & Shine, Vital Energy Be
# and Breast Support after these hashes were taken. The tests swap the text it replaced back in,
# after asserting the live text is the approved one, so every other byte stays pinned.
from tests.test_amygdalin_scaled_warnings_card_1285 import CARD_1871, SUPERSEDED_BY_1871  # noqa: E402


def _before_1871(slug, p):
    if slug in CARD_1871:
        assert p["warning"] == CARD_1871[slug], slug
        p = dict(p, warning=SUPERSEDED_BY_1871[slug])
    return p


def _raw_before_1871(slug, block):
    if slug in CARD_1871:
        new = json.dumps(CARD_1871[slug], ensure_ascii=False)
        assert block.count(new) == 1, slug
        block = block.replace(new, json.dumps(SUPERSEDED_BY_1871[slug], ensure_ascii=False))
    return block


B17_AMYGDALIN_RAW = ('     "name": "Amygdalin 98% (Prunus armeniaca) (semen)",\n'
                     '     "dose": "450 mg"\n')


def _h(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _products():
    with open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8") as f:
        return json.load(f)["products"]


def _corrections():
    with open(os.path.join(ROOT, "data", "products-manual-corrections.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    return a


def _page(appmod, slug):
    r = appmod.app.test_client().get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200, slug
    return r.get_json()


def _rows(page):
    sec = next(s for s in page["sections"] if s["id"] == "ingredients")
    return sec["body"]["ingredients"]


# The text, served

@pytest.mark.parametrize("slug", NINE)
def test_the_page_serves_the_exact_text_on_each_of_the_nine(appmod, slug):
    rows = [r for r in _rows(_page(appmod, slug)) if r["name"] == "Bioavailability Blend"]
    assert len(rows) == 1, slug
    assert rows[0]["dose"] == "34.5 mg"
    assert rows[0]["note"] == TEXT
    # The hover text is the shared one, untouched: the same as the same row's on a
    # product outside approved_rows (review round 2).
    other = [r for r in _rows(_page(appmod, OUTSIDE)) if r["name"] == "Bioavailability Blend"]
    assert rows[0].get("info", "") == other[0].get("info", "")
    assert rows[0].get("info", "") != TEXT


@pytest.mark.parametrize("slug", EXCLUDED)
def test_stress_release_and_immune_intelligence_get_no_row_and_no_text(appmod, slug):
    page = _page(appmod, slug)
    assert not [r for r in _rows(page) if "bioavailability" in r["name"].lower()], slug
    assert not [r for r in _rows(page) if r.get("note")]
    p = _products()[slug]
    assert "approved_rows" not in p
    assert not [i for i in p["ingredients"] if "bioavailability" in json.dumps(i).lower()]


def test_a_product_outside_the_nine_keeps_its_row_without_the_text(appmod):
    rows = [r for r in _rows(_page(appmod, OUTSIDE)) if r["name"] == "Bioavailability Blend"]
    assert rows and rows[0]["dose"] == "34.5 mg"
    assert "note" not in rows[0]


def test_a_note_a_row_carries_in_the_catalogue_is_never_printed(appmod, monkeypatch):
    """Only an approved line prints (review round 2): a stale note on a row at another
    dose, or any note on a product outside approved_rows, is dropped."""
    P = appmod._PRODUCTS["products"]
    ps = dict(P["perfect-skin"])
    ps["ingredients"] = [dict(i, dose="17 mg", note=TEXT) if i["name"] == "Bioavailability Blend"
                         else i for i in ps["ingredients"]]
    th = dict(P[OUTSIDE])
    th["ingredients"] = [dict(i, note="stray") for i in th["ingredients"]]
    monkeypatch.setitem(P, "perfect-skin", ps)
    monkeypatch.setitem(P, OUTSIDE, th)
    for slug in ("perfect-skin", OUTSIDE):
        assert not [r for r in _rows(_page(appmod, slug)) if "note" in r], slug


def test_only_the_nine_carry_the_text_anywhere_in_the_catalogue():
    holders = sorted(s for s, p in _products().items()
                     if any(r.get("note") == TEXT for r in p.get("approved_rows") or []))
    assert holders == sorted(NINE)


def test_the_card_1782_sentence_is_not_published_yet():
    raw = open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8").read()
    assert OLD_SENTENCE not in raw


def test_the_text_is_shown_only_at_the_approved_dose():
    from dashboard.approved_rows import approved_note
    p = _products()["nous-energy"]
    assert approved_note(p, "Bioavailability Blend", "34.5 mg") == TEXT
    assert approved_note(p, "Bioavailability Blend", "17 mg") is None


# Perfect Skin's caution

def test_perfect_skin_opens_with_nous_energys_sentence_byte_for_byte():
    P = _products()
    nous = P["nous-energy"]["warning"]
    sentence = nous[:nous.index("pregnant.") + len("pregnant.")]
    ps = P["perfect-skin"]["warning"]
    assert ps.encode("utf-8")[:len(sentence.encode("utf-8")) + 1] == (sentence + " ").encode("utf-8")
    assert (sentence + " ") == PREFIX
    # The corrections replay holds the same caution, or a rebuild would take it back out.
    assert _corrections()["perfect-skin"]["warning"] == ps


# Nothing else changed

# Keys other cards add to these records after this change, each pinned by its own test, so
# the fingerprint stays about the blend: dose_visible (#2512, the dose line above Order).
OTHER_CARDS_KEYS = ("dose_visible",)


def _undo(slug, p):
    p = _before_1871(slug, copy.deepcopy(p))
    for k in OTHER_CARDS_KEYS:
        p.pop(k, None)
    rows = p.pop("approved_rows")
    assert rows == [dict(BLEND, note=TEXT, approved="Glen, cards 1781, 1782 and 1795, 2026-12-30")]
    if slug in ADDED:
        assert p["ingredients"][-1] == BLEND, slug
        p["ingredients"].pop()
    else:
        assert BLEND in p["ingredients"], slug
    if slug == "perfect-skin":
        assert p["warning"].startswith(PREFIX)
        p["warning"] = p["warning"][len(PREFIX):]
    return p


@pytest.mark.parametrize("slug", NINE)
def test_each_changed_record_differs_only_by_the_intended_keys(slug):
    assert _h(_undo(slug, _products()[slug])) == BEFORE[slug]


@pytest.mark.parametrize("slug", EXCLUDED + ["breast-support"])
def test_stress_release_immune_intelligence_and_breast_support_are_untouched(slug):
    assert _h(_before_1871(slug, _products()[slug])) == BEFORE[slug]


def _raw_block(text, slug):
    b = text.index('\n  "%s": {' % slug)
    i, depth, ins, esc = text.index("{", b + 1), 0, False, False
    while True:
        c = text[i]
        if ins:
            esc, ins = (False, ins) if esc else (c == "\\", c != '"')
        elif c == '"':
            ins = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[b:i + 1]
        i += 1


@pytest.mark.parametrize("fname,slug", sorted(RAW_UNTOUCHED))
def test_held_and_excluded_records_are_byte_identical_to_main(fname, slug):
    raw = open(os.path.join(ROOT, "data", fname), encoding="utf-8").read()
    block = _raw_before_1871(slug, _raw_block(raw, slug))
    assert hashlib.sha256(block.encode()).hexdigest() == RAW_UNTOUCHED[(fname, slug)]


def test_b17_max_amygdalin_dose_is_byte_identical():
    raw = open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8").read()
    assert B17_AMYGDALIN_RAW in _raw_block(raw, "b17-max")
    assert _products()["b17-max"]["ingredients"][0] == {
        "name": "Amygdalin 98% (Prunus armeniaca) (semen)", "dose": "450 mg"}


def test_corrections_change_only_perfect_skins_caution():
    c = copy.deepcopy(_corrections()["perfect-skin"])
    assert c["warning"].startswith(PREFIX)
    c["warning"] = c["warning"][len(PREFIX):]
    assert _h(c) == CORR_BEFORE["perfect-skin"]
    # The row lives in one place, the catalogue record, so the replay list does not carry it.
    assert not [s for s, v in _corrections().items() if s in NINE and isinstance(v, dict)
                and "Bioavailability Blend" in json.dumps(v.get("ingredients") or [])]


# A rebuild keeps the rows

def _seed(tmp_path):
    for name in ("products.json", "products-manual-corrections.json", "products-enrich-clean.json"):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)


def _strip_blend(ings):
    return [i for i in ings if i.get("name") != "Bioavailability Blend"]


def test_the_filemaker_panel_rebuild_keeps_the_rows(tmp_path, monkeypatch):
    """generate_panels_from_db --write, fed a recipe without the blend for every one of
    the nine, still leaves the row on each and the text on each."""
    _seed(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    P = _products()
    from dashboard import formulations as fm
    forms = [{"id": s, "fmp_id": P[s]["fmp_id"], "name": P[s]["name"]} for s in NINE]
    items = {s: [{"ingredient_canonical": i["name"], "dose": 1, "dose_unit": "mg"}
                 for i in _strip_blend(P[s]["ingredients"])] for s in NINE}
    monkeypatch.setattr(fm, "search_formulations", lambda *a, **k: forms)
    monkeypatch.setattr(fm, "list_items_for_formulation", lambda fid, **k: items[fid])
    from scripts import generate_panels_from_db as g
    assert g.main(["--write", "--db", str(tmp_path / "unused.db")]) == 0
    out = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
    manual = g._manual_slugs(str(tmp_path / "products.json"))
    rebuilt = [s for s in NINE if s not in manual]
    assert rebuilt  # the rebuild really replaced some lists
    for s in rebuilt:
        assert out[s]["ingredients_source"].startswith("db-formulations-"), s
    for s in NINE:
        assert [i for i in out[s]["ingredients"] if i["name"] == "Bioavailability Blend"] == [BLEND], s
        assert out[s]["approved_rows"][0]["note"] == TEXT
    for s in EXCLUDED:
        assert not [i for i in out[s]["ingredients"] if i["name"] == "Bioavailability Blend"]


def test_the_enrichment_rebuild_keeps_the_rows_and_the_caution(tmp_path, monkeypatch):
    """apply_enrichment.main, with the blend taken out of every list first, puts it back on
    the nine only, and the corrections replay keeps Perfect Skin's caution."""
    _seed(tmp_path)
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    seed = json.load(open(tmp_path / "products.json", encoding="utf-8"))
    for s in NINE:
        seed["products"][s]["ingredients"] = _strip_blend(seed["products"][s]["ingredients"])
    seed["products"]["perfect-skin"]["warning"] = "old"
    json.dump(seed, open(tmp_path / "products.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    corr = json.load(open(tmp_path / "products-manual-corrections.json", encoding="utf-8"))
    for s in NINE:
        if s in corr and corr[s].get("ingredients"):
            corr[s]["ingredients"] = _strip_blend(corr[s]["ingredients"])
    json.dump(corr, open(tmp_path / "products-manual-corrections.json", "w", encoding="utf-8"),
              indent=2, ensure_ascii=False)
    ae.main()
    out = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
    for s in NINE:
        assert [i for i in out[s]["ingredients"] if i["name"] == "Bioavailability Blend"] == [BLEND], s
    for s in EXCLUDED:
        assert not [i for i in out[s]["ingredients"] if i["name"] == "Bioavailability Blend"]
    assert out["perfect-skin"]["warning"] == _products()["perfect-skin"]["warning"]


# Removing one product is one edit to one record

def test_removing_one_products_entry_takes_its_row_and_text_off_and_keeps_the_others(
        appmod, tmp_path, monkeypatch):
    """Withdraw Macular Wellness Safranal's approval and delete its blend row, in its
    catalogue record only. Its page loses the row and the text, neither rebuild puts them
    back, even from a FileMaker recipe that still names the blend (review round 2), and the
    other products keep theirs. Each row goes wrong once that product is next made without
    the blend, which is why the removal must be this small."""
    GONE = "macular-wellness-safranal"   # not pinned, so the FileMaker rebuild rewrites it
    _seed(tmp_path)
    doc = json.load(open(tmp_path / "products.json", encoding="utf-8"))
    p = doc["products"][GONE]
    p["approved_rows"] = [{"name": "Bioavailability Blend", "withdrawn": "2026-12-30, test"}]
    p["ingredients"] = _strip_blend(p["ingredients"])
    json.dump(doc, open(tmp_path / "products.json", "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    # The page
    monkeypatch.setitem(appmod._PRODUCTS, "products", doc["products"])
    page = _page(appmod, GONE)
    assert not [r for r in _rows(page) if r["name"] == "Bioavailability Blend"]
    assert not [r for r in _rows(page) if r.get("note")]
    for s in NINE:
        if s != GONE:
            rows = [r for r in _rows(_page(appmod, s)) if r["name"] == "Bioavailability Blend"]
            assert len(rows) == 1 and rows[0]["note"] == TEXT, s
    # The enrichment rebuild, then the FileMaker rebuild, on the same files
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    ae.main()
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    P = _products()
    from dashboard import formulations as fm
    forms = [{"id": s, "fmp_id": P[s]["fmp_id"], "name": P[s]["name"]} for s in NINE]
    items = {s: [{"ingredient_canonical": i["name"], "dose": 1, "dose_unit": "mg"}
                 for i in _strip_blend(P[s]["ingredients"])] for s in NINE}
    # Its recipe still names the blend.
    items[GONE].append({"ingredient_canonical": "Bioavailability Blend", "dose": 34.5,
                        "dose_unit": "mg"})
    monkeypatch.setattr(fm, "search_formulations", lambda *a, **k: forms)
    monkeypatch.setattr(fm, "list_items_for_formulation", lambda fid, **k: items[fid])
    from scripts import generate_panels_from_db as g
    assert g.main(["--write", "--db", str(tmp_path / "unused.db")]) == 0
    out = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
    assert out[GONE]["ingredients_source"].startswith("db-formulations-")  # it was rebuilt
    assert not [i for i in out[GONE]["ingredients"] if i["name"] == "Bioavailability Blend"]
    assert not [r for r in out[GONE]["approved_rows"] if r.get("note")]
    for s in NINE:
        if s != GONE:
            assert [i for i in out[s]["ingredients"] if i["name"] == "Bioavailability Blend"] == [BLEND], s
            assert out[s]["approved_rows"][0]["note"] == TEXT, s


# Review round 3

def test_an_entry_marked_withdrawn_in_place_is_not_approved():
    """Someone marks the entry withdrawn and leaves its other keys: no note, no row back."""
    from dashboard.approved_rows import approved_note, approved_rows, ensure_approved_rows
    p = json.loads(json.dumps(_products()["spike-shield"]))
    p["approved_rows"][0]["withdrawn"] = "2026-12-30, test"
    assert approved_rows(p) == []
    assert approved_note(p, "Bioavailability Blend", "34.5 mg") is None
    p["ingredients"] = _strip_blend(p["ingredients"])
    assert ensure_approved_rows(p) == []
    assert not [i for i in p["ingredients"] if i["name"].startswith("Bioavailability Blend")]


def test_a_parenthetical_name_is_the_same_row_and_gets_no_duplicate():
    """Mitochondrial Biogenesis lists "Bioavailability Blend (proprietary formula)". Were it
    approved, a rebuild must not add a second blend row beside it."""
    from dashboard.approved_rows import ensure_approved_rows
    p = json.loads(json.dumps(_products()["mitochondrial-biogenesis"]))
    rows = [i for i in p["ingredients"] if i["name"].startswith("Bioavailability Blend")]
    assert [i["name"] for i in rows] == ["Bioavailability Blend (proprietary formula)"]
    p["approved_rows"] = [{"name": "Bioavailability Blend", "dose": "34.5 mg", "note": TEXT,
                           "approved": "test"}]
    before = list(p["ingredients"])
    assert ensure_approved_rows(p) == []
    assert p["ingredients"] == before
    p["approved_rows"] = [{"name": "Bioavailability Blend", "withdrawn": "test"}]
    ensure_approved_rows(p)
    assert not [i for i in p["ingredients"] if i["name"].startswith("Bioavailability Blend")]
