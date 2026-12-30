"""Glen, 2026-12-30: "If the run leaves it blank, it is not in the production. OcuFlow
Bedtime no longer includes bilberry and grape OPCs. Macular Wellness Lutein and Macular
Wellness Zeaxanthin no longer include Salvianolic Acid B."

Six rows came out of data/products.json, all of them blank-amount lines. They are listed
in data/ingredient-exclusions.json so neither rebuild puts them back. Every other product
keeps what it had, including the same ingredients on OcuFlow Bedtime, OcuFlow Daytime and
the other Macular Wellness formulas."""
import copy
import json
import os
import sqlite3

import pytest

from dashboard.ingredient_exclusions import apply_exclusions, load_exclusions

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

REMOVED = {
    "ocuflow-bedtime": ["Bilberry 25% Anthocyanin Organic Extract",
                        "Grape Seed PCO Procyanidolic oligomers Vitis vinifera"],
    "macular-wellness-lutein": ["Salvianolic Acid B 20%", "Salvianolic Acid B"],
    "macular-wellness-zeaxanthin": ["Salvianolic Acid B 20%", "Salvianolic Acid B"],
}

# The same ingredients on the products Glen did not name: (name, dose) as they stand.
KEPT = {
    "ocuflow-bedtime": [("Salvianolic Acid B 20%", "12 mg")],
    "ocuflow-daytime": [("Bilberry 25% Anthocyanin Organic Extract", "30 mg"),
                        ("Salvianolic Acid B 20%", "12 mg")],
    "macular-wellness-safranal": [("Salvianolic Acid B", "")],
    "macular-wellness-mesozeaxanthin": [("Salvianolic Acid B", ""),
                                        ("Salvianolic Acid B 20%", "100 mg")],
    "macular-wellness-lycopene": [("Salvianolic Acid B 20%", "50 mg")],
    "macular-wellness-crocin": [("Salvianolic Acid B", "")],
}


def _catalog():
    with open(os.path.join(DATA, "products.json"), encoding="utf-8") as f:
        return json.load(f)


def _names(p):
    return [i.get("name") for i in p.get("ingredients") or []]


@pytest.mark.parametrize("slug", sorted(REMOVED))
def test_ruled_out_rows_are_gone(slug):
    p = _catalog()["products"][slug]
    for name in REMOVED[slug]:
        assert name not in _names(p), f"{slug} still lists {name!r}"
    if slug != "ocuflow-bedtime":
        assert not [n for n in _names(p) if "salvianolic" in n.lower()]


@pytest.mark.parametrize("slug", sorted(KEPT))
def test_same_ingredients_kept_elsewhere(slug):
    rows = [(i.get("name"), i.get("dose")) for i in _catalog()["products"][slug]["ingredients"]]
    for row in KEPT[slug]:
        assert row in rows, f"{slug} lost {row!r}"


def test_exclusion_file_names_exactly_the_ruled_rows():
    assert load_exclusions(os.path.join(DATA, "ingredient-exclusions.json")) == REMOVED


def test_exclusions_touch_no_other_product():
    """Applied to the whole catalogue with the ruled rows put back, the exclusions change
    only those three lists. Every other product stays byte-identical."""
    doc = _catalog()
    before = copy.deepcopy(doc["products"])
    for slug, names in REMOVED.items():
        doc["products"][slug]["ingredients"] += [{"name": n, "dose": ""} for n in names]
    removed, not_found = apply_exclusions(doc["products"], load_exclusions())
    assert sorted(removed) == sorted((s, n) for s, ns in REMOVED.items() for n in ns)
    assert not_found == []
    for slug, p in doc["products"].items():
        assert json.dumps(p, ensure_ascii=False) == json.dumps(before[slug], ensure_ascii=False), slug


# ── The rebuilds ─────────────────────────────────────────────────────────────

def _fake_formulations_db(path, products, slugs):
    """A formulations database holding each product's current panel, with the ruled
    rows put back at a blank amount, the way the FileMaker recipe still carries them."""
    cx = sqlite3.connect(path)
    cx.executescript("""
        CREATE TABLE ingredients(id INTEGER PRIMARY KEY, name TEXT);
        CREATE TABLE ingredient_sources(id INTEGER PRIMARY KEY, ingredient_id INT,
                                        price_per_unit REAL, preferred INT);
        CREATE TABLE formulations(id INTEGER PRIMARY KEY AUTOINCREMENT, fmp_id TEXT,
                                  name TEXT NOT NULL, status TEXT, product_slug TEXT,
                                  extras TEXT, notes TEXT);
        CREATE TABLE formulation_items(id INTEGER PRIMARY KEY AUTOINCREMENT, fmp_id TEXT,
                                       formulation_id INT, ingredient_id INT,
                                       ingredient_name TEXT, dose REAL, dose_unit TEXT,
                                       raw_text TEXT, extras TEXT, notes TEXT, overrides TEXT);
    """)
    for slug in slugs:
        p = products[slug]
        fid = cx.execute("INSERT INTO formulations(fmp_id, name) VALUES (?, ?)",
                         (p["fmp_id"], p["name"])).lastrowid
        rows = [(i["name"], i["dose"]) for i in p["ingredients"]]
        rows += [(n, "") for n in REMOVED.get(slug, [])]
        for name, dose in rows:
            iid = cx.execute("INSERT INTO ingredients(name) VALUES (?)", (name,)).lastrowid
            amount, unit = (dose.split(" ", 1) if dose else (None, None))
            cx.execute("INSERT INTO formulation_items(formulation_id, ingredient_id, dose, "
                       "dose_unit) VALUES (?, ?, ?, ?)",
                       (fid, iid, float(amount) if amount else None, unit))
    cx.commit()
    cx.close()


def test_db_rebuild_keeps_the_rows_out(tmp_path, monkeypatch, capsys):
    from scripts import generate_panels_from_db as gen
    doc = _catalog()
    slugs = [s for s in REMOVED] + ["macular-wellness-mesozeaxanthin", "macular-wellness-crocin"]
    for name in ("products-manual-corrections.json", "ingredient-exclusions.json"):
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            (tmp_path / name).write_text(f.read(), encoding="utf-8")
    (tmp_path / "products.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    _fake_formulations_db(str(tmp_path / "chat_log.db"), doc["products"], slugs)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    src = {s: doc["products"][s]["ingredients_source"] for s in slugs}
    assert set(src.values()) == {"db-formulations-2026-06-25"}

    for _ in range(2):
        assert gen.main(["--write", "--source-date", "2026-06-25"]) == 0
        out = json.loads((tmp_path / "products.json").read_text(encoding="utf-8"))
        for slug, p in doc["products"].items():
            assert out["products"][slug] == p, slug
    assert "EXCLUDED ocuflow-bedtime: 'Bilberry 25% Anthocyanin Organic Extract'" in capsys.readouterr().out


def test_enrichment_rebuild_keeps_the_rows_out(tmp_path, monkeypatch):
    """The clean enrichment file spells OcuFlow Bedtime's bilberry "Anthocyanin", the same
    as its black currant, so these products keep their current lists."""
    from scripts import apply_enrichment as ae
    doc = _catalog()
    clean = {"ocuflow-bedtime": {"ingredients": [{"name": "Anthocyanin", "dose": ""},
                                                 {"name": "Procyanidolic Oligomers", "dose": ""}],
                                 "ingredients_source": "fmp_new"},
             "macular-wellness-lutein": {"ingredients": [{"name": "Salvianolic Acid B (20%)",
                                                          "dose": ""}],
                                         "ingredients_source": "fmp_new"}}
    (tmp_path / "clean.json").write_text(json.dumps(clean), encoding="utf-8")
    (tmp_path / "products.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "corr.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ae, "CLEAN", str(tmp_path / "clean.json"))
    monkeypatch.setattr(ae, "PRODUCTS", str(tmp_path / "products.json"))
    monkeypatch.setattr(ae, "CORRECTIONS", str(tmp_path / "corr.json"))
    for _ in range(2):
        ae.main()
        out = json.loads((tmp_path / "products.json").read_text(encoding="utf-8"))["products"]
        for slug in REMOVED:
            assert out[slug] == doc["products"][slug], slug
