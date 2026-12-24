"""Bone Builder's five approved phrases (Glen, card #1275, 2026-12-17), fixed in place."""
import hashlib
import json
import os
import sqlite3

import pytest

import app as appmod
from dashboard import sales_pages

SLUG = "bone-builder"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRODUCTS = json.load(open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8"))
PRODUCTS = PRODUCTS.get("products", PRODUCTS)
DRAFT = "AN AI DRAFT that must never be shown"

NEW = {
    "intro": [
        "The addition of vitamin D3, vitamin C, bamboo silica, and polyphenols from sources like "
        "Eucommia supports the collagen matrix your bones depend on",
        "Bone Builder provides nutrients that help your bones maintain strength and density."],
    "description": [
        "Bone Builder is for adults looking to make the minerals in their diet work harder, whether "
        "through food or supplementation. It supports active bone maintenance and is designed to "
        "work particularly well"],
    "research": [
        "berberine, polyphenols from multiple plant sources, and DHEA sulfate and pregnenolone, "
        "which are hormones"],
    "learn": ["The formula also contains DHEA sulfate and pregnenolone, which are hormones."],
}
OLD = ["throughout life", "anyone looking", "at any age", "sources like bamboo silica",
       "compounds that support healthy hormone balance", "plant sterols", "precursor compounds"]

# The whole of each text, so no other word can move. On 2026-12-17 undoing the five edits
# gave back the live page exactly, and Glen's description matched the record before this change.
WHOLE = {
    "intro": "68d0402056c980f051aaf6751acb3fb6fe6d65360615e37214b370208b2de807",
    "description": "9bdff96f104870f37511f305910cb5231c08817cb0cfc7687c717da3f4be5167",
    "research": "508ae0cda3d2cebd8a2519dbe5367bebcf0ab28860d6d9e685d1e250c17e0c8e",
    "learn": "eed75bb5d48488c6e39c6af79d13c12ad3d4e0263cf296b66ceded555dae56c0",
}
GLENS_DESCRIPTION = "8fc1166c81a7496b20b3cf95e91005745653bf62e05bad7ea2e24c90ef5d170c"


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def page(monkeypatch, tmp_path):
    """The page with AI copy on and a saved draft waiting for every section."""
    log = str(tmp_path / "log.db")
    monkeypatch.setattr(appmod, "LOG_DB", log)
    monkeypatch.setattr(appmod, "_SALES_AI_COPY_ENABLED", True)
    with sqlite3.connect(log) as cx:
        sales_pages.init_table(cx)
        for s in ("intro", "description", "research"):
            sales_pages.upsert_section(cx, SLUG, s, DRAFT)
        cx.execute("UPDATE sales_pages SET generated_at='2099-01-01T00:00:00+00:00'")
    c = appmod.app.test_client()
    data = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    secs = {s["id"]: s for s in data["sections"]}
    learn = c.get(f"/begin/learn-data/{SLUG}").get_json()["markdown"]
    return c, secs, {"intro": secs["intro"]["body"], "description": secs["description"]["body"],
                     "research": secs["research"]["body"]["how_it_works"], "learn": learn}


def test_the_five_approved_phrases_are_served(page):
    _, _, text = page
    for where, phrases in NEW.items():
        for phrase in phrases:
            assert text[where].count(phrase) == 1, (where, phrase)
    for old in OLD:
        assert old not in " ".join(text.values()), old


def test_no_other_word_changed(page):
    assert {k: _sha(v) for k, v in page[2].items()} == WHOLE


def test_no_ai_draft_can_replace_them(page):
    c, secs, text = page
    assert DRAFT not in json.dumps(secs) + text["learn"]
    for s in ("intro", "description", "research"):
        assert "ai" not in secs[s], s
        assert c.get(f"/begin/product-page-gen/{SLUG}/{s}").status_code == 404


def test_the_overview_is_laid_out_as_before(page):
    assert "keep_breaks" not in page[1]["description"]


def test_the_buy_page_keeps_its_own_text(page, monkeypatch):
    """Blind review, 2026-12-17: pinning `research` had swapped the buy page's words too."""
    monkeypatch.setattr(appmod, "_product_how", lambda p: "The buy page's own text.")
    c = page[0]
    assert c.get(f"/begin/product-data/{SLUG}").get_json()["how_it_works"] == "The buy page's own text."
    secs = {s["id"]: s for s in c.get(f"/begin/product-page-data/{SLUG}").get_json()["sections"]}
    assert _sha(secs["research"]["body"]["how_it_works"]) == WHOLE["research"]


def test_the_chat_and_reports_keep_glens_own_description(page):
    p = PRODUCTS[SLUG]
    assert _sha(p["description"]) == GLENS_DESCRIPTION
    assert p["copy_pinned"] == ["ingredients", "directions"]
    assert not {"intro", "how_it_works", "learn_markdown"} & set(p)
    card = page[0].get(f"/begin/product-data/{SLUG}").get_json()
    assert card["description"] == p["description"]


@pytest.mark.parametrize("bad", [None, "text", [], {"intro": ""}, {"intro": 5, "description": "  "},
                                 {"other": "x"}])
def test_a_malformed_page_text_is_ignored(bad):
    assert appmod._page_text({"page_text": bad}) == {}


def test_a_product_without_page_text_is_unchanged():
    # Card #1519 pinned Astaxanthin's page text too (tests/test_card_1519_astaxanthin_page_text.py),
    # and card 1559 SeaAminos' Learn more (tests/test_seaamino_powder_one_ingredient.py).
    assert sorted(s for s, p in PRODUCTS.items() if isinstance(p, dict) and "page_text" in p) == sorted(
        [SLUG, "macular-wellness-astaxanthin", "seaaminos"])
    assert appmod._page_text({}) == {} == appmod._page_text(None)


def test_a_catalog_rebuild_restores_the_text():
    from scripts.apply_enrichment import apply_corrections
    corr = json.load(open(os.path.join(ROOT, "data", "products-manual-corrections.json"),
                          encoding="utf-8"))[SLUG]
    p = json.loads(json.dumps(PRODUCTS[SLUG]))
    for k in ("page_text", "copy_pinned"):
        p.pop(k)
    apply_corrections({SLUG: p}, {SLUG: corr})
    for k in ("page_text", "copy_pinned"):
        assert p[k] == PRODUCTS[SLUG][k], k
