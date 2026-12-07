"""A review link we sent counts as proof of purchase (Glen, 2026-12-06: "yes, link
counts"). A buyer forwarded the link to the family member who used the product; her
own email had no order, so every submit was refused with "no verified purchase"."""
from pathlib import Path

from tests.test_reviews_spec2a1 import _reload_reviews_app

PAGE = (Path(__file__).resolve().parent.parent / "static" / "begin-product.html").read_text()


def _scorer(monkeypatch):
    from dashboard import review_scoring as rs
    monkeypatch.setattr(rs, "score_review", lambda *a, **k: {
        "compliance_ok": True, "reasons": "ok", "quality_points": 2, "recommend_publish": True})


def _two_slugs(appmod):
    it = iter(appmod._PRODUCTS["products"].keys())
    return next(it), next(it)


def test_forwarded_link_lets_another_email_review(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    _scorer(monkeypatch)
    slug, _ = _two_slugs(appmod)
    tok = appmod._review_token_mint("buyer@x.com", slug)
    c = appmod.app.test_client()
    r = c.post("/api/reviews", data={"slug": slug, "rating": "5", "body": "helped",
                                     "email": "user@x.com", "rt": tok})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["ok"]


def test_no_link_still_refused(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    slug, _ = _two_slugs(appmod)
    c = appmod.app.test_client()
    for rt in (None, "", "garbage", 123):
        body = {"slug": slug, "rating": 5, "body": "x", "email": "user@x.com"}
        if rt is not None:
            body["rt"] = rt
        assert c.post("/api/reviews", json=body).status_code == 403


def test_link_for_another_product_is_refused(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    slug, other = _two_slugs(appmod)
    tok = appmod._review_token_mint("buyer@x.com", other)
    r = appmod.app.test_client().post("/api/reviews", json={
        "slug": slug, "rating": 5, "body": "x", "email": "user@x.com", "rt": tok})
    assert r.status_code == 403


def test_page_sends_the_link_token():
    assert "new URLSearchParams(location.search).get('rt')" in PAGE
    assert "fd.append('rt', _rt)" in PAGE


def test_one_link_verifies_only_one_other_email(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    _scorer(monkeypatch)
    slug, _ = _two_slugs(appmod)
    tok = appmod._review_token_mint("buyer@x.com", slug)
    c = appmod.app.test_client()

    def post(email):
        return c.post("/api/reviews", json={"slug": slug, "rating": 5, "body": "x",
                                            "email": email, "rt": tok}).status_code

    assert post("first@x.com") == 200
    assert post("First@X.com ") == 200          # the same person, editing
    assert post("second@x.com") == 403          # a second address is refused
    assert post("buyer@x.com") == 200           # the buyer it was sent to still may
    from dashboard import points
    import sqlite3
    with sqlite3.connect(appmod.LOG_DB) as cx:
        assert points.balance(cx, "second@x.com") == 0


def test_renamed_product_keeps_its_link(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    _scorer(monkeypatch)
    old, live = _two_slugs(appmod)
    tok = appmod._review_token_mint("buyer@x.com", old)
    monkeypatch.setattr(appmod, "_superseded", lambda s: live if s == old else s)
    r = appmod.app.test_client().post("/api/reviews", json={
        "slug": live, "rating": 5, "body": "x", "email": "user@x.com", "rt": tok})
    assert r.status_code == 200, r.get_data(as_text=True)


def test_a_failed_save_frees_the_link(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    _scorer(monkeypatch)
    slug, _ = _two_slugs(appmod)
    tok = appmod._review_token_mint("buyer@x.com", slug)
    from dashboard import product_reviews as pr
    real = pr.upsert_review

    def boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(pr, "upsert_review", boom)
    c = appmod.app.test_client()
    c.application.config["PROPAGATE_EXCEPTIONS"] = False
    assert c.post("/api/reviews", json={"slug": slug, "rating": 5, "body": "x",
                                        "email": "typo@x.com", "rt": tok}).status_code == 500
    monkeypatch.setattr(pr, "upsert_review", real)
    assert c.post("/api/reviews", json={"slug": slug, "rating": 5, "body": "x",
                                        "email": "right@x.com", "rt": tok}).status_code == 200


def test_a_failed_edit_keeps_an_earlier_claim(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    _scorer(monkeypatch)
    slug, _ = _two_slugs(appmod)
    tok = appmod._review_token_mint("buyer@x.com", slug)
    c = appmod.app.test_client()
    c.application.config["PROPAGATE_EXCEPTIONS"] = False
    body = {"slug": slug, "rating": 5, "body": "x", "email": "first@x.com", "rt": tok}
    assert c.post("/api/reviews", json=body).status_code == 200
    from dashboard import product_reviews as pr
    real = pr.upsert_review
    monkeypatch.setattr(pr, "upsert_review", lambda *a, **k: (_ for _ in ()).throw(RuntimeError()))
    assert c.post("/api/reviews", json=body).status_code == 500
    monkeypatch.setattr(pr, "upsert_review", real)
    assert c.post("/api/reviews", json=dict(body, email="third@x.com")).status_code == 403


def test_a_link_with_no_buyer_email_proves_nothing(monkeypatch, tmp_path):
    appmod = _reload_reviews_app(monkeypatch, tmp_path)
    slug, _ = _two_slugs(appmod)
    tok = appmod._review_token_mint("", slug)
    assert appmod._review_link_proves(tok, slug, "user@x.com") is None
