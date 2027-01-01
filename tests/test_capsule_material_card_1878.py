"""Capsule material on three product pages (cards 1867 and 1878, Glen, 2026-12-31).

Card 1867: "DHT is enteric. Spleen is now pullulan"
Card 1878: "Glutathione Syntropy, Longevity and Transform are enteric in stock and planned to
shift to Pullulan. those records were updated ahead of their labels on purpose. Spike Shield
has proteases so it will stay enteric, and is enteric in stock, so correct the page. Spleen
Support is pullulan - correct the page."

Enteric means the DRcaps paragraph (dashboard/capsule_copy.py). The capsule is stated in two
kinds of place: the capsule paragraph on the "What's inside" section, and prose in the
record's text fields. Every one must state the ruled capsule and never the other. The
regeneration sources are checked too, so scripts/apply_enrichment.py cannot bring the old
wording back. Glutathione Syntropy, Longevity and Transform are left exactly as they were."""
import hashlib
import importlib
import json
import os
import re

import pytest

from dashboard import capsule_copy as C

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

RULED = {"dht-blocker": "drcaps", "spike-shield": "drcaps", "spleen-support": "pullulan"}

# What each capsule is called in prose, and what the other one is called.
SAYS = {"drcaps": re.compile(r"enteric|drcaps|acid[- ]resistant|delayed[- ]release", re.I),
        "pullulan": re.compile(r"pullulan", re.I)}
OTHER = {"drcaps": "pullulan", "pullulan": "drcaps"}

# Every field a reader can see that could name the shell.
TEXT_FIELDS = ("description", "intro", "learn_markdown", "how_it_works", "panel_note",
               "directions", "warning", "benefits", "page_text")

# The prose statement each record must carry, in catalogue wording already used elsewhere:
# "Phthalate-free enteric vegicaps, Healing Energy, Love and Prayer" is Vitamin C Syntropy's
# line, "30 enteric vegicaps per bottle" is DHT Blocker's own line before 2026-10-03, and
# "pullulan vegicap" is Stress Release's. Spike Shield's text names no shell, so its
# paragraph is its only statement.
PROSE = {
    "dht-blocker": ["Other ingredients: Phthalate-free enteric vegicaps, Healing Energy, Love "
                    "and Prayer. 30 enteric vegicaps per bottle."],
    "spleen-support": ["One pullulan vegicap of Spleen support provides:"],
    "spike-shield": [],
}

# sha256 of each untouched record as it stood on origin/main at c6a14645 (2026-12-31).
UNTOUCHED = {
    "products.json": {
        "glutathione-syntropy": "d591b2f9b0be2cc8b3e16e7043367688cba4077cb8651c3387d57f0cc965dc44",
        "longevity": "deadac4f2fb76a09f3b264525ae1cb83730f631a0f1294c218e2c1692416e917",
        "transform": "015864ea2aa8cab6a8f4bfe7b0170b884924daa8568b9b32c2c4260dc953d10d",
    },
    "products-manual-corrections.json": {
        "glutathione-syntropy": None,
        "longevity": "9bf122e4005a8d8c27a455e7d8d73a15bfd073b4f1912305e34ee8e6b7737956",
        "transform": None,
    },
}
UNTOUCHED_KIND = {"glutathione-syntropy": "drcaps", "longevity": "pullulan",
                  "transform": "pullulan"}


def _load(fname):
    doc = json.load(open(os.path.join(ROOT, "data", fname), encoding="utf-8"))
    return doc.get("products", doc) if fname == "products.json" else doc


def _strings(o):
    if isinstance(o, str):
        yield o
    elif isinstance(o, dict):
        for v in o.values():
            yield from _strings(v)
    elif isinstance(o, list):
        for v in o:
            yield from _strings(v)


def _reader_text(rec):
    parts = [s for f in TEXT_FIELDS for s in _strings(rec.get(f))]
    parts += [str(i.get("name") or "") for i in rec.get("ingredients") or []
              if isinstance(i, dict)]
    return "\n".join(parts)


def _sha(rec):
    return hashlib.sha256(json.dumps(rec, sort_keys=True, ensure_ascii=False)
                          .encode()).hexdigest()


@pytest.mark.parametrize("slug", sorted(RULED))
def test_the_capsule_paragraph_is_the_ruled_one(slug):
    P = _load("products.json")
    assert C.capsule_kind(slug, P[slug]) == RULED[slug]
    assert C.capsule_for(slug, P[slug])["text"] == C.CAPSULE_COPY[RULED[slug]]["text"]


@pytest.mark.parametrize("slug", sorted(RULED))
def test_the_catalogue_text_states_the_ruled_capsule_and_never_the_other(slug):
    text = _reader_text(_load("products.json")[slug])
    for line in PROSE[slug]:
        assert line in text, slug
    assert not SAYS[OTHER[RULED[slug]]].search(text), (slug, SAYS[OTHER[RULED[slug]]]
                                                       .findall(text))


@pytest.mark.parametrize("slug", sorted(RULED))
def test_the_corrections_replay_source_agrees(slug):
    """products-manual-corrections.json is replayed over the catalogue on every rebuild."""
    corr = _load("products-manual-corrections.json").get(slug) or {}
    text = _reader_text(corr)
    assert not SAYS[OTHER[RULED[slug]]].search(text), slug
    if corr.get("description"):
        assert corr["description"] == _load("products.json")[slug]["description"], slug


def test_the_replay_keeps_the_new_wording():
    """The real replay, scripts/apply_enrichment.apply_corrections, on the catalogue."""
    from scripts.apply_enrichment import apply_corrections
    P = _load("products.json")
    apply_corrections(P, _load("products-manual-corrections.json"))
    for slug in RULED:
        text = _reader_text(P[slug])
        for line in PROSE[slug]:
            assert line in text, slug
        assert not SAYS[OTHER[RULED[slug]]].search(text), slug


def test_spleen_supports_enrichment_source_no_longer_says_enteric():
    """Spleen Support's description is not pinned in the corrections file, so a rebuild takes
    it from products-enrich-clean.json. That source is fixed too."""
    from scripts.apply_enrichment import _clean_desc
    desc = _clean_desc(_load("products-enrich-clean.json")["spleen-support"]["description"])
    assert "One pullulan vegicap of Spleen support provides:" in desc
    assert not SAYS["drcaps"].search(desc)


@pytest.mark.parametrize("fname", sorted(UNTOUCHED))
def test_glutathione_longevity_and_transform_are_unchanged(fname):
    recs = _load(fname)
    for slug, sha in UNTOUCHED[fname].items():
        assert (_sha(recs[slug]) if slug in recs else None) == sha, (fname, slug)


def test_glutathione_longevity_and_transform_keep_their_capsule_paragraph():
    P = _load("products.json")
    for slug, kind in UNTOUCHED_KIND.items():
        assert C.capsule_kind(slug, P[slug]) == kind, slug


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    monkeypatch.setattr(a, "_product_card",
                        lambda p: {"description": "", "ingredients": [], "benefits": []})
    monkeypatch.setattr(a, "_product_how", lambda p: "")
    return a


@pytest.mark.parametrize("slug", sorted(RULED))
def test_the_page_data_states_the_ruled_capsule_only(appmod, slug):
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["ingredients"]["body"]["capsule"]["text"] == C.CAPSULE_COPY[RULED[slug]]["text"]
    # The paragraph is checked above. Everything else on the page must not name the other
    # capsule. The DRcaps paragraph itself says "enteric", so it is left out of this scan.
    rest = dict(d)
    rest["sections"] = [dict(s, body=({k: v for k, v in s["body"].items() if k != "capsule"}
                                      if isinstance(s.get("body"), dict) else s.get("body")))
                        for s in d["sections"] if s["id"] not in ("related", "synergists")]
    text = "\n".join(_strings(rest["sections"]))
    for line in PROSE[slug]:
        assert line in text, slug
    assert not SAYS[OTHER[RULED[slug]]].search(text), slug


def test_vitreous_vitality_is_enteric_by_the_protease_rule():
    """Glen 2026-12-31: "keep 'a formula with proteases stays enteric' as a rule".
    Bromelain 80 mg is a protease. Only the capsule paragraph moves: its description and
    directions name no capsule material."""
    from dashboard import capsule_copy as cc
    assert cc.capsule_kind("vitreous-vitality") == "drcaps"
    rec = json.load(open(os.path.join(ROOT, "data", "products.json"), encoding="utf-8"))["products"]["vitreous-vitality"]
    text = json.dumps(rec).lower()
    assert "pullulan" not in text and "enteric" not in text
