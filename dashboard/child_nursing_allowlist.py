"""Which products the chat may offer to a child, or to a visitor who is nursing (card #1444).

Glen approved it on 2026-12-23: a blank product or ingredient record no longer counts as
cleared. The chat offers only allow-listed products to a child or a nursing mother.

The list is kept at INGREDIENT level, in data/child_nursing_allowlist.json. "proposed" and
"rejected" count as not cleared, the same distinction ingredient_contraindication makes.

A formula on file is not a bottle on the shelf (Glen, card #1766). Twenty-two products had
Bioavailability Blend, which holds 1 mg vinpocetine, taken out of their recipe, while the
bottles on sale were built before that and still hold it. B17 Max's last run used 34.5 mg
of the blend; its recipe lists only amygdalin and pangamic acid. So a recipe alone clears
nothing. Both sides must be clean, and they must agree.

A product is allowed for an audience only when ALL of these hold:
  1. Its recipe (formulation_items) is non-empty. The recipe is found through the product's
     fmp_id in data/products.json, matched to formulations.fmp_id. That is the same key
     product_sales, reorder and generate_panels_from_db use. formulations.product_slug is
     not used: the FileMaker import never fills it.
  2. Its newest production run has a non-empty ingredient list. Newest is the latest
     run_date, ties to the highest id, chosen BEFORE its items are read. An empty newest
     run, or one with only materials, is missing, never clean, and an older run with data
     is never reached past it (Immune Modulation's run 198 has no lines). If any run of the formula has a blank or non-ISO
     run_date, the newest cannot be told and the product is not cleared. An item_type of
     "material" (capsule shell, bottle, label) is left out. Every other item_type, blank
     and unknown included, counts as an ingredient.
  3. Every ingredient in the recipe and every ingredient in that run is cleared for every
     audience asked about. A line with no name clears nothing.
  4. The recipe and the run name the same ingredients, after norm_name. Any ingredient on
     one side and not the other leaves the product uncleared, whichever side is newer.
A product with no fmp_id, no formula, no recipe or no run is never allowed. Dates are not
reasoned about beyond picking the newest run: a stale run is simply what is compared.

It ships EMPTY. R&D found no table holding a child dose basis or a milk-transfer basis
(ingredient_contraindication: 30 rows, all eye conditions; ingredient_rda: adult figures
only). So today no product is allowed for either audience. Adding the first cleared
ingredient is a data change to the JSON file, never a code change.

Recipes and runs are read only once some ingredient is cleared, and kept five minutes.
Any failure reads as "nothing cleared": the gate fails closed."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

AUDIENCES = ("child", "nursing")

# What the chat says when the gate leaves nothing to offer. NOT APPROVED: card #1468 asks
# Glen for this sentence. Until he approves one it stays empty, and the chat adds no
# sentence of its own about it.
# TODO(card #1468): set the approved visitor-facing sentence here, word for word.
# Set here in code, never from the environment: a sentence a visitor reads goes through
# review and Glen's card (#1468), not a secrets store.
NO_PRODUCT_LINE = ""

# Card #1669 (Glen, approved 2026-12-28T22:48:34Z). Code adds these after the model's answer,
# word for word; the model never sees them, so it cannot reword them. They are copied byte for
# byte from knowledge/07 Knowledge-Base/chat-wording/2026-12-28-child-dosing-exchange-draft.md
# (md5 ee2a277e72eb22bf40777ec13d28d321): section 2a, section 3, and card #1643's two contact
# lines. tests/test_card_1669_mother_answer.py reads that file and checks every byte.
NURSING_LINES = (
    "With most remedies, Dr. Glen typically has the mother take the remedy for the baby, so it "
    "reaches the baby through breast milk.",
    "Please ask Dr. Glen before you start it, so he can check it suits you too.",
)
AGE_WEIGHT_LINE = ("When you contact Dr. Glen's team, please include your child's age and weight, "
                   "so he can guide the amount.")
CONTACT_LINES = (
    "To reach Dr. Glen's team, email support@remedymatch.com.",
    "If you would rather talk, or get no reply, call our office at (808) 217-9647 (Hawai'i time).",
)

FIXED_LINES = (*NURSING_LINES, AGE_WEIGHT_LINE, *CONTACT_LINES)


def gate_tail(kind, allowed=(), cautions=(), may_2a=True) -> list:
    """The paragraphs code adds after an answer the allow-list gate leaves without a product
    (card #1669), in order. Only when no product is allowed, for either audience. `cautions` are the served cautions of products the visitor named
    whose own caution says not while breastfeeding: then the nursing answer is that caution
    instead of section 2a. `may_2a` false (the caller's all-clear is missing) leaves 2a and
    the age line out. Never a question about whether she is breastfeeding."""
    if kind == "nursing" and not allowed:
        if cautions:
            return [*dict.fromkeys(cautions), *CONTACT_LINES]
        if not may_2a:
            # Card #1669: 2a fails closed. Without the all-clear, only the contact lines.
            return list(CONTACT_LINES)
        return [*NURSING_LINES, AGE_WEIGHT_LINE, *CONTACT_LINES]
    if kind == "child" and not allowed:
        # A mother nursing and asking about her child: the child's lines, and the caution of
        # a product she named that says not while breastfeeding.
        return [*dict.fromkeys(cautions), *CONTACT_LINES]
    return []

_FILE = Path(__file__).resolve().parent.parent / "data" / "child_nursing_allowlist.json"
# The same file app.py loads as _PRODUCTS (DATA_DIR / "products.json").
_PRODUCTS_FILE = Path(__file__).resolve().parent.parent / "data" / "products.json"
_CACHE = {"at": 0.0, "path": None, "cleared": None, "recipes_at": 0.0, "recipes": None}
_LOCK = threading.Lock()
_TTL = 300


def norm_name(name) -> str:
    return re.sub(r"\s+", " ", str(name or "").replace("™", "").replace("®", "")).strip().lower()


def read_cleared(path=None) -> dict:
    """{audience: {ingredient name}} of CONFIRMED clearances only. An unreadable file
    clears nothing."""
    out = {a: set() for a in AUDIENCES}
    try:
        with open(path or _FILE, encoding="utf-8") as f:
            data = json.load(f)
        for row in data.get("ingredients") or []:
            if not isinstance(row, dict):
                continue
            aud = str(row.get("audience") or "").strip().lower()
            name = norm_name(row.get("ingredient"))
            if aud in out and name and str(row.get("decision") or "").strip().lower() == "confirmed":
                out[aud].add(name)
    except Exception as e:  # noqa: BLE001 - fails closed
        print(f"[allowlist] child and nursing allow-list unreadable, nothing cleared: {e!r}", flush=True)
        return {a: set() for a in AUDIENCES}
    return out


def cleared(path=None) -> dict:
    """read_cleared, kept five minutes."""
    with _LOCK:
        now = time.monotonic()
        if _CACHE["cleared"] is None or _CACHE["path"] != path or now - _CACHE["at"] > _TTL:
            _CACHE.update(cleared=read_cleared(path), at=now, path=path)
        return _CACHE["cleared"]


def allowed_products(audiences, bottles, cleared_names) -> set:
    """Slugs cleared for every one of `audiences`. `bottles` is
    {slug: {"recipe": [names], "run": [names]}}: the recipe on file and the newest
    production run. Both must be non-empty, every name on both cleared, and the two name
    sets equal (card #1766). Anything else, a bare list included, clears nothing."""
    need = [cleared_names.get(a, set()) for a in audiences]
    if not audiences or not all(need):
        return set()
    out = set()
    for slug, b in (bottles or {}).items():
        if not isinstance(b, dict):
            continue
        recipe = [norm_name(n) for n in b.get("recipe") or []]
        run = [norm_name(n) for n in b.get("run") or []]
        if not recipe or not run:
            continue
        if not all(n and all(n in c for c in need) for n in recipe + run):
            continue
        if set(recipe) != set(run):
            continue
        out.add(slug)
    return out


def slugs_by_fmp(products) -> dict:
    """{fmp_id: [slugs]} from products.json's products. The key is products.json's fmp_id,
    the same one product_sales.slug_map_from_products_json reads, kept as a stripped string.
    Every slug is kept: an infoceutical twin shares its fmp_id with its pair."""
    out = {}
    for slug, p in (products or {}).items():
        fid = str((p or {}).get("fmp_id") or "").strip() if isinstance(p, dict) else ""
        if fid:
            out.setdefault(fid, []).append(str(slug).strip().lower())
    return out


def read_products(path=None) -> dict:
    """products.json's products. Raises when unreadable: the caller fails closed."""
    with open(path or _PRODUCTS_FILE, encoding="utf-8") as f:
        return (json.load(f) or {}).get("products") or {}


def _formulas(cx, fmp_slugs) -> dict:
    """{formulation id: [slugs]} for the formulations whose fmp_id a product carries."""
    out = {}
    for fid, fmp in cx.execute("SELECT id, fmp_id FROM formulations WHERE fmp_id IS NOT NULL").fetchall():
        slugs = fmp_slugs.get(str(fmp or "").strip())
        if slugs:
            out[fid] = slugs
    return out


def read_recipes(cx, fmp_slugs) -> dict:
    """{product slug: [ingredient names]} from formulation_items, reached through fmp_id.
    A line whose ingredient has no name makes its product unclearable (an empty name)."""
    forms = _formulas(cx, fmp_slugs)
    rows = cx.execute(
        "SELECT i.formulation_id, COALESCE(NULLIF(TRIM(i.ingredient_name), ''), g.name) "
        "FROM formulation_items i LEFT JOIN ingredients g ON g.id = i.ingredient_id").fetchall()
    out = {}
    for form_id, name in rows:
        for slug in forms.get(form_id, ()):
            out.setdefault(slug, []).append(name or "")
    return out


_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _newest_runs(cx, form_ids) -> dict:
    """{formulation id: newest run id}. Newest is the latest run_date, ties to the highest
    id. A formula with any run whose date is blank or not ISO is left out: which run is
    newest cannot be told, so it fails closed."""
    best, unsure = {}, set()
    for rid, form_id, day in cx.execute(
            "SELECT id, formulation_id, run_date FROM production_runs WHERE formulation_id IS NOT NULL").fetchall():
        if form_id not in form_ids:
            continue
        day = str(day or "").strip()
        if not _ISO_DAY.match(day):
            unsure.add(form_id)
            continue
        key = (day[:10], int(rid))
        if form_id not in best or key > best[form_id][0]:
            best[form_id] = (key, int(rid))
    return {f: v[1] for f, v in best.items() if f not in unsure}


def read_runs(cx, fmp_slugs) -> dict:
    """{product slug: [ingredient names]} of its formula's newest production run. An item
    of item_type "material" (capsule shell, bottle, label) is not an ingredient and is left
    out. Every other item_type, blank and unknown included, counts as an ingredient: that
    fails closed. The name is ingredients.name, else item_label. An item with neither
    makes its product unclearable (an empty name)."""
    forms = _formulas(cx, fmp_slugs)
    newest = _newest_runs(cx, set(forms))
    if not newest:
        return {}
    run_form = {rid: f for f, rid in newest.items()}
    marks = ",".join("?" * len(run_form))
    rows = cx.execute(
        "SELECT it.production_run_id, it.item_type, g.name, it.item_label "
        "FROM production_run_items it LEFT JOIN ingredients g ON g.id = it.ingredient_id "
        f"WHERE it.production_run_id IN ({marks})", tuple(run_form)).fetchall()
    out = {}
    for rid, kind, gname, label in rows:
        if str(kind or "").strip().lower() == "material":
            continue
        name = str(gname or "").strip() or str(label or "").strip()
        for slug in forms.get(run_form.get(rid), ()):
            out.setdefault(slug, []).append(name)
    return out


def read_bottles(cx, products) -> dict:
    """{slug: {"recipe": [names], "run": [names]}} for every product with an fmp_id and a
    formula. A side with nothing on file is an empty list, which clears nothing."""
    fmp_slugs = slugs_by_fmp(products)
    recipe, run = read_recipes(cx, fmp_slugs), read_runs(cx, fmp_slugs)
    return {s: {"recipe": recipe.get(s, []), "run": run.get(s, [])} for s in set(recipe) | set(run)}


def recipes(connect, products_path=None) -> dict:
    """read_bottles through `connect()`, kept five minutes. Unreadable reads as no
    products: nothing is cleared."""
    with _LOCK:
        now = time.monotonic()
        if _CACHE["recipes"] is not None and now - _CACHE["recipes_at"] <= _TTL:
            return _CACHE["recipes"]
    try:
        products = read_products(products_path)
        with connect() as cx:
            got = read_bottles(cx, products)
    except Exception as e:  # noqa: BLE001 - fails closed
        print(f"[allowlist] recipes or production runs unreadable, no product allowed: {e!r}", flush=True)
        got = {}
    with _LOCK:
        _CACHE.update(recipes=got, recipes_at=time.monotonic())
    return got


def allowed_for(audiences, connect, path=None) -> set:
    """The slugs the chat may offer to these audiences. Recipes and runs are read only
    when something is cleared, so the empty list costs no database read."""
    names = cleared(path)
    if not audiences or not all(names.get(a) for a in audiences):
        return set()
    return allowed_products(audiences, recipes(connect), names)
