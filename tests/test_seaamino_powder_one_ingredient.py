"""SeaAmino Powder is a pure powder with one ingredient (Glen, 2026-12-23).

The page had carried SeaAmino Syntropy's capsule recipe (fish hydrolyzate 250 mg, chalcones
35 mg, rosmarinic acid 35 mg) and the pullulan capsule paragraph. Now: the jar's one row, no
capsule paragraph, and his approved intro
("What this does") and Overview, one sentence per paragraph (card 1542)."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

import app
from dashboard import capsule_copy, sales_pages

ROOT = Path(__file__).resolve().parent.parent
SLUG = "seaaminos"
ROWS = [{"name": "Amino Acids (from White Fish)", "dose": "500 mg"}]
INTRO = "\n\n".join([
    "SeaAminos delivers hydrolyzed white fish protein as small peptides.",
    "Your digestive system recognises peptides that size and absorbs them readily.",
    "That makes it useful if protein digestion is hard work, or if holding a healthy weight is.",
    "One scoop supplies 500 mg of amino acids from white fish, and nothing else.",
    "Better absorption means your cells receive the building blocks they need, without the digestive burden whole protein creates."])
DESC = "\n\n".join([
    "SeaAminos is a pure powder with one ingredient.",
    "Each excipient-free scoop supplies Amino Acids (from White Fish) 500 mg.",
    "The jar holds 80 g, which is 160 scoops.",
    "Take one to two scoops, one to three times daily, in food or drinks.",
    "It supports digestive and cellular enzyme function.",
    "It is also valued by those who find protein hard to digest, and by those working to gain or hold a healthy weight.",
    "Hydrolysis breaks the protein into smaller peptides, so less digestive work stands between the jar and the amino acids themselves."])
WRONG = ("chalcon", "rosmarin", "250 mg", "35 mg", "pullulans", "syntropy", "seaaminos seaaminos")


@pytest.mark.parametrize("src", ["data/products.json", "data/products-manual-corrections.json"])
def test_the_record_holds_the_jar(src):
    d = json.loads((ROOT / src).read_text())
    rec = (d.get("products") or d)[SLUG]
    assert rec["ingredients"] == ROWS
    assert rec["intro"] == INTRO and rec["description"] == DESC
    assert rec["copy_pinned"] == ["intro", "description"]
    assert set(rec["page_text"]) == {"learn"}          # card 1559: only Learn more is pinned


def test_no_capsule_paragraph():
    rec = json.loads((ROOT / "data/products.json").read_text())["products"][SLUG]
    assert rec["bottle_type"] == "120 caps"          # the jar type, which also holds powders
    assert capsule_copy.capsule_for(SLUG, rec) is None


@pytest.fixture
def served(monkeypatch, tmp_path):
    log = str(tmp_path / "log.db")
    monkeypatch.setattr(app, "LOG_DB", log)
    monkeypatch.setattr(app, "_SALES_AI_COPY_ENABLED", True)
    with sqlite3.connect(log) as cx:
        sales_pages.init_table(cx)
        sales_pages.upsert_section(cx, SLUG, "intro", "The 250 mg works alongside chalcones.")
        sales_pages.upsert_section(cx, SLUG, "description", "SeaAminos . SeaAminos SeaAminos with chalcones.")
        cx.execute("UPDATE sales_pages SET generated_at='2099-01-01T00:00:00+00:00'")
    return app.app.test_client()


def test_the_page_shows_one_row_the_intro_and_nothing_wrong(served):
    d = served.get(f"/begin/product-page-data/{SLUG}").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["intro"]["body"] == INTRO
    assert secs["description"]["body"] == DESC and secs["description"].get("keep_breaks") is True
    assert "ai" not in secs["intro"] and "ai" not in secs["description"]
    ing = secs["ingredients"]["body"]
    assert [(r["name"], r["dose"]) for r in ing["ingredients"]] == [(r["name"], r["dose"]) for r in ROWS]
    assert not ing.get("capsule")
    # Everything but the related cards (a separate list; SeaAmino Syntropy leaves it while
    # it is waitlist_only).
    shown = json.dumps({k: v for k, v in secs.items() if k != "related"}).lower()
    for w in WRONG:
        assert w not in shown, w


def test_the_buy_page_lists_only_the_jar(served):
    d = served.get(f"/begin/product-data/{SLUG}").get_json()
    assert d["description"] == DESC and d.get("description_keep_breaks") is True
    assert [(r["name"], r["dose"]) for r in d["ingredients"]] == [(r["name"], r["dose"]) for r in ROWS]


def test_no_draft_can_replace_his_words(served):
    for sec in ("intro", "description"):
        assert served.get(f"/begin/product-page-gen/{SLUG}/{sec}").status_code == 404, sec


# Card 1559 (Glen, 2026-12-24): "take the pairing sentence off Learn more". The page is the
# served text of that day minus one sentence; everything else stays, under card 1548 "Leave it".
PAIRING = ("The recommendation to pair SeaAmino Powder with SeaAmino Syntropy points toward a "
           "synergistic approach: supporting both the amino acid foundation and the enzymatic "
           "processes that help your body make full use of them. ")
SERVED_SHA256 = "a2e27e585b0a9807c6807406b59dbc188da8cf0556d8af0e5565f16cbcd97a30"
LAST = ("Consider beginning with this formula and noticing how your digestion responds, how your "
        "energy shifts, and whether the work of maintaining healthy tissue becomes less effortful.")


def test_learn_more_drops_only_the_pairing_sentence(served, monkeypatch):
    # The cached AI draft still carries the sentence; the pinned page must win over it.
    drafts = []
    def cached(p, kind):
        drafts.append(kind)
        return {"content": {"markdown": "Old draft. " + PAIRING + LAST}, "sources": []}
    monkeypatch.setattr(app._product_content, "get_or_generate", cached)
    md = served.get(f"/begin/learn-data/{SLUG}").get_json()["markdown"]
    assert drafts == [] and "Old draft" not in md
    assert "pair SeaAmino Powder" not in md and "Syntropy" not in md
    assert md.endswith("\n\n" + LAST)
    # Card 1548 "Leave it": the claims stay word for word.
    for kept in ("SeaAmino is especially prized for restoring digestive and cellular enzyme function.",
                 "helps stabilize blood glucose response",
                 "SeaAmino Powder is excipient-free"):
        assert kept in md, kept


@pytest.mark.parametrize("src", ["data/products.json", "data/products-manual-corrections.json"])
def test_the_rest_is_unchanged(src):
    d = json.loads((ROOT / src).read_text())
    learn = (d.get("products") or d)[SLUG]["page_text"]["learn"]
    assert learn.endswith("\n\n" + LAST)        # the sentence came off the front of this one
    # Put the one sentence back and it is, byte for byte, the page served on 2026-12-24
    # (3,805 characters, sha256 below), so no other word or dose changed.
    original = learn.replace(LAST, PAIRING + LAST, 1)
    assert hashlib.sha256(original.encode()).hexdigest() == SERVED_SHA256
