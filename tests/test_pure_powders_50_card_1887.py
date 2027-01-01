"""Card 1887 (Glen, approved 2027-01-01T00:42Z): every product on his Pure Powder list,
dashboard/pure_powders.py, goes from $40 to $50 from 1 January. That is 67 active and the
6 inactive twins, so the records agree. Potassium Citrate is included. Nothing else moves:
books, infoceuticals and other $40 products stay at $40."""
import json
import subprocess

import pytest
from pathlib import Path

import app
from dashboard.pure_powders import PURE_POWDER_SLUGS

ROOT = Path(__file__).resolve().parent.parent
NOW = json.loads((ROOT / "data/products.json").read_text())["products"]


# The catalogue just before this change. A fixed commit, not origin/main: CI's shallow
# checkout has no origin/main, and later catalogue edits must not fail this test.
_ORACLE_BASE = "c6a146455e7ef600819e71d592dc77347588d04e"


def _main():
    try:
        out = subprocess.run(["git", "show", f"{_ORACLE_BASE}:data/products.json"], cwd=ROOT,
                             capture_output=True, check=True).stdout
    except Exception:
        pytest.skip("oracle base commit not available")
    return json.loads(out)["products"]


def test_every_listed_powder_is_fifty_dollars():
    assert len(PURE_POWDER_SLUGS) == 73
    assert {s: NOW[s]["price_cents"] for s in PURE_POWDER_SLUGS} == {s: 5000 for s in PURE_POWDER_SLUGS}
    assert NOW["potassium-citrate"]["price_cents"] == 5000


def test_nothing_off_the_list_moved():
    before = _main()
    changed = {s for s in set(before) | set(NOW) if before.get(s) != NOW.get(s)}
    for s in changed & set(PURE_POWDER_SLUGS):
        a, b = dict(before[s]), dict(NOW[s])
        assert a.pop("price_cents") == 4000 and b.pop("price_cents") == 5000 and a == b, s


def test_a_book_and_an_infoceutical_stay_at_forty():
    at40 = [s for s, p in NOW.items() if p.get("price_cents") == 4000]
    assert at40, "some non-powder $40 products must remain"
    assert not set(at40) & set(PURE_POWDER_SLUGS)
    assert any("infoceutical" in (NOW[s].get("name") or "").lower() for s in at40)


def test_the_page_shows_fifty():
    app.app.config["TESTING"] = True
    c = app.app.test_client()
    d = c.get("/begin/product-page-data/nacetyl-cysteine").get_json()
    assert d["price_cents"] == 5000 and d["price"] == "$50.00"
