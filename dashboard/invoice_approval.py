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
STALE = "This invoice changed after you opened it. Reload and check it again."

_MARK = "grandfather-before-rule"
_CUTOFF = "grandfather-cutoff"


class StaleApproval(ValueError):
    """Rae was shown different content from what the invoice holds now."""

_LINE_KEYS = ("slug", "name", "qty", "unit_cents", "line_cents")
_MONEY_KEYS = ("total_cents", "discount_cents", "adjustment_cents", "shipping_cents",
               "get_cents", "points_redeemed_cents")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_columns(cx):
    """Additive: the four approval columns on orders. Safe on both backends.
    The grandfather cutoff is recorded first, before any column exists, so every
    order raised after the rule shipped is later than it."""
    missing = [c for c in COLUMNS if not db.column_exists(cx, "orders", c)]
    if missing:
        record_cutoff(cx)
    for col in missing:
        cx.execute(f"ALTER TABLE orders ADD COLUMN {col} TEXT")
    cx.commit()


def record_cutoff(cx, now=None):
    """Store the moment the rule took effect, once. A later call keeps the first."""
    _init_marks(cx)
    dbwrite.insert_or_ignore(cx, "invoice_approval_marks", ("name", "done_at"),
                             (_CUTOFF, now or datetime.now(timezone.utc).isoformat()),
                             conflict_cols=("name",))
    cx.commit()


def cutoff(cx):
    _init_marks(cx)
    row = cx.execute("SELECT done_at FROM invoice_approval_marks WHERE name=?",
                     (_CUTOFF,)).fetchone()
    return row[0] if row else None


def _parse_when(s):
    try:
        d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00").replace(" ", "T"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _created_before(created_at, cut):
    """True when an order was raised before the cutoff. A creation time that cannot be
    read is a legacy row, and legacy rows all predate the rule."""
    c, k = _parse_when(created_at), _parse_when(cut)
    if k is None:
        return False
    return True if c is None else c < k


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
            # What the console shows; the approve button sends it back (seen_fp).
            "rae_fingerprint": fingerprint(o) if needs_approval(o) else None,
            "rae_approved_at": o.get("rae_approved_at"),
            "rae_approved_by": o.get("rae_approved_by"),
            "rae_approved_via": o.get("rae_approved_via")}


def approve(cx, order_id, *, by, via, now=None, seen_fp=None):
    """Stamp the order's current content as approved. Returns the fingerprint.
    With seen_fp, refuses (StaleApproval) unless it is the content now held: Rae
    approves only what she was shown."""
    from dashboard import orders as _orders
    order = _orders.get_order(cx, int(order_id))
    if not order:
        raise ValueError(f"order #{order_id} not found")
    fp = fingerprint(order)
    if seen_fp is not None and seen_fp != fp:
        raise StaleApproval(STALE)
    cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, rae_approved_by=?, "
               "rae_approved_via=? WHERE id=?",
               (fp, now or _now(), str(by or ""), str(via or ""), int(order_id)))
    cx.commit()
    return fp


def carry(cx, order_id, *, prior_fp, expected_fp, via):
    """Carry an approval across a change the client made on their own invoice page.
    Carries only when Rae's approval still names the pre-edit content (prior_fp) and
    the invoice now holds exactly what the client's update produced (expected_fp).
    Anything else, such as a staff edit in between, is not carried. Returns True when
    the approval moved to the new content. Keeps who approved it."""
    from dashboard import orders as _orders
    if not prior_fp or not expected_fp:
        return False
    order = _orders.get_order(cx, int(order_id))
    if not order or fingerprint(order) != expected_fp:
        return False
    cur = cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, "
                     "rae_approved_via=? WHERE id=? AND rae_approved_fp=?",
                     (expected_fp, _now(), str(via or ""), int(order_id), prior_fp))
    n = cur.rowcount
    cx.commit()
    return n == 1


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
    cut = None
    if db.column_exists(cx, "orders", "id"):
        if not db.column_exists(cx, "orders", "rae_approved_fp"):
            # The column could not be added. Leave the marker unset so the next start
            # tries again, rather than recording old invoices as never approved.
            print("[rae-approval] grandfather skipped: no rae_approved_fp column", flush=True)
            return 0
        # Normally stored when the columns were added; a retry reuses it.
        if cutoff(cx) is None:
            record_cutoff(cx)
        cut = cutoff(cx)
        rows = cx.execute("SELECT * FROM orders WHERE rae_approved_fp IS NULL").fetchall()
    # With no orders table nothing existed before the rule, so the marker is still set.
    if rows:
        from dashboard import orders as _orders
        at = _now()
        for r in rows:
            o = _orders._row_to_dict(r)
            if not _created_before(o.get("created_at"), cut):
                continue        # raised after the rule: it waits for Rae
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
            claimed = _claim_notice(cx, oid, fp)
            cx.commit()
            if not claimed:
                continue        # another worker claimed this notice first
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


def _claim_notice(cx, oid, fp):
    """Insert the notice row; True only when THIS call inserted it. Two workers
    racing on the same order and content: exactly one gets True."""
    if db.backend_of(cx) == "postgres":
        sql = ("INSERT INTO rae_invoice_notices (order_id, fingerprint, sent_at) "
               "VALUES (?,?,?) ON CONFLICT (order_id, fingerprint) DO NOTHING")
    else:
        sql = ("INSERT OR IGNORE INTO rae_invoice_notices (order_id, fingerprint, sent_at) "
               "VALUES (?,?,?)")
    return cx.execute(sql, (int(oid), fp, _now())).rowcount == 1


def _safe_rollback(cx):
    try:
        cx.rollback()
    except Exception:
        pass
