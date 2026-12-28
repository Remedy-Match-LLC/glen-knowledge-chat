"""Infoceutical product pages show no "What this does" intro until replacement wording lands
(Glen, card #1301, 2026-12-28). The page stays up and buyable, and the saved drafts stay."""
import json
import pathlib

import pytest

import app
from dashboard import sales_pages as sp

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRODUCTS = json.loads((ROOT / "data/products.json").read_text())["products"]
ACTIVE = [s for s, p in PRODUCTS.items()
          if "infoceutical" in (p.get("name") or "").lower() and not p.get("inactive")]
AI_INTRO = "MB 4 carries encoded field information."
CARD_INTRO = "Card intro sentence"


@pytest.fixture
def drafts(monkeypatch):
    """The section writer is on, every page has a saved intro draft, and the page is a draft."""
    state = {"state": "draft"}
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", True)
    monkeypatch.setattr(sp, "get_section", lambda cx, slug, sec: AI_INTRO if sec == "intro" else None)
    monkeypatch.setattr(sp, "get_page", lambda cx, slug: dict(state))
    monkeypatch.setattr(app, "_product_card", lambda p: {"description": f"{CARD_INTRO}. More."})
    return state


def page(slug):
    return app.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()


def ids(d):
    return [s["id"] for s in d["sections"]]


def test_every_active_infoceutical_is_held():
    assert len(ACTIVE) == 83
    assert all(app._intro_held(PRODUCTS[s]) for s in ACTIVE)
    assert not any(app._intro_held(p) for s, p in PRODUCTS.items() if s not in ACTIVE
                   and not p.get("inactive"))


@pytest.mark.parametrize("slug", ["mb4-cch", "night", "source"])
def test_held_page_has_no_intro_and_stays_buyable(drafts, slug):
    d = page(slug)
    assert "intro" not in ids(d)
    text = json.dumps(d)
    assert AI_INTRO not in text and CARD_INTRO not in text
    assert "cta" in ids(d) and "description" in ids(d)
    buy = app.app.test_client().get(f"/begin/product-data/{slug}").get_json()
    assert buy["price_cents"] and "intro" not in buy


def test_held_without_the_section_writer(monkeypatch):
    """With drafts off, the intro would be the generated card's first sentence."""
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", False)
    monkeypatch.setattr(app, "_product_card", lambda p: {"description": f"{CARD_INTRO}. More."})
    d = page("mb4-cch")
    assert "intro" not in ids(d) and CARD_INTRO not in json.dumps(d) and "cta" in ids(d)


def test_other_products_keep_their_intro(drafts):
    intro = next(s for s in page("pollen-power")["sections"] if s["id"] == "intro")
    assert intro["body"] == AI_INTRO and intro["ai"] == "cached"


def test_approved_text_still_shows(drafts, monkeypatch):
    # A sales page marked approved hides its intro too: rejuv and ed15-pancreas-driver- are
    # (card #1301, coordinator ruling 2026-12-28).
    drafts["state"] = "approved"
    assert "intro" not in ids(page("night")) and AI_INTRO not in json.dumps(page("night"))
    drafts["state"] = "draft"
    # So does a pinned intro, and an intro in page_text.
    rec = app._PRODUCTS["products"]["night"]
    monkeypatch.setitem(rec, "copy_pinned", ["directions", "intro"])
    monkeypatch.setitem(rec, "intro", "Glen's intro.")
    assert next(s for s in page("night")["sections"] if s["id"] == "intro")["body"] == "Glen's intro."
    monkeypatch.setitem(rec, "copy_pinned", ["directions"])
    monkeypatch.setitem(rec, "page_text", {"intro": "Glen's page intro."})
    assert next(s for s in page("night")["sections"] if s["id"] == "intro")["body"] == "Glen's page intro."


def test_no_draft_served_or_written_by_direct_request(drafts):
    c = app.app.test_client()
    assert c.get("/begin/product-page-gen/mb4-cch/intro").status_code == 404
    r = c.get("/begin/product-page-gen/pollen-power/intro")
    assert r.status_code == 200 and AI_INTRO in r.get_data(as_text=True)


def test_the_page_renders_without_an_intro():
    """The page builds whatever sections arrive; nothing looks the intro up by position."""
    html = (ROOT / "static/begin-product.html").read_text()
    assert "(data.sections || []).forEach(function(sec){" in html
    assert html.count("'intro'") == 2  # the render switch and the no-teaser test only
