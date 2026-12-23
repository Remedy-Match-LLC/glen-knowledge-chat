"""Card 1493: no capsule shell is ever an ingredient row on a page, whatever it is made of.

Glen, 2026-10-03: "hide the capsule shell"; it gets its own paragraph instead
(dashboard/capsule_copy.py). The hide rule matched only the enteric shell, so
"Pullulan 00 vegi capsule" showed as an ingredient line on Three Treasures and C15 Syntropy.
"""
import importlib
import json
import os
import re

import pytest

from dashboard.capsule_copy import CAPSULE_COPY
from dashboard.products import _CAPSULE_SHELL, shown_ingredients

ROOT = os.path.join(os.path.dirname(__file__), "..")
SHELLS = ["Enteric Acid Resistant Vegi Capsule 00", "Enteric acid-resistant vegicap 00",
          "Pullulan 00 vegi capsule", "Chlorophyll vegicap", "DRcaps", "Plantcaps®", "DRcaps® 00",
          "Pullulan capsule size 0"]
NOT_SHELLS = ["Baikal Skullcap / Baicalein (*Scutellaria baicalensis*)", "Micro-encapsulated Fulvic Acid",
              "NEM (Eggshell Membrane)", "Polysaccharide: Nano Chitosan (from Crustacean shells)",
              "Cayenne capsicum", "Pullulan"]


@pytest.mark.parametrize("name", SHELLS)
def test_every_shell_is_hidden(name):
    assert _CAPSULE_SHELL.match(name)


@pytest.mark.parametrize("name", NOT_SHELLS)
def test_real_ingredients_are_kept(name):
    assert not _CAPSULE_SHELL.match(name)


# A shell's name, not a batch note that mentions "mg/capsule".
_SHELL_LIKE = re.compile(r"vegi\s*cap|vegicap|capsule\s*(?:00|shell|size)|plant\s*caps?\b|drcaps|^\W*\w+\s+capsules?\W*$", re.I)


def _catalog(name):
    d = json.load(open(os.path.join(ROOT, "data", name)))
    return d.get("products", d)


@pytest.mark.parametrize("name", ["products.json", "products-enrich-candidate.json"])
def test_no_product_shows_a_capsule_row(name):
    """Every product, and every row an enrichment run could bring in."""
    bad = []
    for slug, p in _catalog(name).items():
        if not isinstance(p, dict):
            continue
        for row in shown_ingredients(p.get("ingredients") or []) or []:
            n = str((row or {}).get("name") or "") if isinstance(row, dict) else ""
            if _SHELL_LIKE.search(n):
                bad.append((slug, n))
    assert not bad


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    monkeypatch.setattr(a, "_product_card", lambda p: {"description": "", "ingredients": [], "benefits": []})
    monkeypatch.setattr(a, "_product_how", lambda p: "")
    return a


@pytest.mark.parametrize("slug", ["three-treasures", "c15-syntropy"])
def test_the_page_shows_the_paragraph_and_no_shell_row(appmod, slug):
    d = appmod.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    body = next(s for s in d["sections"] if s["id"] == "ingredients")["body"]
    names = [i["name"] for i in body["ingredients"]]
    assert names and not [n for n in names if _SHELL_LIKE.search(n) or _CAPSULE_SHELL.match(n)]
    assert body["capsule"]["text"] == CAPSULE_COPY["pullulan"]["text"]


# Every shell name the catalogues hold today. A new name hidden by the rule must be added here
# on purpose, so the rule can never quietly hide a real ingredient.
KNOWN_SHELLS = {"Enteric Acid Resistant Vegi Capsule 00", "Enteric acid-resistant vegicap 00",
                "Pullulan 00 vegi capsule"}


@pytest.mark.parametrize("name", ["products.json", "products-enrich-candidate.json"])
def test_the_rule_hides_only_known_shells(name):
    hidden = set()
    for p in _catalog(name).values():
        if not isinstance(p, dict) or not isinstance(p.get("ingredients"), list):
            continue
        for row in p["ingredients"]:
            if isinstance(row, dict) and _CAPSULE_SHELL.match(str(row.get("name") or "")):
                hidden.add(row["name"])
    assert hidden <= KNOWN_SHELLS
