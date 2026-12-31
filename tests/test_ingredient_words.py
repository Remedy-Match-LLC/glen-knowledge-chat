"""One test per word in dashboard/ingredient_words.py's two lists.

The rule: a substance is something a bottle could contain, so "Does Muscle Mass contain
protein?" asks about the product. A non-substance is about the body or the question, so
"Does Microbiome include the gut?" does not. Add a word, and its test comes with it.
"""
import pytest

import app
from dashboard import ingredient_words as iw

PRODUCTS = app._PRODUCTS["products"]


@pytest.mark.parametrize("word", sorted(iw.SUBSTANCE_WORDS))
def test_a_substance_word_names_the_product(word):
    assert iw.holds_an_ingredient(word, PRODUCTS)
    # Title Cased, so only the contain path can name the product.
    q = f"Does Muscle Mass Contain {word.title()}?"
    assert app._TITLE_CASED(q)
    assert "muscle-mass" in app._named_product_spans(q, PRODUCTS)


@pytest.mark.parametrize("word", sorted(iw.NOT_SUBSTANCES))
def test_a_non_substance_word_names_nothing(word):
    assert not iw.holds_an_ingredient(word, PRODUCTS)
    q = f"Does Muscle Mass Include {word.title()}?"
    assert app._TITLE_CASED(q)
    assert app._named_product_spans(q, PRODUCTS) == {}


@pytest.mark.parametrize("word", sorted(iw.LABEL_FRAGMENTS))
def test_a_label_fragment_names_nothing(word):
    assert not iw.holds_an_ingredient(word, PRODUCTS)
    q = f"Does Muscle Mass Include {word.title()}?"
    assert app._TITLE_CASED(q)
    assert app._named_product_spans(q, PRODUCTS) == {}


@pytest.mark.parametrize("phrase", ["MK-7", "IP6", "Pyridoxal 5-Phosphate", "DIM"])
def test_a_name_with_a_number_or_two_letters_counts(phrase):
    assert iw.holds_an_ingredient(phrase, PRODUCTS)


@pytest.mark.parametrize("phrase", ["green tea", "Ginkgo", "ginkgo leaf", "Vitamin C", "biotin"])
def test_a_form_word_may_be_left_off(phrase):
    assert iw.holds_an_ingredient(phrase, PRODUCTS)


def test_numbers_and_ratios_are_not_names():
    assert not iw.holds_an_ingredient("50 1", PRODUCTS)
    assert not iw.holds_an_ingredient("95", PRODUCTS)


def test_a_trailing_ratio_does_not_hide_the_form_word():
    # "Zyxberry Extract 50:1" is zyxberry: the ratio goes, then the form word.
    products = {"t": {"name": "T", "ingredients": [{"name": "Zyxberry Extract 50:1"}]}}
    assert "zyxberry" in iw.names(products)


def test_a_catalog_edited_in_place_is_read_again(monkeypatch):
    monkeypatch.setattr(iw, "_RECHECK_SECONDS", 0.0)
    products = {"t": {"name": "T", "ingredients": [{"name": "Zyxquat Root Extract"}]}}
    assert iw.holds_an_ingredient("zyxquat", products)
    products["t"]["ingredients"][0] = {"name": "Zyxberry Root Extract"}
    assert iw.holds_an_ingredient("zyxberry", products)
    assert not iw.holds_an_ingredient("zyxquat", products)


def test_a_late_ingredient_in_a_long_sentence_still_counts():
    # 50 words, past the old 40-word cut, inside MAX_CHARS.
    filler = " ".join(["really"] * 50)
    assert iw.holds_an_ingredient(f"{filler} gluten", PRODUCTS)


@pytest.mark.parametrize("code", ["B12", "D3", "B6", "K2"])
def test_a_vitamin_code_in_the_catalog_counts(code):
    products = {"t": {"name": "T", "ingredients": [{"name": code}]}}
    assert iw.holds_an_ingredient(code, products)
    assert "perfect-skin" in app._named_product_spans(
        f"Does Perfect Skin Contain {code}?", dict(PRODUCTS, t=products["t"]))


def test_a_new_catalog_of_the_same_size_is_read_afresh():
    a = {"t": {"name": "T", "ingredients": [{"name": "Zyxquat"}]}}
    assert iw.holds_an_ingredient("zyxquat", a)
    b = {"t": {"name": "T", "ingredients": [{"name": "Zyxberry"}]}}
    assert iw.holds_an_ingredient("zyxberry", b)
    assert not iw.holds_an_ingredient("zyxquat", b)


def test_a_catalog_whose_id_is_reused_is_read_afresh(monkeypatch):
    # A freed catalog's id can go to the next one. Every catalog gets the same id here, so
    # only holding the catalog itself tells the two apart.
    monkeypatch.setattr(iw, "id", lambda o: 1, raising=False)
    a = {"t": {"name": "T", "ingredients": [{"name": "Zyxquat"}]}}
    assert iw.holds_an_ingredient("zyxquat", a)
    b = {"t": {"name": "T", "ingredients": [{"name": "Zyxberry"}]}}
    assert not iw.holds_an_ingredient("zyxquat", b)


def test_the_cache_is_one_entry_replaced_whole():
    # A request must never pair one catalog's key with another's names.
    a = {"t": {"name": "T", "ingredients": [{"name": "Zyxquat"}]}}
    iw.names(a)
    entry = iw._CACHE["entry"]
    assert entry[0] is a and "zyxquat" in entry[4]


def test_signature_and_names_come_from_one_read(monkeypatch):
    # A catalog edited between two reads of it must not be cached under the newer
    # signature with the older names. This catalog changes its label on its second read.
    monkeypatch.setattr(iw, "_RECHECK_SECONDS", 0.0)
    row = {"name": "Zyxquat"}

    class Catalog(dict):
        reads = 0

        def items(self):
            Catalog.reads += 1
            if Catalog.reads == 2:
                row["name"] = "Zyxberry"
            return super().items()

    products = Catalog(t={"name": "T", "ingredients": [row]})
    assert "zyxquat" in iw.names(products)
    assert "zyxberry" in iw.names(products)


def test_a_word_cut_at_the_limit_is_dropped():
    assert not iw.holds_an_ingredient(" " * (iw.MAX_CHARS - 4) + "corners", PRODUCTS)
    assert iw.holds_an_ingredient(" " * (iw.MAX_CHARS - 4) + "corn", PRODUCTS)
