"""Day is an infoceutical and holds no amygdalin (B17).

Glen, 2026-12-30: "Day is an infoceutical. there is no B17."

The retired `day` record still carried a 28-row B-vitamin list with Amygdalin (Vitamin
B17), source "t33". scripts/enrich_products.py had matched "Day" by name to the T33 row
for Vital Energy Be ("... Mid-Day B's | Shine On | Day Glow B"), and
scripts/apply_enrichment.py wrote that list onto the record from
data/products-enrich-clean.json. The record is cleared, the clean file's entry is cleared,
and the apply step holds `day` out, so a rebuild cannot put the list back.
"""
import json
import os
import re
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
B17 = re.compile(r"amygdalin|\bb\s*-?\s*17\b|laetrile", re.I)
OLD_ROWS = [{"name": "Benfotiamine (Vitamin B1)", "dose": "20 mg"},
            {"name": "Amygdalin (Vitamin B17)", "dose": "70 mg"}]
QUESTIONS = ["What is in Day?", "Does Day contain B17?", "Does Day have amygdalin in it?",
             "What is in Day Infoceutical?", "Does the Day Infoceutical contain B17?"]


def _products():
    with open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8") as f:
        return json.load(f)["products"]


def _day_slugs(products):
    """Every record a client's "Day" can reach: by name, by alias, and the live record the
    code's own resolver follows the retired slug to."""
    from dashboard.products import superseded_slug
    names = {"day", "day infoceutical"}
    slugs = {s for s, p in products.items()
             if (p.get("name") or "").strip().lower() in names
             or any(str(a).strip().lower() in names for a in p.get("aliases") or [])}
    slugs.add(superseded_slug("day", products))
    return sorted(slugs)


def _ingredient_text(p):
    from dashboard.products import shown_ingredients
    return " ".join(f"{i.get('name', '')} {i.get('dose', '')}" if isinstance(i, dict) else str(i)
                    for i in (shown_ingredients(p.get("ingredients") or []) or []))


def test_both_day_records_are_found():
    assert _day_slugs(_products()) == ["day", "day-infoceutical"]


def test_no_day_record_lists_amygdalin_or_b17():
    products = _products()
    for slug in _day_slugs(products):
        text = _ingredient_text(products[slug])
        assert not B17.search(text), (slug, B17.search(text).group(0))


def test_the_retired_record_carries_no_b_vitamin_panel():
    assert "ingredients" not in _products()["day"]
    assert "ingredients_source" not in _products()["day"]


@pytest.mark.parametrize("question", QUESTIONS)
def test_the_chat_facts_for_day_name_no_amygdalin(question):
    import app
    block = app.named_product_facts_block(question)
    # The question itself may say B17; the facts the code adds must not.
    assert not B17.search(block.replace(question, "")), question
    for slug in _day_slugs(app._PRODUCTS["products"]):
        assert not B17.search(app._product_guidance_hint(slug)), slug


def test_the_enrichment_source_entry_is_clear():
    with open(os.path.join(ROOT, "data", "products-enrich-clean.json"), encoding="utf-8") as f:
        e = json.load(f).get("day") or {}
    assert not e.get("ingredients")
    assert not B17.search(json.dumps(e.get("ingredients") or []))


def test_a_rebuild_twice_keeps_day_clear(tmp_path, monkeypatch):
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    # Put the old T33 list back in the enrichment source, so only the apply step's hold
    # can keep it off the record.
    clean = json.load(open(tmp_path / "products-enrich-clean.json", encoding="utf-8"))
    clean["day"] = dict(clean.get("day") or {}, ingredients=OLD_ROWS, ingredients_source="t33")
    # A control: one record the apply step is free to write gets a marker row, so a run
    # that writes nothing cannot pass (review round 2).
    corr = json.load(open(tmp_path / "products-manual-corrections.json", encoding="utf-8"))
    products = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
    control = next(s for s, e in sorted(clean.items())
                   if e.get("ingredients") and s in products and s not in ae.HOLD
                   and s not in corr and s != "day")
    marker = [{"name": "Control Marker Row", "dose": "1 mg"}]
    clean[control]["ingredients"] = marker
    json.dump(clean, open(tmp_path / "products-enrich-clean.json", "w", encoding="utf-8"))
    for _ in range(2):
        ae.main()
        rebuilt = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
        assert rebuilt[control]["ingredients"] == marker, control
        day = rebuilt["day"]
        assert not B17.search(_ingredient_text(day))
        assert "ingredients" not in day
