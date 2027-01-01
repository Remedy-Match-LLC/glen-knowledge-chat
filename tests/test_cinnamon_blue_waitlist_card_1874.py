"""Cinnamon Blue's waiting list (Glen, card 1874, approved 2027-01-01T00:15Z).

The six visitor-facing lines are his approved wording, checked character for character.
Both catalogue records (cinnamon-blue and its twin cinnamon-blue-drops, one bottle,
FileMaker 575) are waitlist only and share one list and one tag. No reason sentence.
The Order section goes (card 1874 carries the card 1313 override).
"""
import json
import sqlite3
from pathlib import Path

import pytest

import app
from dashboard import product_waitlist as pw

ROOT = Path(__file__).resolve().parent.parent
TAG = "cinnamon-blue-waitlist"
SLUGS = ("cinnamon-blue", "cinnamon-blue-drops")
WORDS = {
    "product": "Cinnamon Blue",
    "consent": "Yes, email me when Cinnamon Blue is ready. This consent covers that email only.",
    "intro": ("Cinnamon Blue is not ready to order yet. Join the waiting list and we will email you "
              "when it is. No card, no charge."),
    "reserve_line": "",
    "subject": "Confirm your Cinnamon Blue email",
    "body_lead": "Please confirm you'd like an email when Cinnamon Blue is ready:",
    "page_title": "Confirm your Cinnamon Blue email",
    "success": ("Thank you. You are on the waiting list for Cinnamon Blue. We will email you when "
                "it is ready to order."),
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



@pytest.mark.parametrize("slug", SLUGS)
def test_the_words_are_glens_verbatim(slug):
    assert pw.LISTS[slug] == TAG
    assert pw.TEXTS[slug] == WORDS


@pytest.mark.parametrize("slug", SLUGS)
def test_the_page_sells_nothing_and_offers_the_list(client, slug):
    c, _ = client
    rec = json.loads((ROOT / "data/products.json").read_text())["products"][slug]
    assert rec["waitlist_only"] is True
    d = c.get(f"/begin/product-page-data/{slug}").get_json()
    assert d["waitlist_only"] is True and d["price"] == "" and d["price_cents"] is None
    ids = [s.get("id") for s in d.get("sections") or []]
    assert "cta" not in ids
    # Glen 2026-12-31: "a waiting list for the new formulation". Today's panel is hidden,
    # in the record and in the rebuild source, as SeaAmino's is.
    assert "ingredients" not in ids and rec["hide_sections"] == ["ingredients"]
    corr = json.loads((ROOT / "data/products-manual-corrections.json").read_text())[slug]
    assert corr["hide_sections"] == ["ingredients"]
    assert d["waitlist"] == {"slug": slug, "intro": WORDS["intro"], "consent": WORDS["consent"],
                             "reserve_line": "", "success": WORDS["success"]}


@pytest.mark.parametrize("slug", SLUGS)
def test_checkout_refuses_it(client, slug):
    assert app._waitlist_block(slug) is not None
    assert not app._is_orderable(slug)
    c, _ = client
    r = c.post(f"/begin/checkout/{slug}", json={"email": "a@x.com", "method": "card"})
    assert r.status_code == 400
    # The refusal must be the waiting-list one, not some unrelated 400 (round 2).
    want = app._waitlist_refusal(slug)
    assert want and want in r.get_data(as_text=True)


@pytest.mark.parametrize("slug", SLUGS)
def test_sign_up_email_confirm_and_the_stored_consent(client, slug):
    c, sent = client
    assert c.post(f"/api/waitlist/{slug}", json={"email": "s@x.com", "first_name": "Sam"}).status_code == 200
    assert len(sent) == 1
    to, subject, body = sent[0]
    assert to == "s@x.com" and subject == WORDS["subject"]
    assert body.startswith(f"Hi Sam,\n\n{WORDS['body_lead']}\n")
    assert body.rstrip().endswith(CLOSING)
    with sqlite3.connect(app.LOG_DB) as db:
        rows = db.execute("SELECT product_slug, consent_text FROM product_waitlist WHERE email='s@x.com'").fetchall()
    assert rows == [(slug, WORDS["consent"])]
    token = [ln for ln in body.splitlines() if "/begin/waitlist/confirm/" in ln][0].rsplit("/", 1)[1]
    assert f"<h1>{WORDS['page_title']}</h1>" in c.get(f"/begin/waitlist/confirm/{token}").get_data(as_text=True)
    r = c.post(f"/begin/waitlist/confirm/{token}")
    assert r.headers["Location"].endswith(f"/begin/product/{slug}?waitlist=confirmed")


@pytest.mark.parametrize("slug", SLUGS)
def test_a_catalogue_rebuild_keeps_waitlist_only(slug):
    """Round 3: the corrections replay must carry waitlist_only, or a rebuild reopens sales."""
    import json
    from pathlib import Path
    import importlib.util
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("ae", root / "scripts/apply_enrichment.py")
    ae = importlib.util.module_from_spec(spec); spec.loader.exec_module(ae)
    corr = json.loads((root / "data/products-manual-corrections.json").read_text())
    assert corr[slug]["waitlist_only"] is True
    prods = {slug: {k: v for k, v in json.loads((root / "data/products.json").read_text())
                    ["products"][slug].items() if k != "waitlist_only"}}
    ae.apply_corrections(prods, {slug: corr[slug]})
    assert prods[slug].get("waitlist_only") is True
