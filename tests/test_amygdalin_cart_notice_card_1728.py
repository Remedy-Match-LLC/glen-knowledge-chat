"""The amygdalin cart notice (card 1728, Glen approved 2026-12-29T03:15:04Z).

Shown when a cart holds two or more distinct amygdalin products and one dose of each
adds up to more than 23 mg (25 until card 1864). The wording is pinned to Glen's approved file by md5.
Amounts, threshold and exclusions are data (data/amygdalin_per_dose.json).

Card 1871 (Glen, Approved 2026-12-31T23:11:29Z) superseded the card 1728 wording. Its page,
tests/fixtures/amygdalin-caution-card-1871-2026-12-31.md, shows the notice with "these" and "so-many"
where the cart fills in {names} and {total}, and says the names and total come from the cart.
That reading is the platform tab's, not Glen's words. The test maps the two slots; the fixture
stays a byte copy of the page."""
import copy
import hashlib
import html
import json
import os
import re
from pathlib import Path

import pytest

from dashboard import amygdalin_notice as A

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "amygdalin_cart_line_change_2026_12_29.md"
APPROVED_MD5 = "581bd837f717200e1697a3fa4f7a96cf"

RS = ("rise--shine", "Rise & Shine")
VE = ("vital-energy-be", "Vital Energy Be")
SU = ("sustain", "Sustain")
BS = ("breast-support", "Breast Support")
B17S = ("b17-syntropy", "B17 Syntropy")
B17M = ("b17-max", "B17 Max")
OTHER = ("brain-boost", "Brain Boost")

# Card 1871's tail. The card 1728 tail ("That is over a published one-day limit for cyanide
# in an adult.") was superseded by card 1871 and is pinned only through the old fixture below.
TAIL = (" mg of amygdalin a day, at one dose of each. The European Food Safety Authority sets "
        "a one-day cyanide limit of 20 micrograms per kilogram of body weight. That is about "
        "23 mg of amygdalin for a 70 kg adult, and less for a lighter one. One day's doses add "
        "up to more than that. That limit covers one day only. The same authority found the "
        "evidence too limited to set a limit for daily use, so there is none to compare "
        "against. Please read each product's caution.")
CARD_1728_TEMPLATE = ("Together, {names} give about {total} mg of amygdalin a day, at one dose "
                      "of each. That is over a published one-day limit for cyanide in an adult. "
                      "Please read each product's caution.")
FIXTURE_1871 = ROOT / "tests" / "fixtures" / "amygdalin-caution-card-1871-2026-12-31.md"
APPROVED_1871_MD5 = "2a465a5f0ef15044862936bfe76ef36b"


@pytest.fixture()
def cfg():
    """A fresh copy of the live data file, safe to edit."""
    return A.load_config()


# --- the wording, byte for byte -------------------------------------------------------

def test_the_card_1728_file_still_holds_the_superseded_template():
    # Was test_template_is_line_11_of_the_approved_file. Card 1871 superseded that wording,
    # so the old file now pins what was replaced, and the live TEMPLATE must differ from it.
    raw = FIXTURE.read_bytes()
    assert hashlib.md5(raw).hexdigest() == APPROVED_MD5, "fixture is not the approved file"
    line = raw.decode("utf-8").splitlines()[10]
    assert line.startswith("> ")
    assert line[2:] == CARD_1728_TEMPLATE
    assert A.TEMPLATE != CARD_1728_TEMPLATE


def _card_1871_notice_quote():
    from tests.test_amygdalin_scaled_warnings_card_1285 import APPROVED_1871_LINES, quote_at
    raw = FIXTURE_1871.read_bytes()
    assert hashlib.md5(raw).hexdigest() == APPROVED_1871_MD5, "fixture is not the approved page"
    return quote_at(raw.decode("utf-8").split("\n"), *APPROVED_1871_LINES["_cart_notice"])


def test_template_is_the_card_1871_quote_with_its_two_slots():
    quote = _card_1871_notice_quote()
    # The page shows the slots as "these" and "so-many", once each, in the first sentence.
    assert quote.startswith("Together, these give about so-many mg of amygdalin a day")
    assert quote.count("these") == 1 and quote.count("so-many") == 1
    assert "{" not in quote and "}" not in quote
    mapped = quote.replace("these", "{names}", 1).replace("so-many", "{total}", 1)
    assert A.TEMPLATE == mapped
    assert A.TEMPLATE.count("{names}") == 1 and A.TEMPLATE.count("{total}") == 1
    assert "published" not in A.TEMPLATE
    assert "Together, {names} give about {total}" + TAIL == A.TEMPLATE


# --- the totals -----------------------------------------------------------------------

def test_45_mg_for_rise_and_shine_with_vital_energy_be(cfg):
    assert A.notice([RS, VE], cfg) == ("Together, Rise & Shine and Vital Energy Be give "
                                       "about 45" + TAIL)


def test_145_mg_for_the_three(cfg):
    assert A.notice([RS, VE, SU], cfg) == ("Together, Rise & Shine, Vital Energy Be and "
                                           "Sustain give about 145" + TAIL)


def test_one_product_alone_shows_nothing(cfg):
    assert A.notice([SU], cfg) == ""
    assert A.notice([SU, OTHER], cfg) == ""


def test_two_bottles_of_one_product_show_nothing(cfg):
    assert A.notice([SU, SU], cfg) == ""
    # Two packaging lines (bottle and refill) of one product are still one product.
    assert A.notice([RS, OTHER, RS], cfg) == ""


def test_quantity_never_changes_the_total(cfg):
    once = A.notice([RS, VE], cfg)
    assert A.notice([RS, RS, RS, VE, VE], cfg) == once
    assert "about 45 mg" in once


def test_non_amygdalin_lines_are_ignored(cfg):
    assert A.notice([OTHER, RS, OTHER, VE], cfg) == A.notice([RS, VE], cfg)


def test_breast_support_present_shows_nothing(cfg):
    assert A.notice([BS, SU], cfg) == ""
    assert A.notice([RS, VE, SU, BS], cfg) == ""


def test_b17_pair_shows_nothing_with_or_without_a_third(cfg):
    assert A.notice([B17M, B17S], cfg) == ""
    assert A.notice([B17M, B17S, RS], cfg) == ""
    assert A.notice([RS, B17S, VE, B17M], cfg) == ""


def test_one_half_of_the_b17_pair_still_shows(cfg):
    assert A.notice([B17M, RS], cfg) == "Together, B17 Max and Rise & Shine give about 465" + TAIL
    assert A.notice([B17S, SU], cfg) == "Together, B17 Syntropy and Sustain give about 300" + TAIL


def test_threshold_is_strictly_over(cfg):
    cfg["threshold_mg"] = 45
    assert A.notice([RS, VE], cfg) == ""          # 45 is not over 45
    cfg["threshold_mg"] = 44
    assert "about 45 mg" in A.notice([RS, VE], cfg)


def test_live_threshold_is_23(cfg):
    # Card 1864 (Glen, 2026-12-31): 20 ug/kg cyanide x 70 kg / 0.059 = 23.7 mg, rounded
    # down because it is a ceiling. Was 25 under card 1728.
    assert cfg["threshold_mg"] == 23
    assert "EFSA" in cfg["threshold_source"] and "2016" in cfg["threshold_source"]
    cfg["per_dose_mg"]["rise--shine"]["mg"] = 10
    cfg["per_dose_mg"]["vital-energy-be"]["mg"] = 13
    assert A.notice([RS, VE], cfg) == ""          # 23 is not over 23
    cfg["per_dose_mg"]["vital-energy-be"]["mg"] = 13.5
    assert "about 24 mg" in A.notice([RS, VE], cfg)   # 23.5 is over, rounds half up


def test_no_live_cart_changes_outcome_between_23_and_25(cfg):
    # Card 1864's claim: the smallest live pair already comes to 45 mg, so moving the
    # threshold from 25 to 23 changes no real cart's outcome.
    live = {s: v["mg"] for s, v in cfg["per_dose_mg"].items()}
    pairs = [a + b for i, a in enumerate(sorted(live.values()))
             for b in sorted(live.values())[i + 1:]]
    assert not [p for p in pairs if 23 < p <= 25]


def test_total_rounds_half_up(cfg):
    cfg["per_dose_mg"]["rise--shine"]["mg"] = 14.5
    assert "about 45 mg" in A.notice([RS, VE], cfg)   # 44.5 -> 45; round() gives 44
    cfg["per_dose_mg"]["rise--shine"]["mg"] = 15.49
    assert "about 45 mg" in A.notice([RS, VE], cfg)
    assert [A.round_half_up(x) for x in (0.5, 1.5, 2.5, 44.5, 45.4)] == [1, 2, 3, 45, 45]


# --- names ----------------------------------------------------------------------------

def test_names_join_without_an_oxford_comma():
    assert A.join_names(["A"]) == "A"
    assert A.join_names(["A", "B"]) == "A and B"
    assert A.join_names(["A", "B", "C"]) == "A, B and C"
    assert A.join_names(["A", "B", "C", "D"]) == "A, B, C and D"


def test_names_follow_cart_order(cfg):
    assert A.notice([SU, VE, RS], cfg).startswith(
        "Together, Sustain, Vital Energy Be and Rise & Shine give about 145")
    # A repeat later in the cart does not move a product.
    assert A.notice([VE, RS, VE], cfg).startswith("Together, Vital Energy Be and Rise & Shine")


def test_escaping_renders_an_ampersand_once():
    text = A.notice([RS, VE])
    assert "Rise & Shine" in text and "&amp;" not in text   # plain text, not pre-escaped
    escaped = html.escape(text)
    assert "Rise &amp; Shine" in escaped and "&amp;amp;" not in escaped
    assert html.unescape(escaped) == text                    # renders as "Rise & Shine"


# --- exclusions are data --------------------------------------------------------------

def test_lifting_breast_support_is_a_data_only_change(cfg):
    cfg["exclude_products"] = []
    assert A.notice([BS, SU], cfg) == "Together, Breast Support and Sustain give about 200" + TAIL


def test_lifting_the_b17_set_is_a_data_only_change(cfg):
    cfg["exclude_sets"] = []
    assert A.notice([B17M, B17S, RS], cfg) == (
        "Together, B17 Max, B17 Syntropy and Rise & Shine give about 665" + TAIL)


def test_a_new_exclusion_is_a_data_only_change(cfg):
    cfg["exclude_sets"].append(["rise--shine", "vital-energy-be"])
    assert A.notice([RS, VE], cfg) == ""
    assert A.notice([RS, SU], cfg) != ""
    cfg["exclude_products"].append("sustain")
    assert A.notice([RS, SU], cfg) == ""


def test_editing_a_loaded_copy_leaves_the_live_config_alone(cfg):
    cfg["exclude_products"] = []
    cfg["exclude_sets"] = []
    assert A.notice([BS, SU]) == ""
    assert A.notice([B17M, B17S]) == ""


def test_the_data_file_holds_the_approved_amounts():
    d = json.loads((ROOT / "data" / "amygdalin_per_dose.json").read_text())
    assert {k: v["mg"] for k, v in d["per_dose_mg"].items()} == {
        "rise--shine": 15, "vital-energy-be": 30, "sustain": 100,
        "b17-syntropy": 200, "b17-max": 450, "breast-support": 100}
    assert all(v.get("source") for v in d["per_dose_mg"].values())
    assert d["exclude_products"] == ["breast-support"]
    assert d["exclude_sets"] == [["b17-max", "b17-syntropy"]]


def test_the_module_names_no_product():
    src = (ROOT / "dashboard" / "amygdalin_notice.py").read_text()
    for slug in ("rise--shine", "vital-energy-be", "sustain", "b17-max", "b17-syntropy",
                 "breast-support"):
        assert f'"{slug}"' not in src and f"'{slug}'" not in src


def test_every_slug_in_the_data_is_a_live_catalogue_product():
    cat = json.loads((ROOT / "data" / "products.json").read_text())["products"]
    d = A.load_config()
    slugs = set(d["per_dose_mg"]) | set(d["exclude_products"])
    slugs |= {s for g in d["exclude_sets"] for s in g}
    for s in slugs:
        assert s in cat and not cat[s].get("inactive"), s
    assert set(d["exclude_products"]) <= set(d["per_dose_mg"])
    assert {s for g in d["exclude_sets"] for s in g} <= set(d["per_dose_mg"])


def test_live_cautions_agree_with_the_data():
    """The three amounts taken from "One dose gives about N mg" still match it."""
    cat = json.loads((ROOT / "data" / "products.json").read_text())["products"]
    d = A.load_config()["per_dose_mg"]
    for s in ("rise--shine", "vital-energy-be", "sustain"):
        m = re.search(r"One dose gives about (\d+) mg of amygdalin", cat[s]["warning"])
        assert m and int(m.group(1)) == d[s]["mg"], s


# --- the pages render it as plain text, once, near the lines --------------------------

@pytest.mark.parametrize("page,needle", [
    ("static/begin-cart.html", 'notice.textContent = (items.length && d && d.amygdalin_notice)'),
    ("static/client-portal.html", "el.textContent = (items.length && d && d.amygdalin_notice)"),
    ("static/invoice.html", "_amyg.textContent = (LINES.length && ORDER.amygdalin_notice)"),
    ("static/begin-buy.html", "escHtml(cg.notice)"),
    ("static/begin-biofield.html", "esc(p.amygdalin_notice)"),
])
def test_each_wired_page_renders_the_field(page, needle):
    src = (ROOT / page).read_text()
    assert needle in src
    assert "innerHTML = d.amygdalin_notice" not in src


def test_store_cart_page_has_one_notice_element():
    src = (ROOT / "static/begin-cart.html").read_text()
    assert src.count('id="amygdalin-notice"') == 1
    assert src.index('id="cart-items"') < src.index('id="amygdalin-notice"') < src.index(
        'id="ship-toggle"')


# --- app wiring, with the real catalogue ----------------------------------------------

os.environ.setdefault("OPENAI_API_KEY", "sk-dummy")
os.environ.setdefault("PINECONE_API_KEY", "pc-dummy")


@pytest.fixture()
def appmod():
    import app
    return app


def test_app_resolves_names_from_the_catalogue(appmod):
    assert appmod._amygdalin_notice_for(["rise--shine", "vital-energy-be"]) == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)
    assert appmod._amygdalin_notice_for(
        ["rise--shine", "brain-boost", "vital-energy-be", "sustain", "sustain"]) == (
        "Together, Rise & Shine, Vital Energy Be and Sustain give about 145" + TAIL)
    assert appmod._amygdalin_notice_for(["b17-max", "b17-syntropy", "rise--shine"]) == ""
    assert appmod._amygdalin_notice_for(["breast-support", "sustain"]) == ""
    assert appmod._amygdalin_notice_for([]) == ""
    assert appmod._amygdalin_notice_for(None) == ""


def test_a_retired_twin_counts_as_its_live_product(appmod, monkeypatch):
    products = copy.deepcopy(appmod._PRODUCTS)
    products["products"]["rise-and-shine-old"] = {
        "name": "Rise and Shine (old)", "inactive": True, "superseded_by": "rise--shine"}
    monkeypatch.setattr(appmod, "_PRODUCTS", products)
    # Resolves to the survivor's slug and name, and counts once beside it.
    assert appmod._amygdalin_notice_for(["rise-and-shine-old", "vital-energy-be"]) == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)
    assert appmod._amygdalin_notice_for(["rise-and-shine-old", "rise--shine"]) == ""


def test_a_failure_never_reaches_the_cart(appmod, monkeypatch):
    from dashboard import amygdalin_notice as mod
    monkeypatch.setattr(mod, "notice", lambda *a, **k: 1 / 0)
    assert appmod._amygdalin_notice_for(["rise--shine", "vital-energy-be"]) == ""


@pytest.fixture()
def cart_client(appmod, monkeypatch, tmp_path):
    import sqlite3
    from dashboard import cart_store as CS
    path = str(tmp_path / "log.db")
    monkeypatch.setattr(appmod, "LOG_DB", path)
    monkeypatch.setattr(appmod, "_PORTAL_CART_ENABLED", True)
    cx = sqlite3.connect(path)
    CS.init_cart_tables(cx)
    cx.close()
    return appmod.app.test_client()


def test_store_cart_api_carries_the_notice(cart_client):
    c = cart_client
    assert c.post("/api/cart/add", json={"slug": "rise--shine", "qty": 3}).status_code == 200
    body = c.get("/api/cart").get_json()
    assert body["amygdalin_notice"] == ""                 # one product, three bottles
    body = c.post("/api/cart/add", json={"slug": "vital-energy-be"}).get_json()
    assert body["amygdalin_notice"] == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)
    body = c.post("/api/cart/add", json={"slug": "sustain", "qty": 2}).get_json()
    assert "Rise & Shine, Vital Energy Be and Sustain give about 145 mg" in body[
        "amygdalin_notice"]
    raw = c.get("/api/cart").get_data(as_text=True)
    assert "&amp;" not in raw                              # JSON carries plain text
    body = c.post("/api/cart/set-qty", json={"slug": "sustain", "qty": 0}).get_json()
    assert "give about 45 mg" in body["amygdalin_notice"]
    body = c.post("/api/cart/add", json={"slug": "breast-support"}).get_json()
    assert body["amygdalin_notice"] == ""


def test_portal_basket_carries_the_notice(appmod, cart_client, monkeypatch):
    import sqlite3
    from dashboard import cart_store as CS
    cx = sqlite3.connect(appmod.LOG_DB)
    tok = CS.get_or_create(cx, "portal-tok", email="p@example.com")
    CS.add_item(cx, tok, "sustain", qty=1, fmt="")
    CS.add_item(cx, tok, "vital-energy-be", qty=4, fmt="")
    monkeypatch.setattr(appmod, "_portal_priced_lines", lambda items, email="": ([], [], 0))
    with appmod.app.test_request_context("/"):
        body = appmod._portal_cart_payload(cx, tok, {"email": "p@example.com", "content": {}})
    cx.close()
    assert body["amygdalin_notice"] == "Together, Sustain and Vital Energy Be give about 130" + TAIL


def test_biofield_review_carries_the_notice(appmod, cart_client, monkeypatch):
    monkeypatch.setattr(appmod, "BIOFIELD_CART_ENABLED", True)
    monkeypatch.setattr(appmod, "_biofield_verify_token", lambda th: (True, {"email": "c@x.com"}))
    monkeypatch.setattr(appmod, "_biofield_visible_slugs",
                        lambda row, email: ["rise--shine", "vital-energy-be", "sustain"])
    monkeypatch.setattr(appmod, "_resolve_ship_address", lambda e, a: {})
    monkeypatch.setattr(appmod, "_mix_match_member", lambda e: False)
    monkeypatch.setattr(appmod, "_price_cart", lambda items, **k: {
        "priced": {"lines": [{"slug": i["slug"], "name": i["slug"], "qty": i["qty"]}
                             for i in items], "subtotal_cents": 0}, "shipping_cents": 0})
    body = cart_client.post("/begin/biofield/tok/order-preview", json={"items": [
        {"slug": "sustain", "qty": 2}, {"slug": "rise--shine", "qty": 1}]}).get_json()
    assert body["ok"] is True
    assert body["amygdalin_notice"] == "Together, Sustain and Rise & Shine give about 115" + TAIL


# --- orders: the notice comes from what the server STORED --------------------------

def _stored_order(items, qbo_lines=None, status="new"):
    o = {"id": 1, "email": "x@example.com", "status": status, "items": items}
    if qbo_lines is not None:
        o["qbo_lines_json"] = json.dumps({"lines": qbo_lines, "discount_cents": 0,
                                          "tax_cents": 0})
    return o


RS_ITEM = {"slug": "rise--shine", "name": "Rise & Shine", "qty": 2, "unit_cents": 1,
           "line_cents": 2}
RS_QBO = {"name": "Rise & Shine", "amount": 0.01, "qty": 2, "description": "Rise & Shine"}
SHIP = {"name": "Shipping (USPS)", "amount": 9.0, "qty": 1, "description": "USPS shipping"}


def _invoice_notice(appmod, order):
    with appmod.app.test_request_context("/"):
        return appmod._invoice_summary(order)["amygdalin_notice"]


def test_invoice_counts_a_name_only_addition(appmod):
    order = _stored_order([RS_ITEM], [RS_QBO, SHIP,
                                      {"name": "Vital Energy Be", "amount": 1.0, "qty": 1}])
    assert _invoice_notice(appmod, order) == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)


def test_invoice_without_qbo_lines_reads_items(appmod):
    order = _stored_order([RS_ITEM, {"slug": "sustain", "name": "Sustain", "qty": 1},
                           {"slug": "vital-energy-be", "name": "Vital Energy Be", "qty": 0}])
    # The zero-quantity line is not counted: 15 + 100.
    assert _invoice_notice(appmod, order) == (
        "Together, Rise & Shine and Sustain give about 115" + TAIL)


def test_a_name_only_breast_support_addition_suppresses(appmod):
    order = _stored_order([RS_ITEM], [RS_QBO, SHIP,
                                      {"name": "Vital Energy Be", "amount": 1.0, "qty": 1},
                                      {"name": "Breast Support", "amount": 1.0, "qty": 1}])
    assert _invoice_notice(appmod, order) == ""


@pytest.mark.parametrize("bad", [
    {"name": "Sustain Plus Mystery Blend", "amount": 1.0, "qty": 1},   # no exact match
    {"name": "Hand-typed consultation", "amount": 1.0, "qty": 1},      # any unresolvable line
    {"amount": 1.0, "qty": 1},                                          # no name at all
])
def test_an_unresolvable_line_suppresses(appmod, bad):
    order = _stored_order([RS_ITEM], [RS_QBO, SHIP,
                                      {"name": "Vital Energy Be", "amount": 1.0, "qty": 1}, bad])
    assert _invoice_notice(appmod, order) == ""
    order = _stored_order([RS_ITEM, dict(bad),
                           {"slug": "vital-energy-be", "name": "Vital Energy Be", "qty": 1}])
    assert _invoice_notice(appmod, order) == ""


def test_an_edited_invoice_whose_stored_lists_disagree_suppresses(appmod):
    # An invoice edit rewrites items, not qbo_lines_json: neither list can be trusted.
    order = _stored_order([RS_ITEM, {"slug": "sustain", "name": "Sustain", "qty": 1}],
                          [RS_QBO, {"name": "Vital Energy Be", "amount": 1.0, "qty": 1}],
                          status="proposed")
    assert _invoice_notice(appmod, order) == ""


def test_garbled_qbo_lines_suppress(appmod):
    order = _stored_order([RS_ITEM, {"slug": "vital-energy-be", "name": "Vital Energy Be",
                                     "qty": 1}])
    order["qbo_lines_json"] = "{not json"
    assert _invoice_notice(appmod, order) == ""


def test_concierge_add_reads_the_stored_order(appmod, cart_client, monkeypatch):
    import sqlite3
    from dashboard import orders as O
    cx = sqlite3.connect(appmod.LOG_DB)
    O.init_orders_table(cx)
    O.upsert_order(cx, source="funnel", external_ref="ref-1", email="b@example.com",
                   total_cents=1000, items=[{"slug": "rise--shine", "qty": 1}])
    O.set_order_qbo_lines(cx, "ref-1", {"lines": [RS_QBO, SHIP], "discount_cents": 0,
                                         "tax_cents": 0})
    cx.close()
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(appmod, "_complement_store_price", lambda slug: 1000)
    monkeypatch.setattr(appmod, "_sale_stock_refusal", lambda cart: None)
    monkeypatch.setattr(appmod, "_waitlist_refusal", lambda slug: None)
    add = lambda slug, **extra: cart_client.post(
        "/begin/concierge/add", json={"slug": slug, "invoice_id": "ref-1", **extra})
    r = add("vital-energy-be")
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    # Simulate a lost response: the page never learns of that add, and sends nothing
    # about it. The next add still counts it, because the server reads its own order.
    body = add("brain-boost").get_json()
    assert body["amygdalin_notice"] == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)
    # Client-supplied slugs are ignored entirely.
    body = add("brain-boost", order_slugs=["sustain", "b17-max"]).get_json()
    assert body["amygdalin_notice"] == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)
    body = add("breast-support").get_json()
    assert body["amygdalin_notice"] == ""


VE_ITEM = {"slug": "vital-energy-be", "name": "Vital Energy Be", "qty": 1, "unit_cents": 1,
           "line_cents": 1}
VE_QBO = {"name": "Vital Energy Be", "amount": 0.01, "qty": 1,
          "description": "Vital Energy Be"}
STATUSES = ["new", "paid", "processing", "shipped", "proposed", "confirmed"]


@pytest.mark.parametrize("status", STATUSES)
def test_unedited_order_shows_the_notice_at_any_status(appmod, status):
    order = _stored_order([RS_ITEM, VE_ITEM], [RS_QBO, VE_QBO, SHIP], status=status)
    assert _invoice_notice(appmod, order) == (
        "Together, Rise & Shine and Vital Energy Be give about 45" + TAIL)


@pytest.mark.parametrize("status", STATUSES)
def test_a_console_edit_that_removes_a_line_suppresses_at_any_status(appmod, status):
    # Reviewer's case: checkout stored Rise & Shine and Vital Energy Be in both lists,
    # then a console edit removed Vital Energy Be from items only.
    order = _stored_order([RS_ITEM, {"slug": "sustain", "name": "Sustain", "qty": 1}],
                          [RS_QBO, VE_QBO, SHIP], status=status)
    assert _invoice_notice(appmod, order) == ""
    order = _stored_order([RS_ITEM], [RS_QBO, VE_QBO, SHIP], status=status)
    assert _invoice_notice(appmod, order) == ""


def test_quantity_zero_lines_are_skipped_in_both_lists(appmod):
    su_item = {"slug": "sustain", "name": "Sustain", "qty": 0}
    su_qbo = {"name": "Sustain", "amount": 1.0, "qty": 0, "description": "Sustain"}
    order = _stored_order([RS_ITEM, VE_ITEM, su_item], [RS_QBO, VE_QBO, su_qbo, SHIP])
    assert "give about 45 mg" in _invoice_notice(appmod, order)
    # Zero in one list and live in the other is a disagreement.
    order = _stored_order([RS_ITEM, VE_ITEM, su_item],
                          [RS_QBO, VE_QBO, dict(su_qbo, qty=1), SHIP])
    assert _invoice_notice(appmod, order) == ""
    order = _stored_order([RS_ITEM, dict(VE_ITEM, qty=-1)], [RS_QBO, dict(VE_QBO, qty=-1)])
    assert _invoice_notice(appmod, order) == ""            # one product left


def test_concierge_add_survives_a_failed_re_read(appmod, cart_client, monkeypatch):
    import sqlite3
    from dashboard import orders as O
    cx = sqlite3.connect(appmod.LOG_DB)
    O.init_orders_table(cx)
    O.upsert_order(cx, source="funnel", external_ref="ref-2", email="b@example.com",
                   total_cents=1000, items=[{"slug": "rise--shine", "qty": 1}])
    O.set_order_qbo_lines(cx, "ref-2", {"lines": [RS_QBO], "discount_cents": 0,
                                         "tax_cents": 0})
    cx.close()
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(appmod, "_complement_store_price", lambda slug: 1000)
    monkeypatch.setattr(appmod, "_sale_stock_refusal", lambda cart: None)
    monkeypatch.setattr(appmod, "_waitlist_refusal", lambda slug: None)
    real, calls = O.find_order_by_external_ref, []

    def flaky(cx, ref):
        calls.append(ref)
        if len(calls) > 1:
            raise RuntimeError("read failed")
        return real(cx, ref)
    monkeypatch.setattr(appmod._bos_orders, "find_order_by_external_ref", flaky)
    r = cart_client.post("/begin/concierge/add",
                         json={"slug": "vital-energy-be", "invoice_id": "ref-2"})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    body = r.get_json()
    assert body["ok"] is True and body["added"] == "Vital Energy Be"
    assert body["amygdalin_notice"] == "" and len(calls) == 2
    # The add itself was saved.
    cx = sqlite3.connect(appmod.LOG_DB)
    cx.row_factory = sqlite3.Row
    saved = json.loads(real(cx, "ref-2")["qbo_lines_json"])["lines"]
    cx.close()
    assert [ln["name"] for ln in saved] == ["Rise & Shine", "Vital Energy Be"]


@pytest.mark.parametrize("raw", [
    "[]", "{}", '""', "0", "true", '"lines"', "[{\"name\": \"Rise & Shine\"}]",
    '{"lines": null}', '{"lines": {}}', '{"lines": "Rise & Shine"}',
    '{"lines": [["Rise & Shine"]]}', '{"lines": [null]}', '{"lines": ["Vital Energy Be"]}',
    '{"discount_cents": 0}',
])
def test_an_unexpected_qbo_lines_shape_is_unreadable(appmod, raw):
    order = _stored_order([RS_ITEM, VE_ITEM])
    assert "give about 45 mg" in _invoice_notice(appmod, order)   # items alone qualify
    order["qbo_lines_json"] = raw
    assert _invoice_notice(appmod, order) == ""


@pytest.mark.parametrize("raw", [None, "", "null"])
def test_absent_qbo_lines_read_the_items(appmod, raw):
    order = _stored_order([RS_ITEM, VE_ITEM])
    order["qbo_lines_json"] = raw
    assert "give about 45 mg" in _invoice_notice(appmod, order)
