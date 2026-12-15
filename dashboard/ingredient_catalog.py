"""Ingredients + sources catalog — FMP-migrated raw-material master in chat_log.db.
Mirrors dashboard/shipping.py conventions (idempotent schema, _connect, db_path kwarg)."""
from __future__ import annotations
import json, os, sqlite3
from pathlib import Path
from typing import Optional

from dashboard._core_edit import (
    _set_core as _set_core_field,
    _unlock_core as _unlock_core_field,
    _coerce_core,
)
from dashboard import dbwrite

_ING_CORE = {"name", "form", "common_names", "par_level", "par_level_unit"}
_SRC_CORE = {"price_per_unit", "unit_size", "unit_type", "sku", "shipping_quote",
             "supplier_id", "supplier_name"}


def _default_db_path() -> str:
    base = os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent.parent))
    return str(Path(base) / "chat_log.db")


def _connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    from dashboard import db
    cx = db.connect(db_path or _default_db_path())
    cx.row_factory = sqlite3.Row
    cx.execute("PRAGMA foreign_keys = ON")
    return cx


def _add_col(cx: sqlite3.Connection, table: str, col: str, decl: str) -> None:
    """Idempotent ALTER TABLE ADD COLUMN."""
    from dashboard import db
    if db.backend_of(cx) == "postgres":
        have = {r[0] for r in cx.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name=? AND table_schema=current_schema()", (table,)).fetchall()}
    else:
        have = {r[1] for r in cx.execute(f"PRAGMA table_info({table})")}
    if col not in have:
        cx.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")


def init_ingredients_schema(cx: sqlite3.Connection) -> None:
    from dashboard import db
    pg = db.backend_of(cx) == "postgres"
    if pg:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS suppliers (
              id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
              fmp_id TEXT, company TEXT NOT NULL,
              address_street TEXT, address_city TEXT, address_province TEXT, address_postal_code TEXT,
              email TEXT, phone_business TEXT, phone_cell TEXT, phone_fax TEXT, url TEXT,
              qb_id TEXT, active INTEGER,
              notes TEXT, extras TEXT,
              created_at TEXT DEFAULT (now()::text), updated_at TEXT DEFAULT (now()::text)
            )""")
    else:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS suppliers (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              fmp_id TEXT, company TEXT NOT NULL,
              address_street TEXT, address_city TEXT, address_province TEXT, address_postal_code TEXT,
              email TEXT, phone_business TEXT, phone_cell TEXT, phone_fax TEXT, url TEXT,
              qb_id TEXT, active INTEGER,
              notes TEXT, extras TEXT,
              created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now'))
            )""")
    cx.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_suppliers_fmp ON suppliers(fmp_id) WHERE fmp_id IS NOT NULL")
    if pg:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS ingredients (
              id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
              fmp_id TEXT, name TEXT NOT NULL, form TEXT, status TEXT,
              common_names TEXT, canonical_id INTEGER REFERENCES ingredients(id),
              extras TEXT,
              inci_name TEXT, cas_number TEXT, hygroscopic_rating TEXT, solubility TEXT,
              stability_notes TEXT, spec_notes TEXT, notes TEXT,
              created_at TEXT DEFAULT (now()::text), updated_at TEXT DEFAULT (now()::text)
            )""")
    else:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS ingredients (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              fmp_id TEXT, name TEXT NOT NULL, form TEXT, status TEXT,
              common_names TEXT, canonical_id INTEGER REFERENCES ingredients(id),
              extras TEXT,
              inci_name TEXT, cas_number TEXT, hygroscopic_rating TEXT, solubility TEXT,
              stability_notes TEXT, spec_notes TEXT, notes TEXT,
              created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now'))
            )""")
    cx.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ingredients_fmp ON ingredients(fmp_id) WHERE fmp_id IS NOT NULL")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_ingredients_canon ON ingredients(canonical_id)")
    if pg:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS ingredient_sources (
              id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
              fmp_id TEXT,
              ingredient_id INTEGER REFERENCES ingredients(id),
              supplier_id INTEGER REFERENCES suppliers(id),
              supplier_name TEXT, sku TEXT,
              price_per_unit DOUBLE PRECISION, unit_size DOUBLE PRECISION, unit_type TEXT, shipping_quote DOUBLE PRECISION,
              extras TEXT,
              preferred INTEGER DEFAULT 0, lead_time_days INTEGER,
              minimum_order DOUBLE PRECISION, minimum_order_unit TEXT, notes TEXT,
              created_at TEXT DEFAULT (now()::text), updated_at TEXT DEFAULT (now()::text)
            )""")
    else:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS ingredient_sources (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              fmp_id TEXT,
              ingredient_id INTEGER REFERENCES ingredients(id),
              supplier_id INTEGER REFERENCES suppliers(id),
              supplier_name TEXT, sku TEXT,
              price_per_unit DOUBLE PRECISION, unit_size DOUBLE PRECISION, unit_type TEXT, shipping_quote DOUBLE PRECISION,
              extras TEXT,
              preferred INTEGER DEFAULT 0, lead_time_days INTEGER,
              minimum_order DOUBLE PRECISION, minimum_order_unit TEXT, notes TEXT,
              created_at TEXT DEFAULT (datetime('now')), updated_at TEXT DEFAULT (datetime('now'))
            )""")
    cx.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_ingsrc_fmp ON ingredient_sources(fmp_id) WHERE fmp_id IS NOT NULL")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_ingsrc_ing ON ingredient_sources(ingredient_id)")
    # Override-protection columns (idempotent — safe on existing DBs)
    _add_col(cx, "ingredients", "overrides", "TEXT")
    _add_col(cx, "ingredients", "par_level", "DOUBLE PRECISION")
    _add_col(cx, "ingredients", "par_level_unit", "TEXT")
    _add_col(cx, "ingredient_sources", "overrides", "TEXT")
    # One-time backfill: promote par_level/par_level_unit out of extras JSON
    if pg:
        cx.execute("""UPDATE ingredients
                      SET par_level = CAST(extras::jsonb ->> 'par_level' AS DOUBLE PRECISION),
                          par_level_unit = extras::jsonb ->> 'par_level_unit'
                      WHERE par_level IS NULL AND extras::jsonb ->> 'par_level' IS NOT NULL""")
    else:
        cx.execute("""UPDATE ingredients
                      SET par_level = CAST(json_extract(extras,'$.par_level') AS REAL),
                          par_level_unit = json_extract(extras,'$.par_level_unit')
                      WHERE par_level IS NULL AND json_extract(extras,'$.par_level') IS NOT NULL""")
    cx.commit()


def search_ingredients(q="", limit=50, offset=0, db_path=None):
    with _connect(db_path) as cx:
        rows = cx.execute(
            "SELECT * FROM ingredients WHERE LOWER(name) LIKE LOWER(?) "
            "ORDER BY name, id LIMIT ? OFFSET ?",      # names repeat: id keeps pages whole
            (f"%{q}%", int(limit), int(offset)),
        ).fetchall()
    return [dict(r) for r in rows]


def get_ingredient(ingredient_id, db_path=None):
    with _connect(db_path) as cx:
        r = cx.execute("SELECT * FROM ingredients WHERE id=?", (ingredient_id,)).fetchone()
    return dict(r) if r else None


def list_sources_for_ingredient(ingredient_id, db_path=None):
    with _connect(db_path) as cx:
        rows = cx.execute("""
            SELECT s.*, sup.company AS company
            FROM ingredient_sources s LEFT JOIN suppliers sup ON sup.id = s.supplier_id
            WHERE s.ingredient_id = ?
            ORDER BY s.preferred DESC, s.price_per_unit
        """, (ingredient_id,)).fetchall()
    return [dict(r) for r in rows]


def list_suppliers(q="", limit=50, offset=0, db_path=None):
    with _connect(db_path) as cx:
        rows = cx.execute(
            "SELECT * FROM suppliers WHERE LOWER(company) LIKE LOWER(?) "
            "ORDER BY company, id LIMIT ? OFFSET ?",
            (f"%{q}%", int(limit), int(offset)),
        ).fetchall()
    return [dict(r) for r in rows]


def get_supplier(supplier_id, db_path=None):
    with _connect(db_path) as cx:
        r = cx.execute("SELECT * FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
    return dict(r) if r else None


_ING_CURATED = {"inci_name","cas_number","hygroscopic_rating","solubility","stability_notes","spec_notes","notes"}
_SRC_CURATED = {"lead_time_days","minimum_order","minimum_order_unit","notes"}
_SUP_CURATED = {"notes"}


def _update_allowed(table, row_id, fields, allowed, db_path):
    cols = {k: v for k, v in (fields or {}).items() if k in allowed}
    if not cols:
        return
    sets = ", ".join(f"{k}=?" for k in cols) + ", updated_at=datetime('now')"
    with _connect(db_path) as cx:
        cx.execute(f"UPDATE {table} SET {sets} WHERE id=?", (*cols.values(), row_id))
        cx.commit()


def update_ingredient_curated(ingredient_id, fields, db_path=None):
    _update_allowed("ingredients", ingredient_id, fields, _ING_CURATED, db_path)


def update_source_curated(source_id, fields, db_path=None):
    _update_allowed("ingredient_sources", source_id, fields, _SRC_CURATED, db_path)


def update_supplier(supplier_id, fields, db_path=None):
    _update_allowed("suppliers", supplier_id, fields, _SUP_CURATED, db_path)


def set_preferred_source(source_id, db_path=None):
    with _connect(db_path) as cx:
        row = cx.execute("SELECT ingredient_id FROM ingredient_sources WHERE id=?", (source_id,)).fetchone()
        if not row:
            return
        cx.execute("UPDATE ingredient_sources SET preferred=0, updated_at=datetime('now') WHERE ingredient_id=?", (row["ingredient_id"],))
        cx.execute("UPDATE ingredient_sources SET preferred=1, updated_at=datetime('now') WHERE id=?", (source_id,))
        cx.commit()


# ---------------------------------------------------------------------------
# Console-create helpers. fmp_id stays NULL (importer-invisible) unless the caller names
# the FileMaker row, so a later import updates this row instead of adding a second one.
# ---------------------------------------------------------------------------

_ING_CREATABLE = _ING_CORE | _ING_CURATED               # name/form/common_names/par_*/curated
_SUP_CREATABLE = {"company", "address_street", "address_city", "address_province",
                  "address_postal_code", "email", "phone_business", "phone_cell",
                  "phone_fax", "url", "notes"}
_SRC_CREATABLE = {"ingredient_id", "supplier_id", "supplier_name", "sku", "price_per_unit",
                  "unit_size", "unit_type", "shipping_quote", "preferred", "lead_time_days",
                  "minimum_order", "minimum_order_unit", "notes"}
_SRC_NUMERIC_EXTRA = {"minimum_order", "lead_time_days", "shipping_quote", "supplier_id", "ingredient_id"}


def _insert_allowed(table, fields, allowed, required, numeric_extra=None, db_path=None):
    """Insert a row using only columns in `allowed` (injection guard: cols are f-string interpolated).

    Raises ValueError for any field not in `allowed` BEFORE building SQL — the allowlist
    is the only injection guard, exactly mirroring E1's `_set_core` allowlist check.
    """
    fields = fields or {}
    for k in fields:
        if k not in allowed:
            raise ValueError(f"{k} is not a creatable field of {table}")
    for req in required:
        if str(fields.get(req) if fields.get(req) is not None else "").strip() == "":
            raise ValueError(f"{req} is required")
    cols, vals = [], []
    for k, v in fields.items():
        cols.append(k)
        vals.append(_coerce_core(k, v, numeric_extra=numeric_extra))
    if not cols:
        raise ValueError("no fields to insert")
    with _connect(db_path) as cx:
        new_id = dbwrite.insert_returning_id(cx,
            f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' for _ in cols)})", vals)
        cx.commit()
        return int(new_id)


# Columns scripts/import_ingredients_from_fmp.py writes. On a row linked to FileMaker, the
# ones filled in here are locked (overrides), because the app is the primary record
# (Glen, card #1221, 15 Dec 2026) and an import writes FileMaker's value even when blank.
_ING_IMPORTED = _ING_CORE
_SRC_IMPORTED = _SRC_CORE | {"ingredient_id"}


def _filled(row, columns):
    out = {c for c in columns
           if str(row.get(c) if row.get(c) is not None else "").strip() not in ("", "[]")}
    if out & {"supplier_id", "supplier_name"}:      # together, or a row names two companies
        out |= {"supplier_id", "supplier_name"}
    return sorted(out)


def _checked_fmp_id(table, fields, db_path=None):
    """Fields with a clean fmp_id: digits only, and not already on a row of this table."""
    f = dict(fields or {})
    if "fmp_id" not in f:
        return f
    fid = str(f["fmp_id"] if f["fmp_id"] is not None else "").strip()
    if not fid:
        del f["fmp_id"]
        return f
    if not (fid.isascii() and fid.isdigit()) or fid.startswith("0"):
        raise ValueError("fmp_id must be a FileMaker record number")
    with _connect(db_path) as cx:
        row = cx.execute(f"SELECT id FROM {table} WHERE fmp_id=?", (fid,)).fetchone()
    if row:
        raise ValueError(f"FileMaker record {fid} is already in the app, as {table} {row['id']}")
    f["fmp_id"] = fid
    return f


def create_ingredient(fields, db_path=None) -> int:
    """Create a new ingredient. Give fmp_id to link it to its FileMaker raw."""
    f = _checked_fmp_id("ingredients", fields, db_path)
    allowed = _ING_CREATABLE | {"fmp_id"}
    if f.get("fmp_id") and set(f) <= allowed:
        f["overrides"], allowed = json.dumps(_filled(f, _ING_IMPORTED)), allowed | {"overrides"}
    return _insert_allowed("ingredients", f, allowed, {"name"}, db_path=db_path)


def link_ingredient_to_fmp(ingredient_id, fmp_id, db_path=None) -> None:
    """Link an ingredient made in the app to its FileMaker raw. Never relinks one."""
    fid = _checked_fmp_id("ingredients", {"fmp_id": fmp_id}, db_path).get("fmp_id")
    if not fid:
        raise ValueError("fmp_id is required")
    with _connect(db_path) as cx:
        row = cx.execute("SELECT * FROM ingredients WHERE id=?", (ingredient_id,)).fetchone()
        if not row:
            raise ValueError(f"no ingredient {ingredient_id}")
        row = dict(row)
        locked = set(json.loads(row["overrides"] or "[]")) | set(_filled(row, _ING_IMPORTED))
        cur = cx.execute("UPDATE ingredients SET fmp_id=?, overrides=?, updated_at=datetime('now') "
                         "WHERE id=? AND fmp_id IS NULL",
                         (fid, json.dumps(sorted(locked)), ingredient_id))
        cx.commit()
    if not cur.rowcount:
        raise ValueError(f"ingredient {ingredient_id} is already linked to FileMaker {row['fmp_id']}")


def create_supplier(fields, db_path=None) -> int:
    """Create a new supplier with fmp_id=NULL (console-created, importer-invisible)."""
    return _insert_allowed("suppliers", fields, _SUP_CREATABLE, {"company"}, db_path=db_path)


def create_source(ingredient_id, fields, db_path=None) -> int:
    """Create a new ingredient_source row linking to an existing ingredient.

    fmp_id, when given, links it to its FileMaker ingredients_supplier row.
    Validates the ingredient exists; injects ingredient_id; if `preferred` is truthy,
    calls set_preferred_source after insert to clear other preferred flags.
    """
    with _connect(db_path) as cx:
        parent = cx.execute("SELECT fmp_id FROM ingredients WHERE id=?", (ingredient_id,)).fetchone()
    if not parent:
        raise ValueError(f"no ingredient {ingredient_id}")
    f = {**_checked_fmp_id("ingredient_sources", fields, db_path), "ingredient_id": ingredient_id}
    # An import finds the parent by its FileMaker id; without one it would detach the source.
    if f.get("fmp_id") and not parent["fmp_id"]:
        raise ValueError(f"ingredient {ingredient_id} is not linked to FileMaker, so its source cannot be")
    # Robust truthiness (callers incl. the email collector may send 1/"1"/true/2/etc.);
    # normalize the stored flag to 0/1 so WHERE preferred=1 always matches.
    _pref = f.get("preferred")
    want_pref = (_pref in (1, True)) or (str(_pref).strip().lower() in ("1", "true", "yes")) \
        or (isinstance(_pref, (int, float)) and not isinstance(_pref, bool) and _pref != 0)
    if "preferred" in f:
        f["preferred"] = 1 if want_pref else 0
    allowed = _SRC_CREATABLE | {"fmp_id"}
    if f.get("fmp_id") and set(f) <= allowed:
        f["overrides"], allowed = json.dumps(_filled(f, _SRC_IMPORTED)), allowed | {"overrides"}
    sid = _insert_allowed("ingredient_sources", f, allowed, set(),
                          numeric_extra=_SRC_NUMERIC_EXTRA, db_path=db_path)
    if want_pref:
        set_preferred_source(sid, db_path=db_path)   # unsets others for this ingredient
    return sid


# Tables that point at an ingredient and are NOT moved by a merge. A row in any of them
# means the duplicate is in use (a formula, a PO, stock, a production run, research), and
# re-pointing those is a judgment, not cleanup. The merge refuses instead.
_MERGE_BLOCKERS = ("formulation_items", "inventory_txns", "production_run_items",
                   "po_items", "supplier_quotes", "ingredient_pathways", "pathway_atoms")


def merge_duplicate_ingredient(dup_id, into_id, db_path=None) -> dict:
    """Fold a console-created duplicate into the record it duplicates.

    Moves the duplicate's ingredient_sources onto `into_id`, then deletes it. Written
    for the 2026-09-18 FMSP46 canary, which minted four duplicates of existing records.

    Refuses (ValueError) unless every one of these holds:
      - the two ids differ and both exist
      - the duplicate has NO fmp_id: an FMP-imported record is never deleted here
      - nothing names the duplicate as its canonical_id
      - no row in _MERGE_BLOCKERS points at the duplicate
    """
    from dashboard import db
    dup_id, into_id = int(dup_id), int(into_id)
    if dup_id == into_id:
        raise ValueError("an ingredient cannot be merged into itself")
    with _connect(db_path) as cx:
        dup = cx.execute("SELECT id, fmp_id FROM ingredients WHERE id=?", (dup_id,)).fetchone()
        into = cx.execute("SELECT id FROM ingredients WHERE id=?", (into_id,)).fetchone()
        if not dup:
            raise ValueError(f"no ingredient {dup_id}")
        if not into:
            raise ValueError(f"no ingredient {into_id}")
        if str(dup["fmp_id"] or "").strip():
            raise ValueError(f"ingredient {dup_id} came from FileMaker; only a "
                             "console-created duplicate can be merged away")
        if cx.execute("SELECT 1 FROM ingredients WHERE canonical_id=? LIMIT 1",
                      (dup_id,)).fetchone():
            raise ValueError(f"ingredient {dup_id} is another record's canonical_id")
        used = [t for t in _MERGE_BLOCKERS
                if db.column_exists(cx, t, "ingredient_id")
                and cx.execute(f"SELECT 1 FROM {t} WHERE ingredient_id=? LIMIT 1",
                               (dup_id,)).fetchone()]
        if used:
            raise ValueError(f"ingredient {dup_id} is in use by {', '.join(used)}")
        moved = cx.execute("UPDATE ingredient_sources SET ingredient_id=? WHERE ingredient_id=?",
                           (into_id, dup_id)).rowcount
        cx.execute("DELETE FROM ingredients WHERE id=?", (dup_id,))
        cx.commit()
    return {"merged": dup_id, "into": into_id, "sources_moved": moved}


# ---------------------------------------------------------------------------
# Core-field editing (FMP override tracking)
# ---------------------------------------------------------------------------

def set_ingredient_core(row_id, field, value, db_path=None):
    """Write a core ingredient field and record it in the overrides set."""
    _set_core_field(_connect, "ingredients", _ING_CORE, row_id, field, value, db_path=db_path)


def unlock_ingredient_core(row_id, field, db_path=None):
    """Remove a field from the ingredient overrides set (value unchanged)."""
    _unlock_core_field(_connect, "ingredients", _ING_CORE, row_id, field, db_path=db_path)


def set_source_core(row_id, field, value, db_path=None):
    """Write a core ingredient_sources field and record it in the overrides set."""
    _set_core_field(_connect, "ingredient_sources", _SRC_CORE, row_id, field, value, db_path=db_path,
                    numeric_extra=_SRC_NUMERIC_EXTRA)


def unlock_source_core(row_id, field, db_path=None):
    """Remove a field from the ingredient_sources overrides set (value unchanged)."""
    _unlock_core_field(_connect, "ingredient_sources", _SRC_CORE, row_id, field, db_path=db_path)
