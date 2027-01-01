"""Glen, 2026-12-31 (relayed from the youcloned tab): "No bottles of Cinnamon Blue are in
stock." The twin record cinnamon-blue-drops (same bottle, FileMaker 575) still took orders
at $70 while cinnamon-blue read out of stock. It is now marked out of stock too, so the two
records agree. Card 1870's waiting list (PR #2529) replaces this flag with waitlist_only."""
import json
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SLUG = "cinnamon-blue-drops"


def test_the_record_is_waitlist_only_not_out_of_stock():
    # Card 1870/1874 (#2529): waitlist_only replaces #2535's out_of_stock. out_of_stock
    # would suppress the waiting-list offer; waitlist_only still refuses every sale.
    rec = json.loads((ROOT / "data/products.json").read_text())["products"][SLUG]
    assert "out_of_stock" not in rec and rec["waitlist_only"] is True


def test_the_page_offers_no_order():
    app.app.config["TESTING"] = True
    c = app.app.test_client()
    d = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    # Waitlist only: no price, and the waiting-list offer in place of an order (#2529).
    assert d["waitlist_only"] is True and d["price"] == "" and d["price_cents"] is None
    assert d.get("waitlist") and not d.get("out_of_stock_line")
    assert "cta" not in [s.get("id") for s in d.get("sections") or []]


def test_checkout_refuses_it():
    app.app.config["TESTING"] = True
    c = app.app.test_client()
    r = c.post(f"/begin/checkout/{SLUG}", json={"email": "a@x.com", "method": "card"})
    assert r.status_code >= 400
    assert not app._is_orderable(SLUG)
