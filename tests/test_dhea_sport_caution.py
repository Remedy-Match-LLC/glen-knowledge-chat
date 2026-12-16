"""DHEA and 7-keto DHEA are prohibited in sport. Glen approved these lines on 31 October 2026,
production tab (production/05 Formulations/_store-updates/2026-10-31-dhea-in-sport.md), for
the app too. Built 15 December 2026."""
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SPORT = "{} prohibited in sport. If you compete in drug-tested sport, do not use this product."
DHEA = SPORT.format("Contains DHEA, which is")
KETO = SPORT.format("Contains 7-keto DHEA, which is")
BOTH = SPORT.format("Contains DHEA and 7-keto DHEA, which are")
# Glen, card #1250, 16 December 2026: page only, never the label.
COMFREY = ("This batch contains comfrey (knitbone). Comfrey contains pyrrolizidine alkaloids, which "
           "can damage the liver. Do not use it if you have liver disease. Stop use and see your "
           "physician if you notice dark urine or yellowing skin or eyes. ")
PREG = " If you are pregnant or breastfeeding, consult your health professional before use."
# Glen, card #1248, 16 December 2026: the store page's warnings, one paragraph a line. No
# comfrey line: every bottle on sale is from the December batch, which has none.
BONE = "\n".join((
    "Do not use if you are pregnant or breastfeeding. Not for anyone under 18. Keep out of reach "
    "of children.",
    "This formula contains DHEA sulfate and pregnenolone, which are hormones, and red clover "
    "isoflavones, which act like estrogen. If you have or have had a hormone-sensitive condition, "
    "such as breast, ovarian or prostate cancer, ask your physician before use. If you take "
    "tamoxifen or an aromatase inhibitor, ask your physician before use.",
    "Berberine can change how the body processes many medicines, including some diabetes "
    "medicines. If you take any medicine or supplement, consult your physician before use.",
    "If you take a blood thinner such as warfarin, consult your physician before use, because "
    "vitamin K affects it.",
    DHEA))
WANT = {
    "bone-builder": BONE,
    "acetaldehyde-detox": "This formula contains vinpocetine, so do not use it if you are pregnant "
                          "or could become pregnant. " + KETO,
    # Approved for the label only while the app redirected it, and for the app if it did not
    # (the spec's last section). It is on sale in the app, with no redirect.
    "dental-regen-powder": COMFREY + KETO,
    "adrenal-syntropy": KETO + PREG,
    "endocrine-restore": BOTH + PREG,
    "endocrine-restore-powder": BOTH + PREG,
    # Glen, card #1249, 16 December 2026.
    "dhea-sulfate-in-terrain-restore": DHEA + PREG,
}
PRODUCTS = json.loads((ROOT / "data/products.json").read_text())["products"]
CORRECTIONS = json.loads((ROOT / "data/products-manual-corrections.json").read_text())


@pytest.mark.parametrize("slug", WANT)
def test_the_record_and_its_correction_carry_the_line(slug):
    for rec in (PRODUCTS[slug], CORRECTIONS[slug]):
        assert rec["warning"] == WANT[slug] and rec["chat_caution"] is True


def test_every_product_that_lists_dhea_carries_a_sport_line():
    lists = {s for s, p in PRODUCTS.items()
             for n in [p.get("name"), *(i.get("name") for i in p.get("ingredients") or [])]
             if any(w in str(n).lower() for w in ("dhea", "dehydroepiandrosterone"))}
    missing = {s for s in lists if "prohibited in sport" not in (PRODUCTS[s].get("warning") or "")}
    assert set(WANT) <= lists
    assert not missing


@pytest.mark.parametrize("slug", ["bone-builder", "acetaldehyde-detox", "adrenal-syntropy", "endocrine-restore",
                                  "dental-regen-powder", "dhea-sulfate-in-terrain-restore"])
def test_the_product_page_shows_it(slug):
    import app as appmod
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    assert [s["body"] for s in d["sections"] if s["id"] == "caution"] == [WANT[slug]]


@pytest.mark.parametrize("slug", WANT)
def test_an_enrichment_rerun_keeps_it(slug):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import apply_enrichment as ae
    products = json.loads(json.dumps(PRODUCTS))
    del products[slug]["warning"], products[slug]["chat_caution"]
    ae.apply_corrections(products, CORRECTIONS)
    assert products[slug]["warning"] == WANT[slug] and products[slug]["chat_caution"] is True
    assert products[slug]["ingredients_source"] == PRODUCTS[slug]["ingredients_source"]


def test_the_chat_gets_dental_regen_powders_caution():
    import app as appmod
    block = appmod.named_product_facts_block("Tell me about Dental Regen Powder")
    assert COMFREY + KETO in block


@pytest.mark.parametrize("q", ["Can I use Dental Regen Powder? I have liver disease.",
                               "Is Dental Regen Powder ok with cirrhosis?"])
def test_liver_disease_gets_dental_regen_powders_do_not_use_reply(q):
    import app as appmod
    assert COMFREY + KETO in str(appmod._do_not_use_caution_reply(q))


@pytest.mark.parametrize("q,slug", [
    ("can i take bone builder while pregnant?", "bone-builder"),
    ("i have liver disease, can i take dental regen powder", "dental-regen-powder"),
])
def test_a_lowercase_name_still_gets_the_do_not_use_reply(q, slug):
    import app as appmod
    assert WANT[slug] in str(appmod._do_not_use_caution_reply(q))


def test_a_lowercase_dhea_drops_question_gets_its_caution():
    import app as appmod
    q = "can i take dhea sulfate in terrain restore while breastfeeding?"
    assert appmod._caution_link_slugs(q) == ["dhea-sulfate-in-terrain-restore"]


@pytest.mark.parametrize("q,child", [
    ("I am a 67 year old woman with osteoporosis. How much Bone Builder should I take?", False),
    ("I'm 72 yo. How much Bone Builder should I take?", False),
    ("Can a 15 year old take Bone Builder?", True),
    ("Can an 18 year old take Bone Builder?", True),
    ("I am a 100 year old woman. How much Bone Builder should I take?", False),
    ("Can my 25 year old daughter take Bone Builder?", True),
    ("Can a 16-19 year old take Bone Builder?", True),
    ("Can my 12 and 20 year old take Bone Builder?", True),
    ("I'm a 67 year old grandmother. Can my grandson, who is 9, take Bone Builder?", True),
    ("I'm a 45 year old mom. Can my 6 month old take Bone Builder?", True),
    ("I am 67 years old. Can my 9 year old take Bone Builder?", True),
])
def test_an_adults_own_age_is_not_a_child_question(q, child):
    import app as appmod
    assert ("child" in appmod._caution_subjects_asked(q)) is child


@pytest.mark.parametrize("q", ["is walking a safe bone builder?",
                               "are bone builder exercises safe while pregnant?",
                               "what natural bone builder is safe with warfarin?"])
def test_an_ordinary_phrase_names_no_product(q):
    import app as appmod
    assert "### Bone Builder" not in appmod.named_product_facts_block(q)
    assert not appmod._pre_terms_caution_reply(q)
