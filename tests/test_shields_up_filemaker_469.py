"""Shields Up carries FileMaker record 469's ingredient list.

The live page (slug shields-up) showed 11 short names that dropped their sources
("Anthocyanins", "Polysaccharide") and left out the reishi line and the capsule. The
fuller list sat on the retired twin shields-up-cold-flu-formula, which Glen folded into
shields-up on 2026-11-06 (see test_catalog_reactivation.py). That twin keeps fmp_id 469
so the record still resolves; data/fmp_slug_map.json maps 469 to shields-up.

Source: the FileMaker BOM extract of 2026-12-21, rows with id_fk_product 469
(vault: 00 System/fmp-extracts/2026-12-21-bom/products_items.csv).

Two names differ from FileMaker on purpose:
  * "Allium sativum", not FileMaker's "Allium sativa": the label's name, pinned by #1628.
  * "Enzymatically", not FileMaker's split "Enzymatical ly": a typing slip.

HELD: FileMaker also lists "Gingerols 20% (Zingiber officinalis)" with no amount. It stays
off the page until production says whether it is a real line or a recipe duplicate.
"""

import copy
import json
import os

import pytest
import json
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
SLUG = "shields-up"

FILEMAKER_469 = [
    ("Vitamin D3: Cholecalciferol 500,000 IU/g (1.25%)", "1.3 mg"),
    ("NAC (N-Acetyl Cysteine)", "200 mg"),
    ("Elderberry Anthocyanins 25% (Sambucus nigra)", "60 mg"),
    ("Ginsenosides 80% (Panax ginseng)", "3.3 mg"),
    ("Allicin 25% (Allium sativum)", "2.6 mg"),
    ("Maitake Polysaccharides 50% (Grifola frondosa)", "100 mg"),
    ("Thymoquinone 20% (Nigella sativa)", "8 mg"),
    ("Pullulan 00 vegi capsule", "1 ea."),   # FileMaker: 1 ea.
    ("Zinc Bisglycinate (20% Zn)", "25 mg"),
    ("Andrographolide 98% (Andrographis paniculata)", "16.7 mg"),
    ("EMIQ 98% (Enzymatically Modified Isoquercetrin) (Sophorae japonica)", "33 mg"),
    ("Reishi Triterpenoids 10%, Polysaccharides 50% (Ganoderma lucidum)", "33 mg"),
    ("*Gingerols 10% (Zingiber officinalis)", "20 mg"),
]


def _load(name):
    return json.loads((REPO / "data" / name).read_text(encoding="utf-8"))


def _pairs(ingredients):
    return [(i["name"], i.get("dose", "")) for i in ingredients]


def test_live_page_carries_filemaker_469():
    p = _load("products.json")["products"][SLUG]
    assert _pairs(p["ingredients"]) == FILEMAKER_469
    assert p["ingredients_source"] == "fmp-bom-2026-12-21"


def test_the_blank_dose_gingerols_line_is_held():
    names = [n for n, _ in _pairs(_load("products.json")["products"][SLUG]["ingredients"])]
    assert not any(n.startswith("Gingerols 20%") for n in names)


def test_corrections_pin_the_same_list():
    """Without the pin, apply_enrichment would restore the old 11-line list."""
    c = _load("products-manual-corrections.json")[SLUG]
    assert _pairs(c["ingredients"]) == FILEMAKER_469
    assert c["ingredients_source"] == "fmp-bom-2026-12-21"


def test_the_twin_stays_retired_onto_the_live_page():
    prods = _load("products.json")["products"]
    twin = prods["shields-up-cold-flu-formula"]
    assert twin.get("inactive") is True
    assert twin.get("superseded_by") == SLUG
    assert twin.get("fmp_id") == "469"
    assert prods[SLUG].get("inactive") is not True
    assert _load("fmp_slug_map.json")["resolved"].get("469") == SLUG


def test_the_replay_restores_the_list_over_a_stale_one():
    import sys
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from scripts import apply_enrichment as ae

    products = copy.deepcopy(_load("products.json")["products"])
    products[SLUG]["ingredients"] = [{"name": "Anthocyanins", "dose": "60 mg"},
                                     {"name": "Polysaccharide", "dose": "100 mg"}]
    products[SLUG]["ingredients_source"] = "fmp_new"

    assert SLUG in ae.apply_corrections(products, _load("products-manual-corrections.json"))
    assert _pairs(products[SLUG]["ingredients"]) == FILEMAKER_469
    assert products[SLUG]["ingredients_source"] == "fmp-bom-2026-12-21"


PURITY = {"Vitamin D3": 1.25, "Elderberry": 25.0, "Ginsenosides": 80.0, "Allicin": 25.0, "Maitake": 50.0,
          "Thymoquinone": 20.0, "Andrographolide": 98.0, "EMIQ": 98.0, "Reishi": 10.0, "*Gingerols": 10.0}


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_each_purity_matches_its_name(name):
    """Review: the D3 line once read 25% from "1.25%"."""
    d = json.load(open(os.path.join(os.path.dirname(__file__), "..", "data", name)))
    rows = d.get("products", d)["shields-up"]["ingredients"]
    got = {k: r.get("purity_pct") for r in rows for k in PURITY if r["name"].startswith(k)}
    assert got == PURITY


COMPOUND_MG = {"Vitamin D3": 1.3, "NAC": 200.0, "Elderberry": 60.0, "Ginsenosides": 3.3, "Allicin": 2.6,
               "Maitake": 100.0, "Thymoquinone": 8.0, "Zinc": 25.0, "Andrographolide": 16.7, "EMIQ": 33.0,
               "Reishi": 33.0, "*Gingerols": 20.0}


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_each_compound_mg_matches_filemaker(name):
    d = json.load(open(os.path.join(os.path.dirname(__file__), "..", "data", name)))
    rows = d.get("products", d)["shields-up"]["ingredients"]
    got = {k: r.get("compound_mg") for r in rows for k in COMPOUND_MG if r["name"].startswith(k)}
    assert got == COMPOUND_MG
    cap = [r for r in rows if r["name"].startswith("Pullulan")]
    assert len(cap) == 1 and cap[0]["dose"] == "1 ea."
