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


def test_curation_itself_still_keeps_hand_tested_essences():
    """The Biofield report lists hand-tested essences compounded into the client's
    Terrain Restore, so apply_data does not filter on retail stock."""
    cur = {"slugs": ["star-of-bethlehem-flower-essence-in-terrain-restore", "rescue-remedy"],
           "note": "n"}
    out = life_stress_curation.apply_data(cur, None, _products(out_of_stock=True))
    assert len(_slugs(out)) == 2


def _portal(monkeypatch, tmp_path, block, products):
    import app
    from dashboard import life_stress_curation as lsc
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "log.db"))
    monkeypatch.setattr(app, "_PRODUCTS", products)
    monkeypatch.setattr(app.life_stress, "recommend_for_findings", lambda *a, **k: block)
    monkeypatch.setattr(app.life_stress, "recommend", lambda *a, **k: block)
    monkeypatch.setattr(lsc, "apply", lambda cx, email, b, p: b)
    return app._life_stress_for("a@b.com")


def test_portal_card_leaves_out_a_curated_out_of_stock_essence(monkeypatch, tmp_path):
    block = {"label": "Life Stress", "patterns": [], "curated": True, "items": [
        {"slug": "star-of-bethlehem-flower-essence-in-terrain-restore", "name": "S"},
        {"slug": "rescue-remedy", "name": "R"}]}
    out = _portal(monkeypatch, tmp_path, block, _products(out_of_stock=True))
    assert _slugs(out) == ["rescue-remedy"] and out["curated"] is True


def test_portal_card_with_nothing_on_sale_shows_no_card(monkeypatch, tmp_path):
    block = {"label": "Life Stress", "patterns": [], "items": [
        {"slug": "star-of-bethlehem-flower-essence-in-terrain-restore", "name": "S"}]}
    assert _portal(monkeypatch, tmp_path, block, _products(out_of_stock=True)) is None


def test_a_failing_check_keeps_the_essence(monkeypatch):
    from dashboard import practitioner_portal

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(practitioner_portal, "is_orderable", boom)
    assert life_stress.on_sale("rescue-remedy", _products()) is True


def test_the_real_catalog_leaves_star_of_bethlehem_off(monkeypatch):
    """Against the shipped products.json and emotion map: Shock drops Star of Bethlehem."""
    monkeypatch.setattr(life_stress.biofield_e4l, "emotions_for_codes", lambda *a, **k: EMO)
    sob = "star-of-bethlehem-flower-essence-in-terrain-restore"
    # Control (round 2): with the check forced open, the real map does reach Star.
    with monkeypatch.context() as m:
        m.setattr(life_stress, "on_sale", lambda *a, **k: True)
        assert sob in _slugs(life_stress.recommend_for_findings(FINDINGS))
    out = life_stress.recommend_for_findings(FINDINGS)
    assert out and sob not in _slugs(out)
    assert _slugs(out)   # the card still shows the rest
