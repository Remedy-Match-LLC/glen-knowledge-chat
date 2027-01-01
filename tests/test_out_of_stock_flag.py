"""An out-of-stock product keeps its page and cannot be bought (Glen, 2026-10-16).

Glen: "the shelf is empty now" and "mark it out of stock". Vitamin D Syntropy's new
formula goes in stock on Monday, 19 October. A product with a non-empty `out_of_stock`
string is refused by the same predicate as `waitlist_only`
(practitioner_portal.waitlist_block), so every buying path that refuses a waiting-list
product refuses it too. The buyer reads one line, "{name} is out of stock. {note}", on
the page and in every refusal. Removing the field puts it back on sale.
"""
import json
import os
import re
import sqlite3

import pytest

import app
from dashboard import cart_store as CS
from dashboard import practitioner_portal as pp

VD = "vitamin-d-syntropy"
NOTE = "The new formula arrives Monday, 19 October."
LINE = "Vitamin D Syntropy is out of stock. " + NOTE
URL = "/begin/product/vitamin-d-syntropy"
BUNDLE = "test-vd-bundle"
PAGE = open(os.path.join(os.path.dirname(__file__), "..", "static",
                         "begin-product.html")).read()


def _real():
    return json.load(open(os.path.join(os.path.dirname(__file__), "..", "data",
                                       "products.json")))["products"]


@pytest.fixture(autouse=True)
def catalog(monkeypatch):
    products = app._PRODUCTS.setdefault("products", {})
    real = _real()
    # The real record is back on sale (spec 2026-10-16-vitamin-d-syntropy), so the
    # refusal tests give their copy of it the flag the live file carried until then.
    monkeypatch.setitem(products, VD, dict(real[VD], out_of_stock=NOTE))
    monkeypatch.setitem(products, "scar-silk", dict(real["scar-silk"]))
    monkeypatch.setitem(products, BUNDLE, {
        "name": "Test VD Bundle", "bundle": True, "price_cents": 14000,
        "bundle_component_slugs": [{"slug": "scar-silk", "qty": 1}, {"slug": VD, "qty": 1}]})
    monkeypatch.setattr(pp.pricing, "_load_catalog", lambda: products)
    return products


@pytest.fixture()
def client():
    app.app.config["TESTING"] = True
    return app.app.test_client()


@pytest.fixture()
def logdb(monkeypatch, tmp_path):
    path = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", path)
    monkeypatch.setattr(app, "_PORTAL_CART_ENABLED", True)
    cx = sqlite3.connect(path)
    CS.init_cart_tables(cx)
    cx.close()
    return path


def _refused(r):
    assert r.status_code == 400, (r.status_code, r.get_data(as_text=True)[:300])
    body = r.get_json() or {}
    assert body.get("error") == LINE, body
    assert body.get("url") == URL, body


def test_the_catalog_file_marks_only_the_two_out_of_stock():
    """Vitamin D Syntropy's new formula is back in stock (spec 2026-10-16-vitamin-d-syntropy)."""
    p = _real()[VD]
    assert "out_of_stock" not in p
    assert not p.get("inactive") and not p.get("waitlist_only")
    assert [s for s, q in _real().items()
            if isinstance(q, dict) and "out_of_stock" in q] == [
                "cds-water-purifier--activator",
                # Cinnamon Blue Drops: out of stock until the waitlist build (card 1874)
                "cinnamon-blue-drops",
                "wild-sweet-pea-flower-essence-in-terrain-restore",
                "star-of-bethlehem-flower-essence-in-terrain-restore"]


def test_night_vision_is_orderable_again(client):
    """Out of stock 2026-10-25 (#2136). Glen, 2026-10-29, money tab: "Keep Night Vision on
    the invoice. It should ship in the last box on Monday", and "yes" to clearing the flag,
    accepting that store buyers can order it before the new batch is made."""
    assert "out_of_stock" not in _real()["night-vision"]
    products = app._PRODUCTS["products"]
    assert pp.is_orderable("night-vision", products) is True
    assert pp.waitlist_block("night-vision", products) is None
    d = client.get("/begin/product-page-data/night-vision").get_json()
    assert not d.get("out_of_stock_line") and d["price_cents"] == 7000


def test_the_predicate_refuses_it_with_the_one_line(catalog):
    assert pp.is_orderable(VD, catalog) is False
    b = pp.waitlist_block(VD, catalog)
    assert b["slug"] == VD
    msg = pp.waitlist_refusal(b)
    assert msg == LINE and msg.url == URL


def test_a_bundle_holding_it_is_refused_and_names_it(catalog):
    assert pp.is_orderable(BUNDLE, catalog) is False
    assert pp.waitlist_refusal(pp.waitlist_block(BUNDLE, catalog)) == LINE


@pytest.mark.parametrize("value", ["", "   ", None, False])
def test_an_empty_flag_leaves_it_on_sale(catalog, monkeypatch, value):
    monkeypatch.setitem(catalog, VD, dict(catalog[VD], out_of_stock=value))
    assert pp.is_orderable(VD, catalog) is True
    assert pp.is_orderable(BUNDLE, catalog) is True


def test_a_waitlist_only_product_keeps_its_own_refusal(catalog, monkeypatch):
    monkeypatch.setitem(catalog, VD, dict(catalog[VD], waitlist_only=True))
    assert pp.waitlist_refusal(pp.waitlist_block(VD, catalog)).startswith(
        "Vitamin D Syntropy is not ready to order yet.")


def test_the_page_data_keeps_the_page_and_drops_everything_that_sells(client):
    r = client.get(f"/begin/product-page-data/{VD}")
    assert r.status_code == 200
    d = r.get_json()
    assert d["out_of_stock_line"] == LINE
    assert d["price"] == "" and d["price_cents"] is None
    assert "cta_url" not in d and "qty_pricing" not in d and d["autoship_eligible"] is False
    assert not any(isinstance(s, dict) and s.get("id") == "cta" for s in d.get("sections") or [])
    assert "waitlist_only" not in d and "waitlist" not in d


def test_an_ordinary_page_carries_no_line(client):
    d = client.get("/begin/product-page-data/scar-silk").get_json()
    assert "out_of_stock_line" not in d and d["price_cents"]


def test_the_buy_page_sends_the_buyer_to_the_product_page(client):
    r = client.get(f"/begin/buy/{VD}")
    assert r.status_code == 302 and r.headers["Location"].endswith(URL)


def test_begin_checkout_is_refused_before_any_payment(client, monkeypatch):
    calls = []
    for name in ("_stripe_checkout_url_for_reorder", "_stripe_checkout_url_for_order",
                 "_ingest_order"):
        if hasattr(app, name):
            monkeypatch.setattr(app, name, lambda *a, _n=name, **k: calls.append(_n) or "")
    _refused(client.post(f"/begin/checkout/{VD}", json={"email": "a@x.com", "method": "card"}))
    assert calls == []


@pytest.mark.parametrize("slug", [VD, BUNDLE])
def test_cart_add_is_refused(client, logdb, slug):
    _refused(client.post("/api/cart/add", json={"slug": slug}))


def test_price_cart_refuses_it():
    with pytest.raises(app.CheckoutError) as e:
        app._price_cart([{"slug": "scar-silk", "qty": 1}, {"slug": VD, "qty": 1}],
                        ship={"country": "US"})
    assert str(e.value) == LINE


def test_a_console_order_line_is_refused_too():
    assert app._cart_waitlist_refusal([{"slug": VD, "qty": 1}]) == LINE


def test_the_page_shows_the_line_and_points_every_buy_link_at_it():
    assert 'id="product-out-of-stock"' in PAGE
    assert re.search(r"data\.out_of_stock_line \? '#product-out-of-stock'", PAGE)
    assert "oos.textContent = data.out_of_stock_line || '';" in PAGE
    # The pickup_only clause was added 2026-11-09; out of stock still blocks the control.
    assert ("if (!data.waitlist_only && !data.out_of_stock_line && !data.enquiry"
            " && !data.pickup_only_line) { renderCartControl(slug); }") in PAGE


def test_a_bundle_page_holding_it_sells_nothing_and_names_it(client):
    """Review round 2: the bundle page kept its price and buy links."""
    d = client.get(f"/begin/product-page-data/{BUNDLE}").get_json()
    assert d["out_of_stock_line"] == LINE
    assert d["price"] == "" and d["price_cents"] is None and "cta_url" not in d


def test_a_bundle_with_a_waitlist_only_component_keeps_its_page(client, catalog, monkeypatch):
    monkeypatch.setitem(catalog, VD, dict(catalog[VD], waitlist_only=True))
    d = client.get(f"/begin/product-page-data/{BUNDLE}").get_json()
    assert "out_of_stock_line" not in d and d["price_cents"]


@pytest.mark.parametrize("value", [True, 1])
def test_a_true_flag_blocks_too_with_the_bare_line(catalog, monkeypatch, value):
    """Review round 1: `true`, written like waitlist_only, left it on sale."""
    monkeypatch.setitem(catalog, VD, dict(catalog[VD], out_of_stock=value))
    assert pp.is_orderable(VD, catalog) is False
    assert pp.waitlist_refusal(pp.waitlist_block(VD, catalog)) == "Vitamin D Syntropy is out of stock."


def test_a_recommended_line_carries_the_out_of_stock_line_not_not_ready():
    """Review round 1: the biofield preview and portal reorder said "not ready to order"."""
    keep, nr = app._split_not_ready([{"slug": "scar-silk"}, {"slug": VD}])
    assert keep == [{"slug": "scar-silk"}]
    assert nr == [{"name": "Vitamin D Syntropy", "url": URL, "line": LINE}]


def test_the_two_client_pages_print_the_line_when_it_is_given():
    root = os.path.join(os.path.dirname(__file__), "..", "static")
    bio = open(os.path.join(root, "begin-biofield.html")).read()
    portal = open(os.path.join(root, "client-portal.html")).read()
    assert "if (n.line) return '<div class=\"r-line\"><span><a href=\"'+esc(n.url)+'\">'+esc(n.line)+'</a>" in bio
    assert '${esc(it.not_ready.line || "Not ready to order yet")}' in portal


def test_an_unpinned_out_of_stock_product_gets_the_never_available_line():
    """An unpinned out-of-stock product brings the refusal line and no dose (review round 1
    on #2136, 2026-10-25, found with Night Vision). SeaAmino Syntropy was the example until
    it moved to a waiting list (cards #1526 and #1528, 2026-12-23)."""
    name = "Wild Sweet Pea Flower Essence in Terrain Restore"
    b = app._named_product_facts(f"Can I order {name}?")
    assert f"### {name}" in b
    assert f"Availability: {name} is out of stock." in b
    assert "Give none, and do not take one from the snippets." in b
    assert f"{name} cannot be ordered now. Never say it is available to order or in stock." in b


def test_the_chat_is_not_told_night_vision_is_out_of_stock():
    """An empty facts block would pass the first check alone, so the price the bot's
    product table carries is checked too (round 2)."""
    facts = app._named_product_facts("Can I order Night Vision?")
    assert "cannot be ordered now" not in facts and "out of stock" not in facts
    hint = app._alias_price_hint("Night Vision", "night-vision")
    assert "$70" in hint and "out of stock" not in hint


def test_only_the_unavailable_product_gets_the_line(monkeypatch):
    # The catalog fixture flags Vitamin D Syntropy; drop that so only SeaAmino is out.
    real = _real()
    monkeypatch.setitem(app._PRODUCTS["products"], VD, dict(real[VD]))
    b = app._named_product_facts("Can I order SeaAmino Syntropy and Vitamin D Syntropy?")
    assert "\nSeaAmino Syntropy cannot be ordered now." in b
    assert "Vitamin D Syntropy cannot be ordered now." not in b
    assert b.count("cannot be ordered now.") == 1


def test_a_bundle_holding_it_carries_its_own_name(catalog, monkeypatch):
    monkeypatch.setitem(catalog, BUNDLE, dict(catalog[BUNDLE], copy_pinned=["intro"],
                                              intro="A test bundle."))
    b = app._named_product_facts("Can I order the Test VD Bundle?")
    assert "\nTest VD Bundle cannot be ordered now." in b


SEA_LINE = "SeaAmino Syntropy is not ready to order yet. Join the waiting list on its page."


def test_the_product_table_gives_no_price_for_it():
    hint = app._alias_price_hint("SeaAmino Syntropy", "seaamino-syntropy")
    assert "$" not in hint and f"cannot be ordered now: {SEA_LINE}" in hint
    assert app._product_guidance_hint("seaamino-syntropy") == ""
    assert app._alias_price_hint("Night Vision", "night-vision").startswith(" — $")
    assert app._alias_price_hint("Scar Silk", "scar-silk").startswith(" — $")


def test_seaamino_waits_on_its_reformulation(client):
    """Out of stock from 2026-10-25 (Glen, "zero in stock"). Since 2026-12-23 it is being
    reformulated and takes a waiting list instead (cards #1526 and #1528)."""
    rec = _real()["seaamino-syntropy"]
    assert "out_of_stock" not in rec and rec["waitlist_only"] is True
    products = app._PRODUCTS["products"]
    assert pp.is_orderable("seaamino-syntropy", products) is False
    d = client.get("/begin/product-page-data/seaamino-syntropy").get_json()
    assert "out_of_stock_line" not in d and d["waitlist_only"] is True
    assert d["price_cents"] is None and "cta_url" not in d


def test_the_chat_is_told_seaamino_cannot_be_ordered():
    b = app._named_product_facts("Can I order SeaAmino Syntropy?")
    assert "### SeaAmino Syntropy" in b
    assert f"Availability: {SEA_LINE}" in b
    assert "SeaAmino Syntropy cannot be ordered now." in b
    assert "$" not in app._alias_price_hint("SeaAmino Syntropy", "seaamino-syntropy")


ESSENCES = {"star-of-bethlehem-flower-essence-in-terrain-restore":
                "Star of Bethlehem Flower Essence in Terrain Restore",
            "wild-sweet-pea-flower-essence-in-terrain-restore":
                "Wild Sweet Pea Flower Essence in Terrain Restore"}


@pytest.mark.parametrize("slug", sorted(ESSENCES))
def test_two_flower_essences_are_out_of_stock_with_no_date(client, slug):
    """Glen, 2026-12-03, on the Bridge: "the status of star of Bethlehem flower essence
    and wild sweet pea flower essence are both now out of stock." No restock date."""
    assert _real()[slug]["out_of_stock"] is True
    products = app._PRODUCTS["products"]
    assert pp.is_orderable(slug, products) is False
    line = f"{ESSENCES[slug]} is out of stock."
    assert pp.waitlist_refusal(pp.waitlist_block(slug, products)) == line
    d = client.get(f"/begin/product-page-data/{slug}").get_json()
    assert d["out_of_stock_line"] == line
    assert d["price_cents"] is None and "cta_url" not in d


@pytest.mark.parametrize("slug", sorted(ESSENCES))
def test_cart_add_refuses_the_two_essences(client, logdb, slug):
    r = client.post("/api/cart/add", json={"slug": slug})
    assert r.status_code == 400
    body = r.get_json() or {}
    assert body.get("error") == f"{ESSENCES[slug]} is out of stock."
    assert body.get("url") == f"/begin/product/{slug}"


def test_sweet_pea_is_still_on_sale():
    """Sweet Pea (FileMaker 760) is a different product. Glen did not name it."""
    slug = "sweet-pea-flower-essence-in-terrain-restore"
    assert "out_of_stock" not in _real()[slug]
    assert pp.is_orderable(slug, app._PRODUCTS["products"]) is True
