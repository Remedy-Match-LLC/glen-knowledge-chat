"""Card 1845 (Glen, 2026-12-31, "Go ahead with it."): two cautions, nothing else.

Macular Wellness Lutein and Macular Wellness Zeaxanthin take the new wording below, word
for word. The "do not take" sentence and the two danshen sentences go.

The card's third ruling, Lycopene's caution on the second Lutein (slug `lutein`, $40), is
held for Glen. Production found Macular Wellness Lutein's newest run (152) has a blank
salvianolic acid B dose, and `lutein` lists the same blank row. Lycopene's caution names
salvianolic acid B, so it does not go on. `lutein`'s warning stays origin/main's: none.

Every other product's warning stays byte-identical to origin/main at c6a14645.

The page checks read through the app's own route, /begin/product-page-data/<slug>.
"""
import hashlib
import importlib
import json
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NEW_WORDING = (
    "Some ingredients in this formula may affect bleeding. Ask your health professional "
    "before use if you take any medicine that thins the blood or prevents clots. Examples are "
    "warfarin (Coumadin, Jantoven), aspirin, clopidogrel (Plavix), ticagrelor (Brilinta), "
    "prasugrel (Effient), apixaban (Eliquis) and rivaroxaban (Xarelto). Ask first too if you "
    "have a heart stent or a bleeding disorder, or are planning surgery. Tell your surgeon or "
    "dentist that you take this formula."
)

EXPECTED = {
    "macular-wellness-lutein": NEW_WORDING,
    "macular-wellness-zeaxanthin": NEW_WORDING,
}

# Every other product's warning on origin/main c6a14645 (2026-12-31): count and the sha256
# of json.dumps({slug: warning}, sort_keys=True, ensure_ascii=False). Change these only
# with a new approved card.
OTHERS = {
    "products.json": (1108, "bf73092761e9f0cecf1e24e1acee8af08e1486df8ba21f566e8a9bfabeb556bd"),
    "products-manual-corrections.json": (
        225, "54fd177b7ede7e5c22ef42186088cb165ebd6b9e7b65250b16eb2a5bfaee0203"),
}


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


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
    secs = [s for s in r.get_json().get("sections") or [] if s.get("id") == "caution"]
    return secs[0]["body"] if secs else ""


def test_the_slugs_are_the_ones_named_on_the_card():
    p = _load("products.json")
    assert p["macular-wellness-lutein"]["name"] == "Macular Wellness Lutein"
    assert p["macular-wellness-zeaxanthin"]["name"] == "Macular Wellness Zeaxanthin"


@pytest.mark.parametrize("slug", sorted(EXPECTED))
def test_the_record_and_its_correction_carry_the_exact_text(slug):
    assert _load("products.json")[slug]["warning"] == EXPECTED[slug]
    assert _load("products-manual-corrections.json")[slug]["warning"] == EXPECTED[slug]


@pytest.mark.parametrize("slug", sorted(EXPECTED))
def test_the_page_serves_the_exact_text(client, slug):
    assert _caution(client, slug) == EXPECTED[slug]


def test_lutein_is_held_and_its_warning_is_origin_mains():
    # origin/main c6a14645: no warning key on the record, no corrections entry beyond its
    # pinned description. Held for Glen (blank salvianolic acid B dose, run 152).
    p = _load("products.json")["lutein"]
    assert p["name"] == "Lutein" and p["price_cents"] == 4000
    assert "warning" not in p
    corr = _load("products-manual-corrections.json")["lutein"]
    assert set(corr) == {"description"}


def test_the_new_wording_drops_the_danshen_and_do_not_take_sentences():
    assert "danshen" not in NEW_WORDING.lower()
    assert "Do not take" not in NEW_WORDING
    assert "—" not in NEW_WORDING


def test_lutein_ingredients_are_untouched():
    names = [i.get("name") for i in _load("products.json")["lutein"]["ingredients"]]
    assert "Salvianolic Acid B (20%)" in names


@pytest.mark.parametrize("name", sorted(OTHERS))
def test_every_other_warning_is_unchanged(name):
    rows = {k: (v.get("warning") if isinstance(v, dict) else None)
            for k, v in _load(name).items() if k not in EXPECTED and not k.startswith("_")}
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    assert (len(rows), digest) == OTHERS[name]


def _rebuild(tmp_path, monkeypatch, slug, drop_correction):
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    # Strip the caution from the seed, so only the corrections replay can restore it.
    seed = json.load(open(tmp_path / "products.json"))
    seed["products"][slug].pop("warning", None)
    json.dump(seed, open(tmp_path / "products.json", "w"), indent=1, ensure_ascii=False)
    if drop_correction:
        corr = json.load(open(tmp_path / "products-manual-corrections.json"))
        corr[slug] = {k: v for k, v in corr[slug].items() if k not in ("warning", "note_card_1845")}
        if not corr[slug]:
            del corr[slug]
        json.dump(corr, open(tmp_path / "products-manual-corrections.json", "w"), ensure_ascii=False)
    runs = []
    for _ in range(2):
        ae.main()
        runs.append(json.load(open(tmp_path / "products.json"))["products"][slug])
    assert runs[0] == runs[1], "a second rebuild changed the record"
    return runs[1]


@pytest.mark.parametrize("slug", sorted(EXPECTED))
def test_a_rebuild_twice_restores_the_text_and_nothing_else(tmp_path, monkeypatch, slug):
    (tmp_path / "with").mkdir()
    (tmp_path / "without").mkdir()
    out = _rebuild(tmp_path / "with", monkeypatch, slug, drop_correction=False)
    assert out["warning"] == EXPECTED[slug]
    base = _rebuild(tmp_path / "without", monkeypatch, slug, drop_correction=True)
    # The caution entry changes the warning and nothing else: not the ingredient source
    # label, not the stale-page flag (a caution-only entry, scripts/apply_enrichment.py).
    assert {k: v for k, v in out.items() if k != "warning"} == {k: v for k, v in base.items() if k != "warning"}
