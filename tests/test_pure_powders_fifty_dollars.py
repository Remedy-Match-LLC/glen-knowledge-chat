"""Pure Powders go from $40 to $50 on 1 January 2027.

Glen, card 1552 (2026-12-23T21:52:20Z): "change to $50 on Jan 1." Card 1557
(2026-12-24T04:11Z), asked whether that meant all 67 active Pure Powders or only 12: "all".
The range is the app's own list, dashboard/pure_powders.py PURE_POWDER_SLUGS, minus records
marked inactive. Magnesium L-threonate has no record and is not part of this. Held as a
draft PR and merged on 1 January.
"""
import json
from pathlib import Path

import pytest

import app
from dashboard.pure_powders import PURE_POWDER_SLUGS

ROOT = Path(__file__).resolve().parent.parent
_P = json.loads((ROOT / "data" / "products.json").read_text())["products"]
ACTIVE = tuple(s for s in PURE_POWDER_SLUGS if not _P[s].get("inactive"))
# Kept for the thermogenesis guard, which allows a price change on these records.
TWELVE = ACTIVE


def test_the_range_is_sixty_seven():
    assert len(ACTIVE) == 67 == len(set(ACTIVE))


def test_every_active_pure_powder_is_fifty_dollars():
    assert {s: _P[s]["price_cents"] for s in ACTIVE} == {s: 5000 for s in ACTIVE}


def test_retired_records_are_left_alone():
    # Inactive twins (superseded records) are not sold and keep their old figure.
    retired = [s for s in PURE_POWDER_SLUGS if _P[s].get("inactive")]
    assert len(retired) == 6 and all(_P[s]["price_cents"] == 4000 for s in retired)


def test_both_live_whey_and_pea_records_change_once():
    # Each appears twice in the list as two active records; both move, neither twice.
    for s in ("hydrolyzed-whey", "hydrolyzed-whey-protein-powder",
              "hydrolized-pea-protein-aminos--pure--predigested", "hydrolyzed-pea-protein-powder"):
        assert s in ACTIVE and _P[s]["price_cents"] == 5000, s


@pytest.mark.parametrize("slug", ["nacetyl-cysteine", "hydrolyzed-whey", "seaaminos"])
def test_the_buy_page_shows_fifty(slug):
    d = app.app.test_client().get(f"/begin/product-data/{slug}").get_json()
    assert (d["price_cents"], d["price"]) == (5000, "$50.00")
