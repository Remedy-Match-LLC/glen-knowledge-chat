"""SeaAmino Syntropy's waiting list (Glen, cards #1526 and #1528, 2026-12-23).

Every visitor-facing string is his approved wording, checked here character for character.
The page sells nothing, hides the 2023 ingredient panel, and offers the list in place of
the out-of-stock line. The record itself is read from data/products.json, not patched, so
the test fails if the catalog loses the switch.

At reformulation the new formula's panel goes up in the same change that takes the list
off: remove `waitlist_only`, and replace `ingredients` and drop `hide_sections` in both
data/products.json and data/products-manual-corrections.json. Sign-ups stay for the launch
email.
"""
import json
import sqlite3
from pathlib import Path

import pytest

import app
from dashboard import product_waitlist as pw

ROOT = Path(__file__).resolve().parent.parent
SLUG, TAG = "seaamino-syntropy", "seaamino-syntropy-waitlist"
WORDS = {
    "product": "SeaAmino Syntropy",
    "consent": "Yes, email me when SeaAmino Syntropy is ready. This consent covers that email only.",
    "intro": ("SeaAmino Syntropy is being reformulated. It is not available to order while that work "
              "is under way. Join the waiting list and we will email you when the new formulation "
              "is ready. No card, no charge."),
    "reserve_line": "",
    "subject": "Confirm your SeaAmino Syntropy email",
    "body_lead": "Please confirm you'd like an email when SeaAmino Syntropy is ready:",
    "page_title": "Confirm your SeaAmino Syntropy email",
    "success": ("Thank you. You are on the waiting list for SeaAmino Syntropy. We will email you when "
                "the new formulation is ready."),
}
CLOSING = "If you didn't ask for this, ignore this email and you will not be added.\n\nDr. Glen Swartwout"


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "chat_log.db"))
    app._init_people_table()
    from dashboard.chat_limits import VelocityLimiter
    monkeypatch.setattr(app, "_waitlist_velocity", VelocityLimiter())
    monkeypatch.setattr(app, "_founding_enabled", lambda: False)
    sent = []
    monkeypatch.setattr(app._inbox, "send_email",
                        lambda to, subject, body, **k: sent.append((to, subject, body)) or {"ok": True})
    app.app.config["TESTING"] = True
    return app.app.test_client(), sent


def test_the_words_are_glens_verbatim():
    assert pw.LISTS[SLUG] == TAG
    assert pw.TEXTS[SLUG] == WORDS


def test_the_record_is_waitlist_only_with_the_panel_hidden():
    rec = json.loads((ROOT / "data/products.json").read_text())["products"][SLUG]
    assert rec["waitlist_only"] is True and "out_of_stock" not in rec
    assert rec["hide_sections"] == ["ingredients"]
    corr = json.loads((ROOT / "data/products-manual-corrections.json").read_text())[SLUG]
    assert corr["hide_sections"] == ["ingredients"]      # a catalog rebuild keeps it hidden


def test_the_page_sells_nothing_hides_the_panel_and_offers_the_list(client):
    c, _ = client
    d = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    assert d["waitlist_only"] is True and d["price"] == "" and d["price_cents"] is None
    assert "out_of_stock_line" not in d and "cta_url" not in d
    ids = [s.get("id") for s in d.get("sections") or []]
    assert "ingredients" not in ids and "cta" not in ids
    assert d["waitlist"] == {"slug": SLUG, "intro": WORDS["intro"], "consent": WORDS["consent"],
                             "reserve_line": "", "success": WORDS["success"]}


def test_the_buy_page_data_sells_nothing(client):
    c, _ = client
    d = c.get(f"/begin/product-data/{SLUG}").get_json()
    assert d["waitlist_only"] is True and d["price"] == "" and d.get("qty_pricing") is None
    assert d["waitlist"]["intro"] == WORDS["intro"]


def test_checkout_refuses_it(client, monkeypatch):
    assert app._waitlist_block(SLUG) is not None
    assert not app._is_orderable(SLUG)
    c, _ = client
    calls = []
    for name in ("_stripe_checkout_url_for_order", "_ingest_order"):
        if hasattr(app, name):
            monkeypatch.setattr(app, name, lambda *a, _n=name, **k: calls.append(_n) or "")
    r = c.post(f"/begin/checkout/{SLUG}", json={"email": "a@x.com", "method": "card"})
    assert r.status_code == 400 and calls == []
    r = c.get(f"/begin/buy/{SLUG}")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/begin/product/{SLUG}")


def test_sign_up_email_confirm_and_the_stored_consent(client):
    c, sent = client
    assert c.post(f"/api/waitlist/{SLUG}", json={"email": "s@x.com", "first_name": "Sam"}).status_code == 200
    assert len(sent) == 1
    to, subject, body = sent[0]
    assert to == "s@x.com" and subject == WORDS["subject"]
    assert body.startswith(f"Hi Sam,\n\n{WORDS['body_lead']}\n")
    assert body.rstrip().endswith(CLOSING)
    assert "on the waiting list" not in body                 # not true until they confirm
    with sqlite3.connect(app.LOG_DB) as db:
        rows = db.execute("SELECT product_slug, consent_text FROM product_waitlist WHERE email='s@x.com'").fetchall()
    assert len(rows) == 1 and rows[0][0] == SLUG
    stored = rows[0][1]
    assert stored == WORDS["consent"] and stored.encode() == WORDS["consent"].encode()
    token = [ln for ln in body.splitlines() if "/begin/waitlist/confirm/" in ln][0].rsplit("/", 1)[1]
    page = c.get(f"/begin/waitlist/confirm/{token}").get_data(as_text=True)
    assert f"<h1>{WORDS['page_title']}</h1>" in page
    r = c.post(f"/begin/waitlist/confirm/{token}")
    assert r.headers["Location"].endswith(f"/begin/product/{SLUG}?waitlist=confirmed")
    with sqlite3.connect(app.LOG_DB) as db:
        assert pw.token_status(db, token) == (SLUG, "confirmed")
    # The page they land on carries his opening as the confirmed note.
    assert c.get(f"/begin/product-page-data/{SLUG}").get_json()["waitlist"]["success"] == WORDS["success"]


def test_every_list_closes_with_the_new_line(client, monkeypatch):
    for slug in pw.LISTS:
        body = app._waitlist_confirm_body("", "tok", slug)
        assert body.rstrip().endswith(CLOSING), slug
        assert "nothing more will be sent" not in body
