"""Glen, 2026-12-04, on the Bridge: "holy grail full spectrum m-10 ormus is already an
ingredient in Terrain Restore, so don't recommend it separately, like on a remedy match
for an e4l scan". It stays on sale. Terrain Restore and "... ORMUS in Terrain Restore"
products are never caught."""
import json
import os

os.environ.setdefault("OPENAI_API_KEY", "dummy")
os.environ.setdefault("PINECONE_API_KEY", "dummy")

import pytest

import app
from dashboard import related_products as rp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRODUCTS = json.load(open(os.path.join(ROOT, "data", "products.json")))["products"]


def test_it_stays_on_sale():
    assert not PRODUCTS["holy-grail-ormus"].get("inactive")


def test_the_block_list_holds_it_and_the_auto_list_skips_it():
    assert "holy-grail-ormus" in rp.DO_NOT_RECOMMEND
    assert rp.guardrail_ok("holy-grail-ormus", "terrain-restore", PRODUCTS) is False


@pytest.mark.parametrize("name", ["Holy Grail Full Spectrum M-10 ORMUS",
                                  "Holy Grail Full Spectrum ORMUS",
                                  "  holy grail full spectrum ormus "])
def test_the_remedy_match_never_picks_it(name):
    assert app._ff_auto_excluded(name) is True


def test_terrain_restore_products_are_never_caught():
    tr = [p["name"] for p in PRODUCTS.values()
          if "terrain restore" in str(p.get("name", "")).lower() and not p.get("inactive")]
    assert tr, "the catalog has Terrain Restore products"
    assert [n for n in tr if app._ff_auto_excluded(n)] == []
    assert "terrain-restore" not in rp.DO_NOT_RECOMMEND
    assert not [s for s in rp.DO_NOT_RECOMMEND if "terrain-restore" in s]


def test_the_chat_and_the_matcher_are_told():
    assert "never recommend it on its own: it is already an ingredient in Terrain Restore" \
        in app._SYSTEM_BASE
    import inspect
    assert "Never select \\\"Holy Grail Full Spectrum ORMUS\\\" on its own" \
        in inspect.getsource(app._ff_llm_rank)
