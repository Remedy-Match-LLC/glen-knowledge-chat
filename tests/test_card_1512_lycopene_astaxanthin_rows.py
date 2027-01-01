"""Card #1512 (Glen approved 2026-12-23T18:07:48Z).

Macular Wellness Lycopene: his 2026-09-09 ruling. A row with no amount is not shown, so the
quantity-less "Salvianolic Acid B" and the 0 mg Tetrahydrocurcumin rows go. The dosed
Salvianolic Acid B 20% 50 mg row stays, because the June 2026 label lists it.

Macular Wellness Astaxanthin: his 2026-10-24 bottle reading. It holds no salvianolic acid B,
so both salvianolic rows go.

Every warning stays exactly as it was. No other Macular Wellness product changes.
"""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
P = json.loads((ROOT / "data/products.json").read_text())["products"]
C = json.loads((ROOT / "data/products-manual-corrections.json").read_text())
C = C.get("products", C)

AST_WARNING = ("Consult your health professional before use if you take prescription medications, "
               "especially blood thinners. Also consult first if you have a bleeding disorder, or are "
               "pregnant, breastfeeding, or planning surgery. This formula may affect bleeding and how "
               "some blood thinners work.")


def rows(slug, src=P):
    return [(r["name"], r.get("dose", "")) for r in src[slug]["ingredients"]]


@pytest.mark.parametrize("src", [P, C], ids=["products", "corrections"])
def test_lycopene_loses_only_the_two_rows_with_no_amount(src):
    r = rows("macular-wellness-lycopene", src)
    assert ("Salvianolic Acid B", "") not in r
    assert ("Tetrahydrocurcumin, water soluble Curcuminoid", "0 mg") not in r
    assert ("Salvianolic Acid B 20%", "50 mg") in r
    assert len(r) == 10
    assert all((d or "").strip() and not (d or "").strip().startswith("0 ") for _, d in r)


@pytest.mark.parametrize("src", [P, C], ids=["products", "corrections"])
def test_astaxanthin_names_no_salvianolic_acid(src):
    r = rows("macular-wellness-astaxanthin", src)
    assert not [n for n, _ in r if "salvianolic" in n.lower()]
    # Card 1512 follow-up: the July 2026 label, every row with an amount, and no sesamin
    # (Glen, 24 Oct 2026). Less the C3G: Glen, 23 Dec 2026, "the C3G is not in the current
    # formula since ... there was not an amount on the production sheet". Nine rows.
    assert len(r) == 9 and all(d for _, d in r)
    assert not [n for n, _ in r if "c3g" in n.lower() or "cyanidin" in n.lower()]
    assert not [n for n, _ in r if "sesamin" in n.lower() or "tetrahydro" in n.lower()]
    assert [n for n, _ in r].count("Astaxanthin (Haematococcus pluvialis)") == 1


def test_astaxanthin_warning_unchanged():
    assert P["macular-wellness-astaxanthin"]["warning"] == AST_WARNING


def test_lycopene_warning_and_copy_unchanged():
    v = P["macular-wellness-lycopene"]
    assert "It has 50 mg salvianolic acid B 20%" in json.dumps(v, ensure_ascii=False)


@pytest.mark.parametrize("slug", ["macular-wellness-crocin", "macular-wellness-safranal"])
def test_crocin_and_safranal_keep_their_only_salvianolic_row(slug):
    # Card 1833 (Glen, 2026-12-30) set its amount to 20 mg, from the October 2025 label and run.
    assert [r for r in rows(slug) if "salvianolic" in r[0].lower()] == [("Salvianolic Acid B", "20 mg")]


# Exact rows after the change, in order (review round 2: counts and names alone let a dose drift).
LYCOPENE_ROWS = [
    [
        "5-MTHF",
        "200 mcg"
    ],
    [
        "Adenosyl 90% & Methyl 10% Cobalamin",
        "1 mg"
    ],
    [
        "Coenzyme Q10, CoQ10, Ubiquinone",
        "50 mg"
    ],
    [
        "NAC",
        "100 mg"
    ],
    [
        "C3G 40% Black Rice Cyanidin-3-glucosides Oryza sativa",
        "25 mg"
    ],
    [
        "Trans-Resveratrol",
        "50 mg"
    ],
    [
        "Lycopene",
        "30 mg"
    ],
    [
        "Pterostilbene; Trans Pterostilbene",
        "50 mg"
    ],
    [
        "Curcumin 95% HPLC",
        "100 mg"
    ],
    [
        "Salvianolic Acid B 20%",
        "50 mg"
    ]
]
# The July 2026 label, row for row (card 1512 follow-up; see the corrections note).
ASTAXANTHIN_ROWS = [
    [
        "NAC (N-Acetyl Cysteine)",
        "200 mg"
    ],
    [
        "Astaxanthin (Haematococcus pluvialis)",
        "12 mg"
    ],
    [
        "Pterostilbene",
        "50 mg"
    ],
    [
        "Turmeric Curcumin (Curcuma longa)",
        "100 mg"
    ],
    [
        "Japanese Knotweed Trans-Resveratrol (Polygonum cuspidatum)",
        "50 mg"
    ],
    [
        "Coenzyme Q10 (CoQ10) (Ubiquinone)",
        "50 mg"
    ],
    [
        "Tocotrienols 98% (Oryza sativa)",
        "20.4 mg"
    ],
    [
        "Vitamin B9 (Folate as 5-MTHF)",
        "200 mcg"
    ],
    [
        "Vitamin B12 (Adenosyl & Methyl Cobalamin)",
        "1 mg"
    ]
]
# Every warning frozen as it was on main before the change.
# Card 1655 (Glen, 2026-12-28) later replaced it with marketing v4's After, held word for
# word by tests/test_danshen_caution_card_1655.py, which this now imports.
from tests.test_danshen_caution_card_1655 import MW_LYCOPENE_V4 as _CARD_1655  # noqa: E402
LYCOPENE_WARNING_BEFORE_1655 = "Avoid use in pregnancy or while nursing. Stop taking this formula 1 to 2 weeks before surgery or dental work. Resume it only when the surgeon or dentist for the procedure approves. If you take a blood thinner or daily aspirin, consult your physician before use. The danshen in this formula can strengthen the effect of warfarin. Ask your pharmacist if you take any prescription medicine. Avoid use if you have gallstones or a bile duct problem. If you receive eye injections, tell your eye doctor that you take this. Stop use and seek care if you notice dark urine or yellow skin."
LYCOPENE_WARNING = _CARD_1655


@pytest.mark.parametrize("src", [P, C], ids=["products", "corrections"])
def test_exact_rows(src):
    assert [list(r) for r in rows("macular-wellness-lycopene", src)] == LYCOPENE_ROWS
    assert [list(r) for r in rows("macular-wellness-astaxanthin", src)] == ASTAXANTHIN_ROWS


def test_lycopene_warning_exactly_unchanged():
    assert P["macular-wellness-lycopene"]["warning"] == LYCOPENE_WARNING


# Renamed label lines keep the ingredient pages they had (blind review; Fibrolysis precedent).
AST_PAGE_SLUGS = {"NAC (N-Acetyl Cysteine)": "nac", "Astaxanthin (Haematococcus pluvialis)": "astaxanthin",
                  "Turmeric Curcumin (Curcuma longa)": "curcumin-95-hplc",
                  "Japanese Knotweed Trans-Resveratrol (Polygonum cuspidatum)": "trans-resveratrol",
                  "Vitamin B9 (Folate as 5-MTHF)": "5-mthf",
                  "Vitamin B12 (Adenosyl & Methyl Cobalamin)": "adenosyl-90-methyl-10-cobalamin"}


@pytest.mark.parametrize("src", [P, C], ids=["products", "corrections"])
def test_renamed_rows_keep_their_ingredient_pages(src):
    got = {r["name"]: r["page_slug"] for r in src["macular-wellness-astaxanthin"]["ingredients"] if r.get("page_slug")}
    assert got == AST_PAGE_SLUGS
