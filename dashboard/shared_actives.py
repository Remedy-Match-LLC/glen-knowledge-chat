"""Shared actives across one order: the combined daily amount no product caution shows.

Glen, card 1578 ("computed"): when two or more products on the same order carry the
same active ingredient, the invoice should carry a computed line with the combined
daily amount. Every product caution runs per product, so only the order knows the sum.
Case: order 384, Glucose Tolerance plus Reverse AGE, which share dihydroberberine and
benfotiamine.

Pure. No database, no network, no app import. The caller injects `lookup(slug)`, which
returns a catalogue record (data/products.json shape) or None.

How each number is reached, and where it refuses to guess:

* Amount per unit: an ingredient row's `dose` that is exactly "<number> <unit>",
  optionally with a %DV ("50 mg", "17 mg, 155% of the Daily Value", "120 mcg 343% DV").
  mcg and g convert to mg. IU, and "mcg RAE"/"mcg DFE", stay in their own unit and only
  sum with the same unit. One bracket after the unit is allowed and the leading figure
  is read ("125 mg (about 70 mg thiamine ...)"). Any other dose ("4X", "0.1%",
  "50 mg to 100 mg", "... each", "500 mg per scoop") is skipped and recorded.
* The ingredient rows are read as per capsule. A product whose text names any other
  serving is skipped. Each result carries `basis`: "per capsule, stated" when the
  catalogue says one capsule, else "per capsule, assumed", for production to check.
* Units per day: the product's `directions` ("Take 1 to 2 capsules a day with food").
  Only capsule-type units (capsule, vegicap, gelcap, softgel, tablet) are used, because
  for drops and scoops the panel's basis per unit is not known. Directions containing
  "up to", a schedule ("then", "for 7 days", "each evening", "plus") or a second
  dose amount are skipped.
* Matching is by active, not row name: `active_key()` normalises a row name and maps
  it through ALIASES. When unsure, two names are NOT merged. Blend rows are excluded.

`shared_actives(lines, lookup)` returns {"overlaps": [...], "skipped": [...]}.
Each overlap: {active, unit, basis, products: [{slug, name, per_unit_mg,
units_per_day_low, units_per_day_high, basis}], total_low_mg, total_high_mg}. The `_mg` fields are in `unit`,
which is "mg" except for IU and RAE/DFE rows.
"""
from __future__ import annotations

import re

# --- names -------------------------------------------------------------------------

# Rows whose contents are not itemised per row: their mg is a mixture, so it can never
# be summed against a single active.
_EXCLUDE_WORDS = ("blend", "complex", "polyphenol", "other ingredient", "proprietary")

# Explicit aliases, applied after normalisation. Production must review this list:
# every pair here is a claim that two label names are the same substance on the same
# weight basis. Anything not listed stays its own active.
ALIASES = {
    # DHB is dihydroberberine. Berberine and berberine HCl stay separate actives.
    "dhb": "dihydroberberine",
    # The L- form is the carnosine on these labels. N-acetyl L-carnosine stays apart.
    "l-carnosine": "carnosine",
    # "GTF Chromium" rows give elemental chromium (mcg), as "Chromium (GTF ...)" does.
    "gtf chromium": "chromium",
    # Sodium R-lipoate (Na-RALA), the stabilised bio-enhanced salt, under its names.
    # Kept apart from "r-lipoic acid": the salt and the acid differ in weight.
    "na rala": "sodium r-lipoate",
    "na r-lipoate": "sodium r-lipoate",
    "na-r-lipoate": "sodium r-lipoate",
    "r-lipoate": "sodium r-lipoate",
    "stabilized bio-enhanced na r-lipoate": "sodium r-lipoate",
    "stabilized bioenhanced na r-lipoate": "sodium r-lipoate",
    # "Bio-Enhanced R-Lipoic Acid" is R-lipoic acid under a brand name.
    "bio-enhanced r-lipoic acid": "r-lipoic acid",
    "bioenhanced r-lipoic acid": "r-lipoic acid",
    # D3 is cholecalciferol by definition; the bracketed form is the usual label.
    "vitamin d3": "vitamin d3 (cholecalciferol)",
}


def is_excluded(name: str) -> bool:
    low = (name or "").lower()
    return any(w in low for w in _EXCLUDE_WORDS)


# Names whose bracket says WHICH substance it is, not just its source: "Vitamin B1
# (Benfotiamine)" and "Vitamin B1 (Sulbutiamine)" are different compounds, and
# "Flavonoids (Propolis)" is not "Flavonoids (Dandelion)". For these the bracket stays
# in the key, so two forms merge only when their brackets read the same. The same
# holds for a standardised extract (see _is_extract).
_KEEP_FORM = ("vitamin", "flavonoid", "polysaccharide", "opcs", "amino acid",
              "microbiome", "coenzyme q10", "glutathione", "silver", "protease",
              "lipase", "quinton")

# A purity mark: "Benfotiamine 99%" is benfotiamine. A lower percentage is a
# standardised extract ("Withanolides 10%"), whose mg is the extract's: it stays in
# the key, so a 10% and a 20% extract never sum.
_PURITY_MIN = 90


def _is_extract(text):
    """A ratio ("20:1") or a sub-purity percentage outside the brackets marks a
    standardised extract. Its mg is the extract's, so the source plant matters:
    "Ginsenosides 80% (Panax ginseng)" and "(Panax quinquefolius)" never sum."""
    head = re.sub(r"\([^()]*\)", " ", text)
    if re.search(r"\b\d+\s*:\s*\d+\b", head):
        return True
    return any(float(x) < _PURITY_MIN for x in re.findall(r"(\d+(?:\.\d+)?)\s*%", head))


# Bracket content that says how much or which part of the plant: kept in the key, so
# such a row merges only with an identical one. Latin label forms included.
_PLANT_PARTS = ("root", "radix", "leaf", "leaves", "folia", "folium", "seed", "semen",
                "bark", "cortex", "fruit", "fructus", "flower", "flos", "herb", "herba",
                "rhizome", "rhizoma")
_TELLING_BRACKET = re.compile(
    r"\d\s*%|\b\d+\s*:\s*\d+\b|standardi[sz]ed|\b(?:" + "|".join(_PLANT_PARTS) + r")\b")

# A single purified molecule is the same substance whatever part of the plant it was
# taken from, so its plant-part bracket is dropped. Explicit, for production to extend.
_SINGLE_MOLECULES = ("dhb", "dihydroberberine")


def _clean_form(text):
    t = re.sub(r"\b(as|from|in)\b", " ", text)
    t = t.replace("'", "").replace("-", " ")
    return re.sub(r"\s+", " ", t).strip(" ,;.")


def active_key(name: str) -> str:
    """The active a row name stands for, lower case.

    "Zinc (from Zinc Carnosine)" -> "zinc"; "Carnosine (from Zinc Carnosine)" ->
    "carnosine"; "DHB (Dihydroberberine) (Phellodendron chinense) (cortex)" ->
    "dihydroberberine"; "B1: Benfotiamine" -> "benfotiamine".

    A compound named without brackets ("Zinc Glycinate", "Chromium Polynicotinate")
    keeps its own name: its mg may be the compound's weight, not the element's.
    Extract ratios ("20:1") and percentages under 90% stay in the key."""
    s = (name or "").replace("®", "").replace("™", "").replace("*", "").lower()
    s = s.replace("–", "-").replace("—", "-")
    # A short label before a colon is a heading: "Mineral: Zinc (...)", "B1: ...".
    # A colon followed by a digit is an extract ratio ("20:1"), never a heading.
    m = re.match(r"^\s*([^:()]{1,25}):\s*(?!\d)(.+)$", s)
    if m and len(m.group(1).split()) <= 3:
        s = m.group(2)
    # A bracket that is only a percentage is a standardisation mark: keep it.
    s = re.sub(r"\(\s*(\d+(?:\.\d+)?\s*%)\s*\)", r" \1 ", s)
    head = re.sub(r"\([^()]*\)", " ", s)
    forms = re.findall(r"\(([^()]*)\)", s)
    single = re.sub(r"\s+", " ", head).strip() in _SINGLE_MOLECULES
    if s.lstrip().startswith(_KEEP_FORM) or _is_extract(s):
        s = head + "".join(f" ({_clean_form(f)})" for f in forms if _clean_form(f))
    elif not single and any(_TELLING_BRACKET.search(f) for f in forms):
        # Keep only the telling brackets; a plain source name still drops.
        s = head + "".join(f" ({_clean_form(f)})" for f in forms
                           if _TELLING_BRACKET.search(f) and _clean_form(f))
    else:
        # Bracketed text names the form or the botanical source, not another active.
        prev = None
        while prev != s:
            prev = s
            s = re.sub(r"\([^()]*\)", " ", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%",
               lambda mm: " " if float(mm.group(1)) >= _PURITY_MIN else f" {mm.group(1)}% ", s)
    s = re.sub(r"\s*,\s*", " ", s)
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\(\s+", "(", re.sub(r"\s+\)", ")", s)).strip(" ,;.-")
    return ALIASES.get(s, s)


# --- amounts -----------------------------------------------------------------------

# The whole dose must be an amount and a unit, optionally one bracket, then optionally
# a %DV in one of the catalogue's two forms (", 155% of the Daily Value", " 343% DV").
# The leading figure is the weight of the substance the row names; a bracket only
# annotates it ("125 mg (about 70 mg thiamine, ...)", "125 mcg (5000 IU)"). Words or
# units outside a bracket ("50 mg to 100 mg", "... per scoop", "... supplying ...",
# "1.8 mg 5000 IU", "100 FIP 5 mg") change what the number means: skipped.
_DOSE = re.compile(
    r"^\s*(\d{1,3}(?:,\d{3})+|\d*\.?\d+)\s*(mcg|µg|ug|mg|g|iu)\b(\s*(rae|dfe))?"
    r"(?:\s*\([^()]*\))?"
    r"(?:\s*,\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%\s+of\s+the\s+daily\s+value"
    r"|\s+(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%\s*dv)?\s*$",
    re.IGNORECASE)
_TO_MG = {"mg": 1.0, "mcg": 0.001, "µg": 0.001, "ug": 0.001, "g": 1000.0}


def parse_dose(dose):
    """(amount, unit) or (None, reason). Units: "mg", "IU", "mcg RAE", "mcg DFE"."""
    text = str(dose or "").strip()
    if not text:
        return None, "no dose"
    m = _DOSE.match(text)
    if not m:
        return None, f"dose is not just an amount and unit: {text!r}"
    amount = float(m.group(1).replace(",", ""))
    unit = m.group(2).lower()
    if amount <= 0:
        return None, f"zero amount: {text!r}"
    if m.group(4):                       # mcg RAE / mcg DFE: an activity measure
        return amount, f"{unit.replace('µg', 'mcg').replace('ug', 'mcg')} {m.group(4).upper()}"
    if unit == "iu":
        return amount, "IU"
    return round(amount * _TO_MG[unit], 6), "mg"


# --- directions --------------------------------------------------------------------

_UNITS = r"(?:capsules?|vegicaps?|veggie caps?|gelcaps?|softgels?|tablets?|caps)"
_N = r"(\d+|one|two|three|four)"
_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4}
_FREQ_TIMES = re.compile(
    rf"^{_N}(?:\s*(?:to|-)\s*{_N})?\s+times\s+(?:a|per|each)\s+day\b|^{_N}(?:\s*(?:to|-)\s*{_N})?\s+times\s+daily\b")
_FREQ_WORD = re.compile(r"^(once|twice)\s+(?:a day|daily|per day|each day)\b")
_FREQ_ONE = re.compile(r"^(?:a day|daily|per day|each day)\b")
_DIRECTIONS = re.compile(rf"^\s*(?:take\s+)?{_N}(?:\s*(?:to|-)\s*{_N})?\s+{_UNITS}\b\s*(.*)$",
                         re.IGNORECASE | re.DOTALL)


# A schedule changes the daily count over time or adds a second dose: never read past it.
_SCHEDULE = re.compile(
    r"\bthen\b|\bfor\s+(?:\d+|one|two|three|four|a)\s+(?:days?|weeks?|months?)\b"
    r"|\beach\s+(?:evening|morning|night)\b|\bplus\b|\band\s+(?:\d+|one|two)\s+"
    + _UNITS + r"?")
# A dose amount: a count of capsule-type units, anywhere in the text.
_AMOUNT = re.compile(rf"\b{_N}(?:\s*(?:to|-)\s*{_N})?\s+{_UNITS}\b")


def _num(s):
    return _WORDS.get(s, None) if not s.isdigit() else int(s)


def parse_directions(directions):
    """(low, high) capsules a day, or (None, reason)."""
    text = re.sub(r"\s+", " ", str(directions or "")).strip().lower()
    if not text:
        return None, "no directions"
    if "up to" in text:
        return None, f"directions say 'up to', so the low end is not stated: {directions!r}"
    sched = _SCHEDULE.search(text)
    if sched:
        return None, f"directions hold a schedule ({sched.group(0)!r}): {directions!r}"
    if len(_AMOUNT.findall(text)) > 1:
        return None, f"directions hold more than one dose amount: {directions!r}"
    m = _DIRECTIONS.match(text)
    if not m:
        return None, f"directions do not parse as capsules a day: {directions!r}"
    lo = _num(m.group(1))
    hi = _num(m.group(2)) if m.group(2) else lo
    rest = m.group(3).lstrip(" ,")
    f = _FREQ_TIMES.match(rest)
    if f:
        g = [x for x in f.groups()]
        a, b = (g[0], g[1]) if g[0] else (g[2], g[3])
        flo = _num(a)
        fhi = _num(b) if b else flo
    elif _FREQ_WORD.match(rest):
        flo = fhi = 1 if _FREQ_WORD.match(rest).group(1) == "once" else 2
    elif _FREQ_ONE.match(rest):
        flo = fhi = 1
    else:
        return None, f"directions give no daily frequency: {directions!r}"
    if not lo or not hi or hi < lo or not flo or not fhi or fhi < flo:
        return None, f"directions do not parse as capsules a day: {directions!r}"
    return (lo * flo, hi * fhi), None


# --- serving basis ------------------------------------------------------------------

_BASIS_FIELDS = ("panel_note", "learn_markdown", "description", "intro")
_ONE_UNIT = re.compile(
    r"serving size\s*:?\s*(?:1|one)\s+" + _UNITS + r"\b"
    r"|\b(?:each|per|one)\s+" + _UNITS + r"\s+(?:contains|supplies|provides)\b")
_SERVING_WORD = re.compile(
    r"serving|\bper\s+(?:\d+|two|three|four)\s+" + _UNITS + r"\b"
    r"|\b(?:\d+|two|three|four)\s+" + _UNITS + r"\s+(?:contain|supply|provide)\b")
BASIS_STATED = "per capsule, stated"
BASIS_ASSUMED = "per capsule, assumed"


def serving_basis(p):
    """(basis, None) or (None, reason).

    The panel is read per capsule. A product that states one capsule is "stated". One
    with any other serving wording ("Each serving of ..., 2 vegicaps", "per 2
    capsules", "Servings per bottle", serving_size_g) is skipped: its panel may be per
    several units. With no wording at all the basis is "assumed", for production."""
    if p.get("serving_size_g") or p.get("servings_per_container"):
        return None, "panel has a serving size in the catalogue fields; per-capsule basis unknown"
    texts = [str(p.get(f) or "") for f in _BASIS_FIELDS]
    texts += [f"{(r or {}).get('name') or ''} {(r or {}).get('dose') or ''}"
              for r in (p.get("ingredients") or [])]
    stated = False
    for t in texts:
        low = re.sub(r"\s+", " ", t.lower())
        # Wording that states ONE capsule is removed first; anything left is a doubt.
        cleaned = _ONE_UNIT.sub(" ", low)
        if cleaned != low:
            stated = True
        cleaned = re.sub(r"servings? per (?:bottle|container)\s*:?\s*\d+", " ", cleaned) \
            if cleaned != low else cleaned
        m = _SERVING_WORD.search(cleaned)
        if m:
            return None, f"panel wording names a serving ({m.group(0)!r}); per-capsule basis unknown"
    return (BASIS_STATED if stated else BASIS_ASSUMED), None


# --- the order -----------------------------------------------------------------------

def _num_out(x):
    return int(x) if float(x).is_integer() else round(x, 3)


def shared_actives(lines, lookup, threshold_mg=0):
    """Every active carried by two or more distinct products on the order.

    `threshold_mg`: drop an overlap whose high total is below it. 0 keeps every one
    (Glen's ruling lists them all; a threshold is a later filter)."""
    skipped = []
    per_product = {}      # slug -> {"name", "low", "high", "actives": {(key, unit): amt}}
    for line in lines or []:
        slug = (line or {}).get("slug")
        try:
            qty = float((line or {}).get("qty") or 0)
        except (TypeError, ValueError):
            qty = 0
        if not slug:
            skipped.append({"slug": None, "reason": "line has no product"})
            continue
        if qty <= 0 or slug in per_product:
            continue      # quantity does not change the daily amount; one entry per product
        p = lookup(slug)
        if not p:
            skipped.append({"slug": slug, "reason": "not in the catalogue"})
            continue
        rows = p.get("ingredients") or []
        if not rows:
            skipped.append({"slug": slug, "reason": "no ingredient rows"})
            continue
        days, why = parse_directions(p.get("directions"))
        if days is None:
            skipped.append({"slug": slug, "reason": why})
            continue
        basis, why = serving_basis(p)
        if basis is None:
            skipped.append({"slug": slug, "reason": why})
            continue
        actives = {}
        for row in rows:
            rname = (row or {}).get("name") or ""
            if is_excluded(rname):
                continue
            amt, unit = parse_dose((row or {}).get("dose"))
            if amt is None:
                skipped.append({"slug": slug, "ingredient": rname, "reason": unit})
                continue
            key = active_key(rname)
            if not key:
                continue
            actives[(key, unit)] = actives.get((key, unit), 0) + amt
        per_product[p.get("slug") or slug] = {
            "name": p.get("name") or slug, "low": days[0], "high": days[1],
            "basis": basis, "actives": actives}

    by_active = {}
    for slug, info in per_product.items():
        for (key, unit), amt in info["actives"].items():
            by_active.setdefault((key, unit), []).append((slug, info, amt))

    overlaps = []
    for (key, unit), items in sorted(by_active.items()):
        if len(items) < 2:
            continue
        prods = [{"slug": s, "name": i["name"], "per_unit_mg": _num_out(a),
                  "units_per_day_low": i["low"], "units_per_day_high": i["high"],
                  "basis": i["basis"]}
                 for s, i, a in items]
        lo = sum(a * i["low"] for _s, i, a in items)
        hi = sum(a * i["high"] for _s, i, a in items)
        if hi < threshold_mg:
            continue
        basis = (BASIS_STATED if all(p["basis"] == BASIS_STATED for p in prods)
                 else BASIS_ASSUMED)
        overlaps.append({"active": key, "unit": unit, "basis": basis, "products": prods,
                         "total_low_mg": _num_out(lo), "total_high_mg": _num_out(hi)})
    return {"overlaps": overlaps, "skipped": skipped}
