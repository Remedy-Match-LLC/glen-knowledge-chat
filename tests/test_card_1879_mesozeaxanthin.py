"""Card 1879, approved by Glen 2027-01-01T00:28Z: Macular Wellness Meso-Zeaxanthin only.

Card wording: "Approved means the bleeding caution goes on this page, both salvianolic rows
and both prose mentions come off, and the doses are brought to the record."

1. The caution is card 1845's approved text, word for word (CAUTION_1845 below).
2. Both salvianolic rows are off ("Salvianolic Acid B" blank and "Salvianolic Acid B 20%"
   at 100 mg), in the record, in the corrections replay, and on the served page.
3. The record's own prose fields name no salvianolic acid or danshen. The saved AI drafts
   that do are in the database and are NOT touched here: resetting them is held for Glen,
   because a reset also regenerates the intro and the Learn more text.
4. Doses per the 7 December 2026 record (production/05 Formulations/
   macular-wellness-meso-zeaxanthin/2026-12-07/review.md and curcumin-stand-in.md).
   Curcumin 95% at 100 mg in place of tetrahydrocurcumin, and P5P 10 mg added, are the
   card author's reading of "brought to the record", not Glen's words.

Every change is keyed on the slug macular-wellness-mesozeaxanthin. Every other product in
data/products.json, data/products-manual-corrections.json and
data/ingredient-exclusions.json is json-equal to PR #2523's head e10fd8d2. The checks are
sha256 pins taken from e10fd8d2, so they hold in CI's shallow checkout.
"""
import copy
import hashlib
import importlib
import json
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
SLUG = "macular-wellness-mesozeaxanthin"
BASE = "e10fd8d20ab96a44dce0df0dfde2f038f5b03385"

# Card 1845 (approved 2026-12-31T19:59Z), the caution as printed on its page, word for word.
CAUTION_1845 = (
    "Some ingredients in this formula may affect bleeding. Ask your health professional "
    "before use if you take any medicine that thins the blood or prevents clots. Examples "
    "are warfarin (Coumadin, Jantoven), aspirin, clopidogrel (Plavix), ticagrelor "
    "(Brilinta), prasugrel (Effient), apixaban (Eliquis) and rivaroxaban (Xarelto). Ask "
    "first too if you have a heart stent or a bleeding disorder, or are planning surgery. "
    "Tell your surgeon or dentist that you take this formula."
)

SAB, SAB20 = "Salvianolic Acid B", "Salvianolic Acid B 20%"
THC = "Tetrahydrocurcumin, water soluble Curcuminoid"
PTERO = "Pterostilbene; Trans Pterostilbene"
P5P = "Pyridoxal 5-Phosphate, P-5-P, P5P, Vitamin B6"   # the catalogue's row for raw 5017

# The 7 December record, as (row, amount), in page order.
RECORD_ROWS = [
    ("NAC", "100 mg"),
    ("Meso-zeaxanthin", "16.7 mg"),
    ("C3G 40% Black Rice Cyanidin-3-glucosides Oryza sativa", "50 mg"),
    ("Trans-Resveratrol", "100 mg"),
    ("Coenzyme Q10, CoQ10, Ubiquinone", "100 mg"),
    ("5-MTHF", "0.4 mg"),
    ("Adenosyl 90% & Methyl 10% Cobalamin", "1 mg"),
    ("Curcumin 95% HPLC", "100 mg"),
    (P5P, "10 mg"),
]
WORDS = ("salvianolic", "danshen", "salvia miltiorrhiza")

# Pins at e10fd8d2 (json.dumps sort_keys, ensure_ascii=False, sha256).
OTHERS_AT_BASE = "5e506434624fd82e10840f31cc546dce161e20225f14756a974b38e1c9e36af7"
OTHERS_COUNT = 1109
TOP_AT_BASE = "cea1b34e2c46ab854569479c3dc0f0160e225dc162638666d4bfbb4593cdfa58"
CORR_AT_BASE = "6d880112d3c54c350a3611838b70bbea0ea96b47cd935d1d9e0278d0b1591bdf"
EXCL_AT_BASE = "6cd2a5b4409a4a46c838494bcc4d90cc2140d96f0a1d833540c93d2dafcdc12a"
SAFRANAL_AT_BASE = "dc31f8c0bdb926122baa02ce0b61ea5e78288140db161b334c3c34da733cedf1"
# Meso-Zeaxanthin's other keys (all but warning, ingredients, ingredients_source).
MESO_REST_AT_BASE = "4d165d09598375705cd3c116330aeb0ca8db32ffd4fde8bf3f2b3216591f74a3"


def _h(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def _meso():
    return _load("products.json")["products"][SLUG]


def _rows(p):
    return [(i.get("name"), i.get("dose")) for i in p.get("ingredients") or []]


def _has_word(text):
    t = str(text or "").lower()
    return [w for w in WORDS if w in t]


# ── 1. The caution ───────────────────────────────────────────────────────────

def test_1_record_carries_the_1845_caution_verbatim():
    assert _meso()["warning"] == CAUTION_1845


def test_1_corrections_pin_the_1845_caution_verbatim():
    assert _load("products-manual-corrections.json")[SLUG]["warning"] == CAUTION_1845


# ── 2. Both salvianolic rows, in every place ─────────────────────────────────

def test_2_both_rows_gone_from_the_record():
    names = [n for n, _ in _rows(_meso())]
    assert SAB not in names and SAB20 not in names
    assert (SAB20, "100 mg") not in _rows(_meso())
    assert not [n for n in names if _has_word(n)]


def test_2_both_rows_gone_from_the_corrections_pin():
    c = _load("products-manual-corrections.json")[SLUG]
    assert not [n for n, _ in _rows(c) if _has_word(n)]


def test_2_exclusions_still_name_both_rows_by_exact_name():
    e = _load("ingredient-exclusions.json")[SLUG]
    assert SAB in e["remove"] and SAB20 in e["remove"]
    assert {"salvianolic", "danshen", "salvia miltiorrhiza"} <= set(e["watch"])


def test_2_a_corrections_replay_cannot_put_them_back():
    """The real replay, then the exclusions, as scripts/apply_enrichment.py runs them."""
    from scripts.apply_enrichment import apply_corrections
    from dashboard.ingredient_exclusions import (apply_doses, apply_exclusions, load_doses,
                                                 load_exclusions)
    p = {SLUG: copy.deepcopy(_meso())}
    p[SLUG]["ingredients"].append({"name": SAB20, "dose": "100 mg"})
    p[SLUG]["warning"] = "old"
    apply_corrections(p, {SLUG: _load("products-manual-corrections.json")[SLUG]})
    apply_exclusions(p, {SLUG: load_exclusions()[SLUG]})
    apply_doses(p, {k: v for k, v in load_doses().items() if k == SLUG})
    assert _rows(p[SLUG]) == RECORD_ROWS
    assert p[SLUG]["warning"] == CAUTION_1845


def test_2_the_generator_leaves_the_pinned_list_alone():
    from scripts.generate_panels_from_db import _manual_slugs
    assert SLUG in _manual_slugs(os.path.join(DATA, "products.json"))


# ── 3. Prose fields in the repository ────────────────────────────────────────

def test_3_no_salvianolic_or_danshen_in_the_records_prose():
    p = _meso()
    for field in ("description", "intro", "how_it_works", "page_text", "benefits",
                  "learn_markdown", "directions", "panel_note"):
        assert not _has_word(json.dumps(p.get(field) or "")), field
    c = _load("products-manual-corrections.json")[SLUG]
    assert not _has_word(json.dumps({k: v for k, v in c.items() if k != "note_card_1879"}))


def test_3_prose_reset_is_held():
    """content_since would drop and regenerate the saved drafts: held for Glen."""
    assert "content_since" not in _meso()
    assert "content_since" not in _load("products-manual-corrections.json")[SLUG]


# ── 4. Doses per the 7 December record ───────────────────────────────────────

def test_4_rows_and_amounts_are_the_record():
    assert _rows(_meso()) == RECORD_ROWS


def test_4_corrections_pin_the_record_rows():
    assert _rows(_load("products-manual-corrections.json")[SLUG]) == RECORD_ROWS


def test_4_tetrahydrocurcumin_and_pterostilbene_are_off():
    names = [n.lower() for n, _ in _rows(_meso())]
    assert not [n for n in names if "tetrahydrocurcumin" in n or "pterostilbene" in n]
    e = _load("ingredient-exclusions.json")[SLUG]
    assert THC in e["remove"] and PTERO in e["remove"]


# ── The served page ──────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def client(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("DATA_DIR", str(tmp_path_factory.mktemp("data")))
    mp.setenv("OPENAI_API_KEY", "sk-fake")
    mp.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    yield a.app.test_client()
    mp.undo()


def _sections(client, slug):
    r = client.get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200, slug
    return {s["id"]: s.get("body") for s in r.get_json().get("sections") or []}


def test_page_serves_the_caution_and_the_record_rows(client):
    secs = _sections(client, SLUG)
    assert secs["caution"] == CAUTION_1845
    served = [(i["name"], i["dose"]) for i in secs["ingredients"]["ingredients"]]
    assert served == RECORD_ROWS
    assert not [n for n, _ in served if _has_word(n)]


def test_safranal_page_still_names_danshen(client):
    caution = _sections(client, "macular-wellness-safranal")["caution"]
    assert "danshen" in caution.lower()


# ── Every other product, exactly as at e10fd8d2 ──────────────────────────────

def test_every_other_product_is_json_equal_to_base():
    doc = _load("products.json")
    others = {k: v for k, v in doc["products"].items() if k != SLUG}
    assert len(others) == OTHERS_COUNT
    assert _h(others) == OTHERS_AT_BASE
    assert _h({k: v for k, v in doc.items() if k != "products"}) == TOP_AT_BASE


def test_mesozeaxanthin_changes_only_three_keys():
    p = {k: v for k, v in _meso().items() if k not in ("warning", "ingredients", "ingredients_source")}
    assert _h(p) == MESO_REST_AT_BASE


def test_every_other_correction_is_json_equal_to_base():
    c = _load("products-manual-corrections.json")
    assert _h({k: v for k, v in c.items() if k != SLUG}) == CORR_AT_BASE


def test_every_other_exclusion_is_json_equal_to_base():
    e = _load("ingredient-exclusions.json")
    assert _h({k: v for k, v in e.items() if k != SLUG}) == EXCL_AT_BASE


def test_safranal_keeps_its_danshen_warning_and_salvianolic_row():
    p = _load("products.json")["products"]["macular-wellness-safranal"]
    assert _h(p) == SAFRANAL_AT_BASE
    assert "danshen" in p["warning"].lower()
    assert "Danshen has been reported to strengthen the effect of warfarin." in p["warning"]
    assert (SAB, "20 mg") in _rows(p)
    # Its corrections entry, which a rebuild replays, is covered by CORR_AT_BASE above.
    corr = _load("products-manual-corrections.json")["macular-wellness-safranal"]
    assert "danshen" in corr.get("warning", p["warning"]).lower()
