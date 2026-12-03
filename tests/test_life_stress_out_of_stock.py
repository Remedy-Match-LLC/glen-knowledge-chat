"""Glen, 2026-12-03: "leave those out". An essence the store will not sell is left off
the Life Stress card, both the scan-derived list and a practitioner's curated one."""
import json
from pathlib import Path

from dashboard import life_stress, life_stress_curation

EMO = {"ED12": ["Shock"]}
MAP = {"Shock": ["Star of Bethlehem Flower Essence", "Rescue Remedy"]}
FINDINGS = [{"code": "ED12", "rank": 1}]


def _products(**sob):
    return {"products": {
        "star-of-bethlehem-flower-essence-in-terrain-restore": dict(
            {"name": "Star of Bethlehem Flower Essence in Terrain Restore",
             "price_cents": 7000}, **sob),
        "rescue-remedy": {"name": "Rescue Remedy", "price_cents": 2500},
    }}


def _slugs(block):
    return [i["slug"] for i in (block or {}).get("items") or []]


def test_out_of_stock_essence_is_left_off_the_scan_card(monkeypatch):
    monkeypatch.setattr(life_stress.biofield_e4l, "emotions_for_codes", lambda *a, **k: EMO)
    out = life_stress.recommend_for_findings(FINDINGS, products=_products(out_of_stock=True),
                                             emotion_map=MAP)
    assert _slugs(out) == ["rescue-remedy"]


def test_in_stock_essence_stays_on_the_scan_card(monkeypatch):
    monkeypatch.setattr(life_stress.biofield_e4l, "emotions_for_codes", lambda *a, **k: EMO)
    out = life_stress.recommend_for_findings(FINDINGS, products=_products(), emotion_map=MAP)
    assert _slugs(out) == ["star-of-bethlehem-flower-essence-in-terrain-restore",
                           "rescue-remedy"]


def test_out_of_stock_essence_is_left_off_a_curated_card():
    cur = {"slugs": ["star-of-bethlehem-flower-essence-in-terrain-restore", "rescue-remedy"],
           "note": "n"}
    out = life_stress_curation.apply_data(cur, None, _products(out_of_stock=True))
    assert _slugs(out) == ["rescue-remedy"]
    out = life_stress_curation.apply_data(cur, None, _products())
    assert len(_slugs(out)) == 2


def test_a_failing_check_keeps_the_essence(monkeypatch):
    from dashboard import practitioner_portal

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(practitioner_portal, "is_orderable", boom)
    assert life_stress.on_sale("rescue-remedy", _products()) is True


def test_the_real_catalog_leaves_star_of_bethlehem_off(monkeypatch):
    """Against the shipped products.json and emotion map: Shock drops Star of Bethlehem."""
    monkeypatch.setattr(life_stress.biofield_e4l, "emotions_for_codes", lambda *a, **k: EMO)
    out = life_stress.recommend_for_findings(FINDINGS)
    assert out and "star-of-bethlehem-flower-essence-in-terrain-restore" not in _slugs(out)
    assert _slugs(out)   # the card still shows the rest
