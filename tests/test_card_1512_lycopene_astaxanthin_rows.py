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
    assert len(r) == 11
    # Rows the card did not name stay, quantity-less ones included.
    for keep in ("Tetrahydrocurcumin, water soluble Curcuminoid", "Astaxanthin 98% Haematococcus pluvialis",
                 "C3G 40% Black Rice Cyanidin-3-glucosides Oryza sativa", "Sesamin 98% (Sesamum indicum)"):
        assert keep in [n for n, _ in r]


def test_astaxanthin_warning_unchanged():
    assert P["macular-wellness-astaxanthin"]["warning"] == AST_WARNING


def test_lycopene_warning_and_copy_unchanged():
    v = P["macular-wellness-lycopene"]
    assert "danshen" in v["warning"].lower()
    assert "It has 50 mg salvianolic acid B 20%" in json.dumps(v, ensure_ascii=False)


@pytest.mark.parametrize("slug", ["macular-wellness-crocin", "macular-wellness-safranal"])
def test_crocin_and_safranal_keep_their_only_salvianolic_row(slug):
    assert ("Salvianolic Acid B", "") in rows(slug)
