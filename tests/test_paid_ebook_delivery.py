"""Paid ebooks are delivered on payment (Glen, 2026-11-30).

The ten $10 `book-*-ebook` products are granted to the buyer's portal Library when
an order is marked paid, on every mark-paid path in dashboard.orders. The PDF streams
from the private R2 bucket only: no static/ copy, no fallback, 503 when R2 fails.
"""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

from dashboard import client_portal as CP
from dashboard import ebook_catalog as CAT
from dashboard import orders as O
from dashboard import paid_ebooks as PE
from dashboard import portal_library as LIB

EMAIL = "Buyer@Example.com"
EM = "buyer@example.com"
BOOK = "book-the-shire-ebook"
BOOK_LINE = {"slug": BOOK, "name": "The Shire ebook", "price_cents": 1000, "qty": 1}
BOTTLE_LINE = {"slug": "mix", "name": "Drink Mix", "price_cents": 7000, "qty": 1}

PAID_SLUGS = {
    "book-anima-medica-ebook", "book-materia-medica-ebook", "book-the-shire-ebook",
    "book-emf-pollution-solutions-ebook", "book-living-universe-ebook",
    "book-cataract-solutions-ebook", "book-macular-regeneration-ebook",
    "book-dry-eye-relief-ebook", "book-healing-glaucoma-ebook",
    "book-refreshing-vision-ebook",
}


@pytest.fixture
def cx(tmp_path, monkeypatch):
    monkeypatch.delenv("STOCK_COUNTS_ENABLED", raising=False)
    for hook in ("_points_settle_hook", "_referral_settle_hook", "_membership_grant_hook"):
        if hasattr(O, hook):
            monkeypatch.setattr(O, hook, None)
    c = sqlite3.connect(str(tmp_path / "o.db"))
    c.row_factory = sqlite3.Row
    O.init_orders_table(c)
    from dashboard import db as DB
    if not DB.column_exists(c, "orders", "portal_published"):
        c.execute("ALTER TABLE orders ADD COLUMN portal_published INTEGER DEFAULT 0")
    c.commit()
    yield c
    c.close()


def _order(cx, items, *, total=1000, ref="BEGIN-1", status="proposed", email=EMAIL):
    oid = O.upsert_order(cx, source="checkout", external_ref=ref, status=status,
                         email=email, name="Buyer", items=items, total_cents=total)
    cx.commit()
    return oid


def _grants(cx, email=EM):
    LIB.init_table(cx)
    return {g["slug"]: g["source_site"] for g in LIB.list_for_email(cx, email)}


def _has_portal(cx, email=EM):
    CP.init_client_portal_table(cx)
    return cx.execute("SELECT 1 FROM client_portals WHERE email=?", (email,)).fetchone() is not None


# ── catalog ────────────────────────────────────────────────────────────────────

def test_ten_paid_ebooks_have_a_private_key_and_no_static_dir():
    assert set(CAT.PAID_CATALOG) == PAID_SLUGS
    for slug, e in CAT.PAID_CATALOG.items():
        assert e["pdf_key"] == f"ebooks/full/{slug}.pdf"
        assert "dir" not in e and "pdf" not in e and "audio" not in e
        assert CAT.get(slug) is e and CAT.get_starter(slug) is None


def test_titles_match_the_store_names():
    import json
    prods = json.loads(Path("data/products.json").read_text())["products"]
    for slug, e in CAT.PAID_CATALOG.items():
        assert prods[slug]["name"] == e["title"] and prods[slug].get("digital") is True


def test_starters_unchanged():
    assert {e["slug"] for e in CAT.all()} == {
        "healing-glaucoma-starter", "macular-regeneration-starter",
        "cataract-solutions-starter", "dry-eye-relief-starter", "refreshing-vision-starter"}
    for e in CAT.all():
        assert CAT.get(e["slug"]) is e and CAT.get_starter(e["slug"]) is e
        assert "pdf_key" not in e and e["dir"] == e["slug"]


# ── grant on each paid path ────────────────────────────────────────────────────

def test_set_order_payment_grants_and_creates_no_portal(cx):
    """Card return, Stripe webhook, caregiver pay, practitioner return and the
    alt-pay record-payment all mark paid through set_order_payment. No portal is
    made here: _ingest_order provisions it and sends the welcome."""
    oid = _order(cx, [BOOK_LINE, BOTTLE_LINE])
    assert not _grants(cx) and not _has_portal(cx)
    O.set_order_payment(cx, oid, method="card", amount_cents=8000)
    assert _grants(cx) == {BOOK: f"store-order-{oid}"}
    assert not _has_portal(cx)


def test_record_payment_action_grants(cx):
    oid = _order(cx, [BOOK_LINE])
    O._record_payment_exec({"order_id": oid, "method": "zelle", "amount_cents": 1000},
                           {"cx": cx})
    assert BOOK in _grants(cx)


def test_mark_paid_keep_status_grants(cx):
    oid = _order(cx, [BOOK_LINE], status="done")
    O.mark_order_paid_keep_status(cx, oid, method="card", amount_cents=1000)
    assert BOOK in _grants(cx)


def test_zero_total_autopay_grants(cx):
    oid = _order(cx, [dict(BOOK_LINE, price_cents=0)], total=0)
    assert O.autopay_zero_total_order(cx, oid) is True
    assert BOOK in _grants(cx)


def test_no_charge_settle_grants(cx):
    oid = _order(cx, [dict(BOOK_LINE, price_cents=0)], total=0)
    O.mark_no_charge(cx, oid)
    assert BOOK in _grants(cx)


def test_existing_portal_is_left_untouched(cx):
    CP.init_client_portal_table(cx)
    CP.upsert_portal(cx, EM, "Kept Name", {"biofield_status": "ready", "x": 1})
    before = cx.execute("SELECT name, content_json, token_hash FROM client_portals "
                        "WHERE email=?", (EM,)).fetchone()
    oid = _order(cx, [BOOK_LINE])
    O.set_order_payment(cx, oid, method="card", amount_cents=1000)
    after = cx.execute("SELECT name, content_json, token_hash FROM client_portals "
                       "WHERE email=?", (EM,)).fetchone()
    assert tuple(before) == tuple(after)
    assert cx.execute("SELECT COUNT(*) FROM client_portals").fetchone()[0] == 1


def test_grant_is_idempotent(cx):
    oid = _order(cx, [BOOK_LINE])
    O.set_order_payment(cx, oid, method="card", amount_cents=1000)
    assert PE.grant_for_paid_order(cx, O.get_order(cx, oid)) == []
    assert cx.execute("SELECT COUNT(*) FROM ebook_grants").fetchone()[0] == 1


# ── no grant when unpaid, or for other lines ───────────────────────────────────

def test_unpaid_order_grants_nothing(cx):
    oid = _order(cx, [BOOK_LINE])
    assert PE.grant_for_paid_order(cx, O.get_order(cx, oid)) == []
    O.set_order_payment_claimed(cx, oid, method="zelle")
    assert PE.grant_for_paid_order(cx, O.get_order(cx, oid)) == []
    assert not _grants(cx) and not _has_portal(cx)


@pytest.mark.parametrize("status", ["cancelled", "refunded", "Cancelled"])
def test_cancelled_or_refunded_paid_order_grants_nothing(cx, status):
    oid = _order(cx, [BOOK_LINE])
    cx.execute("UPDATE orders SET pay_status='paid', status=? WHERE id=?", (status, oid))
    cx.commit()
    assert PE.grant_for_paid_order(cx, O.get_order(cx, oid)) == []
    assert PE.grant_missing_for_email(cx, EM) == []
    assert not _grants(cx)


def test_grant_rereads_the_order_row(cx):
    """A cancel that lands after the caller read the order is seen at grant time."""
    oid = _order(cx, [BOOK_LINE])
    O.set_order_payment(cx, oid, method="card", amount_cents=1000)
    stale = O.get_order(cx, oid)
    cx.execute("DELETE FROM ebook_grants")
    cx.execute("UPDATE orders SET status='cancelled' WHERE id=?", (oid,))
    cx.commit()
    assert stale["status"] != "cancelled"
    assert PE.grant_for_paid_order(cx, stale) == []
    assert not _grants(cx)


def test_mark_paid_keep_status_on_cancelled_order_grants_nothing(cx):
    oid = _order(cx, [BOOK_LINE], status="cancelled")
    O.mark_order_paid_keep_status(cx, oid, method="card", amount_cents=1000)
    assert not _grants(cx)


# ── self-healing delivery ──────────────────────────────────────────────────────

def test_grant_missing_for_email_heals_a_lost_grant(cx, monkeypatch):
    monkeypatch.setattr(PE, "_products", lambda: {
        "bundle-x": {"grants_ebooks": ["book-living-universe-ebook"]}})
    a = _order(cx, [BOOK_LINE], ref="A")
    b = _order(cx, [{"slug": "bundle-x", "qty": 1}], ref="B")
    u = _order(cx, [{"slug": "book-anima-medica-ebook", "qty": 1}], ref="U")   # unpaid
    for oid in (a, b):
        cx.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (oid,))
    cx.commit()
    assert not _grants(cx)                               # payment hook never ran
    got = PE.grant_missing_for_email(cx, EMAIL)
    assert set(got) == {BOOK, "book-living-universe-ebook"}
    assert _grants(cx) == {BOOK: f"store-order-{a}",
                           "book-living-universe-ebook": f"store-order-{b}"}
    assert PE.grant_missing_for_email(cx, EM) == []      # idempotent
    assert not _has_portal(cx) and u


def test_non_ebook_and_starter_lines_grant_nothing(cx):
    oid = _order(cx, [BOTTLE_LINE, {"slug": "healing-glaucoma-starter", "qty": 1},
                      {"slug": "book-the-shire", "qty": 1}])
    O.set_order_payment(cx, oid, method="card", amount_cents=7000)
    assert not _grants(cx)


# ── grants_ebooks hook ─────────────────────────────────────────────────────────

def test_grants_ebooks_bundle_hook(monkeypatch):
    prods = {"bundle-x": {"grants_ebooks": ["book-the-shire-ebook", "book-anima-medica-ebook",
                                            "healing-glaucoma-starter", "not-a-book"]}}
    got = PE.ebook_slugs_for_items([{"slug": "bundle-x"}, BOOK_LINE], prods)
    assert got == ["book-the-shire-ebook", "book-anima-medica-ebook"]


def test_grants_ebooks_hook_through_payment(cx, monkeypatch):
    monkeypatch.setattr(PE, "_products", lambda: {
        "bundle-x": {"grants_ebooks": ["book-living-universe-ebook", "book-materia-medica-ebook"]}})
    oid = _order(cx, [{"slug": "bundle-x", "qty": 1}])
    O.set_order_payment(cx, oid, method="card", amount_cents=2000)
    assert set(_grants(cx)) == {"book-living-universe-ebook", "book-materia-medica-ebook"}


# ── backfill dry run ───────────────────────────────────────────────────────────

def test_backfill_dry_run_counts_a_bundle_only_order(cx, monkeypatch):
    monkeypatch.setattr(PE, "_products", lambda: {
        "bundle-x": {"grants_ebooks": ["book-the-shire-ebook", "book-anima-medica-ebook"]}})
    oid = _order(cx, [{"slug": "bundle-x", "qty": 1}], ref="BUNDLE")
    cx.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (oid,))
    cx.commit()
    assert PE.backfill_dry_run(cx) == {"paid_orders_with_ebooks": 1, "ebook_grants_due": 2,
                                       "orders_already_granted": 0}


def test_backfill_dry_run_counts_and_writes_nothing(cx):
    a = _order(cx, [BOOK_LINE], ref="A")
    _order(cx, [BOOK_LINE], ref="B")                         # unpaid: not counted
    c = _order(cx, [BOTTLE_LINE], ref="C")
    for oid in (a, c):
        cx.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (oid,))
    cx.commit()
    LIB.init_table(cx)
    before = cx.execute("SELECT COUNT(*) FROM ebook_grants").fetchone()[0]
    assert PE.backfill_dry_run(cx) == {"paid_orders_with_ebooks": 1, "ebook_grants_due": 1,
                                       "orders_already_granted": 0}
    assert cx.execute("SELECT COUNT(*) FROM ebook_grants").fetchone()[0] == before


# ── the library routes ─────────────────────────────────────────────────────────

class _Body:
    def __init__(self, data):
        self._d = data

    def iter_chunks(self, chunk_size=65536):
        yield self._d


class _R2:
    def __init__(self, body=b"%PDF-1.7 paid", exc=None):
        self.body, self.exc, self.calls = body, exc, []

    def get_object(self, **kw):
        self.calls.append(kw)
        if self.exc:
            raise self.exc
        return {"Body": _Body(self.body), "ContentType": "binary/octet-stream",
                "ContentLength": len(self.body)}


@pytest.fixture
def appenv(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import app as appmod
    importlib.reload(appmod)
    monkeypatch.setattr(appmod, "STATIC", str(tmp_path))
    # A planted public copy: the paid route must never serve it.
    d = tmp_path / "ebooks" / BOOK
    d.mkdir(parents=True)
    (d / "starter.pdf").write_bytes(b"%PDF-PUBLIC-LEAK")
    return appmod


def _token(appmod, email, slug=None):
    c = sqlite3.connect(appmod.LOG_DB)
    CP.init_client_portal_table(c)
    LIB.init_table(c)
    tok = CP.ensure_token(c, email, "T")
    if slug:
        LIB.grant(c, email, slug, "store-order-1")
    c.commit()
    c.close()
    return tok


def test_asset_404_without_grant(appenv, monkeypatch):
    r2 = _R2()
    monkeypatch.setattr(appenv, "_r2", lambda: r2)
    tok = _token(appenv, EM)
    r = appenv.app.test_client().get(f"/api/portal/{tok}/library/{BOOK}/pdf")
    assert r.status_code == 404 and r2.calls == []


def test_asset_streams_from_r2_no_store(appenv, monkeypatch):
    r2 = _R2()
    monkeypatch.setattr(appenv, "_r2", lambda: r2)
    tok = _token(appenv, EM, BOOK)
    r = appenv.app.test_client().get(f"/api/portal/{tok}/library/{BOOK}/pdf")
    assert r.status_code == 200 and r.data == b"%PDF-1.7 paid"
    assert r.headers["Content-Type"] == "application/pdf"
    assert r.headers["Content-Disposition"] == f'inline; filename="{BOOK}.pdf"'
    assert r.headers["Cache-Control"] == "private, no-store"
    assert r2.calls == [{"Bucket": "rm-clips", "Key": CAT.get(BOOK)["pdf_key"]}]


def test_no_static_fallback_when_r2_fails(appenv, monkeypatch):
    monkeypatch.setattr(appenv, "_r2", lambda: _R2(exc=RuntimeError("down")))
    tok = _token(appenv, EM, BOOK)
    r = appenv.app.test_client().get(f"/api/portal/{tok}/library/{BOOK}/pdf")
    assert r.status_code == 503 and b"PUBLIC-LEAK" not in r.data


def test_paid_ebook_has_no_audio(appenv, monkeypatch):
    r2 = _R2()
    monkeypatch.setattr(appenv, "_r2", lambda: r2)
    tok = _token(appenv, EM, BOOK)
    r = appenv.app.test_client().get(f"/api/portal/{tok}/library/{BOOK}/audio")
    assert r.status_code == 404 and r2.calls == []


def test_listing_shows_paid_title_without_audio_and_starter_unchanged(appenv):
    tok = _token(appenv, EM, BOOK)
    c = sqlite3.connect(appenv.LOG_DB)
    LIB.grant(c, EM, "healing-glaucoma-starter", "healingglaucoma.com")
    c.commit()
    c.close()
    items = {i["slug"]: i for i in appenv.app.test_client()
             .get(f"/api/portal/{tok}/library").get_json()["items"] if i.get("slug")}
    assert items[BOOK]["title"] == "The Shire ebook" and items[BOOK]["audio_url"] is None
    assert items[BOOK]["pdf_url"] == f"/api/portal/{tok}/library/{BOOK}/pdf"
    s = items["healing-glaucoma-starter"]
    assert s["audio_url"] == f"/api/portal/{tok}/library/healing-glaucoma-starter/audio"


def test_free_optin_cannot_claim_a_paid_ebook(appenv, monkeypatch):
    monkeypatch.setattr(appenv, "_send_library_ready", lambda *a, **k: pytest.fail("sent"))
    r = appenv.app.test_client().post("/api/ebook/optin", json={
        "email": "x@example.com", "ebook_slug": BOOK, "source_site": "x"})
    assert r.status_code == 400
    c = sqlite3.connect(appenv.LOG_DB)
    LIB.init_table(c)
    assert not LIB.has(c, "x@example.com", BOOK)
    c.close()


def _paid_order_in_app_db(appmod, email, items):
    c = sqlite3.connect(appmod.LOG_DB)
    O.init_orders_table(c)
    oid = O.upsert_order(c, source="checkout", external_ref="HEAL-1", email=email,
                         name="B", items=items, total_cents=1000)
    c.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (oid,))
    c.commit()
    c.close()
    return oid


def test_library_listing_heals_a_missing_grant(appenv):
    tok = _token(appenv, EM)
    _paid_order_in_app_db(appenv, EMAIL, [BOOK_LINE])
    items = appenv.app.test_client().get(f"/api/portal/{tok}/library").get_json()["items"]
    assert [i["slug"] for i in items if i.get("kind") == "ebook"] == [BOOK]


def test_asset_route_heals_a_missing_grant(appenv, monkeypatch):
    r2 = _R2()
    monkeypatch.setattr(appenv, "_r2", lambda: r2)
    tok = _token(appenv, EM)
    _paid_order_in_app_db(appenv, EMAIL, [BOOK_LINE])
    r = appenv.app.test_client().get(f"/api/portal/{tok}/library/{BOOK}/pdf")
    assert r.status_code == 200 and r.data == b"%PDF-1.7 paid"


def test_heal_failure_never_breaks_the_library(appenv, monkeypatch):
    def boom(cx, email):
        cx.execute("SELECT * FROM no_such_table")
    monkeypatch.setattr(PE, "grant_missing_for_email", boom)
    tok = _token(appenv, EM, BOOK)
    c = appenv.app.test_client()
    assert c.get(f"/api/portal/{tok}/library").status_code == 200
    monkeypatch.setattr(appenv, "_r2", lambda: _R2())
    assert c.get(f"/api/portal/{tok}/library/{BOOK}/pdf").status_code == 200


# ── the public /clip/ route never serves a paid ebook ─────────────────────────

def _clip_variants(key):
    from urllib.parse import quote
    up = key.upper()
    return [
        key, "/" + key, "//" + key, key.replace("/", "//"), "./" + key,
        "ebooks/./full/" + key.split("/")[-1], up, "Ebooks/" + key[len("ebooks/"):],
        quote(key, safe=""), quote(quote(key, safe=""), safe=""),
        "%65books/" + key[len("ebooks/"):], "ebooks%2Ffull%2F" + key.split("/")[-1],
        "ebooks\\full\\" + key.split("/")[-1], "x/../" + key,
    ]


def test_clip_refuses_every_paid_key(appenv, monkeypatch):
    r2 = _R2()
    monkeypatch.setattr(appenv, "_r2", lambda: r2)
    c = appenv.app.test_client()
    for e in CAT.PAID_CATALOG.values():
        for k in _clip_variants(e["pdf_key"]):
            r = c.get("/clip/" + k, follow_redirects=True)   # // is a 308 to the single-slash form
            assert r.status_code == 404, k
            assert b"%PDF" not in r.data, k
    assert r2.calls == []
    for k in ("ebooks", "ebooks/", "EBOOKS/x.mp3", "ebooks/healing-glaucoma/starter/audio.mp3"):
        assert c.get("/clip/" + k).status_code == 404, k
    assert r2.calls == []


def test_clip_still_serves_other_keys(appenv, monkeypatch):
    r2 = _R2(body=b"MP4DATA")
    monkeypatch.setattr(appenv, "_r2", lambda: r2)
    c = appenv.app.test_client()
    for k in ("clips/a.mp4", "ebooks-promo/teaser.mp4", "my-ebooks/x.mp4"):
        r = c.get("/clip/" + k)
        assert r.status_code == 200 and r.data == b"MP4DATA", k
        assert r.headers["Cache-Control"] == "public, max-age=86400"
    assert [kw["Key"] for kw in r2.calls] == ["clips/a.mp4", "ebooks-promo/teaser.mp4",
                                               "my-ebooks/x.mp4"]
    assert c.get("/clip/packing-photos/a.jpg").status_code == 404
