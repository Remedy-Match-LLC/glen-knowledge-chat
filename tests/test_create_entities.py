# tests/test_create_entities.py
import sqlite3
import pytest
from dashboard.ingredient_catalog import (
    init_ingredients_schema, create_ingredient, create_supplier, create_source, get_ingredient,
    list_sources_for_ingredient, link_ingredient_to_fmp, search_ingredients,
)
from scripts.import_ingredients_from_fmp import import_ingredients, import_sources


def _db(tmp_path):
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        init_ingredients_schema(cx)
        cx.commit()
    return db


def test_create_ingredient(tmp_path):
    db = _db(tmp_path)
    iid = create_ingredient({"name": "HydroCurc", "form": "powder",
                             "common_names": "Curcumin, LipiSperse curcumin",
                             "par_level": "5", "par_level_unit": "kg"}, db_path=db)
    ing = get_ingredient(iid, db_path=db)
    assert ing["name"] == "HydroCurc" and ing["fmp_id"] is None and ing["par_level"] == 5.0
    import json
    assert json.loads(ing["common_names"]) == ["Curcumin", "LipiSperse curcumin"]
    with pytest.raises(ValueError):
        create_ingredient({"form": "powder"}, db_path=db)            # name required
    with pytest.raises(ValueError):
        create_ingredient({"name": "X", "fmp_id": "hack"}, db_path=db)  # not a record number


def test_create_supplier_and_source(tmp_path):
    db = _db(tmp_path)
    iid = create_ingredient({"name": "HydroCurc"}, db_path=db)
    sup = create_supplier({"company": "Pharmako Biotechnologies", "email": "enquiries@pharmako.com.au"}, db_path=db)
    sid = create_source(iid, {"supplier_id": sup, "price_per_unit": "334", "unit_size": "1",
                              "unit_type": "kg", "minimum_order": "25", "lead_time_days": "9",
                              "preferred": 1}, db_path=db)
    srcs = list_sources_for_ingredient(iid, db_path=db)
    assert len(srcs) == 1 and srcs[0]["id"] == sid
    assert srcs[0]["price_per_unit"] == 334.0 and srcs[0]["minimum_order"] == 25.0 and srcs[0]["preferred"] == 1
    with pytest.raises(ValueError):
        create_supplier({"email": "x@y.z"}, db_path=db)              # company required
    with pytest.raises(ValueError):
        create_source(99999, {"price_per_unit": "1"}, db_path=db)   # ingredient must exist


def test_created_ingredient_survives_reimport(tmp_path):
    """The core E2 invariant: an fmp_id=NULL console-created row is untouched + not duplicated by re-import."""
    db = _db(tmp_path)
    iid = create_ingredient({"name": "HydroCurc", "par_level": "5", "par_level_unit": "kg"}, db_path=db)
    with sqlite3.connect(db) as cx:
        # re-import a real FMP ingredient (different fmp_id) — must not touch the created row
        import_ingredients(cx, [{"id_pk": "f1", "name_common": "R-Lipoic Acid", "active": "Yes"}])
        cx.commit()
        rows = cx.execute("SELECT id, name, fmp_id, par_level FROM ingredients ORDER BY id").fetchall()
    assert len(rows) == 2                          # created + imported, no duplicate
    created = [r for r in rows if r[0] == iid][0]
    assert created[1] == "HydroCurc" and created[2] is None and created[3] == 5.0   # untouched


def test_create_source_preferred_normalized(tmp_path):
    """preferred is normalized to 0/1 regardless of odd truthy inputs (email collector may send these)."""
    db = _db(tmp_path)
    iid = create_ingredient({"name": "HydroCurc"}, db_path=db)
    sup = create_supplier({"company": "Pharmako"}, db_path=db)
    sid = create_source(iid, {"supplier_id": sup, "price_per_unit": "1", "preferred": 2}, db_path=db)
    srcs = list_sources_for_ingredient(iid, db_path=db)
    assert srcs[0]["preferred"] == 1          # 2 normalized to 1, and it's the preferred source


def test_create_with_fmp_id_is_updated_not_duplicated_by_an_import(tmp_path):
    db = _db(tmp_path)
    iid = create_ingredient({"name": "Organicaps 00", "fmp_id": 5620}, db_path=db)
    sid = create_source(iid, {"supplier_name": "Lonza", "price_per_unit": "977.20",
                              "unit_size": "70000", "fmp_id": " 4314 "}, db_path=db)
    with sqlite3.connect(db) as cx:
        import_ingredients(cx, [{"id_pk": "5620", "name_common": "Organicaps 00", "active": "1"}])
        import_sources(cx, [{"id_pk": "4314", "id_fk_raw": "5620", "price": "977.20"}])
        cx.commit()
        assert cx.execute("SELECT id, fmp_id FROM ingredients").fetchall() == [(iid, "5620")]
        assert cx.execute("SELECT id, fmp_id, ingredient_id FROM ingredient_sources"
                          ).fetchall() == [(sid, "4314", iid)]


def test_create_refuses_a_used_or_bad_fmp_id(tmp_path):
    db = _db(tmp_path)
    iid = create_ingredient({"name": "A", "fmp_id": "5620"}, db_path=db)
    create_source(iid, {"fmp_id": "4314"}, db_path=db)
    with pytest.raises(ValueError, match=f"already in the app, as ingredients {iid}"):
        create_ingredient({"name": "B", "fmp_id": "5620"}, db_path=db)
    with pytest.raises(ValueError, match="already in the app"):
        create_source(iid, {"fmp_id": "4314"}, db_path=db)
    for bad in ("12a", "-1", "1.5", "05620", "0", "\u0665"):
        with pytest.raises(ValueError, match="record number"):
            create_ingredient({"name": "C", "fmp_id": bad}, db_path=db)
    with sqlite3.connect(db) as cx:
        assert cx.execute("SELECT COUNT(*) FROM ingredients").fetchone()[0] == 1


def test_blank_fmp_id_is_stored_as_none(tmp_path):
    """Two blanks must not collide on the unique index."""
    db = _db(tmp_path)
    for name in ("A", "B"):
        iid = create_ingredient({"name": name, "fmp_id": " "}, db_path=db)
        assert get_ingredient(iid, db_path=db)["fmp_id"] is None


def test_a_linked_source_needs_a_linked_ingredient(tmp_path):
    db = _db(tmp_path)
    iid = create_ingredient({"name": "A"}, db_path=db)
    with pytest.raises(ValueError, match="not linked to FileMaker"):
        create_source(iid, {"fmp_id": "4314"}, db_path=db)
    create_source(iid, {"supplier_name": "S"}, db_path=db)      # an unlinked one still works
    with sqlite3.connect(db) as cx:
        assert cx.execute("SELECT COUNT(*) FROM ingredient_sources").fetchone()[0] == 1


def _import(db, ing=(), src=()):
    with sqlite3.connect(db) as cx:
        import_ingredients(cx, list(ing))
        import_sources(cx, list(src))
        cx.commit()


def test_an_import_keeps_what_the_app_entered(tmp_path):
    """The app is the primary record (Glen, card #1221). FileMaker may be blank or differ."""
    db = _db(tmp_path)
    iid = create_ingredient({"name": "Organicaps 00", "par_level": "10000", "fmp_id": "5620"}, db_path=db)
    create_source(iid, {"supplier_name": "Lonza", "price_per_unit": "977.20", "unit_size": "70000",
                        "fmp_id": "4314"}, db_path=db)
    _import(db, [{"id_pk": "5620", "name_common": "Other", "form": "Capsule", "active": "1"}],
            [{"id_pk": "4314", "id_fk_raw": "5620", "product_id": "SKU1"}])
    ing, src = get_ingredient(iid, db_path=db), list_sources_for_ingredient(iid, db_path=db)[0]
    assert (ing["name"], ing["par_level"]) == ("Organicaps 00", 10000.0)
    assert (src["supplier_name"], src["price_per_unit"], src["unit_size"]) == ("Lonza", 977.2, 70000.0)
    assert (ing["form"], ing["status"], src["sku"]) == ("Capsule", "active", "SKU1")   # blanks fill in


def test_link_an_existing_ingredient(tmp_path):
    db = _db(tmp_path)
    iid = create_ingredient({"name": "Potassium Nitrate USP/FCC"}, db_path=db)
    other = create_ingredient({"name": "Other", "fmp_id": "7"}, db_path=db)
    for bad in (None, "", "x", "7"):
        with pytest.raises(ValueError):
            link_ingredient_to_fmp(iid, bad, db_path=db)
    with pytest.raises(ValueError, match="no ingredient"):
        link_ingredient_to_fmp(999, "5618", db_path=db)
    link_ingredient_to_fmp(iid, 5618, db_path=db)
    with pytest.raises(ValueError, match="already linked to FileMaker 7"):
        link_ingredient_to_fmp(other, "8", db_path=db)
    assert get_ingredient(other, db_path=db)["fmp_id"] == "7"
    _import(db, [{"id_pk": "5618", "name_common": "Saltpeter", "active": "1"}])
    got = get_ingredient(iid, db_path=db)
    assert (got["fmp_id"], got["name"], got["status"]) == ("5618", "Potassium Nitrate USP/FCC", "active")


def test_overrides_cannot_be_sent_by_the_caller(tmp_path):
    db = _db(tmp_path)
    for extra in ({}, {"fmp_id": "5"}):
        with pytest.raises(ValueError, match="overrides is not a creatable field"):
            create_ingredient({"name": "A", "overrides": "[]", **extra}, db_path=db)


def test_search_pages_do_not_skip_repeated_names(tmp_path):
    db = _db(tmp_path)
    ids = [create_ingredient({"name": "Same"}, db_path=db) for _ in range(5)]
    got = [search_ingredients("", limit=1, offset=n, db_path=db)[0]["id"] for n in range(5)]
    assert got == ids


def test_an_import_never_moves_or_renames_the_supplier_of_a_linked_source(tmp_path):
    db = _db(tmp_path)
    a = create_ingredient({"name": "A", "fmp_id": "1"}, db_path=db)
    create_ingredient({"name": "B", "fmp_id": "2"}, db_path=db)
    with sqlite3.connect(db) as cx:
        cx.execute("INSERT INTO suppliers (fmp_id, company) VALUES ('9', 'Capsugel')")
    create_source(a, {"supplier_name": "Lonza", "fmp_id": "50"}, db_path=db)
    for raw in ("2", ""):
        _import(db, src=[{"id_pk": "50", "id_fk_raw": raw, "id_fk_supplier": "9"}])
        src = list_sources_for_ingredient(a, db_path=db)
        assert len(src) == 1 and src[0]["supplier_name"] == "Lonza" and src[0]["supplier_id"] is None


def test_every_locked_source_field_can_be_edited_and_unlocked(tmp_path):
    from dashboard import ingredient_catalog as ic
    db = _db(tmp_path)
    iid = create_ingredient({"name": "A", "fmp_id": "1"}, db_path=db)
    sid = create_source(iid, {"sku": "BAD", "shipping_quote": "5", "fmp_id": "50"}, db_path=db)
    ic.set_source_core(sid, "sku", "GOOD", db_path=db)
    ic.set_source_core(sid, "shipping_quote", "7", db_path=db)
    src = list_sources_for_ingredient(iid, db_path=db)[0]
    assert (src["sku"], src["shipping_quote"]) == ("GOOD", 7.0)
    for field in ic._SRC_CORE:
        ic.unlock_source_core(sid, field, db_path=db)
