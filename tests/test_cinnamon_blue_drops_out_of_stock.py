"""Glen, 2026-12-31 (relayed from the youcloned tab): "No bottles of Cinnamon Blue are in
stock." The twin record cinnamon-blue-drops (same bottle, FileMaker 575) still took orders
at $70 while cinnamon-blue read out of stock. It is now marked out of stock too, so the two
records agree. Card 1870's waiting list (PR #2529) replaces this flag with waitlist_only."""
import json
from pathlib import Path

import app

ROOT = Path(__file__).resolve().parent.parent
SLUG = "cinnamon-blue-drops"


def test_the_record_is_out_of_stock():
    rec = json.loads((ROOT / "data/products.json").read_text())["products"][SLUG]
    assert rec["out_of_stock"] is True


def test_the_page_offers_no_order():
    app.app.config["TESTING"] = True
    c = app.app.test_client()
    d = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    assert d.get("out_of_stock_line")
    assert "cta" not in [s.get("id") for s in d.get("sections") or []]


def test_checkout_refuses_it():
    app.app.config["TESTING"] = True
    c = app.app.test_client()
    r = c.post(f"/begin/checkout/{SLUG}", json={"email": "a@x.com", "method": "card"})
    assert r.status_code >= 400
    assert not app._is_orderable(SLUG)
