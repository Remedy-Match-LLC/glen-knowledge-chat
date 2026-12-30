"""Card 1781 (2026-12-30): a slug left with a double or edge hyphen by a dropped "&"
(rise--shine) is reached from its plain spellings by a redirect."""
import importlib

import pytest


@pytest.fixture()
def client(monkeypatch):
    app_mod = importlib.import_module("app")
    cat = {"products": {
        "rise--shine": {"name": "Rise & Shine"},
        "ei13--hearing--learning-": {"name": "EI13 Hearing & Learning"},
        "wash--rinse": {"name": "Wash & Rinse"},
        "wash-rinse-extra": {"name": "Other"},
        "gone--away": {"name": "Gone & Away", "inactive": True},
        "a--b": {"name": "A & B"}, "a-b-": {"name": "A B"},
        "plain-one": {"name": "Plain"},
    }}
    monkeypatch.setattr(app_mod, "_PRODUCTS", cat)
    return app_mod.app.test_client()


@pytest.mark.parametrize("asked,to", [
    ("rise-shine", "rise--shine"),
    ("rise-and-shine", "rise--shine"),
    ("ei13-hearing-learning", "ei13--hearing--learning-"),
    ("ei13-and-hearing-and-learning", "ei13--hearing--learning-"),
    ("wash-rinse", "wash--rinse"),
])
def test_a_plain_spelling_reaches_the_real_page(client, asked, to):
    r = client.get(f"/begin/product/{asked}?utm_source=x")
    assert r.status_code == 302
    assert r.headers["Location"].endswith(f"/begin/product/{to}?utm_source=x")


def test_the_real_slug_is_served_not_redirected(client):
    assert client.get("/begin/product/rise--shine").status_code == 200


@pytest.mark.parametrize("asked", [
    "gone-away",          # its product is inactive
    "a-b",                # two live products claim it
    "plain-one-x",        # no such product
    "Rise-Shine",         # case differs: never guessed
    "shine",              # a fragment
])
def test_no_alias_gives_404(client, asked):
    assert client.get(f"/begin/product/{asked}").status_code == 404


def test_a_well_formed_slug_never_answers_for_another(client):
    import app as app_mod
    assert app_mod._product_slug_alias("plain-one") is None
    assert app_mod._product_slug_alias("wash-rinse-extra") is None
