"""The subjects a product's caution covers, read from the caution's own words (card #1842).

Glen, approved 2026-12-30: the product page's collapsed Caution row shows the subjects as a
one-line preview, and the chat ends an answer about a product with a pointer that lists them
as bullets. "If there are up to 6 or so cautions, you could list them as bullet points, so
they are complete and easy to read."

The map below is the whole rule. Each term is matched case-insensitively within each sentence
of the caution. Every sentence of every caution was read before the map was approved: all are
warnings and none reassures, so a match is always a subject the caution warns about.

Every subject found is listed, with no cap. They are in the order the caution first names
them, which is Glen's own order, never a severity rank. A caution that names none of them
(the Phytolacca roll-on's "For external use only.") gets no preview and no pointer. Pure."""
import re

# (label, terms). One test per term lives in tests/test_caution_subjects.py.
SUBJECTS = (
    ("pregnancy or breastfeeding", ("pregnan", "breastfeed", "nursing")),
    ("blood thinners", ("warfarin", "blood thinn", "anticoag", "antiplatelet", "bleed")),
    ("surgery", ("surgery",)),
    ("medications", ("medication", "drug")),
    ("children", ("child", "infant")),
    ("blood sugar or diabetes", ("diabet", "blood sugar", "insulin")),
    ("liver or kidney", ("liver", "kidney")),
    ("blood pressure", ("blood pressure", "hypotens", "hypertens")),
    ("thyroid", ("thyroid",)),
    ("allergies", ("allerg",)),
    ("antidepressants", ("antidepress", "SSRI", "MAOI")),
    ("cyanide", ("cyanide",)),
    ("seizures", ("seizure", "epilep")),
)

_PATTERNS = tuple((label, re.compile("|".join(map(re.escape, terms)), re.IGNORECASE))
                  for label, terms in SUBJECTS)
# A sentence ends at . ! or ? before a space, or at a blank line. A single line break is
# wrapping, so "blood\nthinners" is still "blood thinners" (round 2).
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n\s*\n")

POINTER_LEAD = "{name} has a caution about:"
POINTER_CLOSE = "Read it in full on the product page before use."


def sentences(text) -> list:
    return [" ".join(s.split()) for s in _SENTENCE.split(str(text or "")) if s.strip()]


def subjects(text) -> list:
    """The labels a caution names, in the order it first names them."""
    first = {}
    for i, sentence in enumerate(sentences(text)):
        for label, pattern in _PATTERNS:
            m = pattern.search(sentence)
            if m and label not in first:
                first[label] = (i, m.start())
    return sorted(first, key=first.get)


def _capital(label) -> str:
    return label[:1].upper() + label[1:]


def preview(text) -> str:
    """The Caution row's one line: "Pregnancy or breastfeeding, blood thinners, surgery"."""
    found = subjects(text)
    return _capital(", ".join(found)) if found else ""


def pointer(name, text) -> str:
    """The chat's pointer for one product, or "" when its caution names no subject."""
    found = subjects(text)
    if not found or not str(name or "").strip():
        return ""
    return "\n".join([POINTER_LEAD.format(name=str(name).strip()),
                      *(f"• {_capital(s)}" for s in found), POINTER_CLOSE])
