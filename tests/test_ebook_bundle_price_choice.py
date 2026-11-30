"""The ten-ebook bundle at a price the buyer chooses (Glen, platform tab, 2026-11-30):
"Make it set your own price ($9 to $90). $47 could be suggested", then "$10" for the
floor. Sold until 22:00 HST 30 Nov (2026-12-01T08:00:00Z), on the server's clock.

The server is the only authority on the price: _buyer_chosen_cents checks it inside
_price_cart, which every checkout prices through (the buy page's card, Zelle and Wise
orders, the store cart, the in-house pricer). A client-sent price is read for no other
product.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

import app
from dashboard import ebook_catalog as CAT
from dashboard import order_payments
from dashboard import orders as O
from dashboard import paid_ebooks as PE
from dashboard import portal_library as LIB
from dashboard import products as PRODUCTS
from dashboard import qbo_billing

SLUG = "ebook-bundle-10"
SHIP = {"country": "US", "state": "HI", "zip": "96720"}
BEFORE = datetime(2026, 12, 1, 7, 59, 59, tzinfo=timezone.utc)
AT_CLOSE = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _open_window(monkeypatch):
    """Every test runs before the window closes unless it moves the clock itself."""
    monkeypatch.setattr(PRODUCTS, "_utcnow", lambda: BEFORE)
    monkeypatch.setattr(app, "_member_join_welcome", lambda *a, **k: None, raising=False)


def _close(monkeypatch, when=AT_CLOSE):
    monkeypatch.setattr(PRODUCTS, "_utcnow", lambda: when)


def _line(pc, qty=1):
    return {"slug": SLUG, "qty": qty, "price_cents": pc}


def _rec(cart):
    return [r for r in app._price_cart_checked(cart, ship=SHIP)["items_rec"]
            if r["slug"] == SLUG][0]


# ── the catalog record ────────────────────────────────────────────────────────

def test_record_shape():
    p = app._PRODUCTS["products"][SLUG]
    assert p["name"] == "Ten-ebook bundle"
    assert p["digital"] is True and p["price_cents"] == 4700
    assert p["buyer_price"] == {"min_cents": 1000, "max_cents": 9000, "step_cents": 1,
                                "suggested_cents": 4700}
    assert p["available_until"] == "2026-12-01T08:00:00Z"
    assert set(p["grants_ebooks"]) == set(CAT.PAID_CATALOG) and len(p["grants_ebooks"]) == 10


def test_page_lists_the_ten_titles_exactly_as_their_product_names():
    titles = app._ebook_includes(app._get_product(SLUG))
    prods = app._PRODUCTS["products"]
    assert titles == [prods[s]["name"] for s in prods[SLUG]["grants_ebooks"]]
    d = app.app.test_client().get(f"/begin/product-data/{SLUG}").get_json()
    assert d["includes"] == titles and d["available"] is True
    assert d["buy_note"] == "Your ebooks appear in your portal library after payment."
    assert d["buyer_price"] == {"min_cents": 1000, "max_cents": 9000, "step_cents": 1,
                                "suggested_cents": 4700,
                                "label": "Choose your price ($10 to $90)"}


def test_product_page_serves_and_buy_page_serves():
    c = app.app.test_client()
    assert c.get(f"/begin/product/{SLUG}").status_code == 200
    assert c.get(f"/begin/buy/{SLUG}").status_code == 200


# ── every validation, in the pricer every checkout uses ───────────────────────

@pytest.mark.parametrize("pc", [1000, 1001, 4700, 4750, 8999, 9000, "4700", 4700.0])
def test_accepted_prices(pc):
    r = _rec([_line(pc)])
    assert r["unit_cents"] == int(pc) and r["line_cents"] == int(pc) and r["qty"] == 1


@pytest.mark.parametrize("pc", [
    999, 0, -1000, -1, 9001, 10000, 4700.5, "47.00", "47.123", "4700.0", " 4700", "+4700",
    "-4700", "1e3", "abc", "", None, "nan", "NaN", "inf", float("nan"), float("inf"),
    True, False, [4700], {"c": 4700}, "99999999999999999999"])
def test_refused_prices(pc):
    with pytest.raises(app.CheckoutError, match=r"choose a price from \$10 to \$90"):
        app._price_cart_checked([_line(pc)], ship=SHIP)


def test_refusal_wording():
    with pytest.raises(app.CheckoutError) as e:
        app._price_cart_checked([_line(999)], ship=SHIP)
    assert str(e.value) == "Please choose a price from $10 to $90 for Ten-ebook bundle."


def test_one_per_cart_whatever_the_quantity():
    r = _rec([_line(2500, qty=7)])
    assert r["qty"] == 1 and r["line_cents"] == 2500


def test_no_discount_coupon_or_points_takes_it_below_the_chosen_price():
    pc = app._price_cart_checked([_line(1000), {"slug": "nerve-pulse", "qty": 6}],
                                 ship=SHIP, program_member=True, coupon_pct=50,
                                 points_to_redeem_cents=1000, product_points_cents=1000)
    line = [l for l in pc["priced"]["lines"] if l["slug"] == SLUG][0]
    assert line["discount_cents"] == 0 and line["line_total_cents"] == 1000
    assert int(line.get("points_cents") or 0) == 0


def test_ships_nothing():
    assert int(app._price_cart_checked([_line(4700)], ship=SHIP)["shipping_cents"] or 0) == 0


def test_another_products_client_price_is_ignored():
    regular = app._get_product("nerve-pulse")["price_cents"]
    pc = app._price_cart_checked([{"slug": "nerve-pulse", "qty": 1, "price_cents": 100}],
                                 ship=SHIP)
    (r,) = pc["items_rec"]
    assert r["unit_cents"] == regular and r["unit_cents"] != 100


# ── the buy page's checkout route: Zelle total, card amount ───────────────────

def _prep(monkeypatch, tmp_path):
    db = str(tmp_path / "log.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    cx = sqlite3.connect(db)
    O.init_orders_table(cx)
    order_payments.ensure_table(cx)
    cx.commit()
    cx.close()
    monkeypatch.setattr(app, "_STRIPE_ACTIVE", True)
    monkeypatch.setattr(qbo_billing, "create_invoice",
                        lambda *a, **k: pytest.fail("no QBO invoice at checkout"))
    monkeypatch.setattr(app, "is_member", lambda sid, email: True)
    import dashboard.stripe_pay as sp
    sessions = []
    monkeypatch.setattr(sp, "create_checkout_session",
                        lambda *a, **k: sessions.append((a, k)) or {"url": "https://s.test"})
    return db, sessions


def _buy(method, price, slug=SLUG, **extra):
    body = {"email": "c@b.com", "name": "C Buyer", "qty": 3, "method": method,
            "price_cents": price, "address": {"state": "CA", "country": "US", "name": "C"}}
    body.update(extra)
    return app.app.test_client().post(f"/begin/checkout/{slug}", json=body)


def _orders(db):
    cx = sqlite3.connect(db)
    cx.row_factory = sqlite3.Row
    rows = [dict(r) for r in cx.execute("SELECT * FROM orders").fetchall()]
    cx.close()
    return rows


def test_zelle_order_total_is_the_chosen_price(monkeypatch, tmp_path):
    db, _ = _prep(monkeypatch, tmp_path)
    r = _buy("zelle", 3300)
    assert r.status_code == 200, r.get_data(as_text=True)
    (o,) = _orders(db)
    assert o["total_cents"] == 3300
    assert [(i["slug"], i["qty"], i["unit_cents"]) for i in json.loads(o["items_json"])] \
        == [(SLUG, 1, 3300)]


def test_card_session_amount_is_the_chosen_price(monkeypatch, tmp_path):
    db, sessions = _prep(monkeypatch, tmp_path)
    r = _buy("card", 5100, referral_code="NOSUCHCODE", points_to_redeem_cents=5000)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["total"] == 51.0
    assert len(sessions) == 1, "one Stripe session"
    a, k = sessions[0]
    assert (a[0] if a else k["amount_cents"]) == 5100


@pytest.mark.parametrize("bad", [999, 9001, "abc", -4700, 4700.5, None])
def test_checkout_route_rechecks_the_price(monkeypatch, tmp_path, bad):
    db, sessions = _prep(monkeypatch, tmp_path)
    for method in ("card", "zelle", "wise"):
        r = _buy(method, bad)
        assert r.status_code == 400, (method, r.get_data(as_text=True))
        assert "choose a price from $10 to $90" in r.get_json()["error"]
    assert _orders(db) == [] and sessions == []


def test_tampered_price_on_another_product(monkeypatch, tmp_path):
    db, _ = _prep(monkeypatch, tmp_path)
    p = app._get_product("nerve-pulse")
    r = app.app.test_client().post("/begin/checkout/nerve-pulse", json={
        "email": "c@b.com", "name": "C", "qty": 1, "method": "zelle", "price_cents": 1,
        "address": {"name": "C", "street": "1 Main", "city": "Hilo", "state": "HI",
                    "zip": "96720", "country": "US"}})
    assert r.status_code == 200, r.get_data(as_text=True)
    (o,) = _orders(db)
    (line,) = [i for i in json.loads(o["items_json"]) if i["slug"] == "nerve-pulse"]
    assert line["unit_cents"] == p["price_cents"]


# ── the store cart never holds it, so no client price enters a cart ───────────

def test_cart_add_refuses_it(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "c.db"))
    monkeypatch.setattr(app, "_PORTAL_CART_ENABLED", True)
    r = app.app.test_client().post("/api/cart/add",
                                   json={"slug": SLUG, "qty": 1, "price_cents": 1000})
    assert r.status_code == 400
    assert app._is_orderable(SLUG, app._get_product(SLUG)) is False


# ── the sale window ───────────────────────────────────────────────────────────

def test_window_open_one_second_before_close():
    assert PRODUCTS.sale_window_closed(app._get_product(SLUG)) is False


@pytest.mark.parametrize("when", [AT_CLOSE, datetime(2027, 1, 1, tzinfo=timezone.utc)])
def test_window_closed_at_and_after_close(monkeypatch, tmp_path, when):
    _close(monkeypatch, when)
    with pytest.raises(app.CheckoutError, match="That product is not available."):
        app._price_cart_checked([_line(4700)], ship=SHIP)
    db, sessions = _prep(monkeypatch, tmp_path)
    for method in ("card", "zelle"):
        r = _buy(method, 4700)
        assert r.status_code == 400 and r.get_json()["error"] == "That product is not available."
    assert _orders(db) == [] and sessions == []
    c = app.app.test_client()
    b = c.get(f"/begin/buy/{SLUG}")
    assert b.status_code == 302 and b.headers["Location"].endswith(f"/begin/product/{SLUG}")
    d = c.get(f"/begin/product-data/{SLUG}").get_json()
    assert d["available"] is False
    pg = app._apply_waitlist_page_data({"price": "", "cta_url": "x", "buyer_price": {}},
                                       SLUG, app._get_product(SLUG))
    assert pg["out_of_stock_line"] == "That product is not available."
    assert "buyer_price" not in pg and "cta_url" not in pg


@pytest.mark.parametrize("raw", ["2026-12-01T08:00:00", "not a time", "2026-13-01T00:00:00Z"])
def test_malformed_or_zoneless_window_counts_as_closed(raw):
    assert PRODUCTS.sale_window_closed({"available_until": raw}) is True
    assert PRODUCTS.sale_window_closed({}) is False


def test_a_stored_line_requoted_after_close_is_not_refused(monkeypatch):
    _close(monkeypatch)
    pc = app._price_cart([_line(4700)], ship=SHIP)      # an operator re-quote, no stock_check
    assert [r["slug"] for r in pc["items_rec"]] == [SLUG]


# ── paid: all ten granted ─────────────────────────────────────────────────────

def test_paid_bundle_grants_all_ten(tmp_path):
    cx = sqlite3.connect(str(tmp_path / "o.db"))
    cx.row_factory = sqlite3.Row
    O.init_orders_table(cx)
    from dashboard import db as DB
    if not DB.column_exists(cx, "orders", "portal_published"):
        cx.execute("ALTER TABLE orders ADD COLUMN portal_published INTEGER DEFAULT 0")
    oid = O.upsert_order(cx, source="funnel", external_ref="B1", email="Buyer@X.com",
                         name="B", items=[{"slug": SLUG, "qty": 1, "unit_cents": 4700}],
                         total_cents=4700, status="proposed")
    cx.commit()
    O.set_order_payment(cx, oid, method="card", amount_cents=4700)
    LIB.init_table(cx)
    got = {g["slug"] for g in LIB.list_for_email(cx, "buyer@x.com")}
    assert got == set(CAT.PAID_CATALOG)
    cx.close()


def test_unpaid_bundle_grants_nothing():
    assert PE.grant_for_paid_order(None, {"id": None}) == []


# ── the pages carry only server text ──────────────────────────────────────────

def test_pages_render_server_text_only():
    root = Path(__file__).resolve().parent.parent
    buy = (root / "static/begin-buy.html").read_text()
    prod = (root / "static/begin-product.html").read_text()
    assert "mountChosenPrice" in buy and "chosenPriceCents" in buy
    for s in ("Choose your price", "portal library", "Ten-ebook"):
        assert s not in buy and s not in prod, s
    assert "window.__spBuyerPriced" in prod


def test_checkout_route_refuses_a_closed_window_before_pricing(monkeypatch, tmp_path):
    db, sessions = _prep(monkeypatch, tmp_path)
    _close(monkeypatch)
    monkeypatch.setattr(app, "_price_cart", lambda *a, **k: pytest.fail("priced"))
    r = _buy("zelle", 4700)
    assert r.status_code == 400 and r.get_json()["error"] == "That product is not available."
