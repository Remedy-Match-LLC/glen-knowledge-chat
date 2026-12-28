"""Card 1578 (Glen, "computed"): the combined daily amount of an active that two or more
products on one order share. Order 384 held Glucose Tolerance and Reverse AGE.

Console only, behind INVOICE_SHARED_ACTIVES_ENABLED (default off). The client invoice,
its PDF and its print view never carry it: the client wording is not approved."""
import importlib
import json
import sqlite3
from pathlib import Path

import pytest

from dashboard import shared_actives as S

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = json.loads((ROOT / "data" / "products.json").read_text())["products"]


def _real(slug):
    p = CATALOGUE.get(slug)
    return dict(p, slug=slug) if p and not p.get("inactive") else None


def _cat(**prods):
    return lambda slug: (dict(prods[slug], slug=slug) if slug in prods else None)


CAPS_1_2 = "Take 1 to 2 capsules a day with food, or as guided."
CAPS_1 = "1 capsule daily with food, or as guided."


# --- dose parsing --------------------------------------------------------------------

@pytest.mark.parametrize("dose,expect", [
    ("50 mg", (50.0, "mg")),
    ("20mg", (20.0, "mg")),
    ("1,000 mg", (1000.0, "mg")),
    ("200 mcg", (200.0, "mcg")),
    ("200 mcg, 571% of the Daily Value", (200.0, "mcg")),
    ("2 g", (2.0, "g")),
    ("1.5 mg", (1.5, "mg")),
    ("17 mg, 155% of the Daily Value", (17.0, "mg")),
    ("400 IU", (400.0, "IU")),
    ("900 mcg RAE", (900.0, "mcg RAE")),
    ("120 mcg 343% DV", (120.0, "mcg")),
    ("34 mg 6% DV", (34.0, "mg")),
    ("400 IU 100% DV", (400.0, "IU")),
    ("60 mcg 2500% DV", (60.0, "mcg")),
    ("125 mg (about 70 mg thiamine), 5900% of the Daily Value", (125.0, "mg")),
])
def test_a_dose_parses_to_its_leading_amount_and_unit(dose, expect):
    assert S.parse_dose(dose) == expect


@pytest.mark.parametrize("dose", ["", None, "4X", "0.1%", "10.0", "0 mg",
                                  "25 mg each", "100 FIP 5 mg", "1 ml"])
def test_a_dose_that_does_not_parse_is_refused_with_a_reason(dose):
    amount, reason = S.parse_dose(dose)
    assert amount is None and reason


def test_iu_never_sums_with_mg():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Vitamin D3", "dose": "1000 IU"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Vitamin D3 (Cholecalciferol)", "dose": "25 mcg"}]})
    assert S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)["overlaps"] == []
    cat2 = _cat(a={"name": "A", "directions": CAPS_1,
                   "ingredients": [{"name": "Vitamin D3", "dose": "1000 IU"}]},
                b={"name": "B", "directions": CAPS_1_2,
                   "ingredients": [{"name": "Vitamin D3 (as cholecalciferol)", "dose": "2,000 IU"}]})
    [o] = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat2)["overlaps"]
    assert (o["unit"], o["total_low_mg"], o["total_high_mg"]) == ("IU", 3000, 5000)


# --- directions parsing ----------------------------------------------------------------

@pytest.mark.parametrize("text,expect", [
    ("Take 1 to 2 capsules a day with food, or as guided.", (1, 2)),
    ("1 capsule daily with food, or as guided.", (1, 1)),
    ("Take 1 capsule daily with food, or with cravings for sugar or stimulants.", (1, 1)),
    ("1 to 3 capsules daily, 30 to 60 minutes before meals, or as guided.", (1, 3)),
    ("1 capsule 1 to 3 times daily between meals, or as guided.", (1, 3)),
    ("Take 1 capsule once a day with food, or as guided.", (1, 1)),
    ("Take 2 vegicaps twice daily.", (4, 4)),
])
def test_directions_give_capsules_a_day(text, expect):
    assert S.parse_directions(text) == (expect, None)


@pytest.mark.parametrize("text", [
    None, "",
    "1 capsule at bedtime, or as guided.",                       # no daily frequency
    "1 capsule up to 3 times daily with food, or as guided.",    # low end not stated
    "Take 1 scoop 2 times daily in a drink, or as guided.",      # per-scoop basis unknown
    "1 drop in each eye 2 times a day, or as guided.",
    "Shake well, then apply topically around eyes, or as guided.",
])
def test_directions_that_do_not_parse_are_refused(text):
    days, reason = S.parse_directions(text)
    assert days is None and reason


def test_a_product_whose_directions_do_not_parse_is_skipped_and_recorded():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]},
               b={"name": "B", "directions": "1 capsule at bedtime.",
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["overlaps"] == []
    assert [s["slug"] for s in out["skipped"]] == ["b"]


def test_an_unparseable_dose_row_is_skipped_and_recorded_never_guessed():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Zinc (as Zinc Carnosine)", "dose": "4X"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Zinc (Zinc Malate)", "dose": "10 mg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["overlaps"] == []
    assert out["skipped"][0]["slug"] == "a" and "4X" in out["skipped"][0]["reason"]


# --- matching by active ------------------------------------------------------------------

@pytest.mark.parametrize("name,key", [
    ("Zinc (from Zinc Carnosine)", "zinc"),
    ("Zinc (as Zinc Bisglycinate, 55 mg)", "zinc"),
    ("Mineral: Zinc (Zinc Orotate)", "zinc"),
    ("Carnosine (from Zinc Carnosine)", "carnosine"),
    ("L-Carnosine (from Zinc Carnosine)", "carnosine"),
    ("DHB (Dihydroberberine) (Phellodendron chinense) (cortex)", "dihydroberberine"),
    ("Dihydroberberine 99% (Phellodendron chinense)", "dihydroberberine"),
    ("B1: Benfotiamine", "benfotiamine"),
    ("Benfotiamine 99%", "benfotiamine"),
    ("Stabilized Bio-Enhanced® Na R-lipoate", "sodium r-lipoate"),
    ("Na RALA (Stabilized Bioenhanced Na-R-Lipoate)", "sodium r-lipoate"),
    ("Chromium (as chromium polynicotinate)", "chromium"),
    ("GTF Chromium", "chromium"),
    ("French lilac 20:1 (Galega officinalis)", "french lilac 20:1 (galega officinalis)"),
])
def test_names_normalise_to_their_active(name, key):
    assert S.active_key(name) == key


@pytest.mark.parametrize("a,b", [
    ("Carnosine (from Zinc Carnosine)", "Zinc (from Zinc Carnosine)"),   # carnosine is not zinc
    ("Zinc Glycinate", "Zinc (Zinc Bisglycinate)"),     # compound weight vs elemental
    ("Berberine", "Dihydroberberine"),
    ("Na RALA (Stabilized Bio-enhanced Na R-Lipoate)", "R-Lipoic Acid"),  # salt vs acid
    ("Vitamin B1 (Benfotiamine)", "Vitamin B1 (Allithiamine & Sulbutiamine)"),
    ("Withanolides 10% (Withania somnifera)", "Withanolides 20% (Withania somnifera)"),
    ("Ginsenosides 80% (Panax ginseng)", "Ginsenosides 80% (Panax quinquefolius)"),
    ("N-Acetyl L-Carnosine", "L-Carnosine"),
])
def test_unsure_pairs_are_not_merged(a, b):
    assert S.active_key(a) != S.active_key(b)


def test_zinc_forms_sum_and_carnosine_stays_apart():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Zinc (from Zinc Carnosine)", "dose": "17 mg"},
                                  {"name": "Carnosine (from Zinc Carnosine)", "dose": "58 mg"}]},
               b={"name": "B", "directions": CAPS_1_2,
                  "ingredients": [{"name": "Zinc (Zinc Bisglycinate)", "dose": "15 mg"}]})
    [o] = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)["overlaps"]
    assert o["active"] == "zinc"
    assert (o["total_low_mg"], o["total_high_mg"]) == (32, 47)


@pytest.mark.parametrize("row", ["Bioavailability Blend", "Polyphenols",
                                 "Polyphenols (Proprietary Complex)", "B Vitamin Complex",
                                 "Other ingredients"])
def test_blend_rows_are_excluded(row):
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": row, "dose": "260 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": row, "dose": "100 mg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["overlaps"] == []


# --- the real case ------------------------------------------------------------------------

def test_glucose_tolerance_with_reverse_age_from_the_real_catalogue():
    """Order 384. Per capsule, from data/products.json:
    Glucose Tolerance (1 capsule a day): Dihydroberberine 99% 100 mg, Benfotiamine 99%
    125 mg, Na R-lipoate 10 mg. Reverse AGE (1 to 2 capsules a day): DHB 50 mg,
    B1: Benfotiamine 75 mg, Na RALA 10 mg.
    DHB 100 + 50..100 = 150..200. Benfotiamine 125 + 75..150 = 200..275 (the
    "125 mg (about 70 mg thiamine, ...)" row reads its leading figure).
    Sodium R-lipoate 10 + 10..20 = 20..30. Reverse AGE says "Each vegicap contains",
    so its basis is stated; Glucose Tolerance says nothing, so the overlap is assumed."""
    out = S.shared_actives([{"slug": "glucose-tolerance", "qty": 1},
                            {"slug": "reverse-age", "qty": 2}], _real)
    got = {o["active"]: o for o in out["overlaps"]}
    assert set(got) == {"dihydroberberine", "benfotiamine", "sodium r-lipoate"}
    assert out["skipped"] == []
    b = got["benfotiamine"]
    assert (b["total_low_mg"], b["total_high_mg"]) == (200, 275)
    assert [p["per_unit_mg"] for p in b["products"]] == [125, 75]
    d = got["dihydroberberine"]
    assert (d["unit"], d["total_low_mg"], d["total_high_mg"]) == ("mg", 150, 200)
    assert [(p["slug"], p["per_unit_mg"], p["units_per_day_low"], p["units_per_day_high"])
            for p in d["products"]] == [("glucose-tolerance", 100, 1, 1), ("reverse-age", 50, 1, 2)]
    assert d["basis"] == "per capsule, assumed"
    assert [p["basis"] for p in d["products"]] == ["per capsule, assumed", "per capsule, stated"]
    r = got["sodium r-lipoate"]
    assert (r["total_low_mg"], r["total_high_mg"]) == (20, 30)
    # Carnosine and zinc are Reverse AGE alone; Polyphenols is a blend.
    assert "zinc" not in got and "carnosine" not in got and "polyphenols" not in got


def test_a_single_product_order_has_no_overlap():
    out = S.shared_actives([{"slug": "reverse-age", "qty": 3}], _real)
    assert out["overlaps"] == []


def test_the_same_product_on_two_lines_is_one_product():
    out = S.shared_actives([{"slug": "reverse-age", "qty": 1},
                            {"slug": "reverse-age", "qty": 1}], _real)
    assert out["overlaps"] == []


def test_threshold_is_one_parameter_defaulting_to_list_everything():
    lines = [{"slug": "glucose-tolerance", "qty": 1}, {"slug": "reverse-age", "qty": 1}]
    assert len(S.shared_actives(lines, _real)["overlaps"]) == 3
    kept = S.shared_actives(lines, _real, threshold_mg=100)["overlaps"]
    assert {o["active"] for o in kept} == {"dihydroberberine", "benfotiamine"}


# --- the app: flag, console route, no client leak ------------------------------------------

@pytest.fixture
def env(tmp_path, monkeypatch):
    app = importlib.import_module("app")
    import dashboard
    db = str(tmp_path / "o.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    monkeypatch.setattr(app, "CONSOLE_SECRET", "k-test")
    monkeypatch.setattr(dashboard, "CONSOLE_SECRET", "k-test")
    monkeypatch.setattr(app, "_get_product", _real)
    from dashboard import orders as O
    cx = sqlite3.connect(db)
    cx.row_factory = sqlite3.Row
    O.init_orders_table(cx)
    oid = O.upsert_order(cx, source="dropship", external_ref="DS-384",
                         email="t@example.com", total_cents=14000, status="new",
                         items=[{"slug": "glucose-tolerance", "name": "Glucose Tolerance",
                                 "qty": 1, "unit_cents": 7000, "line_cents": 7000},
                                {"slug": "reverse-age", "name": "Reverse AGE",
                                 "qty": 1, "unit_cents": 7000, "line_cents": 7000}])
    cx.commit()
    order = O.get_order(cx, oid)
    cx.close()
    return app, app.app.test_client(), oid, order


def _summary_json(app, order):
    with app.app.test_request_context("/"):
        return json.dumps(app._invoice_summary(order), sort_keys=True, default=str)


def _flag_from_env():
    """Run app.py's own assignment line against the current environment."""
    import os
    line = next(l for l in (ROOT / "app.py").read_text().splitlines()
                if l.startswith("INVOICE_SHARED_ACTIVES_ENABLED = "))
    ns = {"os": os}
    exec(line, ns)
    return ns["INVOICE_SHARED_ACTIVES_ENABLED"]


def test_with_the_env_var_unset_the_route_is_404(env, monkeypatch):
    app, c, oid, _order = env
    monkeypatch.delenv("INVOICE_SHARED_ACTIVES_ENABLED", raising=False)
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", _flag_from_env())
    r = c.get(f"/api/console/order/{oid}/shared-actives", headers={"X-Console-Key": "k-test"})
    assert r.status_code == 404
    # The same line turns it on when the env var says so: the test is not vacuous.
    monkeypatch.setenv("INVOICE_SHARED_ACTIVES_ENABLED", "1")
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", _flag_from_env())
    r = c.get(f"/api/console/order/{oid}/shared-actives", headers={"X-Console-Key": "k-test"})
    assert r.status_code == 200


def test_the_invoice_summary_is_identical_with_the_flag_on_or_off(env, monkeypatch):
    app, _c, _oid, order = env
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", False)
    off = _summary_json(app, order)
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", True)
    on = _summary_json(app, order)
    assert off == on
    assert "shared_actives" not in off and "dihydroberberine" not in off


def test_the_console_route_needs_the_console_key(env, monkeypatch):
    app, c, oid, _order = env
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", True)
    url = f"/api/console/order/{oid}/shared-actives"
    assert c.get(url).status_code == 401
    assert c.get(url, headers={"X-Console-Key": "wrong"}).status_code == 401


def test_the_console_route_is_off_while_the_flag_is_off(env, monkeypatch):
    app, c, oid, _order = env
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", False)
    r = c.get(f"/api/console/order/{oid}/shared-actives", headers={"X-Console-Key": "k-test"})
    assert r.status_code == 404


def test_the_console_route_returns_the_overlaps(env, monkeypatch):
    app, c, oid, _order = env
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", True)
    r = c.get(f"/api/console/order/{oid}/shared-actives", headers={"X-Console-Key": "k-test"})
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    body = r.get_json()
    got = {o["active"]: (o["total_low_mg"], o["total_high_mg"]) for o in body["overlaps"]}
    assert got == {"dihydroberberine": (150, 200), "benfotiamine": (200, 275),
                   "sodium r-lipoate": (20, 30)}
    assert all(o["basis"] == "per capsule, assumed" for o in body["overlaps"])
    assert c.get("/api/console/order/999999/shared-actives",
                 headers={"X-Console-Key": "k-test"}).status_code == 404


def test_the_client_invoice_token_route_does_not_expose_it(env, monkeypatch):
    app, c, oid, _order = env
    monkeypatch.setattr(app, "INVOICE_SHARED_ACTIVES_ENABLED", True)
    from dashboard import practitioner_portal as PP
    monkeypatch.setattr(PP, "_LOG_DB", Path(app.LOG_DB))
    tok = PP.create_order_invoice_token(oid)
    r = c.get(f"/api/invoice/{tok}")
    assert r.status_code == 200, r.get_data(as_text=True)[:300]   # a refusal proves nothing
    text = r.get_data(as_text=True)
    assert "Glucose Tolerance" in text
    assert "shared_actives" not in text and "dihydroberberine" not in text
    assert "overlaps" not in text


def test_no_client_surface_names_shared_actives():
    """The client page, the PDF and the print view never read the field."""
    for rel in ("static/invoice.html", "dashboard/invoice_pdf.py"):
        assert "shared_actives" not in (ROOT / rel).read_text(), rel
    assert "shared_actives" not in ROOT.joinpath("app.py").read_text().split(
        "def _invoice_summary(order):", 1)[1].split("\ndef ", 1)[0]


# --- review round 2 ---------------------------------------------------------------------

@pytest.mark.parametrize("dose", [
    "50 mg to 100 mg",                     # a range is not one amount
    "50 mg each (A, B)",
    "50 mg, each (A, B)",
    "55 mg per scoop",
    "100 mg, supplying 10 mg astaxanthin",
    "1.8 mg 5000 IU",                      # a second unit outside brackets
    "100 FIP 5 mg",                        # activity unit outside brackets
    "125 mg (about 70 mg thiamine) per scoop",
])
def test_a_dose_with_any_qualifier_is_skipped(dose):
    amount, reason = S.parse_dose(dose)
    assert amount is None and reason


@pytest.mark.parametrize("dose,expect", [
    ("125 mg (about 70 mg thiamine, about 5,900% of the Daily Value)", (125.0, "mg")),
    ("125 mcg (5000 IU)", (125.0, "mcg")),
    ("2.5 mg (zinc 0.8 mg)", (2.5, "mg")),
    ("900 mcg RAE (3,000 IU), 100% of the Daily Value", (900.0, "mcg RAE")),
    ("10 mg (10,000 FIP units)", (10.0, "mg")),
])
def test_a_bracket_after_the_amount_reads_the_leading_figure(dose, expect):
    """The leading figure is the weight of the substance the row names (coordinator,
    after round 2)."""
    assert S.parse_dose(dose) == expect


@pytest.mark.parametrize("text", [
    "Take 1 capsule daily for 7 days, then 2 capsules daily, or as guided.",
    "1 capsule daily for 30 days, or as guided.",
    "1 capsule each evening, or as guided.",
    "1 capsule daily plus 1 at bedtime.",
    "1 capsule daily with breakfast and 1 capsule with lunch.",
    "Take 1 capsule daily. 2 capsules daily may be used when needed.",
])
def test_directions_with_a_schedule_or_a_second_amount_are_skipped(text):
    days, reason = S.parse_directions(text)
    assert days is None and reason


def test_breakfast_and_or_lunch_still_parses():
    assert S.parse_directions("1 to 2 capsules daily with breakfast and/or lunch, "
                              "or as guided.") == ((1, 2), None)


@pytest.mark.parametrize("a,b", [
    ("Ashwagandha (root, standardized to 5% withanolides)",
     "Ashwagandha (leaf, standardized to 10% withanolides)"),
    ("Ashwagandha (root, standardized to 5% withanolides)", "Ashwagandha"),
    ("Licorice (Glycyrrhiza glabra) (radix)", "Licorice (Glycyrrhiza glabra)"),
    ("Zinc Bisglycinate (20% Zn)", "Zinc Bisglycinate"),
    ("Huang Bai (20:1) (Phellodendron chinense)", "Huang Bai (5:1) (Phellodendron chinense)"),
    ("Curcumin (Curcuma longa) (rhizome)", "Curcumin (Curcuma longa)"),
])
def test_standardisation_and_plant_part_in_brackets_are_kept(a, b):
    assert S.active_key(a) != S.active_key(b)


def test_identical_standardised_rows_still_merge():
    a = "Ashwagandha (root, standardized to 5% withanolides)"
    assert S.active_key(a) == S.active_key("Ashwagandha (Root, standardized to 5% Withanolides)")


def test_dhb_from_the_bark_is_still_dihydroberberine():
    assert (S.active_key("DHB (Dihydroberberine) (Phellodendron chinense) (cortex)")
            == S.active_key("Dihydroberberine 99% (Phellodendron chinense)")
            == "dihydroberberine")


def test_a_panel_per_two_capsules_is_skipped():
    cat = _cat(a={"name": "A", "directions": CAPS_1_2,
                  "description": "Each serving of A, 2 vegicaps, combines citicoline 500 mg.",
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["overlaps"] == []
    assert out["skipped"][0]["slug"] == "a" and "serving" in out["skipped"][0]["reason"]


@pytest.mark.parametrize("text", ["Per serving: see label.", "Serving size: 2 capsules.",
                                  "Amounts per 2 capsules.", "Servings per bottle: 15."])
def test_any_serving_wording_that_is_not_one_capsule_is_skipped(text):
    cat = _cat(a={"name": "A", "directions": CAPS_1, "panel_note": text,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["overlaps"] == [] and out["skipped"][0]["slug"] == "a"


def test_the_basis_is_flagged_assumed_unless_the_panel_says_one_capsule():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "description": "Serving size: 1 capsule. Servings per bottle: 30.",
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "learn_markdown": "Each vegicap contains: Benfotiamine 50 mg.",
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]},
               c={"name": "C", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]})
    two = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    [o] = two["overlaps"]
    assert o["basis"] == "per capsule, stated"
    assert [p["basis"] for p in o["products"]] == ["per capsule, stated"] * 2
    three = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "c", "qty": 1}], cat)
    [o] = three["overlaps"]
    assert o["basis"] == "per capsule, assumed"


def test_brain_boost_is_skipped_for_its_two_vegicap_serving():
    out = S.shared_actives([{"slug": "brain-boost", "qty": 1},
                            {"slug": "reverse-age", "qty": 1}], _real)
    assert any(s["slug"] == "brain-boost" and "serving" in s["reason"] for s in out["skipped"])


# --- blind round ------------------------------------------------------------------------

def test_a_bundle_alone_is_expanded_and_its_components_overlap():
    out = S.shared_actives([{"slug": "glucose-tolerance-program", "qty": 1}], _real)
    got = {o["active"]: o for o in out["overlaps"]}
    assert set(got) == {"dihydroberberine", "benfotiamine", "sodium r-lipoate"}
    b = got["benfotiamine"]
    assert (b["total_low_mg"], b["total_high_mg"]) == (200, 275)
    assert [p["name"] for p in b["products"]] == [
        "Glucose Tolerance (in Glucose Tolerance Program)",
        "Reverse AGE (in Glucose Tolerance Program)"]
    assert [p["slug"] for p in b["products"]] == ["glucose-tolerance", "reverse-age"]


def test_a_bundle_plus_its_own_component_counts_that_product_once():
    out = S.shared_actives([{"slug": "glucose-tolerance-program", "qty": 1},
                            {"slug": "reverse-age", "qty": 1}], _real)
    b = {o["active"]: o for o in out["overlaps"]}["benfotiamine"]
    assert (b["total_low_mg"], b["total_high_mg"]) == (200, 275)
    assert len(b["products"]) == 2


def test_an_inactive_or_unknown_bundle_component_is_skipped_and_recorded():
    cat = _cat(bun={"name": "Bun", "bundle": True,
                    "bundle_component_slugs": [{"slug": "a", "qty": 1}, {"slug": "gone", "qty": 1}]},
               a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]})
    out = S.shared_actives([{"slug": "bun", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    [o] = out["overlaps"]
    assert [p["name"] for p in o["products"]] == ["A (in Bun)", "B"]
    assert {"slug": "gone", "in_bundle": "bun",
            "reason": "bundle component not in the catalogue or inactive"} in out["skipped"]


def test_a_zero_quantity_line_is_recorded():
    out = S.shared_actives([{"slug": "reverse-age", "qty": 0}], _real)
    assert out["skipped"] == [{"slug": "reverse-age", "reason": "quantity is zero"}]


def test_lines_are_deduplicated_by_the_resolved_slug():
    """A retired slug resolves to its live twin: two lines, one product."""
    rec = {"name": "A", "directions": CAPS_1,
           "ingredients": [{"name": "Benfotiamine", "dose": "50 mg"}]}
    lookup = lambda slug: dict(rec, slug="a") if slug in ("a", "old-a") else None
    out = S.shared_actives([{"slug": "old-a", "qty": 1}, {"slug": "a", "qty": 1}], lookup)
    assert out["overlaps"] == []


@pytest.mark.parametrize("names,key", [
    (["Vitamin B1 (Benfotiamine)", "Vitamin B1 (as Benfotiamine)", "Benfotiamine 99%",
      "B1: Benfotiamine"], "benfotiamine"),
    (["Vitamin D3: Cholecalciferol", "Vitamin D3 (cholecalciferol)", "Vitamin D3"],
     "vitamin d3 (cholecalciferol)"),
    (["Vitamin B6 (Pyridoxal-5'-Phosphate)", "Vitamin B6 (as P5P, pyridoxal 5-phosphate)",
      "Vitamin B6 P5P (Pyridoxal 5-Phosphate)", "Vitamin B6: P5P (Pyridoxal 5-Phosphate)",
      "Pyridoxal 5-Phosphate (P5P)", "Pyridoxal-5-Phosphate (P5P)",
      "Pyridoxal 5-Phosphate, P-5-P, P5P, Vitamin B6"], "pyridoxal 5-phosphate"),
    (["Coenzyme Q10 (Ubiquinone)", "Coenzyme Q10 (CoQ10) (Ubiquinone)",
      "Coenzyme Q10, CoQ10, Ubiquinone", "Coenzyme Q10 98% (ubiquinone)"],
     "coenzyme q10 (ubiquinone)"),
    (["CoQ10 (Ultra Absorption)", "Coenzyme Q10 (Ultra Absorption)"],
     "coenzyme q10 (ultra absorption)"),
    (["Trans-Pterostilbene (Pterocarpus marsupium)", "Pterostilbene 98%",
      "Pterostilbene; Trans Pterostilbene"], "pterostilbene"),
    (["Fatty Acid: R-Lipoic Acid (Stabilized Bio-Enhanced R-Lipoate)",
      "R-lipoic acid (as stabilized sodium R-lipoate)", "Na RALA (Stabilized Bio-enhanced Na R-Lipoate)"],
     "sodium r-lipoate"),
])
def test_blind_round_aliases(names, key):
    assert {S.active_key(n) for n in names} == {key}


@pytest.mark.parametrize("a,b", [
    ("R-Lipoic Acid", "Na RALA (Stabilized Bio-enhanced Na R-Lipoate)"),
    ("Vitamin E (D-Alpha Tocopherol Succinate)", "Vitamin E (D-Alpha Tocopheryl Succinate)"),
    ("Coenzyme Q10 (Ubiquinol)", "Coenzyme Q10 (Ubiquinone)"),
    ("Vitamin B6 equivalent: Pyridoxamine 99%", "Pyridoxal 5-Phosphate (P5P)"),
])
def test_blind_round_separations_stay(a, b):
    assert S.active_key(a) != S.active_key(b)


def test_d3_in_iu_and_in_mass_never_sum_but_mass_units_do():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Vitamin D3", "dose": "125 mcg (5000 IU)"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Vitamin D3 (Cholecalciferol)", "dose": "400 IU"}]},
               c={"name": "C", "directions": CAPS_1,
                  "ingredients": [{"name": "Vitamin D3: Cholecalciferol", "dose": "0.01 mg"}]})
    ab = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert ab["overlaps"] == []
    [o] = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "c", "qty": 1}], cat)["overlaps"]
    assert (o["unit"], o["total_low_mg"], o["total_high_mg"]) == ("mcg", 135, 135)


def test_mcg_stays_in_mcg_and_is_never_rounded_through_mg():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Vitamin B12 (as Methylcobalamin)", "dose": "0.5 mcg"}]},
               b={"name": "B", "directions": CAPS_1_2,
                  "ingredients": [{"name": "Vitamin B12 (Methylcobalamin)", "dose": "0.25 mcg"}]})
    [o] = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)["overlaps"]
    assert o["unit"] == "mcg"
    assert (o["total_low_mg"], o["total_high_mg"]) == (0.75, 1)
    assert [p["per_unit_mg"] for p in o["products"]] == [0.5, 0.25]


def test_mixed_mass_units_sum_in_mcg():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Chromium (GTF Chromium)", "dose": "200 mcg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "GTF Chromium", "dose": "1.4 mg"}]})
    [o] = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)["overlaps"]
    assert (o["unit"], o["total_low_mg"], o["total_high_mg"]) == ("mcg", 1600, 1600)
    assert [(p["per_unit_mg"], p["unit"]) for p in o["products"]] == [(200, "mcg"), (1400, "mcg")]


def test_near_misses_show_differing_keys_that_share_a_first_word():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Coenzyme Q10", "dose": "20 mg"},
                                  {"name": "Zinc Glycinate", "dose": "25 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Coenzyme Q10 (Ubiquinol)", "dose": "5 mg"},
                                  {"name": "Zinc (Zinc Bisglycinate)", "dose": "15 mg"},
                                  {"name": "Vitamin B12 (Methylcobalamin)", "dose": "5 mcg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["overlaps"] == []
    by = {n["word"]: sorted(x["active"] for x in n["actives"]) for n in out["near_misses"]}
    assert by == {"coenzyme": ["coenzyme q10", "coenzyme q10 (ubiquinol)"],
                  "zinc": ["zinc", "zinc glycinate"]}
    z = next(n for n in out["near_misses"] if n["word"] == "zinc")
    assert sorted(s for x in z["actives"] for s in x["products"]) == ["a", "b"]


def test_one_products_own_rows_are_not_a_near_miss():
    cat = _cat(a={"name": "A", "directions": CAPS_1,
                  "ingredients": [{"name": "Zinc Glycinate", "dose": "25 mg"},
                                  {"name": "Zinc (Zinc Bisglycinate)", "dose": "15 mg"}]},
               b={"name": "B", "directions": CAPS_1,
                  "ingredients": [{"name": "Benfotiamine", "dose": "5 mg"}]})
    out = S.shared_actives([{"slug": "a", "qty": 1}, {"slug": "b", "qty": 1}], cat)
    assert out["near_misses"] == []
