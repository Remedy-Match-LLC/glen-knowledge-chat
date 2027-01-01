"""Glen, 2026-12-30: "If the run leaves it blank, it is not in the production. OcuFlow
Bedtime no longer includes bilberry and grape OPCs. Macular Wellness Lutein and Macular
Wellness Zeaxanthin no longer include Salvianolic Acid B."

Card 1833 (approved by Glen, 2026-12-30) adds three: hesperidin methyl chalcone (HMC) out
of OcuFlow Bedtime, both Salvianolic Acid B rows out of Macular Wellness Mesozeaxanthin,
and Salvianolic Acid B at 20 mg on Macular Wellness Safranal and Crocin, the amount their
October 2025 label and run carry. The card's own tests are in tests/test_card_1833_blank_rows.py.

Six rows came out of data/products.json, all of them blank-amount lines. They are listed
in data/ingredient-exclusions.json so neither rebuild puts them back. Every other product
keeps what it had, including the same ingredients on OcuFlow Bedtime, OcuFlow Daytime and
the other Macular Wellness formulas."""
import copy
import json
import os
import sqlite3

import pytest

from dashboard.ingredient_exclusions import apply_exclusions, load_doses, load_exclusions

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

HMC = ("Hesperidin Methyl Chalcone HMC 5, 7, 3'-trihydroxy-4'-methoxyflavanone "
       "hesperitin-7-O-rutinoside Hesperitin glycoside glucosyl hesperidin Vitamin P "
       "hesperitin G-hesperidin Diosmin")
REMOVED = {
    "ocuflow-bedtime": ["Bilberry 25% Anthocyanin Organic Extract",
                        "Grape Seed PCO Procyanidolic oligomers Vitis vinifera", HMC],
    "macular-wellness-lutein": ["Salvianolic Acid B 20%", "Salvianolic Acid B"],
    "macular-wellness-zeaxanthin": ["Salvianolic Acid B 20%", "Salvianolic Acid B"],
    "macular-wellness-mesozeaxanthin": ["Salvianolic Acid B", "Salvianolic Acid B 20%"],
}
# Card 1879 (Glen, 2027-01-01), Meso-Zeaxanthin only: its doses were brought to the
# 7 December record, which drops these two rows. They are listed beside the salvianolic rows
# so no rebuild restores them. Carve-out for this one slug; tests/test_card_1879_mesozeaxanthin.py
# checks the rest of that card.
CARD_1879_REMOVED = {"macular-wellness-mesozeaxanthin": [
    "Tetrahydrocurcumin, water soluble Curcuminoid", "Pterostilbene; Trans Pterostilbene"]}
IN_FILE = {s: n + CARD_1879_REMOVED.get(s, []) for s, n in REMOVED.items()}

# Card 1833: the amount the label and run carry, where the recipe leaves the row blank.
DOSES = {
    "macular-wellness-safranal": {"Salvianolic Acid B": "20 mg"},
    "macular-wellness-crocin": {"Salvianolic Acid B": "20 mg"},
}

# The same ingredients on the products Glen did not name: (name, dose) as they stand.
KEPT = {
    "ocuflow-bedtime": [("Salvianolic Acid B 20%", "12 mg")],
    "ocuflow-daytime": [("Bilberry 25% Anthocyanin Organic Extract", "30 mg"),
                        ("Salvianolic Acid B 20%", "12 mg")],
    "macular-wellness-safranal": [("Salvianolic Acid B", "20 mg")],
    "macular-wellness-lycopene": [("Salvianolic Acid B 20%", "50 mg")],
    "macular-wellness-crocin": [("Salvianolic Acid B", "20 mg")],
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
    assert load_exclusions(os.path.join(DATA, "ingredient-exclusions.json")) == IN_FILE
    assert load_doses(os.path.join(DATA, "ingredient-exclusions.json")) == DOSES


def test_exclusions_touch_no_other_product():
    """Applied to the whole catalogue with the ruled rows put back, the exclusions change
    only those three lists. Every other product stays byte-identical."""
    doc = _catalog()
    before = copy.deepcopy(doc["products"])
    for slug, names in IN_FILE.items():
        doc["products"][slug]["ingredients"] += [{"name": n, "dose": ""} for n in names]
    removed, not_found = apply_exclusions(doc["products"], load_exclusions())
    assert sorted(removed) == sorted((s, n) for s, ns in IN_FILE.items() for n in ns)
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
        rows = [(i["name"], "" if i["name"] in DOSES.get(slug, {}) else i["dose"])
                for i in p["ingredients"]]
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
    slugs = [s for s in REMOVED] + sorted(DOSES)
    for name in ("products-manual-corrections.json", "ingredient-exclusions.json"):
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            (tmp_path / name).write_text(f.read(), encoding="utf-8")
    (tmp_path / "products.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    _fake_formulations_db(str(tmp_path / "chat_log.db"), doc["products"], slugs)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    src = {s: doc["products"][s]["ingredients_source"] for s in slugs}
    # Card 1879 carve-out: Meso-Zeaxanthin's list is now pinned in
    # products-manual-corrections.json from the 7 December record, so this rebuild skips it.
    meso = "macular-wellness-mesozeaxanthin"
    assert src.pop(meso) == "fmp-435-record-2026-12-07"
    assert set(src.values()) == {"db-formulations-2026-06-25"}

    for _ in range(2):
        assert gen.main(["--write", "--source-date", "2026-06-25"]) == 0
        out = json.loads((tmp_path / "products.json").read_text(encoding="utf-8"))
        for slug, p in doc["products"].items():
            assert out["products"][slug] == p, slug
    out = capsys.readouterr().out
    assert "EXCLUDED ocuflow-bedtime: 'Bilberry 25% Anthocyanin Organic Extract'" in out
    assert "DOSE ROW NOT FOUND" not in out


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
    # The clean file's own lists for these three, as it holds them (Salvianolic Acid B at 50 mg).
    real = json.load(open(os.path.join(DATA, "products-enrich-clean.json"), encoding="utf-8"))
    for slug in ["macular-wellness-mesozeaxanthin"] + sorted(DOSES):
        clean[slug] = real[slug]
    (tmp_path / "clean.json").write_text(json.dumps(clean), encoding="utf-8")
    (tmp_path / "products.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "corr.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ae, "CLEAN", str(tmp_path / "clean.json"))
    monkeypatch.setattr(ae, "PRODUCTS", str(tmp_path / "products.json"))
    monkeypatch.setattr(ae, "CORRECTIONS", str(tmp_path / "corr.json"))
    for _ in range(2):
        ae.main()
        out = json.loads((tmp_path / "products.json").read_text(encoding="utf-8"))["products"]
        for slug in list(REMOVED) + sorted(DOSES):
            assert out[slug] == doc["products"][slug], slug


# ── Review round 2 (card 1833) ───────────────────────────────────────────────

def test_enrichment_applies_the_file_after_corrections(tmp_path, monkeypatch):
    """A correction that puts a ruled-out row back, or pins a list with the blank amount,
    still ends with the row out and the 20 mg set: the file is applied after corrections."""
    from scripts import apply_enrichment as ae
    doc = _catalog()
    P = doc["products"]
    corr = {
        "ocuflow-bedtime": {"ingredients": P["ocuflow-bedtime"]["ingredients"]
                            + [{"name": HMC, "dose": ""}]},
        "macular-wellness-mesozeaxanthin": {"ingredients": P["macular-wellness-mesozeaxanthin"]["ingredients"]
                                            + [{"name": "Salvianolic Acid B 20%", "dose": "100 mg"}]},
        "macular-wellness-safranal": {"ingredients": [dict(i, dose="") if i["name"] == "Salvianolic Acid B"
                                                      else i for i in P["macular-wellness-safranal"]["ingredients"]]},
    }
    (tmp_path / "clean.json").write_text("{}", encoding="utf-8")
    (tmp_path / "products.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "corr.json").write_text(json.dumps(corr, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ae, "CLEAN", str(tmp_path / "clean.json"))
    monkeypatch.setattr(ae, "PRODUCTS", str(tmp_path / "products.json"))
    monkeypatch.setattr(ae, "CORRECTIONS", str(tmp_path / "corr.json"))
    for _ in range(2):
        ae.main()
        out = json.loads((tmp_path / "products.json").read_text(encoding="utf-8"))["products"]
        for slug in corr:
            assert out[slug]["ingredients"] == P[slug]["ingredients"], slug


def test_enrichment_writes_nothing_when_a_dose_row_is_missing(tmp_path, monkeypatch):
    from scripts import apply_enrichment as ae
    doc = _catalog()
    doc["products"]["macular-wellness-crocin"]["ingredients"] = [
        i for i in doc["products"]["macular-wellness-crocin"]["ingredients"]
        if i["name"] != "Salvianolic Acid B"]
    raw = json.dumps(doc, ensure_ascii=False)
    (tmp_path / "clean.json").write_text("{}", encoding="utf-8")
    (tmp_path / "products.json").write_text(raw, encoding="utf-8")
    (tmp_path / "corr.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(ae, "CLEAN", str(tmp_path / "clean.json"))
    monkeypatch.setattr(ae, "PRODUCTS", str(tmp_path / "products.json"))
    monkeypatch.setattr(ae, "CORRECTIONS", str(tmp_path / "corr.json"))
    with pytest.raises(SystemExit):
        ae.main()
    assert (tmp_path / "products.json").read_text(encoding="utf-8") == raw


def _db_rebuild_setup(tmp_path, monkeypatch, edit):
    doc = _catalog()
    slugs = [s for s in REMOVED] + sorted(DOSED_SLUGS)
    for name in ("products-manual-corrections.json", "ingredient-exclusions.json"):
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            (tmp_path / name).write_text(f.read(), encoding="utf-8")
    raw = json.dumps(doc, ensure_ascii=False)
    (tmp_path / "products.json").write_text(raw, encoding="utf-8")
    recipe = copy.deepcopy(doc["products"])
    edit(recipe)
    _fake_formulations_db(str(tmp_path / "chat_log.db"), recipe, slugs)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return raw


DOSED_SLUGS = ["macular-wellness-crocin", "macular-wellness-safranal"]


def _rename_upstream(recipe):
    # The recipe renames a ruled-out row: REMOVED's exact name no longer finds it.
    recipe["ocuflow-bedtime"]["ingredients"].append({"name": "Hesperidin Methyl Chalcone (HMC)", "dose": ""})


def _duplicate_dose_row(recipe):
    recipe["macular-wellness-safranal"]["ingredients"].append({"name": "Salvianolic Acid B", "dose": ""})


@pytest.mark.parametrize("edit,drop_hmc", [(_rename_upstream, True), (_duplicate_dose_row, False)])
def test_db_rebuild_writes_nothing_when_a_ruled_row_is_unresolved(tmp_path, monkeypatch, capsys,
                                                                   edit, drop_hmc):
    from scripts import generate_panels_from_db as gen
    if drop_hmc:
        # The fake recipe re-adds REMOVED rows by exact name; leave HMC out so only the
        # renamed copy is in the recipe.
        monkeypatch.setitem(REMOVED, "ocuflow-bedtime",
                            [n for n in REMOVED["ocuflow-bedtime"] if n != HMC])
    raw = _db_rebuild_setup(tmp_path, monkeypatch, edit)
    assert gen.main(["--write", "--source-date", "2026-06-25"]) == 3
    assert (tmp_path / "products.json").read_text(encoding="utf-8") == raw
    assert "NOT WRITTEN" in capsys.readouterr().out


# ── Review round 2, second pass ──────────────────────────────────────────────

def _ae_on(tmp_path, monkeypatch, doc, corr):
    from scripts import apply_enrichment as ae
    raw = json.dumps(doc, ensure_ascii=False)
    (tmp_path / "clean.json").write_text("{}", encoding="utf-8")
    (tmp_path / "products.json").write_text(raw, encoding="utf-8")
    (tmp_path / "corr.json").write_text(json.dumps(corr, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(ae, "CLEAN", str(tmp_path / "clean.json"))
    monkeypatch.setattr(ae, "PRODUCTS", str(tmp_path / "products.json"))
    monkeypatch.setattr(ae, "CORRECTIONS", str(tmp_path / "corr.json"))
    return ae, raw


def test_an_approved_row_cannot_put_a_ruled_out_row_back(tmp_path, monkeypatch):
    doc = _catalog()
    doc["products"]["macular-wellness-lutein"]["approved_rows"] = [
        {"name": "Salvianolic Acid B", "dose": "50 mg", "note": "x", "approved": "test"}]
    ae, _ = _ae_on(tmp_path, monkeypatch, doc, {})
    ae.main()
    out = json.loads((tmp_path / "products.json").read_text(encoding="utf-8"))["products"]
    assert not [i for i in out["macular-wellness-lutein"]["ingredients"]
                if "salvianolic" in i["name"].lower()]


def test_enrichment_writes_nothing_when_a_correction_respells_a_ruled_out_row(tmp_path, monkeypatch):
    doc = _catalog()
    lut = doc["products"]["macular-wellness-lutein"]["ingredients"]
    ae, raw = _ae_on(tmp_path, monkeypatch, doc, {"macular-wellness-lutein": {
        "ingredients": lut + [{"name": "Salvianolic Acid B (20%)", "dose": ""}]}})
    with pytest.raises(SystemExit):
        ae.main()
    assert (tmp_path / "products.json").read_text(encoding="utf-8") == raw


def test_db_rebuild_writes_nothing_when_a_pinned_list_respells_a_ruled_out_row(
        tmp_path, monkeypatch, capsys):
    """Manually pinned lists are skipped by the rebuild, but are still checked."""
    from scripts import generate_panels_from_db as gen
    raw = _db_rebuild_setup(tmp_path, monkeypatch, lambda r: None)
    doc = json.loads(raw)
    doc["products"]["macular-wellness-lutein"]["ingredients"].append(
        {"name": "salvianolic acid b, 20%", "dose": ""})
    raw = json.dumps(doc, ensure_ascii=False)
    (tmp_path / "products.json").write_text(raw, encoding="utf-8")
    corr = json.loads((tmp_path / "products-manual-corrections.json").read_text(encoding="utf-8"))
    corr["macular-wellness-lutein"] = {"ingredients": doc["products"]["macular-wellness-lutein"]["ingredients"]}
    (tmp_path / "products-manual-corrections.json").write_text(json.dumps(corr), encoding="utf-8")
    assert gen.main(["--write", "--source-date", "2026-06-25"]) == 3
    assert (tmp_path / "products.json").read_text(encoding="utf-8") == raw
    assert "RULED-OUT ROW UNDER ANOTHER NAME macular-wellness-lutein" in capsys.readouterr().out


# ── Review round 2, third pass: abbreviations ────────────────────────────────

def test_enrichment_writes_nothing_when_a_correction_abbreviates_a_ruled_out_row(tmp_path, monkeypatch):
    doc = _catalog()
    rows = doc["products"]["ocuflow-bedtime"]["ingredients"]
    ae, raw = _ae_on(tmp_path, monkeypatch, doc, {"ocuflow-bedtime": {
        "ingredients": rows + [{"name": "Hesperidin Methyl Chalcone (HMC)", "dose": ""}]}})
    with pytest.raises(SystemExit):
        ae.main()
    assert (tmp_path / "products.json").read_text(encoding="utf-8") == raw


def test_db_rebuild_writes_nothing_when_an_alias_sits_beside_the_exact_row(tmp_path, monkeypatch, capsys):
    from scripts import generate_panels_from_db as gen
    raw = _db_rebuild_setup(tmp_path, monkeypatch, lambda r: r["ocuflow-bedtime"]["ingredients"].append(
        {"name": "HMC", "dose": ""}))
    assert gen.main(["--write", "--source-date", "2026-06-25"]) == 3
    assert (tmp_path / "products.json").read_text(encoding="utf-8") == raw
    assert "RULED-OUT ROW UNDER ANOTHER NAME ocuflow-bedtime: 'HMC'" in capsys.readouterr().out


def test_watch_words_spare_the_rows_these_products_keep():
    """OcuFlow Bedtime keeps Salvianolic Acid B 20% and Black Currant Anthocyanin, so neither
    is watched there; the current catalogue raises nothing."""
    from dashboard.ingredient_exclusions import load_watch, near_misses
    assert near_misses(_catalog()["products"], load_exclusions(), load_watch()) == []
