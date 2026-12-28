"""5-HTP sentences added to the Brain Cleanse and Sleep Syntropy cautions.

Warning approved by Glen on cards 1302 and 1303 (28 Dec 2026). Wording from the card 1302 report
page, YouCloned/Reports/5htp-warnings-2026-12-16.md, which he could not open at the time of his
tap. Copied from lines 20 and 24 of that file (md5 93f59298277b4ef6b931f9a127da6648). On Sleep
Syntropy the stacking sentence goes last. The sentences are appended, so every
sentence of the 2026-10-15 cautions stays word for word. The report forbids any line saying
the amount is small or below a studied dose, so no served caution may carry one.

Every check below reads the caution the app serves: the product page section, and the chat
block. A rebuild from the manual corrections must keep it.
"""
import importlib
import json
import os
import re
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FIVE_HTP = ("This formula contains 5-HTP, which raises serotonin. Do not use it with antidepressants, "
            "triptans for migraine, dextromethorphan, St. John's wort or other serotonin-raising "
            "products unless your physician approves. Tell your physician and pharmacist before use "
            "with any prescription medicine.")
FIVE_HTP_SLEEP = "Do not add a separate 5-HTP or tryptophan sleep product, because the amounts add up."

# The cautions as they stood before this change (pinned since 2026-10-15 and 2026-10-30).
OLD_BRAIN_CLEANSE = (
    "Causes drowsiness. Take only at bedtime. Do not drive or operate machinery after taking. "
    "Do not combine with alcohol, sedatives, or sleep aids other than Brain Cleanse and Sleep "
    "Syntropy. Avoid in pregnancy or while breastfeeding. Not for children. Do not use if you have "
    "liver disease. Stop use if you notice yellowing skin or eyes, or dark urine. If you take an "
    "antidepressant, a migraine medicine, tramadol, St John's wort or the cough suppressant "
    "dextromethorphan, consult your physician before use. If you have a thyroid condition, or take "
    "thyroid medicine, a blood thinner or blood sugar medicine, consult your physician before use. "
    "If you take blood pressure medicine or an immune-suppressing medicine, or have an autoimmune or "
    "hormone-sensitive condition, consult your physician before use. Stop a few days before surgery. "
    "If you are under medical treatment, consult your physician before use.")
OLD_SLEEP_SYNTROPY = (
    "May cause drowsiness. Take at bedtime, when wakeful during the night, or both, as desired or "
    "guided. Do not drive or operate machinery after taking. Do not combine with alcohol, sedatives, "
    "or sleep aids other than Brain Cleanse and Sleep Syntropy. Avoid in pregnancy or while "
    "breastfeeding. Not for children. Do not use if you have liver disease. Stop use if you notice "
    "yellowing skin or eyes, or dark urine. If you take an antidepressant, a migraine medicine, "
    "tramadol, St John's wort or the cough suppressant dextromethorphan, consult your physician "
    "before use. If you have a thyroid condition, or take thyroid medicine, a blood thinner or blood "
    "sugar medicine, consult your physician before use. If you take blood pressure medicine or an "
    "immune-suppressing medicine, or have an autoimmune or hormone-sensitive condition, consult your "
    "physician before use. This product contains CBD, which can change how the body processes some "
    "medicines. If you take a seizure medicine or any prescription medicine, consult your physician "
    "before use. Stop a few days before surgery. If you are under medical treatment, consult your "
    "physician before use. This formula contains vinpocetine, so do not use it if you are pregnant "
    "or could become pregnant.")

OLD = {"brain-cleanse": OLD_BRAIN_CLEANSE, "sleep-syntropy": OLD_SLEEP_SYNTROPY}
NEW = {"brain-cleanse": [FIVE_HTP], "sleep-syntropy": [FIVE_HTP, FIVE_HTP_SLEEP]}
EXPECTED = {s: " ".join([OLD[s]] + NEW[s]) for s in OLD}
NAMES = {"brain-cleanse": "Brain Cleanse", "sleep-syntropy": "Sleep Syntropy"}
FORBIDDEN = re.compile(r"\bsmall\b|studied dose|below .{0,40}dose", re.I)


def _sentences(text):
    return [s for s in re.split(r"(?<=\.)\s+", text) if s]


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    return a


def _page_caution(appmod, slug):
    r = appmod.app.test_client().get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200
    secs = {s["id"]: s for s in r.get_json()["sections"]}
    return secs["caution"]["body"]


@pytest.mark.parametrize("slug", sorted(OLD))
def test_the_page_serves_the_new_sentences_and_keeps_every_old_one(appmod, slug):
    served = _page_caution(appmod, slug)
    for s in NEW[slug]:
        assert s in served, s
    for s in _sentences(OLD[slug]):
        assert s in served, s
    assert served == EXPECTED[slug]
    assert not FORBIDDEN.search(served), FORBIDDEN.search(served)


def test_only_sleep_syntropy_carries_the_stacking_sentence(appmod):
    assert FIVE_HTP_SLEEP in _page_caution(appmod, "sleep-syntropy")
    assert FIVE_HTP_SLEEP not in _page_caution(appmod, "brain-cleanse")


@pytest.mark.parametrize("slug", sorted(OLD))
def test_the_members_chat_quotes_it(appmod, slug):
    block = appmod.named_product_facts_block(
        f"Can I take {NAMES[slug]} with an antidepressant?", member=True)
    assert f"### {NAMES[slug]}" in block
    for s in NEW[slug]:
        assert s in block, s
    # The whole caution, old and new, in order. The block as a whole is not searched for
    # "small": Sleep Syntropy's approved description says "A small amount of melatonin".
    assert EXPECTED[slug] in block


def test_a_rebuild_keeps_it(tmp_path, monkeypatch):
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    # Put the old caution back in the seed, so only the corrections replay can restore the new one.
    seed = json.load(open(tmp_path / "products.json", encoding="utf-8"))
    for slug in OLD:
        seed["products"][slug]["warning"] = OLD[slug]
        seed["products"][slug].pop("note_cards_1302_1303", None)
    json.dump(seed, open(tmp_path / "products.json", "w", encoding="utf-8"), indent=1,
              ensure_ascii=False)
    ae.main()
    r = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
    for slug in OLD:
        assert r[slug]["warning"] == EXPECTED[slug], slug
