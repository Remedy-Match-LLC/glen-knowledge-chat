"""Card 1655 (Glen, 2026-12-28T21:00:47Z): the blood thinner caution on every product
holding salvianolic acid, in one pass. Wording: marketing v4,
marketing/04 Copy/blood-thinner-cautions-2026-12-23/change-additions.md (cards 1453/1456).

The set is production's store-to-FileMaker mapping of 28 Dec. Five of the eight already
carried card 1453's danshen paragraph. Standalone Lycopene had no caution and takes the v4
Lycopene paragraph word for word. Two were held back for a wording ruling, because each
fits neither pattern cleanly: Macular Wellness Lycopene already carries a different danshen
sentence, and OcuFlow Daytime's v4 text rewords its live lines. Those two are pinned
unchanged here and marked as expected failures, strict, so landing their text forces this
file to be updated.

Every check reads the page through the app's own route, /begin/product-page-data/<slug>.
"""
import hashlib
import importlib
import json
import os
import re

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
SERVED = sorted(BEFORE)
HELD = ["macular-wellness-lycopene", "ocuflow-daytime"]

# sha256 of each warning on origin/main, 2026-12-28 (bd40eb9f). Empty string for none.
_NONE = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
UNCHANGED = {
    # Not in the set (Glen 24 Oct for Astaxanthin; the rest unplaced, with Glen).
    "macular-wellness-astaxanthin": "c591f889bc7834ea946c88a601f70c9599457065d5cb10cc485ed8ae74990642",
    "macular-wellness-lutein": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "macular-wellness-zeaxanthin": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "lutein": _NONE,
    "salvianolic-acid": _NONE,
    # In the set, held for a wording ruling.
    "macular-wellness-lycopene": "22e13baa09bca68d332f5cd9714fe35fb9874b904f0223ea53617ea31710fb06",
    "ocuflow-daytime": "15134357158a652da9c59be1e81894cf7ec1cbf939e7c9b4389cace9a05d3e0f",
}


def _sentences(text):
    return [s for s in re.split(r"(?<=\.)\s+", text.strip()) if s]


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


def test_the_set_is_eight():
    assert len(SERVED) + len(HELD) == 8


@pytest.mark.parametrize("slug", SERVED)
def test_the_page_serves_the_danshen_warfarin_sentence(client, slug):
    assert DANSHEN in _caution(client, slug)


@pytest.mark.parametrize("slug", SERVED)
def test_the_page_keeps_every_earlier_sentence(client, slug):
    served = _caution(client, slug)
    for s in _sentences(BEFORE[slug]):
        assert s in served, (slug, s)


def test_standalone_lycopene_is_v4_word_for_word(client):
    assert _caution(client, "lycopene") == LYCOPENE_V4
    p = json.load(open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8"))["products"]
    assert p["lycopene"]["warning"] == LYCOPENE_V4
    assert "—" not in LYCOPENE_V4


@pytest.mark.parametrize("slug", sorted(UNCHANGED))
def test_excluded_and_held_slugs_are_unchanged(client, slug):
    served = _caution(client, slug)
    assert hashlib.sha256(served.encode()).hexdigest() == UNCHANGED[slug], slug


@pytest.mark.xfail(strict=True, reason="Held for a wording ruling on card 1655: the v4 text "
                   "rewords live lines on these two pages.")
@pytest.mark.parametrize("slug", HELD)
def test_held_slugs_do_not_serve_it_yet(client, slug):
    assert DANSHEN in _caution(client, slug)
