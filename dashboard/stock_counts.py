"""Bottle counts on the shelf, per product (Glen, 2026-11-06).

Plan: platform/plans/2026-11-06-stock-counts-in-the-app.md. Every rule below is his.

- Each product may carry a count of bottles on the shelf. A product with NO count row
  stays on sale: a missing count never blocks a sale, so nothing goes dark on day one.
- At 0 or below, the product is refused exactly like a hand-set `out_of_stock` flag, by
  the one predicate (practitioner_portal.waitlist_block), with the line
  "{name} is out of stock." A hand-set flag still wins over a count.
- A bottle leaves the count when an order is PAID. A cancelled order puts it back, and
  one made live again takes it off again. GrooveKart sends no paid signal, so its orders
  come off the count on arrival.
- Bundles take one bottle (times the component qty) from each product inside them.
- Made-to-order products (`made_to_order` in the catalog) are never counted. Nor are
  custom ones ("in Terrain Restore" in the name) or drop-shipped ones (DROP_SHIPPED).
- Every change is one row in `stock_log`: slug, delta, new count, who, when, why, order.
- Glen and Rae are emailed when a product falls to LOW_STOCK_AT bottles or fewer, and
  when it falls below one month of average sales. Once per crossing.

How an order moves stock: sync_order(). It locks the order row, re-reads its CURRENT
status, works out what the order should hold off the shelf now, and moves only the
difference. `stock_order_moves` holds, per (order, slug), `qty` (what the order has
accounted for) and `taken` (what it actually took off a count). So paying twice, a
pay/cancel race, a reinstated order, an edited order and a webhook retry all converge on
the same answer, and none double-counts. A sale made before a product's last count was
set is already reflected in that count, so it never comes off it.

The whole feature sits behind STOCK_COUNTS_ENABLED (default off). Off, nothing here reads
or writes the database and every caller behaves exactly as before. Turning it on with no
counts entered changes nothing either: no count means on sale, and nothing to decrement.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dashboard import db


def hst_today() -> str:
    """Today's date in Hilo, as YYYY-MM-DD. A delivery dated today is due today."""
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Pacific/Honolulu")).date().isoformat()


# stock_order_moves row for a settled $0 order whose bottles wait for their
# delivered date. It holds nothing, and it is removed when the bottles go out.
HELD_MARK = "~held"


def delivery_due(total_cents, delivered_on, today=None) -> bool:
    """Whether a $0 order's bottles should be off the shelf yet. A $0 order with a
    delivered date leaves the shelf on that date (Glen, 2026-11-22: "all"). With no
    date, or any order that costs money, it leaves when it is paid, as before."""
    d = str(delivered_on or "").strip()[:10]
    if int(total_cents or 0) != 0 or not d:
        return True
    return d <= (today or hst_today())

FLAG = "STOCK_COUNTS_ENABLED"
LOW_STOCK_AT = 3                  # Glen, 2026-11-06: "yes" to 3 bottles or fewer


def low_stock_at(p, avg) -> int:
    """The low-stock alert level for one product. Glen, 2026-11-06: "For Infoceuticals, set
    the alert level to zero, unless the average monthly use is 1 or more, then set it to
    1." Every other product alerts at LOW_STOCK_AT."""
    name = str((p or {}).get("name") or "").lower() if isinstance(p, dict) else ""
    if "infoceutical" in name:
        return 1 if float(avg or 0) >= 1 else 0
    return LOW_STOCK_AT


def month_alert_applies(p, avg) -> bool:
    """Whether the one-month-supply alert can fire. Glen, 2026-11-06: Infoceuticals skip
    it "if they sell less than 1 a month for now"."""
    name = str((p or {}).get("name") or "").lower() if isinstance(p, dict) else ""
    a = float(avg or 0)
    if "infoceutical" in name and a < 1:
        return False
    return a > 0
AVG_WINDOW_DAYS = 365             # average monthly sales over the last 12 months
DEDUPE_DAYS = 14                  # a line within 14 days of another source's line is one sale
RECONCILE_DAYS = 30               # the self-heal looks back this far
ZERO_CACHE_SECONDS = 5.0          # how stale the sold-out set may be in another worker
AVG_CACHE_SECONDS = 600.0
SEND_RETRY_AFTER_SECONDS = 3600   # a send left 'pending' this long (a crash) is retried
CONSOLE_URL = "https://illtowell.com/console/stock"
_DAYS_PER_MONTH = 30.4375

_DB_PATH_FN = None
_CATALOG_FN = None
_LOCK = threading.Lock()
_ZERO = {"path": None, "at": 0.0, "slugs": frozenset()}
_AVG = {"path": None, "at": 0.0, "avg": {}}


def enabled() -> bool:
    """Read live, so a Doppler flip on redeploy and a test monkeypatch both apply."""
    return os.environ.get(FLAG, "").strip().lower() in ("1", "true", "yes", "on")


ALERT_EMAIL_FLAG = "STOCK_ALERT_EMAILS"


def alert_emails_on() -> bool:
    """Off unless set. Glen, 2026-11-06: "Stop sending emails about inventory to Rae. I
    handle that. ... Please don't send separate email about each item. ... We'll want an
    on-screen summary list, not emails right now." The Stock page shows the list instead."""
    return os.environ.get(ALERT_EMAIL_FLAG, "").strip().lower() in ("1", "true", "yes", "on")


def set_db_path_fn(fn):
    """app.py registers `lambda: LOG_DB`, so the predicate reads the orders database."""
    global _DB_PATH_FN
    _DB_PATH_FN = fn


def set_catalog_fn(fn):
    """app.py registers its in-memory catalog ({slug: product})."""
    global _CATALOG_FN
    _CATALOG_FN = fn


def db_path() -> str:
    if _DB_PATH_FN is not None:
        return str(_DB_PATH_FN())
    root = os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent.parent))
    return str(Path(root) / "chat_log.db")


def _catalog(catalog=None) -> dict:
    if catalog is not None:
        return catalog
    if _CATALOG_FN is not None:
        return _CATALOG_FN() or {}
    from dashboard import wholesale_pricing
    return wholesale_pricing._load_catalog()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _invalidate_zero():
    """A count changed: the sold-out set is stale. The average is not."""
    with _LOCK:
        _ZERO["path"] = None


def _invalidate():
    """Both caches (tests)."""
    with _LOCK:
        _ZERO["path"] = None
        _AVG["path"] = None


def _safe_rollback(cx):
    try:
        cx.rollback()
    except Exception:  # noqa: BLE001
        pass


# ── schema ──────────────────────────────────────────────────────────────────────

_INITED = set()


def ensure_tables(cx):
    """init_tables once per process per database path (review round 3)."""
    key = db_path()
    if key not in _INITED:
        init_tables(cx)
        _INITED.add(key)


def _forget_tables():
    """A missing table after ensure_tables: the database was replaced. Re-init next time."""
    _INITED.discard(db_path())


def init_tables(cx):
    # set_at: when the count was last SET by hand. Sales before it are in the count.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_counts (
        slug       TEXT PRIMARY KEY,
        count      INTEGER NOT NULL,
        set_at     TEXT NOT NULL,
        updated_at TEXT NOT NULL)""")
    # Append only. Nothing updates or deletes a row here.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_log (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        slug      TEXT NOT NULL,
        delta     INTEGER NOT NULL,
        new_count INTEGER NOT NULL,
        who       TEXT NOT NULL DEFAULT '',
        logged_at TEXT NOT NULL,
        reason    TEXT NOT NULL DEFAULT '',
        order_id  INTEGER)""")
    cx.execute("CREATE INDEX IF NOT EXISTS ix_stock_log_slug ON stock_log(slug)")
    # Per (order, slug): qty the order has accounted for, and bottles it actually took
    # off a count. sync_order moves only the difference to what it should hold now.
    # sold_at: when the order first went live, never updated (a re-payment re-stamps
    # orders.paid_at; this does not move). Slug '' with qty 0 marks an order synced
    # with nothing to count, so the self-heal skips it.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_order_moves (
        order_id   INTEGER NOT NULL,
        slug       TEXT NOT NULL,
        qty        INTEGER NOT NULL DEFAULT 0,
        taken      INTEGER NOT NULL DEFAULT 0,
        sold_at    TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (order_id, slug))""")
    # A row means this alert's crossing is open. Deleted when the condition clears.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_alerts (
        slug     TEXT NOT NULL,
        kind     TEXT NOT NULL,
        fired_at TEXT NOT NULL,
        PRIMARY KEY (slug, kind))""")
    # Delivery per recipient: 'pending' while a send is in flight, then 'sent' or
    # 'failed'. A failed (or long-pending) one is retried by the next check.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_alert_sends (
        slug         TEXT NOT NULL,
        kind         TEXT NOT NULL,
        recipient    TEXT NOT NULL,
        state        TEXT NOT NULL,
        attempted_at TEXT NOT NULL,
        PRIMARY KEY (slug, kind, recipient))""")
    # GrooveKart product names that matched no catalog product, for the console page.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_unmatched_names (
        name       TEXT PRIMARY KEY,
        times      INTEGER NOT NULL DEFAULT 0,
        qty        INTEGER NOT NULL DEFAULT 0,
        first_seen TEXT NOT NULL,
        last_seen  TEXT NOT NULL,
        last_ref   TEXT NOT NULL DEFAULT '')""")
    # One row per GrooveKart delivery, so a redelivered webhook lists nothing twice.
    cx.execute("""CREATE TABLE IF NOT EXISTS stock_gk_deliveries (
        delivery_key TEXT PRIMARY KEY,
        seen_at      TEXT NOT NULL)""")
    cx.commit()
    # sync_order reads orders.delivered_on, so it must exist before the first sync
    # after a deploy, whoever creates the orders table (review round 1).
    try:
        cx.execute("ALTER TABLE orders ADD COLUMN delivered_on TEXT")
        cx.commit()
    except Exception:  # noqa: BLE001  already there, or no orders table yet
        _safe_rollback(cx)


# ── the predicate ───────────────────────────────────────────────────────────────

# Never on the shelf, so never counted, and a count can never take them off sale.
# Glen, 2026-11-06: "15-plate water ionizers are not stocked, they are drop shipped, so
# zero on shelf. Available for sale." Then: "the 9-plate water ionizer is also not
# stocked, but available, so zero on shelf still means it is available for purchase."
DROP_SHIPPED = frozenset({"water-ionizer-15plate", "water-ionizer-9plate"})
# Counted, and alerted on, but a count at 0 never takes them off sale. Glen, 2026-11-06:
# "5-plate ionizer has stock paid for on the shelf at the manufacturer, starting with 5
# units ... always keep it showing available for sale."
#
# Card 1870, 2026-12-31. Glen: "Zinc Taste test is orderable, as I can make it the same
# day." So zinc-taste-test, and zinc-taste-test-drops, which is the same bottle: production
# confirmed 2026-12-31 that FileMaker holds one record (155) and both slugs live only here.
# clear-lens-eye-drops is NOT in his words. It follows card 1870's approved baseline:
# a product that sold in the last two months stays on sale at 0. It sold on 22 Nov 2026.
ALWAYS_ON_SALE = frozenset({"water-ionizer-5plate", "zinc-taste-test", "zinc-taste-test-drops",
                            "clear-lens-eye-drops"})
# Counted, and alerted on, but never taken off sale by a count at 0: any product whose
# name holds one of these. The catalog has no range field, so the name is the selector.
# Card 1870, 2026-12-31. Glen: "Infoceuticals are always buyable. If we are back-ordered,
# we place an order so we can ship it out within a matter of days."
ALWAYS_ON_SALE_NAME_PARTS = ("infoceutical",)
# Glen, 2026-11-06: "all items with names that include \"in terrain restore\" are custom."
# Then: "Products with \"HomeoEnergetic\" are custom made as needed."
CUSTOM_NAME_PARTS = ("in terrain restore", "homeoenergetic")


def not_counted_why(p, slug=None):
    """Why a product carries no count ("a bundle", "made to order", "custom",
    "drop shipped"), or None when it can be counted."""
    p = p if isinstance(p, dict) else {}
    slug = slug or p.get("slug")
    if p.get("bundle"):
        return "a bundle"
    if p.get("made_to_order"):
        return "made to order"
    nm = " ".join(str(p.get("name") or "").lower().split())
    if any(part in nm or part in nm.replace(" ", "").replace("-", "")
           for part in CUSTOM_NAME_PARTS):
        return "custom"
    if slug in DROP_SHIPPED:
        return "drop shipped"
    return None


def countable(p, slug=None) -> bool:
    """Whether a product can carry a count. Made-to-order never does (Glen, question 3).
    Nor does a custom or drop-shipped one. A bundle does not either: its components are
    counted."""
    return not_counted_why(p, slug) is None


def zero_slugs() -> frozenset:
    """Slugs counted at 0 or below. Cached briefly; any read failure fails OPEN (an
    empty set), because a missing count never blocks a sale."""
    path = db_path()
    now = time.monotonic()
    with _LOCK:
        if _ZERO["path"] == path and now - _ZERO["at"] < ZERO_CACHE_SECONDS:
            return _ZERO["slugs"]
    slugs = frozenset()
    try:
        cx = db.connect(path)
        try:
            slugs = frozenset(r[0] for r in cx.execute(
                "SELECT slug FROM stock_counts WHERE count <= 0").fetchall())
        finally:
            cx.close()
    except Exception as e:  # noqa: BLE001  (no table yet, or the DB is unreachable)
        if "no such table" not in str(e) and "does not exist" not in str(e):
            print(f"[stock] sold-out read failed, nothing blocked: {e!r}", flush=True)
    with _LOCK:
        _ZERO.update(path=path, at=now, slugs=slugs)
    return slugs


def always_on_sale(slug, p) -> bool:
    """Whether a count at 0 leaves `slug` on sale: listed by slug in ALWAYS_ON_SALE, or
    named in ALWAYS_ON_SALE_NAME_PARTS (the Infoceuticals, card 1870). It is still
    counted. A hand-set out_of_stock or waitlist_only flag still refuses it."""
    if slug in ALWAYS_ON_SALE:
        return True
    nm = " ".join(str((p or {}).get("name") or "").lower().split()) if isinstance(p, dict) else ""
    return any(part in nm for part in ALWAYS_ON_SALE_NAME_PARTS)


def is_counted_out(slug, p) -> bool:
    """True when the flag is on and `slug` is counted at 0 or below. Flag off: False,
    with no database access at all."""
    if not enabled() or not slug or always_on_sale(slug, p) or not countable(p, slug):
        return False
    return slug in zero_slugs()


# ── reading ─────────────────────────────────────────────────────────────────────

def get_count(cx, slug):
    r = cx.execute("SELECT count FROM stock_counts WHERE slug=?", (slug,)).fetchone()
    return None if r is None else int(r[0])


def _count_row(cx, slug):
    """(count, set_at) or None."""
    r = cx.execute("SELECT count, set_at FROM stock_counts WHERE slug=?", (slug,)).fetchone()
    return None if r is None else (int(r[0]), r[1])


def log_for(cx, slug, limit=50):
    rows = cx.execute(
        "SELECT slug, delta, new_count, who, logged_at, reason, order_id FROM stock_log "
        "WHERE slug=? ORDER BY id DESC LIMIT ?", (slug, int(limit))).fetchall()
    keys = ("slug", "delta", "new_count", "who", "logged_at", "reason", "order_id")
    return [dict(zip(keys, tuple(r))) for r in rows]


# ── writing ─────────────────────────────────────────────────────────────────────

def _append_log(cx, slug, delta, new_count, who, reason, order_id=None):
    cx.execute(
        "INSERT INTO stock_log (slug, delta, new_count, who, logged_at, reason, order_id) "
        "VALUES (?,?,?,?,?,?,?)",
        (slug, int(delta), int(new_count), str(who or ""), _now(), str(reason or ""),
         (int(order_id) if order_id is not None else None)))


def _lock_count(cx, slug):
    """Lock one count row for this transaction. A no-op UPDATE: on Postgres it takes the
    row lock (as SELECT ... FOR UPDATE would); on SQLite it takes the write lock, so no
    other writer commits in between. Returns whether the row exists."""
    return cx.execute("UPDATE stock_counts SET updated_at=updated_at WHERE slug=?",
                      (slug,)).rowcount == 1


def set_count(cx, slug, count, *, who, reason, catalog=None):
    """Set a product's count (a shelf count, a delivery). Logs the exact change from the
    value it overwrote. Returns {"slug", "count", "delta"}. Raises ValueError on a bad
    slug, count or reason."""
    cat = _catalog(catalog)
    slug = (slug or "").strip()
    p = cat.get(slug)
    if not p:
        raise ValueError(f"unknown product: {slug}")
    if not countable(p, slug):
        raise ValueError(f"{p.get('name') or slug} is not counted ({not_counted_why(p, slug)})")
    try:
        n = int(count)
    except (TypeError, ValueError):
        raise ValueError("count must be a whole number")
    if n < 0:
        raise ValueError("count cannot be negative")
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("a reason is required")
    ensure_tables(cx)
    now = _now()
    try:
        cur = cx.execute(
            "INSERT INTO stock_counts (slug, count, set_at, updated_at) VALUES (?,?,?,?) "
            "ON CONFLICT (slug) DO NOTHING", (slug, n, now, now))
        if cur.rowcount == 1:
            old = 0
        else:
            _lock_count(cx, slug)
            old = get_count(cx, slug)
            cx.execute("UPDATE stock_counts SET count=?, set_at=?, updated_at=? WHERE slug=?",
                       (n, now, now, slug))
        delta = n - old
        _append_log(cx, slug, delta, n, who, reason)
        cx.commit()
    except Exception:
        _safe_rollback(cx)
        raise
    _invalidate_zero()
    check_alerts(cx, [slug], catalog=cat)
    return {"slug": slug, "count": n, "delta": delta}


def _parse_qty(v, default):
    if v is None or v == "":
        return default
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _line_slug_qty(it):
    """(slug, qty) for one stored order line. A GrooveKart line carries its matched
    product as stock_slug and its quantity as stock_qty (set at ingestion). A line with
    no quantity is one bottle; an explicit 0 or less is none."""
    slug = str(it.get("slug") or it.get("stock_slug") or "").strip()
    raw = it.get("qty") if it.get("qty") not in (None, "") else it.get("stock_qty")
    return slug, _parse_qty(raw, 1)


def units_for_items(items, catalog) -> dict:
    """{slug: bottles} for an order's lines. Bundles expand to their ACTIVE components
    times each component's qty, at any depth, with a cycle guard (as waitlist_block
    walks them). A retired slug follows `superseded_by`. Membership lines and
    made-to-order products carry nothing. Lines with no slug are skipped."""
    from dashboard.products import superseded_slug
    out = {}

    def _add(slug, qty, seen):
        slug = superseded_slug(slug, catalog) if slug else slug
        p = catalog.get(slug) if slug else None
        if p and p.get("bundle"):
            for comp in (p.get("bundle_component_slugs") or []):
                cs = (comp or {}).get("slug")
                cp = catalog.get(cs) if cs else None
                if not cp or cp.get("inactive") or cs in seen:
                    continue
                cq = max(1, _parse_qty((comp or {}).get("qty"), 1))
                _add(cs, qty * cq, seen | {cs})
            return
        if p and not countable(p, slug):
            return
        out[slug] = out.get(slug, 0) + qty

    for it in (items or []):
        if not isinstance(it, dict):
            continue
        slug, qty = _line_slug_qty(it)
        if not slug or it.get("kind") == "membership" or slug.startswith("membership:"):
            continue
        if qty > 0:
            _add(slug, qty, {slug})
    return out


def _parse_items(raw):
    try:
        items = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return []
    return items if isinstance(items, list) else []


def _apply(cx, slug, delta, *, who, reason, order_id):
    """Add `delta` to a count (negative takes bottles off) and log it. Caller holds the
    transaction."""
    cx.execute("UPDATE stock_counts SET count = count + ?, updated_at=? WHERE slug=?",
               (int(delta), _now(), slug))
    _append_log(cx, slug, delta, get_count(cx, slug), who, reason, order_id)


def sync_order(cx, order_id, catalog=None):
    """Make the shelf reflect this order as it stands NOW. Never raises.

    Locks the order row (a no-op UPDATE: a row lock on Postgres, the write lock on
    SQLite), re-reads its status, and works out what it should hold off the shelf:
    its bottles when it is live (paid, or a GrooveKart order, and not cancelled), else
    none. Only the difference from what it already holds moves. A cancel committed
    first means a later pay hook finds it cancelled and takes nothing. Returns
    {slug: new_count} for counts that moved."""
    if not enabled():
        return {}
    try:
        cat = _catalog(catalog)
        ensure_tables(cx)
        if cx.execute("UPDATE orders SET updated_at=updated_at WHERE id=?",
                      (int(order_id),)).rowcount != 1:
            cx.commit()
            return {}
        r = cx.execute("SELECT status, pay_status, source, items_json, "
                       "COALESCE(paid_at, created_at), total_cents, delivered_on "
                       "FROM orders WHERE id=?", (int(order_id),)).fetchone()
        status, pay, source, items_json, now_sold, total, delivered_on = tuple(r)
        gk = source == "groovekart"
        rows = cx.execute("SELECT slug, qty, taken, sold_at FROM stock_order_moves "
                          "WHERE order_id=?", (int(order_id),)).fetchall()
        real = [row for row in rows if row[0] and row[0] != HELD_MARK]
        was_held = any(row[0] == HELD_MARK for row in rows)
        held = {row[0]: (int(row[1]), int(row[2])) for row in real}
        live = (status or "") != "cancelled" and (pay == "paid" or gk)
        # A $0 order dated for a later day keeps its bottles on the shelf until then.
        # Only one whose bottles have not yet left: once out, its date labels the
        # statement and moves nothing (review round 3).
        dated = not gk and int(total or 0) == 0 and bool(str(delivered_on or "").strip())
        if (live and dated and not delivery_due(total, delivered_on)
                and not any(int(row[1]) > 0 for row in real)):
            cx.execute("INSERT INTO stock_order_moves (order_id, slug, qty, taken, "
                       "sold_at, updated_at) VALUES (?,?,?,?,?,?) "
                       "ON CONFLICT (order_id, slug) DO NOTHING",
                       (int(order_id), HELD_MARK, 0, 0, str(now_sold or ""), _now()))
            cx.commit()
            return {}
        who = "groovekart" if gk else "order"
        want = units_for_items(_parse_items(items_json), cat) if live else {}
        # When the order first went live, from this log, not orders.paid_at, which a
        # second payment re-stamps (review round 3).
        sold_at = min([str(row[3]) for row in rows if row[0] != HELD_MARK]
                      or [str(now_sold or "")])
        # Held bottles stayed on the shelf through any recount, so when they go out
        # they come off the count as it stands now.
        release = live and was_held
        if release:
            sold_at = _now()
        moved = {}
        for slug in sorted(set(want) | set(held)):
            q, t = held.get(slug, (0, 0))
            d = want.get(slug, 0)
            if d == q and (live or t == 0):
                continue
            counted = _lock_count(cx, slug)
            row = _count_row(cx, slug) if counted else None
            # An order first sold before the product's count was last set is already
            # in that count. It never takes from it, and a cancel never puts back what
            # it took before the count, which would inflate it (review round 3).
            pre = row is not None and sold_at < str(row[1] or "")
            new_q = d if live else 0
            if pre or not counted:
                new_t = 0
                apply = 0
            else:
                new_t = max(0, t + (d - q)) if live else 0
                apply = t - new_t
            if apply:
                ref = (f"cancelled order #{order_id}" if not live else
                       f"GrooveKart order #{order_id}" if gk else f"paid order #{order_id}")
                _apply(cx, slug, apply, who=who, reason=ref, order_id=order_id)
                moved[slug] = get_count(cx, slug)
            if slug in held:
                cx.execute("UPDATE stock_order_moves SET qty=?, taken=?, updated_at=? "
                           "WHERE order_id=? AND slug=?",
                           (new_q, new_t, _now(), int(order_id), slug))
            else:
                cx.execute("INSERT INTO stock_order_moves (order_id, slug, qty, taken, "
                           "sold_at, updated_at) VALUES (?,?,?,?,?,?)",
                           (int(order_id), slug, new_q, new_t, sold_at, _now()))
        if release:
            # Every row now dates from the release, or an older empty row would make
            # the order look sold before a recount and a cancel return nothing.
            cx.execute("UPDATE stock_order_moves SET sold_at=? WHERE order_id=?",
                       (sold_at, int(order_id)))
            cx.execute("DELETE FROM stock_order_moves WHERE order_id=? AND slug=?",
                       (int(order_id), HELD_MARK))
        if live and not real and not want:
            # Live with nothing to count: mark it, so the self-heal skips it.
            cx.execute("INSERT INTO stock_order_moves (order_id, slug, qty, taken, "
                       "sold_at, updated_at) VALUES (?,?,?,?,?,?) "
                       "ON CONFLICT (order_id, slug) DO NOTHING",
                       (int(order_id), "", 0, 0, sold_at, _now()))
        cx.commit()
        if moved:
            _invalidate_zero()
            check_alerts(cx, list(moved), catalog=cat)
        return moved
    except Exception as e:  # noqa: BLE001
        _safe_rollback(cx)
        if "no such table" in str(e) or "does not exist" in str(e):
            _forget_tables()
        print(f"[stock] sync skipped for order #{order_id}: {e!r}", flush=True)
        return {}


def on_order_paid(cx, order_id, catalog=None):
    return sync_order(cx, order_id, catalog)


def on_order_cancelled(cx, order_id, catalog=None):
    return sync_order(cx, order_id, catalog)


# ── self-healing ───────────────────────────────────────────────────────────────

def reconcile(cx, *, days=RECONCILE_DAYS, catalog=None):
    """Heal a crash between an order's commit and its stock move. Syncs every order in
    the last `days` that is live with no move recorded, and every cancelled order that
    still holds bottles. Returns the order ids synced."""
    if not enabled():
        return []
    try:
        ensure_tables(cx)
        cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).isoformat()
        ids = [int(r[0]) for r in cx.execute(
            "SELECT o.id FROM orders o WHERE COALESCE(o.status,'') <> 'cancelled' "
            "AND (o.pay_status='paid' OR o.source='groovekart') "
            "AND COALESCE(o.paid_at, o.created_at) >= ? "
            "AND NOT EXISTS (SELECT 1 FROM stock_order_moves m WHERE m.order_id=o.id)",
            (cutoff,)).fetchall()]
        ids += [int(r[0]) for r in cx.execute(
            "SELECT DISTINCT m.order_id FROM stock_order_moves m JOIN orders o "
            "ON o.id=m.order_id WHERE o.status='cancelled' AND m.taken > 0").fetchall()]
        cx.commit()
    except Exception as e:  # noqa: BLE001
        _safe_rollback(cx)
        print(f"[stock] reconcile skipped: {e!r}", flush=True)
        return []
    for oid in sorted(set(ids)):
        sync_order(cx, oid, catalog)
    return sorted(set(ids))


def _dated_delivery_ids(cx, days=RECONCILE_DAYS):
    """Live $0 orders still holding bottles for a delivered date. Only these: a wider
    sweep would re-sync old orders against today's catalog every hour. A crash between
    a date change and its sync leaves the hold in place, so it is healed here too.
    `days` is unused and kept for the caller's signature."""
    return [int(r[0]) for r in cx.execute(
        "SELECT DISTINCT o.id FROM orders o JOIN stock_order_moves m ON m.order_id=o.id "
        "WHERE m.slug=? AND COALESCE(o.status,'') <> 'cancelled' "
        "AND o.pay_status='paid' ORDER BY o.id", (HELD_MARK,)).fetchall()]


def sync_due_deliveries(cx, *, days=RECONCILE_DAYS, catalog=None):
    """Take the bottles of every $0 delivery that has come due. Runs hourly, so a
    delivery dated today leaves the shelf within the hour. Returns the order ids."""
    if not enabled():
        return []
    try:
        ensure_tables(cx)
        ids = _dated_delivery_ids(cx, days)
        cx.commit()
    except Exception as e:  # noqa: BLE001
        _safe_rollback(cx)
        print(f"[stock] due deliveries skipped: {e!r}", flush=True)
        return []
    for oid in ids:
        sync_order(cx, oid, catalog)
    return ids


# ── GrooveKart ─────────────────────────────────────────────────────────────────

def groovekart_lines(products) -> list:
    """[(name, qty)] from a GrooveKart webhook's products[]. Quantity is
    `product_quantity` (the field groovekart_notify packs from); absent or bad is 1."""
    out = []
    for item in (products if isinstance(products, list) else []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("product_name") or item.get("name") or "").strip()
        if not name:
            continue
        qty = _parse_qty(item.get("product_quantity") or item.get("quantity"), 1)
        out.append((name, max(1, qty)))
    return out


def groovekart_items(products, catalog=None) -> list:
    """The order row's items for a GrooveKart order: [{"name", "stock_qty"}], plus
    "stock_slug" when the name matches a product EXACTLY (alias, name or title). The
    keys are stock_* so no other reader of items_json (packing, repertoire) changes."""
    from dashboard.practitioner_portal import exact_name_to_slug
    cat = _catalog(catalog)
    out = []
    for name, qty in groovekart_lines(products):
        it = {"name": name, "stock_qty": qty}
        slug = exact_name_to_slug(name, cat)
        if slug:
            it["stock_slug"] = slug
        out.append(it)
    return out


def delivery_key(payload) -> str:
    """The GrooveKart order id, else a hash of the payload."""
    p = payload if isinstance(payload, dict) else {}
    ref = p.get("id") or p.get("order_id") or p.get("reference")
    if ref not in (None, ""):
        return f"id:{ref}"
    blob = json.dumps(payload, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(blob.encode()).hexdigest()


def list_unmatched(cx) -> list:
    keys = ("name", "times", "qty", "first_seen", "last_seen", "last_ref")
    return [dict(zip(keys, tuple(r))) for r in cx.execute(
        "SELECT name, times, qty, first_seen, last_seen, last_ref "
        "FROM stock_unmatched_names ORDER BY last_seen DESC").fetchall()]


def on_groovekart_delivery(cx, order_id, products, *, key, ref="", catalog=None):
    """A GrooveKart delivery: list its unmatched names once per delivery, then sync its
    order (if the row was written). The marker insert and the name counts commit
    together, and the names are counted only when the marker inserted. Never raises."""
    if not enabled():
        return {}
    try:
        cat = _catalog(catalog)
        ensure_tables(cx)
        cur = cx.execute("INSERT INTO stock_gk_deliveries (delivery_key, seen_at) "
                         "VALUES (?,?) ON CONFLICT (delivery_key) DO NOTHING", (key, _now()))
        if cur.rowcount == 1:
            now = _now()
            for it in groovekart_items(products, cat):
                if it.get("stock_slug"):
                    continue
                if cx.execute(
                        "UPDATE stock_unmatched_names SET times=times+1, qty=qty+?, "
                        "last_seen=?, last_ref=? WHERE name=?",
                        (it["stock_qty"], now, str(ref or ""), it["name"])).rowcount == 0:
                    cx.execute(
                        "INSERT INTO stock_unmatched_names (name, times, qty, first_seen, "
                        "last_seen, last_ref) VALUES (?,?,?,?,?,?)",
                        (it["name"], 1, it["stock_qty"], now, now, str(ref or "")))
        cx.commit()
    except Exception as e:  # noqa: BLE001
        _safe_rollback(cx)
        print(f"[stock] GrooveKart names skipped for {ref}: {e!r}", flush=True)
    return sync_order(cx, order_id, catalog) if order_id is not None else {}


# ── average monthly sales ──────────────────────────────────────────────────────

def _day(v):
    s = str(v or "")[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date()
    except ValueError:
        return None


def _table_exists(cx, name):
    try:
        cx.execute(f"SELECT 1 FROM {name} LIMIT 1").fetchall()
        return True
    except Exception:  # noqa: BLE001
        _safe_rollback(cx)
        return False


def monthly_sales(cx, catalog=None, *, now=None) -> dict:
    """{slug: average bottles sold per month} over the last AVG_WINDOW_DAYS, from every
    order source (Glen, 2026-11-06: "combine all order sources"):

    - `orders` lines: slug + qty (no qty is 1). Counted when paid, or
      shipped/delivered/done, and not cancelled. GrooveKart orders count unless
      cancelled, by stock_slug/stock_qty, else by an EXACT name match, 1 each.
    - `purchase_history` lines: a FileMaker 'fmp' line takes the qty of its invoice line
      in fmp_invoice_items (source_ref is that line's id), so a 20-bottle practitioner
      order counts 20 (production pillar, 2026-11-23). No qty, or no matching line, is
      1; an explicit 0 or less is none. Older 'groovekart' history has no qty: 1 each.

    A line with the same lowercase email and slug as a line from ANOTHER source within
    DEDUPE_DAYS is the same sale, and counts once: orders vs history, and fmp vs
    groovekart history. Two lines from the same source are two sales. Bundles count
    against their components. Unmatched lines and made-to-order products are left out."""
    from dashboard.practitioner_portal import exact_name_to_slug
    cat = _catalog(catalog)
    today = (now or datetime.now(timezone.utc)).date()
    start = today - timedelta(days=AVG_WINDOW_DAYS)
    cutoff = (start - timedelta(days=DEDUPE_DAYS)).isoformat()
    seen = {}                   # (email, slug) -> [(day, source)]
    totals = {}

    def _count(slug, qty, d):
        if d < start or d > today:
            return
        for s, n in units_for_items([{"slug": slug, "qty": qty}], cat).items():
            if s in cat:
                totals[s] = totals.get(s, 0) + n

    if _table_exists(cx, "orders"):
        for r in cx.execute(
                "SELECT email, items_json, source, COALESCE(paid_at, created_at), status, "
                "pay_status FROM orders WHERE COALESCE(paid_at, created_at) >= ? "
                "AND COALESCE(status,'') <> 'cancelled'", (cutoff,)).fetchall():
            email, items_json, source, at, status, pay = tuple(r)
            gk = source == "groovekart"
            if not (gk or pay == "paid" or status in ("paid", "shipped", "delivered", "done")):
                continue
            d = _day(at)
            if not d:
                continue
            em = (email or "").strip().lower()
            for it in _parse_items(items_json):
                if not isinstance(it, dict):
                    continue
                slug, qty = _line_slug_qty(it)
                if not slug and gk:
                    slug = exact_name_to_slug(str(it.get("name") or ""), cat) or ""
                if slug and qty > 0:
                    seen.setdefault((em, slug), []).append((d, "orders"))
                    _count(slug, qty, d)
    fmp_qty = {}
    if _table_exists(cx, "fmp_invoice_items") and _table_exists(cx, "fmp_invoices"):
        try:
            for item_id, q in cx.execute(
                    "SELECT it.id_pk, it.qty FROM fmp_invoice_items it "
                    "JOIN fmp_invoices inv ON inv.id_pk = it.id_fk_invoice "
                    "WHERE inv.invoice_date >= ?", (cutoff,)).fetchall():
                fmp_qty[str(item_id)] = _parse_qty(q, 1)
        except Exception:  # noqa: BLE001 - fall back to 1 a line, as before
            _safe_rollback(cx)
            fmp_qty = {}
    if _table_exists(cx, "purchase_history"):
        for r in cx.execute(
                "SELECT email, slug, purchased_at, source, source_ref FROM purchase_history "
                "WHERE source IN ('fmp','groovekart') AND purchased_at >= ? "
                "ORDER BY purchased_at", (cutoff,)).fetchall():
            em, slug, at, src = (str(r[0] or "").strip().lower(), str(r[1] or ""), r[2],
                                 str(r[3] or ""))
            qty = fmp_qty.get(str(r[4] or ""), 1) if src == "fmp" else 1
            if qty <= 0:
                continue
            d = _day(at)
            if not d or not slug:
                continue
            prior = seen.setdefault((em, slug), [])
            if any(s != src and abs((d - od).days) <= DEDUPE_DAYS for od, s in prior):
                continue
            prior.append((d, src))
            _count(slug, qty, d)
    months = AVG_WINDOW_DAYS / _DAYS_PER_MONTH
    return {s: n / months for s, n in totals.items()}


def monthly_sales_cached(cx, catalog=None) -> dict:
    path = db_path()
    now = time.monotonic()
    with _LOCK:
        if _AVG["path"] == path and now - _AVG["at"] < AVG_CACHE_SECONDS:
            return _AVG["avg"]
    avg = monthly_sales(cx, catalog)
    with _LOCK:
        _AVG.update(path=path, at=now, avg=avg)
    return avg


# ── alerts ─────────────────────────────────────────────────────────────────────

def _recipients():
    from dashboard.groovekart_notify import RECIPIENTS   # Glen and Rae, one To each
    return RECIPIENTS


def _send_one(to, subject, body) -> bool:
    """True when the mail went. Under pytest inbox.send_email sends nothing."""
    from dashboard import inbox
    try:
        r = inbox.send_email(to, subject, body, notice="stock_alert")
    except Exception as e:  # noqa: BLE001
        print(f"[stock] alert to {to} failed: {e!r}", flush=True)
        return False
    return not (isinstance(r, dict) and r.get("error"))


def _spawn(fn):
    """Sends run in the background: an order never waits on, or fails on, mail."""
    threading.Thread(target=fn, daemon=True).start()


def _deliver(slug, kind, to, subject, body):
    ok = _send_one(to, subject, body)
    try:
        cx = db.connect(db_path())
        try:
            cx.execute("UPDATE stock_alert_sends SET state=?, attempted_at=? "
                       "WHERE slug=? AND kind=? AND recipient=? AND state='pending'",
                       ("sent" if ok else "failed", _now(), slug, kind, to))
            cx.commit()
        finally:
            cx.close()
    except Exception as e:  # noqa: BLE001
        print(f"[stock] alert state not saved for {slug}/{kind}/{to}: {e!r}", flush=True)


def _alert_text(kind, name, count, avg, low_at=LOW_STOCK_AT):
    if kind == "low":
        return (f"Low stock: {name}, {count} left",
                f"{name} is down to {count} bottle{'s' if count != 1 else ''}.\n\n"
                f"The alert goes out at {low_at} or fewer. "
                f"About {avg:.1f} sell in a month.\n\nStock page: {CONSOLE_URL}")
    return (f"Under one month of {name}: {count} left",
            f"{name} has {count} bottle{'s' if count != 1 else ''} left. "
            f"About {avg:.1f} sell in a month, so this is less than one month's supply.\n\n"
            f"Stock page: {CONSOLE_URL}")


def check_alerts(cx, slugs, catalog=None):
    """Low (count <= LOW_STOCK_AT) and one month (count < average monthly sales), once
    per crossing, to each recipient. Each slug's count row is locked and re-read before
    deciding, so a stale checker cannot re-arm or fire on an old count. A recipient is
    claimed 'pending' before its send and marked 'sent' only when the send succeeds; a
    failed one is retried by the next check. A cleared condition re-arms the alert.
    Never raises. Returns the [(slug, kind, recipient)] sends started."""
    if not alert_emails_on():
        # Nothing is held for later: a pending or failed send would retry the moment the
        # flag came back, and a sent alert could never re-arm (2026-11-06 review, round 2).
        try:
            ensure_tables(cx)
            # Round 1: every product, not only the ones checked, or an untouched restocked
            # product kept its "sent" record and stayed silent after the switch back.
            cx.execute("DELETE FROM stock_alert_sends")
            cx.execute("DELETE FROM stock_alerts")
            cx.commit()
        except Exception as e:  # noqa: BLE001
            _safe_rollback(cx)
            print(f"[stock] alert clear skipped: {e!r}", flush=True)
        return []
    starts = []
    try:
        cat = _catalog(catalog)
        avg_map = monthly_sales_cached(cx, cat)
        retry_before = (datetime.now(timezone.utc)
                        - timedelta(seconds=SEND_RETRY_AFTER_SECONDS)).isoformat()
        for slug in sorted(set(slugs or ())):
            if not _lock_count(cx, slug):
                continue
            count = get_count(cx, slug)
            avg = float(avg_map.get(slug) or 0.0)
            for kind, cond in (("low", count <= low_stock_at(cat.get(slug), avg)),
                               ("month", month_alert_applies(cat.get(slug), avg)
                                and count < avg)):
                if not cond:
                    cx.execute("DELETE FROM stock_alerts WHERE slug=? AND kind=?", (slug, kind))
                    cx.execute("DELETE FROM stock_alert_sends WHERE slug=? AND kind=?",
                               (slug, kind))
                    continue
                cx.execute("INSERT INTO stock_alerts (slug, kind, fired_at) VALUES (?,?,?) "
                           "ON CONFLICT (slug, kind) DO NOTHING", (slug, kind, _now()))
                for to in _recipients():
                    got = cx.execute(
                        "INSERT INTO stock_alert_sends (slug, kind, recipient, state, "
                        "attempted_at) VALUES (?,?,?,'pending',?) "
                        "ON CONFLICT (slug, kind, recipient) DO NOTHING",
                        (slug, kind, to, _now())).rowcount == 1
                    if not got:
                        got = cx.execute(
                            "UPDATE stock_alert_sends SET state='pending', attempted_at=? "
                            "WHERE slug=? AND kind=? AND recipient=? AND (state='failed' "
                            "OR (state='pending' AND attempted_at < ?))",
                            (_now(), slug, kind, to, retry_before)).rowcount == 1
                    if got:
                        starts.append((slug, kind, to, count, avg,
                                       low_stock_at(cat.get(slug), avg)))
        cx.commit()
    except Exception as e:  # noqa: BLE001
        _safe_rollback(cx)
        print(f"[stock] alert check skipped: {e!r}", flush=True)
        return []
    for slug, kind, to, count, avg, low_at in starts:
        name = (cat.get(slug) or {}).get("name") or slug
        subject, body = _alert_text(kind, name, count, avg, low_at)
        _spawn(lambda s=slug, k=kind, t=to, su=subject, b=body: _deliver(s, k, t, su, b))
    return [(s, k, t) for s, k, t, _c, _a, _l in starts]


# ── console ────────────────────────────────────────────────────────────────────

def console_rows(cx, catalog=None) -> list:
    """Every counted product, lowest count first."""
    cat = _catalog(catalog)
    ensure_tables(cx)
    avg = monthly_sales_cached(cx, cat)
    rows = []
    for r in cx.execute("SELECT slug, count, updated_at FROM stock_counts").fetchall():
        slug, count, updated = r[0], int(r[1]), r[2]
        if (cat.get(slug) or {}).get("superseded_by"):
            # A retired twin's count now lives on its survivor, so showing both would
            # count the same bottles twice (Glen, 2026-11-06, the Serenity fold).
            continue
        a = round(float(avg.get(slug) or 0.0), 2)
        raw = float(avg.get(slug) or 0.0)
        p = cat.get(slug)
        needs = ("out" if count <= 0 else "low" if count <= low_stock_at(p, raw)
                 else "under a month" if month_alert_applies(p, raw) and count < raw else None)
        rows.append({"slug": slug, "name": (cat.get(slug) or {}).get("name") or slug,
                     "count": count, "avg_monthly": a, "needs": needs,
                     "low_at": low_stock_at(p, raw),   # the alert rule's own average
                     "months_supply": (round(count / a, 1) if a > 0 else None),
                     "updated_at": updated})
    rows.sort(key=lambda x: (x["count"], x["name"].lower()))
    return rows


def last_set(cx, catalog=None):
    """The product whose count was entered most recently by hand, so Glen can keep his
    place on the shelf. Glen, 2026-11-06: "If the stock counts can show the name of the
    item inventoried last, that would help me keep my place." Order deductions carry an
    order id and are skipped. Returns {slug, name, count, logged_at} or None."""
    cat = _catalog(catalog)
    ensure_tables(cx)
    r = cx.execute("SELECT l.slug, l.new_count, l.logged_at FROM stock_log l "
                   "JOIN stock_counts c ON c.slug = l.slug "
                   "WHERE l.order_id IS NULL ORDER BY l.id DESC LIMIT 1").fetchone()
    if not r:
        return None
    return {"slug": r[0], "name": (cat.get(r[0]) or {}).get("name") or r[0],
            "count": int(r[1]), "logged_at": r[2]}


def countable_products(catalog=None) -> list:
    """[{slug, name}] a count can be entered for: on sale, shippable, not a bundle,
    not made to order."""
    cat = _catalog(catalog)
    out = []
    for slug, p in cat.items():
        if not isinstance(p, dict) or p.get("inactive") or p.get("info_only"):
            continue
        if p.get("service") or p.get("digital") or not countable(p, slug):
            continue
        out.append({"slug": slug, "name": p.get("name") or slug})
    out.sort(key=lambda x: x["name"].lower())
    return out
