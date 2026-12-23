"""Card #1501: SeaAmino Syntropy's three itemised blend rows at FileMaker's grades and doses.

Production, 2026-12-23: the Bioavailability Blend holds gingerols 10% at 0.5 mg, piperine 95%
at 0.5 mg and vinpocetine 99% at 1 mg. The page had gingerol 40% at 2 mg and piperine at 1 mg.
"""
import json
import os

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
ROWS = [("Gingerols 10% (Zingiber officinale)", "0.5 mg"),
        ("Piperine 95% (Piper nigrum)", "0.5 mg"),
        ("Vinpocetine 99% (Vinca minor)", "1 mg")]
OLD = {"Gingerol 40% (Zingiber officinalis)", "Piperine (Piper nigrum)", "Vinpocetine (Vinca minor)"}


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_the_three_rows(name):
    d = json.load(open(os.path.join(ROOT, "data", name)))
    rows = [(i["name"], i.get("dose")) for i in d.get("products", d)["seaamino-syntropy"]["ingredients"]]
    for r in ROWS:
        assert rows.count(r) == 1
    assert not OLD & {n for n, _ in rows}


def test_both_files_carry_the_same_list():
    d = json.load(open(os.path.join(ROOT, "data", "products.json")))["products"]
    c = json.load(open(os.path.join(ROOT, "data", "products-manual-corrections.json")))
    assert d["seaamino-syntropy"]["ingredients"] == c["seaamino-syntropy"]["ingredients"]
