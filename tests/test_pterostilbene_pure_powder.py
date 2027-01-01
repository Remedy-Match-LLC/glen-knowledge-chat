"""Pterostilbene Pure Powder, listed as a Pure Powder at $40.

Glen, 2026-10-26, production tab: "add it to the list while you work on the sales page
in parallel ... or after it's on the list for me now." He was invoicing a jar that day.
He approved the intro and description the same day ("approve"), as a follow-up.
Spec: production/05 Formulations/_store-updates/2026-10-26-pterostilbene-pure-powder.md.
"""
import importlib
import json
import pathlib

import pytest

from dashboard.pure_powders import PURE_POWDER_NAMES

REPO = pathlib.Path(__file__).resolve().parent.parent
KEY = "pterostilbene-pure-powder"
NAME = "Pterostilbene Pure Powder"
INTRO = "Pterostilbene Pure Powder is trans-pterostilbene at 98% purity."
DESCRIPTION = ("Pterostilbene is a polyphenol of the stilbene family, the same family as "
               "resveratrol.\n\nFour orange scoops hold 48 mg.")


def _product():
    catalog = json.loads((REPO / "data" / "products.json").read_text(encoding="utf-8"))
    return dict(catalog["products"][KEY], slug=KEY)


def test_the_key_is_what_the_store_makes_from_the_name():
    import app as a
    assert a._slugify_product(NAME) == KEY


def test_the_entry_carries_the_label_fields_and_the_approved_copy():
    p = _product()
    assert (p["name"], p["price_cents"], p["fmp_id"], p["bottle_type"]) == (
        NAME, 5000, "1204", "30 g")  # card 1887: $40 -> $50 from 2027-01-01
    # The words on the jar label Glen printed 2026-10-26.
    assert p["ingredients"] == [{"name": "Pterostilbene 98% (trans-Pterostilbene)",
                                 "dose": "48 mg"}]
    assert p["directions"] == "Take 4 orange scoops 1 to 2 times daily, or as guided."
    assert p["miron_glass"] is False
    assert p["copy_pinned"] == ["ingredients", "intro", "description", "research",
                                "directions", "benefits"]
    assert p["intro"] == INTRO and p["description"] == DESCRIPTION
    for left_out in ("how_it_works", "regular_cents", "qbo_item_id"):
        assert left_out not in p, left_out


def test_the_matcher_never_recommends_it():
    import app as a
    assert a._ff_auto_excluded(NAME) and a._ff_auto_excluded(NAME.lower())


def test_the_matcher_exclusion_rests_on_the_name_list(monkeypatch):
    import app as a
    from dashboard import pure_powders
    monkeypatch.setattr(pure_powders, "PURE_POWDER_NAMES",
                        PURE_POWDER_NAMES - {"pterostilbene pure powder"})
    monkeypatch.setattr(pure_powders, "PURE_POWDER_SLUGS",
                        pure_powders.PURE_POWDER_SLUGS - {KEY})
    assert not a._ff_auto_excluded(NAME)


def test_checkout_gives_no_volume_curve_and_the_pure_powder_floor():
    import app as a
    p = _product()
    # The name alone also triggers these, so the stored fields are checked first.
    assert (p["volume_eligible"], p["sku_discount_floor_pct"], p["sku_points_floor_pct"]) == (
        False, 0.75, 0.75)
    item = a._engine_item(p, 3)
    assert item["volume_eligible"] is False
    assert item["product"]["sku_discount_floor_pct"] == 0.75
    assert item["product"]["sku_points_floor_pct"] == 0.75


def test_the_chat_can_link_it_but_is_told_not_to_volunteer_it():
    aliases = json.loads((REPO / "data" / "product-aliases.json").read_text(encoding="utf-8"))
    assert aliases["aliases"][NAME]["url"] == \
        "https://myhealingoasis.com/begin/product/pterostilbene-pure-powder"
    src = (REPO / "app.py").read_text(encoding="utf-8")
    sentence = src[src.index("The pure powders ("):]
    sentence = sentence[:sentence.index("do not volunteer or recommend them")]
    assert NAME in sentence


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    # Reloaded as the other order-list tests do: in the full suite an earlier test's
    # state made the unreloaded module miss this product (CI, 2026-10-27).
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    return a


def test_the_order_forms_product_list_offers_it_at_fifty_dollars(appmod, monkeypatch):
    """Glen adds it from New Order, which reads /api/products?all=1."""
    import dashboard
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "test-secret")
    monkeypatch.setattr(dashboard, "CONSOLE_SECRET", "test-secret")
    r = appmod.app.test_client().get("/api/products?all=1",
                                     headers={"X-Console-Key": "test-secret"})
    assert r.status_code == 200
    by = {p["slug"]: p for p in r.get_json()["products"]}
    assert by[KEY]["name"] == NAME
    assert by[KEY]["price_cents"] == 5000  # card 1887: $40 -> $50 from 2027-01-01


def test_the_page_shows_the_approved_copy_and_never_the_card(appmod, monkeypatch):
    """Production checks both texts word for word after deploy."""
    monkeypatch.setattr(appmod, "_product_card",
                        lambda p: {"description": "AI CARD MARKER supports the nervous system",
                                   "ingredients": [], "benefits": []})
    monkeypatch.setattr(appmod, "_product_how", lambda p: "AI HOW MARKER")
    monkeypatch.setattr(appmod, "_SALES_AI_COPY_ENABLED", True)
    # A cached AI draft for every section: only the pin keeps it off the page.
    import contextlib
    from dashboard import sales_pages
    monkeypatch.setattr(appmod.db, "connect", lambda *a, **k: contextlib.nullcontext(None))
    monkeypatch.setattr(sales_pages, "reset_if_older", lambda *a, **k: None)
    monkeypatch.setattr(sales_pages, "get_section", lambda cx, slug, section: "AI DRAFT MARKER")
    c = appmod.app.test_client()
    d = c.get(f"/begin/product-page-data/{KEY}").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["intro"]["body"] == INTRO
    assert secs["description"]["body"] == DESCRIPTION
    for url in (f"/begin/product-page-data/{KEY}", f"/begin/product-data/{KEY}"):
        dump = json.dumps(c.get(url).get_json())
        for marker in ("AI CARD MARKER", "AI HOW MARKER", "AI DRAFT MARKER"):
            assert marker not in dump, (url, marker)
