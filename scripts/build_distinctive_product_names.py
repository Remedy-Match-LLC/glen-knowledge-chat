#!/usr/bin/env python3
"""Card #1791: rebuild data/distinctive_product_names.json from the catalogue.

A one-word product name is "distinctive" when a visitor who writes it, in any case, almost
certainly means the product: "is microbiome ok?" names Microbiome. Every other one-word name
is generic ("Energy", "Sleep", "Curcumin", "CoQ10") and counts only with the product's own
capitals, as the full product name.

The rule, applied to every one-word name and pinecone_title in data/products.json:
  1. Not an English dictionary word (/usr/share/dict/words), also tried without a final "s"
     and without hyphens.
  2. Not an ingredient: the name is not a whole word in any ingredient name of another
     product (that is how 5-MTHF, ALCAR, CoQ10, Cholecalciferol and Vinpocetine drop out).
  3. Two short reviewed lists, each with its reason, settle what the two tests cannot see.
     DROP is applied first. KEEP then wins over both tests above.
The output is committed, because CI has no dictionary file. Run it again after a catalogue
change and review the diff.

    python3 scripts/build_distinctive_product_names.py           # rewrite the data file
    python3 scripts/build_distinctive_product_names.py --check   # exit 1 if it would change
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = ROOT / "data" / "products.json"
OUT = ROOT / "data" / "distinctive_product_names.json"
DICT = Path("/usr/share/dict/words")

# Kept whatever rules 1 and 2 say.
KEEP = {
    "Microbiome": "Its ingredient entries in other products are the Microbiome blend itself, "
                  "not a nutrient. Named in the card #1791 brief as distinctive.",
}
# Dropped although rules 1 and 2 keep it: common acronyms and general biology terms.
DROP = {
    "EMF": "Also the everyday acronym for electromagnetic fields.",
    "CDS": "Also the common acronym for chlorine dioxide solution.",
    "BFA": "A short acronym with other meanings.",
    "Angiostasis": "A general biology term.",
    "Apoptogenesis": "A general biology term.",
    "Ginsengosides": "A compound class name, as in ginseng extracts.",
    "Proteoglycans": "A compound class name.",
    "Neuroceramides": "A compound class name.",
    "Moisturize": "An everyday English verb that the dictionary file lacks.",
}


def _clean(n) -> str:
    return str(n or "").replace("™", "").strip()


def ingredient_names(products) -> dict:
    """{slug: every ingredient name of that product, lower case, joined}."""
    out = {}
    for slug, p in products.items():
        got = []
        for i in p.get("ingredients") or []:
            n = i.get("name") if isinstance(i, dict) else str(i)
            if n:
                got.append(str(n).lower())
        out[slug] = " | ".join(got)
    return out


def is_ingredient(name, slug, names) -> bool:
    """The name is a whole word in an ingredient name of some other product."""
    pat = re.compile(r"(?<![a-z0-9])" + re.escape(name.lower()) + r"(?![a-z0-9])")
    return any(pat.search(text) for s, text in names.items() if s != slug)


def build(products, words) -> dict:
    ingredients = ingredient_names(products)
    names = {}
    for slug, p in products.items():
        for n in (p.get("name"), p.get("pinecone_title")):
            n = _clean(n)
            if n and len(n.split()) == 1:
                names.setdefault(n, slug)
    keep, dropped = {}, {}
    for n, slug in sorted(names.items(), key=lambda x: x[0].lower()):
        low = n.lower()
        if n in DROP:
            dropped[n] = "reviewed: " + DROP[n]
        elif n in KEEP:
            keep[n] = slug                     # a reviewed keep wins over both tests
        elif {low, low.rstrip("s"), low.replace("-", "")} & words:
            dropped[n] = "dictionary word"
        elif is_ingredient(n, slug, ingredients):
            dropped[n] = "an ingredient name"
        else:
            keep[n] = slug
    return {"card": 1791,
            "rule": "one-word catalogue names that are not dictionary words or ingredient names, "
                    "with the reviewed KEEP and DROP lists in scripts/build_distinctive_product_names.py",
            "distinctive": keep, "generic": dropped}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    if not DICT.exists():
        print(f"No dictionary at {DICT}; the data file was left as it is.")
        return 2
    words = {w.strip().lower() for w in DICT.read_text(encoding="utf-8", errors="replace").split()}
    products = json.loads(PRODUCTS.read_text(encoding="utf-8")).get("products", {})
    new = json.dumps(build(products, words), indent=2, ensure_ascii=False) + "\n"
    old = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    if args.check:
        print("unchanged" if new == old else "would change")
        return 0 if new == old else 1
    OUT.write_text(new, encoding="utf-8")
    d = json.loads(new)
    print(f"{len(d['distinctive'])} distinctive, {len(d['generic'])} generic -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
