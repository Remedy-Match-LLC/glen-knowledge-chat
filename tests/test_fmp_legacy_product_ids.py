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


def test_the_lookup_matches_the_portal_s_old_resolved_only_behaviour():
    m = dict(MAP, resolved={"952": "x"}, exclude=[952])
    assert fh.slug_for_line(m, "it2", "952") == "x"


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


def test_a_malformed_map_maps_nothing_and_does_not_raise():
    assert fh.slug_for_line(["not", "a", "map"], "it9", "385") == ""
    assert fh.slug_for_line(None, "healing-oasis:500:1", "385") == ""


def test_the_helper_does_not_trim_ids_the_rebuild_never_trimmed():
    assert fh.slug_for_line(MAP, "it9", " 385 ") == ""


def test_the_shipped_map_excludes_no_id_it_also_resolves():
    """The rebuild skips `exclude` ids; the portal never did. They agree only while no
    id is both excluded and resolved (round 2, 2 Dec)."""
    import json
    from pathlib import Path
    m = json.loads((Path(__file__).resolve().parent.parent / "data" / "fmp_slug_map.json").read_text())
    assert not ({str(x) for x in m["exclude"]} & set(m["resolved"]))
    assert m["legacy_resolved"] == {} or all(isinstance(v, str) and v for v in m["legacy_resolved"].values())


def _builder_inputs(tmp_path):
    import json
    db = tmp_path / "chat.db"
    cx = _cx()
    disk = sqlite3.connect(db)
    cx.backup(disk)
    disk.close()
    products = tmp_path / "products.json"
    products.write_text(json.dumps({"products": {
        "sulfur-syntropy": {"name": "Sulfur Syntropy", "fmp_id": "385"}}}))
    return str(db), str(products), str(tmp_path / "no-aliases.json")


def test_the_map_builder_ignores_legacy_lines(tmp_path):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "bfsm", Path(__file__).resolve().parent.parent / "scripts" / "build_fmp_slug_map.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    db, products, aliases = _builder_inputs(tmp_path)
    doc = b.build_map(db, products, aliases)
    seen = set(doc["resolved"]) | set(doc["review"]) | {str(x) for x in doc["exclude"]}
    assert "77" not in seen                            # a legacy-only product id
    assert doc["resolved"].get("385") == "sulfur-syntropy"


def test_rerunning_the_map_builder_keeps_reviewed_legacy_matches(tmp_path):
    import importlib.util
    import json
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "bfsm2", Path(__file__).resolve().parent.parent / "scripts" / "build_fmp_slug_map.py")
    b = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(b)
    db, products, aliases = _builder_inputs(tmp_path)
    out = tmp_path / "map.json"
    out.write_text(json.dumps({"resolved": {}, "legacy_resolved": {"77": "neuro-magnesium"}}))
    assert b.main(["--db", db, "--products", products, "--aliases", aliases, "--out", str(out)]) == 0
    assert json.loads(out.read_text())["legacy_resolved"] == {"77": "neuro-magnesium"}
