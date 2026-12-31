"""The 5-HTP sentence added to the Vagus Nerve Support caution (FileMaker product 460).

Warning approved by Glen on cards 1661 and 1665 (28 Dec 2026). The sentence is the one already
approved and live for Brain Cleanse on cards 1302 and 1303, copied byte for byte. It follows the
existing vinpocetine line after one space. It is not scaled: product 460 has no recipe lines and
no doses, so there is no amount to state.

The served caution, the corrections replay, and the scope of the change are all checked.
"""
import importlib
import json
import os
import shutil
import subprocess

import pytest

from tests.test_5htp_warnings_cards_1302_1303 import FIVE_HTP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLUG = "vagus-nerve-support"
OLD = "This formula contains vinpocetine, so do not use it if you are pregnant or could become pregnant."
EXPECTED = OLD + " " + FIVE_HTP
NOTE_FIELD = "note_cards_1661_1665"


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


def _main(name):
    try:
        base = subprocess.run(["git", "show", f"origin/main:data/{name}"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout
    except Exception:
        pytest.skip("origin/main not available")
    d = json.loads(base)
    return d.get("products", d)


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    return a


def test_it_is_the_product_glen_named():
    p = _load("products.json")[SLUG]
    assert p["name"] == "Vagus Nerve Support" and p["fmp_id"] == "460"
    # No doses anywhere, so the sentence carries no amount.
    assert all(i["dose"] == "" for i in p["ingredients"])
    assert any(i["name"].startswith("5-HTP") for i in p["ingredients"])


def test_the_page_serves_the_old_caution_then_the_sentence(appmod):
    r = appmod.app.test_client().get(f"/begin/product-page-data/{SLUG}")
    assert r.status_code == 200
    secs = {s["id"]: s for s in r.get_json()["sections"]}
    assert secs["caution"]["body"] == EXPECTED


def test_the_sentence_is_byte_equal_to_brain_cleanses():
    bc = _load("products.json")["brain-cleanse"]["warning"]
    i = bc.index("This formula contains 5-HTP, which raises serotonin.")
    theirs = bc[i:]
    ours = _load("products.json")[SLUG]["warning"][len(OLD) + 1:]
    assert ours.encode("utf-8") == theirs.encode("utf-8") == FIVE_HTP.encode("utf-8")


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_both_files_carry_it_and_the_chat_flag_is_unchanged(name):
    p = _load(name)[SLUG]
    assert p["warning"] == EXPECTED
    assert "1661" in p[NOTE_FIELD] and "1665" in p[NOTE_FIELD]
    assert p["chat_caution"] is True


def test_a_rebuild_restores_it(tmp_path, monkeypatch):
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    # The old caution in the seed, so only the corrections replay can restore the new one.
    seed = json.load(open(tmp_path / "products.json", encoding="utf-8"))
    # The note is left in place: apply_enrichment does not replay note_* keys from the
    # corrections (nor Brain Cleanse's), it keeps the one already in the catalogue.
    seed["products"][SLUG]["warning"] = OLD
    json.dump(seed, open(tmp_path / "products.json", "w", encoding="utf-8"), indent=1,
              ensure_ascii=False)
    ae.main()
    r = json.load(open(tmp_path / "products.json", encoding="utf-8"))["products"]
    assert r[SLUG]["warning"] == EXPECTED
    assert r[SLUG][NOTE_FIELD] == _load("products.json")[SLUG][NOTE_FIELD]


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_no_product_added_or_removed_and_vagus_changed_only_its_caution(name):
    # The same set of products as origin/main, and Vagus Nerve Support differs only in
    # the caution and its note. Other products' contents are not pinned here: later cards
    # change them, and each has its own test (narrowed 2026-12-30). The corrections file
    # may gain entries (a later card pins a text there) but never loses one.
    old, new = _main(name), _load(name)
    if name == "products.json":
        assert set(old) == set(new)
    else:
        assert set(old) <= set(new)
    moved = {k for k in set(old[SLUG]) | set(new[SLUG]) if old[SLUG].get(k) != new[SLUG].get(k)}
    # Empty once this is on main.
    assert moved <= {"warning", NOTE_FIELD}, moved
