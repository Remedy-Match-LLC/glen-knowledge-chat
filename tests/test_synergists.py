"""The "Synergists" section on /begin/product/<slug> (Glen, 2026-12-01, platform tab).

Plan: platform/plans/2026-12-01-synergist-ingredients.md. The builder runs on a small
fixture database written with the real table shapes; the route test reads the committed
data/synergists.json.
"""
import json
import os
import sqlite3
from urllib.parse import parse_qs, urlparse

import pytest

import app as appmod
from dashboard import synergists as syn
from scripts import build_synergists as B

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _db(path, ranks, contents):
    cx = sqlite3.connect(path)
    cx.executescript("""
        CREATE TABLE canonical_pathways (id INTEGER PRIMARY KEY, slug TEXT, label TEXT, status TEXT);
        CREATE TABLE ingredient_pathway_rank (ingredient_id INTEGER, canonical_id INTEGER,
            rank INTEGER, dose_text TEXT);
        CREATE TABLE product_ingredients (product_id TEXT, ingredient_id INTEGER, raw_name TEXT);
        CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name TEXT);
    """)
    cx.executemany("INSERT INTO canonical_pathways VALUES (?,?,?,?)",
                   [(1, "a", "A", "proposed"), (2, "b", "B", "proposed"), (3, "c", "C", "retired")])
    cx.executemany("INSERT INTO ingredient_pathway_rank VALUES (?,?,?,?)", ranks)
    cx.executemany("INSERT INTO product_ingredients VALUES (?,?,?)",
                   [tuple(c) + (None,) * (3 - len(c)) for c in contents])
    cx.commit()
    cx.close()


@pytest.fixture
def built(tmp_path):
    def run(ranks, contents, products=None, overrides=None):
        db = str(tmp_path / "i.db")
        if os.path.exists(db):
            os.remove(db)
        _db(db, ranks, contents)
        prods = products or {"formula": {"fmp_id": 100, "bottle_type": "30 Caps"}, "lcarnosine": {"name": "L-Carnosine"},
                             "chlorella-powder": {"name": "C"}, "inositol": {"name": "I"}}
        pp = tmp_path / "products.json"
        pp.write_text(json.dumps({"products": prods}))
        out = str(tmp_path / "syn.json")
        ov = tmp_path / "ov.json"
        ov.write_text(json.dumps({"products": overrides or {}}))
        return B.build(db=db, products_path=str(pp), out_path=out, overrides_path=str(ov))
    return run


# The formula contains ingredient 999, rank 7 on pathway 1.
BASE = [(999, 1, 7, "100 mg/day")]
OWN = [("100", 999)]


@pytest.mark.parametrize("text,mg", [
    ("1,000-2,000 mg/day", 1000),
    ("145 to 3,000 mg/day catechins", 145),
    ("about 3 g/day", 3000),
    ("2,000 FU/day", None),
    ("up to 14.4 g/day", None),            # no minimum
    ("500 mg once a week", None),          # not daily
    ("8 g in a single dose", None),        # not daily
    ("250 mg b.i.d. (500 mg/day)", 500),   # per dose, taken twice
    ("1200 mg oral twice daily", 2400),
    ("9 g L-arginine/day", 9000),          # words between amount and day
    ("PectaSol MCP 14.4 g/day (4.8 g t.i.d.)", 14400),
    ("250 mg to 1,000 mg/day", 250),       # unit repeated in the range
    ("500 mg to 2 g/day", None),           # mixed units: no clear low end
    ("500 mg twice a day", 1000),
    ("3 g three times a day", 9000),
    ("1000 mg twice a day", 2000),
])
def test_low_end_of_a_daily_range_decides(text, mg):
    assert B.low_daily_mg(text) == mg


def test_qualifying_ingredient_is_listed(built):
    out = built(BASE + [(202, 1, 8, "1000-2000 mg/day")], OWN)
    assert out["products"]["formula"] == ["202"]


@pytest.mark.parametrize("row", [
    (202, 1, 6, "1000 mg/day"),          # rank below 7
    (202, 1, 8, "145 to 3,000 mg/day"),  # low end below 500 mg
    (202, 1, 8, "5 drops"),              # no mg figure
    (202, 2, 8, "1000 mg/day"),          # a pathway the formula is not on
    (202, 3, 8, "1000 mg/day"),          # a retired pathway
])
def test_non_qualifying_is_left_off(built, row):
    extra = [(999, 3, 9, "")] if row[1] == 3 else []
    out = built(BASE + extra + [row], OWN)
    assert "formula" not in out["products"]


def test_formula_pathway_needs_own_rank_7(built):
    ranks = [(999, 1, 6, ""), (202, 1, 8, "1000 mg/day")]
    assert "formula" not in built(ranks, OWN)["products"]


def test_ingredient_already_in_formula_is_left_off(built):
    out = built(BASE + [(202, 1, 8, "1000 mg/day")], OWN + [("100", 202)])
    assert "formula" not in out["products"]


def test_at_most_six_highest_rank_first(built):
    ids = [8, 17, 19, 22, 36, 46, 65]
    ranks = BASE + [(i, 1, 7, f"{B.SYNERGISTS[i]['basis_mg']} mg/day") for i in ids] + [(73, 1, 9, "2 g/day")]
    got = built(ranks, OWN)["products"]["formula"]
    assert len(got) == 6 and got[0] == "73"


def test_new_qualifier_without_entry_stops_the_build(built):
    with pytest.raises(SystemExit):
        built(BASE + [(123456, 1, 8, "1000 mg/day")], OWN)


def test_held_ingredient_never_shows(built):
    out = built(BASE + [(1007, 1, 9, "800 mg/day")], OWN)
    assert "formula" not in out["products"]


def test_amazon_link_carries_the_tag_and_disclosure(built):
    out = built(BASE + [(17, 1, 8, "1500 mg/day")], OWN)
    link = out["ingredients"]["17"]["links"][-1]
    q = parse_qs(urlparse(link["url"]).query)
    assert urlparse(link["url"]).netloc == "www.amazon.com"
    assert q["tag"] == ["healoasi02-20"]
    assert out["disclosure"] == "As an Amazon Associate, Healing Oasis earns from qualifying purchases."


def test_powder_links_our_pure_powder_first(built):
    out = built(BASE + [(202, 1, 8, "1000 mg/day")], OWN)
    links = out["ingredients"]["202"]["links"]
    assert links[0] == {"label": "Our pure powder", "url": "/begin/product/lcarnosine", "kind": "ours"}


def test_switch_off_drops_our_pure_powder(built, monkeypatch):
    monkeypatch.setattr(B, "LINK_OUR_PURE_POWDERS", False)
    out = built(BASE + [(202, 1, 8, "1000 mg/day")], OWN)
    assert [l["kind"] for l in out["ingredients"]["202"]["links"]] == ["amazon"]


def test_retired_pure_powder_is_not_linked(built):
    prods = {"formula": {"fmp_id": 100, "bottle_type": "30 Caps"}, "lcarnosine": {"name": "L", "inactive": True}}
    out = built(BASE + [(202, 1, 8, "1000 mg/day")], OWN, products=prods)
    assert [l["kind"] for l in out["ingredients"]["202"]["links"]] == ["amazon"]


def test_capsule_best_never_links_a_loose_powder():
    for i, s in B.SYNERGISTS.items():
        e = B.entry(i, {s.get("ours", "")})
        if s["form"] == B.CAPSULE:
            assert [l["kind"] for l in e["links"]] == ["amazon"], s["name"]
            assert "capsule" in e["links"][0]["url"].lower() or "softgel" in e["links"][0]["url"].lower(), s["name"]


def test_page_text_has_no_rank_and_no_em_dash():
    for s in B.SYNERGISTS.values():
        for v in (s["name"], s["dose"]):
            assert "—" not in v and "rank" not in v.lower()
    assert all("\u2014" not in line and ". " not in line for line in syn.INTRO)


def test_section_for_reads_the_file(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"disclosure": "D", "ingredients": {"1": {"name": "X", "links": [
        {"kind": "amazon", "url": "https://www.amazon.com/s?k=x"}]}}, "products": {"f": ["1"]}}))
    sec = syn.section_for("f", path=str(p))
    assert sec["id"] == "synergists" and sec["body"]["items"][0]["name"] == "X"
    assert sec["body"]["disclosure"] == "D"
    assert syn.section_for("other", path=str(p)) is None
    assert syn.section_for("f", path=str(tmp_path / "missing.json")) is None


def test_committed_file_matches_the_route():
    data = json.load(open(os.path.join(ROOT, "data", "synergists.json")))
    slug = sorted(data["products"])[0]
    if not appmod._get_product(slug):
        pytest.skip(f"{slug} is not a live product in this checkout")
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    secs = [s for s in d["sections"] if s["id"] == "synergists"]
    assert len(secs) == 1
    names = [it["name"] for it in secs[0]["body"]["items"]]
    assert names == [data["ingredients"][i]["name"] for i in data["products"][slug]]


def test_committed_file_has_tag_on_every_amazon_link():
    data = json.load(open(os.path.join(ROOT, "data", "synergists.json")))
    for e in data["ingredients"].values():
        for l in e["links"]:
            if l["kind"] == "amazon":
                assert parse_qs(urlparse(l["url"]).query)["tag"] == ["healoasi02-20"]



def test_formulation_list_replaces_computed(built):
    rows = BASE + [(8, 1, 9, "1000 mg/day"), (17, 2, 8, "1500 mg/day"), (202, 2, 8, "1000 mg/day")]
    out = built(rows, OWN, overrides={"formula": {"ids": [17, 202]}})
    assert out["products"]["formula"] == ["17", "202"]


def test_formulation_list_needs_a_study_dose(built):
    with pytest.raises(SystemExit):
        built(BASE + [(17, 2, 8, "1500 mg/day")], OWN, overrides={"formula": {"ids": [17, 202]}})


@pytest.mark.parametrize("bottle", ["30roll", "15ml", None])
def test_formulation_list_only_on_functional_formulations(built, bottle):
    prods = {"formula": {"fmp_id": 100, "bottle_type": "30 Caps"},
             "rollon": {"name": "R", "bottle_type": bottle}}
    with pytest.raises(SystemExit):
        built(BASE + [(17, 1, 8, "1500 mg/day")], OWN, products=prods,
              overrides={"rollon": {"ids": [17]}})


def test_bottle_sets_match():
    assert B.FORMULATION_BOTTLES == syn.FORMULATION_BOTTLES


def test_formulation_empty_list_shows_none(built):
    out = built(BASE + [(8, 1, 9, "1000 mg/day")], OWN, overrides={"formula": {"ids": []}})
    assert "formula" not in out["products"]


def test_formulation_list_needs_page_entries(built):
    with pytest.raises(SystemExit):
        built(BASE, OWN, overrides={"formula": {"ids": [123456]}})


def test_formulation_list_needs_a_live_product(built):
    with pytest.raises(SystemExit):
        built(BASE, OWN, overrides={"gone": {"ids": [17]}})


def test_capsule_best_with_our_powder_still_gets_no_powder_link(monkeypatch):
    monkeypatch.setitem(B.SYNERGISTS, 22, dict(B.SYNERGISTS[22], ours="nacetyl-cysteine"))
    e = B.entry(22, {"nacetyl-cysteine"})
    assert [l["kind"] for l in e["links"]] == ["amazon"]



def test_formula_containing_another_form_is_left_off(built):
    """Vitamin C Syntropy holds magnesium ascorbate, not ingredient 8 (review round 1)."""
    out = built(BASE + [(8, 1, 8, "1000 mg/day")], OWN + [("100", 462, "Magnesium Ascorbate")])
    assert "formula" not in out["products"]


def test_label_name_counts_as_contained(built):
    prods = {"formula": {"fmp_id": 100, "bottle_type": "30 Caps",
                         "ingredients": [{"name": "Dihydroberberine 99%"}]}}
    out = built(BASE + [(17, 1, 8, "1500 mg/day")], OWN, products=prods)
    assert "formula" not in out["products"]


def test_short_word_needs_a_word_start(built):
    out = built(BASE + [(22, 1, 8, "1200 mg twice daily")], OWN + [("100", 5, "Spinach")])
    assert out["products"]["formula"] == ["22"]


@pytest.mark.parametrize("bottle", ["30roll", "15ml", None])
def test_only_functional_formulations(built, bottle):
    prods = {"formula": {"fmp_id": 100, "bottle_type": bottle}}
    assert "formula" not in built(BASE + [(17, 1, 8, "1500 mg/day")], OWN, products=prods)["products"]


def test_dose_line_ends_or_as_guided(built):
    out = built(BASE + [(17, 1, 8, "1500 mg/day")], OWN)
    assert out["ingredients"]["17"]["dose"].endswith(", or as guided")


def test_dose_line_must_rest_on_a_study_row(built):
    with pytest.raises(SystemExit):
        built(BASE + [(17, 1, 8, "500 mg/day")], OWN)   # page says 1,500 mg


def test_override_drops_repeats_and_contained(built):
    rows = BASE + [(17, 2, 8, "1500 mg/day"), (202, 2, 8, "1000 mg/day")]
    out = built(rows, OWN + [("100", 202)], overrides={"formula": {"ids": [17, 17, 202]}})
    assert out["products"]["formula"] == ["17"]


def test_reader_drops_a_link_to_a_product_now_off_sale(tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"ingredients": {"1": {"name": "X", "links": [
        {"kind": "ours", "url": "/begin/product/gone"},
        {"kind": "amazon", "url": "https://www.amazon.com/s?k=x"}]}}, "products": {"f": ["1"]}}))
    sec = syn.section_for("f", path=str(p), orderable=lambda s: s != "gone")
    assert [l["kind"] for l in sec["body"]["items"][0]["links"]] == ["amazon"]
    sec = syn.section_for("f", path=str(p), orderable=lambda s: True)
    assert [l["kind"] for l in sec["body"]["items"][0]["links"]] == ["ours", "amazon"]


def test_route_shows_no_section_on_a_non_formulation(monkeypatch):
    """Even a stray data entry cannot put the section on a roll-on (fix-check round)."""
    slug = "phytolacca-americana-oil-roll-on"
    if not appmod._get_product(slug):
        pytest.skip(f"{slug} is not a live product in this checkout")
    fake = {"id": "synergists", "title": "Synergists", "default_open": False, "body": {}}
    monkeypatch.setattr(syn, "section_for", lambda *a, **k: fake)
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    assert not [s for s in d["sections"] if s["id"] == "synergists"]
    good = sorted(json.load(open(os.path.join(ROOT, "data", "synergists.json")))["products"])[0]
    d = appmod.app.test_client().get(f"/begin/product-page-data/{good}").get_json()
    assert [s for s in d["sections"] if s["id"] == "synergists"]


# Glen approved these three caution lines word for word, 2026-12-01.
APPROVED_CAUTIONS = {
    "Berberine": "Avoid if pregnant or nursing; check with your doctor first if you take "
                 "blood sugar, blood pressure or blood-thinning medicine.",
    "L-arginine": "Avoid after a recent heart attack; ask your doctor first if you take "
                  "blood pressure, blood sugar or blood-thinning medicine.",
    "Modified citrus pectin": "Take it apart from your medicines and supplements, since "
                              "pectin can reduce how well some are absorbed.",
}


def test_the_approved_cautions_ship_word_for_word():
    import json as _j
    from pathlib import Path as _P
    root = _P(__file__).resolve().parent.parent
    data = _j.loads((root / "data" / "synergists.json").read_text())
    found = {}
    def walk(x):
        if isinstance(x, dict):
            if "dose" in x and x.get("name") in APPROVED_CAUTIONS:
                assert x.get("caution") == APPROVED_CAUTIONS[x["name"]], x["name"]
            if "dose" in x and x.get("caution"):
                found[x["name"]] = x["caution"]
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(data)
    assert found == APPROVED_CAUTIONS
    import importlib.util as _u
    spec = _u.spec_from_file_location("bs", root / "scripts" / "build_synergists.py")
    bs = _u.module_from_spec(spec); spec.loader.exec_module(bs)
    built = {s["name"]: s.get("caution") for s in bs.SYNERGISTS.values() if s.get("caution")}
    assert built == APPROVED_CAUTIONS
    for k, s in bs.SYNERGISTS.items():                # the builder's own output keeps it
        assert bs.entry(k, set()).get("caution") == APPROVED_CAUTIONS.get(s["name"])
    page = (root / "static" / "begin-product.html").read_text()
    i = page.index("if (it.caution){")
    block = page[i:page.index("}", i) + 1]
    assert "caution.textContent = ' Caution: ' + it.caution;" in block
    assert "li.appendChild(caution);" in block and "innerHTML" not in block
