"""Bracketed text is a database note and never reaches a reader.

Glen, 2026-12-28: "anything in brackets is strictly removed from a document." FileMaker
ingredient names carry such notes ("Amygdalin, [Laetrile: drug name], B17") and wiki
footnote markers. The FileMaker export is re-imported, so the guard sits where a name is
read (dashboard/products.shown_ingredients, used by the product page, the chat's label
block and the copy prompts) as well as in the source data.

Also: B17 Max and B17 Syntropy opt in to the chat's caution handling (chat_caution).
"""
import json
import os
import re

import pytest

import app
from dashboard import ingredient_content, ingredients
from dashboard.bracket_notes import strip_bracket_notes, strip_footnote_markers
from dashboard.products import shown_ingredients

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LINK = re.compile(r"\[[^\[\]]*\]\([^)]*\)")


def _products():
    with open(os.path.join(ROOT, "data", "products.json")) as f:
        return json.load(f)["products"]


def _names(rows):
    return [r["name"] if isinstance(r, dict) else r for r in rows or []]


# ---- the helpers -------------------------------------------------------------------

@pytest.mark.parametrize("raw, shown", [
    ("Amygdalin, [Laetrile: drug name], B17", "Amygdalin, B17"),
    ("Roman coriander,[3][6] black onion seed[8] and kalonji.[5]",
     "Roman coriander, black onion seed and kalonji."),
    ("cancer bush,[2] balloon pea", "cancer bush, balloon pea"),
    ("common comfrey[2] or true comfrey", "common comfrey or true comfrey"),
    ("ALCAR (Acetyl L-Carnitine) [HYGROSCOPIC]", "ALCAR (Acetyl L-Carnitine)"),
    ("Vitamin D3 5,000 IU", "Vitamin D3 5,000 IU"),          # no bracket: untouched
])
def test_a_bracketed_note_leaves_an_ingredient_name(raw, shown):
    assert strip_bracket_notes(raw) == shown


def test_a_footnote_marker_leaves_prose_and_a_link_stays():
    text = "a herb [1][4]. The matter[1]. See the [Bluetooth version](/begin/product/x)."
    assert strip_footnote_markers(text) == (
        "a herb. The matter. See the [Bluetooth version](/begin/product/x).")


# ---- every product, as a reader sees its ingredients -------------------------------

def test_no_reader_facing_ingredient_name_holds_a_bracket():
    bad = [(slug, n) for slug, p in _products().items()
           for n in _names(shown_ingredients(p.get("ingredients") or []))
           if "[" in str(n) or "]" in str(n)]
    assert bad == []


@pytest.fixture
def page(monkeypatch):
    app.app.config["TESTING"] = True
    monkeypatch.setattr(app, "_product_card",
                        lambda p: {"description": "", "ingredients": [], "benefits": []})
    monkeypatch.setattr(app, "_product_how", lambda p: "")
    return lambda slug: app.app.test_client().get(
        f"/begin/product-page-data/{slug}").get_json()


def _page_ingredients(page, slug):
    secs = {s["id"]: s for s in page(slug)["sections"]}
    return secs["ingredients"]["body"]["ingredients"]


# The five active products whose names held brackets on origin/main, 2026-12-30.
_EXPECTED = {
    "rise--shine": ("Amygdalin, B17", "amygdalin-laetrile-drug-name-b17"),
    "vital-energy-be": ("Amygdalin, B17", "amygdalin-laetrile-drug-name-b17"),
    "immune-modulation": (
        "Black Cumin Seed, black caraway, black seed, black cumin, fennel flower, nigella, "
        "nutmeg flower, Roman coriander, black onion seed and kalonji.",
        "black-cumin-seed-black-caraway-black-see"),
    "candida-cleanse": (
        'Sutherlandia, cancer bush, balloon pea, sutherlandia, phetola ("it changes") in '
        'seTswana, and insiswa ("the one that drives away the darkness") in isiZulu',
        "sutherlandia-cancer-bush-2-balloon-pea-s"),
    "dental-regen-powder": (
        "Comfrey, common comfrey or true comfrey. Other English names include boneset, "
        "knitbone, consound, and slippery-root",
        "comfrey-common-comfrey-2-or-true-comfrey"),
}


@pytest.mark.parametrize("slug", sorted(_EXPECTED))
def test_the_product_page_shows_the_clean_name_and_keeps_its_ingredient_page(page, slug):
    name, ing_slug = _EXPECTED[slug]
    rows = [r for r in _page_ingredients(page, slug) if r["name"] == name]
    assert len(rows) == 1, _names(_page_ingredients(page, slug))
    # The link still reaches the ingredient page built under the stored name.
    assert rows[0]["slug"] == ing_slug
    assert ingredients.resolve(ing_slug)["name"] == name
    assert not any("[" in n or "]" in n for n in _names(_page_ingredients(page, slug)))


def test_the_amygdalin_record_is_found_by_its_clean_name():
    want = "Vitamin B17: Amygdalin 98% (Prunus amygdalus)"
    assert ingredient_content.get("Amygdalin, B17")["label_form"] == want
    assert ingredient_content.get("Amygdalin, [Laetrile: drug name], B17")["label_form"] == want


def test_b17_max_and_breast_support_amygdalin_lines_are_unchanged():
    p = _products()
    assert {"name": "Amygdalin 98% (Prunus armeniaca) (semen)", "dose": "450 mg"} in \
        p["b17-max"]["ingredients"]
    assert {"name": "Vitamin B17: Amygdalin", "dose": "100 mg"} in \
        p["breast-support"]["ingredients"]


# ---- descriptions and learn pages ---------------------------------------------------

def test_no_active_description_holds_a_bracket_that_is_not_a_link():
    bad = []
    for slug, p in _products().items():
        if p.get("inactive"):
            continue
        rest = _LINK.sub("", p.get("description") or "")
        if "[" in rest or "]" in rest:
            bad.append(slug)
    assert bad == []


def test_the_scanner_description_keeps_its_link():
    d = _products()["bioenergetic-wellness-scanner-usb"]["description"]
    assert "[Bluetooth version](/begin/product/" in d


def test_learn_markdown_links_still_reach_the_learn_page():
    app.app.config["TESTING"] = True
    client = app.app.test_client()
    checked = 0
    for slug, p in _products().items():
        md = p.get("learn_markdown") or ""
        if (p.get("inactive") or not _LINK.search(md)
                or "research" not in (p.get("copy_pinned") or [])
                or "learn" in (p.get("page_text") or {})):
            continue
        got = client.get(f"/begin/learn-data/{slug}").get_json()
        assert got["markdown"] == md, slug
        checked += 1
    assert checked >= 1


# ---- chat caution opt-in ------------------------------------------------------------

@pytest.mark.parametrize("slug", ["b17-max", "b17-syntropy"])
def test_the_b17_products_opt_in_to_the_chat_caution(slug):
    assert _products()[slug].get("chat_caution") is True


def test_the_biofield_writer_gets_no_bracketed_ingredient_name():
    from dashboard import biofield_narrative as bn
    bad = [(slug, n) for slug, p in _products().items()
           for n in _names(bn._trusted_ingredients(p))
           if "[" in str(n) or "]" in str(n)]
    assert bad == []


# ---- round 2 (outside review, 2026-12-30) -------------------------------------------

@pytest.mark.parametrize("text", [
    "See the [details][1] here.",                          # reference link
    "[1]: https://example.org/paper",                      # reference definition
    "Text.\n[2]: https://example.org/b",                   # definition on a later line
    "A [link](https://example.org/x[1]) here.",            # marker inside a destination
    "A note (see table[3]) here.",                         # inside parentheses
    "[3] Smith J. Paper. 2019.",                           # a reference-list line
    "As shown [2](https://example.org/b) here.",           # a numbered inline link
])
def test_a_footnote_strip_leaves_markdown_reference_syntax_alone(text):
    assert strip_footnote_markers(text) == text


def test_a_mid_line_marker_before_a_colon_still_goes():
    assert strip_footnote_markers("The finding[1]: more.") == "The finding: more."


@pytest.mark.parametrize("raw, shown", [
    ("Herb [internal [source] note]", "Herb"),
    ("Herb [a [b [c]] d], Root", "Herb, Root"),
    ("Amygdalin, [Laetrile: drug name], B17", "Amygdalin, B17"),
])
def test_nested_brackets_go_whole(raw, shown):
    assert strip_bracket_notes(raw) == shown


@pytest.mark.parametrize("raw", [
    "Herb [internal [source] note]", "Amygdalin, [Laetrile: drug name], B17",
    "Roman coriander,[3][6] black onion seed[8] and kalonji.[5]", "a ] stray [ bracket",
    "x [unclosed", "Plain name",
])
def test_cleaning_twice_is_cleaning_once(raw):
    assert strip_bracket_notes(strip_bracket_notes(raw)) == strip_bracket_notes(raw)


def test_the_biofield_writer_cleans_a_string_row_too():
    from dashboard import biofield_narrative as bn
    rows = bn._trusted_ingredients({"ingredients": ["Herb [internal note]",
                                                    {"name": "Root [x]", "dose": "5 mg"}]})
    assert _names(rows) == ["Herb", "Root"]


# ---- quercetin-dihydrate: two sentences deleted (2026-12-30) -------------------------
# One is curcumin's history misattributed to quercetin; the other is a treatment claim.
_QUERCETIN_GONE = (
    "The chemical structure of quercetin was identified in 1910 by Milobedzka and Lampe",
    "revealing its potential in treating approximately 80 diseases",
    # Third sentence, and the batch below (2026-12-30): dates, cut-off sentences and a
    # treatment claim, deleted whole. Silymarin loses only its date clause.
    "Its discovery dates back to 1815 when Vogel and Pelletier",
    "UTI Treatment:",
    "making it a subject of significant scientific interest",
    "potential in treating various neurological and metabolic disorders",
    "Fulvic acid was first isolated in 1919",
    "It was first identified in 1936 by George Wald",
    "Its discovery dates back to 1910 when it was first isolated from tomatoes",
    "First discovered in 1959",
)
_TRIMMED = ("quercetin-dihydrate", "dmannose-syntropy", "alcar", "fulvic-acid", "lutein",
            "lycopene", "silymarin")


def test_the_two_quercetin_sentences_reach_no_reader():
    for slug, p in _products().items():
        for field in ("description", "intro", "learn_markdown", "how_it_works"):
            text = p.get(field) or ""
            assert not any(s in text for s in _QUERCETIN_GONE), (slug, field)
    # Nor the sources apply_enrichment replays from.
    for name in ("products-enrich-clean.json", "products-manual-corrections.json"):
        with open(os.path.join(ROOT, "data", name), encoding="utf-8") as f:
            raw = json.dumps(json.load(f), ensure_ascii=False)
        assert not any(s in raw for s in _QUERCETIN_GONE), name


def test_a_reapply_of_the_enrichment_does_not_restore_them(tmp_path, monkeypatch):
    import shutil
    import sys
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    runs = []
    for _ in range(2):
        ae.main()
        with open(tmp_path / "products.json", encoding="utf-8") as f:
            runs.append(json.load(f)["products"])
    for slug in _TRIMMED:
        want = _products()[slug]["description"]
        assert runs[0][slug]["description"] == runs[1][slug]["description"] == want, slug
        assert not any(s in want for s in _QUERCETIN_GONE), slug


def test_silymarin_keeps_its_sentence_without_the_date():
    d = _products()["silymarin"]["description"]
    assert ("Silybin was identified as the first member of a new family of natural compounds "
            "called flavonolignans") in d


# ---- round 3 (blind review of c87b60fc, 2026-12-30) ---------------------------------

def _approved_page_data(monkeypatch, tmp_path, slug, research=None):
    import sqlite3
    from dashboard import ingredient_pages as ip
    db = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    monkeypatch.setattr(app, "_active_membership_for_email", lambda e: {"ok": True})
    monkeypatch.setattr(app, "INGREDIENT_PAGES_PAID_ONLY", True, raising=False)
    monkeypatch.setattr(app, "get_authenticated_user", lambda req: {"email": "paid@x.com"})
    monkeypatch.setattr(ingredients, "research_studies", research or (lambda name, k=12: []))
    with sqlite3.connect(db) as cx:
        ip.init_table(cx)
        ip.upsert_section(cx, slug, "what_it_is", "Hello.")
        ip.set_state(cx, slug, "approved", by="glen")
    return app.app.test_client().get(f"/begin/ingredient-page-data/{slug}").get_json()


@pytest.mark.parametrize("slug, product", [
    ("sutherlandia-cancer-bush-2-balloon-pea-s", "candida-cleanse"),
    ("comfrey-common-comfrey-2-or-true-comfrey", "dental-regen-powder"),
])
def test_an_ingredient_page_under_its_old_address_still_lists_its_product(
        monkeypatch, tmp_path, slug, product):
    body = _approved_page_data(monkeypatch, tmp_path, slug)
    assert product in [f["slug"] for f in body["formulations"]]
    assert "[" not in body["name"]


def test_the_ingredient_details_panel_shows_no_bracket(monkeypatch, tmp_path):
    slug = next(s for s, n in ingredients._name_index().items() if n.startswith("Chalcones:"))
    body = _approved_page_data(monkeypatch, tmp_path, slug)
    shown = json.dumps(body["fmp"], ensure_ascii=False)
    assert body["fmp"] and "[" not in shown and "]" not in shown


def test_the_old_amygdalin_address_resolves_after_a_reapply(tmp_path, monkeypatch):
    """apply_enrichment rewrites the two Amygdalin rows without page_slug (it did so on
    origin/main too). The old address must still resolve, from the FileMaker record."""
    import shutil
    import sys
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    ae.main()
    with open(tmp_path / "products.json", encoding="utf-8") as f:
        rebuilt = json.load(f)["products"]
    assert not any(isinstance(i, dict) and i.get("page_slug")
                   for s in ("rise--shine", "vital-energy-be")
                   for i in rebuilt[s]["ingredients"])
    from pathlib import Path
    monkeypatch.setattr(ingredients, "_PRODUCTS", Path(tmp_path / "products.json"))
    ingredients._name_index.cache_clear()
    try:
        info = ingredients.resolve("amygdalin-laetrile-drug-name-b17")
        assert info and info["name"] == "Amygdalin, B17"
    finally:
        ingredients._name_index.cache_clear()


def test_the_fmp_amygdalin_record_is_as_on_origin_main():
    with open(os.path.join(ROOT, "data", "fmp-ingredient-content.json"), encoding="utf-8") as f:
        rec = json.load(f)["ingredients"]["amygdalin laetrile drug name b17"]
    assert rec["name"] == "Amygdalin, [Laetrile: drug name], B17"


def test_apply_enrichment_clean_desc_strips_markers_and_keeps_links():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import apply_enrichment as ae
    got = ae._clean_desc("A herb [1][4]. See the [Bluetooth version](/begin/product/x) "
                         "and [details][2].")
    assert got == "A herb. See the [Bluetooth version](/begin/product/x) and [details][2]."


@pytest.mark.parametrize("raw, shown", [
    ("[HYGROSCOPIC]", "HYGROSCOPIC"),
    ("[Laetrile [drug name]]", "Laetrile drug name"),
    ("[ , ]", "[ , ]"),
])
def test_a_name_that_is_all_bracket_keeps_its_text(raw, shown):
    assert strip_bracket_notes(raw) == shown


@pytest.mark.parametrize("text, want", [
    ("An aside (unclosed. Later a claim[1]. End.", "An aside (unclosed. Later a claim. End."),
    ("Line one (open\nLine two herb[2].", "Line one (open\nLine two herb."),
    ("Inside (table[3]) and outside[4].", "Inside (table[3]) and outside."),
])
def test_an_unclosed_paren_does_not_hide_a_later_marker(text, want):
    assert strip_footnote_markers(text) == want


def test_propose_meaning_sends_clean_ingredient_names():
    from dashboard import biofield_meanings as bm
    sent = {}

    class _Msgs:
        def create(self, **kw):
            sent["user"] = kw["messages"][0]["content"]
            raise RuntimeError("stop")

    class _Client:
        messages = _Msgs()

    bm.propose_meaning({"slug": "x", "name": "X",
                        "ingredients": ["Herb [internal note]", {"name": "Root [y]"}]}, _Client())
    line = next(l for l in sent["user"].splitlines() if l.startswith("Key ingredients:"))
    assert line == "Key ingredients: Herb, Root"


# ---- deletion-only, checked against origin/main (outside review, 2026-12-30) ---------
# Each entry is a literal string removed from origin/main's text, or a literal swap. The
# expected text is built from this list and origin/main, never from the edited file.
_DELETIONS = {
    "quercetin-dihydrate": [
        (" Its discovery dates back to 1815 when Vogel and Pelletier isolated a \"yellow "
         "colouring-matter\" from plant sources.", ""),
        (" The chemical structure of quercetin was identified in 1910 by Milobedzka and Lampe "
         "as diferuloylmethane.", ""),
        (" Since its discovery, quercetin has been the subject of extensive research, revealing "
         "its potential in treating approximately 80 diseases.", "")],
    "dmannose-syntropy": [
        (" UTI Treatment: It is also used as a natural remedy to treat UTIs by helping to "
         "eliminate...", "")],
    "alcar": [
        (" Over the years, extensive research has uncovered ALCAR's potential in treating "
         "various neurological and metabolic disorders, making it a...", "")],
    "fulvic-acid": [
        (" Fulvic acid was first isolated in 1919 and its chemical constitution was established "
         "through laboratory syntheses in 1882 and 1894.", "")],
    "lutein": [
        (" It was first identified in 1936 by George Wald, who analyzed the macular pigment in "
         "the human retina and recognized lutein and zeaxanthin as key components .", "")],
    "lycopene": [
        (" Its discovery dates back to 1910 when it was first isolated from tomatoes, but its "
         "importance in human health wasn't fully recognized until the late 20th century.", "")],
    "silymarin": [
        (" First discovered in 1959, silybin was identified", " Silybin was identified")],
}


# The oracle is main as it stood BEFORE #2511 merged. Reading live origin/main made the
# test compare the merged text with itself and fail on every branch once #2511 landed.
# CI's shallow checkout lacks this commit, so there it skips, as it did with origin/main.
_ORACLE_BASE = "a3388b35e019d669eedef6401b91bdacbd8cc64e"


def _origin_main(name):
    import subprocess
    try:
        out = subprocess.run(["git", "show", f"{_ORACLE_BASE}:data/{name}"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
    except Exception:
        pytest.skip("oracle base commit not available")
    d = json.loads(out)
    return d.get("products", d)


def _footnoted(text):
    """origin/main's products.json already had its footnote markers removed on this
    branch; strip them the same way so the oracle compares like with like."""
    return strip_footnote_markers(text)


def _expected(slug):
    text = _footnoted(_origin_main("products.json")[slug]["description"])
    for old, new in _DELETIONS[slug]:
        assert text.count(old) == 1, (slug, old)
        text = text.replace(old, new)
    return text


@pytest.mark.parametrize("slug", sorted(_DELETIONS))
def test_each_description_is_origin_main_minus_the_listed_sentences(slug):
    want = _expected(slug)
    assert _products()[slug]["description"] == want
    with open(os.path.join(ROOT, "data", "products-manual-corrections.json"),
              encoding="utf-8") as f:
        assert json.load(f)[slug]["description"] == want


@pytest.mark.parametrize("slug", sorted(_DELETIONS))
def test_a_pin_holds_the_description_and_nothing_new(slug):
    with open(os.path.join(ROOT, "data", "products-manual-corrections.json"),
              encoding="utf-8") as f:
        pin = json.load(f)[slug]
    base = _origin_main("products-manual-corrections.json").get(slug) or {}
    # Only the description is new; anything else in the entry is origin/main's, unchanged.
    assert {k: v for k, v in pin.items() if k != "description"} == \
        {k: v for k, v in base.items() if k != "description"}


# price_cents is not this test's concern: card 1887 moved the Pure Powders to $50.
_NOT_COMPARED = ("description", "price_cents")
from dashboard.pure_powders import PURE_POWDER_SLUGS as _PURE  # noqa: E402


@pytest.mark.parametrize("slug", sorted(_DELETIONS))
def test_every_other_field_is_origin_mains(slug):
    now, base = _products()[slug], _origin_main("products.json")[slug]
    assert now["price_cents"] == (5000 if slug in _PURE else base["price_cents"]), slug
    assert {k: v for k, v in now.items() if k not in _NOT_COMPARED} == \
        {k: v for k, v in base.items() if k not in _NOT_COMPARED}


def _reapply(tmp_path, monkeypatch, files):
    import shutil
    import sys
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        dst = tmp_path / name
        if name in files:
            dst.write_text(files[name], encoding="utf-8")
        else:
            shutil.copy(os.path.join(ROOT, "data", name), dst)
        monkeypatch.setattr(ae, attr, str(dst))
    ae.main()
    with open(tmp_path / "products.json", encoding="utf-8") as f:
        return json.load(f)["products"]


def test_a_reapply_changes_only_the_description_against_origin_main(tmp_path, monkeypatch):
    """A re-apply rewrites some of these fields on origin/main too (D-Mannose's ingredients
    and source tag come from the enrichment file). So the oracle is origin/main's own
    re-apply: with the pins, every other field of the seven must come out the same."""
    import subprocess
    mains = {}
    for name in ("products.json", "products-enrich-clean.json",
                 "products-manual-corrections.json"):
        try:
            mains[name] = subprocess.run(["git", "show", f"{_ORACLE_BASE}:data/{name}"], cwd=ROOT,
                                         capture_output=True, text=True, check=True).stdout
        except Exception:
            pytest.skip("oracle base commit not available")
    (tmp_path / "main").mkdir()
    (tmp_path / "branch").mkdir()
    base = _reapply(tmp_path / "main", monkeypatch, mains)
    ours = _reapply(tmp_path / "branch", monkeypatch, {})
    for slug in _DELETIONS:
        assert {k: v for k, v in ours[slug].items() if k not in _NOT_COMPARED} == \
            {k: v for k, v in base[slug].items() if k not in _NOT_COMPARED}, slug
        assert ours[slug]["description"] == _expected(slug), slug
