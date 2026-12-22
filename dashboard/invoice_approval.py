"""Rae approves every invoice before it goes out (Glen, 2026-12-21).

"Every invoice has to be approved by Rae before it's published or sent out."

An approval is a fingerprint of the invoice's client-facing money content, stored on
the order. The invoice counts as approved only while that fingerprint still matches.
Any change to the lines, totals or email, by any code path, therefore clears the
approval without that path having to know about it.

Scope: invoices staff raise. Orders a customer placed and paid at a checkout are
exempt (see REQUIRED_SOURCES). Orders that existed before this shipped were stamped
'before-rule' once, by grandfather().

Pure where possible: the caller passes the connection.
"""
import hashlib
import json
from datetime import datetime, timezone

from dashboard import db, dbwrite

# Only staff-raised invoices wait for Rae. "in-house" is every invoice from New Order,
# Edit Invoice and the portal's add-to-invoice queue; "inhouse" is its older spelling;
# "manual" is the console POST /api/orders. Every other source is a customer checkout
# (GrooveKart, funnel, reorder, subscription, practitioner drop-ship and so on) that
# was charged when the customer placed it, so there is no invoice for Rae to approve.
REQUIRED_SOURCES = ("in-house", "inhouse", "manual")

COLUMNS = ("rae_approved_fp", "rae_approved_at", "rae_approved_by", "rae_approved_via")

NOT_APPROVED = "Rae has not approved this invoice yet."
HOLDING = "This invoice is being finalised. You will receive it shortly."
ONLY_RAE = "Only Rae can approve an invoice."

_MARK = "grandfather-before-rule"

_LINE_KEYS = ("slug", "name", "qty", "unit_cents", "line_cents")
_MONEY_KEYS = ("total_cents", "discount_cents", "adjustment_cents", "shipping_cents",
               "get_cents", "points_redeemed_cents")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_columns(cx):
    """Additive: the four approval columns on orders. Safe on both backends."""
    for col in COLUMNS:
        if not db.column_exists(cx, "orders", col):
            cx.execute(f"ALTER TABLE orders ADD COLUMN {col} TEXT")
    cx.commit()


def needs_approval(order):
    """True for an invoice staff raised. A customer checkout order never waits."""
    return ((order or {}).get("source") or "").strip() in REQUIRED_SOURCES


def _items(order):
    items = order.get("items")
    if items is None:
        try:
            items = json.loads(order.get("items_json") or "[]")
        except (TypeError, ValueError):
            items = []
    return items if isinstance(items, list) else []


def _int(v):
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def fingerprint(order):
    """sha256 of what the client sees and pays: lines, money figures and email.
    Status, tracking and timestamps are left out on purpose."""
    order = order or {}
    lines = []
    for it in _items(order):
        if isinstance(it, dict):
            lines.append({k: it.get(k) for k in _LINE_KEYS})
        else:
            lines.append({"raw": it})
    doc = {"lines": lines,
           **{k: _int(order.get(k)) for k in _MONEY_KEYS},
           "email": str(order.get("email") or "").strip().lower()}
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_approved(order):
    """True when no approval is needed, or Rae approved exactly this content.
    A row without the column reads as not approved: the gate fails closed."""
    if not order:
        return False
    if not needs_approval(order):
        return True
    fp = order.get("rae_approved_fp")
    return bool(fp) and fp == fingerprint(order)


def is_paid(order):
    return ((order or {}).get("pay_status") or "") == "paid"


def held_from_client(order):
    """True when the client must not see or pay this invoice yet: Rae has not
    approved it and it is not a paid receipt."""
    return bool(order) and not is_paid(order) and not is_approved(order)


def state(order):
    """The approval fields the console reads."""
    o = order or {}
    return {"needs_rae_approval": needs_approval(o),
            "rae_approved": is_approved(o),
            "rae_approved_at": o.get("rae_approved_at"),
            "rae_approved_by": o.get("rae_approved_by"),
            "rae_approved_via": o.get("rae_approved_via")}


def approve(cx, order_id, *, by, via, now=None):
    """Stamp the order's current content as approved. Returns the fingerprint."""
    from dashboard import orders as _orders
    order = _orders.get_order(cx, int(order_id))
    if not order:
        raise ValueError(f"order #{order_id} not found")
    fp = fingerprint(order)
    cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, rae_approved_by=?, "
               "rae_approved_via=? WHERE id=?",
               (fp, now or _now(), str(by or ""), str(via or ""), int(order_id)))
    cx.commit()
    return fp


def restamp(cx, order_id, *, via):
    """Carry an approval across a change the client made on their own invoice page.
    Keeps who approved it; records the new content and how it changed."""
    from dashboard import orders as _orders
    order = _orders.get_order(cx, int(order_id))
    if not order:
        return None
    fp = fingerprint(order)
    cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, rae_approved_via=? "
               "WHERE id=?", (fp, _now(), str(via or ""), int(order_id)))
    cx.commit()
    return fp


def _init_marks(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS invoice_approval_marks ("
               "name TEXT PRIMARY KEY, done_at TEXT)")
    cx.commit()


def grandfather(cx):
    """Once only: every order that exists when the rule ships is stamped approved
    ('before-rule'). A marker row stops a later restart from approving new invoices.
    Returns how many orders were stamped (0 when already done)."""
    _init_marks(cx)
    if cx.execute("SELECT 1 FROM invoice_approval_marks WHERE name=?", (_MARK,)).fetchone():
        return 0
    n = 0
    rows = []
    if db.column_exists(cx, "orders", "id"):
        if not db.column_exists(cx, "orders", "rae_approved_fp"):
            # The column could not be added. Leave the marker unset so the next start
            # tries again, rather than recording old invoices as never approved.
            print("[rae-approval] grandfather skipped: no rae_approved_fp column", flush=True)
            return 0
        rows = cx.execute("SELECT * FROM orders WHERE rae_approved_fp IS NULL").fetchall()
    # With no orders table nothing existed before the rule, so the marker is still set.
    if rows:
        from dashboard import orders as _orders
        at = _now()
        for r in rows:
            o = _orders._row_to_dict(r)
            cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, "
                       "rae_approved_via='before-rule' WHERE id=? AND rae_approved_fp IS NULL",
                       (fingerprint(o), at, o["id"]))
            n += 1
    dbwrite.insert_or_ignore(cx, "invoice_approval_marks", ("name", "done_at"),
                             (_MARK, _now()), conflict_cols=("name",))
    cx.commit()
    return n


# ── the email to Rae ────────────────────────────────────────────────────────

def init_notice_table(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS rae_invoice_notices ("
               "order_id INTEGER NOT NULL, fingerprint TEXT NOT NULL, sent_at TEXT, "
               "PRIMARY KEY (order_id, fingerprint))")
    cx.commit()


def notice_due(cx, order):
    """True when Rae should hear about this invoice: it waits for her, is unpaid and
    not cancelled, and she has not been told about this exact content. A paid order
    (a $0 gift is paid as it is created) is not waiting to be sent; it still shows
    "Waiting for Rae" on its console card, where its packing copy is printed."""
    if not order or not needs_approval(order) or is_approved(order) or is_paid(order):
        return False
    if (order.get("status") or "") == "cancelled":
        return False
    row = cx.execute("SELECT 1 FROM rae_invoice_notices WHERE order_id=? AND fingerprint=?",
                     (int(order["id"]), fingerprint(order))).fetchone()
    return row is None


def notice_text(order, link):
    """(subject, plain, html): the client's name, the total in dollars, one link."""
    import html as _html
    name = str(order.get("name") or order.get("email") or f"Order #{order.get('id')}").strip()
    total = f"${_int(order.get('total_cents')) / 100:,.2f}"
    subject = f"Invoice waiting for you: {name}"
    plain = f"Client: {name}\nTotal: {total}\nApprove it here: {link}\n"
    html = (f"<p>Client: {_html.escape(name)}<br>Total: {total}<br>"
            f"<a href=\"{_html.escape(link, quote=True)}\">Approve it here</a></p>")
    return subject, plain, html


def send_notices(cx, order_ids, *, send, link_for):
    """Email Rae once per order per fingerprint. Best-effort: never raises.
    `send(subject, plain, html)` delivers; `link_for(order_id)` builds the console link.
    Returns the order ids Rae was told about."""
    from dashboard import orders as _orders
    told = []
    try:
        init_notice_table(cx)
    except Exception as e:  # noqa: BLE001
        print(f"[rae-approval] notice table: {e!r}", flush=True)
        _safe_rollback(cx)
        return told
    for oid in dict.fromkeys(int(i) for i in (order_ids or []) if i):
        try:
            order = _orders.get_order(cx, oid)
            if not notice_due(cx, order):
                continue
            fp = fingerprint(order)
            dbwrite.insert_or_ignore(cx, "rae_invoice_notices",
                                     ("order_id", "fingerprint", "sent_at"),
                                     (oid, fp, _now()), conflict_cols=("order_id", "fingerprint"))
            cx.commit()
            try:
                send(*notice_text(order, link_for(oid)))
                told.append(oid)
            except Exception as e:  # noqa: BLE001
                # Not sent: forget the claim so the next change tries again.
                print(f"[rae-approval] email for #{oid} failed: {e!r}", flush=True)
                cx.execute("DELETE FROM rae_invoice_notices WHERE order_id=? AND fingerprint=?",
                           (oid, fp))
                cx.commit()
        except Exception as e:  # noqa: BLE001
            print(f"[rae-approval] notice for #{oid} skipped: {e!r}", flush=True)
            _safe_rollback(cx)
    return told


def _safe_rollback(cx):
    try:
        cx.rollback()
    except Exception:
        pass
