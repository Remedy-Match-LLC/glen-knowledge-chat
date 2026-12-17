"""Infoceuticals show no Learn more text, and none is written (Glen, card #1286, 2026-12-16)."""
import json
import pathlib

import pytest

import app
from dashboard import product_content as pc

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRODUCTS = json.loads((ROOT / "data/products.json").read_text())["products"]
ACTIVE = [s for s, p in PRODUCTS.items() if "infoceutical" in (p.get("name") or "").lower() and not p.get("inactive")]


@pytest.fixture(autouse=True)
def writer(monkeypatch):
    calls = []
    monkeypatch.setattr(pc, "_cache_get", lambda slug, t: {
        "content": {"markdown": "contains methylene blue", "text": "How it works."},
        "sources": [{"label": "x", "url": "https://x.example"}], "generated_at": "2027", "cached": True})
    monkeypatch.setattr(pc, "_generate_learn_more", lambda *a: calls.append(a) or {"markdown": "new"})
    return calls


def test_all_of_them_are_held_and_nothing_is_written(writer):
    c = app.app.test_client()
    assert len(ACTIVE) == 83
    for s in ACTIVE:
        d = c.get(f"/begin/learn-data/{s}").get_json()
        assert (d["markdown"], d["sources"]) == ("", []), s
        r = c.get(f"/begin/learn/{s}")
        assert r.status_code == 302 and r.headers["Location"].endswith(f"/begin/product/{s}"), s
    assert pc.get_or_generate({"slug": "x", "name": "Night Infoceutical"}, "learn_more", force=True)["content"]["markdown"] == ""
    assert writer == []


def test_the_product_page_stays_with_how_it_works_and_no_link():
    c = app.app.test_client()
    d = c.get("/begin/product-page-data/night").get_json()
    body = next(s["body"] for s in d["sections"] if s["id"] == "research")
    assert body["how_it_works"] == "How it works." and body["learn_hidden"] is True and not body["learn_url"]
    p = c.get("/begin/product-data/night").get_json()
    assert p["how_it_works"] and p["research_hidden"] is True and p["learn_url"] == "" and p["price_cents"]
    assert "learn_hidden === true)) frag.appendChild(link)" in (ROOT / "static/begin-product.html").read_text()


def test_other_products_and_glens_own_text_still_show(monkeypatch, writer):
    c = app.app.test_client()
    assert c.get("/begin/learn-data/spike-shield").get_json()["markdown"] == "contains methylene blue"
    assert c.get("/begin/learn/spike-shield").status_code == 200
    body = next(s["body"] for s in c.get("/begin/product-page-data/spike-shield").get_json()["sections"] if s["id"] == "research")
    assert body["learn_url"] and "learn_hidden" not in body
    # His own text shows, and pinning it never lets the AI write.
    monkeypatch.setitem(app._PRODUCTS["products"]["night"], "copy_pinned", ["research"])
    monkeypatch.setitem(app._PRODUCTS["products"]["night"], "learn_markdown", "Glen's words.")
    assert c.get("/begin/learn-data/night").get_json()["markdown"] == "Glen's words."
    assert c.get("/begin/learn/night").status_code == 200
    pc.get_or_generate({"slug": "night", "name": "Night Infoceutical", "copy_pinned": ["research"]}, "learn_more", force=True)
    assert writer == []
