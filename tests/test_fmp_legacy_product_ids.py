"""2 Dec 2026: Healing Oasis legacy lines went through the Remedy Match product map.
The two files number products differently (legacy 385 is "BA Biofield Local",
Remedy Match 385 is Sulfur Syntropy), so legacy history named the wrong product in
purchase_history and on the portal's Past invoices."""
import sqlite3

from dashboard import fmp_history as fh
from dashboard import fmp_orders as fo
from dashboard import purchase_history as ph

MAP = {"resolved": {"385": "sulfur-syntropy", "10": "neuro-magnesium"},
       "exclude": [952], "legacy_resolved": {"77": "neuro-magnesium"}}


def _cx():
    cx = sqlite3.connect(":memory:")
    fo.ensure_tables(cx)
    ph.init_purchase_history_table(cx)
    cx.execute("INSERT INTO fmp_clients (id_pk,name_first,name_last,company,email,phone_res,"
               "phone_cell,phone_business) VALUES ('c1','Jo','Cud','','jo@x.com','','','')")
    cx.executemany("INSERT INTO fmp_invoices (id_pk,id_fk_client,invoice_date,status,subtotal,"
                   "total,shipping,outstanding) VALUES (?,?,?,?,?,?,?,?)", [
        ("500", "c1", "2009-03-01", "Historical", "10", "10", "0", "0"),
        ("17000", "c1", "2026-04-01", "Closed", "40", "40", "0", "0")])
    cx.executemany("INSERT INTO fmp_invoice_items (id_pk,id_fk_invoice,id_fk_product,description,"
                   "qty,price,ext_price) VALUES (?,?,?,?,?,?,?)", [
        ("healing-oasis:500:1", "500", "385", "BA Biofield Local", "1", "10", "10"),
        ("healing-oasis:500:2", "500", "77", "Neuro Magnesium", "1", "30", "30"),
        ("healing-oasis:500:3", "500", "952", "Legacy 952", "1", "5", "5"),
        ("it9", "17000", "385", "Sulfur Syntropy", "1", "40", "40")])
    cx.commit()
    return cx


def test_a_legacy_line_never_uses_the_remedy_match_map():
    assert fh.slug_for_line(MAP, "healing-oasis:500:1", "385") == ""
    assert fh.slug_for_line(MAP, "it9", "385") == "sulfur-syntropy"


def test_a_reviewed_legacy_id_resolves_through_its_own_map():
    assert fh.slug_for_line(MAP, "healing-oasis:500:2", "77") == "neuro-magnesium"
    assert fh.slug_for_line(MAP, "it1", "77") == ""


def test_the_remedy_match_exclude_list_does_not_apply_to_legacy_ids():
    m = dict(MAP, legacy_resolved={"952": "neuro-magnesium"})
    assert fh.slug_for_line(m, "healing-oasis:500:3", "952") == "neuro-magnesium"
    assert fh.slug_for_line(m, "it2", "952") == ""


def test_a_map_without_a_legacy_section_maps_no_legacy_line():
    m = {"resolved": MAP["resolved"]}
    assert fh.slug_for_line(m, "healing-oasis:500:1", "385") == ""


def test_rebuild_files_legacy_lines_only_by_the_legacy_map():
    cx = _cx()
    r = fh.rebuild_from_fmp(cx, MAP)
    rows = sorted(cx.execute("SELECT slug, purchased_at, source_ref FROM purchase_history").fetchall())
    assert rows == [("neuro-magnesium", "2009-03-01", "healing-oasis:500:2"),
                    ("sulfur-syntropy", "2026-04-01", "it9")]
    assert r["skipped_unmapped"] == 2 and r["skipped_excluded"] == 0


def test_client_history_carries_each_line_id():
    cx = _cx()
    hist = fo.client_order_history(cx, email="jo@x.com")
    ids = {i["line_id"] for c in hist for o in c["orders"] for i in o["items"]}
    assert "healing-oasis:500:1" in ids and "it9" in ids


def test_portal_past_invoices_do_not_link_a_legacy_line_to_the_wrong_product(monkeypatch):
    import json
    import app as appmod
    from dashboard import orders
    cx = _cx()
    orders.init_orders_table(cx)            # no app orders: only FileMaker history
    monkeypatch.setattr(json, "load", lambda f, *a, **k: MAP)
    out = appmod._past_invoices_for(cx, "jo@x.com")
    legacy = [i for r in out if r.get("legacy_id") == "500" for i in r["items"]]
    by_desc = {i["description"]: i for i in legacy}
    assert by_desc["BA Biofield Local"]["slug"] == ""
    assert by_desc["BA Biofield Local"]["is_product"] is False
    current = [i for r in out if r.get("legacy_id") == "17000" for i in r["items"]]
    assert current[0]["slug"] == "sulfur-syntropy"
