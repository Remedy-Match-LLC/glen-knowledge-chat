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
  1. It reaches exactly ONE formulation, and that formulation's recipe (formulation_items)
     is non-empty. The formulation is found through the product's fmp_id in
     data/products.json, matched to formulations.fmp_id (stripped). That is the key
     product_sales, reorder and generate_panels_from_db use. formulations.product_slug is
     not used: the FileMaker import never fills it. Recipe and run are checked per
     formulation, never merged; a product reached by two formulations is not cleared.
  2. That formulation's newest production run has a non-empty ingredient list. Newest is
     the latest run_date, parsed strictly and compared in full, chosen BEFORE its items
     are read, from one query that returns the runs with their items. An empty newest run,
     or one with only materials, is missing, never clean, and an older run with data is
     never reached past it (Immune Modulation's run 198 has no lines). If any run of the
     formula has a run_date that does not parse (blank, 2025-02-30, "2025-01-01garbage"),
     or two runs share the newest date with different ingredients, the newest cannot be
     told and the product is not cleared. So does a run dated more than a day past now
     (UTC). A line is a material (capsule shell, bottle, label), and left out, only when
     it has a material_id and no ingredient_id. item_type is not trusted: every other
     line, blank and unknown types included, counts as an ingredient.
     If ANY production run has formulation_id NULL, nothing is cleared at all. Such a run
     failed to link to its formula, and it may be the newest run of any product. The
     importer keeps id_fk_product out of production_runs.extras, so it cannot be traced
     here. Prod had one such run on 2026-12-30 (193 runs, 192 linked), so nothing clears
     until that is fixed. It costs nothing today: the cleared list is empty.
     Follow-up: the import keeps id_fk_product; then block only the formulas an orphan
     may belong to.
  3. Every ingredient in the recipe and every ingredient in that run is cleared for every
     audience asked about. A line with no name clears nothing. A line whose typed name and
     linked ingredient differ counts both names, so either one uncleared blocks.
  4. The recipe and the run name the same ingredients, after norm_name. Any ingredient on
     one side and not the other leaves the product uncleared, whichever side is newer.
A product with no fmp_id, no formula, no recipe or no run is never allowed. Dates are not
reasoned about beyond picking the newest run: a stale run is simply what is compared.

It ships EMPTY. R&D found no table holding a child dose basis or a milk-transfer basis
(ingredient_contraindication: 30 rows, all eye conditions; ingredient_rda: adult figures
only). So today no product is allowed for either audience. Adding the first cleared
ingredient is a data change to the JSON file, never a code change.

Recipes and runs are read only once some ingredient is cleared, and kept five minutes for
the same sources only. A slow read never overwrites a newer one. Any failure reads as "nothing cleared": the gate fails closed."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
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

# Card #1791 (Glen approved the new design for card #1740). Every answer on the child and
# nursing paths ends with this line, exactly once, written by code whatever the branch.
SAFETY_LINE = ("If your child may have swallowed something and you need urgent support, call Poison "
               "Control at 1-800-222-1222 or your doctor now. In an emergency, call 911.")
# Card #1791, round 2: shown in place of the children's paragraph when its stored copy fails
# to load, so a child's capsule question never gets the model's own dosing text.
TITRATION_FALLBACK = "See how to give remedies to young children: https://clinicalpraxis.com/titration"

_TITRATION = {}


def titration_block() -> str:
    """Card #1791 (Glen, card #1779): the titration page's children's paragraph, whole, then
    its link. Empty when the stored copy fails its hash. Only a good load is kept, so a
    failed one is tried again on the next request."""
    if "block" in _TITRATION:
        return _TITRATION["block"]
    try:
        from dashboard import titration_paragraph
        block = titration_paragraph.answer_block()
    except Exception:  # noqa: BLE001 - nothing, never a broken import
        block = ""
    if block:
        _TITRATION["block"] = block
    return block


FIXED_LINES = (*NURSING_LINES, AGE_WEIGHT_LINE, *CONTACT_LINES, SAFETY_LINE, TITRATION_FALLBACK)


def fixed_lines() -> tuple:
    """Every line code writes, the children's paragraph included when it loads. These never
    go back to the model and are taken out before a second pass adds them again."""
    block = titration_block()
    return (*FIXED_LINES, block) if block else FIXED_LINES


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
_CACHE = {"at": 0.0, "path": None, "cleared": None, "recipes_at": 0.0, "recipes": None,
          "recipes_key": None, "gen": 0}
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


def _line_names(*names) -> list:
    """Every distinct name one line carries. A line whose typed name and linked ingredient
    differ names both, so either one uncleared blocks. A line with no name is [""]."""
    out = {}
    for n in names:
        n = str(n or "").strip()
        if n and norm_name(n) not in out:
            out[norm_name(n)] = n
    return list(out.values()) or [""]


def read_recipes(cx, form_ids) -> dict:
    """{formulation id: [ingredient names]} from formulation_items, for `form_ids`. A line
    counts its ingredient_name and its linked ingredient's name, both when they differ."""
    out = {}
    for form_id, typed, linked in cx.execute(
            "SELECT i.formulation_id, i.ingredient_name, g.name "
            "FROM formulation_items i LEFT JOIN ingredients g ON g.id = i.ingredient_id").fetchall():
        if form_id in form_ids:
            out.setdefault(form_id, []).extend(_line_names(typed, linked))
    return out


def _run_when(value):
    """run_date parsed strictly, or None. A bare YYYY-MM-DD is that day at midnight. Anything
    longer must be a valid ISO datetime whose 11th character is "T" or a space. 2025-02-30
    and "2025-01-01garbage" are None."""
    s = str(value or "").strip()
    try:
        d = date.fromisoformat(s[:10])
        if len(s) == 10:
            return datetime(d.year, d.month, d.day)
        if s[10] not in "T ":
            return None
        when = datetime.fromisoformat(s)
        return when if when.date() == d else None
    except (ValueError, IndexError, TypeError):
        return None


class OrphanRun(Exception):
    """A production run with no formulation_id: it may be any product's newest run."""


def _utcnow():
    return datetime.now(timezone.utc)


# A run may be dated at most this far past now (UTC). Anything later is a typo, and would
# hide every real run behind it.
_FUTURE_MARGIN = timedelta(days=1)


def read_runs(cx, form_ids) -> dict:
    """{formulation id: [ingredient names]} of each formula's newest production run, for
    `form_ids`. The runs and their items come from ONE statement, so nothing can land
    between choosing the run and reading what it holds.

    The newest run is chosen BEFORE its items are looked at: the latest parsed run_date,
    compared in full (a timestamp is not cut to its day). An empty newest run is never
    passed over for an older one with data. A formula is left out, so it clears nothing,
    when any of its runs has a date that does not parse, when its dates cannot be compared,
    or when two runs share the newest date and hold different ingredients. A run dated more
    than a day past now (UTC) also makes the newest unknown.

    A line is a material (capsule shell, bottle, label), and left out, only when it has a
    material_id AND no ingredient_id. item_type is not trusted: a line with an
    ingredient_id is an ingredient whatever its type, and a line with neither id counts as
    an ingredient by its label. An item counts its ingredient's name and its item_label,
    both when they differ."""
    ids = [f for f in form_ids]
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    runs = {}
    for rid, form_id, day, item_id, ing_id, mat_id, gname, label in cx.execute(
            "SELECT r.id, r.formulation_id, r.run_date, it.id, it.ingredient_id, it.material_id, g.name, "
            "it.item_label "
            "FROM production_runs r "
            "LEFT JOIN production_run_items it ON it.production_run_id = r.id "
            "LEFT JOIN ingredients g ON g.id = it.ingredient_id "
            f"WHERE r.formulation_id IN ({marks}) OR r.formulation_id IS NULL", tuple(ids)).fetchall():
        if form_id is None:
            raise OrphanRun(f"production run {rid} has no formulation_id")
        run = runs.setdefault(form_id, {}).setdefault(int(rid), {"day": day, "names": []})
        if item_id is None or (mat_id is not None and ing_id is None):
            continue
        run["names"].extend(_line_names(gname, label))
    limit = _utcnow() + _FUTURE_MARGIN
    out = {}
    for form_id, by_id in runs.items():
        when = {rid: _run_when(r["day"]) for rid, r in by_id.items()}
        if any(w is None for w in when.values()):
            continue
        if any(w > (limit if w.tzinfo else limit.replace(tzinfo=None)) for w in when.values()):
            continue                            # dated in the future: the newest is unknown
        try:
            top = max(when.values())
            tied = sorted(rid for rid, w in when.items() if w == top)
        except TypeError:                       # a timezone on some dates and not others
            continue
        if len({frozenset(norm_name(n) for n in by_id[rid]["names"]) for rid in tied}) != 1:
            continue
        out[form_id] = by_id[tied[-1]]["names"]
    return out


def read_bottles(cx, products) -> dict:
    """{slug: {"recipe": [names], "run": [names]}} for every product with an fmp_id and a
    formula. Recipe and run are read PER FORMULATION and never merged: a slug reached by
    more than one formulation clears nothing. A side with nothing on file is an empty
    list, which clears nothing."""
    forms = _formulas(cx, slugs_by_fmp(products))
    by_slug = {}
    for form_id, slugs in forms.items():
        for slug in slugs:
            by_slug.setdefault(slug, []).append(form_id)
    try:
        run = read_runs(cx, set(forms))
    except OrphanRun as e:
        print(f"[allowlist] {e}; no product allowed until runs carry id_fk_product", flush=True)
        return {}
    recipe = read_recipes(cx, set(forms))
    out = {}
    for slug, ids in by_slug.items():
        if len(ids) != 1:
            out[slug] = {"recipe": [], "run": [], "why": "several formulations"}
            continue
        out[slug] = {"recipe": recipe.get(ids[0], []), "run": run.get(ids[0], [])}
    return out


def _source_key(connect, products_path) -> tuple:
    """What the bottle map was read from: the products file, and the connect function.
    app.py builds `lambda: db.connect(LOG_DB)` afresh on every call, so a function is known
    by its code, its closure and the globals it names, held by reference, not by its own
    identity. Anything else is known by itself."""
    code = getattr(connect, "__code__", None)
    if code is None:
        parts = (connect,)
    else:
        cells = []
        for c in getattr(connect, "__closure__", None) or ():
            try:
                cells.append(c.cell_contents)
            except ValueError:
                cells.append(None)
        g = getattr(connect, "__globals__", {}) or {}
        parts = (code, getattr(connect, "__self__", None), *cells,
                 *(g[n] for n in code.co_names if n in g))
    return (str(products_path), parts)


def _same_source(a, b) -> bool:
    return (a is not None and b is not None and a[0] == b[0] and len(a[1]) == len(b[1])
            and all(x is y for x, y in zip(a[1], b[1])))


def recipes(connect, products_path=None) -> dict:
    """read_bottles through `connect()`, kept five minutes for the same sources only.
    Unreadable reads as no products: nothing is cleared.

    The entry is stamped with the time its read BEGAN. Each read takes a generation number
    under the lock, and publishes only if no later read has started since, so a slow read
    never overwrites a newer one. Its own caller still gets what it read."""
    key = _source_key(connect, products_path or _PRODUCTS_FILE)
    with _LOCK:
        began = time.monotonic()
        if (_CACHE["recipes"] is not None and _same_source(_CACHE["recipes_key"], key)
                and began - _CACHE["recipes_at"] <= _TTL):
            return _CACHE["recipes"]
        _CACHE["gen"] += 1
        gen = _CACHE["gen"]
    try:
        products = read_products(products_path)
        with connect() as cx:
            got = read_bottles(cx, products)
    except Exception as e:  # noqa: BLE001 - fails closed
        print(f"[allowlist] recipes or production runs unreadable, no product allowed: {e!r}", flush=True)
        got = {}
    with _LOCK:
        if _CACHE["gen"] == gen:
            _CACHE.update(recipes=got, recipes_at=began, recipes_key=key)
    return got


def allowed_for(audiences, connect, path=None) -> set:
    """The slugs the chat may offer to these audiences. Recipes and runs are read only
    when something is cleared, so the empty list costs no database read."""
    names = cleared(path)
    if not audiences or not all(names.get(a) for a in audiences):
        return set()
    return allowed_products(audiences, recipes(connect), names)
