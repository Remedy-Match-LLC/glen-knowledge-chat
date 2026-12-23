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


def test_the_product_page_keeps_its_warning_and_drops_the_link():
    c = app.app.test_client()
    d = c.get(f"/begin/product-page-data/{SLUG}").get_json()
    ids = [s["id"] for s in d["sections"]]
    assert "caution" in ids or any(i.startswith("caution") for i in ids)
    for s in d["sections"]:
        if s["id"] == "research":
            assert s["body"].get("learn_url") == "" and s["body"].get("learn_hidden") is True
    b = c.get(f"/begin/product-data/{SLUG}").get_json()
    assert b["learn_url"] == ""
    assert "methylene blue" in json.dumps(d).lower()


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
