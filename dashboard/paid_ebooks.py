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
no-op. The buyer also gets a client portal if they have none, so the Library is
reachable. Nothing here sends email, and an existing portal is never modified.
"""
import json

from dashboard import ebook_catalog as _cat


def _products():
    try:
        from dashboard import products as _p
        return _p._cached_products() or {}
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


def _ensure_portal(cx, email, name):
    """Create a portal for a buyer who has none. Never touches an existing one, and
    never sends anything: the buyer reaches it through the usual portal sign-in."""
    from dashboard import client_portal as _cp
    _cp.init_client_portal_table(cx)
    if cx.execute("SELECT 1 FROM client_portals WHERE email=?", (email,)).fetchone():
        return False
    _cp.upsert_portal(cx, email, (name or "").strip(), {"biofield_status": "none"})
    return True


def grant_for_paid_order(cx, order):
    """Grant every paid ebook on a PAID order to its buyer. Returns the slugs newly
    granted. Best-effort: never raises, rolls back its own failure (Postgres leaves an
    aborted transaction otherwise)."""
    try:
        if not order or (order.get("pay_status") or "") != "paid":
            return []
        slugs = ebook_slugs_for_items(order.get("items") or [])
        email = (order.get("email") or "").strip().lower()
        if not slugs or "@" not in email:
            return []
        from dashboard import portal_library as _lib
        _lib.init_table(cx)
        ref = f"store-order-{order.get('id')}"
        new = [s for s in slugs if _lib.grant(cx, email, s, source_site=ref)]
        cx.commit()
        _ensure_portal(cx, email, order.get("name") or "")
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


def backfill_dry_run(cx):
    """Read only. Counts past paid orders holding a paid ebook, and how many of those
    buyers already hold every grant. Writes nothing; returns counts only."""
    rows = cx.execute(
        "SELECT id, email, items_json FROM orders WHERE pay_status='paid' "
        "AND COALESCE(status,'')<>'cancelled' AND items_json LIKE ?",
        ("%ebook%",)).fetchall()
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
