"""Card 1900 (Glen, approved 2027-01-01): the GrooveKart listing "Oxygen Cleanse" sells the
powder. Its store link now sits on oxygen-cleanse-watermelon-powder, not on the retired
30-capsule record. The title stays "Oxygen Cleanse"; old links still land on the powder page."""
import json
from pathlib import Path

from dashboard import legacy_store_links as lsl

ROOT = Path(__file__).resolve().parent.parent
P = json.loads((ROOT / "data/products.json").read_text())["products"]
URL = "https://remedymatch.com/remedies/syntropy/88-oxygen-cleanse"


def test_the_link_is_on_the_powder_record():
    assert P["oxygen-cleanse-watermelon-powder"]["legacy_store_url"] == URL
    assert "no_groovekart" not in P["oxygen-cleanse-watermelon-powder"]
    assert "legacy_store_url" not in P["oxygen-cleanse"]


def test_the_retired_record_is_otherwise_untouched():
    old = P["oxygen-cleanse"]
    assert old["inactive"] is True and old["superseded_by"] == "oxygen-cleanse-watermelon-powder"
    assert old["bottle_type"] == "30 Caps" and old["name"] == "Oxygen Cleanse"


def test_an_old_store_link_still_lands_on_the_powder_page():
    assert lsl.build_map(P).get("88") == "/begin/product/oxygen-cleanse-watermelon-powder"
