"""Which products the chat may offer to a child, or to a visitor who is nursing (card #1444).

Glen approved it on 2026-12-23: a blank product or ingredient record no longer counts as
cleared. The chat offers only allow-listed products to a child or a nursing mother.

The list is kept at INGREDIENT level, in data/child_nursing_allowlist.json. A product is
allowed for an audience only when it has a recipe and every ingredient in it is cleared for
that audience with decision "confirmed". "proposed" and "rejected" count as not cleared,
the same distinction ingredient_contraindication makes. A product with no recipe is never
allowed: nobody can clear what nobody can list.

It ships EMPTY. R&D found no table holding a child dose basis or a milk-transfer basis
(ingredient_contraindication: 30 rows, all eye conditions; ingredient_rda: adult figures
only). So today no product is allowed for either audience. Adding the first cleared
ingredient is a data change to the JSON file, never a code change.

Recipes come from the app's formulations and formulation_items tables, joined on
formulations.product_slug. They are read only once some ingredient is cleared.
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


def allowed_products(audiences, recipes, cleared_names) -> set:
    """Slugs whose recipe is non-empty and whose every ingredient is cleared for every one
    of `audiences`. `recipes` is {slug: [ingredient names]}."""
    need = [cleared_names.get(a, set()) for a in audiences]
    if not audiences or not all(need):
        return set()
    out = set()
    for slug, names in (recipes or {}).items():
        names = [norm_name(n) for n in names or []]
        if names and all(n and all(n in c for c in need) for n in names):
            out.add(slug)
    return out


def read_recipes(cx) -> dict:
    """{product slug: [ingredient names]} from formulations and formulation_items. A line
    whose ingredient has no name makes its product unclearable (an empty name)."""
    rows = cx.execute(
        "SELECT f.product_slug, COALESCE(NULLIF(TRIM(i.ingredient_name), ''), g.name) "
        "FROM formulations f JOIN formulation_items i ON i.formulation_id = f.id "
        "LEFT JOIN ingredients g ON g.id = i.ingredient_id "
        "WHERE f.product_slug IS NOT NULL AND f.product_slug <> ''").fetchall()
    out = {}
    for slug, name in rows:
        out.setdefault(str(slug).strip().lower(), []).append(name or "")
    return out


def recipes(connect) -> dict:
    """read_recipes through `connect()`, kept five minutes. Unreadable reads as no recipes."""
    with _LOCK:
        now = time.monotonic()
        if _CACHE["recipes"] is not None and now - _CACHE["recipes_at"] <= _TTL:
            return _CACHE["recipes"]
    try:
        with connect() as cx:
            got = read_recipes(cx)
    except Exception as e:  # noqa: BLE001 - fails closed
        print(f"[allowlist] recipes unreadable, no product allowed: {e!r}", flush=True)
        got = {}
    with _LOCK:
        _CACHE.update(recipes=got, recipes_at=time.monotonic())
    return got


def allowed_for(audiences, connect, path=None) -> set:
    """The slugs the chat may offer to these audiences. Recipes are read only when
    something is cleared, so the empty list costs no database read."""
    names = cleared(path)
    if not audiences or not all(names.get(a) for a in audiences):
        return set()
    return allowed_products(audiences, recipes(connect), names)
