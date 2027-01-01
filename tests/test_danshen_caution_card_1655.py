"""Card 1655 (Glen, 2026-12-28T21:00:47Z): the blood thinner caution on every product
holding salvianolic acid, in one pass. Wording: marketing v4,
marketing/04 Copy/blood-thinner-cautions-2026-12-23/change-additions.md (cards 1453/1456).

The set is production's store-to-FileMaker mapping of 28 Dec. Five of the eight already
carried card 1453's danshen paragraph. Standalone Lycopene had no caution and takes the v4
Lycopene paragraph word for word. OcuFlow Daytime's live caution matched v4's Before, so it
takes v4's After whole (marketing confirmed, card 1456). Macular Wellness Lycopene takes
v4's After whole too: its live surgery lines already matched the After (card 1452), and
marketing confirmed it on 28 Dec. Its After words the danshen line as "The danshen in this
formula has been reported to strengthen the effect of warfarin."

Every check reads the page through the app's own route, /begin/product-page-data/<slug>.
"""
import hashlib
import importlib
import json
import os

import pytest

from tests.card_1453_warnings import WARNINGS as CARD_1453

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DANSHEN = "Danshen has been reported to strengthen the effect of warfarin."

# v4, section Lycopene, word for word.
LYCOPENE_V4 = (
    "Do not take this formula if you take warfarin (Coumadin, Jantoven). The salvianolic acid B "
    "in this formula comes from danshen (Salvia miltiorrhiza). Danshen has been reported to "
    "strengthen the effect of warfarin. Ask your health professional before use if you take any "
    "other medicine that thins the blood or prevents clots. Examples are aspirin, clopidogrel "
    "(Plavix), ticagrelor (Brilinta), prasugrel (Effient), apixaban (Eliquis) and rivaroxaban "
    "(Xarelto). Ask first too if you have a heart stent or a bleeding disorder, or are planning "
    "surgery. Tell your surgeon or dentist that you take this formula."
)

# The caution each slug carried on origin/main before this change ("" for none).
BEFORE = {
    "fibrolysis-factors": CARD_1453["fibrolysis-factors"],
    "macular-wellness-safranal": CARD_1453["macular-wellness-safranal"],
    "ocuflow-bedtime": CARD_1453["ocuflow-bedtime"],
    "macular-wellness-crocin": CARD_1453["macular-wellness-crocin"],
    "macular-wellness-mesozeaxanthin": CARD_1453["macular-wellness-mesozeaxanthin"],
    "lycopene": "",
}
# Card 1879 (Glen, 2027-01-01): Meso-Zeaxanthin's caution became card 1845's approved text,
# which names no ingredient, because its salvianolic acid B rows came off. It is the only
# carve-out: it leaves the served set here and is checked below against card 1845's words.
SUPERSEDED_1879 = {"macular-wellness-mesozeaxanthin"}
SERVED = sorted(set(BEFORE) - SUPERSEDED_1879)

# v4, section OcuFlow Daytime, After, word for word. It replaces the live caution.
DAYTIME_V4 = (
    "Do not take this formula if you take warfarin (Coumadin, Jantoven). The salvianolic acid B "
    "in this formula comes from danshen (Salvia miltiorrhiza). Danshen has been reported to "
    "strengthen the effect of warfarin. The ginkgo in this formula has been linked to bleeding "
    "when taken with aspirin or clopidogrel (Plavix). Ask your health professional before use if "
    "you take any other medicine that thins the blood or prevents clots. Examples are aspirin, "
    "clopidogrel (Plavix), ticagrelor (Brilinta), prasugrel (Effient), apixaban (Eliquis) and "
    "rivaroxaban (Xarelto). Ask first too if you have a heart stent or a bleeding disorder, or "
    "are planning surgery. Tell your surgeon or dentist that you take this formula. Consult your "
    "health professional before use if you take any other prescription medicine, especially "
    "blood pressure or blood sugar medicines. Also consult first if you have low blood pressure "
    "or a hormone-sensitive condition, or are pregnant or breastfeeding. This formula may affect "
    "bleeding, blood pressure, blood sugar and how some medications are processed."
)
# v4, section Macular Wellness Lycopene, After, word for word.
MW_LYCOPENE_V4 = (
    "Do not take this formula if you take warfarin (Coumadin, Jantoven). The danshen in this "
    "formula has been reported to strengthen the effect of warfarin. Avoid use in pregnancy or "
    "while nursing. Stop taking this formula 1 to 2 weeks before surgery or dental work. Resume "
    "it only when the surgeon or dentist for the procedure approves. If you take any other "
    "blood thinner or daily aspirin, consult your physician before use. Ask your pharmacist if "
    "you take any prescription medicine. Avoid use if you have gallstones or a bile duct "
    "problem. If you receive eye injections, tell your eye doctor that you take this. Stop use "
    "and seek care if you notice dark urine or yellow skin."
)
REPLACED = {"ocuflow-daytime": DAYTIME_V4, "macular-wellness-lycopene": MW_LYCOPENE_V4}

# sha256 of each warning on origin/main, 2026-12-28 (bd40eb9f). Empty string for none.
_NONE = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
UNCHANGED = {
    # Not in the set (Glen 24 Oct for Astaxanthin; the rest unplaced, with Glen).
    "macular-wellness-astaxanthin": "c591f889bc7834ea946c88a601f70c9599457065d5cb10cc485ed8ae74990642",
    "macular-wellness-lutein": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "macular-wellness-zeaxanthin": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "lutein": _NONE,
    "salvianolic-acid": _NONE,
}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    mp = pytest.MonkeyPatch()
    mp.setenv("DATA_DIR", str(tmp_path_factory.mktemp("data")))
    mp.setenv("OPENAI_API_KEY", "sk-fake")
    mp.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    yield a.app.test_client()
    mp.undo()


def _caution(client, slug):
    r = client.get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200, slug
    body = r.get_json()
    secs = [s for s in body.get("sections") or [] if s.get("id") == "caution"]
    return secs[0]["body"] if secs else ""


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


def test_the_set_is_eight():
    assert len(SERVED) + len(SUPERSEDED_1879) + len(REPLACED) == 8


@pytest.mark.parametrize("slug", SERVED)
def test_the_page_serves_the_danshen_warfarin_sentence(client, slug):
    assert DANSHEN in _caution(client, slug)


@pytest.mark.parametrize("slug", sorted(s for s in SERVED if BEFORE[s]))
def test_already_warned_pages_are_unchanged(client, slug):
    # Review round 2: full equality, so no sentence can be added, dropped or reworded.
    assert _caution(client, slug) == BEFORE[slug]


def test_standalone_lycopene_is_v4_word_for_word(client):
    assert _caution(client, "lycopene") == LYCOPENE_V4
    assert _load("products.json")["lycopene"]["warning"] == LYCOPENE_V4
    assert _load("products-manual-corrections.json")["lycopene"]["warning"] == LYCOPENE_V4
    assert "—" not in LYCOPENE_V4


@pytest.mark.parametrize("slug", sorted(UNCHANGED))
def test_excluded_and_held_slugs_are_unchanged(client, slug):
    served = _caution(client, slug)
    assert hashlib.sha256(served.encode()).hexdigest() == UNCHANGED[slug], slug


@pytest.mark.parametrize("slug", sorted(REPLACED))
def test_replaced_pages_serve_v4_after_verbatim(client, slug):
    assert _caution(client, slug) == REPLACED[slug]
    assert "has been reported to strengthen the effect of warfarin." in REPLACED[slug]
    assert REPLACED[slug].startswith("Do not take this formula if you take warfarin (Coumadin, Jantoven).")
    assert "\u2014" not in REPLACED[slug]
    assert _load("products.json")[slug]["warning"] == REPLACED[slug]
    assert _load("products-manual-corrections.json")[slug]["warning"] == REPLACED[slug]


REBUILT = {**REPLACED, "lycopene": LYCOPENE_V4}


@pytest.mark.parametrize("slug", sorted(REBUILT))
def test_a_rebuild_keeps_the_new_text(tmp_path, monkeypatch, slug):
    # As PR #2483: strip the caution from the seed, so only the corrections replay can
    # restore it.
    import shutil
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    seed = json.load(open(tmp_path / "products.json"))
    source = seed["products"][slug].get("ingredients_source")
    seed["products"][slug].pop("warning", None)
    json.dump(seed, open(tmp_path / "products.json", "w"), indent=1, ensure_ascii=False)
    ae.main()
    out = json.load(open(tmp_path / "products.json"))["products"][slug]
    assert out["warning"] == REBUILT[slug]
    # The corrections entry must not relabel where the ingredient list came from.
    assert out.get("ingredients_source") == source


@pytest.mark.parametrize("slug", sorted(SUPERSEDED_1879))
def test_card_1879_page_serves_the_1845_caution(client, slug):
    from tests.test_card_1879_mesozeaxanthin import CAUTION_1845
    served = _caution(client, slug)
    assert served == CAUTION_1845
    assert DANSHEN not in served and "salvianolic" not in served.lower()
