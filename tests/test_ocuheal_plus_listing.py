"""OcuHeal+ Eye Drops: a new catalog entry BESIDE OcuHeal Eye Drops.

Glen, 2026-09-24, relayed by production: "beside". OcuHeal Eye Drops
(`ocuheal-eye-drops`, FileMaker 493) stays on sale unchanged. The new entry carries
FileMaker 1200's exact name, because the invoice matches FileMaker by exact name.
The only formula change is DMSO from 0.5% to 10%, taken from the Quintessential
Bioterrain Restore base. Spec:
production/05 Formulations/ocuheal-plus/2026-09-24/listing-spec.md

The 16 Oct 2026 batch changed five more rows, the base, and the intro. Spec:
production/05 Formulations/_store-updates/2026-10-16-ocuheal-plus-panel.md
"""
import importlib
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRODUCTS = os.path.join(ROOT, "data", "products.json")
SLUG = "ocuheal-plus-eye-drops"

# The 16 Oct 2026 batch, in the order of its approved label. Spec:
# production/05 Formulations/_store-updates/2026-10-16-ocuheal-plus-panel.md
# (Glen's rulings 2026-10-16, "old stock gone" 7 Dec 2026, review rounds 7 Dec).
PANEL = [
    ("Quintessential Bioterrain Restore", "66%"),   # the stocks bring their own water and DMSO
    ("DMSO (Dimethylsulfoxide)", "10%"),
    ("MSM (Methylsulfonylmethane)", "1%"),
    ("N-Acetyl L-Carnosine", "1%"),   # Glen, 2026-09-25: back to 1%
    ("Forskolin (Coleus forskohlii)", "0.1%"),
    ("Puerarin (Pueraria lobata)", "0.1%"),
    ("Vitamin A (Retinyl Acetate)", "0.1%"),   # Glen, 2026-10-16: "acetate"
    ("Vitamin B2 (Riboflavin 5-Phosphate)", "0.1%"),
    ("Vitamin B6 (Pyridoxal 5-Phosphate)", "0.1%"),
    ("Vitamin C & Zinc (Zinc Ascorbate)", "0.1%"),
    ("Vitamin E Complex", "0.01%"),
    ("Lanosterol", "0.01%"),
    ("Safranal 3% (Crocus sativus)", "0.01%"),   # Glen: "correct panel to 0.01% saffron"
    ("Silver (Nano)", "0.0036%"),   # 1 drop of 50,000 ppm in 70 mL
    ("Cineraria (Cineraria maritima)", "5C"),   # homeopathic stock, so no "(succus)"
    ("Serrapeptase (Serratia marcescens)", "5C"),
]
DIRECTIONS = "1 drop in each eye 2 times a day, or as guided."


@pytest.fixture(scope="module")
def products():
    return json.load(open(PRODUCTS))["products"]


def test_the_entry_matches_filemaker_1200(products):
    p = products[SLUG]
    assert p["name"] == "OcuHeal+ Eye Drops", "the invoice matches FileMaker by exact name"
    assert p["fmp_id"] == "1200"
    assert p["price_cents"] == 7000
    assert p["bottle_type"] == "Dropper 5 mL"
    assert p["qty_pricing"] is True
    assert p["url"] == f"https://myhealingoasis.com/begin/product/{SLUG}"


def test_the_panel_is_the_spec_in_order(products):
    assert [(i["name"], i["dose"]) for i in products[SLUG]["ingredients"]] == PANEL


def test_the_directions_are_filemakers_dosage(products):
    assert products[SLUG]["directions"] == DIRECTIONS


def test_ocuheal_stays_as_it_was(products):
    p = products["ocuheal-eye-drops"]
    assert p["name"] == "OcuHeal Eye Drops"
    assert p["fmp_id"] == "493"
    assert p["price_cents"] == 7000
    assert p["bottle_type"] == "Dropper 5 mL"
    assert p["url"].endswith("/begin/product/ocuheal-eye-drops")
    # Its panel was corrected on 2026-09-25 (test_ocuheal_panels_match_the_bottle.py);
    # this test pins only its identity.


def test_the_new_entry_invents_no_old_store_link_or_compare_price(products):
    p = products[SLUG]
    assert p.get("no_groovekart") is True
    assert "legacy_store_url" not in p
    assert "regular_cents" not in p


def test_the_description_is_never_empty(products):
    """An empty description renders an empty Overview box."""
    assert products[SLUG]["description"].strip()


def test_page_data_serves_the_panel_and_directions(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SALES_PAGES_ENABLED", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as appmod
    importlib.reload(appmod)
    appmod.app.config["TESTING"] = True
    c = appmod.app.test_client()
    data = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    sec = next(s for s in data["sections"] if s["id"] == "ingredients")
    assert [(i["name"], i["dose"]) for i in sec["body"]["ingredients"]] == PANEL
    assert all(i["dose"] for i in sec["body"]["ingredients"]), "an empty dose is a failure"
    from dashboard.ingredients import slugify
    assert [i["slug"] for i in sec["body"]["ingredients"]] == [slugify(n) for n, _d in PANEL]
    assert sec["body"]["directions"] == DIRECTIONS
    assert c.get(f"/begin/product/{SLUG}").status_code == 200


def test_filemaker_1200_maps_to_the_new_slug():
    m = json.load(open(os.path.join(ROOT, "data", "fmp_slug_map.json")))["resolved"]
    assert m["1200"] == SLUG
    assert m["493"] == "ocuheal-eye-drops"


APPROVED_INTRO = (
    "OcuHeal+ carries botanical and nutritional ingredients for the whole eye, including the "
    "retina, lens, cornea, conjunctiva, lacrimal glands and tear film. It holds 10% DMSO in a "
    "base of Quinton sea water (Quintessential Bioterrain Restore). Use 1 drop in each eye 2 "
    "times a day, or as guided. Use it at least 5 minutes away from other eye drops. Keep it "
    "refrigerated."
)   # spec 2026-10-16-ocuheal-plus-panel, reviewed 7 Dec 2026: the same text in both fields


def test_the_description_is_glens_approved_intro(products):
    """The intro and the description carry the same approved text, and both stay pinned."""
    p = products[SLUG]
    assert p["description"] == APPROVED_INTRO
    assert p["intro"] == APPROVED_INTRO
    assert {"ingredients", "intro", "description"} <= set(p["copy_pinned"])


def test_the_corrections_file_pins_the_same_panel():
    """Spec: without the corrections entry, generate_panels_from_db.py --write can
    overwrite the panel. The real replay (apply_corrections) restores it over a stale
    copy, and leaves OcuHeal's panel as it was."""
    import copy
    from scripts.apply_enrichment import apply_corrections
    corr = json.load(open(os.path.join(ROOT, "data", "products-manual-corrections.json")))
    assert [(i["name"], i["dose"]) for i in corr[SLUG]["ingredients"]] == PANEL
    stale = copy.deepcopy(json.load(open(PRODUCTS))["products"])
    stale[SLUG]["ingredients"] = [{"name": "Vitamin A (Retinol)", "dose": "0.1%"}]
    ocu_before = copy.deepcopy(stale["ocuheal-eye-drops"]["ingredients"])
    apply_corrections(stale, corr)
    assert [(i["name"], i["dose"]) for i in stale[SLUG]["ingredients"]] == PANEL
    assert stale["ocuheal-eye-drops"]["ingredients"] == ocu_before


def test_every_row_links_to_a_page_named_from_its_new_name():
    """Spec: each row's slug is built from its new name, and no old slug survives. The
    Cineraria page returned 404 before this change; the renamed row now opens it."""
    from dashboard import ingredients as I
    I._name_index.cache_clear()
    slugs = [I.slugify(n) for n, _d in PANEL]
    assert "cineraria-cineraria-maritima" in slugs
    assert "vitamin-a-retinyl-acetate" in slugs
    assert not {"vitamin-a-retinol", "cineraria-cineraria-maritima-succus"} & set(slugs)
    for s in slugs:
        assert I.resolve(s), s
