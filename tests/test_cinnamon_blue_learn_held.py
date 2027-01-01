"""Cinnamon Blue Drops: Learn more text hidden until it is rewritten (Glen, card #1313,
approved 2026-12-23T22:02:23Z). The AI text describes cassia cinnamon and glucose and never
methylene blue. The product stays buyable, and the methylene blue warning stays."""
import json
import pathlib

import pytest

import app
from dashboard import product_content as pc
from scripts.apply_enrichment import apply_corrections

ROOT = pathlib.Path(__file__).resolve().parent.parent
SLUG = "cinnamon-blue-drops"


@pytest.fixture(autouse=True)
def writer(monkeypatch):
    calls = []
    monkeypatch.setattr(pc, "_cache_get", lambda slug, t: {
        "content": {"markdown": "Cassia cinnamon and glucose.", "text": "How it works."},
        "sources": [{"label": "x", "url": "https://x.example"}], "generated_at": "2027", "cached": True})
    monkeypatch.setattr(pc, "_generate_learn_more", lambda *a: calls.append(a) or {"markdown": "new"})
    return calls


def test_no_learn_more_text_and_none_is_written(writer):
    c = app.app.test_client()
    d = c.get(f"/begin/learn-data/{SLUG}").get_json()
    assert (d["markdown"], d["sources"]) == ("", [])
    r = c.get(f"/begin/learn/{SLUG}")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/begin/product/{SLUG}")
    assert writer == []


def test_the_product_page_keeps_its_warning_research_and_order():
    """Only the Learn more text is held (card #1313). The warning, the Order section, the
    research section and its draft stay (blind review: the ruling is narrower than the
    Infoceutical hold)."""
    c = app.app.test_client()
    P = json.loads((ROOT / "data/products.json").read_text())["products"][SLUG]
    d = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["caution"]["body"] == P["warning"]
    assert "research" in secs
    # Card 1870 (Glen, 2026-12-31): Cinnamon Blue is waitlist only, so the page has no
    # Order section now. Card #1313 held only Learn more; this is a later, separate ruling.
    assert P.get("waitlist_only") is True and "cta" not in secs
    assert secs["research"]["body"]["learn_url"] == ""
    assert secs["research"]["body"]["learn_hidden"] is True
    assert not app._learn_held(app._get_product(SLUG))        # research draft not held
    b = c.get(f"/begin/product-data/{SLUG}").get_json()
    assert b["learn_url"] == "" and "research_hidden" not in b


def test_a_cache_miss_writes_nothing(monkeypatch, writer):
    monkeypatch.setattr(pc, "_cache_get", lambda slug, t: None)
    d = app.app.test_client().get(f"/begin/learn-data/{SLUG}").get_json()
    assert d["markdown"] == "" and writer == []


def test_only_this_record_is_held():
    P = json.loads((ROOT / "data/products.json").read_text())["products"]
    assert [s for s, p in P.items() if isinstance(p, dict) and "learn_held" in p] == [SLUG]


def test_the_twin_and_other_products_are_untouched(writer):
    c = app.app.test_client()
    assert c.get("/begin/learn/cinnamon-blue").status_code == 200
    assert not app._learn_held(app._get_product("cinnamon-blue"))
    assert not pc.learn_text_held({"slug": "x", "name": "X", "learn_held": "yes"})


def test_a_rebuild_keeps_the_hold_and_false_releases_it():
    corr = json.loads((ROOT / "data/products-manual-corrections.json").read_text())
    prods = {SLUG: {"slug": SLUG, "name": "Cinnamon Blue Drops"}}
    apply_corrections(prods, {SLUG: corr[SLUG]})
    assert prods[SLUG]["learn_held"] is True
    apply_corrections(prods, {SLUG: {"learn_held": False}})
    assert prods[SLUG]["learn_held"] is False
