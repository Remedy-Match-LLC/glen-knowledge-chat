"""Rae approves every invoice before it goes out (Glen, 2026-12-21).

"Every invoice has to be approved by Rae before it's published or sent out." Rae
approves with a console button and gets an email when an invoice is waiting. An
approval is a fingerprint of the invoice's money content, so any later change clears
it. Orders a customer placed at a checkout are exempt. Orders that existed before the
rule shipped were stamped 'before-rule'.
"""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

repo = Path(__file__).resolve().parent.parent
if str(repo) not in sys.path:
    sys.path.insert(0, str(repo))

from dashboard import invoice_approval as IA  # noqa: E402
from dashboard import orders as O  # noqa: E402

BOTTLE = {"slug": "mix", "price_cents": 7000, "name": "Drink Mix", "bottle_type": "120 g"}
_CAT = {"mix": BOTTLE}
MASTER = "master-k"
RAE_TOK = "tok-rae"
SHAIRA_TOK = "tok-shaira"


def _cx(path):
    cx = sqlite3.connect(path)
    cx.row_factory = sqlite3.Row
    return cx


# ── the module ──────────────────────────────────────────────────────────────

def _mem():
    cx = sqlite3.connect(":memory:")
    cx.row_factory = sqlite3.Row
    O.init_orders_table(cx)
    return cx


def _inhouse(cx, ref="INH-1", total=7000, **kw):
    return O.upsert_order(cx, source=kw.pop("source", "in-house"), external_ref=ref,
                          email=kw.pop("email", "a@b.com"), status=kw.pop("status", "proposed"),
                          items=kw.pop("items", [{"slug": "mix", "name": "Drink Mix", "qty": 1,
                                                  "unit_cents": total, "line_cents": total}]),
                          total_cents=total, **kw)


def test_fingerprint_follows_money_content_only():
    cx = _mem()
    oid = _inhouse(cx)
    o = O.get_order(cx, oid)
    fp = IA.fingerprint(o)
    for change in ({"status": "shipped"}, {"tracking_number": "9400"},
                   {"updated_at": "2030-01-01"}, {"invoice_sent_at": "x"}):
        assert IA.fingerprint({**o, **change}) == fp, change
    for change in ({"total_cents": 7001}, {"shipping_cents": 900}, {"discount_cents": 5},
                   {"adjustment_cents": -100}, {"get_cents": 1},
                   {"points_redeemed_cents": 100}, {"email": "c@d.com"},
                   {"items": [{**o["items"][0], "qty": 2}]}):
        assert IA.fingerprint({**o, **change}) != fp, change
    # Case and spaces in the email are not a change.
    assert IA.fingerprint({**o, "email": " A@B.com "}) == fp


def test_approval_holds_until_content_changes():
    cx = _mem()
    oid = _inhouse(cx)
    assert not IA.is_approved(O.get_order(cx, oid))
    IA.approve(cx, oid, by="rae", via="console-button")
    o = O.get_order(cx, oid)
    assert IA.is_approved(o) and o["rae_approved_by"] == "rae"
    _inhouse(cx, total=8000)                         # same ref: an edit
    assert not IA.is_approved(O.get_order(cx, oid))


def test_storefront_orders_never_wait():
    cx = _mem()
    for src in ("groovekart", "funnel", "reorder", "portal-reorder", "dropship",
                "subscription", "dispensary", "wholesale", "biofield"):
        oid = _inhouse(cx, ref="S-" + src, source=src)
        assert IA.is_approved(O.get_order(cx, oid)), src
    for src in ("in-house", "inhouse", "manual"):
        oid = _inhouse(cx, ref="M-" + src, source=src)
        assert not IA.is_approved(O.get_order(cx, oid)), src


def test_a_row_without_the_column_is_not_approved():
    o = {"source": "in-house", "items": [], "total_cents": 1}
    assert not IA.is_approved(o)


def test_grandfather_stamps_existing_orders_once(tmp_path):
    cx = _cx(str(tmp_path / "g.db"))
    O.init_orders_table(cx)
    old = _inhouse(cx, ref="OLD")
    assert IA.grandfather(cx) == 1
    o = O.get_order(cx, old)
    assert IA.is_approved(o) and o["rae_approved_via"] == "before-rule"
    new = _inhouse(cx, ref="NEW")
    # A later start must not approve an invoice raised after the rule.
    assert IA.grandfather(cx) == 0
    assert not IA.is_approved(O.get_order(cx, new))
    # An amended old invoice then waits for Rae.
    _inhouse(cx, ref="OLD", total=9900)
    assert not IA.is_approved(O.get_order(cx, old))


def test_grandfather_marks_done_with_no_orders_table(tmp_path):
    cx = _cx(str(tmp_path / "e.db"))
    assert IA.grandfather(cx) == 0
    O.init_orders_table(cx)
    oid = _inhouse(cx, ref="AFTER")
    assert IA.grandfather(cx) == 0
    assert not IA.is_approved(O.get_order(cx, oid))


def test_the_app_migration_grandfathers_the_live_db(tmp_path, monkeypatch):
    app = importlib.import_module("app")
    db = str(tmp_path / "live.db")
    with _cx(db) as cx:
        O.init_orders_table(cx)
        oid = _inhouse(cx, ref="LIVE-OLD")
    monkeypatch.setattr(app, "LOG_DB", db)
    app._migrate_orders_rae_approval()
    with _cx(db) as cx:
        o = O.get_order(cx, oid)
    assert IA.is_approved(o) and o["rae_approved_via"] == "before-rule"


# ── the routes ──────────────────────────────────────────────────────────────

@pytest.fixture
def env(tmp_path, monkeypatch):
    app = importlib.import_module("app")
    import dashboard
    db = str(tmp_path / "rae.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    monkeypatch.setattr(app, "CONSOLE_SECRET", MASTER)
    monkeypatch.setattr(dashboard, "CONSOLE_SECRET", MASTER)
    monkeypatch.setattr(app, "_get_product", _CAT.get)
    monkeypatch.setattr(app, "INVOICE_PAYLINK_ENABLED", True)
    monkeypatch.setenv("INVOICE_PAYLINK_ENABLED", "1")
    from dashboard import practitioner_portal as PP
    monkeypatch.setattr(PP, "_LOG_DB", Path(db))
    sent, rae = [], []
    from dashboard import inbox
    monkeypatch.setattr(inbox, "send_email", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(app, "_rae_waiting_send", lambda *a: rae.append(a))
    monkeypatch.setattr(app, "_send_full_report_email", lambda *a, **k: sent.append(a))
    app._init_people_table()
    with _cx(db) as cx:
        O.init_orders_table(cx)
        if not sqlite3_has(cx, "portal_published"):
            cx.execute("ALTER TABLE orders ADD COLUMN portal_published INTEGER DEFAULT 0")
        cx.executescript("""
            CREATE TABLE IF NOT EXISTS workspace_users(id INTEGER PRIMARY KEY, name TEXT,
                display_name TEXT, scope TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS access_tokens(token TEXT PRIMARY KEY, user_id INTEGER,
                created_at TEXT, last_used_at TEXT, revoked_at TEXT, note TEXT);
            INSERT INTO workspace_users(id,name,scope) VALUES (1,'rae','workspace:rae'),
                (2,'shaira','workspace:shaira');
            INSERT INTO access_tokens(token,user_id) VALUES ('tok-rae',1), ('tok-shaira',2);
        """)
        cx.commit()
    monkeypatch.setattr(app._shipping, "_default_db_path", lambda: db)
    with sqlite3.connect(db) as scx:
        app._shipping.init_shipping_schema(scx)
    c = app.app.test_client()

    def staff(method, url, **kw):
        return getattr(c, method)(url, headers={"X-Console-Key": MASTER}, **kw)

    def as_rae(method, url, **kw):
        return getattr(c, method)(url, headers={"X-Console-Key": RAE_TOK}, **kw)

    def create(qty=2):
        r = staff("post", "/api/orders/manual", json={
            "customer": {"name": "Tess Client", "email": "tess@example.com",
                         "address": {"address1": "1", "city": "Hilo", "state": "HI",
                                     "zip": "96720", "country": "US"}},
            "lines": [{"slug": "mix", "qty": qty}], "method": "Zelle"})
        assert r.status_code == 200, r.get_data(as_text=True)
        return r.get_json()["order_id"]

    def order(oid):
        with _cx(db) as cx:
            return O.get_order(cx, oid)

    def token(oid):
        return PP.create_order_invoice_token(oid, db_path=db)

    return dict(app=app, c=c, db=db, staff=staff, as_rae=as_rae, create=create,
                order=order, token=token, sent=sent, rae=rae)


def sqlite3_has(cx, col):
    return col in [r[1] for r in cx.execute("PRAGMA table_info(orders)").fetchall()]


def _send(env, oid):
    with _cx(env["db"]) as cx:
        return O._send_invoice_exec({"order_id": oid}, {"cx": cx})


def _approve(env, oid):
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve")
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.get_json()["rae_approved"] is True
    return r


def _paths_closed(env, oid):
    """Every way the invoice leaves the building refuses. Returns nothing; asserts."""
    with pytest.raises(ValueError, match="Rae has not approved this invoice yet"):
        _send(env, oid)
    r = env["staff"]("post", f"/api/console/order/{oid}/publish-to-portal", json={})
    assert r.status_code == 409 and "Rae has not approved" in r.get_json()["error"]
    assert env["order"](oid)["portal_published"] in (0, None)
    r = env["staff"]("get", f"/api/console/order/{oid}/invoice-link")
    assert r.status_code == 409 and "Rae has not approved" in r.get_json()["error"]
    r = env["staff"]("get", f"/api/console/invoice/{oid}/pdf")
    assert r.status_code == 409
    tok = env["token"](oid)
    j = env["c"].get(f"/api/invoice/{tok}").get_json()
    assert j["held"] is True and "order" not in j
    assert j["message"] == "This invoice is being finalised. You will receive it shortly."
    r = env["c"].post(f"/api/invoice/{tok}/pay", json={"method": "zelle"})
    assert r.status_code == 409 and "being finalised" in r.get_json()["error"]
    r = env["c"].post(f"/api/invoice/{tok}/claim-paid", json={"method": "zelle"})
    assert r.status_code == 409 and "being finalised" in r.get_json()["error"]
    r = env["c"].post(f"/api/invoice/{tok}/apply-points", json={"cents": 100})
    assert r.status_code == 409
    # Even if it were already on the portal, no pay card shows.
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET portal_published=1, invoice_token=? WHERE id=?",
                   (tok, oid))
        cx.commit()
        assert env["app"]._published_invoices_for(cx, "tess@example.com") == []
        cx.execute("UPDATE orders SET portal_published=0 WHERE id=?", (oid,))
        cx.commit()


def test_a_new_manual_invoice_waits_and_rae_hears_once(env):
    oid = env["create"]()
    o = env["order"](oid)
    assert not IA.is_approved(o)
    assert not o.get("portal_published")
    assert len(env["rae"]) == 1
    subject, plain, html = env["rae"][0]
    assert "Tess Client" in plain and "$" in plain
    assert f"/console/orders?order={oid}" in plain
    # Nothing in the content changed: no second email.
    env["app"]._notify_rae_waiting([oid])
    assert len(env["rae"]) == 1


def test_every_path_is_closed_until_rae_approves(env):
    oid = env["create"]()
    _paths_closed(env, oid)


def test_rae_approval_opens_every_path(env):
    oid = env["create"]()
    _approve(env, oid)
    o = env["order"](oid)
    assert o["rae_approved_by"] == "rae" and o["rae_approved_via"] == "console-button"
    assert o["rae_approved_at"]
    tok = env["token"](oid)
    j = env["c"].get(f"/api/invoice/{tok}").get_json()
    assert j["ok"] is True and j["order"]
    r = env["c"].post(f"/api/invoice/{tok}/pay", json={"method": "zelle"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert env["staff"]("get", f"/api/console/order/{oid}/invoice-link").status_code == 200
    assert env["staff"]("get", f"/api/console/invoice/{oid}/pdf").status_code == 200
    r = env["staff"]("post", f"/api/console/order/{oid}/publish-to-portal", json={})
    assert r.status_code == 200
    with _cx(env["db"]) as cx:
        cards = env["app"]._published_invoices_for(cx, "tess@example.com")
    assert len(cards) == 1
    res = _send(env, oid)
    assert "emailed" in res["message"]


def test_the_master_key_cannot_approve(env):
    oid = env["create"]()
    r = env["staff"]("post", f"/api/console/order/{oid}/approve")
    assert r.status_code == 403
    assert r.get_json()["error"] == "Only Rae can approve an invoice."
    r = env["c"].post(f"/api/console/order/{oid}/approve",
                      headers={"X-Console-Key": SHAIRA_TOK})
    assert r.status_code == 403
    assert not IA.is_approved(env["order"](oid))
    # Anyone signed in can read the state.
    j = env["staff"]("get", f"/api/console/order/{oid}/approve").get_json()
    assert j["needs_rae_approval"] is True and j["rae_approved"] is False


def test_the_console_order_list_carries_the_approval(env):
    oid = env["create"]()
    rows = env["staff"]("get", "/api/orders").get_json()["data"]
    row = next(r for r in rows if r["id"] == oid)
    assert row["needs_rae_approval"] is True and row["rae_approved"] is False
    _approve(env, oid)
    rows = env["staff"]("get", "/api/orders").get_json()["data"]
    assert next(r for r in rows if r["id"] == oid)["rae_approved"] is True


def test_an_edit_clears_the_approval_and_rae_hears_again(env):
    oid = env["create"]()
    _approve(env, oid)
    assert len(env["rae"]) == 1
    r = env["staff"]("post", f"/api/orders/{oid}/edit",
                     json={"lines": [{"slug": "mix", "qty": 5}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert not IA.is_approved(env["order"](oid))
    assert len(env["rae"]) == 2
    _paths_closed(env, oid)
    _approve(env, oid)
    assert IA.is_approved(env["order"](oid))


def test_a_client_edit_on_their_own_page_keeps_the_approval(env):
    oid = env["create"]()
    _approve(env, oid)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/update", json={"lines": [{"slug": "mix", "qty": 3}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    o = env["order"](oid)
    assert IA.is_approved(o) and o["rae_approved_via"] == "client-edit"
    assert o["rae_approved_by"] == "rae"


def test_a_paid_receipt_stays_viewable(env):
    oid = env["create"]()
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET pay_status='paid', status='new' WHERE id=?", (oid,))
        cx.commit()
    tok = env["token"](oid)
    j = env["c"].get(f"/api/invoice/{tok}").get_json()
    assert j["ok"] is True and j.get("order")


def test_storefront_order_routes_are_unaffected(env):
    with _cx(env["db"]) as cx:
        oid = O.upsert_order(cx, source="dropship", external_ref="DS-1",
                             email="tess@example.com", status="new", total_cents=7000,
                             items=[{"slug": "mix", "qty": 1, "unit_cents": 7000,
                                     "line_cents": 7000}])
    tok = env["token"](oid)
    j = env["c"].get(f"/api/invoice/{tok}").get_json()
    assert j["ok"] is True and j.get("order")
    assert env["staff"]("get", f"/api/console/order/{oid}/invoice-link").status_code == 200
    env["app"]._notify_rae_waiting([oid])
    assert env["rae"] == []


def test_a_failed_email_to_rae_never_fails_the_create(env, monkeypatch):
    def boom(*a):
        raise RuntimeError("gmail down")
    monkeypatch.setattr(env["app"], "_rae_waiting_send", boom)
    oid = env["create"]()
    assert oid
    # The notice was not recorded, so the next change tries again.
    monkeypatch.setattr(env["app"], "_rae_waiting_send", lambda *a: env["rae"].append(a))
    env["app"]._notify_rae_waiting([oid])
    assert len(env["rae"]) == 1
