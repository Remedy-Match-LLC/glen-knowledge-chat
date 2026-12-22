"""The repertoire reconcile preview says why each row would go (money, 2026-12-22).

A row with no purchase in 365 days is either a real sale that is older, a
FileMaker line that sold nothing, or neither. Glen decides on each kind
separately, so the preview must keep them apart."""
import json
import sqlite3
from pathlib import Path

import app as A
from dashboard import fmp_history as fh, fmp_orders, orders, purchase_history as ph, repertoire

ROOT = Path(__file__).resolve().parent.parent
MAP = json.loads((ROOT / "data" / "fmp_slug_map.json").read_text())
EMAIL = "ann@x.com"


def _two_real_products():
    out = []
    for pid, slug in (MAP.get("resolved") or {}).items():
        if pid not in set(map(str, MAP.get("exclude") or [])) and slug and slug not in [s for _, s in out]:
            out.append((pid, slug))
        if len(out) == 2:
            return out


def _db(tmp_path, monkeypatch):
    db = str(tmp_path / "t.db")
    (zpid, zslug), (opid, oslug) = _two_real_products()
    with sqlite3.connect(db) as cx:
        fmp_orders.ensure_tables(cx)
        orders.init_orders_table(cx)
        ph.init_purchase_history_table(cx)
        repertoire.init_repertoire_table(cx)
        cx.execute("INSERT INTO fmp_clients (id_pk,email) VALUES ('1','Ann@X.com')")
        cx.execute("INSERT INTO fmp_invoices (id_pk,id_fk_client,invoice_date) VALUES ('9','1','2024-01-01')")
        cx.execute("INSERT INTO fmp_invoice_items (id_pk,id_fk_invoice,id_fk_product,qty) VALUES ('91','9',?,'0')", (zpid,))
        cx.execute("INSERT INTO purchase_history VALUES (?,?,?,?,?)",
                   (EMAIL, oslug, "2023-03-04T00:00:00", "fmp", "x1"))
        cx.execute("INSERT INTO orders (id,created_at,source,external_ref,name,email,items_json,total_cents,status,pay_status) "
                   "VALUES (1,'2022-05-06T00:00:00','store','r1','Ann',?,?,1000,'paid','paid')",
                   (EMAIL, json.dumps([{"slug": "old-order-thing", "qty": 1}])))
        cx.commit()
        repertoire.add_skus(cx, EMAIL, [zslug, oslug, "old-order-thing", "never-sold"],
                            resolve=lambda s: s)
        cx.commit()
    monkeypatch.setattr(A, "LOG_DB", db)
    import dashboard
    monkeypatch.setattr(A, "CONSOLE_SECRET", "k")
    monkeypatch.setattr(dashboard, "CONSOLE_SECRET", "k")
    return db, zslug, oslug


def _preview(db):
    r = A.app.test_client().post(f"/api/console/repertoire-reconcile?email={EMAIL}",
                                 headers={"X-Console-Key": "k"})
    assert r.status_code == 200, r.data
    return r.get_json()["data"]


def test_each_row_says_why_it_would_go(tmp_path, monkeypatch):
    db, zslug, oslug = _db(tmp_path, monkeypatch)
    d = _preview(db)
    assert set(d["would_remove"]) == {zslug, oslug, "old-order-thing", "never-sold"}
    assert d["why"][zslug] == {"reason": "zero_quantity_only"}
    assert d["why"][oslug] == {"reason": "bought_over_365_days_ago", "last_bought": "2023-03-04"}
    assert d["why"]["old-order-thing"] == {"reason": "bought_over_365_days_ago", "last_bought": "2022-05-06"}
    assert d["why"]["never-sold"] == {"reason": "no_purchase_found"}
    assert d["removed"] == [] and d["applied"] is False


def test_the_preview_writes_nothing(tmp_path, monkeypatch):
    db, *_ = _db(tmp_path, monkeypatch)

    def snap():
        cx = sqlite3.connect(db)
        return {t: sorted(map(repr, cx.execute(f"SELECT * FROM {t}").fetchall()))
                for t in ("repertoire", "orders", "purchase_history", "fmp_invoice_items")}
    before = snap()
    _preview(db)
    assert snap() == before and len(before["repertoire"]) == 4


def test_a_line_that_sold_something_is_not_zero_quantity(tmp_path):
    (pid, slug), _ = _two_real_products()
    cx = sqlite3.connect(tmp_path / "z.db")
    fmp_orders.ensure_tables(cx)
    cx.execute("INSERT INTO fmp_clients (id_pk,email) VALUES ('1',?)", (EMAIL,))
    cx.execute("INSERT INTO fmp_invoices (id_pk,id_fk_client) VALUES ('9','1')")
    cx.execute("INSERT INTO fmp_invoice_items (id_pk,id_fk_invoice,id_fk_product,qty) VALUES ('91','9',?,'2')", (pid,))
    assert fh.zero_unit_slugs(cx, EMAIL, MAP, resolve=lambda s: s) == set()
    cx.execute("UPDATE fmp_invoice_items SET qty='0'")
    assert fh.zero_unit_slugs(cx, EMAIL, MAP, resolve=lambda s: s) == {slug}
    # One real sale beside the zero line means it is not zero-quantity only.
    cx.execute("INSERT INTO fmp_invoice_items (id_pk,id_fk_invoice,id_fk_product,qty) VALUES ('92','9',?,'1')", (pid,))
    assert fh.zero_unit_slugs(cx, EMAIL, MAP, resolve=lambda s: s) == set()


def test_a_purchase_inside_the_window_is_never_called_old(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    db, _, oslug = _db(tmp_path, monkeypatch)
    cx = sqlite3.connect(db)
    cx.execute("UPDATE purchase_history SET purchased_at=? WHERE slug=?",
               (datetime.now(timezone.utc).isoformat(), oslug))
    assert A._repertoire_removal_reasons(cx, EMAIL, [oslug])[oslug]["reason"] == "bought_within_365_days"


def test_a_malformed_old_order_never_breaks_the_preview(tmp_path, monkeypatch):
    db, zslug, _ = _db(tmp_path, monkeypatch)
    cx = sqlite3.connect(db)
    cx.execute("INSERT INTO orders (id,created_at,source,external_ref,name,email,items_json,total_cents,status,pay_status) "
               "VALUES (2,'2019-01-01T00:00:00','store','r2','Ann',?,'[\"legacy-string-item\"]',1000,'paid','paid')", (EMAIL,))
    cx.commit()
    d = _preview(db)
    assert zslug in d["would_remove"] and d["why"] == {"error": "reasons unavailable"}


def test_a_sale_of_a_retired_twin_counts_for_the_live_product(tmp_path, monkeypatch):
    # Its own retired/live pair, so the test does not depend on the catalog's state.
    import dashboard.products as P
    old, live = "retired-twin-slug", "live-twin-slug"
    monkeypatch.setattr(P, "superseded_slug", lambda s, products=None: live if s == old else s)
    db, *_ = _db(tmp_path, monkeypatch)
    cx = sqlite3.connect(db)
    cx.execute("INSERT INTO purchase_history VALUES (?,?,?,?,?)", (EMAIL, old, "2021-02-03", "fmp", "x2"))
    assert A._repertoire_removal_reasons(cx, EMAIL, [live])[live] == {
        "reason": "bought_over_365_days_ago", "last_bought": "2021-02-03"}


def _post(q):
    return A.app.test_client().post(f"/api/console/repertoire-reconcile?email={EMAIL}{q}",
                                    headers={"X-Console-Key": "k"})


def test_apply_must_name_the_reasons_it_removes(tmp_path, monkeypatch):
    db, *_ = _db(tmp_path, monkeypatch)
    for q in ("&apply=1", "&apply=1&only=bought_within_365_days", "&apply=1&only=nonsense"):
        assert _post(q).status_code == 400
    assert sqlite3.connect(db).execute("SELECT count(*) FROM repertoire").fetchone()[0] == 4


def test_apply_removes_only_the_named_reasons(tmp_path, monkeypatch):
    db, zslug, oslug = _db(tmp_path, monkeypatch)
    r = _post("&apply=1&only=zero_quantity_only,no_purchase_found")
    assert r.status_code == 200, r.data
    d = r.get_json()["data"]
    assert sorted(d["removed"]) == sorted([zslug, "never-sold"])
    assert set(d["after"]) == {oslug, "old-order-thing"}


def test_a_recent_sale_under_a_retired_slug_keeps_the_live_row(tmp_path, monkeypatch):
    import dashboard.products as P
    old, live = "retired-twin-slug", "live-twin-slug"
    monkeypatch.setattr(P, "superseded_slug", lambda s, products=None: live if s == old else s)
    db, *_ = _db(tmp_path, monkeypatch)
    from datetime import datetime, timezone
    cx = sqlite3.connect(db)
    cx.execute("INSERT INTO orders (id,created_at,source,external_ref,name,email,items_json,total_cents,status,pay_status) "
               "VALUES (3,?,'store','r3','Ann',?,?,1000,'paid','paid')",
               (datetime.now(timezone.utc).isoformat(), EMAIL, json.dumps([{"slug": old, "qty": 1}])))
    cx.commit()
    repertoire.add_skus(cx, EMAIL, [live], resolve=lambda s: s); cx.commit()
    assert live not in _post("").get_json()["data"]["would_remove"]


def test_a_row_stored_under_a_retired_slug_is_removed_by_its_live_name(tmp_path, monkeypatch):
    import dashboard.products as P
    monkeypatch.setattr(P, "superseded_slug", lambda s, products=None: "never-sold" if s == "old-never" else s)
    db, *_ = _db(tmp_path, monkeypatch)
    cx = sqlite3.connect(db)
    cx.execute("DELETE FROM repertoire WHERE slug='never-sold'")
    repertoire.add_skus(cx, EMAIL, ["old-never"], resolve=lambda s: s); cx.commit()
    d = _post("&apply=1&only=no_purchase_found").get_json()["data"]
    assert d["removed"] == ["never-sold"]
    assert cx.execute("SELECT count(*) FROM repertoire WHERE slug='old-never'").fetchone()[0] == 0
