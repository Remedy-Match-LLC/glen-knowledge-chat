"""Scar Silk's caution moves from the label to the store page.

Glen approved the caution on 2026-10-09 and the move on 2026-10-15 (production spec
production/05 Formulations/_store-updates/2026-10-15-scar-silk-caution.md). It is not
pinned. Glen then said yes to the chatbot carrying it (the spec's addendum, 2026-10-15), so
it opts in with chat_caution and the bot block carries the warning alone, word for word.
"""
import copy
import importlib
import json

import pytest

import app
from tests.card_1452_stop_sentence import card_1452

# Glen "approve", communication tab, 2026-10-30 (communication/drafts/
# 2026-10-30-product-cautions/cautions.md). It replaced the 2026-10-21 caution.
APPROVED = (
    "This formula contains enzymes that may increase the risk of bleeding. Do not use if you "
    "have a bleeding disorder or a history of bleeding. Avoid use with a fresh or bleeding "
    "wound. Also avoid use during menses or pregnancy, or while nursing. Stop 1 to 2 weeks "
    "before surgery or dental work. Resume only when your surgeon approves. Do not combine "
    "with a blood thinner or daily aspirin unless your physician approves. Do not take with "
    "Lipid Zyme unless your physician approves. Avoid use if you are allergic to pineapple. "
    "Ask your pharmacist if you take any prescription medicine. If you receive eye "
    "injections, tell your eye doctor that you take this. Stop use and seek care at once if "
    "you notice unusual bleeding or black stools. Stop use and seek care if you notice dark "
    "urine or yellow skin.")
APPROVED = card_1452(APPROVED)   # card #1452
# Glen "approve", communication tab, 2026-10-31 (communication/drafts/2026-10-31-page-fixes/
# changes.md): the same two sentences as the description, which match the label.
DIRECTIONS = ("Take 1 vegicap a day between meals, or as guided. Up to 3 vegicaps a day may "
              "be used, or as guided.")
PRODUCTS = json.load(open("data/products.json"))["products"]
CORRECTIONS = json.load(open("data/products-manual-corrections.json"))


def test_the_warning_is_the_approved_text_in_both_files():
    assert PRODUCTS["scar-silk"]["warning"] == APPROVED
    assert CORRECTIONS["scar-silk"]["warning"] == APPROVED


def _no_duplicate_keys(pairs):
    keys = [k for k, _ in pairs]
    assert len(keys) == len(set(keys)), [k for k in keys if keys.count(k) > 1]
    return dict(pairs)


def test_neither_file_holds_a_second_scar_silk_entry():
    # Review round 2: json.load keeps only the last of a repeated key.
    for path in ("data/products.json", "data/products-manual-corrections.json"):
        json.load(open(path), object_pairs_hook=_no_duplicate_keys)


def test_no_other_field_already_carries_the_caution():
    # The page could show it twice if the description or intro held it too.
    p = PRODUCTS["scar-silk"]
    for field in ("description", "intro", "panel_note", "directions"):
        assert APPROVED not in (p.get(field) or ""), field


def test_only_the_caution_and_the_directions_reach_the_chatbot():
    # Addendum 2 (Glen "yes", 2026-10-15): the label directions, pinned alone.
    for record in (PRODUCTS["scar-silk"], CORRECTIONS["scar-silk"]):
        assert record["chat_caution"] is True
        assert record["directions"] == DIRECTIONS
        # The page copy is pinned too since 2026-10-30 (Glen "approve", communication tab).
        assert record["copy_pinned"] == ["directions", "intro", "description", "research",
                                         "benefits"]


def test_the_page_gives_the_directions(appmod):
    d = appmod.app.test_client().get("/begin/product-page-data/scar-silk").get_json()
    # Suggested use on the page reads the What's inside section (review round 1).
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["ingredients"]["body"]["directions"] == DIRECTIONS


def test_a_rebuild_keeps_the_caution_and_the_real_source():
    from scripts.apply_enrichment import apply_corrections
    products = copy.deepcopy(PRODUCTS)
    products["scar-silk"].pop("warning")
    products["scar-silk"].pop("chat_caution")
    apply_corrections(products, copy.deepcopy(CORRECTIONS))
    assert products["scar-silk"]["warning"] == APPROVED
    assert products["scar-silk"]["chat_caution"] is True
    assert products["scar-silk"]["ingredients_source"] == "db-formulations-2026-06-25"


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


def test_the_page_carries_the_caution_once(appmod):
    d = appmod.app.test_client().get("/begin/product-page-data/scar-silk").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["caution"]["body"] == APPROVED
    assert json.dumps(d).count(APPROVED) == 1


def _link(name):
    return app._CAUTION_LINK_LINE.format(name=name, where=app._CAUTION_LINK_WHERE)


# A caution question now gets the link (2026-10-24); the copy path runs on these.
@pytest.mark.parametrize("q", ["What is Scar Silk?", "How much Scar Silk should I take?",
                               "Tell me about Scar Silk."])
def test_the_chatbot_carries_the_directions_and_the_caution_once(q):
    b = app.named_product_facts_block(q)
    section = b[b.index("### Scar Silk"):]
    # The approved description since 2026-10-30; before it the block said none was approved.
    assert section.split("\n") == [
        "### Scar Silk", f"Page: {app._catalog_page_url('scar-silk')}",
        *PRODUCTS["scar-silk"]["description"].split("\n"),
        f"Directions: {DIRECTIONS}",
        app._AS_GUIDED_RULE.format(name='Scar Silk'),
        app._PINNED_DOSE_RULE.format(name="Scar Silk", example=""),
        app._CAUTION_COPY_REMINDER, f"Caution: {APPROVED}",
        # The stay line after the caution and the closing reminder (cautionadd, 2026-10-21).
        app._CAUTION_STAY_LINE, "", app._CAUTION_CLOSING_REMINDER]
    assert b.count(APPROVED) == 1
    assert app._ONE_CAUTION_RULE in b
    # The sleep products' example could forbid two at once, which up to 3 a day allows.
    assert "two capsules at one time" not in b


@pytest.mark.parametrize("q", ["Is Scar Silk safe?",
                               "Is Scar Silk safe if I take a blood thinner?"])
def test_a_caution_question_gets_the_directions_and_the_link(q):
    # Glen, 2026-10-24: a question that touches the caution gets a link, never a copy.
    b = app.named_product_facts_block(q)
    section = b[b.index("### Scar Silk"):]
    assert section.split("\n") == [
        "### Scar Silk", f"Page: {app._catalog_page_url('scar-silk')}",
        *PRODUCTS["scar-silk"]["description"].split("\n"),
        f"Directions: {DIRECTIONS}",
        app._AS_GUIDED_RULE.format(name='Scar Silk'),
        # A linked caution is not given, so the dose rule asks only for those given here.
        app._PINNED_DOSE_RULE.format(name="Scar Silk", example="").replace(
            "copy every caution in full,", "copy in full every caution given here,"),
        _link("Scar Silk")]
    # Checked apart from the constant, so a replace that stops matching fails here.
    assert "copy in full every caution given here," in section
    assert "copy every caution in full" not in section
    assert b.count(APPROVED) == 0 and app._ONE_CAUTION_RULE not in b
    assert app._CAUTION_STAY_LINE not in b and app._CAUTION_CLOSING_REMINDER not in b


def test_the_gated_note_names_the_product_page_not_the_label():
    # Labels carry no cautions (Glen, 2026-10-15), so the caution is read back as the
    # product page's (Glen "yes", 2026-10-15). Directions keep the label wording.
    assert "label caution" not in app._GATED_FACTS_NOTE.lower()
    assert '"The caution on the product page is ..."' in app._GATED_FACTS_NOTE
    assert '"The label directions are ..."' in app._GATED_FACTS_NOTE


def test_a_gated_answer_gets_the_product_page_wording():
    # A caution question now gets the link (2026-10-24); the copy path runs on this one.
    b = app.named_product_facts_block("What is Scar Silk?", gated=True)
    assert app._GATED_FACTS_NOTE in b and b.count(APPROVED) == 1
    assert '"The caution on the product page for <product name> is:"' in b


def test_a_gated_caution_question_gets_the_link():
    # Glen, 2026-10-24: gated too, the caution question points to the caution.
    b = app.named_product_facts_block("Is Scar Silk safe if I take a blood thinner?", gated=True)
    assert app._GATED_FACTS_NOTE in b and b.count(APPROVED) == 0
    assert b.count(_link("Scar Silk")) == 1


def test_lowercase_scar_silk_without_a_cue_is_a_known_gap():
    # Lowercase names match only with a product cue unless listed as case-free. The spec
    # changes nothing else, so "is scar silk safe?" gets no block. Pinned here so a change
    # is a decision, not an accident.
    assert "### Scar Silk" not in app.named_product_facts_block("is scar silk safe?")


def test_a_gated_answer_does_not_describe_it_from_the_snippets():
    # Review round 3: a gated answer reads back this text only. Since 2026-10-30 that text is
    # the approved description, so neither "no description" line appears.
    b = app.named_product_facts_block("What is Scar Silk?", gated=True)
    assert PRODUCTS["scar-silk"]["description"] in b
    assert app._NO_DESCRIPTION_GATED.format(name="Scar Silk") not in b
    assert app._NO_DESCRIPTION.format(name="Scar Silk") not in b
