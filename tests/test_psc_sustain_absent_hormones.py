"""PSC Protect and Sustain never name a hormone their recipe does not hold (2026-12-16).

The AI-written Learn more text named pregnenolone, DHEA and 7-keto, from the OLD store page.
Neither the recipe nor the app's list has them. The live text is pinned with only those names
cut, so the writer cannot bring them back. PSC Protect keeps vinpocetine until production
has checked the shelf bottles."""
import json
import re

import pytest

HORMONES = re.compile(r"pregnenolone|dhea|7-?\s?keto", re.I)
SLUGS = ["psc-protect", "sustain"]
WARNINGS = {
    "psc-protect": (
        "Consult your health professional before use if you take prescription medications"
        ", have a hormone-sensitive condition, or are pregnant, breastfeeding, or plannin"
        "g surgery. This formula may affect bleeding, blood sugar and calcium levels. Eac"
        "h capsule supplies 5,000 IU of vitamin D3, so count any other vitamin D you take"
        "."
    ),
    "sustain": (
        "This formula contains vinpocetine, so do not use it if you are pregnant or could"
        " become pregnant."
    ),
}


@pytest.fixture(scope="module")
def products():
    return json.load(open("data/products.json", encoding="utf-8"))["products"]


@pytest.mark.parametrize("slug", SLUGS)
def test_the_learn_page_and_research_section_are_pinned_and_name_no_hormone(products, slug, monkeypatch):
    import app
    p = products[slug]
    assert p["copy_pinned"] == ["research"]

    class NoWriter:
        @staticmethod
        def get_or_generate(product, kind, **_kw):
            assert kind == "card", f"{slug} asked the AI for {kind}"
            return {"content": {}, "sources": []}
    monkeypatch.setattr(app, "_product_content", NoWriter)
    d = app.app.test_client().get(f"/begin/learn-data/{slug}").get_json()
    assert d["markdown"] == p["learn_markdown"] and len(d["markdown"]) > 1500
    for text in (d["markdown"], p["how_it_works"], json.dumps(p["ingredients"])):
        assert not HORMONES.search(text)
    assert "## Sources" not in d["markdown"]


@pytest.mark.parametrize("slug", SLUGS)
def test_the_warning_and_the_vinpocetine_wording_stay(products, slug):
    assert products[slug]["warning"] == WARNINGS[slug]
    assert "Vinpocetine" in products[slug]["learn_markdown"]


@pytest.mark.parametrize("slug", SLUGS)
def test_the_product_page_shows_the_pinned_research_and_asks_for_no_new_text(products, slug, monkeypatch):
    import app

    class Writer:
        @staticmethod
        def get_or_generate(product, kind, **_kw):
            return {"content": {"text": "AI DHEA", "markdown": "AI DHEA"}, "sources": []}
    monkeypatch.setattr(app, "_product_content", Writer)
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", True)
    d = app.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    research = next(s for s in d["sections"] if s["id"] == "research")
    assert research["body"]["how_it_works"] == products[slug]["how_it_works"]
    assert "ai" not in research


def test_no_product_lists_the_moringa_common_names_as_an_ingredient(products):
    assert "Moringa 100:1 (Moringa oleifera)" in [i["name"] for i in products["psc-protect"]["ingredients"]]
    assert not [s for s, p in products.items() if "Horseradish tree" in json.dumps(p.get("ingredients") or [])]
