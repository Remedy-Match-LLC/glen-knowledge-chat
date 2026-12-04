# tests/test_scan_freshness_routes.py
"""Routes for the e4l scan-freshness ingest endpoint + the Biofield gate
auto-verifying a fresh voice scan from that server-side index."""
import datetime as _dt
import sqlite3

import app as appmod
from dashboard import biofield_store
from dashboard import scan_freshness as sf

TEST_EMAIL = "p@x.com"

def _signed(name, email):
    # The sign-in email cookies are signed since 2026-10-15; a plain value is refused.
    import app
    return app._sign_email_cookie(name, email)



def _db(monkeypatch, tmp_path):
    """Point LOG_DB + DATA_DIR at tmp_path and enable the biofield gate."""
    db = str(tmp_path / "log.db")
    monkeypatch.setattr(appmod, "LOG_DB", db)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("BIOFIELD_CHECKOUT_ENABLED", "1")
    # Clean any pre-existing row for the shared test email so the index is
    # deterministic regardless of LOG_DB state.
    cx = sqlite3.connect(db)
    biofield_store.init_table(cx)
    sf.init_table(cx)
    cx.execute("DELETE FROM scan_freshness WHERE email=lower(?)", (TEST_EMAIL,))
    cx.commit()
    cx.close()
    return db


def _cron_secret():
    import os
    return os.environ.get("CRON_SECRET") or appmod.CONSOLE_SECRET


def _auth_client(email=TEST_EMAIL):
    c = appmod.app.test_client()
    c.set_cookie("rm_biofield_email", _signed("rm_biofield_email", email), domain="localhost")
    return c


def _two_days_ago_iso():
    return (_dt.date.today() - _dt.timedelta(days=2)).isoformat()


# ── Ingest endpoint ──────────────────────────────────────────────────────────

def test_ingest_requires_cron_secret(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    c = appmod.app.test_client()
    body = {"rows": [{"email": TEST_EMAIL, "last_scan_date": _two_days_ago_iso()}]}
    # No secret
    assert c.post("/api/e4l/scan-freshness", json=body).status_code == 401
    # Wrong secret
    r = c.post("/api/e4l/scan-freshness", json=body,
               headers={"X-Cron-Secret": "nope-wrong"})
    assert r.status_code == 401


def test_ingest_upserts_with_secret(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path)
    c = appmod.app.test_client()
    d = _two_days_ago_iso()
    body = {"rows": [{"email": TEST_EMAIL, "last_scan_date": d}]}
    r = c.post("/api/e4l/scan-freshness", json=body,
               headers={"X-Cron-Secret": _cron_secret()})
    assert r.status_code == 200, r.get_data(as_text=True)
    j = r.get_json()
    assert j["ok"] is True
    assert j["upserted"] == 1
    # The same tmp LOG_DB reflects the upsert
    cx = sqlite3.connect(db)
    try:
        assert sf.latest_scan_date(cx, TEST_EMAIL) == d
    finally:
        cx.close()


# ── Gate auto-verify (fresh scan greens the scan item, no self-confirm) ──────

def test_gate_auto_verifies_fresh_scan(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path)
    # Seed paid + photo + an inbound_leads intake row so payment/photo/intake
    # are already green — scan is the only item under test.
    cx = sqlite3.connect(db)
    biofield_store.seed_paid(cx, TEST_EMAIL, via="stripe", order_ref="INV1")
    biofield_store.set_photo_on_file(cx, TEST_EMAIL, str(tmp_path / "x.png"))
    cx.execute(
        "CREATE TABLE IF NOT EXISTS inbound_leads ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, received_at TEXT, source TEXT, "
        "email TEXT, first_name TEXT, raw_json TEXT)")
    cx.execute(
        "INSERT INTO inbound_leads (received_at, source, email, first_name, raw_json) "
        "VALUES (?,?,?,?,?)",
        ("2026-06-14T00:00:00Z", "practice-better", TEST_EMAIL, "Pat", "{}"))
    cx.commit()
    cx.close()

    c = _auth_client()
    # Scan NOT self-confirmed yet → scan item still needed.
    body = c.get("/api/biofield/ready").get_json()
    assert body["items"]["scan"]["status"] == "needed"
    assert body["booking_unlocked"] is False

    # Push a fresh scan via the ingest endpoint (no self-confirm call).
    tc = appmod.app.test_client()
    r = tc.post("/api/e4l/scan-freshness",
                json={"rows": [{"email": TEST_EMAIL,
                                "last_scan_date": _two_days_ago_iso()}]},
                headers={"X-Cron-Secret": _cron_secret()})
    assert r.status_code == 200, r.get_data(as_text=True)

    # Gate now auto-greens scan and unlocks booking.
    body = c.get("/api/biofield/ready").get_json()
    assert body["items"]["scan"]["status"] == "green"
    assert body["booking_unlocked"] is True


# ── Quiet catch-up (Glen, 3 Dec 2026) ───────────────────────────────────────

def _tag_spy(monkeypatch):
    tagged = []
    monkeypatch.setattr(appmod, "_tag_scanned_in_ghl", lambda em: tagged.append(em) or True)
    return tagged


def test_a_quiet_push_stores_the_date_and_tags_nobody(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path)
    tagged = _tag_spy(monkeypatch)
    d = _two_days_ago_iso()
    r = appmod.app.test_client().post(
        "/api/e4l/scan-freshness", headers={"X-Cron-Secret": _cron_secret()},
        json={"quiet": True, "rows": [{"email": TEST_EMAIL, "last_scan_date": d}]})
    j = r.get_json()
    assert r.status_code == 200 and j["quiet"] is True
    assert j["new_scanners"] == 1 and j["ghl_tagged"] == 0 and tagged == []
    cx = sqlite3.connect(db)
    try:
        assert sf.latest_scan_date(cx, TEST_EMAIL) == d
    finally:
        cx.close()


def test_after_a_quiet_push_only_a_newer_scan_is_tagged(monkeypatch, tmp_path):
    _db(monkeypatch, tmp_path)
    tagged = _tag_spy(monkeypatch)
    c = appmod.app.test_client()
    h = {"X-Cron-Secret": _cron_secret()}
    old = _two_days_ago_iso()
    c.post("/api/e4l/scan-freshness", headers=h,
           json={"quiet": True, "rows": [{"email": TEST_EMAIL, "last_scan_date": old}]})
    c.post("/api/e4l/scan-freshness", headers=h,
           json={"rows": [{"email": TEST_EMAIL, "last_scan_date": old}]})
    assert tagged == []
    c.post("/api/e4l/scan-freshness", headers=h,
           json={"rows": [{"email": TEST_EMAIL, "last_scan_date": _dt.date.today().isoformat()}]})
    assert tagged == [TEST_EMAIL]


def _seed_other(db):
    cx = sqlite3.connect(db)
    cx.execute("INSERT OR REPLACE INTO scan_freshness (email,last_scan_date,updated_at) "
               "VALUES ('someone-else@x.com','2020-01-01','x')")
    cx.commit(); cx.close()


def test_only_a_literal_true_is_quiet(monkeypatch, tmp_path):
    _seed_other(_db(monkeypatch, tmp_path))
    tagged = _tag_spy(monkeypatch)
    r = appmod.app.test_client().post(
        "/api/e4l/scan-freshness", headers={"X-Cron-Secret": _cron_secret()},
        json={"quiet": "no", "rows": [{"email": TEST_EMAIL, "last_scan_date": _two_days_ago_iso()}]})
    assert r.get_json()["quiet"] is False and tagged == [TEST_EMAIL]


def test_an_empty_store_is_quiet_even_when_not_asked(monkeypatch, tmp_path):
    db = _db(monkeypatch, tmp_path)
    cx = sqlite3.connect(db); cx.execute("DELETE FROM scan_freshness"); cx.commit(); cx.close()
    tagged = _tag_spy(monkeypatch)
    r = appmod.app.test_client().post(
        "/api/e4l/scan-freshness", headers={"X-Cron-Secret": _cron_secret()},
        json={"rows": [{"email": TEST_EMAIL, "last_scan_date": _two_days_ago_iso()}]})
    assert r.get_json()["quiet"] is True and tagged == []
