"""Pure Powders go from $40 to $50 on 1 January 2027.

Glen, card 1552 (2026-12-23T21:52:20Z): "change to $50 on Jan 1." Card 1553
(2026-12-23T21:59:04Z), asked which powders: "all of them". Twelve catalogue records.
Magnesium L-threonate has no record and is not part of this. Held as a draft PR and merged
on 1 January.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TWELVE = ("pterostilbene-pure-powder", "sumac-bran-501-pure-powder",
          "melissa-20-1-extract-powder", "seaaminos", "chlorella-powder", "msm-powder",
          "cilantro-juice-powder", "bitter-melon-tea-powder-momordica-charantia",
          "bone-broth-powder", "hydrolyzed-collagen", "hydrolyzed-pea-protein-powder",
          "hydrolyzed-whey-protein-powder")


def _products():
    return json.loads((ROOT / "data" / "products.json").read_text())["products"]


def test_the_twelve_are_fifty_dollars():
    P = _products()
    assert {s: P[s]["price_cents"] for s in TWELVE} == {s: 5000 for s in TWELVE}


def test_no_active_powder_is_left_at_forty():
    """The range had one price. Nothing active that is a powder stays at $40."""
    P = _products()
    left = sorted(s for s, p in P.items() if isinstance(p, dict) and not p.get("inactive")
                  and "powder" in ((p.get("name") or "") + s).lower()
                  and int(p.get("price_cents") or 0) == 4000)
    assert left == []
