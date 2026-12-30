"""Card #1766 (Glen): a formula on file is not a bottle on the shelf.

The child and nursing allow-list clears a product only when its recipe AND its newest
production run are both clean, and both name the same ingredients. Twenty-two products had
Bioavailability Blend (1 mg vinpocetine) taken out of the recipe while the bottles on sale
still hold it. B17 Max is the example: its last run used 34.5 mg of the blend.

SQLite fixtures, read through the module's real allowed_for, recipes and read_* path."""
import json
import sqlite3

import pytest

from dashboard import child_nursing_allowlist as al

CLEAN = ("Amygdalin", "Pangamic Acid")


@pytest.fixture()
def gate(tmp_path, monkeypatch):
    """A database, a products.json and an allow-list clearing CLEAN for the child."""
    cx = sqlite3.connect(":memory:", check_same_thread=False)
    cx.executescript("""
        CREATE TABLE ingredients (id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE formulations (id INTEGER PRIMARY KEY, fmp_id TEXT, name TEXT, product_slug TEXT);
        CREATE TABLE formulation_items (id INTEGER PRIMARY KEY, formulation_id INTEGER,
                                        ingredient_id INTEGER, ingredient_name TEXT);
        CREATE TABLE production_runs (id INTEGER PRIMARY KEY, fmp_id TEXT, formulation_id INTEGER,
                                      run_date TEXT);
        CREATE TABLE production_run_items (id INTEGER PRIMARY KEY, production_run_id INTEGER,
                                           item_type TEXT, ingredient_id INTEGER, material_id INTEGER,
                                           item_label TEXT);
        INSERT INTO ingredients VALUES (1, 'Amygdalin'), (2, 'Pangamic Acid'), (3, 'Bioavailability Blend');
        INSERT INTO formulations VALUES (10, '890', 'B17 Max', NULL);
    """)
    products = {"b17-max": {"name": "B17 Max", "fmp_id": "890"}}
    pfile = tmp_path / "products.json"
    allow = tmp_path / "allow.json"
    allow.write_text(json.dumps({"ingredients": [
        {"ingredient": n, "audience": a, "decision": "confirmed"} for n in CLEAN for a in ("child", "nursing")]}))
    monkeypatch.setattr(al, "_PRODUCTS_FILE", pfile)
    monkeypatch.setattr(al, "_FILE", allow)
    monkeypatch.setitem(al._CACHE, "cleared", None)
    monkeypatch.setitem(al._CACHE, "recipes", None)

    class G:
        db = cx

        def recipe(self, *names, form=10):
            for n in names:
                cx.execute("INSERT INTO formulation_items (formulation_id, ingredient_name) VALUES (?, ?)", (form, n))

        def run(self, run_id, day, *items, form=10):
            """items: an ingredient name, or (item_type, name)."""
            cx.execute("INSERT INTO production_runs (id, formulation_id, run_date) VALUES (?, ?, ?)", (run_id, form, day))
            for it in items:
                kind, name = it if isinstance(it, tuple) else ("ingredient", it)
                ing = cx.execute("SELECT id FROM ingredients WHERE name=?", (name,)).fetchone()
                # A material line is what the importer writes: material_id set, no ingredient_id.
                mat = 1 if kind == "material" else None
                ing_id = None if mat else (ing[0] if ing else None)
                cx.execute("INSERT INTO production_run_items (production_run_id, item_type, ingredient_id, material_id, "
                           "item_label) VALUES (?, ?, ?, ?, ?)", (run_id, kind, ing_id, mat, name if mat or not ing else None))

        def allowed(self, audiences=("child",), prods=None):
            pfile.write_text(json.dumps({"products": prods if prods is not None else products}))
            al._CACHE["recipes"] = None
            return al.allowed_for(list(audiences), connect=lambda: cx)
    return G()


def test_clean_recipe_and_clean_agreeing_run_is_cleared(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == {"b17-max"}
    assert gate.allowed(("child", "nursing")) == {"b17-max"}


def test_b17_max_clean_recipe_but_the_newest_run_holds_the_blend(gate):
    """The bottle on sale was built with 34.5 mg Bioavailability Blend."""
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN, "Bioavailability Blend")
    assert gate.allowed() == set()


def test_no_run_is_not_cleared(gate):
    gate.recipe(*CLEAN)
    assert gate.allowed() == set()


def test_a_run_but_no_recipe_is_not_cleared(gate):
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == set()


def test_disagreeing_sets_are_not_cleared_though_every_name_is_cleared(gate):
    gate.recipe("Amygdalin")
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == set()


def test_a_recipe_line_the_run_lacks_is_not_cleared_either(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", "Amygdalin")
    assert gate.allowed() == set()


def test_an_older_run_with_the_blend_does_not_block_a_clean_newest_run(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2025-01-15", *CLEAN, "Bioavailability Blend")
    gate.run(2, "2026-06-01", *CLEAN)
    assert gate.allowed() == {"b17-max"}


def test_the_newest_date_beats_a_higher_id_and_a_differing_same_day_tie_is_uncleared(gate):
    """A clean run with a higher id but an older date is not the newest. Two runs on the
    newest date with different ingredients leave the product uncleared."""
    gate.recipe(*CLEAN)
    gate.run(9, "2025-01-15", *CLEAN)
    gate.run(2, "2026-06-01", *CLEAN, "Bioavailability Blend")
    assert gate.allowed() == set()
    gate.run(3, "2026-06-01", *CLEAN)
    # Round 2: same day, different ingredients. The higher id is not trusted.
    assert gate.allowed() == set()


def test_a_run_with_no_date_leaves_the_newest_unknown(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.run(2, None, *CLEAN, "Bioavailability Blend")
    assert gate.allowed() == set()


def test_a_product_with_no_fmp_id_is_not_cleared(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed(prods={"b17-max": {"name": "B17 Max"}}) == set()
    assert gate.allowed(prods={"b17-max": {"name": "B17 Max", "fmp_id": "999"}}) == set()


def test_formulations_product_slug_alone_does_not_map_a_product(gate):
    gate.db.execute("UPDATE formulations SET fmp_id=NULL, product_slug='b17-max'")
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == set()


def test_twins_sharing_an_fmp_id_are_both_read(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    twins = {"b17-max": {"fmp_id": "890"}, "b17-max-twin": {"fmp_id": " 890 "}}
    assert gate.allowed(prods=twins) == {"b17-max", "b17-max-twin"}


def test_a_database_error_clears_nothing(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)

    def broken():
        raise RuntimeError("db down")
    al._CACHE["recipes"] = None
    gate.allowed()                                              # writes products.json
    al._CACHE["recipes"] = None
    assert al.allowed_for(["child"], connect=broken) == set()
    gate.db.execute("DROP TABLE production_run_items")
    assert gate.allowed() == set()


def test_an_unreadable_products_file_clears_nothing(gate, monkeypatch, tmp_path):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    monkeypatch.setattr(al, "_PRODUCTS_FILE", bad)
    al._CACHE["recipes"] = None
    assert al.allowed_for(["child"], connect=lambda: gate.db) == set()


def test_a_material_item_such_as_a_capsule_does_not_block(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN, ("material", "Plantcaps"))
    assert gate.allowed() == {"b17-max"}


@pytest.mark.parametrize("kind", [None, "", "raw", "Ingredient"])
def test_a_blank_or_unknown_item_type_counts_as_an_ingredient(gate, kind):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN, (kind, "Plantcaps"))
    assert gate.allowed() == set()


def test_a_run_item_with_no_name_clears_nothing(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.db.execute("INSERT INTO production_run_items (production_run_id, item_type) VALUES (1, 'ingredient')")
    assert gate.allowed() == set()


def test_a_bare_recipe_list_in_the_cache_clears_nothing():
    names = {"child": {"amygdalin"}}
    assert al.allowed_products(["child"], {"b17-max": ["Amygdalin"]}, names) == set()
    assert al.allowed_products(["child"], {"b17-max": {"recipe": ["Amygdalin"], "run": ["amygdalin"]}},
                               names) == {"b17-max"}


def test_an_empty_newest_run_is_not_skipped_for_an_older_clean_one(gate):
    """Immune Modulation: newest run 198 (2026-10-12, 40 bottles) has no item lines."""
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.run(198, "2026-10-12")
    assert gate.allowed() == set()


def test_a_newest_run_with_only_materials_is_not_cleared(gate):
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.run(2, "2026-10-12", ("material", "Plantcaps"))
    assert gate.allowed() == set()


def test_an_empty_recipe_and_an_empty_run_clear_nothing():
    """Two empty sides agree and hold nothing uncleared: still not a clearance."""
    names = {"child": {"amygdalin"}}
    assert al.allowed_products(["child"], {"b17-max": {"recipe": [], "run": []}}, names) == set()


def test_a_recipe_with_the_blend_is_not_cleared_by_a_clean_run(gate):
    gate.recipe(*CLEAN, "Bioavailability Blend")
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == set()
