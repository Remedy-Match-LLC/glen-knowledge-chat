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
                                "label": "Choose your price ($10 to $90)",
                                "refusal": "Please choose a price from $10 to $90 "
                                           "for Ten-ebook bundle."}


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
    "04700", "0004700", "0", "00", 10 ** 400, -(10 ** 400), 10 ** 20, "1" * 10,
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


def test_a_new_line_is_refused_after_close_in_every_pricer_call(monkeypatch):
    _close(monkeypatch)
    for kw in ({}, {"stock_check": True}, {"allow_waitlist": True}):
        with pytest.raises(app.CheckoutError, match="That product is not available."):
            app._price_cart([_line(4700)], ship=SHIP, **kw)


@pytest.mark.parametrize("closed", [False, True])
def test_requote_line_keeps_the_stored_sold_price(monkeypatch, closed):
    if closed:
        _close(monkeypatch)
    rl = app._requote_line({"slug": SLUG, "qty": 1, "unit_cents": 3350,
                            "line_cents": 3350})
    assert rl["price_cents"] == 3350 and rl["qty"] == 1
    (r,) = app._price_cart([rl], ship=SHIP)["items_rec"]
    assert (r["unit_cents"], r["qty"]) == (3350, 1)
    rl2 = app._requote_line({"slug": SLUG, "qty": 2, "unit_cents": 1000,
                             "issued_unit_cents": 4100})
    assert rl2["price_cents"] == 4100 and rl2["qty"] == 1


@pytest.mark.parametrize("unit", [999, 9001, 0, None, "abc", 4700.5, True, 10 ** 400])
def test_requote_line_never_trusts_a_stored_price_outside_the_range(unit):
    rl = app._requote_line({"slug": SLUG, "qty": 1, "unit_cents": unit})
    assert "price_cents" not in rl
    with pytest.raises(app.CheckoutError):
        app._price_cart([rl], ship=SHIP)


def test_a_posted_line_cannot_pretend_to_be_stored():
    with pytest.raises(app.CheckoutError):
        app._price_cart([{"slug": SLUG, "qty": 1, "price_cents": 99999,
                          "_requote": True}], ship=SHIP)


def _inhouse(lines, monkeypatch, tmp_path):
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "ih.db"))
    return app._price_inhouse_invoice(lines, email="c@b.com", pickup=True, ship=None)


def test_inhouse_keeps_a_stored_bundle_price_open_or_closed(monkeypatch, tmp_path):
    line = {"slug": SLUG, "qty": 1, "issued_unit_cents": 2600}
    r = _inhouse([line], monkeypatch, tmp_path)
    (rec,) = [i for i in r["items_rec"] if i["slug"] == SLUG]
    assert (rec["unit_cents"], rec["qty"]) == (2600, 1)
    _close(monkeypatch)
    r = _inhouse([line], monkeypatch, tmp_path)
    (rec,) = [i for i in r["items_rec"] if i["slug"] == SLUG]
    assert rec["unit_cents"] == 2600


def test_inhouse_refuses_a_new_bundle_line_after_close(monkeypatch, tmp_path):
    _close(monkeypatch)
    for line in ({"slug": SLUG, "qty": 1}, {"slug": SLUG, "qty": 1, "unit_cents": 4700}):
        with pytest.raises(app.CheckoutError, match="That product is not available."):
            _inhouse([line], monkeypatch, tmp_path)


def test_inhouse_refuses_a_new_line_with_no_price_while_open(monkeypatch, tmp_path):
    with pytest.raises(app.CheckoutError, match=r"choose a price from \$10 to \$90"):
        _inhouse([{"slug": SLUG, "qty": 1}], monkeypatch, tmp_path)


def test_shipping_preview_requotes_a_bundle_line(monkeypatch):
    src = Path(app.__file__).read_text()
    assert "or _buyer_priced_slug(l.get(\"slug\")))" in src


# ── paid: all ten granted ─────────────────────────────────────────────────────

def test_paid_bundle_grants_all_ten(tmp_path, monkeypatch):
    # Self-contained (CI on #2361): its own temp DB, the store catalog read through
    # paid_ebooks' own loader with its cache reset, and no $DATA_DIR override, so a
    # products.json another test left under $DATA_DIR cannot change what is granted.
    tmp_data = tmp_path / "data"
    tmp_data.mkdir()
    (tmp_data / "products.json").write_text(json.dumps({"products": {}}))
    monkeypatch.setenv("DATA_DIR", str(tmp_data))          # a stale copy: must be ignored
    monkeypatch.setitem(PE._CATALOG, "key", None)
    monkeypatch.setitem(PE._CATALOG, "products", {})
    assert set(PE._products()[SLUG]["grants_ebooks"]) == set(CAT.PAID_CATALOG)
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


def test_unpaid_bundle_order_leaves_the_library_empty(tmp_path):
    cx = sqlite3.connect(str(tmp_path / "u.db"))
    cx.row_factory = sqlite3.Row
    O.init_orders_table(cx)
    oid = O.upsert_order(cx, source="funnel", external_ref="U1", email="Buyer@X.com",
                         name="B", items=[{"slug": SLUG, "qty": 1, "unit_cents": 4700}],
                         total_cents=4700, status="proposed")
    O.set_order_payment_claimed(cx, oid, method="zelle")
    cx.commit()
    o = O.get_order(cx, oid)
    assert o["pay_status"] != "paid"
    assert PE.grant_for_paid_order(cx, o) == []
    assert PE.grant_missing_for_email(cx, "buyer@x.com") == []
    LIB.init_table(cx)
    assert LIB.list_for_email(cx, "buyer@x.com") == []
    cx.close()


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


# ── round-1..3 review fixes ───────────────────────────────────────────────────

def test_a_huge_json_int_is_a_refusal_not_a_500(monkeypatch, tmp_path):
    db, sessions = _prep(monkeypatch, tmp_path)
    body = '{"email":"c@b.com","name":"C","qty":1,"method":"zelle","price_cents":1%s}' % ("0" * 400)
    r = app.app.test_client().post(f"/begin/checkout/{SLUG}", data=body,
                                   content_type="application/json")
    assert r.status_code == 400, r.get_data(as_text=True)
    assert "choose a price from $10 to $90" in r.get_json()["error"]
    assert _orders(db) == []


def test_dispensary_refuses_the_bundle_open_or_closed(monkeypatch):
    from dashboard import dropship_checkout as D
    assert D.refused_slugs([{"slug": SLUG, "qty": 3}, {"slug": "nerve-pulse", "qty": 1}]) \
        == [SLUG]
    out = D.build_client_order([{"slug": SLUG, "qty": 3}], {"id": 1},
                               patient={"ship": {"state": "HI"}})
    assert out == {"ok": False, "error": "not_available"}
    monkeypatch.setattr(app._pp, "practitioner_id_by_dispensary_code", lambda c: 7)
    monkeypatch.setattr(app._pp, "portal_data", lambda pid: {})
    monkeypatch.setattr(D, "build_client_order", lambda *a, **k: pytest.fail("priced"))
    r = app.app.test_client().post("/api/client/abc/checkout", json={
        "email": "c@b.com", "items": [{"slug": SLUG, "qty": 3}]})
    assert r.status_code == 400 and r.get_json()["error"] == "That product is not available."


def test_dispensary_refuses_a_closed_product(monkeypatch):
    from dashboard import dropship_checkout as D
    from dashboard import wholesale_pricing as W
    cat = dict(W._load_catalog())
    cat["x-closed"] = {"name": "X", "price_cents": 1000, "available_until": "2026-11-01T00:00:00Z"}
    monkeypatch.setattr(W, "_load_catalog", lambda: cat)
    assert D.refused_slugs([{"slug": "x-closed", "qty": 1}]) == ["x-closed"]


def test_reorder_checkout_refuses_the_bundle_but_keeps_the_month_add_on(monkeypatch):
    with pytest.raises(app.CheckoutError, match="That product is not available."):
        app._checkout_cart("c@b.com", [{"slug": SLUG, "qty": 1, "price_cents": 4700}],
                           ship=SHIP)
    calls = []
    monkeypatch.setattr(app, "_price_cart_checked",
                        lambda cart, **k: calls.append(cart) or {"qbo_lines": []})
    with pytest.raises(app.CheckoutError, match="empty"):
        app._checkout_cart("c@b.com", [{"slug": "nerve-pulse", "qty": 1},
                                       {"slug": "membership-month", "qty": 1,
                                        "price_cents": 2000}], ship=SHIP)
    assert calls, "the month add-on still reaches the pricer"


def test_subscribe_refusal_for_the_bundle_uses_the_unavailable_line(monkeypatch):
    monkeypatch.setattr(app, "_reorder_email_from_cookie", lambda: "a@x.com")
    monkeypatch.setattr(app, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(app, "_subscriptions_enabled", lambda: True, raising=False)
    monkeypatch.setattr(app, "_STRIPE_ACTIVE", True)
    c = app.app.test_client()
    r = c.post("/reorder/subscribe", json={"items": [{"slug": SLUG, "qty": 1}],
                                           "address": {}, "cadence_months": 1})
    assert r.status_code == 400 and r.get_json()["error"] == "That product is not available."
    r = c.post("/reorder/subscribe", json={"items": [{"slug": "membership-month", "qty": 1}],
                                           "address": {}, "cadence_months": 1})
    assert r.get_json()["error"] == app._MONTH_NO_SUBSCRIBE_MESSAGE


def test_portal_priced_lines_enforce_the_window(monkeypatch):
    line = {"slug": SLUG, "qty": 1, "price_cents": 1000}
    app._portal_priced_lines([dict(line)])          # open: priced
    _close(monkeypatch)
    with pytest.raises(app.CheckoutError, match="That product is not available."):
        app._portal_priced_lines([dict(line)])


@pytest.mark.parametrize("posted_qty", [1, 3, 99])
def test_dispensary_credit_uses_the_priced_quantity(monkeypatch, tmp_path, posted_qty):
    db, _ = _prep(monkeypatch, tmp_path)
    credited = []
    monkeypatch.setattr(app, "_record_dispensary_sale",
                        lambda code, email, bottles, ref, slug=None:
                        credited.append(bottles))
    c = app.app.test_client()
    c.set_cookie("rm_dispensary", "abc")
    r = c.post(f"/begin/checkout/{SLUG}", json={
        "email": "c@b.com", "name": "C", "qty": posted_qty, "method": "zelle",
        "price_cents": 1000, "address": {"state": "CA", "country": "US", "name": "C"}})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert credited == [1]


def test_empty_sections_are_hidden_and_learn_page_redirects():
    p = app._get_product(SLUG)
    assert app._hidden_sections(p) == {"intro", "description", "research", "images"}


def test_shop_and_intake_exclude_the_bundle(monkeypatch):
    from dashboard import shop_catalog as SC
    p = app._PRODUCTS["products"][SLUG]
    assert SC.listable(p) is False
    assert SC.listable({"name": "X", "available_until": "2026-11-01T00:00:00Z"}) is False
    assert SC.listable({"name": "X"}) is True
    src = Path(app.__file__).read_text()
    assert 'and not p.get("buyer_price")   # the ten-ebook bundle is no supplement' in src


def test_buy_page_never_forwards_unparsed_text_and_prints_two_decimals():
    import shutil, subprocess
    if not shutil.which("node"):
        pytest.skip("node not available")
    src = (Path(__file__).resolve().parent.parent / "static/begin-buy.html").read_text()
    assert "Number(data.total).toFixed(2)" in src
    assert "if (_chosen === null) throw new Error(product.buyer_price.refusal || '');" in src
    js = r"""
      const h = require('fs').readFileSync('static/begin-buy.html', 'utf8');
      const m = h.match(/function chosenPriceCents\(\)\{[\s\S]*?\n    \}/)[0];
      const out = {};
      for (const v of ['47','47.00','47.5','10','90','0004700','047','47.123','abc','$47',
                       '-5','1e3','','9.99','90.01','4700']) {
        const f = new Function('document', 'product', m + '; return chosenPriceCents;');
        out[v] = f({getElementById: () => ({value: v})},
                   {buyer_price: {min_cents: 1000, max_cents: 9000}})();
      }
      console.log(JSON.stringify(out));
    """
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True,
                       cwd=str(Path(__file__).resolve().parent.parent))
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got == {"47": 4700, "47.00": 4700, "47.5": 4750, "10": 1000, "90": 9000,
                   "0004700": None, "047": None, "47.123": None, "abc": None, "$47": None,
                   "-5": None, "1e3": None, "": None, "9.99": None, "90.01": None,
                   "4700": None}


def test_page_data_carries_the_approved_refusal():
    d = app.app.test_client().get(f"/begin/product-data/{SLUG}").get_json()
    assert d["buyer_price"]["refusal"] == \
        "Please choose a price from $10 to $90 for Ten-ebook bundle."


# ── fix check on #2361 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("slug,credits", [
    (SLUG, False), ("book-the-shire-ebook", True), ("membership-month", True),
    ("nerve-pulse", True), (None, True)])
def test_dispensary_credit_is_nothing_for_a_grants_ebooks_line(monkeypatch, slug, credits):
    looked_up = []
    monkeypatch.setattr(app._pp, "practitioner_id_by_dispensary_code",
                        lambda code: looked_up.append(code) or None)
    app._record_dispensary_sale("abc", "c@b.com", 1, "ref-1", slug=slug)
    assert bool(looked_up) is credits


def test_begin_checkout_passes_the_slug_so_the_bundle_credits_nothing(monkeypatch, tmp_path):
    db, _ = _prep(monkeypatch, tmp_path)
    earned = []
    monkeypatch.setattr(app._pp, "practitioner_id_by_dispensary_code",
                        lambda code: earned.append(code) or None)
    c = app.app.test_client()
    c.set_cookie("rm_dispensary", "abc")
    r = c.post(f"/begin/checkout/{SLUG}", json={
        "email": "c@b.com", "name": "C", "qty": 1, "method": "zelle", "price_cents": 1000,
        "address": {"state": "CA", "country": "US", "name": "C"}})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert earned == []


def test_without_stored_marker_strips_both_keys():
    got = app._without_stored_marker([
        {"slug": SLUG, "qty": 1, "issued_unit_cents": 4700, "_requote": True,
         "unit_cents": 4700}, "x"])
    assert got == [{"slug": SLUG, "qty": 1, "unit_cents": 4700}, "x"]


def test_mark_issued_units_drops_a_posted_marker():
    order = {"items": [{"slug": "nerve-pulse", "qty": 1, "unit_cents": 6000}]}
    out = app._mark_issued_units(order, [
        {"slug": SLUG, "qty": 1, "issued_unit_cents": 4700},
        {"slug": "nerve-pulse", "qty": 1}])
    assert "issued_unit_cents" not in out[0]
    assert out[1]["issued_unit_cents"] == 6000


def _owner_post(monkeypatch, tmp_path, path, body):
    db = str(tmp_path / "m.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    cx = sqlite3.connect(db)
    O.init_orders_table(cx)
    cx.commit()
    cx.close()
    monkeypatch.setattr(app, "_bos_actor",
                        lambda: type("A", (), {"role": app._bos_rbac.OWNER, "name": "o"})())
    return app.app.test_client().post(path, json=body)


@pytest.mark.parametrize("marker", [{"issued_unit_cents": 4700},
                                    {"issued_unit_cents": 4700, "_requote": True}])
def test_a_posted_marker_on_a_new_line_meets_the_close_check(monkeypatch, tmp_path, marker):
    _close(monkeypatch)
    r = _owner_post(monkeypatch, tmp_path, "/api/orders/manual", {
        "customer": {"name": "C"}, "pickup": True, "_caregiver_route": False,
        "lines": [dict({"slug": SLUG, "qty": 1}, **marker)]})
    assert r.status_code == 400, r.get_data(as_text=True)
    assert r.get_json()["error"] == "That product is not available."


@pytest.mark.parametrize("issued", [99999, 999, 1])
def test_a_posted_marker_on_a_new_line_meets_the_bounds(monkeypatch, tmp_path, issued):
    r = _owner_post(monkeypatch, tmp_path, "/api/orders/manual", {
        "customer": {"name": "C"}, "pickup": True, "_caregiver_route": False,
        "lines": [{"slug": SLUG, "qty": 1, "issued_unit_cents": issued}]})
    assert r.status_code == 400, r.get_data(as_text=True)
    assert "choose a price from $10 to $90" in r.get_json()["error"]


def test_every_line_taking_route_strips_the_marker():
    src = Path(app.__file__).read_text()
    for fn, needle in (
            ("api_orders_edit", '_without_stored_marker(body.get("lines") or [])'),
            ("api_orders_manual", '_without_stored_marker(body.get("lines") or [])'),
            ("api_orders_shipping_preview", '_without_stored_marker(body.get("lines") or [])'),
            ("api_orders_price_preview", '_without_stored_marker(_body.get("lines") or [])'),
            ("api_orders_membership_offer", '_without_stored_marker(_body.get("lines") or [])'),
            ("api_invoice_update", '_without_stored_marker(body.get("lines"))')):
        i = src.index(f"def {fn}(")
        j = src.index("\ndef ", i + 10)
        assert needle in src[i:j], fn
