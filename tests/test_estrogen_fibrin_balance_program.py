"""Estrogen and Fibrin Balance Program, with the Fibrosolve, Fibrolysis Factors and
Estro-Clear fixes (spec production/05 Formulations/_store-updates/
2026-10-09-estrogen-fibrin-balance-program.md, approved by Glen 2026-10-09).

The bottles on the shelf carry Fibrosolve's and Fibrolysis Factors' June 2026 labels,
so the store follows them. Every text here is Glen's approved wording, pinned verbatim.
The chat quotes a pinned product's description, which is why the old doses had to go
from `description` as well as `directions`.
"""
import importlib
import json
import os
import re

import pytest

from tests.card_1453_warnings import WARNINGS as CARD_1453

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUNDLE = "estrogen-fibrin-balance-program"
THREE = ("fibrosolve", "fibrolysis-factors", "estro-clear")

FS_DESC = ("Systemic proteolytic enzyme complex with a proprietary bromelain and protease blend. "
           "Take 1 to 2 capsules a day between meals, or as guided. Not for use with anticoagulant "
           "or antiplatelet medication, with a bleeding disorder, during pregnancy, or within about "
           "two weeks of surgery.")
FS_DIR = "Take 1 to 2 capsules a day between meals, or as guided."
FS_WARN = ("Not for use with anticoagulant or antiplatelet medication, with a bleeding disorder, "
           "during pregnancy, or within about two weeks of surgery.")
FF_DESC = ("Botanical formula, five standardized actives at 487.5 mg per capsule. Take 1 to 3 "
           "capsules a day with food, or as guided.")
FF_DIR = "Take 1 to 3 capsules a day with food, or as guided."
EC_DESC = ("Estrogen metabolism and clearance support, nine actives at about 497 mg per capsule. "
           "Third SKU of the Fibrolysis line, alongside Fibrosolve and Fibrolysis Factors.")
EC_DIR = ("Take 1 capsule 1 to 2 times daily with oils or a fatty meal, or as guided. Keep the bottle tightly "
          "closed and dry.")
# Iodine line merged 2026-10-31: Glen "yes" in the marketing tab
# (marketing/04 Copy/iodine-caution-merge-2026-10-31/).
EC_WARN = ("Contains piperine, which can raise blood levels of some medications. Consult your "
           "health professional before use with medications, hormone-sensitive conditions, "
           "pregnancy, or nursing. Each capsule contains about 150 mcg of iodine, the adult "
           "daily requirement. At 2 capsules daily this is about 300 mcg. If you have a thyroid "
           "condition or take other iodine products, consult your health professional before use.")
BUNDLE_INTRO = (
    "The Estrogen and Fibrin Balance Program includes Fibrosolve, Fibrolysis Factors and "
    "Estro-Clear. Take Fibrosolve 1 to 2 capsules a day between meals. Take Fibrolysis Factors 1 "
    "to 3 capsules a day with food. Take Estro-Clear 1 capsule 1 to 2 times a day with oils or a "
    "fatty meal. Each product may be taken as guided.\n\n"
    "Cautions: Fibrosolve is not for use with anticoagulant or antiplatelet medication, with a "
    "bleeding disorder, during pregnancy, or within about two weeks of surgery. Estro-Clear "
    "contains piperine, which can raise blood levels of some medications. Consult your health "
    "professional before use with medications, hormone-sensitive conditions, pregnancy, or "
    "nursing. Each Estro-Clear capsule contains about 150 mcg of iodine, the adult daily "
    "requirement. At 2 capsules daily this is about 300 mcg. If you have a thyroid condition "
    "or take other iodine products, consult your health professional before use.")
# The Estro-Clear part revised 2026-10-31: Glen "yes", marketing tab
# (marketing/04 Copy/iodine-caution-merge-2026-10-31/program-intro.md).
BUNDLE_DESC = ("Fibrosolve, Fibrolysis Factors and Estro-Clear together, for 10% less than the "
               "three bought separately.")
SERVED_ALLOWLIST = {"intro", "description", "reviews", "cta", "related"}


@pytest.fixture(scope="module")
def products():
    return json.load(open(os.path.join(ROOT, "data", "products.json")))["products"]


@pytest.fixture(scope="module")
def corrections():
    return json.load(open(os.path.join(ROOT, "data", "products-manual-corrections.json")))


@pytest.mark.parametrize("slug,desc,directions,warning", [
    ("fibrosolve", FS_DESC, FS_DIR, FS_WARN),
    ("fibrolysis-factors", FF_DESC, FF_DIR, CARD_1453["fibrolysis-factors"]),   # card #1453
    ("estro-clear", EC_DESC, EC_DIR, EC_WARN),
])
def test_label_texts_are_exact(products, slug, desc, directions, warning):
    p = products[slug]
    assert p["description"] == desc
    assert p["directions"] == directions
    assert p.get("warning") == warning


def test_fibrosolve_no_longer_says_empty_stomach(products):
    p = products["fibrosolve"]
    assert "empty stomach" not in p["description"].lower()
    assert "empty stomach" not in p["directions"].lower()
    assert "anti-fibrotic" not in p["description"].lower()
    assert "anti-fibrotic" not in products["fibrolysis-factors"]["description"].lower()


@pytest.mark.parametrize("slug", THREE)
def test_the_corrections_file_matches_so_enrichment_cannot_revert(products, corrections, slug):
    for field in ("description", "directions", "warning", "ingredients"):
        assert corrections[slug].get(field) == products[slug].get(field), (slug, field)


def test_the_enrichment_replay_restores_the_approved_texts(products, corrections):
    """Overwrite the approved fields with junk, then run apply_enrichment's own replay.
    Every approved value must come back. The replay never sets copy_pinned or
    content_since, and main() writes the whole record back, so those stay as they are."""
    import copy
    from scripts.apply_enrichment import apply_corrections
    approved = copy.deepcopy(products)
    damaged = copy.deepcopy(products)
    for slug in THREE + (BUNDLE,):
        for field in ("intro", "description", "directions", "warning", "ingredients"):
            if field in damaged[slug]:
                damaged[slug][field] = [{"name": "junk", "dose": "1 mg"}] if field == "ingredients" else "junk"
    apply_corrections(damaged, copy.deepcopy(corrections))
    for slug in THREE + (BUNDLE,):
        for field in ("intro", "description", "directions", "warning", "ingredients"):
            if field == "ingredients" and slug == BUNDLE:
                continue  # empty list: nothing to restore, nothing junk can reach a page
            assert damaged[slug].get(field) == approved[slug].get(field), (slug, field)
        # The replay leaves no other trace on these four records.
        rest = set(approved[slug]) - {"ingredients"}
        assert {f: damaged[slug].get(f) for f in rest} == {f: approved[slug][f] for f in rest}, slug


@pytest.mark.parametrize("slug", THREE + (BUNDLE,))
def test_content_since_is_a_utc_timestamp(products, slug):
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", products[slug]["content_since"])


def test_the_pins_carry_these_texts_into_the_chat(products):
    assert products["fibrosolve"]["copy_pinned"] == ["description", "ingredients", "research"]
    assert products["fibrolysis-factors"]["copy_pinned"] == ["description", "ingredients"]
    # Estro-Clear also pins its research-checked texts and roles (tests/test_estro_clear_roles.py).
    assert products["estro-clear"]["copy_pinned"][:2] == ["description", "ingredients"]
    assert products["fibrosolve"]["ingredients_source"] == "label-2026-06"


def test_fibrosolve_is_drcaps():
    from dashboard.capsule_copy import capsule_kind
    assert capsule_kind("fibrosolve") == "drcaps"


def test_the_bundle_record(products):
    b = products[BUNDLE]
    assert b["name"] == "Estrogen and Fibrin Balance Program"
    assert b["bundle"] is True and b["price_rule"] == "components_less_10pct"
    assert b["price_cents"] == 18900 and b["autoship_eligible"] is True
    assert b["bundle_component_slugs"] == [{"slug": s, "qty": 1} for s in THREE]
    assert b["intro"] == BUNDLE_INTRO
    assert b["description"] == BUNDLE_DESC
    assert b["ingredients"] == [] and b["benefits"] == []
    assert b["how_it_works"] == "" and b["research"] == ""
    assert b["copy_pinned"] == ["intro", "description", "research", "ingredients", "benefits"]
    assert "bundle_description" not in b
    assert "fibroid" not in json.dumps(b).lower()
    from dashboard.sales_images import ai_images_off
    assert ai_images_off(BUNDLE)


def test_a_bundle_with_no_research_text_drops_the_research_section():
    from dashboard.product_page_sections import filter_sections
    secs = [{"id": i} for i in ("intro", "description", "research", "cta")]
    ids = lambda **kw: [s["id"] for s in filter_sections(secs, has_ingredients=False,
                                                          has_own_video=False, **kw)]
    assert ids(is_bundle=True, has_research_text=False) == ["intro", "description", "cta"]
    assert "research" in ids(is_bundle=True, has_research_text=True)
    assert "research" in ids(is_bundle=False, has_research_text=False)


@pytest.fixture
def fresh_app(monkeypatch, tmp_path):
    """Its own data dir and a fresh catalog from data/products.json, so this does not
    depend on what earlier tests in the run did to app's in-memory products."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SALES_PAGES_ENABLED", "true")
    # AI copy on, so an unpinned section would carry an "ai" marker and fail the
    # allowlist test below.
    monkeypatch.setenv("SALES_PAGES_AI_COPY", "true")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as appmod
    importlib.reload(appmod)
    appmod.app.config["TESTING"] = True
    # The AI step marks unpinned sections only once its table exists; without it the
    # step is skipped and the allowlist test could not see an unpinned section.
    from dashboard import db, sales_pages
    with db.connect(appmod.LOG_DB) as cx:
        sales_pages.init_table(cx)
    yield appmod
    # Put the environment back, then reload again, so later tests in the same run do not
    # inherit this temp data dir and AI-copy setting. A test that passed alone failed in
    # the full CI run on #1956 for exactly this.
    monkeypatch.undo()
    importlib.reload(appmod)


def test_the_bundle_page_serves_only_its_approved_sections(fresh_app):
    c = fresh_app.app.test_client()
    data = c.get(f"/begin/product-page-data/{BUNDLE}").get_json()
    ids = [s["id"] for s in data["sections"]]
    assert set(ids) <= SERVED_ALLOWLIST, ids
    assert {"intro", "description", "cta"} <= set(ids)
    assert not any(s.get("ai") for s in data["sections"])
    intro = next(s for s in data["sections"] if s["id"] == "intro")["body"]
    assert intro == BUNDLE_INTRO
    pd = c.get(f"/begin/product-data/{BUNDLE}").get_json()
    assert pd["price_cents"] == 18900


def test_fibrosolve_page_serves_the_label_panel_and_drcaps(fresh_app):
    data = fresh_app.app.test_client().get("/begin/product-page-data/fibrosolve").get_json()
    body = next(s for s in data["sections"] if s["id"] == "ingredients")["body"]
    assert [i["name"] for i in body["ingredients"]][-1] == "Protease (Aspergillus niger)"
    assert body["directions"] == FS_DIR
    assert next(s for s in data["sections"] if s["id"] == "caution")["body"] == FS_WARN
    from dashboard.capsule_copy import CAPSULE_COPY
    assert body["capsule"]["text"] == CAPSULE_COPY["drcaps"]["text"]
    assert "pullulan" not in json.dumps(body).lower()


def test_fibrosolve_serves_no_generated_research_text(fresh_app, monkeypatch):
    # The regenerated "How it works" added "on an empty stomach" to the label's "between
    # meals" (formulation-9d, 2026-10-09). Research is pinned, so no AI text is served.
    monkeypatch.setattr(fresh_app, "_product_how",
                        lambda p: "Take one to two capsules on an empty stomach.")
    data = fresh_app.app.test_client().get("/begin/product-page-data/fibrosolve").get_json()
    assert "empty stomach" not in json.dumps(data).lower()


@pytest.mark.parametrize("question,directions", [
    ("How much Fibrolysis Factors should I take?", FF_DIR),
    ("How much Estro-Clear should I take?", EC_DIR),
    ("How much Fibrosolve should I take?", FS_DIR),
])
def test_the_chat_carries_each_products_label_dose(fresh_app, question, directions):
    block = fresh_app._named_product_facts(question)
    assert block and directions in block, question


def test_another_bundle_keeps_its_research_when_generation_returns_nothing(fresh_app, monkeypatch):
    # Review round 1: the drop must not reach a bundle that never pinned "research".
    monkeypatch.setattr(fresh_app, "_product_how", lambda p: "")
    data = fresh_app.app.test_client().get(
        "/begin/product-page-data/macular-wellness-program").get_json()
    assert "research" in [s["id"] for s in data["sections"]]


def test_a_bundle_dose_question_carries_the_programs_doses_and_cautions(fresh_app):
    block = fresh_app._named_product_facts(
        "How much of the Estrogen and Fibrin Balance Program should I take?")
    assert BUNDLE_INTRO in block
    for dose in ("Fibrosolve 1 to 2 capsules a day between meals",
                 "Fibrolysis Factors 1 to 3 capsules a day with food",
                 "Estro-Clear 1 capsule 1 to 2 times a day"):
        assert dose in block
    assert BUNDLE_INTRO.split("\n\n")[1] in block


def test_a_lowercase_bundle_question_gets_the_whole_intro(fresh_app):
    block = fresh_app._named_product_facts(
        "how much of the estrogen and fibrin balance program should i take?")
    assert BUNDLE_INTRO in block


@pytest.mark.parametrize("question,slug", [
    ("how much fibrosolve should i take", "fibrosolve"),
    ("is estro-clear safe?", "estro-clear"),
    ("how much fibrolysis factors should i take?", "fibrolysis-factors"),
])
def test_lowercase_names_clients_type(fresh_app, question, slug):
    assert slug in fresh_app._named_product_spans(question, fresh_app._PRODUCTS["products"])


def test_fibrolysis_in_ordinary_wording_matches_nothing(fresh_app):
    assert fresh_app._named_product_spans("fibrolysis factors in the blood",
                                          fresh_app._PRODUCTS["products"]) == {}


@pytest.mark.parametrize("question", [
    "what is the appestat?", "what is the appestat and how does it work",
    "whats the angiostasis?", "how much of the clear the way for my lymph"])
def test_the_article_cue_is_for_the_program_name_only(fresh_app, question):
    # Review round 3: "the appestat" is the body's appetite set point.
    assert fresh_app.named_product_facts_block(question) == "", question


def test_what_is_in_it_gets_the_pinned_label_panel(fresh_app):
    block = fresh_app._named_product_facts("What is in Fibrosolve?")
    assert "- Lumbrokinase: 18 mg (20,000 IU/mg)" in block
    assert "- Protease (Aspergillus niger)" in block
    assert "15 mg" not in block


def test_a_product_without_pinned_ingredients_gets_no_panel(fresh_app):
    # Estro-Clear was the example until its ingredients were pinned (2026-10-10).
    # Bone Builder was next, until its December label was pinned (2026-12-16).
    block = fresh_app._named_product_facts("What is in Stone Solvent?")
    assert "### Stone Solvent" in block and "from the label:" not in block


def test_each_program_product_carries_its_own_page(fresh_app):
    block = fresh_app._named_product_facts("What is the Estrogen and Fibrin Balance Program?")
    for slug in ("fibrosolve", "fibrolysis-factors", "estro-clear"):
        assert f"/begin/product/{slug}\n" in block + "\n", slug


def test_a_retired_component_links_to_its_survivor(fresh_app):
    products = fresh_app._PRODUCTS["products"]
    assert fresh_app._named_facts_survivor("msm-syntropy-powder", products) == "msm-syntropy"
    assert fresh_app._named_facts_survivor("fibrosolve", products) == "fibrosolve"
    assert fresh_app._named_facts_survivor("no-such-product", products) is None


def test_a_waiting_list_product_says_so(fresh_app):
    block = fresh_app._named_product_facts("Can I order Scar Soft Drink?")
    assert ("Availability: Scar Soft Drink is not ready to order yet. "
            "Join the waiting list on its page.") in block


def test_a_waiting_list_product_carries_no_unapproved_description(fresh_app):
    block = fresh_app._named_product_facts("Can I order Scar Soft Drink?")
    assert "1 scoop 2 times a day" not in block


def test_the_survivor_is_never_retired_info_only_or_never_recommended(fresh_app):
    products = {"old": {"inactive": True}, "older": {"inactive": True, "superseded_by": "old"},
                "ext": {"info_only": True}, "live": {}}
    assert fresh_app._named_facts_survivor("old", products) is None
    assert fresh_app._named_facts_survivor("older", products) is None
    assert fresh_app._named_facts_survivor("ext", products) is None
    assert fresh_app._named_facts_survivor("live", products) == "live"
    banned = next(iter(fresh_app._DO_NOT_RECOMMEND_FACTS))
    assert fresh_app._named_facts_survivor(banned, {banned: {}}) is None


def test_the_panel_hides_zero_mg_note_rows(fresh_app, monkeypatch):
    fs = dict(fresh_app._PRODUCTS["products"]["fibrosolve"])
    fs["ingredients"] = fs["ingredients"] + [{"name": "Future Note Herb", "dose": "0 mg"}]
    monkeypatch.setitem(fresh_app._PRODUCTS["products"], "fibrosolve", fs)
    block = fresh_app._named_product_facts("What is in Fibrosolve?")
    assert "Lumbrokinase" in block and "Future Note Herb" not in block


def test_an_unpinned_waiting_list_product_carries_no_dose_or_caution(fresh_app, monkeypatch):
    sd = dict(fresh_app._PRODUCTS["products"]["scar-soft-drink"])
    sd.update(directions="Take 9 scoops.", warning="Unapproved caution.")
    monkeypatch.setitem(fresh_app._PRODUCTS["products"], "scar-soft-drink", sd)
    block = fresh_app._named_product_facts("Can I order Scar Soft Drink?")
    assert "Availability:" in block and "No dose or ingredient text is approved" in block
    assert "9 scoops" not in block and "Unapproved caution" not in block


FF_PANEL = [
    ("Green Tea Extract, Organic (98% Polyphenols / 50% EGCG)", "200 mg"),
    ("Salvianolic Acid B 20% (Salvia miltiorrhiza)", "125 mg"),
    ("Trans-Resveratrol 98% (Polygonum cuspidatum)", "75 mg"),
    ("Frankincense: Boswellic Acid 95% (Boswellia serrata)", "50 mg"),
    ("Gotu Kola Asiaticosides 80% (Centella asiatica)", "37.5 mg"),
]
FF_PAGES = {"Trans-Resveratrol 98% (Polygonum cuspidatum)": "trans-resveratrol",
            "Frankincense: Boswellic Acid 95% (Boswellia serrata)":
                "frankincense-boswellia-serrata",
            "Gotu Kola Asiaticosides 80% (Centella asiatica)": "gotu-kola-centella-asiatica"}


def test_fibrolysis_factors_carries_glens_approved_panel(products, corrections):
    # Glen, 2026-10-10, formulation tab: "proposed, plus add Frankincense to the
    # proposed description of Boswellia".
    for src in (products, corrections):
        ings = src["fibrolysis-factors"]["ingredients"]
        assert [(i["name"], i["dose"]) for i in ings] == FF_PANEL
    assert products["fibrolysis-factors"]["copy_pinned"] == ["description", "ingredients"]


def test_renamed_lines_keep_their_ingredient_pages(fresh_app):
    data = fresh_app.app.test_client().get(
        "/begin/product-page-data/fibrolysis-factors").get_json()
    body = next(s for s in data["sections"] if s["id"] == "ingredients")["body"]
    got = {i["name"]: i["slug"] for i in body["ingredients"]}
    for name, slug in FF_PAGES.items():
        assert got[name] == slug
    assert not any("page_slug" in i or "page_name" in i for i in body["ingredients"])
    from dashboard import ingredients as ing
    ing._name_index.cache_clear()
    for slug in FF_PAGES.values():
        info = ing.resolve(slug)
        assert info, slug
        assert "fibrolysis-factors" in [f["slug"] for f in ing.formulations_with(info["name"])]


def test_what_is_in_fibrolysis_factors_gets_the_panel(fresh_app):
    block = fresh_app._named_product_facts("What is in Fibrolysis Factors?")
    for name, dose in FF_PANEL:
        assert f"- {name}: {dose}" in block
    assert "page_slug" not in block


def test_a_renamed_line_opens_no_second_page():
    from dashboard import ingredients as ing
    ing._name_index.cache_clear()
    idx = ing._name_index()
    for name in ("Frankincense: Boswellic Acid 95% (Boswellia serrata)",
                 "Gotu Kola Asiaticosides 80% (Centella asiatica)"):
        assert ing.slugify(name) not in idx, name


def test_the_public_product_data_carries_no_routing_keys(fresh_app):
    data = fresh_app.app.test_client().get("/begin/product-data/fibrolysis-factors").get_json()
    assert not any("page_slug" in i or "page_name" in i for i in data["ingredients"])
    assert [i["name"] for i in data["ingredients"]] == [n for n, _ in FF_PANEL]


def test_research_still_matches_the_old_page_names():
    from dashboard import product_content as pc
    norms = [pc._norm_ing(n) for i in [{"name": "Gotu Kola Asiaticosides 80% (Centella asiatica)",
                                        "page_name": "Gotu kola (Centella asiatica)"}]
             for n in (i["name"], i["page_name"])]
    assert pc._ingredient_in_product("Gotu kola (Centella asiatica)", norms)


EC_PEPPER = "Black pepper extract (Piper nigrum), 95% piperine"


def test_estro_clear_pepper_line_names_its_species(products, corrections):
    # Glen, 2026-10-10, formulation tab: keep the store's names, add the species to
    # the black pepper line. Its ingredient page keeps the slug it was built under.
    for src in (products, corrections):
        line = next(i for i in src["estro-clear"]["ingredients"] if "piperine" in i["name"])
        assert (line["name"], line["dose"]) == (EC_PEPPER, "5 mg")
        assert line["page_slug"] == "black-pepper-extract-95-piperine"
    assert products["estro-clear"]["ingredients"] == corrections["estro-clear"]["ingredients"]


def test_estro_clear_pepper_line_keeps_its_page(fresh_app):
    data = fresh_app.app.test_client().get(
        "/begin/product-page-data/estro-clear").get_json()
    body = next(s for s in data["sections"] if s["id"] == "ingredients")["body"]
    got = {i["name"]: i["slug"] for i in body["ingredients"]}
    assert got[EC_PEPPER] == "black-pepper-extract-95-piperine"
    assert not any("page_slug" in i or "page_name" in i for i in body["ingredients"])
    pub = fresh_app.app.test_client().get("/begin/product-data/estro-clear").get_json()
    assert not any("page_slug" in i or "page_name" in i for i in pub["ingredients"])


def test_what_is_in_estro_clear_gets_all_nine_lines(fresh_app, products):
    block = fresh_app._named_product_facts("What is in Estro-Clear?")
    for i in products["estro-clear"]["ingredients"]:
        assert f"- {i['name']}: {i['dose']}" in block
    assert "page_slug" not in block
