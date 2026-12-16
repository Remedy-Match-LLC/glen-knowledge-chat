"""Catalogue corrections for Lymph Flow (October formula) and Bone Builder D3, 2026-11-23."""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from apply_enrichment import apply_corrections  # noqa: E402

CORR = json.load(open("data/products-manual-corrections.json"))
PRODUCTS = json.load(open("data/products.json"))["products"]
D3 = "Vitamin D3: Cholecalciferol"


def _dose(p, name):
    return [i["dose"] for i in p["ingredients"] if i["name"] == name]


DOSE_FIX = {"ingredient_doses": {D3: "6.25 mcg (250 IU)"}}


def test_bone_builder_shows_the_december_label():
    """Label v2 of 15 December 2026, which every bottle on sale carries (Glen, card #1248)."""
    p = PRODUCTS["bone-builder"]
    assert [(i["name"], i["dose"]) for i in p["ingredients"]] == [
        ("Berberine HCl (Berberis aristata) (root)", "30 mg"),
        ("Boron (as glycinate)", "1 mg"),
        ("Calcium (as hydroxyapatite)", "40 mg"),
        ("Magnesium (citrate and glycinate)", "13 mg"),
        ("Manganese (glycinate)", "0.66 mg"),
        ("Selenium (methylselenocysteine)", "33 mcg"),
        ("Bamboo silica 70% (Bambusa arundinacea)", "5 mg"),
        ("Strontium citrate", "10 mg"),
        ("Zinc (monomethionine)", "5 mg"),
        ("Polyphenols (proprietary formula)", "150 mg"),
        ("Chlorogenic acid 20% (Eucommia ulmoides)", ""),
        ("Isoflavones 8% (Trifolium pratense)", ""),
        ("Celery seed apigenin 98% (Apium graveolens)", ""),
        ("Treasurer of the Gods 20:1 (Butea frondosa)", ""),
        ("Steroids (proprietary formula)", "11 mg"),
        ("DHEA-S (dehydroepiandrosterone sulfate)", ""),
        ("Pregnenolone", ""),
        ("Vitamin B6 (as pyridoxal 5-phosphate)", "2.1 mg"),
        ("Vitamin B12 (cobalamins)", "0.7 mcg"),
        ("Vitamin C (as L-ascorbic acid)", "30 mg"),
        ("Vitamin D3 (as cholecalciferol)", "6.25 mcg (250 IU)"),
        ("Vitamin K2 (MK-4 and MK-7)", "2,466 mcg"),
    ]
    assert p["directions"] == ("1 to 3 capsules daily with meals, or as guided. "
                               "Synergistic with dietary calcium and prunes.")
    page = json.dumps({k: v for k, v in p.items() if k != "enrichment_note"}).lower()
    for old in ("comfrey", "knitbone", "symphytum", "pyridoxamine", "gotu kola", "mcha"):
        assert old not in page


def test_a_dose_only_fix_leaves_the_other_lines_and_their_source_to_upstream():
    upstream = {"ingredients": [{"name": D3, "dose": "5 mg"},
                                {"name": "A later upstream line", "dose": "1 mg"}],
                "ingredients_source": "db-formulations-later", "gk_stale": True}
    apply_corrections({"x": upstream}, {"x": DOSE_FIX})
    assert _dose(upstream, D3) == ["6.25 mcg (250 IU)"]
    assert _dose(upstream, "A later upstream line") == ["1 mg"]
    assert upstream["ingredients_source"] == "db-formulations-later"
    assert upstream["gk_stale"] is True


def test_a_dose_fix_naming_a_missing_line_fails_loudly():
    p = {"ingredients": [{"name": "Other", "dose": "1 mg"}]}
    with pytest.raises(ValueError):
        apply_corrections({"x": p}, {"x": {"ingredient_doses": {D3: "6.25 mcg"}}})


def test_lymph_flow_is_the_october_formula():
    p = PRODUCTS["lymph-flow"]
    assert [(i["name"].split(" (")[0], i["dose"]) for i in p["ingredients"]] == [
        ("Butcher's broom extract", "150 mg"),
        ("Hesperidin methyl chalcone 98%", "150 mg"),
        ("Gotu kola TECA", "75 mg"),
        ("Red root 4:1", "25 mg"),
        ("Vitamin C", "100 mg"),
        ("Selenium", "100 mcg"),
    ]
    assert p["directions"] == "Take 1 vegicap with food, up to 2 times a day, or as guided."
    text = json.dumps(p).lower()
    for old in ("nac", "glutathione", "phytolacca", "galium", "poke"):
        assert old not in text
    assert p["ingredients_source"] == "manual"


def test_the_catalogue_is_what_the_replay_produces():
    for slug in ("lymph-flow", "bone-builder"):
        p = copy.deepcopy(PRODUCTS[slug])
        apply_corrections({slug: p}, {slug: CORR[slug]})
        assert p == PRODUCTS[slug]


def test_the_december_formula_survives_a_rebuild_from_the_enrichment_file():
    clean = json.load(open("data/products-enrich-clean.json"))["bone-builder"]
    p = {"ingredients": copy.deepcopy(clean["ingredients"]), "ingredients_source": "fmp_new",
         "description": clean.get("description")}
    apply_corrections({"bone-builder": p}, {"bone-builder": CORR["bone-builder"]})
    for k in ("ingredients", "description", "directions", "panel_note", "warning",
              "copy_pinned", "content_since"):
        assert p[k] == PRODUCTS["bone-builder"][k], k


def test_lymph_flow_page_shows_only_approved_sections():
    p = PRODUCTS["lymph-flow"]
    assert set(p["copy_pinned"]) >= {"intro", "description", "directions", "research", "ingredients"}
    assert p["content_since"] >= "2026-11-24"
    assert [l["url"] for l in p["research_links"]] == [
        "https://pubmed.ncbi.nlm.nih.gov/8721977/", "https://pubmed.ncbi.nlm.nih.gov/3544968/"]
