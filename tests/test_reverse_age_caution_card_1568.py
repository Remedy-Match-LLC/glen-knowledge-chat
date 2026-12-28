"""Reverse AGE caution (Glen, card 1568, approved 2026-12-28T18:36:34Z).

The approved text is marketing/04 Copy/reverse-age-caution-2026-12-23/card-page.md, section
"The caution", five paragraphs joined with a space (the house form: 96 of 99 cautions are one
paragraph). The card turns on the chat caution too, as Glucose Tolerance has. Before it, the
chat told a visitor "The product page carries no caution for Reverse AGE."
"""
import hashlib
import importlib
import json
import os
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLUG = "reverse-age"
FIRST = ("Take no more than 2 capsules a day, even if your bottle label or the directions say "
         "up to 3.")
LAST = "Stop 2 weeks before planned surgery. Do not use if you are pregnant or breastfeeding. It is not for children."
# sha256 of the approved text as joined from the marketing source file on 2026-12-28
# (1,581 characters), so one changed word fails.
SHA = "acd09be2473dccdf2e41d5a60cd4a9a82d671a5ed1387862f135fda610f2000f"


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


def _w():
    return _load("products.json")[SLUG]["warning"]


def test_the_caution_is_the_approved_text_in_both_files():
    w = _w()
    assert w.startswith(FIRST) and w.endswith(LAST) and len(w) == 1581
    assert hashlib.sha256(w.encode()).hexdigest() == SHA
    c = _load("products-manual-corrections.json")[SLUG]
    assert c["warning"] == w and c["chat_caution"] is True
    assert _load("products.json")[SLUG]["chat_caution"] is True
    for phrase in ("about 17 mg of zinc", "Older labels show 5 mg of zinc per capsule, which is wrong.",
                   "glipizide, glimepiride or glyburide", "dabigatran (Pradaxa)",
                   "at least 2 hours apart from quinolone or tetracycline antibiotics"):
        assert phrase in w, phrase


def test_a_rebuild_keeps_it(tmp_path, monkeypatch):
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    # Strip the caution from the seed, so only the corrections replay can restore it
    # (review round 2: a seeded copy passed without the replay).
    seed = json.load(open(tmp_path / "products.json"))
    for k in ("warning", "chat_caution", "note_card_1568"):
        seed["products"][SLUG].pop(k, None)
    json.dump(seed, open(tmp_path / "products.json", "w"), indent=1, ensure_ascii=False)
    ae.main()
    r = json.load(open(tmp_path / "products.json"))["products"][SLUG]
    assert r["warning"] == _w() and r["chat_caution"] is True


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    return a


@pytest.mark.parametrize("q", ["Can I take Reverse AGE with metformin?",
                               "Is Reverse AGE safe in pregnancy?",
                               "How many Reverse AGE capsules a day?"])
def test_the_chat_quotes_it_and_never_says_there_is_none(appmod, q):
    block = appmod._named_product_facts(q)
    assert "### Reverse AGE" in block
    assert "has no caution" not in block
    assert "carries no caution for Reverse AGE" not in block
    assert _w() in block


@pytest.mark.parametrize("member", [False, True])
@pytest.mark.parametrize("q", ["Can I take Reverse AGE with metformin?",
                               "Is Reverse AGE safe in pregnancy?"])
def test_the_live_chat_block_never_says_there_is_none(appmod, q, member):
    # The live path links the caution on safety questions; the members' chat quotes it.
    block = appmod.named_product_facts_block(q, member=member)
    assert "### Reverse AGE" in block
    assert "carries no caution for Reverse AGE" not in block and "has no caution" not in block
    if member:
        assert _w() in block


def test_the_store_page_shows_it(appmod):
    c = appmod.app.test_client()
    r = c.get(f"/begin/product-page-data/{SLUG}")
    assert r.status_code == 200
    assert _w() in json.dumps(r.get_json(), ensure_ascii=False)
