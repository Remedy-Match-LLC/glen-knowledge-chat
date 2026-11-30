"""Deliver paid ebooks on payment (Glen, 2026-11-30: "The ebooks are being delivered
automatically on remedymatch.com. We need that process set up on the new store site.").

Every path that marks a store order paid runs through dashboard.orders, and each of
those calls grant_for_paid_order right after the portal receipt. That covers the card
return and webhook, alt-pay record-payment, the $0 auto-pay and the no-charge settle.

What an order line grants:
  * a product whose slug is itself a paid ebook (ebook_catalog.PAID_CATALOG) grants it;
  * a product carrying `grants_ebooks: [slugs]` in products.json grants each listed
    slug that is a paid ebook (the hook for a future bundle).

The grant is email-keyed (portal_library.grant, INSERT OR IGNORE), so re-running is a
no-op. A cancelled or refunded order never grants. grant_missing_for_email re-derives
owed grants when the Library is read, so a grant lost after payment heals itself.
Nothing here creates a portal or sends email.
"""
import json

from dashboard import ebook_catalog as _cat


# The catalog the store sells from: the repo's data/products.json, the file app.py
# loads into _PRODUCTS. Not dashboard.products._cached_products, which prefers a
# products.json under $DATA_DIR: a copy there (a persistent disk, or a test's temp
# folder) can lack grants_ebooks, and the bundle would then deliver nothing (CI on
# #2361, 2026-11-30). Cached on (path, mtime, size), so a deploy is picked up.
_CATALOG = {"key": None, "products": {}}


def _catalog_path():
    from pathlib import Path
    return Path(__file__).resolve().parent.parent / "data" / "products.json"


def _products():
    try:
        path = _catalog_path()
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if _CATALOG["key"] != key:
            _CATALOG["products"] = (json.loads(path.read_text(encoding="utf-8"))
                                    or {}).get("products", {}) or {}
            _CATALOG["key"] = key
        return _CATALOG["products"]
    except Exception:  # noqa: BLE001 - a catalog read must never block a payment
        return {}


def ebook_slugs_for_items(items, products=None):
    """The paid-ebook slugs an order's lines entitle the buyer to, in line order."""
    products = _products() if products is None else products
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        slug = (it.get("slug") or "").strip()
        if not slug:
            continue
        wanted = []
        if _cat.get_paid(slug):
            wanted.append(slug)
        prod = products.get(slug) if isinstance(products, dict) else None
        extra = (prod or {}).get("grants_ebooks") if isinstance(prod, dict) else None
        if isinstance(extra, list):
            wanted.extend(s.strip() for s in extra if isinstance(s, str))
        for s in wanted:
            if _cat.get_paid(s) and s not in out:
                out.append(s)
    return out


# An order in one of these states never earns a grant, whatever its pay_status says.
# Revoking a grant already made on a later refund is Glen's call and is not built.
_BLOCKED_STATUSES = ("cancelled", "refunded")


def _eligible(order):
    return bool(order) and (order.get("pay_status") or "") == "paid" and \
        (order.get("status") or "").strip().lower() not in _BLOCKED_STATUSES


def _grant_slugs(cx, email, slugs, order_id):
    from dashboard import portal_library as _lib
    _lib.init_table(cx)
    ref = f"store-order-{order_id}"
    return [s for s in slugs if _lib.grant(cx, email, s, source_site=ref)]


def grant_for_paid_order(cx, order):
    """Grant every paid ebook on a PAID, non-cancelled order to its buyer. The order
    row is re-read here, so a cancel that landed after the caller's read is seen.
    Creates no portal: _ingest_order provisions one and sends the welcome. Returns the
    slugs newly granted. Best-effort: never raises, rolls back its own failure
    (Postgres leaves an aborted transaction otherwise)."""
    try:
        if not order or order.get("id") is None:
            return []
        from dashboard import orders as _o
        order = _o.get_order(cx, order.get("id"))
        if not _eligible(order):
            return []
        slugs = ebook_slugs_for_items(order.get("items") or [])
        email = (order.get("email") or "").strip().lower()
        if not slugs or "@" not in email:
            return []
        new = _grant_slugs(cx, email, slugs, order.get("id"))
        cx.commit()
        return new
    except Exception as e:  # noqa: BLE001 - a delivery hiccup must never fail a payment
        print(f"[paid-ebooks] grant skipped for order #{(order or {}).get('id')}: "
              f"{type(e).__name__}: {e}", flush=True)
        try:
            cx.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []


def grant_missing_for_email(cx, email):
    """Self-heal: grant every paid ebook owed by this email's paid, non-cancelled
    orders (bundle grants_ebooks included). Covers a crash between payment and grant
    and a swallowed grant error. Idempotent. Returns the slugs newly granted. The
    callers wrap it so a failure never breaks the Library."""
    email = (email or "").strip().lower()
    if "@" not in email:
        return []
    rows = cx.execute(
        "SELECT id, items_json, status, pay_status FROM orders WHERE lower(email)=? "
        "AND pay_status='paid' ORDER BY id", (email,)).fetchall()
    products = _products()
    new = []
    for r in rows:
        order = {"id": r[0], "status": r[2], "pay_status": r[3]}
        if not _eligible(order):
            continue
        try:
            items = json.loads(r[1] or "[]")
        except (TypeError, ValueError):
            continue
        slugs = ebook_slugs_for_items(items, products)
        if slugs:
            new.extend(_grant_slugs(cx, email, slugs, r[0]))
    if new:
        cx.commit()
    return new


def backfill_dry_run(cx):
    """Read only. Counts past paid orders holding a paid ebook, and how many of those
    buyers already hold every grant. Writes nothing; returns counts only."""
    # No LIKE prefilter: a bundle line names no ebook, only its grants_ebooks does.
    rows = cx.execute(
        "SELECT id, email, items_json FROM orders WHERE pay_status='paid' "
        "AND COALESCE(status,'') NOT IN ('cancelled','refunded')").fetchall()
    products = _products()
    orders = lines = covered = 0
    from dashboard import portal_library as _lib
    _lib.init_table(cx)
    for r in rows:
        try:
            items = json.loads(r[2] or "[]")
        except (TypeError, ValueError):
            continue
        slugs = ebook_slugs_for_items(items, products)
        if not slugs:
            continue
        orders += 1
        lines += len(slugs)
        email = (r[1] or "").strip().lower()
        if email and all(_lib.has(cx, email, s) for s in slugs):
            covered += 1
    return {"paid_orders_with_ebooks": orders, "ebook_grants_due": lines,
            "orders_already_granted": covered}
