"""Reverse AGE: zinc 17 mg and 1 to 2 capsules a day (Glen, 2026-11-15).

"Fix the Reverse AGE label zinc line and dose." Approved wording in
production/05 Formulations/reverse-age/next-label-changes.md: 75 mg zinc carnosine at 23% zinc
is 17 mg a capsule, and three capsules (52 mg) pass the 40 mg adult upper limit, so the
directions read "Take 1 to 2 capsules a day with food, or as guided." The store record carried
the old figures in five fields; both data files now carry the approved ones.
"""
import json
from pathlib import Path

import pytest

import app

ROOT = Path(__file__).resolve().parent.parent
SLUG = "reverse-age"
# Label line "17 mg 155%" in the store rows' own form (13 rows say "N% of the Daily Value").
ZINC = "17 mg, 155% of the Daily Value"
DOSE = "Take 1 to 2 capsules a day with food, or as guided."


@pytest.mark.parametrize("src", ["data/products.json", "data/products-manual-corrections.json"])
def test_the_record_carries_the_approved_figures(src):
    d = json.loads((ROOT / src).read_text())
    r = (d.get("products") or d)[SLUG]
    zinc = [i["dose"] for i in r["ingredients"] if i["name"] == "Zinc (from Zinc Carnosine)"]
    assert zinc == [ZINC]
    assert r["directions"] == DOSE
    for f in ("intro", "description", "learn_markdown"):
        assert DOSE in r[f], f
    text = json.dumps(r)
    assert "1 to 3" not in text and "Zinc Carnosine) 5 mg" not in text


def test_the_served_pages_show_them():
    c = app.app.test_client()
    r = c.get(f"/begin/product-data/{SLUG}")
    assert r.status_code == 200
    d = r.get_json()
    assert ("Zinc (from Zinc Carnosine)", ZINC) in [(i["name"], i["dose"]) for i in d["ingredients"]]
    assert DOSE in json.dumps(d) and "1 to 3" not in json.dumps(d)
    r = c.get(f"/begin/product-page-data/{SLUG}")
    assert r.status_code == 200
    page = json.dumps(r.get_json()["sections"])
    assert DOSE in page and "17 mg" in page
    assert "1 to 3" not in page and "Zinc Carnosine) 5 mg" not in page
    r = c.get(f"/begin/learn-data/{SLUG}")
    assert r.status_code == 200
    md = r.get_json()["markdown"]
    assert DOSE in md and "Zinc (from Zinc Carnosine) 17 mg" in md and "1 to 3" not in md
