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
    assert "never recommend it separately, not even beside Terrain Restore" in app._SYSTEM_BASE
    import inspect
    assert "Never select \\\"Holy Grail Full Spectrum ORMUS\\\" at all" \
        in inspect.getsource(app._ff_llm_rank)


VARIANT = "Holy Grail Full Spectrum M-10 ORMUS 2 oz"   # not an exact blocked name


def _matcher(monkeypatch):
    """Drive _make_ff_items_for with a fake scan and a fake vector hit whose variant
    name resolves to holy-grail-ormus. Returns what each path was handed."""
    seen = {}
    monkeypatch.setattr(app, "_scan_recommendations_for",
                        lambda *a, **k: {"infoceuticals": [{"label": "ED1 layer"}]})
    monkeypatch.setattr(app, "_ff_query_specific_formulations",
                        lambda *a, **k: [{"metadata": {"name": VARIANT, "meaning": "m"}}])
    monkeypatch.setattr(app, "_broad_benefit_slug_set", lambda: set())
    real = app._resolve_buy_slug
    monkeypatch.setattr(app, "_resolve_buy_slug",
                        lambda n: "holy-grail-ormus" if n == VARIANT else real(n))
    monkeypatch.setattr(app, "_is_formula", lambda p: True)
    monkeypatch.setattr(app, "_qty_eligible", lambda p: True)
    monkeypatch.setattr(app, "_ff_llm_rank",
                        lambda labels, cands: seen.setdefault("llm", cands) and [])

    def fake_fallback(items, *, resolve_slug, **k):
        seen["fallback"] = resolve_slug(VARIANT)
        return []
    monkeypatch.setattr(app.ff_matcher, "generate_ff_matches", fake_fallback)
    return seen


def test_a_name_variant_never_reaches_either_matcher_path(monkeypatch):
    """Round 2: blocked by identity, so a title the name list misses still cannot match."""
    assert app._ff_auto_excluded(VARIANT) is False
    seen = _matcher(monkeypatch)
    assert app._make_ff_items_for("a@b.com") == []
    assert "llm" not in seen                 # no candidate survived to the LLM ranker
    # The vector fallback runs only when there were candidates; drive its resolver too.
    monkeypatch.setattr(app, "_ff_query_specific_formulations",
                        lambda *a, **k: [{"metadata": {"name": VARIANT, "meaning": "m"}},
                                         {"metadata": {"name": "Terrain Restore", "meaning": "m"}}])
    monkeypatch.setattr(app, "_resolve_buy_slug",
                        lambda n: {"Terrain Restore": "terrain-restore"}.get(n, "holy-grail-ormus"))
    monkeypatch.setattr(app, "_get_product", lambda s: {"name": s})
    seen.clear()
    app._make_ff_items_for("a@b.com")
    assert [c["slug"] for c in seen["llm"]] == ["terrain-restore"]
    assert seen["fallback"] is None


def test_the_e4l_stressor_map_never_suggests_holy_grail():
    """Glen, 2026-12-04, "yes" in the clinical tab: off the Source Driver layers too."""
    raw = open(os.path.join(ROOT, "data", "e4l_stressor_map.json"), encoding="utf-8").read()
    assert "holy grail" not in raw.lower()
    assert raw.count("Consider: ") >= 7
    assert "Consider: \"" not in raw and "Consider: \\n" not in raw   # none left empty
