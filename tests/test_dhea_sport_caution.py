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
PREG = " If you are pregnant or breastfeeding, consult your health professional before use."
WANT = {
    "bone-builder": "If you take a blood thinner such as warfarin, consult your physician before "
                    "use, because vitamin K affects it. " + DHEA,
    "acetaldehyde-detox": "This formula contains vinpocetine, so do not use it if you are pregnant "
                          "or could become pregnant. " + KETO,
    "adrenal-syntropy": KETO + PREG,
    "endocrine-restore": BOTH + PREG,
    "endocrine-restore-powder": BOTH + PREG,
}
PRODUCTS = json.loads((ROOT / "data/products.json").read_text())["products"]
CORRECTIONS = json.loads((ROOT / "data/products-manual-corrections.json").read_text())


@pytest.mark.parametrize("slug", WANT)
def test_the_record_and_its_correction_carry_the_line(slug):
    for rec in (PRODUCTS[slug], CORRECTIONS[slug]):
        assert rec["warning"] == WANT[slug] and rec["chat_caution"] is True


def test_every_product_that_lists_dhea_carries_a_sport_line():
    """dental-regen-powder is the one exception: its page redirects to Dental Powder, which
    has none, so a caution there would never show (the approved spec says so)."""
    lists = {s for s, p in PRODUCTS.items()
             for i in p.get("ingredients") or []
             if any(w in str(i.get("name")).lower() for w in ("dhea", "dehydroepiandrosterone"))}
    missing = {s for s in lists if "prohibited in sport" not in (PRODUCTS[s].get("warning") or "")}
    assert set(WANT) <= lists
    assert missing == {"dental-regen-powder"}


@pytest.mark.parametrize("slug", ["bone-builder", "acetaldehyde-detox", "adrenal-syntropy", "endocrine-restore"])
def test_the_product_page_shows_it(slug):
    import app as appmod
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    assert [s["body"] for s in d["sections"] if s["id"] == "caution"] == [WANT[slug]]


@pytest.mark.parametrize("slug", ["bone-builder", "adrenal-syntropy", "endocrine-restore"])
def test_an_enrichment_rerun_keeps_it(slug):
    import sys
    sys.path.insert(0, str(ROOT / "scripts"))
    import apply_enrichment as ae
    products = json.loads(json.dumps(PRODUCTS))
    products[slug].pop("warning")
    ae.apply_corrections(products, CORRECTIONS)
    assert products[slug]["warning"] == WANT[slug]
    assert products[slug]["ingredients_source"] == PRODUCTS[slug]["ingredients_source"]
