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
    8:    {"name": "Vitamin C", "dose": "1,000 to 2,000 mg a day, in divided doses",
           "form": POWDER, "amazon": "vitamin C ascorbic acid powder"},
    17:   {"name": "Berberine", "dose": "1,500 mg a day, in 3 doses",
           "form": CAPSULE, "amazon": "berberine capsules"},
    19:   {"name": "Black seed oil", "dose": "2,000 to 3,000 mg of oil a day",
           "form": CAPSULE, "amazon": "black seed oil softgels"},
    22:   {"name": "N-acetyl cysteine (NAC)", "dose": "1,200 mg twice a day",
           "form": CAPSULE, "amazon": "NAC N-acetyl cysteine capsules"},
    36:   {"name": "Alpha-lipoic acid", "dose": "600 to 1,800 mg a day",
           "form": CAPSULE, "amazon": "alpha lipoic acid capsules"},
    46:   {"name": "Magnesium L-threonate", "dose": "1 to 2 g a day",
           "form": POWDER, "amazon": "magnesium l-threonate powder"},
    65:   {"name": "Ashwagandha root", "dose": "600 mg a day",
           "form": CAPSULE, "amazon": "ashwagandha root capsules"},
    73:   {"name": "L-carnitine", "dose": "2 g a day or more",
           "form": POWDER, "amazon": "l-carnitine powder"},
    79:   {"name": "CDP-choline (citicoline)", "dose": "500 mg a day",
           "form": POWDER, "amazon": "citicoline powder"},
    89:   {"name": "Reishi mushroom extract", "dose": "2,000 mg a day",
           "form": CAPSULE, "amazon": "reishi mushroom extract capsules"},
    108:  {"name": "Burdock root", "dose": "6 g of dried root a day, as tea",
           "form": POWDER, "amazon": "burdock root powder organic"},
    131:  {"name": "Nicotinamide riboside", "dose": "1,000 mg a day",
           "form": CAPSULE, "amazon": "nicotinamide riboside capsules"},
    162:  {"name": "Olive leaf extract", "dose": "1,000 mg a day, in 2 doses",
           "form": CAPSULE, "amazon": "olive leaf extract capsules oleuropein"},
    176:  {"name": "Modified citrus pectin", "dose": "up to 14.4 g a day, in 3 doses",
           "form": POWDER, "amazon": "modified citrus pectin powder"},
    177:  {"name": "Coriander seed", "dose": "1,000 mg of seed powder a day",
           "form": POWDER, "amazon": "coriander seed powder organic"},
    191:  {"name": "Sea buckthorn oil", "dose": "2 g of oil a day, with food",
           "form": CAPSULE, "amazon": "sea buckthorn oil softgels"},
    202:  {"name": "L-carnosine", "dose": "1,000 to 2,000 mg a day, in 2 or 3 doses",
           "form": POWDER, "ours": "lcarnosine", "amazon": "l-carnosine powder"},
    205:  {"name": "L-lysine", "dose": "1,000 to 1,250 mg a day",
           "form": POWDER, "amazon": "l-lysine powder"},
    233:  {"name": "Wormwood extract (thujone-free)", "dose": "1,500 mg a day, in 3 doses",
           "form": CAPSULE, "amazon": "wormwood capsules"},
    241:  {"name": "L-citrulline malate", "dose": "8 g, about an hour before exercise",
           "form": POWDER, "amazon": "l-citrulline malate powder"},
    253:  {"name": "Pantethine (active vitamin B5)", "dose": "900 mg a day, in 3 doses",
           "form": CAPSULE, "amazon": "pantethine capsules"},
    260:  {"name": "Galacto-oligosaccharides (GOS)", "dose": "5.5 g a day",
           "form": POWDER, "amazon": "galacto-oligosaccharides GOS powder"},
    267:  {"name": "Aniseed", "dose": "3 g three times a day",
           "form": POWDER, "amazon": "anise seed powder organic"},
    292:  {"name": "TUDCA", "dose": "1,750 mg a day",
           "form": CAPSULE, "amazon": "TUDCA capsules"},
    326:  {"name": "L-arginine", "dose": "9 g a day, in 3 doses",
           "form": POWDER, "amazon": "l-arginine powder"},
    349:  {"name": "Benfotiamine", "dose": "1,050 mg a day",
           "form": POWDER, "amazon": "benfotiamine powder"},
    360:  {"name": "Artichoke leaf extract", "dose": "600 mg a day",
           "form": CAPSULE, "amazon": "artichoke leaf extract capsules"},
    371:  {"name": "Chlorella", "dose": "3 g a day",
           "form": POWDER, "ours": "chlorella-powder", "amazon": "chlorella powder broken cell wall"},
    441:  {"name": "Glucomannan", "dose": "about 3 g a day, each dose with a full glass of water",
           "form": POWDER, "amazon": "glucomannan konjac powder"},
    496:  {"name": "Inositol", "dose": "600 mg a day",
           "form": POWDER, "ours": "inositol", "amazon": "inositol powder"},
    590:  {"name": "Moringa leaf", "dose": "5 to 10 g of leaf powder a day",
           "form": POWDER, "ours": "miracle-tree", "amazon": "moringa leaf powder organic"},
    692:  {"name": "Pea protein", "dose": "15 g, as a single serving",
           "form": POWDER, "ours": "hydrolyzed-pea-protein-powder", "amazon": "pea protein powder unflavored"},
    965:  {"name": "Noni fruit extract", "dose": "975 mg a day",
           "form": CAPSULE, "amazon": "noni fruit extract capsules"},
    1005: {"name": "Palmitoylethanolamide (PEA)", "dose": "600 mg twice a day",
           "form": CAPSULE, "amazon": "palmitoylethanolamide PEA capsules"},
}

# Qualify by the data but held off the page for Glen (plan, "held for review").
HELD = {
    562: "C3G: the study dose is 208 mg of anthocyanins; 210 g is the black rice.",
    807: "Calcium pantothenate: 550 mg is a label line, not a study dose; may duplicate 253.",
    1007: "Mixed tocopherols: the study gave 800 mg alpha plus 800 mg gamma a day, above the upper limit.",
}

_DOSE_RE = re.compile(r"(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*(\d+(?:\.\d+)?))?\s*(mg|g)\b")


def low_daily_mg(dose_text):
    """The low end of the first mg or g figure in dose_text, in mg. None when there is none."""
    m = _DOSE_RE.search((dose_text or "").replace(",", ""))
    if not m:
        return None
    return float(m.group(1)) * (1000 if m.group(3) == "g" else 1)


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
    note = ("Best taken in capsules." if s["form"] == CAPSULE
            else "Easy to take as a powder.")
    return {"name": s["name"], "dose": s["dose"], "form": s["form"], "note": note, "links": links}


def load_overrides(path):
    try:
        with open(path, encoding="utf-8") as f:
            return (json.load(f).get("products") or {})
    except FileNotFoundError:
        return {}


def build(db=DB, products_path=PRODUCTS, out_path=OUT, overrides_path=OVERRIDES):
    prods = json.load(open(products_path))["products"]
    live = {s for s, p in prods.items() if not p.get("inactive")}
    by_fmp = {}
    for slug, p in prods.items():
        if p.get("fmp_id") is not None and not p.get("inactive"):
            by_fmp.setdefault(str(p["fmp_id"]), []).append(slug)
    cx = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = cx.execute(
        "SELECT r.ingredient_id, r.canonical_id, r.rank, r.dose_text FROM ingredient_pathway_rank r "
        "JOIN canonical_pathways c ON c.id = r.canonical_id "
        "WHERE c.status <> 'retired' AND r.rank IS NOT NULL").fetchall()
    qualifying = {}          # pathway -> {ingredient: rank}
    pathways_of = {}         # ingredient -> {pathway: rank}
    found = set()
    for ing, pw, rank, dose in rows:
        pathways_of.setdefault(ing, {})[pw] = rank
        low = low_daily_mg(dose)
        if rank >= MIN_RANK and low is not None and low >= MIN_DAILY_MG:
            found.add(ing)
            if ing in SYNERGISTS:
                qualifying.setdefault(pw, {})[ing] = rank
    unknown = found - set(SYNERGISTS) - set(HELD)
    if unknown:
        raise SystemExit(f"qualifying ingredients with no page entry and no hold: {sorted(unknown)}")
    contents = {}
    for pid, ing in cx.execute("SELECT product_id, ingredient_id FROM product_ingredients "
                               "WHERE ingredient_id IS NOT NULL"):
        for slug in by_fmp.get(str(pid), []):
            contents.setdefault(slug, set()).add(ing)
    products = {}
    for slug, ings in sorted(contents.items()):
        own_pathways = {pw for i in ings for pw, r in pathways_of.get(i, {}).items() if r >= MIN_RANK}
        best = {}
        for pw in own_pathways:
            for syn, rank in qualifying.get(pw, {}).items():
                if syn not in ings:
                    best[syn] = max(best.get(syn, 0), rank)
        picked = sorted(best, key=lambda i: (-best[i], SYNERGISTS[i]["name"]))[:MAX_PER_PRODUCT]
        if picked:
            products[slug] = [str(i) for i in picked]
    for slug, o in load_overrides(overrides_path).items():
        if slug not in live:
            raise SystemExit(f"override for {slug}: not a live product")
        ids = [int(i) for i in o.get("ids") or []]
        missing = [i for i in ids if i not in SYNERGISTS]
        if missing:
            raise SystemExit(f"override for {slug}: no page entry for ingredients {missing}")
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
