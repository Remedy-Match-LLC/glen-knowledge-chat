"""Build data/synergists.json: the "Synergists" section on /begin/product/<slug>.

Glen, 1 December 2026 (platform tab, plan platform/plans/2026-12-01-synergist-ingredients.md):
list the single ingredients rated 7 or higher for a pathway whose effective dose is
500 mg a day or more, with dose ranges and buy links, at the bottom of each functional
formulation product page.

His rulings, each a typed "yes" in the platform tab:
  - count an ingredient when the LOW end of its dose range is 500 mg a day or more;
  - show only ingredients with a clear mg-a-day dose (the rest go to a review list);
  - link our own pure powder where we sell one ("yes at least for now"), see
    LINK_OUR_PURE_POWDERS; the chat's 3 October pure-powder rule is unchanged;
  - Amazon links carry the Associates tag healoasi02-20;
  - public, with no rank numbers;
  - illtowell.com product pages only;
  - a product's pathways are those where one of its own ingredients ranks 7 or higher;
    list qualifying ingredients it does not already contain, at most 6, highest rank first.

A capsule-best ingredient (formulation-33's form column, approved on Glen's card)
never links a loose powder alone: it gets a capsule link.

The doses and names below are written for the page, from ingredient_pathway_rank.dose_text.
Run locally whenever the ranks or formulas change; commit the output. Read-only on the DB.
    python3 scripts/build_synergists.py
"""
import json
import os
import re
import sqlite3
from urllib.parse import quote_plus

DB = os.path.expanduser("~/AI-Training/ingredients.db")
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PRODUCTS = os.path.join(ROOT, "data", "products.json")
OUT = os.path.join(ROOT, "data", "synergists.json")
# Formulation's own list for a product replaces the computed one (Glen, 2026-12-01: "use the
# formulation process to identify the synergists ... ingredients that would qualify except
# for dosage"). Shape: {"products": {"<slug>": {"ids": [ingredient ids], "source": "..."}}}
OVERRIDES = os.path.join(ROOT, "data", "synergist_overrides.json")

MIN_RANK = 7
MIN_DAILY_MG = 500
MAX_PER_PRODUCT = 6
AMAZON_TAG = "healoasi02-20"
# Glen, 1 Dec 2026: "yes at least for now". False drops every link to our own pure powders.
LINK_OUR_PURE_POWDERS = True
DISCLOSURE = "As an Amazon Associate, Healing Oasis earns from qualifying purchases."

POWDER, CAPSULE = "powder", "capsule"

# ingredients.db id -> page entry. form is formulation-33's column (1 Dec 2026).
#   ours:   our pure powder's product slug, linked only for a powder-form ingredient.
#   amazon: the Amazon search words.
SYNERGISTS = {
    # basis_mg: the low daily mg in the study row the dose line is written from. The build
    # fails if no qualifying row gives that figure, so the page cannot drift from the data.
    # same: words that mean a formula already contains it, in any form.
    8:    {"name": "Vitamin C", "dose": "1,000 to 2,000 mg a day, in divided doses",
           "basis_mg": 1000, "form": POWDER, "amazon": "vitamin C ascorbic acid powder",
           "same": ["ascorb", "vitamin c"]},
    17:   {"name": "Berberine", "caution": "Avoid if pregnant or nursing; check with your doctor first if you take blood sugar, blood pressure or blood-thinning medicine.", "dose": "1,500 mg a day, in 3 doses",
           "basis_mg": 1500, "form": CAPSULE, "amazon": "berberine capsules",
           "same": ["berberine", "dihydroberberine"]},
    19:   {"name": "Black seed oil", "dose": "2,000 to 3,000 mg of oil a day",
           "basis_mg": 2000, "form": CAPSULE, "amazon": "black seed oil softgels",
           "same": ["black seed", "nigella"]},
    22:   {"name": "N-acetyl cysteine (NAC)", "dose": "1,200 mg twice a day",
           "basis_mg": 2400, "form": CAPSULE, "amazon": "NAC N-acetyl cysteine capsules",
           "same": ["acetyl cysteine", "acetylcysteine", "acetyl-l-cysteine", "nac"]},
    36:   {"name": "Alpha-lipoic acid", "dose": "600 to 1,800 mg a day",
           "basis_mg": 600, "form": CAPSULE, "amazon": "alpha lipoic acid capsules",
           "same": ["lipoic", "lipoate"]},
    46:   {"name": "Magnesium L-threonate", "dose": "1 to 2 g a day",
           "basis_mg": 1000, "form": POWDER, "amazon": "magnesium l-threonate powder",
           "same": ["threonate"]},
    65:   {"name": "Ashwagandha root", "dose": "600 mg a day",
           "basis_mg": 600, "form": CAPSULE, "amazon": "ashwagandha root capsules",
           "same": ["ashwagandha", "withania"]},
    73:   {"name": "L-carnitine", "dose": "more than 2 g a day",
           "basis_mg": 2000, "form": POWDER, "amazon": "l-carnitine powder",
           "same": ["carnitine"]},
    79:   {"name": "CDP-choline (citicoline)", "dose": "500 mg a day",
           "basis_mg": 500, "form": POWDER, "amazon": "citicoline powder",
           "same": ["citicoline", "cdp-choline", "cdp choline"]},
    89:   {"name": "Reishi mushroom extract", "dose": "2,000 mg a day",
           "basis_mg": 2000, "form": CAPSULE, "amazon": "reishi mushroom extract capsules",
           "same": ["reishi", "ganoderma"]},
    108:  {"name": "Burdock root", "dose": "6 g of dried root a day, as tea",
           "basis_mg": 6000, "form": POWDER, "amazon": "burdock root tea organic",
           "note": "Easy to take as a tea.", "same": ["burdock", "arctium"]},
    131:  {"name": "Nicotinamide riboside", "dose": "1,000 mg a day",
           "basis_mg": 1000, "form": CAPSULE, "amazon": "nicotinamide riboside capsules",
           "same": ["nicotinamide riboside"]},
    162:  {"name": "Olive leaf extract", "dose": "1,000 mg a day, in 2 doses",
           "basis_mg": 1000, "form": CAPSULE, "amazon": "olive leaf extract capsules oleuropein",
           "same": ["olive leaf", "oleuropein", "olea europaea (folium"]},
    176:  {"name": "Modified citrus pectin", "caution": "Take it apart from your medicines and supplements, since pectin can reduce how well some are absorbed.", "dose": "14.4 g a day, in 3 doses",
           "basis_mg": 14400, "form": POWDER, "amazon": "modified citrus pectin powder",
           "same": ["citrus pectin"]},
    177:  {"name": "Coriander seed", "dose": "1,000 mg of seed powder a day",
           "basis_mg": 1000, "form": POWDER, "amazon": "coriander seed powder organic",
           "same": ["coriand", "cilantro"]},
    191:  {"name": "Sea buckthorn oil", "dose": "2 g of oil a day, with food",
           "basis_mg": 2000, "form": CAPSULE, "amazon": "sea buckthorn oil softgels",
           "same": ["buckthorn", "hippophae"]},
    202:  {"name": "L-carnosine", "dose": "1,000 to 2,000 mg a day, in 2 or 3 doses",
           "basis_mg": 1000, "form": POWDER, "ours": "lcarnosine", "amazon": "l-carnosine powder",
           "same": ["carnosine"]},
    205:  {"name": "L-lysine", "dose": "1,000 to 1,250 mg a day",
           "basis_mg": 1000, "form": POWDER, "amazon": "l-lysine powder",
           "same": ["lysine"]},
    253:  {"name": "Pantethine (active vitamin B5)", "dose": "900 mg a day, in 3 doses",
           "basis_mg": 900, "form": CAPSULE, "amazon": "pantethine capsules",
           "same": ["pantethine", "pantothen"]},
    260:  {"name": "Galacto-oligosaccharides (GOS)", "dose": "5.5 g a day",
           "basis_mg": 5500, "form": POWDER, "amazon": "galacto-oligosaccharides GOS powder",
           "same": ["galacto-oligo", "galactooligo"]},
    267:  {"name": "Aniseed", "dose": "3 g three times a day",
           "basis_mg": 9000, "form": POWDER, "amazon": "anise seed powder organic",
           "same": ["anise", "pimpinella"]},
    292:  {"name": "TUDCA", "dose": "1,750 mg a day",
           "basis_mg": 1750, "form": CAPSULE, "amazon": "TUDCA capsules",
           "same": ["tudca", "tauroursodeoxy"]},
    326:  {"name": "L-arginine", "caution": "Avoid after a recent heart attack; ask your doctor first if you take blood pressure, blood sugar or blood-thinning medicine.", "dose": "9 g a day, in 3 doses",
           "basis_mg": 9000, "form": POWDER, "amazon": "l-arginine powder",
           "same": ["arginine"]},
    349:  {"name": "Benfotiamine", "dose": "1,050 mg a day",
           "basis_mg": 1050, "form": POWDER, "amazon": "benfotiamine powder",
           "same": ["benfotiamine"]},
    360:  {"name": "Artichoke leaf extract", "dose": "600 mg a day",
           "basis_mg": 600, "form": CAPSULE, "amazon": "artichoke leaf extract capsules",
           "same": ["artichoke", "cynara", "cynarin"]},
    371:  {"name": "Chlorella", "dose": "3 g a day",
           "basis_mg": 3000, "form": POWDER, "ours": "chlorella-powder",
           "amazon": "chlorella powder broken cell wall", "same": ["chlorella"]},
    441:  {"name": "Glucomannan", "dose": "about 3 g a day, each dose with a full glass of water",
           "basis_mg": 3000, "form": POWDER, "amazon": "glucomannan konjac powder",
           "same": ["glucomannan", "konjac"]},
    496:  {"name": "Inositol", "dose": "600 mg a day",
           "basis_mg": 600, "form": POWDER, "ours": "inositol", "amazon": "inositol powder",
           "same": ["inositol"]},
    590:  {"name": "Moringa leaf", "dose": "5 to 10 g of leaf powder a day",
           "basis_mg": 5000, "form": POWDER, "ours": "miracle-tree",
           "amazon": "moringa leaf powder organic", "same": ["moringa", "miracle tree"]},
    965:  {"name": "Noni fruit extract", "dose": "975 mg a day",
           "basis_mg": 975, "form": CAPSULE, "amazon": "noni fruit extract capsules",
           "same": ["noni", "morinda"]},
    1005: {"name": "Palmitoylethanolamide (PEA)", "dose": "600 mg twice a day",
           "basis_mg": 1200, "form": CAPSULE, "amazon": "palmitoylethanolamide PEA capsules",
           "same": ["palmitoylethanolamide"]},
}

# Qualify by the data but held off the page for Glen (plan, "held for review").
HELD = {
    107: "Artichoke leaf: a second record of the same ingredient as 360 (640 mg a day, taken twice).",
    302: "Cocoa flavanols: newly qualifies at 900 mg a day; formulation has not classified its form.",
    233: "Wormwood: the study used a thujone-free extract, and a search link cannot make sure "
         "a buyer gets one (review round 2).",
    562: "C3G: the study dose is 208 mg of anthocyanins; 210 g is the black rice.",
    807: "Calcium pantothenate: 550 mg is a label line, not a study dose; may duplicate 253.",
    1007: "Mixed tocopherols: the study gave 800 mg alpha plus 800 mg gamma a day, above the upper limit.",
}

# Functional formulations only: capsules and the 30 g powders (review round 1 found a
# topical roll-on, a nail serum and resold oil drops).
FORMULATION_BOTTLES = {"30 Caps", "30 g"}

# A daily figure: an amount, then (within three words) a per-day marker. A per-dose figure
# taken twice or three times a day is multiplied. "up to" sets no minimum, so it is skipped.
_DAILY_RE = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*\d+(?:\.\d+)?)?\s*(mg|g)\b((?:\s+[A-Za-z.\-]+){0,3}?)\s*"
    r"(/\s*d(?:ay)?\b|a day\b|per day\b|daily\b|/d\b|each day\b|b\.i\.d\.?|t\.i\.d\.?)", re.I)
# "250 mg to 1,000 mg" -> "250-1000 mg", so the low end is read (fix-check round).
_SAME_UNIT_RANGE = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|g)\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)\s*\2\b", re.I)


def low_daily_mg(dose_text):
    """The low end of the first DAILY mg or g figure in dose_text, in mg. None when there is none."""
    t = _SAME_UNIT_RANGE.sub(r"\1-\3 \2", (dose_text or "").replace(",", ""))
    for m in _DAILY_RE.finditer(t):
        before = t[:m.start()]
        if re.search(r"up to\s*$", before, re.I):
            continue
        if re.search(r"(?:-|–|\bto)\s*$", before):
            continue          # the top of a range in mixed units: no clear low end
        said = ((m.group(3) or "") + " " + m.group(4)).lower()
        times = (3 if ("three times" in said or "thrice" in said or "t.i.d" in said)
                 else 2 if ("twice" in said or "b.i.d" in said) else 1)
        return float(m.group(1)) * (1000 if m.group(2).lower() == "g" else 1) * times
    return None


def is_orderable(p):
    """Mirrors dashboard.practitioner_portal.is_orderable for a link to our own product."""
    return bool(p) and not (p.get("inactive") or p.get("info_only") or p.get("waitlist_only")
                            or p.get("buyer_price"))


def contains(ing_id, own_ids, own_names):
    if ing_id in own_ids:
        return True
    words = SYNERGISTS.get(ing_id, {}).get("same", [])
    # Whole-word start, so "nac" never matches inside "spinach".
    return any(re.search(r"(?<![a-z])" + re.escape(w), n) for n in own_names for w in words)


def amazon_url(words):
    return f"https://www.amazon.com/s?k={quote_plus(words)}&tag={AMAZON_TAG}"


def entry(ing_id, live_slugs):
    s = SYNERGISTS[ing_id]
    links = []
    ours = s.get("ours")
    if s["form"] == POWDER and ours and LINK_OUR_PURE_POWDERS and ours in live_slugs:
        links.append({"label": "Our pure powder", "url": f"/begin/product/{ours}", "kind": "ours"})
    label = "Capsules on Amazon" if s["form"] == CAPSULE else "On Amazon"
    links.append({"label": label, "url": amazon_url(s["amazon"]), "kind": "amazon"})
    note = s.get("note") or ("Best taken in capsules." if s["form"] == CAPSULE
                             else "Easy to take as a powder.")
    # Every dosage line ends "or as guided" (Glen, 2026-10-31).
    out = {"name": s["name"], "dose": s["dose"] + ", or as guided", "form": s["form"],
           "note": note, "links": links}
    # Glen approved these three caution lines word for word, 2026-12-01.
    if s.get("caution"):
        out["caution"] = s["caution"]
    return out


def load_overrides(path):
    try:
        with open(path, encoding="utf-8") as f:
            return (json.load(f).get("products") or {})
    except FileNotFoundError:
        return {}


def build(db=DB, products_path=PRODUCTS, out_path=OUT, overrides_path=OVERRIDES):
    prods = json.load(open(products_path))["products"]
    live = {s for s, p in prods.items() if is_orderable(p)}
    by_fmp = {}
    for slug, p in prods.items():
        if (p.get("fmp_id") is not None and is_orderable(p)
                and p.get("bottle_type") in FORMULATION_BOTTLES):
            by_fmp.setdefault(str(p["fmp_id"]), []).append(slug)
    cx = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = cx.execute(
        "SELECT r.ingredient_id, r.canonical_id, r.rank, r.dose_text FROM ingredient_pathway_rank r "
        "JOIN canonical_pathways c ON c.id = r.canonical_id "
        "WHERE c.status <> 'retired' AND r.rank IS NOT NULL").fetchall()
    qualifying = {}          # pathway -> {ingredient: rank}
    pathways_of = {}         # ingredient -> {pathway: rank}
    found, basis = set(), {}
    for ing, pw, rank, dose in rows:
        pathways_of.setdefault(ing, {})[pw] = rank
        low = low_daily_mg(dose)
        if rank >= MIN_RANK and low is not None and low >= MIN_DAILY_MG:
            found.add(ing)
            basis.setdefault(ing, set()).add(round(low))
            if ing in SYNERGISTS:
                qualifying.setdefault(pw, {})[ing] = rank
    unknown = found - set(SYNERGISTS) - set(HELD)
    if unknown:
        raise SystemExit(f"qualifying ingredients with no page entry and no hold: {sorted(unknown)}")
    for ing in found & set(SYNERGISTS):
        if SYNERGISTS[ing]["basis_mg"] not in basis[ing]:
            raise SystemExit(f"ingredient {ing}: its dose line rests on {SYNERGISTS[ing]['basis_mg']} mg "
                             f"but the qualifying study rows give {sorted(basis[ing])}")
    own_ids, own_names = {}, {}
    for pid, ing, raw, name in cx.execute(
            "SELECT pi.product_id, pi.ingredient_id, pi.raw_name, i.name FROM product_ingredients pi "
            "LEFT JOIN ingredients i ON i.id = pi.ingredient_id"):
        for slug in by_fmp.get(str(pid), []):
            if ing is not None:
                own_ids.setdefault(slug, set()).add(ing)
            own_names.setdefault(slug, set()).update(
                x.lower() for x in (raw, name) if x)
    # The label names too: the formula records use abbreviations ("DHB", "ALCAR").
    for slug, p in prods.items():
        for x in p.get("ingredients") or []:
            n = x.get("name") if isinstance(x, dict) else x
            if n:
                own_names.setdefault(slug, set()).add(str(n).lower())
    products = {}
    for slug in sorted(own_ids):
        ings, names = own_ids[slug], own_names.get(slug, set())
        own_pathways = {pw for i in ings for pw, r in pathways_of.get(i, {}).items() if r >= MIN_RANK}
        best = {}
        for pw in own_pathways:
            for syn, rank in qualifying.get(pw, {}).items():
                if not contains(syn, ings, names):
                    best[syn] = max(best.get(syn, 0), rank)
        picked = sorted(best, key=lambda i: (-best[i], SYNERGISTS[i]["name"]))[:MAX_PER_PRODUCT]
        if picked:
            products[slug] = [str(i) for i in picked]
    for slug, o in load_overrides(overrides_path).items():
        if slug not in live or prods[slug].get("bottle_type") not in FORMULATION_BOTTLES:
            raise SystemExit(f"override for {slug}: not a live functional formulation")
        ids = list(dict.fromkeys(int(i) for i in o.get("ids") or []))   # no repeats
        missing = [i for i in ids if i not in SYNERGISTS]
        if missing:
            raise SystemExit(f"override for {slug}: no page entry for ingredients {missing}")
        # Formulation picks WHICH synergists; each still needs a qualifying daily study dose.
        unbacked = [i for i in ids if i not in found]
        if unbacked:
            raise SystemExit(f"override for {slug}: no qualifying study dose for {unbacked}")
        ids = [i for i in ids if not contains(i, own_ids.get(slug, set()), own_names.get(slug, set()))]
        if ids:
            products[slug] = [str(i) for i in ids[:MAX_PER_PRODUCT]]
        else:
            products.pop(slug, None)   # formulation says this formula has none
    used = sorted({int(i) for lst in products.values() for i in lst})
    out = {"_source": "scripts/build_synergists.py from ingredients.db ingredient_pathway_rank",
           "_ruled": "Glen, 2026-12-01, platform tab",
           "disclosure": DISCLOSURE,
           "ingredients": {str(i): entry(i, live) for i in used},
           "products": products}
    tmp = out_path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, out_path)
    return out


if __name__ == "__main__":
    o = build()
    print(f"{len(o['products'])} products, {len(o['ingredients'])} ingredients used")
