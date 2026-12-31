""""Does X contain <ingredient>?" names X; "Does X include diet?" names nothing.

Matcher measurement, 2026-12-31: "Does Perfect Skin contain ginkgo?" has five words and
three capitals, so _TITLE_CASED read it as Title Cased, and "contain" was no product cue.
Perfect Skin was lost, and with "vinpocetine" the Vinpocetine product answered alone.

Contain-cue review round 3 found the verb alone over-matched ("Does Heart Health include
diet?"). The rule now: after "does", "do" or "did" and the name, a contain verb counts only
when what follows is an ingredient (dashboard/ingredient_words.py). It applies on the
title-cased path and Microbiome's strict path.
"""
import time

import pytest

import app

PRODUCTS = app._PRODUCTS["products"]


def spans(q, products=None):
    return app._named_product_spans(q, PRODUCTS if products is None else products)


# Round 3's false positives, and more of the same kind: not substances.
ROUND_3_FALSE_POSITIVES = [
    "Does Muscle Mass include water?",
    "Does Muscle Mass have limits?",
    "Does Heart Health include diet?",
    "Does Heart Health have a cure?",
    "Does Heart Health include exercise?",
    "Does Night Vision have limits?",
    "Does Spleen Support include rest?",
    "Does Vein Support include compression?",
    "does microbiome contain bacteria?",
    "Does Microbiome include viruses?",
    "Does Microbiome include the gut?",
]


@pytest.mark.parametrize("q", ROUND_3_FALSE_POSITIVES + [
    # Title Cased, so the contain path decides. In sentence case a capitalised name
    # mid-sentence already names the product, on main too ("Does Heart Health have a role
    # in mood?"), and that is unchanged.
    "Does Heart Health Have A Role In Mood?",
    "Does Heart Health have A Strong Genetic Basis?",
    "Does Perfect Skin have genes?",
    # The something/nothing guard was removed: neither word is an ingredient.
    "Does Heart Health have something?",
    "Does Heart Health have nothing?",
    "How Does Rescue Have Anything To Do With It?",
    "Does Your Microbiome Have Fungi?",
    "Does Heart Health Contain The Microbiome?",
    "Does Heart Health Include The Liver?",
    "does the microbiome contain fungi?",
    "What Foods Support Heart Health?",
])
def test_a_non_substance_names_nothing(q):
    assert spans(q) == {}, q


# Round 3's capitalised-ingredient misses, and the coordinator's positives.
@pytest.mark.parametrize("q,slug", [
    ("Does Perfect Skin contain Biotin?", "perfect-skin"),
    ("Does Perfect Skin contain Vitamin C?", "perfect-skin"),
    ("Does One Step contain Ginkgo?", "one-step"),
    ("Does Perfect Skin Contain ginkgo?", "perfect-skin"),
    ("Does Perfect Skin contain ginkgo?", "perfect-skin"),
    ("Does Perfect Skin contain biotin?", "perfect-skin"),
    ("Does Perfect Skin contain niacin?", "perfect-skin"),
    # Not on Perfect Skin's label, so the answer can be no; "Green Tea Extract" is in the
    # dictionary, and "green tea" counts without its form word.
    ("Does Perfect Skin contain Green Tea?", "perfect-skin"),
    ("Does Muscle Mass contain protein?", "muscle-mass"),
    ("Does Perfect Skin contain gluten?", "perfect-skin"),
    ("Does Heart Health contain dairy?", "heart-health"),
    ("Does Heart Health have any Zinc?", "heart-health"),
    ("Doesn't Perfect Skin contain ginkgo?", "perfect-skin"),
    ("Does         Perfect Skin contain ginkgo?", "perfect-skin"),
    ("Does" + " " * 300 + "Perfect Skin contain ginkgo?", "perfect-skin"),
    ("Does Perfect Skin include Ginkgo or Bilberry?", "perfect-skin"),
    # A full stop inside a number does not end the sentence.
    ("Does Perfect Skin Contain 2.5 Mg Of Biotin?", "perfect-skin"),
    ("Does Perfect Skin Contain\nGinkgo?", "perfect-skin"),
])
def test_an_ingredient_names_the_product(q, slug):
    # Each is Title Cased, so only the contain path can name the product.
    assert app._TITLE_CASED(q), q
    assert slug in spans(q), q


@pytest.mark.parametrize("q", [
    "Is Perfect Skin contain ginkgo?",
    "Can Perfect Skin contain ginkgo?",
    "What Perfect Skin contain ginkgo?",
    "About Perfect Skin contain ginkgo?",
])
def test_only_does_do_did_before_the_name(q):
    assert spans(q) == {}, q


@pytest.mark.parametrize("ingredient", ["vinpocetine", "Vinpocetine"])
@pytest.mark.parametrize("slug", ["muscle-mass", "one-step"])
def test_regression_vinpocetine_no_longer_takes_the_question(slug, ingredient):
    # Before the fix these matched only the Vinpocetine product.
    got = spans(f"Does {PRODUCTS[slug]['name']} contain {ingredient}?")
    assert set(got) == {slug, "vinpocetine"}, got


def _product_named_ingredients():
    # Not Microbiome: a body word as well as a product name, so it names nothing here.
    return sorted(s for s in ("bioavailability-blend", "hydrolyzed-whey", "lcarnosine",
                              "silymarin", "vinpocetine") if s in PRODUCTS)


@pytest.mark.parametrize("cased", [False, True])
@pytest.mark.parametrize("a", sorted(app._VINPOCETINE_EVERYDAY_NAMES))
@pytest.mark.parametrize("b", _product_named_ingredients())
def test_product_a_with_a_product_named_ingredient_matches_a(a, b, cased):
    # Eligibility from the catalog, never from the matcher under test.
    p = PRODUCTS.get(a) or {}
    if p.get("inactive") or not (p.get("copy_pinned") or p.get("chat_caution")):
        pytest.skip(f"{a} is not chat-eligible now")
    bname = PRODUCTS[b]["name"] if cased else PRODUCTS[b]["name"].lower()
    got = spans(f"Does {PRODUCTS[a]['name']} contain {bname}?")
    assert a in got
    if b == "vinpocetine":
        assert b in got


@pytest.mark.parametrize("q", ["Does Microbiome contain PHGG?",
                               "does microbiome include any dairy?",
                               "Does Microbiome have gluten?"])
def test_microbiome_strict_path_takes_an_ingredient(q):
    assert "microbiome" in spans(q)


def test_the_dictionary_reads_the_catalog_passed_in():
    products = dict(PRODUCTS)
    products["test-only-xyz"] = {"name": "Test Only", "inactive": True,
                                 "ingredients": [{"name": "Zyxquat Root Extract"}]}
    q = "Does Perfect Skin contain zyxquat?"
    assert "perfect-skin" not in spans(q)
    assert "perfect-skin" in spans(q, products)


def test_a_blank_line_ends_the_sentence():
    assert spans("Does Perfect Skin Include Diet\n\nGinkgo Is Great.") == {}


def test_two_questions_in_one_message_are_read_apart():
    got = spans("Does Perfect Skin include diet? Does One Step contain Ginkgo?")
    assert "one-step" in got and "perfect-skin" not in got, got


def test_long_runs_of_spaces_stay_fast():
    t = time.perf_counter()
    for q in ["Does Perfect Skin have" + " " * 50000 + "ginkgo?",
              "Does Perfect Skin contain" + " " * 50000 + "a Major Role?",
              "does microbiome contain" + " " * 50000 + "inulin?",
              "does microbiome contain bacteria " * 5000 + "?"]:
        spans(q)
    assert time.perf_counter() - t < 5


def test_lowercase_sentence_start_name_is_unchanged():
    # Out of scope: a lowercase everyday name still needs the existing cue rules.
    assert "perfect-skin" not in spans("does perfect skin contain ginkgo?")


def test_side_effects_still_names_the_product():
    # Not this path: a safety word names a product with a pregnancy line in any case
    # (_PREGNANCY_OR_SAFETY_CUE), on main too. "side effects" is a question about the
    # product, so it is in neither word list.
    assert "heart-health" in spans("Does Heart Health Have Side Effects?")


def test_the_reading_limit_does_not_cut_a_word_into_an_ingredient():
    # "corners" cut at the limit to "corn" must not name an ingredient.
    q = "Does Perfect Skin contain" + " " * 396 + "corners?"
    assert "perfect-skin" not in spans(q)
