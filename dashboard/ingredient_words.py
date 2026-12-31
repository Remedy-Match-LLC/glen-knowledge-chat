"""Is this phrase an ingredient? For the chat matcher's "Does X contain Y?" cue.

"Does Perfect Skin contain ginkgo?" names Perfect Skin; "Does Heart Health include diet?"
names nothing. The difference is Y: a question about what a product holds asks about a
substance. Contain-cue review round 3 found the verb alone over-matched ("Does Muscle Mass
include water?", "does microbiome contain bacteria?").

The dictionary is every ingredient name in FileMaker's Ingredients tab
(data/fmp-ingredient-content.json: name, compound, scientific name and label form) and
every label row in the catalog, matched case-insensitively as whole words. A name also
counts without a trailing form word, so "green tea" counts through "Green Tea Extract".
A short list of substances people ask a product about is added: "Does Muscle Mass contain
protein?" and "Does Perfect Skin contain gluten?" are product questions (coordinator
ruling on #2516, 2026-12-31).
"""
import html
import re
import time

from dashboard import ingredient_content as _content

# Words a label puts after the plant or nutrient: "Ginkgo Leaf Extract" is ginkgo.
FORM_WORDS = frozenset({
    "extract", "extracts", "powder", "powdered", "oil", "oils", "leaf", "leaves", "root",
    "roots", "seed", "seeds", "juice", "concentrate", "standardized", "standardised",
    "fruit", "bark", "flower", "flowers", "herb", "aerial", "parts", "whole", "dried",
    "granules", "tincture", "essential", "isolate", "blend", "complex"})
# The rule for both lists. A substance is something a bottle could contain: ask "could
# this be in the capsule?" and the answer is yes or no. A non-substance is about the body
# or about the question: the gut, a cure, exercise. tests/test_ingredient_words.py holds
# one test per word in each list; add the word's test when you add the word.
#
# Substances people ask whether a product holds, whether or not any label lists them.
SUBSTANCE_WORDS = frozenset({
    "protein", "sugar", "sugars", "gluten", "dairy", "soy", "caffeine", "alcohol", "fiber",
    "fibre", "lactose", "milk", "wheat", "eggs", "egg", "nuts", "tree nuts", "peanuts",
    "peanut", "shellfish", "fish", "corn", "yeast", "sweeteners", "artificial sweeteners"})
# Not substances (about the body or the question), whatever a label row or FileMaker
# field says: a row "Purified Water" makes
# "water" a name, and "Does Muscle Mass include water?" asks nothing about a substance.
NOT_SUBSTANCES = frozenset({
    "water", "purified water", "distilled water", "diet", "exercise", "rest", "limits", "cure",
    "gut", "bacteria", "viruses", "genes", "compression", "role", "other",
    "others", "proprietary", "base", "carrier", "vegetable", "natural", "active", "inactive",
    "heart", "organic", "vegan",
    # Body words that a label row also holds ("Beef Liver", "Bone Meal"): bare, they are the
    # organ. "beef liver" still counts.
    "liver", "bone",
    # A body word that is also a product name: "Does Heart Health contain the microbiome?"
    "microbiome"})

# Neither list: short pieces a label row leaves once split ("All Natural", "Red", "Cap",
# "CFU", "spp."), which are English words or label shorthand, not ingredient names.
# "DNA" and "RNA" are here too: a question about them is about the body.
LABEL_FRAGMENTS = frozenset({"all", "red", "cap", "mol", "mor", "auc", "spp", "cas",
                             "dna", "rna", "cfu", "nem"})

_SPLIT = re.compile(r"[,;:()\[\]/\n]|\bas\b|\bfrom\b|\bwith\b|\bstandardi[sz]ed\s+to\b", re.I)
_MAX_WORDS = 6
# One tuple, replaced whole, so a request never reads one catalog's key with another's
# names: (catalog, key, signature, checked at, names).
_CACHE = {"entry": (None, None, None, 0.0, frozenset())}
# A catalog edited in place keeps its identity, so its label rows are re-read for changes at
# most this often. Reading them costs about 0.3 ms, too much to do for every candidate.
_RECHECK_SECONDS = 1.0
# Only the first stretch of a sentence is read: enough for any real question, and it keeps
# a long message linear however many candidate names it holds.
MAX_CHARS = 400
_VITAMIN_CODE = re.compile(r"[a-z] ?\d{1,2}")


def norm(s) -> str:
    """Lowercase words and digits, one space apart."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", html.unescape(str(s or "")).lower()).split())


def _pieces(field):
    for part in _SPLIT.split(html.unescape(str(field or "")).replace("™", "")):
        # As written ("MK-7", "Pyridoxal 5-Phosphate"), then without numbers, ratios and
        # percents ("Ginkgo 50:1", "Curcumin 95%").
        if norm(part):
            yield norm(part)
        words = [w for w in norm(part).split() if not re.fullmatch(r"\d+|\d+[a-z]{0,2}", w)]
        while words and words[-1] in FORM_WORDS:
            yield " ".join(words)
            words = words[:-1]
        if words:
            yield " ".join(words)


def names(products) -> frozenset:
    """Every ingredient name, normalised. Cached per catalog."""
    products = products or {}
    key = (id(products), len(products))
    now = time.monotonic()
    # The catalog itself is held, so its id cannot be reused by another one.
    obj, old_key, old_sig, checked, cached = _CACHE["entry"]
    same = obj is products and old_key == key
    if same and now - checked < _RECHECK_SECONDS:
        return cached
    # One read of the label rows, used for both the signature and the names, so a catalog
    # edited during this call is never cached under the wrong signature.
    rows = tuple((k, tuple(str(r.get("name") if isinstance(r, dict) else r)
                           for r in (p.get("ingredients") or [])))
                 for k, p in list(products.items()) if isinstance(p, dict))
    sig = hash(rows)
    if same and old_sig == sig:
        _CACHE["entry"] = (obj, key, sig, now, cached)
        return cached
    got = set(SUBSTANCE_WORDS)
    for k, rec in (_content._content() or {}).items():
        rec = rec if isinstance(rec, dict) else {}
        for field in (k, rec.get("name"), rec.get("compound"), rec.get("scientific"),
                      rec.get("label_form")):
            got.update(_pieces(field))
    for _, row_names in rows:
        for name in row_names:
            got.update(_pieces(name))
    out = frozenset(n for n in got
                    if n not in NOT_SUBSTANCES and n not in LABEL_FRAGMENTS
                    and len(n.split()) <= _MAX_WORDS
                    and ((len(n.replace(" ", "")) >= 3 and re.search(r"[a-z]{2}", n))
                         # A vitamin by letter and number: "B12", "D3", "K2".
                         or _VITAMIN_CODE.fullmatch(n)))
    _CACHE["entry"] = (products, key, sig, now, out)
    return out


def holds_an_ingredient(phrase, products) -> bool:
    """True when the phrase names an ingredient as whole words: "ginkgo", "any Biotin",
    "green tea", "ginkgo or bilberry". "diet", "the gut" and "a cure" do not."""
    text = str(phrase or "")
    if len(text) > MAX_CHARS:
        # Cut at a word's edge: "corners" cut to "corn" would name an ingredient.
        cut = text[:MAX_CHARS]
        text = re.sub(r"\w+$", "", cut) if text[MAX_CHARS].isalnum() else cut
    words = norm(text).split()
    known = names(products)
    return any(" ".join(words[i:j]) in known
               for i in range(len(words))
               for j in range(i + 1, min(len(words), i + _MAX_WORDS) + 1))
