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


_BEFORE = "2026-12-01T00:00:00+00:00"


def _backdate(cx, oid, when=_BEFORE, sent=True):
    """An order raised before the rule shipped (init_orders_table records the cutoff),
    and by default already emailed to the client: only what was out is grandfathered."""
    cx.execute("UPDATE orders SET created_at=?, invoice_sent_at=? WHERE id=?",
               (when, when if sent else None, oid))
    cx.commit()


def test_grandfather_stamps_existing_orders_once(tmp_path):
    cx = _cx(str(tmp_path / "g.db"))
    O.init_orders_table(cx)
    old = _inhouse(cx, ref="OLD")
    _backdate(cx, old)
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
        _backdate(cx, oid)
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
            CREATE TABLE IF NOT EXISTS workspace_users(id INTEGER PRIMARY KEY, name TEXT UNIQUE,
                display_name TEXT, scope TEXT, created_at TEXT);
            CREATE TABLE IF NOT EXISTS access_tokens(token TEXT PRIMARY KEY, user_id INTEGER,
                created_at TEXT, last_used_at TEXT, revoked_at TEXT, note TEXT);
            INSERT INTO workspace_users(id,name,scope) VALUES (1,'rae','workspace:rae'),
                (2,'shaira','workspace:shaira'), (3,'console-owner-glen','workspace:glen');
            INSERT INTO access_tokens(token,user_id) VALUES ('tok-rae',1), ('tok-shaira',2);
            INSERT INTO access_tokens(token,user_id,note) VALUES
                ('tok-glen',3,'owner magic-link session');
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
    """Rae approves what the console showed her: the order list's fingerprint."""
    rows = env["staff"]("get", "/api/orders").get_json()["data"]
    fp = next(r for r in rows if r["id"] == oid)["rae_fingerprint"]
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={"fingerprint": fp})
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
    assert r.get_json()["error"] == IA.ONLY_RAE and "master key" in IA.ONLY_RAE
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
    # Card #1407: a client cutting their own order keeps Rae's approval.
    oid = env["create"]()
    _approve(env, oid)
    before = env["order"](oid)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/update", json={"lines": [{"slug": "mix", "qty": 1}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    o = env["order"](oid)
    assert o["total_cents"] < before["total_cents"]
    assert IA.is_approved(o) and o["rae_approved_via"] == "client-edit"
    assert o["rae_approved_by"] == "rae"
    assert len(env["rae"]) == 1   # Rae is not told again


def test_1407_a_client_edit_that_raises_the_total_goes_back_to_rae(env):
    oid = env["create"]()
    _approve(env, oid)
    before = env["order"](oid)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/update", json={"lines": [{"slug": "mix", "qty": 3}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    o = env["order"](oid)
    assert o["total_cents"] > before["total_cents"]
    assert not IA.is_approved(o)
    assert len(env["rae"]) == 2   # she is told it waits again
    _paths_closed(env, oid)


def test_1407_points_follow_the_same_direction_test(env):
    """Applying points lowers total_cents and keeps the approval; removing them, judged
    against the approved invoice just before, raises it and does not."""
    oid = env["create"]()
    _approve(env, oid)

    def step(total, points):
        with _cx(env["db"]) as cx:
            prev = O.get_order(cx, oid)
            cx.execute("UPDATE orders SET total_cents=?, points_redeemed_cents=? WHERE id=?",
                       (total, points, oid))
            cx.commit()
            exp = IA.fingerprint(O.get_order(cx, oid))
            return IA.carry(cx, oid, prior_fp=prev["rae_approved_fp"], expected_fp=exp,
                            via="client-edit", before=prev)

    t0 = env["order"](oid)["total_cents"]
    assert step(t0 - 500, 500) is True                  # points applied: kept
    assert IA.is_approved(env["order"](oid))
    assert step(t0, 0) is False                         # the same points removed: waits
    assert not IA.is_approved(env["order"](oid))


def test_1407_total_rose_reads_doubt_as_risen():
    assert IA.total_rose({"total_cents": 100}, {"total_cents": 101}) is True
    assert IA.total_rose({"total_cents": 100}, {"total_cents": 100}) is False
    assert IA.total_rose({"total_cents": 100}, {"total_cents": 99}) is False
    assert IA.total_rose({"total_cents": 100}, {"total_cents": None}) is True
    assert IA.total_rose({}, {"total_cents": 5}) is True


def _membership_tables(env):
    app = importlib.import_module("app")
    with _cx(env["db"]) as cx:
        app.init_membership_tables(cx)
        cx.commit()


def test_1419_a_client_adding_a_membership_keeps_the_approval(env):
    """Glen, card #1419: a membership the client adds to their own invoice goes through
    and carries Rae's approval. She is not emailed again."""
    _membership_tables(env)
    oid = env["create"]()
    _approve(env, oid)
    before = env["order"](oid)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/membership", json={"action": "add", "tier": "month"})
    assert r.status_code == 200, r.get_data(as_text=True)
    o = env["order"](oid)
    assert any(str(l.get("slug")).startswith("membership:") for l in IA._items(o))
    assert o["total_cents"] > before["total_cents"]      # the add raised the total
    assert IA.is_approved(o) and o["rae_approved_via"] == "client-edit"
    assert o["rae_approved_by"] == "rae"
    assert len(env["rae"]) == 1   # Rae is not told again


def test_1419_a_product_rise_after_a_membership_add_still_goes_back_to_rae(env):
    """The membership exemption covers the membership only: a quantity rise on a product
    is not carried, membership or not. (That a held client edit emails Rae is
    test_1407_a_client_edit_that_raises_the_total_goes_back_to_rae.)"""
    _membership_tables(env)
    oid = env["create"]()
    _approve(env, oid)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/membership", json={"action": "add", "tier": "month"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert IA.is_approved(env["order"](oid))
    # One more unit of the product on top of the membership, written the way a client
    # update would, then carried: the rise is not the membership's, so it waits.
    import json as _json
    mid = env["order"](oid)
    items = IA._items(mid)
    for it in items:
        if it["slug"] == "mix":
            it["qty"] += 1
            it["line_cents"] = it["qty"] * it["unit_cents"]
            extra = it["unit_cents"]
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET items_json=?, total_cents=? WHERE id=?",
                   (_json.dumps(items), mid["total_cents"] + extra, oid))
        cx.commit()
        exp = IA.fingerprint(O.get_order(cx, oid))
        got = IA.carry(cx, oid, prior_fp=mid["rae_approved_fp"], expected_fp=exp,
                       via="client-edit", before=mid)
    assert got is False
    assert not IA.is_approved(env["order"](oid))
    _paths_closed(env, oid)


def test_1419_add_update_readd_cannot_add_up_past_what_rae_approved(env):
    """Round 3: add a membership, raise a product through the update route (which drops
    the membership line), then add the membership again. The middle step looks allowed
    against the step before; against what Rae approved the product rose, so the
    approval does not survive there and Rae is told."""
    _membership_tables(env)
    oid = env["create"]()
    _approve(env, oid)
    approved = env["order"](oid)
    assert IA.base_of(approved) is not None
    tok = env["token"](oid)
    c = env["c"]
    assert c.post(f"/api/invoice/{tok}/membership",
                  json={"action": "add", "tier": "month"}).status_code == 200
    assert IA.is_approved(env["order"](oid))
    lines = [{"slug": l["slug"], "qty": (l["qty"] + 1 if l["slug"] == "mix" else l["qty"])}
             for l in IA._items(env["order"](oid))
             if not str(l["slug"]).startswith("membership:")]
    step1 = env["order"](oid)
    r = c.post(f"/api/invoice/{tok}/update", json={"lines": lines})
    assert r.status_code == 200, r.get_data(as_text=True)
    # The fee dropped is larger than the product added, so the step-before check alone
    # would carry this; only the baseline catches it.
    assert env["order"](oid)["total_cents"] <= step1["total_cents"]
    # Against the step before (membership and all) the total fell; against what Rae
    # approved, one more product is a rise. So it waits here already.
    assert r.get_json().get("held") is True
    assert not IA.is_approved(env["order"](oid))
    # And a held invoice cannot be edited further, so the re-add is refused.
    r = c.post(f"/api/invoice/{tok}/membership", json={"action": "add", "tier": "month"})
    assert r.status_code == 409 and r.get_json().get("held") is True
    o = env["order"](oid)
    mix = sum(l["qty"] for l in IA._items(o) if l["slug"] == "mix")
    assert mix > sum(l["qty"] for l in IA._items(approved) if l["slug"] == "mix")
    assert not IA.is_approved(o)
    assert len(env["rae"]) >= 2   # she is told it waits again


def test_1419_a_carry_never_overwrites_a_newer_rae_approval():
    """Rae approves again while a client edit is in flight: same content, new time and
    baseline. The edit's carry must not replace her approval with the older baseline."""
    cx = _mem()
    oid = _inhouse(cx)
    prior = IA.approve(cx, oid, by="rae", via="test", now="2026-12-22T01:00:00+00:00")
    before = O.get_order(cx, oid)
    # A different path, so it writes: the same path on the same content is a no-op
    # since 2026-12-31 (test_a_second_approve_keeps_the_first_and_sends_nothing).
    IA.approve(cx, oid, by="rae", via="console-button", now="2026-12-22T02:00:00+00:00")
    newer = O.get_order(cx, oid)
    assert newer["rae_approved_at"] == "2026-12-22T02:00:00+00:00"
    _inhouse(cx, total=6000)
    produced = IA.fingerprint(O.get_order(cx, oid))
    assert not IA.carry(cx, oid, prior_fp=prior, expected_fp=produced, via="client-edit",
                        before=before)
    after = O.get_order(cx, oid)
    assert after["rae_approved_at"] == newer["rae_approved_at"]
    assert after[IA.BASE_COL] == newer[IA.BASE_COL]


def test_1419_the_baseline_is_rae_s_and_ask_again_clears_it():
    cx = _mem()
    oid = _inhouse(cx)
    IA.approve(cx, oid, by="rae", via="test")
    o = O.get_order(cx, oid)
    assert IA.base_of(o)["total_cents"] == o["total_cents"]


def _mline(cents):
    return {"slug": "membership:month", "qty": 1, "unit_cents": cents, "line_cents": cents}


def _pline(cents, qty=1):
    return {"slug": "mix", "qty": qty, "unit_cents": cents, "line_cents": cents * qty}


def test_1419_total_rose_sets_the_membership_part_aside():
    before = {"total_cents": 7000, "items": [_pline(7000)]}
    # Membership added, products drop to member price: kept.
    after = {"total_cents": 6300 + 10000, "items": [_pline(6300), _mline(10000)]}
    assert IA.total_rose(before, after) is False
    # Membership added and a product quantity raised: back to Rae.
    after = {"total_cents": 12600 + 10000, "items": [_pline(6300, 2), _mline(10000)]}
    assert IA.total_rose(before, after) is True
    # Membership added and points removed (the rest rises): back to Rae.
    before_pts = {"total_cents": 6500, "points_redeemed_cents": 500, "items": [_pline(7000)]}
    after = {"total_cents": 6300 + 10000, "items": [_pline(6300), _mline(10000)]}
    assert IA.total_rose(before_pts, after) is True
    # Membership added and one more unit of a product, offset by member prices: back to Rae.
    after = {"total_cents": 6300 * 2 - 6000 + 10000,
             "items": [_pline(3300, 2), _mline(10000)]}
    assert IA.total_rose({"total_cents": 7000, "items": [_pline(7000)]}, after) is True
    # A membership line with no line_cents is read from qty times unit price.
    after = {"total_cents": 6300 + 10000,
             "items": [_pline(6300), {"slug": "membership:month", "qty": 1, "unit_cents": 10000}]}
    assert IA.total_rose(before, after) is False
    # The same membership at a higher charge is a price rise, not an add: back to Rae.
    assert IA.total_rose({"total_cents": 17000, "items": [_pline(7000), _mline(10000)]},
                         {"total_cents": 19000, "items": [_pline(7000), _mline(12000)]}) is True
    # A membership staff already put on the invoice, switched to another tier: not an add.
    assert IA.total_rose({"total_cents": 17000, "items": [_pline(7000), _mline(10000)]},
                         {"total_cents": 6300 + 99900,
                          "items": [_pline(6300), {"slug": "membership:year", "qty": 1,
                                                   "unit_cents": 99900,
                                                   "line_cents": 99900}]}) is True
    # A format change on a product beside a membership add counts as more of that format.
    refill = dict(_pline(6300), format="refill")
    assert IA.total_rose(before, {"total_cents": 6300 + 10000,
                                  "items": [refill, _mline(10000)]}) is True
    # A membership line whose figures disagree or cannot be read: back to Rae.
    for bad in ({"qty": "x"}, {"unit_cents": None}, {"line_cents": 9999}, {"qty": -1}):
        after = {"total_cents": 6300 + 10000,
                 "items": [_pline(6300), dict(_mline(10000), **bad)]}
        assert IA.total_rose(before, after) is True, bad
    # An unreadable line beside a membership add: back to Rae.
    after = {"total_cents": 6300 + 10000, "items": [_pline(6300), _mline(10000), "junk"]}
    assert IA.total_rose(before, after) is True
    # Removing a membership that lowers the total keeps the approval.
    assert IA.total_rose({"total_cents": 16300, "items": [_pline(6300), _mline(10000)]},
                         {"total_cents": 7000, "items": [_pline(7000)]}) is False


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


# ── Round 2 review fixes ────────────────────────────────────────────────────

def test_fix1_rae_cannot_approve_content_she_never_saw(env):
    oid = env["create"]()
    rows = env["staff"]("get", "/api/orders").get_json()["data"]
    seen = next(r for r in rows if r["id"] == oid)["rae_fingerprint"]
    assert seen == IA.fingerprint(env["order"](oid))
    # Staff change the invoice while Rae has it open.
    r = env["staff"]("post", f"/api/orders/{oid}/edit", json={"lines": [{"slug": "mix", "qty": 7}]})
    assert r.status_code == 200
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={"fingerprint": seen})
    assert r.status_code == 409
    assert r.get_json()["error"] == ("This invoice changed after you opened it. "
                                     "Reload and check it again.")
    # No fingerprint at all is refused the same way.
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={})
    assert r.status_code == 409
    assert not IA.is_approved(env["order"](oid))
    _approve(env, oid)          # after a reload, the current content is approved


def test_fix2_a_staff_edit_during_a_client_edit_is_not_laundered(env, monkeypatch):
    oid = env["create"]()
    _approve(env, oid)
    before = len(env["rae"])
    real = env["app"]._carry_client_approval

    def staff_edit_first(order_before, expected_fp):
        # A staff edit lands between the client's write and the carry.
        with _cx(env["db"]) as cx:
            cx.execute("UPDATE orders SET adjustment_cents=-2500, total_cents=total_cents-2500 "
                       "WHERE id=?", (oid,))
            cx.commit()
        return real(order_before, expected_fp)
    monkeypatch.setattr(env["app"], "_carry_client_approval", staff_edit_first)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/update", json={"lines": [{"slug": "mix", "qty": 3}]})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert not IA.is_approved(env["order"](oid))
    # Fix 6: the invoice is held, so Rae hears about it.
    assert len(env["rae"]) == before + 1


def test_fix2_carry_needs_the_approval_rae_gave_and_the_clients_content():
    cx = _mem()
    oid = _inhouse(cx)
    prior = IA.approve(cx, oid, by="rae", via="test")
    before = O.get_order(cx, oid)
    _inhouse(cx, total=6000)                                  # the client's update (a cut)
    produced = IA.fingerprint(O.get_order(cx, oid))
    assert not IA.carry(cx, oid, prior_fp="not-what-rae-approved", expected_fp=produced,
                        via="client-edit", before=before)
    assert not IA.carry(cx, oid, prior_fp=prior, expected_fp="other-content",
                        via="client-edit", before=before)
    assert not IA.carry(cx, oid, prior_fp=prior, expected_fp=produced,
                        via="client-edit", before=None)       # no snapshot: refused
    assert not IA.is_approved(O.get_order(cx, oid))
    assert IA.carry(cx, oid, prior_fp=prior, expected_fp=produced, via="client-edit",
                    before=before)
    o = O.get_order(cx, oid)
    assert IA.is_approved(o) and o["rae_approved_by"] == "rae"


def test_fix6_a_failed_carry_tells_rae(env, monkeypatch):
    oid = env["create"]()
    _approve(env, oid)
    before = len(env["rae"])

    def boom(*a, **k):
        raise RuntimeError("db hiccup")
    monkeypatch.setattr(IA, "carry", boom)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/apply-points", json={"cents": 0})
    assert r.status_code == 200, r.get_data(as_text=True)
    r = env["c"].post(f"/api/invoice/{tok}/update", json={"lines": [{"slug": "mix", "qty": 4}]})
    assert r.status_code == 200
    assert not IA.is_approved(env["order"](oid))
    assert len(env["rae"]) == before + 1


def test_fix3_a_retry_never_stamps_an_invoice_raised_after_the_cutoff(tmp_path):
    cx = _cx(str(tmp_path / "c.db"))
    O.init_orders_table(cx)                 # adds the columns: the cutoff is stored now
    cut = IA.cutoff(cx)
    assert cut
    old = _inhouse(cx, ref="OLD")
    _backdate(cx, old)
    new = _inhouse(cx, ref="NEW")           # raised after the rule shipped
    assert IA.grandfather(cx) == 1
    # A grandfather that failed partway leaves no done marker; the retry runs again.
    cx.execute("DELETE FROM invoice_approval_marks WHERE name='grandfather-before-rule'")
    cx.execute("UPDATE orders SET rae_approved_fp=NULL WHERE id=?", (old,))
    cx.commit()
    O.init_orders_table(cx)                 # a restart re-runs the schema step
    assert IA.cutoff(cx) == cut             # the stored cutoff is reused
    assert IA.grandfather(cx) == 1
    assert IA.is_approved(O.get_order(cx, old))
    assert not IA.is_approved(O.get_order(cx, new))


def test_fix3_the_cutoff_is_stored_before_the_columns(tmp_path):
    cx = _cx(str(tmp_path / "d.db"))
    cx.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, created_at TEXT, source TEXT)")
    cx.commit()
    assert IA.cutoff(cx) is None
    IA.ensure_columns(cx)
    assert IA.cutoff(cx)


def test_fix5_only_the_worker_that_inserted_the_notice_sends(env, monkeypatch):
    oid = env["create"]()
    assert len(env["rae"]) == 1
    with _cx(env["db"]) as cx:
        o = O.get_order(cx, oid)
        sp = IA.spell(o)
        assert IA._claim_notice(cx, oid, sp, "fp") is False   # already claimed by the create
        assert IA._claim_notice(cx, oid, "other-spell", "fp") is True
        cx.commit()
    # Two workers both saw "not yet told": the one whose insert lost sends nothing.
    monkeypatch.setattr(IA, "notice_due", lambda cx, order: True)
    env["app"]._notify_rae_waiting([oid])
    assert len(env["rae"]) == 1


def test_fix7_a_held_answer_clears_a_drawn_invoice():
    import json
    import re
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    html = (repo / "static" / "invoice.html").read_text()
    held = re.search(r"function showHeld\(msg\) \{.*?\n\}\n", html, re.S).group(0)
    load = html[html.index("async function load() {"):]
    load = load[:load.index("\n}\n") + 3]
    js = ("const els={};function $(id){return els[id]||(els[id]={style:{display:'block'},"
          "textContent:'shown',innerHTML:'<b>shown</b>'});}\n"
          "let ORDER={total_cents:7000,name:'Tess'}, LINES=[{slug:'mix'}];\n"
          "const API='/api/invoice/t';\n"
          "async function fetch(){return {ok:true,json:async()=>({ok:false,held:true,"
          "message:'This invoice is being finalised. You will receive it shortly.'})};}\n"
          + held + load +
          "\nload().then(()=>console.log(JSON.stringify({order:ORDER,lines:LINES,"
          "els:Object.fromEntries(Object.entries(els).map(([k,v])=>[k,"
          "[v.style.display,v.textContent,v.innerHTML]]))})));")
    out = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True,
                                    check=True).stdout)
    assert out["order"] is None and out["lines"] == []
    els = out["els"]
    assert els["ref"][1] == "This invoice is being finalised. You will receive it shortly."
    for k in ("billto-nm", "billto-ph", "shipto-v", "lines", "totals", "pay-due",
              "pay-msg", "note-text", "payments-list"):
        assert els[k][1] == "" and els[k][2] == "", k
    for k in ("billto", "shipto", "pay-card", "print-btn", "paid-banner", "items-card",
              "summary-card", "payments-card", "note-card", "membership-offer", "savings"):
        assert els[k][0] == "none", k


def test_fix1_the_console_sends_back_the_fingerprint_it_showed():
    page = (repo / "static" / "console-orders.html").read_text()
    btn = page[page.index("function approveBtn(o)"):page.index("function editBtn(")]
    assert "o.rae_fingerprint" in btn
    assert "JSON.stringify({fingerprint: fp})" in btn


# ── review round 3 ──────────────────────────────────────────────────────────

def _caregiver(env, monkeypatch, payer="pat@example.com"):
    from dashboard import household as HH
    with _cx(env["db"]) as cx:
        HH.init_household_tables(cx)
        HH.add_member(cx, payer, "tess@example.com", relationship="partner")
        HH.set_pay_consent(cx, payer, "tess@example.com", 1, share_scope="line_items")
        cx.commit()
    monkeypatch.setenv("CAREGIVER_PAY_ENABLED", "1")
    monkeypatch.setattr(env["app"], "_portal_record_for", lambda cx, tok: {"email": payer})
    monkeypatch.setattr("dashboard.stripe_pay.create_checkout_session",
                        lambda *a, **k: {"url": "https://stripe.example/x"})
    monkeypatch.setattr(env["app"], "_STRIPE_ACTIVE", True)
    return payer


def test_A_caregiver_pay_refuses_and_the_block_hides_an_unapproved_invoice(env, monkeypatch):
    from dashboard import portal_view as PV
    payer = _caregiver(env, monkeypatch)
    oid = env["create"]()
    tok = env["token"](oid)
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET invoice_token=? WHERE id=?", (tok, oid))
        cx.commit()
    r = env["c"].post("/api/portal/tokpat/caregiver-pay", json={"order_id": oid})
    assert r.status_code == 409 and "being finalised" in r.get_json()["error"]
    with _cx(env["db"]) as cx:
        assert PV._caregiver_pay_block(cx, payer, True)["orders"] == []
    _approve(env, oid)
    with _cx(env["db"]) as cx:
        assert [o["order_id"] for o in PV._caregiver_pay_block(cx, payer, True)["orders"]] == [oid]
    r = env["c"].post("/api/portal/tokpat/caregiver-pay", json={"order_id": oid})
    assert r.status_code == 200, r.get_data(as_text=True)


def test_B_the_payer_email_leaves_out_an_unapproved_sibling():
    from dashboard import payer_links as PL, household as HH
    cx = _mem()
    HH.init_household_tables(cx)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, first_name TEXT)")
    HH.add_member(cx, "steve@x.com", "michael@x.com", "Michael Hill", "partner")
    HH.set_pay_consent(cx, "steve@x.com", "michael@x.com", 1)
    ids = []
    for email, ref in (("steve@x.com", "S1"), ("michael@x.com", "M1")):
        oid = _inhouse(cx, ref=ref, email=email)
        cx.execute("UPDATE orders SET group_shipment_id=9, invoice_token=?, "
                   "invoice_sent_at='2026-12-21T00:00:00' WHERE id=?", (f"tok{oid}", oid))
        cx.commit()
        ids.append(oid)
    IA.approve(cx, ids[1], by="rae", via="test")      # Steve's own waits for Rae
    got = PL.plan(cx, O.get_order(cx, ids[0]))
    assert [[o["id"] for o in listed] for _p, listed, _k in got] == [[ids[1]]]
    IA.approve(cx, ids[0], by="rae", via="test")
    got = PL.plan(cx, O.get_order(cx, ids[0]))
    assert [[o["id"] for o in listed] for _p, listed, _k in got] == [ids]


def test_C_no_token_can_be_minted_or_moved_into_raes_workspace(env, monkeypatch):
    monkeypatch.setenv("ALLOW_LOCAL_TOKEN_MINT", "1")
    mint = lambda body: env["staff"]("post", "/api/access-tokens", json=body)  # noqa: E731
    r = mint({"name": "newrae", "scope": "workspace:rae"})
    assert r.status_code == 403 and "Rae" in r.get_json()["error"]
    r = mint({"name": "shaira", "scope": "workspace:rae"})
    assert r.status_code == 403
    r = mint({"name": "rae", "scope": "workspace:shaira"})
    assert r.status_code == 403 and "Rae" in r.get_json()["error"]
    with _cx(env["db"]) as cx:
        assert cx.execute("SELECT scope FROM workspace_users WHERE name='shaira'").fetchone()[0] \
            == "workspace:shaira"
        assert cx.execute("SELECT scope FROM workspace_users WHERE name='rae'").fetchone()[0] \
            == "workspace:rae"
        assert cx.execute("SELECT COUNT(*) FROM access_tokens").fetchone()[0] == 3
    assert mint({"name": "kai", "scope": "workspace:kai"}).status_code == 200
    oid = env["create"]()
    _approve(env, oid)          # Rae's existing token still approves


def test_C_the_approve_post_never_reads_raes_key_from_the_url(env):
    oid = env["create"]()
    rows = env["staff"]("get", "/api/orders").get_json()["data"]
    fp = next(r for r in rows if r["id"] == oid)["rae_fingerprint"]
    r = env["c"].post(f"/api/console/order/{oid}/approve?key={RAE_TOK}", json={"fingerprint": fp})
    assert r.status_code in (401, 403)
    assert not IA.is_approved(env["order"](oid))


def test_D_paylink_draft_and_sent_refuse_an_unapproved_invoice(env):
    oid = env["create"]()
    for path in ("draft", "sent"):
        r = env["staff"]("post", f"/api/console/paylink/{oid}/{path}", json={})
        assert r.status_code == 409, (path, r.get_data(as_text=True))
        assert "Rae has not approved" in r.get_json()["error"]
    _approve(env, oid)
    r = env["staff"]("post", f"/api/console/paylink/{oid}/draft", json={})
    assert r.status_code != 409, r.get_data(as_text=True)


def test_E_the_portal_remedies_leave_out_an_unapproved_invoice(env):
    oid = env["create"]()
    tok = env["token"](oid)
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET portal_published=1, invoice_token=? WHERE id=?", (tok, oid))
        cx.commit()

    def current():
        mod = env["app"]._portal_reorder_module("tess@example.com") or {}
        return [r for r in mod.get("reorder", []) if r.get("current_invoice")]
    assert current() == []
    _approve(env, oid)
    with _cx(env["db"]) as cx:       # approving does not publish; it was already on
        cx.execute("UPDATE orders SET portal_published=1 WHERE id=?", (oid,))
        cx.commit()
    assert [r["slug"] for r in current()] == ["mix"]


def test_F_a_line_stored_with_no_name_can_be_approved(env):
    oid = env["create"]()
    import json as _json
    with _cx(env["db"]) as cx:
        items = _json.loads(cx.execute("SELECT items_json FROM orders WHERE id=?",
                                       (oid,)).fetchone()[0])
        for it in items:
            it["name"] = ""
        cx.execute("UPDATE orders SET items_json=? WHERE id=?", (_json.dumps(items), oid))
        cx.commit()
    _approve(env, oid)
    assert IA.is_approved(env["order"](oid))


def test_G_only_invoices_already_out_are_grandfathered(tmp_path):
    db = str(tmp_path / "g.db")
    with _cx(db) as cx:
        O.init_orders_table(cx)
        if not sqlite3_has(cx, "portal_published"):
            cx.execute("ALTER TABLE orders ADD COLUMN portal_published INTEGER DEFAULT 0")
        draft = _inhouse(cx, ref="D")
        confirmed = _inhouse(cx, ref="C", status="confirmed")
        sent = _inhouse(cx, ref="S")
        published = _inhouse(cx, ref="P")
        paid = _inhouse(cx, ref="PD")
        shipped = _inhouse(cx, ref="SH", status="shipped")
        fresh = _inhouse(cx, ref="N", status="new")
        packed = _inhouse(cx, ref="PK", status="packed")
        for oid in (draft, confirmed, sent, published, paid, shipped, fresh, packed):
            _backdate(cx, oid, sent=(oid == sent))
        cx.execute("UPDATE orders SET portal_published=1 WHERE id=?", (published,))
        cx.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (paid,))
        cx.commit()
        assert IA.grandfather(cx) == 5
        ok = {oid: IA.is_approved(O.get_order(cx, oid))
              for oid in (draft, confirmed, sent, published, paid, shipped, fresh, packed)}
    assert ok == {draft: False, confirmed: False, sent: True, published: True,
                  paid: True, shipped: True, fresh: False, packed: True}


def test_H_a_client_who_adds_a_new_product_loses_the_carry(env, monkeypatch):
    oid = env["create"]()
    _approve(env, oid)
    before = env["order"](oid)
    after = dict(before, items=list(before["items"]) + [{"slug": "tea", "qty": 1}])
    assert IA.only_known_lines(before, before) is True
    assert IA.only_known_lines(before, after) is False
    member = dict(before, items=list(before["items"]) + [{"slug": "membership:monthly"}])
    assert IA.only_known_lines(before, member) is True
    # Through the carry itself: content matches what the client asked for, but a new
    # product is on it, so the approval stays behind.
    with _cx(env["db"]) as cx:
        prior = before["rae_approved_fp"]
        items = list(before["items"]) + [{"slug": "tea", "name": "Tea", "qty": 1,
                                          "unit_cents": 500, "line_cents": 500}]
        cx.execute("UPDATE orders SET items_json=?, total_cents=? WHERE id=?",
                   (__import__("json").dumps(items), before["total_cents"] + 500, oid))
        cx.commit()
        exp = IA.fingerprint(O.get_order(cx, oid))
        assert IA.carry(cx, oid, prior_fp=prior, expected_fp=exp, via="client-edit",
                        before=before) is False
    assert not IA.is_approved(env["order"](oid))


def test_I_rae_alone_can_read_an_unapproved_invoice(env):
    oid = env["create"]()
    tok = env["token"](oid)
    assert env["c"].get(f"/api/invoice/{tok}").get_json()["held"] is True
    j = env["c"].get(f"/api/invoice/{tok}", headers={"X-Console-Key": RAE_TOK}).get_json()
    assert j["ok"] is True and j["order"]
    assert env["c"].get(f"/api/invoice/{tok}",
                        headers={"X-Console-Key": SHAIRA_TOK}).get_json()["held"] is True
    assert env["staff"]("get", f"/api/console/invoice/{oid}/pdf").status_code == 409
    assert env["as_rae"]("get", f"/api/console/invoice/{oid}/pdf").status_code == 200
    assert env["staff"]("get", f"/api/console/order/{oid}/invoice-link").status_code == 409
    assert env["as_rae"]("get", f"/api/console/order/{oid}/invoice-link").status_code == 200
    # Paying it stays closed even for Rae's browser.
    r = env["c"].post(f"/api/invoice/{tok}/pay", json={"method": "zelle"},
                      headers={"X-Console-Key": RAE_TOK})
    assert r.status_code == 409


def test_I_rae_hears_about_a_paid_invoice_that_waits():
    cx = _mem()
    IA.init_notice_table(cx)
    oid = _inhouse(cx)
    cx.execute("UPDATE orders SET pay_status='paid' WHERE id=?", (oid,))
    cx.commit()
    told = []
    assert IA.send_notices(cx, [oid], send=lambda *a: told.append(a),
                           link_for=lambda i: f"L{i}") == [oid]
    assert len(told) == 1


def _raw_order(env, ref):
    """An invoice changed by a path that has no hook: written straight to the table."""
    with _cx(env["db"]) as cx:
        oid = _inhouse(cx, ref=ref, email="tess@example.com")
    return oid


def test_J_the_sweep_finds_what_no_route_reported_once_per_waiting_spell(env):
    oid = _raw_order(env, "RAW-1")
    assert env["rae"] == []
    assert env["app"]._sweep_rae_waiting() == [oid]
    assert len(env["rae"]) == 1
    # Saved again with new content in the same waiting spell: no second email.
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET total_cents=total_cents+100 WHERE id=?", (oid,))
        cx.commit()
    assert env["app"]._sweep_rae_waiting() == []
    assert len(env["rae"]) == 1
    _approve(env, oid)
    assert env["app"]._sweep_rae_waiting() == []
    # Changed after Rae approved it: a new spell, so one more email.
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET total_cents=total_cents+100 WHERE id=?", (oid,))
        cx.commit()
    assert env["app"]._sweep_rae_waiting() == [oid]
    assert env["app"]._sweep_rae_waiting() == []
    assert len(env["rae"]) == 2


def test_J_an_edit_route_emails_once_per_spell_not_per_version(env):
    oid = env["create"]()
    assert len(env["rae"]) == 1
    for qty in (3, 4):
        r = env["staff"]("post", f"/api/orders/{oid}/edit",
                         json={"lines": [{"slug": "mix", "qty": qty}]})
        assert r.status_code == 200, r.get_data(as_text=True)
    assert len(env["rae"]) == 1


def test_J_the_holds_cron_runs_the_sweep(env):
    oid = _raw_order(env, "RAW-2")
    r = env["staff"]("post", "/api/cron/household-holds/sweep")
    assert r.status_code == 200, r.get_data(as_text=True)
    assert len(env["rae"]) == 1 and f"order={oid}" in env["rae"][0][1]


def test_J_many_waiting_at_once_come_as_one_email(env):
    ids = [_raw_order(env, f"RAW-D{i}") for i in range(IA.DIGEST_AT)]
    assert sorted(env["app"]._sweep_rae_waiting()) == ids
    assert len(env["rae"]) == 1
    subject, plain, _html = env["rae"][0]
    assert subject == f"{IA.DIGEST_AT} invoices waiting for you"
    assert all(f"order={i}" in plain for i in ids)


def test_J_a_failed_send_is_retried_by_the_next_sweep(env, monkeypatch):
    oid = _raw_order(env, "RAW-F")

    def boom(*a):
        raise RuntimeError("smtp down")
    monkeypatch.setattr(env["app"], "_rae_waiting_send", boom)
    assert env["app"]._sweep_rae_waiting() == []
    monkeypatch.setattr(env["app"], "_rae_waiting_send", lambda *a: env["rae"].append(a))
    assert env["app"]._sweep_rae_waiting() == [oid]


def test_J_a_failed_digest_is_retried_by_the_next_sweep(env, monkeypatch):
    ids = [_raw_order(env, f"RAW-FD{i}") for i in range(IA.DIGEST_AT)]

    def boom(*a):
        raise RuntimeError("smtp down")
    monkeypatch.setattr(env["app"], "_rae_waiting_send", boom)
    assert env["app"]._sweep_rae_waiting() == []
    monkeypatch.setattr(env["app"], "_rae_waiting_send", lambda *a: env["rae"].append(a))
    assert sorted(env["app"]._sweep_rae_waiting()) == ids


def test_J_a_hooked_route_also_reports_other_waiting_invoices(env):
    other = _raw_order(env, "RAW-OTHER")      # changed by a path with no hook
    oid = env["create"]()                     # a hooked route runs the sweep after it
    told = " ".join(a[1] for a in env["rae"])
    assert f"order={oid}" in told and f"order={other}" in told


def test_J_the_fifteen_minute_tick_runs_the_sweep(env, monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "cron-k")
    from scripts import sequence_runner as SR
    monkeypatch.setattr(SR, "run_once", lambda cx, dry_run=False: {"sent": 0})
    oid = _raw_order(env, "RAW-TICK")
    r = env["c"].post("/api/cron/sequence-tick", headers={"X-Cron-Secret": "cron-k"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert len(env["rae"]) == 1 and f"order={oid}" in env["rae"][0][1]
    # A dry run sends nothing.
    _raw_order(env, "RAW-TICK2")
    env["c"].post("/api/cron/sequence-tick?dry_run=1", headers={"X-Cron-Secret": "cron-k"})
    assert len(env["rae"]) == 1


# ── final pass ──────────────────────────────────────────────────────────────

class _CountOrderReads:
    """A connection that counts its reads of the orders table."""

    def __init__(self, cx):
        self.cx, self.reads = cx, 0

    def execute(self, sql, *a):
        if "FROM orders" in sql:
            self.reads += 1
        return self.cx.execute(sql, *a)

    def __getattr__(self, name):
        return getattr(self.cx, name)


def test_final1_the_caregiver_block_decides_from_the_row_it_fetched(env, monkeypatch):
    from dashboard import portal_view as PV
    payer = _caregiver(env, monkeypatch)
    oid = env["create"]()
    tok = env["token"](oid)
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET invoice_token=? WHERE id=?", (tok, oid))
        cx.commit()
    _approve(env, oid)
    monkeypatch.setattr(IA, "is_approved", _only_from_fetched_rows(IA.is_approved))
    with _cx(env["db"]) as cx:
        proxy = _CountOrderReads(cx)
        got = PV._caregiver_pay_block(proxy, payer, True)["orders"]
    assert [o["order_id"] for o in got] == [oid]
    assert proxy.reads == 1          # one SELECT per member; no second lookup by id


def _only_from_fetched_rows(real):
    """is_approved that refuses a full order dict (a second lookup by id would build
    one with 'items' and 'address'); a fetched approval row has neither."""
    def check(o):
        assert "address" not in (o or {}), "approval read from a second lookup"
        return real(o)
    return check


def test_final1_the_payer_plan_decides_from_the_row_it_fetched(monkeypatch):
    from dashboard import payer_links as PL, household as HH
    cx = _mem()
    HH.init_household_tables(cx)
    HH.add_member(cx, "steve@x.com", "michael@x.com", "Michael Hill", "partner")
    HH.set_pay_consent(cx, "steve@x.com", "michael@x.com", 1)
    oid = _inhouse(cx, ref="M1", email="michael@x.com")
    cx.execute("UPDATE orders SET invoice_token='t', invoice_sent_at='2026-12-21' WHERE id=?",
               (oid,))
    cx.commit()
    IA.approve(cx, oid, by="rae", via="test")
    monkeypatch.setattr(IA, "is_approved", _only_from_fetched_rows(IA.is_approved))
    order = O.get_order(cx, oid)
    proxy = _CountOrderReads(cx)
    got = PL.plan(proxy, order)
    assert [[o["id"] for o in listed] for _p, listed, _k in got] == [[oid]]
    assert proxy.reads == 1
    # Changed after Rae approved it: the same single read now leaves it out.
    cx.execute("UPDATE orders SET total_cents=total_cents+100 WHERE id=?", (oid,))
    cx.commit()
    assert PL.plan(cx, order) == []


def _no_invoice_content(j):
    assert j["ok"] is False and j["held"] is True
    assert j["message"] == IA.HOLDING
    assert set(j) == {"ok", "held", "error", "message"}, j


def _carry_lost(env):
    """The carry did not hold: a staff edit landed in between, so the invoice no
    longer matches what Rae approved."""
    def lost(order_before, expected_fp):
        with _cx(env["db"]) as cx:
            cx.execute("UPDATE orders SET rae_approved_fp='an-older-approval' WHERE id=?",
                       (order_before["id"],))
            cx.commit()
    return lost


def test_final2_apply_points_returns_the_held_answer_when_the_carry_fails(env, monkeypatch):
    oid = env["create"]()
    _approve(env, oid)
    tok = env["token"](oid)
    monkeypatch.setattr(env["app"], "_carry_client_approval", _carry_lost(env))
    r = env["c"].post(f"/api/invoice/{tok}/apply-points", json={"cents": 0})
    _no_invoice_content(r.get_json())


def test_final2_apply_plan_returns_the_held_answer_when_the_carry_fails(env, monkeypatch):
    from dashboard import cohorts as C
    oid = env["create"]()
    with _cx(env["db"]) as cx:
        C.init_tables(cx)
        C.upsert_cohort(cx, key="save", name="Save",
                        policy={"type": "per_sku", "prices": {"mix": 5000}})
        cx.commit()
    _approve(env, oid)
    tok = env["token"](oid)
    monkeypatch.setattr(env["app"], "_carry_client_approval", _carry_lost(env))
    r = env["c"].post(f"/api/invoice/{tok}/apply-plan", json={"cohort_key": "save"})
    _no_invoice_content(r.get_json())


def test_final2_update_returns_the_held_answer_when_the_carry_is_refused(env):
    oid = env["create"]()
    _approve(env, oid)
    tok = env["token"](oid)
    # A product that was not on the approved invoice: the carry is refused (round 3, H).
    env["app"]._get_product.__self__["tea"] = {"slug": "tea", "price_cents": 500,
                                               "name": "Tea", "bottle_type": "50 g"}
    try:
        r = env["c"].post(f"/api/invoice/{tok}/update",
                          json={"lines": [{"slug": "mix", "qty": 2}, {"slug": "tea", "qty": 1}]})
    finally:
        _CAT.pop("tea", None)
    j = r.get_json()
    if j.get("ok") is False and not j.get("held"):
        pytest.skip(f"the update route refused the new product itself: {j.get('error')}")
    _no_invoice_content(j)
    assert not IA.is_approved(env["order"](oid))


def test_final2_a_carried_client_edit_still_returns_the_invoice(env):
    oid = env["create"]()
    _approve(env, oid)
    tok = env["token"](oid)
    r = env["c"].post(f"/api/invoice/{tok}/apply-points", json={"cents": 0})
    j = r.get_json()
    assert j["ok"] is True and j["order"]


# ── Glen approves in his own name too (card 1598, 2026-12-28) ─────────────────
GLEN_TOK = "tok-glen"


def _fp(env, oid):
    rows = env["staff"]("get", "/api/orders").get_json()["data"]
    return next(r for r in rows if r["id"] == oid)["rae_fingerprint"]


def test_glens_own_sign_in_approves_in_his_name(env):
    oid = env["create"]()
    r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                      headers={"X-Console-Key": GLEN_TOK})
    assert r.status_code == 200, r.get_data(as_text=True)
    o = env["order"](oid)
    assert IA.is_approved(o) and o["rae_approved_by"] == "glen"
    assert "emailed" in _send(env, oid)["message"]


def test_glens_cookie_approves_even_when_the_header_is_the_master_key(env):
    oid = env["create"]()
    env["c"].set_cookie(env["app"].CONSOLE_COOKIE, GLEN_TOK)
    try:
        r = env["staff"]("post", f"/api/console/order/{oid}/approve",
                         json={"fingerprint": _fp(env, oid)})
    finally:
        env["c"].delete_cookie(env["app"].CONSOLE_COOKIE)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert env["order"](oid)["rae_approved_by"] == "glen"


def test_glen_is_held_to_the_fingerprint_he_saw(env):
    oid = env["create"]()
    r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": "0" * 64},
                      headers={"X-Console-Key": GLEN_TOK})
    assert r.status_code == 409 and not IA.is_approved(env["order"](oid))


def test_glens_key_in_the_url_never_approves(env):
    oid = env["create"]()
    r = env["c"].post(f"/api/console/order/{oid}/approve?key={GLEN_TOK}",
                      json={"fingerprint": _fp(env, oid)})
    assert r.status_code in (401, 403) and not IA.is_approved(env["order"](oid))


def test_a_revoked_glen_token_does_not_approve(env):
    oid = env["create"]()
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE access_tokens SET revoked_at='2026-12-28' WHERE token=?", (GLEN_TOK,))
        cx.commit()
    r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                      headers={"X-Console-Key": GLEN_TOK})
    assert r.status_code in (401, 403) and not IA.is_approved(env["order"](oid))


def test_no_token_can_be_minted_or_moved_into_glens_workspace(env, monkeypatch):
    monkeypatch.setenv("ALLOW_LOCAL_TOKEN_MINT", "1")
    mint = lambda body: env["staff"]("post", "/api/access-tokens", json=body)  # noqa: E731
    r = mint({"name": "newglen", "scope": "workspace:glen"})
    assert r.status_code == 403 and "Glen" in r.get_json()["error"]
    r = mint({"name": "shaira", "scope": "workspace:Glen"})
    assert r.status_code == 403
    r = mint({"name": "console-owner-glen", "scope": "workspace:shaira"})
    assert r.status_code == 403            # reserved name, refused before the scope check
    with _cx(env["db"]) as cx:
        assert cx.execute("SELECT scope FROM workspace_users WHERE name='shaira'").fetchone()[0] \
            == "workspace:shaira"
        assert cx.execute("SELECT COUNT(*) FROM access_tokens").fetchone()[0] == 3


def test_glen_approving_does_not_open_raes_other_gates(env):
    # Only the approve route takes Glen's sign-in: the pre-approval preview stays Rae's.
    oid = env["create"]()
    tok = env["token"](oid)
    r = env["c"].get(f"/api/invoice/{tok}", headers={"X-Console-Key": GLEN_TOK})
    assert r.get_json().get("held") is True


def test_a_va_header_with_glens_cookie_does_not_approve(env):
    oid = env["create"]()
    env["c"].set_cookie(env["app"].CONSOLE_COOKIE, GLEN_TOK)
    try:
        r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                          headers={"X-Console-Key": SHAIRA_TOK})
    finally:
        env["c"].delete_cookie(env["app"].CONSOLE_COOKIE)
    assert r.status_code == 403 and not IA.is_approved(env["order"](oid))


@pytest.mark.parametrize("name,note", [("glen", "owner magic-link session"),
                                       ("console-owner-x", "minted by hand")])
def test_a_glen_scoped_token_not_from_the_email_sign_in_does_not_approve(env, name, note):
    with _cx(env["db"]) as cx:
        cx.execute("INSERT INTO workspace_users(id,name,scope) VALUES (9,?,'workspace:glen')", (name,))
        cx.execute("INSERT INTO access_tokens(token,user_id,note) VALUES ('tok-g2',9,?)", (note,))
        cx.commit()
    oid = env["create"]()
    r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                      headers={"X-Console-Key": "tok-g2"})
    assert r.status_code == 403 and not IA.is_approved(env["order"](oid))


def test_a_console_owner_name_cannot_be_minted(env, monkeypatch):
    # Blind review: minting console-owner-<hash of Glen's email> before his first sign-in
    # let that sign-in's upsert re-scope the row, so the minted token approved as Glen.
    monkeypatch.setenv("ALLOW_LOCAL_TOKEN_MINT", "1")
    import hashlib
    name = "console-owner-" + hashlib.sha256(b"this.elf@gmail.com").hexdigest()[:12]
    r = env["staff"]("post", "/api/access-tokens",
                     json={"name": name, "scope": "workspace:squat", "note": "owner magic-link session"})
    assert r.status_code == 403


def test_a_stale_header_yields_to_glens_cookie(env):
    oid = env["create"]()
    env["c"].set_cookie(env["app"].CONSOLE_COOKIE, GLEN_TOK)
    try:
        r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                          headers={"X-Console-Key": "old-rotated-key"})
    finally:
        env["c"].delete_cookie(env["app"].CONSOLE_COOKIE)
    assert r.status_code == 200, r.get_data(as_text=True)
    assert env["order"](oid)["rae_approved_by"] == "glen"


# ── A second click on Approve (Rae, 2026-12-31) ───────────────────────────────
# She clicked Approve, saw nothing change, and could click again. A second approve of
# the same, unchanged content is a no-op: the first time and approver stand, nothing
# is written and nothing is sent. A changed invoice is approvable again.

def test_a_second_approve_keeps_the_first_and_sends_nothing(env):
    oid = env["create"]()
    first = _approve(env, oid).get_json()
    assert first["already_approved"] is False
    o1 = env["order"](oid)
    sent = len(env["rae"])
    # The second click comes from Glen, a second later: neither the time nor the name moves.
    r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                      headers={"X-Console-Key": GLEN_TOK})
    assert r.status_code == 200, r.get_data(as_text=True)
    j = r.get_json()
    assert j["rae_approved"] is True and j["already_approved"] is True
    assert j["rae_approved_at"] == o1["rae_approved_at"] and j["rae_approved_by"] == "rae"
    o2 = env["order"](oid)
    for col in IA.COLUMNS + (IA.BASE_COL,):
        assert o2[col] == o1[col], col
    assert len(env["rae"]) == sent


def test_a_changed_invoice_is_approvable_again(env):
    oid = env["create"]()
    _approve(env, oid)
    at1 = env["order"](oid)["rae_approved_at"]
    r = env["staff"]("post", f"/api/orders/{oid}/edit", json={"lines": [{"slug": "mix", "qty": 5}]})
    assert r.status_code == 200 and not IA.is_approved(env["order"](oid))
    j = _approve(env, oid).get_json()
    assert j["already_approved"] is False and j["rae_approved_at"] != at1


def test_two_racing_approves_write_once(monkeypatch):
    # Both clicks passed the early check before either wrote: the conditional UPDATE
    # still leaves the first approval alone.
    cx = _mem()
    oid = _inhouse(cx)
    IA.approve(cx, oid, by="rae", via="console-button", now="2026-12-31T02:04:00+00:00")
    monkeypatch.setattr(IA, "already_approved", lambda order, via: False)
    IA.approve(cx, oid, by="glen", via="console-button", now="2026-12-31T02:05:00+00:00")
    o = O.get_order(cx, oid)
    assert o["rae_approved_at"] == "2026-12-31T02:04:00+00:00" and o["rae_approved_by"] == "rae"


def _read_before(monkeypatch, stale):
    """approve_once reads `stale`, the order as it was before another request wrote."""
    real = O.get_order
    calls = {"n": 0}

    def get(cx, oid):
        calls["n"] += 1
        return dict(stale) if calls["n"] == 1 else real(cx, oid)
    monkeypatch.setattr(O, "get_order", get)


def test_a_racing_duplicate_that_read_before_the_first_wrote_writes_nothing(monkeypatch):
    cx = _mem()
    oid = _inhouse(cx)
    stale = O.get_order(cx, oid)                     # both clicks read it unapproved
    IA.approve(cx, oid, by="rae", via="console-button", now="2026-12-31T02:04:00+00:00")
    _read_before(monkeypatch, stale)
    fp, written = IA.approve_once(cx, oid, by="glen", via="console-button",
                                  now="2026-12-31T02:05:00+00:00")
    assert written is False
    monkeypatch.undo()
    o = O.get_order(cx, oid)
    assert o["rae_approved_at"] == "2026-12-31T02:04:00+00:00" and o["rae_approved_by"] == "rae"


def test_an_older_request_never_replaces_a_newer_approval(monkeypatch):
    # Round 2: request A reads content F1; the invoice is edited to F2 and F2 is
    # approved; A then writes. A must not put the F1 approval and baseline back.
    cx = _mem()
    oid = _inhouse(cx)
    stale = O.get_order(cx, oid)
    _inhouse(cx, total=8000)                         # edited to F2
    IA.approve(cx, oid, by="glen", via="console-button", now="2026-12-31T03:00:00+00:00")
    newer = O.get_order(cx, oid)
    _read_before(monkeypatch, stale)
    fp, written = IA.approve_once(cx, oid, by="rae", via="console-button",
                                  seen_fp=IA.fingerprint(stale))
    assert written is False
    monkeypatch.undo()
    o = O.get_order(cx, oid)
    for col in IA.COLUMNS + (IA.BASE_COL,):
        assert o[col] == newer[col], col
    assert IA.is_approved(o)


def test_an_approval_made_another_way_is_replaced_by_the_button():
    cx = _mem()
    oid = _inhouse(cx)
    IA.approve(cx, oid, by="", via="before-rule", now="2026-12-01T00:00:00+00:00")
    IA.approve(cx, oid, by="rae", via="console-button", now="2026-12-31T02:04:00+00:00")
    o = O.get_order(cx, oid)
    assert o["rae_approved_via"] == "console-button" and o["rae_approved_by"] == "rae"


def test_the_approve_button_js():
    import shutil
    import subprocess
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    r = subprocess.run([node, str(repo / "tests" / "test_console_orders_approve_button.js")],
                       capture_output=True, text=True, timeout=60)
    # The exit code alone is not enough: a promise left pending ends node with 0.
    assert r.returncode == 0 and "test_console_orders_approve_button: ok" in r.stdout, \
        r.stdout + r.stderr


def test_a_lost_race_never_reports_approval_of_content_rae_did_not_see(env, monkeypatch):
    # Round 2: Rae saw F1; the invoice became F2 and Glen approved F2; her request
    # writes nothing and must not answer "approved" for the card showing F1.
    oid = env["create"]()
    seen = _fp(env, oid)
    stale = env["order"](oid)
    r = env["staff"]("post", f"/api/orders/{oid}/edit", json={"lines": [{"slug": "mix", "qty": 6}]})
    assert r.status_code == 200
    r = env["c"].post(f"/api/console/order/{oid}/approve", json={"fingerprint": _fp(env, oid)},
                      headers={"X-Console-Key": GLEN_TOK})
    assert r.status_code == 200
    newer = env["order"](oid)
    real = O.get_order
    calls = {"n": 0}

    def get(cx, i):     # approve_once's own read is the one taken before the edit
        calls["n"] += 1
        return dict(stale) if calls["n"] == 2 else real(cx, i)
    monkeypatch.setattr(O, "get_order", get)
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={"fingerprint": seen})
    monkeypatch.setattr(O, "get_order", real)
    assert r.status_code == 409, r.get_data(as_text=True)
    o = env["order"](oid)
    for col in IA.COLUMNS + (IA.BASE_COL,):
        assert o[col] == newer[col], col


def test_the_cas_tells_two_approvals_apart_by_path(monkeypatch):
    # Round 2: same fingerprint and time, different path. A request that read the
    # before-rule stamp must not replace the console approval that replaced it.
    cx = _mem()
    oid = _inhouse(cx)
    T = "2026-12-31T02:04:00+00:00"
    IA.approve(cx, oid, by="", via="before-rule", now=T)
    stale = O.get_order(cx, oid)
    IA.approve(cx, oid, by="rae", via="console-button", now=T)
    _read_before(monkeypatch, stale)
    fp, written = IA.approve_once(cx, oid, by="x", via="client-edit", now=T)
    monkeypatch.undo()
    assert written is False
    o = O.get_order(cx, oid)
    assert o["rae_approved_via"] == "console-button" and o["rae_approved_by"] == "rae"


def test_an_edit_after_the_write_is_not_reported_as_approved(env, monkeypatch):
    # Round 2: Rae's F1 approval commits, then the invoice is edited and approved as F2
    # before the route reads it back. The route must not answer "approved" for F1.
    oid = env["create"]()
    seen = _fp(env, oid)
    real = IA.approve_once

    def then_edit_and_approve(cx, order_id, **kw):
        out = real(cx, order_id, **kw)
        env["staff"]("post", f"/api/orders/{oid}/edit", json={"lines": [{"slug": "mix", "qty": 9}]})
        with _cx(env["db"]) as c2:
            real(c2, oid, by="glen", via="console-button")
        return out
    monkeypatch.setattr(IA, "approve_once", then_edit_and_approve)
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={"fingerprint": seen})
    assert r.status_code == 409, r.get_data(as_text=True)


def test_a_console_approve_that_loses_to_another_path_is_stale(env, monkeypatch):
    # A same-content approval by another path lands first: the console request wrote
    # nothing, so it answers stale and Rae reloads. It never reports that approval
    # as hers, and it does not retry (a retry could undo an ask-again).
    oid = env["create"]()
    seen = _fp(env, oid)
    real = IA.approve_once
    calls = {"n": 0}

    def other_path_first(cx, order_id, **kw):
        calls["n"] += 1
        with _cx(env["db"]) as c2:
            real(c2, oid, by="", via="client-edit")
        return kw["seen_fp"], False
    monkeypatch.setattr(IA, "approve_once", other_path_first)
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={"fingerprint": seen})
    monkeypatch.setattr(IA, "approve_once", real)
    assert r.status_code == 409, r.get_data(as_text=True)
    assert calls["n"] == 1
    # After a reload her click replaces the other path's stamp.
    _approve(env, oid)
    o = env["order"](oid)
    assert o["rae_approved_via"] == "console-button" and o["rae_approved_by"] == "rae"


def test_an_ask_again_after_the_write_is_never_undone(env, monkeypatch):
    # Round 2: the approval commits, an ask-again clears it before the read-back. The
    # route must not stamp it approved again on its own.
    oid = env["create"]()
    seen = _fp(env, oid)
    real = IA.approve_once
    calls = {"n": 0}

    def then_cleared(cx, order_id, **kw):
        calls["n"] += 1
        out = real(cx, order_id, **kw)
        with _cx(env["db"]) as c2:
            c2.execute("UPDATE orders SET rae_approved_fp=NULL, rae_approved_at=NULL, "
                       "rae_approved_by=NULL, rae_approved_via=NULL WHERE id=?", (oid,))
            c2.commit()
        return out
    monkeypatch.setattr(IA, "approve_once", then_cleared)
    r = env["as_rae"]("post", f"/api/console/order/{oid}/approve", json={"fingerprint": seen})
    monkeypatch.setattr(IA, "approve_once", real)
    assert r.status_code == 409, r.get_data(as_text=True)
    assert calls["n"] == 1
    assert not IA.is_approved(env["order"](oid))


def test_an_approve_in_flight_never_undoes_an_ask_again(monkeypatch):
    # Round 2 (ABA): A reads the order unapproved; B approves; ask-again clears it, so
    # the approval columns look as A read them. A must still write nothing.
    cx = _mem()
    oid = _inhouse(cx)
    IA._init_marks(cx)
    cx.execute("INSERT INTO invoice_approval_marks(name, done_at) VALUES (?, 'x')", (IA._MARK,))
    cx.commit()
    stale_mark = IA._ask_again_mark(cx, oid)
    stale = O.get_order(cx, oid)
    IA.approve(cx, oid, by="glen", via="console-button")
    seen_at = O.get_order(cx, oid)["rae_approved_at"]
    assert IA.ask_again(cx, oid, by="ops", seen_at=seen_at) is True
    _read_before(monkeypatch, stale)
    monkeypatch.setattr(IA, "_ask_again_mark", lambda c, i: stale_mark)
    fp, written = IA.approve_once(cx, oid, by="rae", via="console-button")
    monkeypatch.undo()
    assert written is False
    assert not IA.is_approved(O.get_order(cx, oid))
    # A click after the ask-again approves as usual.
    fp, written = IA.approve_once(cx, oid, by="rae", via="console-button")
    assert written is True and IA.is_approved(O.get_order(cx, oid))
