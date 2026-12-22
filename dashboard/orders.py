"""Business-OS Orders & Fulfillment model. One orders table unifies every order
flow (funnel/QBO retail+wholesale, GrooveKart, dispensary, manual) into a single
lifecycle: new -> packed -> shipped -> done (+ cancelled). Functions take a
sqlite connection for testability. Lifecycle actions + the Home signal register
on import (see Task 2)."""
import json
import os
import sqlite3

from dashboard import db
from datetime import datetime, timezone, timedelta
from pathlib import Path

from dashboard import dbwrite

ORDER_STATUSES = ("proposed", "confirmed", "paid",
                  "new", "packed", "shipped", "done", "cancelled", "delivered")
_OPEN = ("new", "packed")  # unfulfilled
# Pre-fulfillment lead-in for in-house proposed invoices (before the kanban).
_PRE_FULFILL = ("proposed", "confirmed")
_TERMINAL_STATUSES = ("shipped", "delivered", "done", "cancelled")

# A gift settled at $0 with no payment (Glen, 2026-11-09: "to track who the products
# went to, don't we need invoices even though they are $0?"). It is marked paid so its
# bottles come off the shelf, and every hook that pays out on a paid order skips it:
# points, fee-free credit, referral and scan rewards, membership and supply grants.
NO_CHARGE_METHOD = "no charge"


def is_no_charge(order):
    """True for an order settled by orders.mark_no_charge."""
    return str((order or {}).get("pay_method") or "").strip().lower() == NO_CHARGE_METHOD

# Customer-created hosted checkouts are operational carts until payment lands.
# Staff invoices and practitioner drop-ships are intentionally excluded: those
# remain actionable until a person resolves them.
_ABANDONABLE_CHECKOUT_SOURCES = ("funnel", "reorder", "portal-reorder", "biofield")
ABANDONED_CHECKOUT_TTL_HOURS = 24


def _now():
    return datetime.now(timezone.utc).isoformat()


def init_orders_table(cx):
    cx.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            source TEXT NOT NULL,
            external_ref TEXT NOT NULL,
            channel TEXT DEFAULT 'retail',
            email TEXT, name TEXT, phone TEXT,
            items_json TEXT, total_cents INTEGER DEFAULT 0,
            address_json TEXT,
            status TEXT NOT NULL DEFAULT 'new',
            tracking_number TEXT, shipment_id INTEGER,
            notes TEXT, updated_at TEXT,
            discount_cents INTEGER NOT NULL DEFAULT 0,
            points_redeemed_cents INTEGER NOT NULL DEFAULT 0,
            shipping_cents INTEGER NOT NULL DEFAULT 0,
            UNIQUE(source, external_ref)
        )
    """)
    cx.execute("CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status)")
    try:
        cx.execute("ALTER TABLE orders ADD COLUMN label_url TEXT")
    except Exception:
        pass  # already present
    try:
        cx.execute("ALTER TABLE orders ADD COLUMN stripe_payment_intent TEXT")
    except Exception:
        pass
    try:
        # Hawai'i GET owed on this order (absorbed — NOT charged to the customer;
        # recorded for remittance). 0 when out-of-state or tax tracking is off.
        cx.execute("ALTER TABLE orders ADD COLUMN get_cents INTEGER DEFAULT 0")
    except Exception:
        pass
    for col in ("discount_cents", "points_redeemed_cents", "shipping_cents"):
        try:
            cx.execute(f"ALTER TABLE orders ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
        except Exception:
            pass  # already present (created by the CREATE TABLE above or prior migration)
    # In-house order-entry / proposed-invoice fields (Phase 1).
    for ddl in (
        "ALTER TABLE orders ADD COLUMN person_id INTEGER",
        "ALTER TABLE orders ADD COLUMN pay_method TEXT",
        "ALTER TABLE orders ADD COLUMN pay_status TEXT DEFAULT 'unpaid'",
        "ALTER TABLE orders ADD COLUMN paid_at TEXT",
        "ALTER TABLE orders ADD COLUMN paid_cents INTEGER DEFAULT 0",
        # Phase 3: customer pay-link invoice send timestamp.
        "ALTER TABLE orders ADD COLUMN invoice_sent_at TEXT",
        # Optional customer-facing note shown on the invoice (distinct from the
        # internal `notes` column, which never reaches the customer view).
        "ALTER TABLE orders ADD COLUMN invoice_note TEXT",
        # Household / combined-shipment grouping: when set, this order ships in a
        # shared parcel tracked by combined_shipments.id (see
        # dashboard/combined_shipments.py). NULL = ships on its own. Distinct from
        # `shipment_id`, which links to the tracking `shipments` table.
        "ALTER TABLE orders ADD COLUMN group_shipment_id INTEGER",
        # Household hold-and-batch (see dashboard/household_holds.py): when set,
        # this order is held pending release into a combined shipment, tracked by
        # household_holds.id. NULL = not held. Distinct from group_shipment_id,
        # which links an order to the combined_shipments table once released.
        "ALTER TABLE orders ADD COLUMN hold_group_id INTEGER",
        # Manual invoice adjustment (SIGNED): negative = credit, positive =
        # debit/surcharge. Applied to the total on top of the rule-based discount;
        # shown as its own line on the invoice + QBO. 0 = none.
        "ALTER TABLE orders ADD COLUMN adjustment_cents INTEGER NOT NULL DEFAULT 0",
        # The day a $0 order was handed over, YYYY-MM-DD, set by the owner. Its
        # bottles leave the shelf on that day (stock_counts.delivery_due), and the
        # family statement dates the delivery by it. Blank = the day it was paid.
        "ALTER TABLE orders ADD COLUMN delivered_on TEXT",
        "ALTER TABLE orders ADD COLUMN practitioner_id TEXT",
        "ALTER TABLE orders ADD COLUMN margin_cents INTEGER DEFAULT 0",
        # Shipping-overpayment credit owed to an already-PAID combined-shipment
        # member: when Recalc shipping lowers their fair one-parcel share below what
        # they paid standalone, the saving is recorded here (informational — the
        # paid invoice/total is left frozen). Surfaced in the console so Rae can
        # apply it to the client's next order or refund it. 0 = none. See
        # set_order_overpay_credit + combined_shipments.paid_member_overpay_cents.
        "ALTER TABLE orders ADD COLUMN overpay_credit_cents INTEGER NOT NULL DEFAULT 0",
        # Shipping credit AUTO-APPLIED to this order from the customer's ship_credit
        # balance (dashboard/ship_credit.py) at checkout: cents knocked off this
        # order's total + charged amount, shown as a "Shipping credit applied" line.
        # 0 = none. Distinct from overpay_credit_cents (which records credit this
        # order GENERATED); this records credit this order CONSUMED.
        "ALTER TABLE orders ADD COLUMN ship_credit_applied_cents INTEGER NOT NULL DEFAULT 0",
        # Read-receipts (Task 5): raw token from the invoice link most recently
        # SENT to the customer (send_invoice), so the Orders board can look up
        # whether the client has opened it (dashboard.opens.get_open). The
        # console "Print invoice" reprint path does not touch this column —
        # only the customer-facing send does.
        "ALTER TABLE orders ADD COLUMN invoice_token TEXT",
        # Stage 2 (QBO paid-only): the exact QBO line payload captured at checkout
        # ({"lines":[...],"discount_cents":N,"tax_cents":N}) so a line-faithful
        # Sales Receipt can be booked when payment confirms.
        "ALTER TABLE orders ADD COLUMN qbo_lines_json TEXT",
        # The QBO SalesReceipt Id booked for this order (paid-only). NULL until
        # payment books it; presence is the idempotency marker (never re-book).
        "ALTER TABLE orders ADD COLUMN qbo_sales_receipt_id TEXT",
        # Per-kind settlement durability: set once settlement has been ATTEMPTED
        # for this order (by the checkout redirect or the webhook backfill).
        # NULL = not yet attempted. Set via mark_order_settled (conditional,
        # idempotent) so a webhook retry never clobbers the first timestamp.
        "ALTER TABLE orders ADD COLUMN settled_at TEXT",
        # A corrected order may need a new number. Keep the original row for
        # financial/audit history while omitting it from operational lists.
        "ALTER TABLE orders ADD COLUMN superseded_by_order_id INTEGER",
        # A practitioner-paid drop-ship records the PRACTITIONER as `email`. The
        # client's own email, when the practitioner enters it at checkout, lives
        # here so a client-facing email (the review invite) never goes to the
        # practitioner. NULL = not given.
        "ALTER TABLE orders ADD COLUMN recipient_email TEXT",
    ):
        try:
            cx.execute(ddl)
        except Exception:
            pass  # already present
    # Rule C (Glen, 2026-10-23): how many months of remedies this order supplies,
    # 1, 2 or 3, chosen beside "Add remedies to invoice". The paid hook reads it to
    # size the membership grant. NULL = 1 (every order raised before this existed).
    if not db.column_exists(cx, "orders", "supply_months"):
        cx.execute("ALTER TABLE orders ADD COLUMN supply_months INTEGER")
    # 1 when the shipping figure was typed by the owner and differs from the computed
    # one, 0 when computed, NULL for an order saved before 2026-11-14 (read as
    # computed). A customer's invoice edit recomputes shipping unless 1 (Glen
    # 2026-11-14, money tab: "recalculate"; platform tab: "yes").
    if not db.column_exists(cx, "orders", "shipping_hand_set"):
        cx.execute("ALTER TABLE orders ADD COLUMN shipping_hand_set INTEGER")
    # The GrooveKart cart number (the webhook's id_cart). The store sends it as the card
    # processor's invoice number, so dashboard/store_paid_capture.py finds the charge by
    # it. NULL for every order that arrived before 2026-12-15 and for every other source.
    if not db.column_exists(cx, "orders", "store_cart_id"):
        cx.execute("ALTER TABLE orders ADD COLUMN store_cart_id TEXT")
    # The shop's own delivery and invoice (billing) address blocks, as sent. Kept apart
    # from address_json on purpose: tracking emails, label links, reorder defaults and
    # the tax report all act on address_json, and store orders have never carried one.
    if not db.column_exists(cx, "orders", "store_addresses_json"):
        cx.execute("ALTER TABLE orders ADD COLUMN store_addresses_json TEXT")
    # Which screen raised an in-house order (Glen, 2026-12-17). Written once, at insert, and
    # never by an edit. `channel` cannot carry it: that says pickup or retail, and an edit
    # changes it. NULL for every order raised before this, and for a script's.
    if not db.column_exists(cx, "orders", "created_via"):
        cx.execute("ALTER TABLE orders ADD COLUMN created_via TEXT")
    # The one figure on record as Glen's own (Mona's #300 at $33, kept on 11 Nov when
    # the cloth raised the quote to $65). Only while it is still $33 and unmarked.
    # Rae approves every invoice (Glen, 2026-12-21): dashboard/invoice_approval.py.
    from dashboard import invoice_approval as _approval
    _approval.ensure_columns(cx)
    cx.execute("UPDATE orders SET shipping_hand_set=1 WHERE id=300 "
               "AND shipping_hand_set IS NULL AND shipping_cents=3300")
    cx.commit()


def _emit_source_events(cx, order_id, email, items):
    """Best-effort: one acted-on recommendation event per sourced line. NEVER raises
    (money-path safety — a recommendation_events failure must never break order
    creation/update). Idempotent via record_event's INSERT OR IGNORE."""
    try:
        from dashboard import recommendation_events
        for line in (items or []):
            src = (line.get("source") or "").strip()
            slug = (line.get("slug") or "").strip()
            if not src or not slug:
                continue
            recommendation_events.record_event(
                cx, email, slug, src, occurred_at=_now(), origin_ref=str(order_id),
                commit=False)
        cx.commit()
    except Exception:
        pass


# The screens that raise an in-house order. console-orders.html holds the words shown.
CREATED_VIA = ("order-entry", "biofield-reveal", "biofield-intake", "portal-ff", "portal-support")


def upsert_order(cx, *, source, external_ref, email="", name="", phone="",
                 items=None, total_cents=0, address=None, channel="retail",
                 status="new", get_cents=0, person_id=None,
                 discount_cents=0, points_redeemed_cents=0, shipping_cents=0,
                 invoice_note=None, adjustment_cents=0,
                 pay_method=None, practitioner_id=None, margin_cents=None,
                 ship_credit_applied_cents=None, recipient_email=None,
                 shipping_hand_set=None, created_via=None):
    """Idempotent on (source, external_ref). Inserts a new order, or updates the
    soft fields of an existing one WITHOUT regressing its lifecycle status.
    items and address are only overwritten when explicitly provided (not None).
    get_cents = absorbed Hawai'i GET owed (recorded, not charged).
    discount_cents / points_redeemed_cents / shipping_cents = pricing breakdown."""
    ref = str(external_ref or "").strip()
    if not ref:
        raise ValueError("external_ref required")
    row = cx.execute("SELECT id FROM orders WHERE source=? AND external_ref=?",
                     (source, ref)).fetchone()
    if row:
        # Only overwrite items_json / address_json when caller provides them.
        sets = ["email=?", "name=?", "phone=?", "total_cents=?", "channel=?",
                "get_cents=?", "discount_cents=?", "points_redeemed_cents=?",
                "shipping_cents=?", "adjustment_cents=?", "updated_at=?"]
        vals = [email, name, phone, int(total_cents or 0), channel,
                int(get_cents or 0), int(discount_cents or 0),
                int(points_redeemed_cents or 0), int(shipping_cents or 0),
                int(adjustment_cents or 0), _now()]
        if items is not None:
            sets.insert(3, "items_json=?")
            vals.insert(3, json.dumps(items))
        if address is not None:
            sets.append("address_json=?")
            vals.append(json.dumps(address))
        if person_id is not None:
            sets.append("person_id=?")
            vals.append(int(person_id))
        if invoice_note is not None:
            sets.append("invoice_note=?")
            vals.append(str(invoice_note))
        if pay_method is not None:
            sets.append("pay_method=?")
            vals.append(str(pay_method))
        if practitioner_id is not None:
            sets.append("practitioner_id=?")
            vals.append(str(practitioner_id))
        if margin_cents is not None:
            sets.append("margin_cents=?")
            vals.append(int(margin_cents))
        if ship_credit_applied_cents is not None:
            sets.append("ship_credit_applied_cents=?")
            vals.append(max(0, int(ship_credit_applied_cents)))
        if recipient_email is not None:
            sets.append("recipient_email=?")
            vals.append(str(recipient_email))
        if shipping_hand_set is not None:
            sets.append("shipping_hand_set=?")
            vals.append(1 if shipping_hand_set else 0)
        vals.append(row[0])
        cx.execute(f"UPDATE orders SET {', '.join(sets)} WHERE id=?", vals)
        cx.commit()
        if items is not None:
            _emit_source_events(cx, row[0], email, items)
            _stock_sync(cx, row[0])   # an edited paid order moves the difference
        return row[0]
    oid = dbwrite.insert_returning_id(
        cx,
        "INSERT INTO orders (created_at, source, external_ref, channel, email, name, "
        "phone, items_json, total_cents, address_json, status, get_cents, person_id, "
        "discount_cents, points_redeemed_cents, shipping_cents, invoice_note, adjustment_cents, "
        "pay_method, practitioner_id, margin_cents, ship_credit_applied_cents, recipient_email, "
        "shipping_hand_set, created_via) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (_now(), source, ref, channel, email, name, phone,
         json.dumps(items or []), int(total_cents or 0), json.dumps(address or {}),
         status, int(get_cents or 0),
         (int(person_id) if person_id is not None else None),
         int(discount_cents or 0), int(points_redeemed_cents or 0), int(shipping_cents or 0),
         (str(invoice_note) if invoice_note is not None else None), int(adjustment_cents or 0),
         (str(pay_method) if pay_method is not None else None),
         (str(practitioner_id) if practitioner_id is not None else None),
         (int(margin_cents) if margin_cents is not None else None),
         max(0, int(ship_credit_applied_cents or 0)),
         (str(recipient_email) if recipient_email else None),
         (None if shipping_hand_set is None else (1 if shipping_hand_set else 0)),
         created_via if created_via in CREATED_VIA else None))
    cx.commit()
    if items is not None:
        _emit_source_events(cx, oid, email, items)
    return oid


def get_tax_report(cx, *, date_from, date_to):
    """Aggregate absorbed Hawai'i GET over a period, in the shape of a G-45 filing:
    HI retail, HI wholesale, out-of-state (export), and unknown-state (no ship-to)
    buckets — each with order count, gross receipts, and GET owed. GET accrues only
    on the HI buckets. Pure read; ship-state comes from each order's address."""
    df = str(date_from or "")
    dt = str(date_to or "")
    if dt and "T" not in dt:
        dt = dt + "T23:59:59.999999"
    rows = cx.execute(
        "SELECT channel, total_cents, get_cents, address_json, created_at FROM orders "
        "WHERE created_at >= ? AND created_at <= ?", (df, dt)).fetchall()

    def _bucket():
        return {"orders": 0, "gross_cents": 0, "get_cents": 0}

    out = {"hi_retail": _bucket(), "hi_wholesale": _bucket(),
           "out_of_state": _bucket(), "unknown_state": _bucket()}
    for r in rows:
        d = dict(r)
        try:
            state = (json.loads(d.get("address_json") or "{}").get("state") or "").strip().upper()
        except Exception:
            state = ""
        gross = int(d.get("total_cents") or 0)
        get_c = int(d.get("get_cents") or 0)
        if not state:
            key = "unknown_state"
        elif state != "HI":
            key = "out_of_state"
        else:
            key = "hi_wholesale" if d.get("channel") == "wholesale" else "hi_retail"
        b = out[key]
        b["orders"] += 1
        b["gross_cents"] += gross
        b["get_cents"] += get_c
    out["from"] = df
    out["to"] = dt
    out["total_get_cents"] = out["hi_retail"]["get_cents"] + out["hi_wholesale"]["get_cents"]
    return out


def _row_to_dict(row):
    if row is None:
        return None
    d = dict(row)
    d["items"] = json.loads(d.pop("items_json") or "[]")
    d["address"] = json.loads(d.pop("address_json") or "{}")
    return d


def get_order(cx, order_id):
    cur = cx.execute("SELECT * FROM orders WHERE id=?", (order_id,))
    return _row_to_dict(cur.fetchone())


def expire_abandoned_checkouts(cx, *, now=None, ttl_hours=ABANDONED_CHECKOUT_TTL_HOURS):
    """Cancel stale customer checkouts so they leave the live Orders board.

    The rows are retained for audit/search history.  Only an unpaid ``new`` row
    from a customer checkout source is eligible; proposals, confirmed invoices,
    manual orders, and practitioner flows are never aged out here.  A Zelle or Wise order
    is not abandoned when unpaid: the customer pays from their bank afterwards.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(hours=int(ttl_hours))).isoformat()
    placeholders = ",".join("?" for _ in _ABANDONABLE_CHECKOUT_SOURCES)
    cur = cx.execute(
        f"UPDATE orders SET status='cancelled', updated_at=? "
        f"WHERE status='new' AND COALESCE(pay_status,'unpaid')='unpaid' "
        f"AND COALESCE(pay_method,'') NOT IN ('zelle', 'wise') "
        # ISO-8601 timestamps sort chronologically as text. Keep this comparison
        # portable across SQLite and PostgreSQL (Postgres has no datetime(text)).
        f"AND source IN ({placeholders}) AND created_at < ?",
        (_now(), *_ABANDONABLE_CHECKOUT_SOURCES, cutoff))
    cx.commit()
    return cur.rowcount


def list_orders(cx, *, status=None, limit=200, include_cancelled=True,
                include_superseded=False):
    visible = "1=1" if include_superseded else "superseded_by_order_id IS NULL"
    if status:
        cur = cx.execute(f"SELECT * FROM orders WHERE {visible} AND status=? ORDER BY id DESC LIMIT ?",
                         (status, limit))
    elif not include_cancelled:
        cur = cx.execute(f"SELECT * FROM orders WHERE {visible} AND status!='cancelled' ORDER BY id DESC LIMIT ?",
                         (limit,))
    else:
        cur = cx.execute(f"SELECT * FROM orders WHERE {visible} ORDER BY id DESC LIMIT ?", (limit,))
    return [_row_to_dict(r) for r in cur.fetchall()]


def supersede_order(cx, old_order_id, new_order_id):
    """Link an obsolete order number to its replacement without deleting history."""
    old_order_id, new_order_id = int(old_order_id), int(new_order_id)
    if old_order_id == new_order_id:
        raise ValueError("an order cannot supersede itself")
    ids = {int(r[0]) for r in cx.execute(
        "SELECT id FROM orders WHERE id IN (?, ?)",
        (old_order_id, new_order_id)).fetchall()}
    if old_order_id not in ids or new_order_id not in ids:
        raise ValueError("old and replacement orders must both exist")
    cx.execute(
        "UPDATE orders SET superseded_by_order_id=?, updated_at=? WHERE id=?",
        (new_order_id, _now(), old_order_id))
    cx.commit()


def search_client_orders(cx, q, limit=500):
    """Every order for the client(s) a search names, newest first, cancelled included.

    Glen, 2026-09-28: the Orders board's search shows ALL of a client's orders. Text matches
    an order's name, email or external ref, or a name in People (the board shows that name
    when an order has none). A phone matches on 7+ digits, ignoring a leading country code 1.
    Every order sharing a matched email then comes with it, so older orders beyond the board's
    own limit and cancelled ones are included. Replaced (superseded) order numbers stay
    hidden, as on the board. Fewer than 2 characters matches nothing, unless it is a number.

    Glen, 2026-10-13: an order number (digits, optional leading #) shows that one order, not
    the client's history; see _orders_by_number. Digits that match no order fall through to
    the phone search, unless they start with #.

    Glen, 2026-10-13: text also matches the ship-to name in the order's address. An order
    found only that way comes back on its own, marked search_match="ship_to", without the
    buyer's history: a drop-ship's recipient is not the buyer."""
    import re
    q = (q or "").strip().lower()
    if len(q) < 2 and not q.isdigit():
        return []
    base = "superseded_by_order_id IS NULL"
    num = q.lstrip("#").strip()
    if num.isdigit():
        found = _orders_by_number(cx, num)
        if found or q.startswith("#"):
            return found[:int(limit)]
    hits, emails, ship_to = set(), set(), set()

    def take(rows):
        for oid, email in rows:
            hits.add(int(oid))
            if (email or "").strip():
                emails.add(email.strip().lower())

    if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", q):
        # A whole address names one client: match it exactly, so "ann@x.com" never brings
        # in "joann@x.com", and "_" is not a wildcard (review, 2026-10-13).
        take(cx.execute(f"SELECT id, email FROM orders WHERE {base} AND lower(trim(email))=?",
                        (q,)).fetchall())
        emails.add(q)
    elif not num.isdigit():
        like = f"%{q}%"
        take(cx.execute(
            f"SELECT id, email FROM orders WHERE {base} AND (lower(coalesce(name,'')) LIKE ? "
            "OR lower(coalesce(email,'')) LIKE ? OR lower(coalesce(external_ref,'')) LIKE ?)",
            (like, like, like)).fetchall())
        try:
            for (e,) in cx.execute(
                    "SELECT email FROM people WHERE lower(coalesce(name,'')) LIKE ? OR "
                    "lower(coalesce(first_name,'') || ' ' || coalesce(last_name,'')) LIKE ?",
                    (like, like)).fetchall():
                if (e or "").strip():
                    emails.add(e.strip().lower())
        except Exception:  # noqa: BLE001 - no people table here
            try:
                cx.rollback()
            except Exception:  # noqa: BLE001
                pass
        ship_to.update(_orders_by_ship_to_name(cx, q, base))

    def _phone(d):
        return d[1:] if len(d) == 11 and d.startswith("1") else d
    digits = _phone(re.sub(r"\D", "", q))
    if len(digits) >= 7:
        for oid, email, phone in cx.execute(
                f"SELECT id, email, phone FROM orders WHERE {base} AND coalesce(phone,'')<>''").fetchall():
            if digits in _phone(re.sub(r"\D", "", phone or "")):
                take([(oid, email)])
    ship_to -= hits
    if not hits and not emails and not ship_to:
        return []
    conds, args = [], []
    if emails:
        conds.append(f"lower(trim(email)) IN ({','.join('?' * len(emails))})")
        args += sorted(emails)
    if hits | ship_to:
        conds.append(f"id IN ({','.join('?' * len(hits | ship_to))})")
        args += sorted(hits | ship_to)
    cur = cx.execute(f"SELECT * FROM orders WHERE {base} AND ({' OR '.join(conds)}) "
                     "ORDER BY id DESC LIMIT ?", args + [int(limit)])
    out = [_row_to_dict(r) for r in cur.fetchall()]
    for d in out:
        if int(d["id"]) in ship_to and (d.get("email") or "").strip().lower() not in emails:
            d["search_match"] = "ship_to"
    return out


def _orders_by_ship_to_name(cx, q, base):
    """Ids of visible orders whose ship-to name contains q, ignoring case.

    The address is JSON text, so the name is read in Python. A plain-ASCII query narrows
    the rows in SQL first; any other query reads every address, because json.dumps writes
    accented letters as escapes the SQL match would miss."""
    sql = f"SELECT id, address_json FROM orders WHERE {base} AND coalesce(address_json,'') <> ''"
    args = ()
    if q.isascii():
        sql += " AND lower(address_json) LIKE ?"
        args = (f"%{q}%",)
    import unicodedata
    nq = unicodedata.normalize("NFC", q)
    found = set()
    for oid, raw in cx.execute(sql, args).fetchall():
        try:
            addr = raw if isinstance(raw, dict) else json.loads(raw or "{}")
            name = (addr or {}).get("name") or ""
        except (TypeError, ValueError, AttributeError):
            continue
        # NFC on both sides: a name stored as e plus a combining accent still matches a
        # query typed as one letter (review).
        if isinstance(name, str) and nq in unicodedata.normalize("NFC", name).lower():
            found.add(int(oid))
    return found


def _orders_by_number(cx, num):
    """The order(s) an order number or external ref names exactly, newest first.

    A replaced (superseded) number resolves to the order that replaced it, and that row
    carries search_replaced, the numbers it stands in for. Every row found carries
    search_match="number", so the board can offer the client's whole history."""
    rows = cx.execute("SELECT id, superseded_by_order_id FROM orders WHERE id=? OR external_ref=?",
                      (int(num), num)).fetchall()
    found = {}
    for oid, nxt in rows:
        cur, seen = int(oid), {int(oid)}
        while nxt is not None:
            if int(nxt) in seen:
                cur = None
                break
            cur = int(nxt)
            seen.add(cur)
            r = cx.execute("SELECT superseded_by_order_id FROM orders WHERE id=?", (cur,)).fetchone()
            if r is None:
                cur = None
                break
            nxt = r[0]
        if cur is None:
            continue
        rep = found.setdefault(cur, [])
        if cur != int(oid):
            rep.append(int(oid))
    if not found:
        return []
    cur = cx.execute(f"SELECT * FROM orders WHERE id IN ({','.join('?' * len(found))}) "
                     "ORDER BY id DESC", sorted(found))
    out = []
    for r in cur.fetchall():
        d = _row_to_dict(r)
        d["search_match"] = "number"
        d["search_replaced"] = sorted(found[int(d["id"])])
        out.append(d)
    return out


def list_orders_by_email(cx, email, limit=200):
    """A client's orders, most recent first (for the reorder cart). Caller sets
    cx.row_factory = sqlite3.Row."""
    cur = cx.execute(
        "SELECT * FROM orders WHERE lower(email)=? ORDER BY created_at DESC, id DESC LIMIT ?",
        ((email or "").strip().lower(), limit))
    return [_row_to_dict(r) for r in cur.fetchall()]


def attention_orders(limit=20):
    """Open orders needing attention (status not terminal), newest first, as a
    minimal subset for the briefing snapshot. Self-connects to chat_log.db
    (mirrors briefing_actions._DB). Best-effort: callers wrap in _safe."""
    _dbp = Path(os.environ.get("DATA_DIR", str(Path(__file__).resolve().parent.parent))) / "chat_log.db"
    cx = db.connect(str(_dbp), timeout=5)
    try:
        cx.row_factory = sqlite3.Row
        out = []
        for o in list_orders(cx, limit=200):
            if o.get("status") in _TERMINAL_STATUSES:
                continue
            out.append({
                "id": o.get("id"),
                "name": o.get("name") or "",
                "email": o.get("email") or "",
                "status": o.get("status"),
                "pay_status": o.get("pay_status") or "",
                "total_cents": o.get("total_cents") or 0,
                "created_at": o.get("created_at"),
                "backorder_units": order_backorder_units(cx, o.get("id")),
            })
            if len(out) >= limit:
                break
        return out
    finally:
        cx.close()


def set_order_status(cx, order_id, status):
    if status not in ORDER_STATUSES:
        raise ValueError(f"unknown status: {status}")
    cur = cx.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?",
                     (status, _now(), order_id))
    cx.commit()
    if status == "cancelled" and cur.rowcount:
        try:
            _sid = _ungroup_cancelled_from_shipment(cx, order_id)
            # Money, 2026-09-19: the members left behind still carried the old split,
            # so a cancelled member's share of the parcel was never redistributed.
            if _sid:
                for _hook in SHIPMENT_CHANGED_HOOKS:
                    _hook(cx, _sid)
        except Exception as e:  # never let group cleanup block the cancel
            print(f"[orders] ungroup-on-cancel skipped for #{order_id}: {e!r}", flush=True)
        try:
            from dashboard import household_holds as _holds
            _holds.init_hold_tables(cx)
            _holds.remove_from_hold(cx, order_id)
        except Exception as e:  # never let hold cleanup block the cancel
            print(f"[orders] hold-remove-on-cancel skipped for #{order_id}: {e!r}", flush=True)
    if cur.rowcount:
        _stock_sync(cx, order_id)   # cancelled puts bottles back; reinstated takes them
    if status in ("shipped", "delivered", "done") and cur.rowcount:
        try:
            from . import shipped_report_release as _report_release
            _report_release.release_for_order(cx, order_id)
        except Exception as e:  # shipment must never fail because portal release did
            print(f"[orders] shipped report release skipped for #{order_id}: {e!r}", flush=True)
    return cur.rowcount > 0


# Called as hook(cx, shipment_id) after a cancel leaves an OPEN shipment with 2+ members,
# so the remaining members' shipping is re-split. app.py registers
# _recompute_combined_shipping here; this module cannot import app.
SHIPMENT_CHANGED_HOOKS = []


def _ungroup_cancelled_from_shipment(cx, order_id, *, dissolve=True):
    """When an order is cancelled, drop it from any still-OPEN combined shipment so
    its stale group link can't block re-combining the remaining members. If that
    leaves the shipment with fewer than 2 members, dissolve it: un-group the lone
    remaining order back to standalone and mark the shipment cancelled — a
    one-order "combined" shipment isn't a combination. No-op once a label is bought
    (shipment status != 'open'), so a packed/shipped parcel is never touched."""
    row = cx.execute("SELECT group_shipment_id FROM orders WHERE id=?", (order_id,)).fetchone()
    sid = row[0] if row else None
    if not sid:
        return
    st = cx.execute("SELECT status FROM combined_shipments WHERE id=?", (sid,)).fetchone()
    if st is None or st[0] != "open":
        return
    cx.execute("UPDATE orders SET group_shipment_id=NULL, updated_at=? WHERE id=?",
               (_now(), order_id))
    remaining = cx.execute("SELECT id FROM orders WHERE group_shipment_id=?", (sid,)).fetchall()
    if not dissolve:
        # A replacement order is about to take this one's place (a re-issued hand-off).
        # The caller re-attaches it and decides; dissolving now would strand the rest.
        cx.commit()
        return sid
    if len(remaining) < 2:
        for (rid,) in remaining:
            cx.execute("UPDATE orders SET group_shipment_id=NULL, updated_at=? WHERE id=?",
                       (_now(), rid))
        cx.execute("UPDATE combined_shipments SET status='cancelled', updated_at=? WHERE id=?",
                   (_now(), sid))
        cx.commit()
        return None
    cx.commit()
    return sid


def set_order_tracking(cx, order_id, tracking_number, shipment_id=None):
    cur = cx.execute("UPDATE orders SET tracking_number=?, shipment_id=?, updated_at=? WHERE id=?",
                     (tracking_number, shipment_id, _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def set_order_shipping(cx, order_id, shipping_cents, total_cents):
    """Set an order's shipping charge and total together. Used when a combined
    shipment recomputes the one-parcel rate and splits it across members; the
    caller computes the new total (old total - old shipping + new shipping)."""
    cur = cx.execute(
        "UPDATE orders SET shipping_cents=?, total_cents=?, updated_at=? WHERE id=?",
        (int(shipping_cents or 0), int(total_cents or 0), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def set_order_items_and_total(cx, order_id, items, total_cents):
    """Replace priced lines and total together during an unpaid invoice reprice."""
    cur = cx.execute(
        "UPDATE orders SET items_json=?, total_cents=?, updated_at=? WHERE id=?",
        (json.dumps(items or []), int(total_cents or 0), _now(), order_id))
    cx.commit()
    if cur.rowcount:
        _stock_sync(cx, order_id)
    return cur.rowcount > 0


def set_order_overpay_credit(cx, order_id, credit_cents):
    """Record (idempotent REPLACE) the shipping-overpayment credit owed to an
    already-paid order after a combined-shipment recalc lowered its fair one-parcel
    shipping share below what the client paid standalone. Informational only — does
    NOT touch shipping_cents/total_cents/paid_cents (a paid invoice stays frozen);
    the console surfaces it so Rae can apply it to the next order or refund it.
    Clamped >= 0; passing 0 clears a stale credit (self-heals if a later recalc
    raises the share back). Returns True if the order existed."""
    cur = cx.execute(
        "UPDATE orders SET overpay_credit_cents=?, updated_at=? WHERE id=?",
        (max(0, int(credit_cents or 0)), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def set_order_ship_credit_applied(cx, order_id, applied_cents):
    """Record the shipping credit auto-applied to this order at checkout (cents).
    Display/audit only — the actual charge reduction is done by the checkout flow and
    the balance debit by dashboard.ship_credit.consume. Clamped >= 0."""
    cur = cx.execute(
        "UPDATE orders SET ship_credit_applied_cents=?, updated_at=? WHERE id=?",
        (max(0, int(applied_cents or 0)), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def set_order_group(cx, order_id, group_shipment_id):
    """Link (or, with None, unlink) an order to a combined shipment. Returns True
    if the order existed."""
    cur = cx.execute(
        "UPDATE orders SET group_shipment_id=?, updated_at=? WHERE id=?",
        (group_shipment_id, _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def orders_in_group(cx, group_shipment_id):
    """Member orders of a combined shipment, oldest first."""
    cur = cx.execute("SELECT * FROM orders WHERE group_shipment_id=? ORDER BY id",
                     (group_shipment_id,))
    return [_row_to_dict(r) for r in cur.fetchall()]


def set_order_hold_group(cx, order_id, hold_group_id):
    """Link (or, with None, unlink) an order to a household hold (see
    dashboard/household_holds.py). Returns True if the order existed."""
    cur = cx.execute(
        "UPDATE orders SET hold_group_id=?, updated_at=? WHERE id=?",
        (hold_group_id, _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def orders_in_hold_group(cx, hold_group_id):
    """Member orders of a household hold, oldest first (cancelled orders excluded,
    mirroring how a cancelled order is dropped from a combined shipment)."""
    cur = cx.execute("SELECT * FROM orders WHERE hold_group_id=? AND status!='cancelled' "
                     "ORDER BY id", (hold_group_id,))
    return [_row_to_dict(r) for r in cur.fetchall()]


def set_order_stripe_pi(cx, order_id, payment_intent):
    cur = cx.execute("UPDATE orders SET stripe_payment_intent=?, updated_at=? WHERE id=?",
                     (payment_intent, _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def set_order_address(cx, order_id, address):
    """Overwrite an order's stored ship-to address (address_json). Used to enrich
    a retail/reorder order with the real shipping address Stripe Checkout
    collected at payment time. Caller must only call this with a non-empty
    address (never blanks an address set elsewhere). Returns True if the order
    existed."""
    cur = cx.execute("UPDATE orders SET address_json=?, updated_at=? WHERE id=?",
                     (json.dumps(address or {}), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def set_order_qbo_lines(cx, external_ref, payload):
    """Store the exact QBO line payload for the order with this external_ref, so the
    paid handler can book a line-faithful Sales Receipt. Returns False if no such row."""
    cur = cx.execute("UPDATE orders SET qbo_lines_json=?, updated_at=? WHERE external_ref=?",
                     (json.dumps(payload), _now(), str(external_ref)))
    cx.commit()
    return cur.rowcount > 0


def set_order_sales_receipt_id(cx, order_id, sales_receipt_id):
    """Stamp the booked QBO SalesReceipt Id onto an order (idempotency marker)."""
    cur = cx.execute("UPDATE orders SET qbo_sales_receipt_id=?, updated_at=? WHERE id=?",
                     (str(sales_receipt_id), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def mark_order_settled(cx, order_id):
    """Mark per-kind settlement as attempted for this order. Conditional on
    settled_at being NULL so a re-run (redirect + webhook, or a webhook retry)
    never overwrites the first timestamp. Returns True iff this call set it."""
    cur = cx.execute(
        "UPDATE orders SET settled_at=?, updated_at=? WHERE id=? AND settled_at IS NULL",
        (_now(), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def claim_sales_receipt_slot(cx, order_id):
    """Atomically claim the QBO booking slot for an order: qbo_sales_receipt_id
    NULL -> 'PENDING' in a single conditional UPDATE. Returns True only for the
    caller that won the transition (it MUST then book exactly one Sales Receipt and
    overwrite 'PENDING' with the real id via set_order_sales_receipt_id). Returns
    False if the slot is already claimed or booked -- that caller must NOT book. This
    is what prevents a double Sales Receipt on a checkout-return refresh, a
    webhook+redirect race, or an alt-pay+card race."""
    cur = cx.execute(
        "UPDATE orders SET qbo_sales_receipt_id='PENDING', updated_at=? "
        "WHERE id=? AND qbo_sales_receipt_id IS NULL",
        (_now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def cancel_unpaid_checkout(cx, order_id):
    """Cancel one abandoned customer checkout now, rather than waiting for the 24-hour sweep.
    Only an unpaid 'new' row changes; the row is kept as cancelled history."""
    cur = cx.execute(
        "UPDATE orders SET status='cancelled', updated_at=? "
        "WHERE id=? AND status='new' AND COALESCE(pay_status,'unpaid')='unpaid'",
        (_now(), int(order_id)))
    cx.commit()
    return cur.rowcount


def set_order_store_cart(cx, source, external_ref, cart_id):
    """Store the shop's cart number on an order. Blank cart: nothing changes."""
    cart = str(cart_id or "").strip()
    ref = str(external_ref or "").strip()
    if not cart or not ref:
        return False
    cur = cx.execute("UPDATE orders SET store_cart_id=?, updated_at=? "
                     "WHERE source=? AND external_ref=?", (cart, _now(), source, ref))
    cx.commit()
    return cur.rowcount > 0


def set_order_store_addresses(cx, source, external_ref, delivery, invoice):
    """Store the shop's address blocks on an order. Both empty: nothing changes."""
    ref = str(external_ref or "").strip()
    blocks = {k: v for k, v in (("delivery", delivery), ("invoice", invoice))
              if v and isinstance(v, dict)}
    if not blocks or not ref:
        return False
    cur = cx.execute("UPDATE orders SET store_addresses_json=?, updated_at=? "
                     "WHERE source=? AND external_ref=?",
                     (json.dumps(blocks), _now(), source, ref))
    cx.commit()
    return cur.rowcount > 0


def find_order_by_external_ref(cx, external_ref):
    cur = cx.execute("SELECT * FROM orders WHERE external_ref=? ORDER BY id DESC LIMIT 1",
                     (str(external_ref),))
    return _row_to_dict(cur.fetchone())


def set_order_label(cx, order_id, label_url, tracking_number=None):
    if tracking_number:
        cur = cx.execute("UPDATE orders SET label_url=?, tracking_number=?, updated_at=? WHERE id=?",
                         (label_url, tracking_number, _now(), order_id))
    else:
        cur = cx.execute("UPDATE orders SET label_url=?, updated_at=? WHERE id=?",
                         (label_url, _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


# --- Per-line partial fulfillment + backorder tracking (Phase 2) ---
# Each shipment of a line is one row in order_fulfillments. A line's backorder =
# its ordered qty minus the sum of its fulfillment events; cleared when 0.

def init_fulfillments_table(cx):
    cx.execute("""
        CREATE TABLE IF NOT EXISTS order_fulfillments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            line_index INTEGER NOT NULL,
            slug TEXT,
            qty INTEGER NOT NULL,
            fulfilled_at TEXT NOT NULL,
            note TEXT
        )
    """)
    cx.execute("CREATE INDEX IF NOT EXISTS idx_fulfill_order ON order_fulfillments(order_id)")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_fulfill_slug ON order_fulfillments(slug)")
    cx.commit()


def line_qty(item, default=1):
    """A line's quantity: its "qty", else its "stock_qty", else `default`.

    GrooveKart store lines (source 'groovekart', written by app._gk_order_items) carry
    "stock_qty" and no "qty", on purpose, so stored data is never rewritten. Readers
    that show or count a line's quantity call this instead of reading "qty" directly.
    A line with neither key gets `default`: callers that must leave older lines exactly
    as before pass 0, the value `int(item.get("qty") or 0)` gave them."""
    item = item or {}
    for key in ("qty", "stock_qty"):
        v = item.get(key)
        if v is None or v == "":
            continue
        try:
            return int(v)
        except (TypeError, ValueError, OverflowError):   # junk, nan, inf: absent
            continue
    return default


def fulfilled_qty(cx, order_id, line_index):
    row = cx.execute(
        "SELECT COALESCE(SUM(qty),0) FROM order_fulfillments WHERE order_id=? AND line_index=?",
        (order_id, int(line_index))).fetchone()
    return int(row[0] or 0)


def record_fulfillment(cx, order_id, line_index, slug, qty, at=None, note=None):
    """Record one partial-shipment event for a line. Clamps so cumulative
    fulfilled never exceeds the line's ordered qty. Returns the qty actually
    recorded after clamping (0 if the line is already fully fulfilled)."""
    qty = int(qty or 0)
    if qty <= 0:
        return 0
    order = get_order(cx, order_id)
    if not order:
        raise ValueError(f"order #{order_id} not found")
    li = int(line_index)
    items = order.get("items") or []
    ordered = line_qty(items[li], 0) if 0 <= li < len(items) else 0
    qty = min(qty, max(0, ordered - fulfilled_qty(cx, order_id, li)))
    if qty <= 0:
        return 0
    if not slug and 0 <= li < len(items):
        slug = items[li].get("slug") or ""
    cx.execute(
        "INSERT INTO order_fulfillments (order_id, line_index, slug, qty, fulfilled_at, note) "
        "VALUES (?,?,?,?,?,?)",
        (order_id, li, slug or "", qty, at or _now(), note))
    cx.commit()
    return qty


def fulfillment_for_order(cx, order_id):
    """Per-line fulfillment state: [{index, slug, name, ordered, fulfilled,
    backordered, events:[{qty, fulfilled_at}]}]."""
    order = get_order(cx, order_id)
    if not order:
        return []
    by_line = {}
    for e in cx.execute(
            "SELECT line_index, qty, fulfilled_at FROM order_fulfillments "
            "WHERE order_id=? ORDER BY id", (order_id,)).fetchall():
        by_line.setdefault(int(e[0]), []).append({"qty": int(e[1]), "fulfilled_at": e[2]})
    out = []
    for i, it in enumerate(order.get("items") or []):
        evs = by_line.get(i, [])
        ordered = line_qty(it, 0)
        filled = sum(x["qty"] for x in evs)
        out.append({"index": i, "slug": it.get("slug") or "", "name": it.get("name") or "",
                    "ordered": ordered, "fulfilled": filled,
                    "backordered": max(0, ordered - filled), "events": evs})
    return out


# Fulfillment, 2 Dec 2026: a store order closes through its tracking number and the
# delivery sync, never a recorded shipment, so it never carries a backorder. A
# delivered or done order with no recorded shipment is not waiting on stock (order
# 283 was delivered and still showed 5 backordered). A delivered or done order WITH a
# recorded shipment that still owes units is a delivered partial shipment: it keeps
# its backorder. Cancelled never carries one. Shipped and tracked orders are unchanged.
_DELIVERED_STATUSES = ("delivered", "done")


def backorder_applies(source, status, tracking_number=None, has_fulfillment=False):
    """May this order carry a backorder? `has_fulfillment`: it has at least one
    order_fulfillments row."""
    if str(source or "").strip().lower() == "groovekart":
        return False
    st = str(status or "").strip().lower()
    if st == "cancelled":
        return False
    if st in _DELIVERED_STATUSES:
        return bool(has_fulfillment)
    return True


def _has_fulfillment(cx, order_id):
    return cx.execute("SELECT 1 FROM order_fulfillments WHERE order_id=? LIMIT 1",
                      (order_id,)).fetchone() is not None


def order_backorder_units(cx, order_id):
    row = cx.execute("SELECT source, status, tracking_number FROM orders WHERE id=?",
                     (order_id,)).fetchone()
    if row and not backorder_applies(row[0], row[1], row[2],
                                     _has_fulfillment(cx, order_id)):
        return 0
    return sum(l["backordered"] for l in fulfillment_for_order(cx, order_id))


def physical_units(items, catalog):
    """Total physical shipping units in an order's line items. Bundles expand to
    their component bottles; services / info-only lines count 0. `items` is the
    parsed items_json list ({slug, qty, ...}); `catalog` is {slug: product}."""
    from dashboard import shipping as _sh
    catalog = catalog or {}
    # bundle_component_products() expects an iterable of product dicts (the shape
    # app.py's _catalog_products() returns), not the {slug: product} mapping this
    # function's own O(1) lookups use -- build that list once, lazily.
    catalog_list = None
    total = 0
    for it in (items or []):
        qty = line_qty(it, 0)
        if qty <= 0:
            continue
        # A membership line grants access, not a bottle — it ships nothing. Its slug is
        # deliberately not a catalog product, so it would otherwise fall through the
        # unknown-slug fail-loud rule below and over-count as a phantom shipping unit.
        if it.get("kind") == "membership" or str(it.get("slug") or "").startswith("membership:"):
            continue
        p = catalog.get(it.get("slug") or "") or {}
        # A typed service is never in the catalog; its stored line says service.
        if it.get("service") or not _sh.is_shippable(p):
            continue  # service / info-only -> 0
        if p.get("bundle"):
            if catalog_list is None:
                catalog_list = list(catalog.values())
            try:
                total += len(_sh.bundle_component_products(p, catalog_list)) * qty
            except _sh.UnknownBundleComponent:
                # display count must not raise; fall back to declared component qtys
                comps = p.get("bundle_component_slugs") or []
                n = sum(int(c.get("qty") or 1) for c in comps) if comps else 1
                total += n * qty
        else:
            total += qty * bottles_per_unit(p)
    return total


def bottles_per_unit(p):
    """Identical bottles in one item: the CDS pair is two 50 mL droppers (FileMaker
    887, 2026-10-13). Packing and pack counts only, never price or credit."""
    try:
        return max(1, int((p or {}).get("bottles_per_unit") or 1))
    except (TypeError, ValueError):
        return 1


def pack_breakdown(items, catalog):
    """Shippable units split by packaging: {bottle_units, cello_pack_units}. Mirrors
    physical_units' shippable/membership/bundle-expansion rules exactly line-for-line
    (bundles expand to component bottle counts, not 1) -- it only partitions the same
    total by whether a line's `format` is a cello format. Invariant:
    bottle_units + cello_pack_units == physical_units(items, catalog) for the same
    input. `items` is the parsed items_json list ({slug, qty, format, ...}); `catalog`
    is {slug: product}."""
    from dashboard import shipping as _sh
    catalog = catalog or {}
    catalog_list = None
    bottles = 0
    cello = 0
    # Glen, 2026-09-19: "list the total number of bottles of each size", on unpaid
    # orders too, so a shipping adjustment can be settled before payment. A product
    # with no bottle_type is counted as "size not set" rather than guessed, so the
    # gap shows instead of hiding behind the packer's fallback.
    by_size = {}

    def _add_size(label, n):
        by_size[label] = by_size.get(label, 0) + n

    for it in (items or []):
        qty = line_qty(it, 0)
        if qty <= 0:
            continue
        # See physical_units: a membership line grants access, not a bottle.
        if it.get("kind") == "membership" or str(it.get("slug") or "").startswith("membership:"):
            continue
        p = catalog.get(it.get("slug") or "") or {}
        # A typed service is never in the catalog; its stored line says service.
        if it.get("service") or not _sh.is_shippable(p):
            continue  # service / info-only -> 0
        if p.get("bundle"):
            if catalog_list is None:
                catalog_list = list(catalog.values())
            try:
                parts = _sh.bundle_component_products(p, catalog_list)
                n = len(parts) * qty
                sizes = [(c.get("bottle_type") or "size not set") for c in parts]
            except _sh.UnknownBundleComponent:
                comps = p.get("bundle_component_slugs") or []
                n = (sum(int(c.get("qty") or 1) for c in comps) if comps else 1) * qty
                sizes = None
        else:
            n = qty * bottles_per_unit(p)
            sizes = None
        if (it.get("format") or "").strip().lower() in _sh.CELLO_FORMATS:
            cello += n
            _add_size("cello pack", n)
        else:
            bottles += n
            if sizes:
                for sz in sizes:
                    _add_size(sz, qty)
            else:
                _add_size(p.get("bottle_type") or "size not set", n)
    return {"bottle_units": bottles, "cello_pack_units": cello, "by_size": by_size}


# Pre-payment invoices (proposed/confirmed) are not committed demand, so they are
# excluded from the reorder rollup along with cancelled. A done or delivered order
# is decided by backorder_applies: only a delivered partial shipment counts.
_NOT_BACKORDERABLE = ("cancelled", "proposed", "confirmed")


def backorder_rollup(cx):
    """Per-product backordered units across committed, open orders — the reorder
    worklist. Returns [{slug, name, units_backordered, order_count}] desc."""
    placeholders = ",".join("?" * len(_NOT_BACKORDERABLE))
    filled = {}
    for e in cx.execute(
            "SELECT order_id, line_index, COALESCE(SUM(qty),0) FROM order_fulfillments "
            "GROUP BY order_id, line_index").fetchall():
        filled[(int(e[0]), int(e[1]))] = int(e[2])
    with_rows = {oid for oid, _li in filled}
    rows = [r for r in cx.execute(
        f"SELECT id, items_json, source, status, tracking_number FROM orders "
        f"WHERE status NOT IN ({placeholders})", _NOT_BACKORDERABLE).fetchall()
        if backorder_applies(r[2], r[3], r[4], int(r[0]) in with_rows)]
    agg = {}
    for r in rows:
        oid = int(r[0])
        try:
            items = json.loads(r[1] or "[]")
        except Exception:
            items = []
        for i, it in enumerate(items):
            back = max(0, int(it.get("qty") or 0) - filled.get((oid, i), 0))
            if back <= 0:
                continue
            key = it.get("slug") or it.get("name") or f"line-{i}"
            a = agg.setdefault(key, {"slug": it.get("slug") or "",
                                     "name": it.get("name") or key,
                                     "units_backordered": 0, "orders": set()})
            a["units_backordered"] += back
            a["orders"].add(oid)
    out = [{"slug": a["slug"], "name": a["name"],
            "units_backordered": a["units_backordered"], "order_count": len(a["orders"])}
           for a in agg.values()]
    out.sort(key=lambda x: x["units_backordered"], reverse=True)
    return out


# --- Lifecycle actions + Home signal (register on import) ---
from dashboard.actions import action, LOW_WRITE
from dashboard.rbac import OWNER, OPS, VA
from dashboard.signals import signal as _signal, RED, AMBER, GREEN, GRAY


def _attach_reward_gifts(cx, order_id):
    """Best-effort: attach the member's pending reward gifts to the order they're packed into."""
    if os.environ.get("REWARD_GIFTS_ENABLED", "").strip().lower() not in ("1", "true", "yes", "on"):
        return
    try:
        from dashboard import review_gifts as _rg
        row = cx.execute("SELECT email FROM orders WHERE id=?", (order_id,)).fetchone()
        email = (row[0] if row else "") or ""
        for g in _rg.pending_reward_for(cx, email):
            _rg.mark_fulfilled(cx, g["id"], order_id)
    except Exception as _e:
        print(f"[reward-gifts/attach] {_e!r}", flush=True)


def _status_action(new_status, verb):
    def _exec(params, ctx):
        cx = (ctx or {}).get("cx") or (params or {}).get("cx")
        if cx is None:
            raise ValueError("no db connection")
        oid = int(params["order_id"])
        if not set_order_status(cx, oid, new_status):
            raise ValueError(f"order #{oid} not found")
        if new_status == "packed":
            _attach_reward_gifts(cx, oid)
        return {"order_id": oid, "status": new_status, "message": f"Order #{oid} {verb}."}
    return _exec


action(key="orders.mark_packed", module="orders", title="Mark packed",
       description="Mark an order packed.", risk_tier=LOW_WRITE,
       permission=(OWNER, OPS, VA))(_status_action("packed", "marked packed"))
action(key="orders.mark_shipped", module="orders", title="Mark shipped",
       description="Mark an order shipped.", risk_tier=LOW_WRITE,
       permission=(OWNER, OPS, VA))(_status_action("shipped", "marked shipped"))
action(key="orders.mark_done", module="orders", title="Mark done",
       description="Mark an order complete/delivered.", risk_tier=LOW_WRITE,
       permission=(OWNER, OPS, VA))(_status_action("done", "marked done"))
action(key="orders.cancel", module="orders", title="Cancel order",
       description="Cancel an order.", risk_tier=LOW_WRITE,
       permission=(OWNER, OPS, VA))(_status_action("cancelled", "cancelled"))


def _ensure_portal_receipt(cx, order_id):
    """Best-effort: give a paid order a stable invoice_token + portal_published so it
    shows as a CLICKABLE receipt in the client's portal History automatically (no
    operator click). Never raises — a receipt hiccup must never affect a payment."""
    try:
        row = cx.execute("SELECT COALESCE(invoice_token,'') FROM orders WHERE id=?",
                         (order_id,)).fetchone()
        tok = (row[0] if row else "") or ""
        if not tok:
            from dashboard.practitioner_portal import create_order_invoice_token
            tok = create_order_invoice_token(order_id)
        cx.execute("UPDATE orders SET portal_published=1, invoice_token=? WHERE id=?",
                   (tok, order_id))
        cx.commit()
    except Exception:
        # Postgres leaves a failed statement's transaction aborted. Roll back, so the
        # ship-credit, stock and points steps after this still run.
        _safe_rollback(cx)


def _grant_paid_ebooks(cx, order_id):
    """Best-effort: deliver any paid ebook on this now-paid order to the buyer's portal
    Library (dashboard/paid_ebooks.py). Runs wherever the portal receipt runs, so every
    mark-paid path delivers. Never raises."""
    try:
        from dashboard import paid_ebooks as _pe
        _pe.grant_for_paid_order(cx, get_order(cx, order_id))
    except Exception as e:  # noqa: BLE001 - delivery must never block a payment
        print(f"[orders] paid-ebook grant skipped for #{order_id}: {e!r}", flush=True)
        _safe_rollback(cx)


def _consume_ship_credit_on_pay(cx, order_id):
    """Best-effort: when an order is marked paid, debit any shipping credit it
    auto-applied (ship_credit_applied_cents) from the customer's ledger. Idempotent
    per applying order (its external_ref is the guard). Covers the in-house /
    record-payment path; the card checkout-return path double-covers via
    _settle_order_points (idempotent, so the second call is a no-op). Never raises."""
    try:
        row = cx.execute(
            "SELECT COALESCE(email,''), COALESCE(external_ref,''), "
            "COALESCE(ship_credit_applied_cents,0) FROM orders WHERE id=?",
            (order_id,)).fetchone()
        if not row:
            return
        email, ref, applied = row[0], row[1], int(row[2] or 0)
        if applied > 0 and email and ref:
            from dashboard import ship_credit as _sc
            _sc.consume(cx, email, applied, applied_ref=ref)
    except Exception as e:  # noqa: BLE001 — a ledger hiccup must never block a payment
        print(f"[ship_credit] consume-on-pay skipped for #{order_id}: {e!r}", flush=True)


def _stock_sync(cx, order_id):
    """Bring the shelf count in line with this order as it now stands: paid takes its
    bottles off, cancelled puts them back, reinstated takes them again, each once
    (STOCK_COUNTS_ENABLED, Glen 2026-11-06). The self-heal runs from cron and the
    console, never here. Flag off: returns before touching anything. Never raises: payment, a cancel or a
    status change must never fail because stock keeping did."""
    try:
        from dashboard import stock_counts as _stock
        if _stock.enabled():
            _stock.sync_order(cx, order_id)
    except Exception as e:  # noqa: BLE001
        print(f"[orders] stock sync skipped for #{order_id}: {e!r}", flush=True)


def set_order_payment(cx, order_id, *, method, amount_cents):
    """Record payment on an order: mark paid + capture method/amount/time, and
    drop it into the fulfillment board as 'new'. No money is moved (Phase 1)."""
    cur = cx.execute(
        "UPDATE orders SET status='new', pay_status='paid', pay_method=?, "
        "paid_cents=?, paid_at=?, updated_at=? WHERE id=?",
        (str(method or ""), int(amount_cents or 0), _now(), _now(), order_id))
    cx.commit()
    if cur.rowcount:
        _ensure_portal_receipt(cx, order_id)
        _grant_paid_ebooks(cx, order_id)
        _consume_ship_credit_on_pay(cx, order_id)
        _stock_sync(cx, order_id)
    return cur.rowcount > 0


# pay_method stamped on an in-house order paid automatically because it costs nothing.
ZERO_TOTAL_METHOD = "zero-total"
# Every edit path refuses such an order with this, so the operator knows what to do.
ZERO_TOTAL_EDIT_REFUSAL = ("This $0 order was marked paid automatically. "
                           "Raise a new order for the added items.")


def is_zero_total_order(order):
    """True for an order the $0 auto-pay marked paid. It is never repriced, edited or
    sent as an invoice: an edit would raise its total under a $0 payment."""
    return (order or {}).get("pay_method") == ZERO_TOTAL_METHOD


NO_CHARGE_EDIT_REFUSAL = ("This order was settled at no charge. "
                          "Raise a new order for the added items.")
# Every pay_method a settled $0 order carries. SQL filters list both.
FREE_METHODS = (ZERO_TOTAL_METHOD, NO_CHARGE_METHOD)


def is_free_order(order):
    """True for a $0 order settled either way: the auto-pay (2026-11-16) or the
    operator's No charge (2026-11-09). Both earn nothing and are never edited."""
    return is_zero_total_order(order) or is_no_charge(order)


def free_order_edit_refusal(order):
    """The refusal text for editing a settled $0 order, or None if it is not one."""
    if is_zero_total_order(order):
        return ZERO_TOTAL_EDIT_REFUSAL
    if is_no_charge(order):
        return NO_CHARGE_EDIT_REFUSAL
    return None


def _has_membership_or_biofield_line(items):
    """True when a line is one the paid grants key on: a membership tier line
    (membership_products.tier_of_line, as _grant_membership_line_on_paid reads it) or
    the biofield-analysis line (_grant_biofield_line_on_paid, _supply_cap_end). A $0
    paid Biofield would anchor the refill cap, so later paid refills would earn
    membership months against a free order (Glen, 2026-11-16: $0 earns none)."""
    from dashboard import membership_products as _mp
    for it in (items or []):
        if not isinstance(it, dict):
            continue
        if (it.get("slug") or "").strip().lower() == "biofield-analysis":
            return True
        if _mp.tier_of_line(it):
            return True
    return False


def _mark_proposed_order_paid(cx, order_id, *, method, amount_cents):
    """set_order_payment for a still-proposed, unpaid order only. The WHERE carries
    the state, so a second request, or an order that moved on, changes nothing.
    The receipt, ship-credit debit and stock move run only when this row changed."""
    cur = cx.execute(
        "UPDATE orders SET status='new', pay_status='paid', pay_method=?, "
        "paid_cents=?, paid_at=?, updated_at=? WHERE id=? AND status='proposed' "
        "AND COALESCE(pay_status,'')<>'paid'",
        (str(method or ""), int(amount_cents or 0), _now(), _now(), order_id))
    cx.commit()
    if cur.rowcount != 1:
        return False
    _ensure_portal_receipt(cx, order_id)
    _grant_paid_ebooks(cx, order_id)
    _consume_ship_credit_on_pay(cx, order_id)
    _stock_sync(cx, order_id)
    return True


def autopay_zero_total_order(cx, order_id):
    """Mark a just-created $0 in-house order paid. Glen, 2026-11-16: "automatically
    mark $0 invoices paid", and a $0 order earns no membership months ("no").

    The caller decides the order is new and its $0 is genuine (not floored, not a
    shipping-rate fallback). Here: only a 'proposed', unpaid order with at least one
    line, a stored total of exactly 0 and no membership or Biofield line (those stay
    unpaid for the operator).

    Points it redeemed are debited FIRST. If that fails (balance gone), the order
    stays proposed: no paid order carries an unfunded points discount. Then the
    conditional paid UPDATE, which lands it in the Paid lane and, only if it changed
    the row, makes the portal receipt, debits the shipping credit and moves stock.

    Deliberately NOT run: the membership/Biofield/supply grant hook, referral and
    scan-reward settlement, buyer points earn, fee-free points, dispensary settlement,
    the QBO booking call and every email. A paid ebook on the order IS delivered to
    the buyer's Library (_grant_paid_ebooks). Glen ruled that no-charge and $0 orders
    deliver ebooks (platform tab, 2026-11-30: "yes"). Returns True when it marked the
    order paid."""
    order = get_order(cx, order_id)
    if not order or not (order.get("items") or []):
        return False
    if (order.get("pay_status") or "") == "paid" or order.get("status") != "proposed":
        return False
    if int(order.get("total_cents") or 0) != 0:
        return False
    if _has_membership_or_biofield_line(order.get("items")):
        return False
    redeemed = int(order.get("points_redeemed_cents") or 0)
    if redeemed > 0:
        from dashboard import points as _points
        email = (order.get("email") or "").strip().lower()
        ref = (order.get("external_ref") or "").strip()
        if not email or not ref:
            print(f"[orders] zero-total auto-pay skipped for #{order_id}: points "
                  "redeemed but no email or reference to debit", flush=True)
            return False
        try:
            _points.init_points_table(cx)
            if not _points.has_entry(cx, order_ref=ref, reason="redeem", scope="rm"):
                _points.redeem(cx, email, value_cents=redeemed, order_ref=ref, scope="rm")
        except Exception as e:  # noqa: BLE001 - ValueError: balance spent elsewhere
            _safe_rollback(cx)
            print(f"[orders] zero-total auto-pay skipped for #{order_id}: points "
                  f"redeem failed: {e!r}", flush=True)
            return False
    return _mark_proposed_order_paid(cx, order_id, method=ZERO_TOTAL_METHOD,
                                     amount_cents=0)


def set_order_supply_months(cx, order_id, months):
    """Record the 1/2/3-month supply choice on an order. Anything else is 1."""
    try:
        n = int(months)
    except (TypeError, ValueError):
        n = 1
    if n not in (1, 2, 3):
        n = 1
    cur = cx.execute("UPDATE orders SET supply_months=?, updated_at=? WHERE id=?",
                     (n, _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def mark_order_paid_keep_status(cx, order_id, *, method, amount_cents):
    """Record payment on an order WITHOUT moving it into the fulfillment board — for
    digital / no-ship charges (e.g. the $1 biofield trial) that are created 'done'
    and must stay 'done'. Sets the same payment fields as set_order_payment but
    leaves status untouched. paid_at is only stamped once (first mark wins)."""
    cur = cx.execute(
        "UPDATE orders SET pay_status='paid', pay_method=?, paid_cents=?, "
        "paid_at=COALESCE(paid_at,?), updated_at=? WHERE id=?",
        (str(method or ""), int(amount_cents or 0), _now(), _now(), order_id))
    cx.commit()
    if cur.rowcount:
        _ensure_portal_receipt(cx, order_id)
        _grant_paid_ebooks(cx, order_id)
        _stock_sync(cx, order_id)
    return cur.rowcount > 0


def set_order_payment_claimed(cx, order_id, *, method):
    """Customer says they sent an off-platform payment (Zelle/Wise). Marks the
    invoice 'claimed' (pending OWNER confirmation) — does NOT mark it paid or
    move it into fulfillment; the OWNER confirms receipt via orders.record_payment."""
    cur = cx.execute(
        "UPDATE orders SET pay_status='claimed', pay_method=?, updated_at=? WHERE id=?",
        (str(method or ""), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def mark_invoice_sent(cx, order_id):
    cur = cx.execute("UPDATE orders SET invoice_sent_at=?, updated_at=? WHERE id=?",
                     (_now(), _now(), order_id))
    cx.commit()
    return cur.rowcount > 0


def held_credit_cents(cx, email, exclude_order_id=None):
    """Ship credit and points already promised to this customer's unpaid orders, as
    (ship_credit_cents, points_cents). Both are debited only when an order is paid, so
    until then a new order must not plan the same balance again. Glen, 2026-10-10: "put
    the credit on hold while payment is pending so it can't be used again." A cancelled
    order releases its hold; the 24-hour abandoned-checkout expiry cancels card ones."""
    # exclude_order_id: an invoice re-setting its own points must not count its own hold.
    sql = ("SELECT COALESCE(SUM(ship_credit_applied_cents),0), COALESCE(SUM(points_redeemed_cents),0) "
           "FROM orders WHERE lower(email)=? AND COALESCE(pay_status,'') != 'paid' "
           "AND COALESCE(status,'') != 'cancelled'")
    args = [(email or "").strip().lower()]
    if exclude_order_id is not None:
        sql += " AND id != ?"
        args.append(int(exclude_order_id))
    row = cx.execute(sql, tuple(args)).fetchone()
    return (max(0, int(row[0] or 0)), max(0, int(row[1] or 0))) if row else (0, 0)


# App-layer test for a line sold below its store price (app._order_has_line_below_store_price),
# injected so this module keeps no app import. Glen, 2026-10-10: an order earns points only
# when every line is at full store price. Signature: fn(order) -> bool.
_below_store_price_check = None


def set_below_store_price_check(fn):
    """Register the app-side below-store-price test (fn(order) -> bool)."""
    global _below_store_price_check
    _below_store_price_check = fn


def _has_line_below_store_price(order):
    """True when the registered check finds a line below store price. A check that raises,
    or no check registered at all (a process that never imported app), counts as True, so
    a failure never pays points the rule would refuse (round 2)."""
    if not _below_store_price_check:
        print(f"[orders] no below-store-price check registered; #{order.get('id')} earns "
              "nothing", flush=True)
        return True
    try:
        return bool(_below_store_price_check(order))
    except Exception as e:
        print(f"[orders] below-store-price check failed for #{order.get('id')}: {e!r}",
              flush=True)
        return True


def settle_order_points(cx, order, *, scope="rm", earn_pct=0.05):
    """On a PAID in-house order: redeem the points the customer applied and earn
    on full-price product spend. Idempotent per external_ref (guarded by
    points.has_entry), best-effort — never raises into the payment path. Email is
    lowercased to match the ledger (the funnel settler lowercases on write).

    Earn mirrors the funnel rule (full-price only: no discount, no points used, and no
    line below its store price)
    but omits the affiliate-first-order suppression — in-house manual orders are
    not affiliate-acquired, so that gate is a no-op for them."""
    from dashboard import points as _points
    if is_no_charge(order):
        return
    email = (order.get("email") or "").strip().lower()
    ref = (order.get("external_ref") or "").strip()
    if not email or not ref:
        return
    redeemed = int(order.get("points_redeemed_cents") or 0)
    discount = int(order.get("discount_cents") or 0)
    # Product spend nets out shipping + absorbed GET so points aren't earned on tax/shipping.
    product_cents = (int(order.get("total_cents") or 0)
                     - int(order.get("shipping_cents") or 0)
                     - int(order.get("get_cents") or 0))
    try:
        _points.init_points_table(cx)
        if redeemed > 0 and not _points.has_entry(cx, order_ref=ref, reason="redeem", scope=scope):
            try:
                _points.redeem(cx, email, value_cents=redeemed, order_ref=ref, scope=scope)
            except ValueError:
                pass  # balance already spent elsewhere; don't block the payment
        if discount == 0 and redeemed == 0 and product_cents > 0 \
                and not _has_line_below_store_price(order) \
                and not _points.has_entry(cx, order_ref=ref, reason="earn", scope=scope):
            _points.earn(cx, email, full_price_cents=product_cents, earn_pct=earn_pct,
                         order_ref=ref, scope=scope)
    except Exception as e:  # pragma: no cover - never crash the payment path
        print(f"[orders] points settle skipped for {ref}: {e!r}", flush=True)


def _invoice_paylink_enabled():
    return os.environ.get("INVOICE_PAYLINK_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


# Statuses for which a customer invoice may be emailed: the pre-fulfillment
# invoice stages plus 'new' (covers both the unpaid Cart lane and the Paid lane,
# where a paid order sends as a receipt copy). Fulfilled/closed orders are excluded.
_SENDABLE_INVOICE = _PRE_FULFILL + ("new",)


def _invoice_pdf_attachment(order):
    """[(filename, "application/pdf", bytes)] for the formal invoice, or None on any fault."""
    try:
        import app as _app
        from dashboard import invoice_pdf as _ipdf
        summary = _app._invoice_summary_with_ledger(order)
        return [(_ipdf.filename(summary), "application/pdf", _ipdf.render_invoice_pdf(summary))]
    except Exception as e:  # noqa: BLE001 - the link alone still lets them pay
        print(f"[invoice-pdf] order #{order.get('id')}: {type(e).__name__}: {e}", flush=True)
        return None


def _send_invoice_exec(params, ctx):
    """OWNER: email the customer a tokenized invoice link. For an unpaid invoice
    it's a review-and-pay link; for a paid order it's a paid-invoice receipt.
    Flag-gated (INVOICE_PAYLINK_ENABLED) — real customer email."""
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    if not _invoice_paylink_enabled():
        raise ValueError("invoice pay-link is disabled (INVOICE_PAYLINK_ENABLED off)")
    oid = int(params["order_id"])
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    if (order.get("source") or "") == "groovekart":
        # A store order was charged at the store checkout: the email would ask the
        # buyer to "pay securely here" and publish a pay card (2026-12-02).
        raise ValueError(f"order #{oid} is a GrooveKart store order, already charged at "
                         "the store checkout; there is no invoice to send")
    if is_zero_total_order(order):
        # Sending would email the customer a $0 receipt (Glen, 2026-11-16).
        raise ValueError(f"order #{oid} was paid automatically at $0; there is no "
                         "invoice to send")
    if order.get("status") not in _SENDABLE_INVOICE:
        raise ValueError(f"order #{oid} is '{order.get('status')}' — an invoice can only be "
                         "sent before it ships")
    email = (order.get("email") or "").strip()
    if not email:
        raise ValueError(f"order #{oid} has no customer email")
    from dashboard import invoice_approval as _approval
    if not _approval.is_approved(order):
        # Glen, 2026-12-21: "Every invoice has to be approved by Rae before it's
        # published or sent out." A paid receipt is an invoice too.
        raise ValueError("Rae has not approved this invoice yet.")
    from dashboard.practitioner_portal import create_order_invoice_token
    from dashboard import inbox as _inbox
    base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
    tok = create_order_invoice_token(oid)
    link = f"{base}/invoice/{tok}"
    # Send & Publish in one action: also surface the invoice as a pay card on the
    # client's portal (mirrors the composer's Publish-to-portal). Best-effort — a
    # publish hiccup never blocks the email send below.
    try:
        cx.execute("UPDATE orders SET portal_published=1, invoice_token=? WHERE id=?", (tok, oid))
        cx.commit()
    except Exception:
        pass
    # The stored name can be all lowercase ("Hi linda maher," to Linda Maher, 2026-10-13).
    # Glen's name rules capitalise it; mixed case is left as typed. Escaped for the HTML.
    import html as _html
    from dashboard.name_case import normalize_name
    raw_name = order.get("name")
    raw_name = raw_name.strip() if isinstance(raw_name, str) else ""   # never stop the send
    name = normalize_name(_html.unescape(raw_name)) or "there"
    name_html = _html.escape(name)
    ref = order.get("external_ref") or f"#{oid}"
    total = f"${(int(order.get('total_cents') or 0))/100:,.2f}"
    # Paid orders get a receipt; everything else (incl. claimed) gets the
    # review-and-pay link. Only the noun, lead sentence, and CTA button differ —
    # the greeting/signoff/link wrapper are shared so they can't drift.
    paid = (order.get("pay_status") == "paid")
    # The formal invoice as a PDF (Glen, 2026-11-04): the link opens the pay page, so
    # the document itself rides along. A drawing fault never stops the email.
    attachments = _invoice_pdf_attachment(order)
    att = " A PDF copy is attached." if attachments else ""
    if paid:
        subject = f"Your Remedy Match receipt {ref}"
        lead_plain = (f"Here's your paid invoice {ref} ({total}) — paid in full, mahalo.{att} "
                      f"View or download it here:")
        lead_html = (f"Here's your paid invoice <b>{ref}</b> (<b>{total}</b>) — paid in full, "
                     f"mahalo.{att} You can view or download it here:")
        btn_color, btn_label = "#3a5a40", "View &amp; download your invoice"
    else:
        subject = f"Your Remedy Match invoice {ref}"
        lead_plain = (f"Your invoice {ref} is ready ({total}).{att} View, adjust, ask "
                      f"questions, and pay here:")
        lead_html = (f"Your invoice <b>{ref}</b> is ready (<b>{total}</b>).{att} You can review "
                     f"it, adjust quantities, ask questions, and pay securely here:")
        btn_color, btn_label = "#7c5cbf", "View &amp; pay your invoice"
    plain = f"Hi {name},\n\n{lead_plain}\n{link}\n\nMahalo,\nDr. Glen Swartwout"
    html = (f"<p>Hi {name_html},</p><p>{lead_html}</p>"
            f"<p><a href='{link}' style='background:{btn_color};color:#fff;padding:10px 18px;"
            f"border-radius:6px;text-decoration:none'>{btn_label}</a></p>"
            f"<p>Mahalo,<br>Dr. Glen Swartwout</p>")
    try:
        _inbox.send_email(email, subject, plain, from_name="Dr. Glen Swartwout", html=html,
                          **({"attachments": attachments} if attachments else {}))
    except Exception as e:
        raise ValueError(f"could not send invoice email: {e}")
    mark_invoice_sent(cx, oid)
    # household cc: private copy to consented+subscribed caregivers (best-effort;
    # uses this function's own db connection — never opens a nested locked one)
    try:
        if (os.environ.get("HOUSEHOLD_SHARING_ENABLED", "") or "").strip().lower() in ("1", "true", "yes"):
            from dashboard import household as _hh
            _hh.init_household_tables(cx)
            for _care in _hh.cc_recipients_for(cx, email):
                try:
                    _inbox.send_email(_care, "An invoice is available for someone in your care",
                                       "A new invoice was sent to a member of your household. "
                                       "Open your portal to view it: https://illtowell.com/portal/login")
                except Exception as _e:
                    print(f"[household-cc] invoice copy to {_care}: {_e!r}", flush=True)
    except Exception as _e:
        print(f"[household-cc] invoice fanout: {_e!r}", flush=True)
    try:
        # Read-receipts (Task 5): remember the token that actually went to the
        # customer, so the Orders board can look up its open status later.
        cx.execute("UPDATE orders SET invoice_token=? WHERE id=?", (tok, oid))
        cx.commit()
    except Exception as e:
        print(f"[orders] invoice_token persist skipped for order #{oid}: {e!r}", flush=True)
    # When this was the last unpaid invoice in a household group, email each payer every
    # link they may pay (PAYER_LINKS_EMAIL_ENABLED). Best-effort: never fails the send.
    try:
        from dashboard import payer_links as _pl
        if _pl.enabled():
            _pl.send_for(cx, get_order(cx, oid), _inbox.send_email, base)
    except Exception as _e:
        print(f"[payer-links] order #{oid}: {_e!r}", flush=True)
    return {"order_id": oid, "link": link,
            "message": f"{'Receipt' if paid else 'Invoice'} {ref} emailed to {email}."}


def _confirm_exec(params, ctx):
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    if order.get("status") != "proposed":
        raise ValueError(f"order #{oid} is '{order.get('status')}', not a proposed invoice")
    set_order_status(cx, oid, "confirmed")
    return {"order_id": oid, "status": "confirmed",
            "message": f"Proposed invoice #{oid} confirmed — awaiting payment."}


# App-layer post-full-payment hook. Injected by app.py via
# set_membership_grant_hook() so the alt-pay path can deliver the real membership
# grant WITHOUT importing app (which would be circular: app imports this module).
# Mirrors dashboard.set_owner_token_check's inject-a-callback seam. Signature:
# hook(cx, order). Best-effort + idempotent per order inside the hook.
_membership_grant_hook = None


def set_membership_grant_hook(fn):
    """Register the app-side membership-line grant (fn(cx, order)); keeps this
    module free of an app import."""
    global _membership_grant_hook
    _membership_grant_hook = fn


# App-layer referral settlement, injected the same way as the membership grant above.
# The card path credits referrers through the settlement hub: the attribution reward
# (_SETTLEMENT_DEPS.settle_referral) and the referral-code reward inside settle_points.
# An order paid by Zelle, Wise, cheque, cash or an owner-recorded payment never reached
# either, so its referrer was never paid. Signature: hook(cx, order). Idempotent per
# order_ref inside the hook, so an order already settled by card cannot pay twice.
_referral_settle_hook = None


def set_referral_settle_hook(fn):
    """Register the app-side referral settlement (fn(cx, order)); keeps this
    module free of an app import."""
    global _referral_settle_hook
    _referral_settle_hook = fn


def settle_referrals_on_payment(cx, order):
    """Run the registered referral settlement for an order that has just become
    paid. Best-effort: a referral hiccup never fails the payment record."""
    if not _referral_settle_hook or not order or is_no_charge(order):
        return
    try:
        _referral_settle_hook(cx, order)
    except Exception as e:
        print(f"[orders] referral settle on payment skipped for #{order.get('id')}: {e!r}",
              flush=True)


# App-layer buyer points settlement for the payment-ledger path, injected like the hooks
# above. The card path settles points in its hub (app._settle_order_points: buyer earn,
# no points on a wholesale sale, the affiliate first-order rule). A payment recorded in
# the ledger (payments panel, Zelle import) settled no points at all. Signature:
# hook(cx, order). Idempotent per order_ref inside the hook.
_points_settle_hook = None


def set_points_settle_hook(fn):
    """Register the app-side buyer points settlement (fn(cx, order))."""
    global _points_settle_hook
    _points_settle_hook = fn


# The re-judge reaches only orders raised on or after its cutoff (card #1415, review
# round 3: "nothing changes on past orders"). The cutoff is stored once, at the first
# run, like dashboard/invoice_approval.py's grandfather cutoff; a later call keeps it.
_REJUDGE_CUTOFF = "paid-order-rejudge-cutoff"


def _init_rejudge_marks(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS points_rejudge_marks ("
               "name TEXT PRIMARY KEY, done_at TEXT)")
    cx.commit()


def record_rejudge_cutoff(cx, now=None):
    """Store the moment the paid-order re-judge took effect, once."""
    from . import dbwrite as _dbwrite
    _init_rejudge_marks(cx)
    _dbwrite.insert_or_ignore(cx, "points_rejudge_marks", ("name", "done_at"),
                              (_REJUDGE_CUTOFF, now or _now()), conflict_cols=("name",))
    cx.commit()


def rejudge_cutoff(cx):
    _init_rejudge_marks(cx)
    row = cx.execute("SELECT done_at FROM points_rejudge_marks WHERE name=?",
                     (_REJUDGE_CUTOFF,)).fetchone()
    return row[0] if row else None


def _when(s):
    from datetime import datetime as _dt, timezone as _tz
    try:
        d = _dt.fromisoformat(str(s).strip().replace("Z", "+00:00").replace(" ", "T"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=_tz.utc)


def ensure_rejudge_cutoff(cx):
    """The re-judge cutoff, recording it first if startup has not. This commits, so call
    it BEFORE taking an order row lock, never inside one (review round 4)."""
    cut = rejudge_cutoff(cx)
    if cut is None:
        record_rejudge_cutoff(cx)
        cut = rejudge_cutoff(cx)
    return cut


def created_on_or_after(order, cut):
    """True when the order was raised on or after the cutoff. Reads nothing. An order
    with an unreadable creation time is a legacy row and is left alone."""
    c, k = _when((order or {}).get("created_at")), _when(cut)
    return c is not None and k is not None and c >= k


def rejudge_allowed(cx, order):
    """True when the order was raised on or after the re-judge cutoff. Commits when it
    records the cutoff, so never call it under a row lock."""
    return created_on_or_after(order, ensure_rejudge_cutoff(cx))


def lock_order_row(cx, order_id):
    """Postgres: lock the order row until this transaction ends. SQLite: nothing, as its
    single writer already serialises the write. Nothing may commit between this and
    the credit it guards."""
    if db.backend_of(cx) == "postgres":
        cx.execute("SELECT id FROM orders WHERE id=? FOR UPDATE", (int(order_id),))


def rejudge_eligible(order, cut):
    """The checks a locked, freshly read order must pass before any re-judge credit:
    paid, not cancelled, not a no-charge gift, raised on or after the cutoff."""
    return bool(order) and order.get("pay_status") == "paid" \
        and order.get("status") != "cancelled" and not is_no_charge(order) \
        and created_on_or_after(order, cut)


# App-layer re-judge of the buyer's own-purchase earn on an order that is already paid
# and has been amended or topped up. Signature: hook(cx, order) -> cents credited. It
# credits only the shortfall and never takes points back (card #1415, 2026-12-22).
_points_rejudge_hook = None


def set_points_rejudge_hook(fn):
    """Register the app-side earn re-judge for a paid order (fn(cx, order))."""
    global _points_rejudge_hook
    _points_rejudge_hook = fn


def rejudge_points_on_paid_order(cx, order):
    """Re-judge the buyer's credits on an order already paid, after a later payment or an
    amendment. Credits the buyer's points balance with anything now owed and not yet
    given: the Zelle or Wise fee-free credit and the own-purchase earn. Points and credits
    apply to the next order (Glen, card #1409), so nothing here touches the order, its
    total, its redeemed points or any payment, and nothing is ever taken back. It runs
    none of the paid-transition effects (grants, referrals, emails). Best-effort.
    Only the passed order's id is used: the order is read again here (review round 2)."""
    if not order or order.get("id") is None:
        return
    order = get_order(cx, order["id"])
    if not order or is_no_charge(order) or order.get("pay_status") != "paid":
        return
    if order.get("status") == "cancelled":
        return
    cut = ensure_rejudge_cutoff(cx)              # commits: before any lock
    if not created_on_or_after(order, cut):
        return
    from . import points as _points
    _points.init_points_table(cx)                # commits: before any lock
    credit_fee_free_on_payment(cx, order, ledger_only=True, lock=True, cutoff=cut)
    _safe_commit(cx)      # ends the locked read on every path, credited or not
    if not _points_rejudge_hook:
        return
    try:
        _points_rejudge_hook(cx, order)
    except Exception as e:
        _safe_rollback(cx)
        print(f"[orders] points re-judge skipped for #{order.get('id')}: {e!r}", flush=True)


def settle_points_on_payment(cx, order):
    """Run the registered points settlement for an order that has just become paid.
    Best-effort: a points hiccup never fails the payment record."""
    if not order or is_no_charge(order):
        return
    credit_fee_free_on_payment(cx, order)
    if not _points_settle_hook:
        return
    try:
        _points_settle_hook(cx, order)
    except Exception as e:
        print(f"[orders] points settle on payment skipped for #{order.get('id')}: {e!r}",
              flush=True)


# Practitioner sales: their own wallet already carries a fee-free credit (dashboard/wallet.py).
_FEE_FREE_EXCLUDED_SOURCES = {"dropship", "dispensary", "personal", "wholesale"}


def _is_fee_free_method(method):
    """Zelle and Wise only. A mailed check does not earn it (Glen, 2026-09-10)."""
    m = str(method or "").strip().lower()
    return "zelle" in m or m == "wise" or m.startswith("wise ")


def earns_fee_free_points(order):
    """True when a Zelle or Wise payment on this order earns the client fee-free points."""
    source = str((order or {}).get("source") or "").strip().lower()
    return source not in _FEE_FREE_EXCLUDED_SOURCES


def fee_free_paid_cents(cx, order, *, action_method=None, action_cents=None,
                        ledger_only=False):
    """What the client paid on this order by Zelle or Wise, net of refunds, never more
    than the part of the total that other money did not already pay.

    The payment ledger holds most payments, and when it has any rows it is the whole
    record: the order row's pay_method and paid_cents are then copied from it, so adding
    them would count the same money twice (review round 3). A refund nets out against
    the method of the payment it refunds (its own method when it names none), so a
    refunded Zelle paid again counts once. Card, check and cash money paid first: a
    Zelle payment that only overpays an order already paid another way earns nothing
    (card #1415, review round 3).

    An order with no ledger payment rows falls back to its pay_method and paid_cents,
    unless ledger_only (the paid-order re-judge), which then counts nothing. The Record
    payment action writes no ledger row, so it passes its own method and amount; its part
    is at most what the ledger left unpaid (its confirm button sends the order total)."""
    oid = order.get("id")
    total = int(order.get("total_cents") or 0)
    rows = cx.execute(
        "SELECT id, kind, method, amount_cents, refunds_payment_id, status "
        "FROM order_payments WHERE order_id=? AND kind IN ('payment','refund')",
        (oid,)).fetchall()
    method_of = {r[0]: r[2] for r in rows if r[1] == "payment"}
    active = [r for r in rows if r[5] == "active"]
    ff_net = other_net = 0
    has_payment = False
    for r in active:
        amt = int(r[3] or 0)
        if r[1] == "payment":
            has_payment = True
            if _is_fee_free_method(r[2]):
                ff_net += amt
            else:
                other_net += amt
        else:
            m = method_of.get(r[4], r[2]) if r[4] is not None else r[2]
            if _is_fee_free_method(m):
                ff_net -= amt
            else:
                other_net -= amt
    ff_net, other_net = max(0, ff_net), max(0, other_net)
    cap = max(0, total - other_net)
    if action_method is not None:
        if _is_fee_free_method(action_method):
            ff_net += min(int(action_cents or total),
                          max(0, total - ff_net - other_net))
    elif not has_payment:
        if ledger_only:
            return 0
        if _is_fee_free_method(order.get("pay_method")):
            ff_net = int(order.get("paid_cents") or 0) or total
    return max(0, min(ff_net, cap))


def credit_fee_free_on_payment(cx, order, *, action_method=None, action_cents=None,
                               ledger_only=False, lock=False, cutoff=None):
    """Credit the client 3.5% of what they paid by Zelle or Wise, as loyalty points, when
    the order becomes paid (Glen, 2026-10-10). Shipping is part of what they paid. A
    courtesy price still earns it (Glen, 2026-10-11): it rewards how they paid. Idempotent
    per order (points.credit keys on order_ref and reason). Best-effort.

    The paid-order re-judge passes ledger_only (no fallback to the order row) and lock:
    on Postgres the order row is locked and read again before the figures are taken,
    as the earn re-judge does (review round 3)."""
    try:
        from . import points as _points
        if lock:
            # The caller ensured the cutoff and the points table already: both commit,
            # and nothing may commit between the lock and the credit (review round 4).
            lock_order_row(cx, order.get("id"))
            order = get_order(cx, order.get("id")) or {}
            if not rejudge_eligible(order, cutoff):
                return 0
        if not order or is_no_charge(order):
            return 0
        email = (order.get("email") or "").strip().lower()
        ref = (order.get("external_ref") or "").strip()
        if not email or not ref or not earns_fee_free_points(order):
            return 0
        try:
            paid = fee_free_paid_cents(cx, order, action_method=action_method,
                                       action_cents=action_cents, ledger_only=ledger_only)
        except Exception as e:
            # An order with no payments table yet (some local setups) lands here too.
            # Logged, so a missed credit can be found and re-run (review round 3).
            _safe_rollback(cx)
            print(f"[orders] fee-free read failed for #{order.get('id')}: {e!r}", flush=True)
            if lock:
                return 0         # the rollback ended the lock: credit nothing unguarded
            paid = 0
        cents = int(round(paid * _points.FEE_FREE_PCT))
        if cents <= 0:
            if lock:
                cx.commit()      # release the row lock
            return 0
        if not lock:
            _points.init_points_table(cx)   # it commits, which would drop the lock
        # Credit only the part not credited yet, so a later Zelle or Wise payment on an
        # order already credited, or already paid by card, earns on its own money (card
        # #1415, 2026-12-22). A void or refund lowers the figure owed and takes nothing
        # back; a rerun at the same figure credits nothing.
        credited = _points.credit_shortfall(cx, email, owed_cents=cents,
                                            reason=_points.FEE_FREE_REASON, order_ref=ref)
        cx.commit()
        return credited
    except Exception as e:
        # Postgres leaves a failed transaction aborted: roll it back so the caller's next
        # statement still runs (review rounds 1 and 2). The payment itself is committed.
        _safe_rollback(cx)
        print(f"[orders] fee-free credit skipped for #{order.get('id')}: {e!r}", flush=True)
        return 0


def _safe_commit(cx):
    try:
        cx.commit()
    except Exception:
        _safe_rollback(cx)


def _safe_rollback(cx):
    try:
        cx.rollback()
    except Exception:
        pass


def _record_payment_exec(params, ctx):
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    # Payment can be recorded on a pre-fulfillment invoice (proposed/confirmed) OR on
    # an unpaid Cart order (status 'new', e.g. a portal-reorder the customer pays in
    # person by check/cash). An already-paid order is rejected (no double-record).
    status = order.get("status")
    if status not in _PRE_FULFILL and status != "new":
        raise ValueError(f"order #{oid} is '{status}'; payment is recorded before it ships")
    if order.get("pay_status") == "paid":
        raise ValueError(f"order #{oid} is already marked paid")
    method = str(params.get("method", "")).strip()
    if method.lower() in FREE_METHODS:
        # These mark a free order and switch off the points redeem and the paid-order
        # hooks. Only their own actions may write them (review round 1).
        raise ValueError(f"'{method}' is not a payment method. Use Settle as no charge.")
    amount_cents = int(params.get("amount_cents") or order.get("total_cents") or 0)
    set_order_payment(cx, oid, method=method, amount_cents=amount_cents)
    # Settle points now that it's paid: redeem applied points + earn (idempotent).
    settle_order_points(cx, get_order(cx, oid))
    credit_fee_free_on_payment(cx, get_order(cx, oid), action_method=method,
                               action_cents=amount_cents)
    _o = get_order(cx, oid)
    if _o and (_o.get("source") or "") == "dispensary":
        try:
            from dashboard.dispensary_rewards import settle_dispensary_l2, settle_dispensary_margin
            settle_dispensary_l2(cx, _o, _o.get("external_ref"))
            # Alt-pay parity: credit the practitioner's own Wellness Credit (wallet margin)
            # + record the dispensary sale — the card path does this inline in the
            # checkout-return client block; alt-pay had no equivalent hook until now.
            settle_dispensary_margin(_o, _o.get("external_ref"))
        except Exception as _de:
            print(f"[dispensary] altpay settle (l2+margin) skipped: {_de!r}", flush=True)
    # Book ONE line-faithful QBO Sales Receipt now that payment is confirmed (alt-pay
    # parity with the Stripe-return path). Local import -- qbo_sale imports this module,
    # so a module-level import here would be circular; this function-scoped import is
    # safe since both modules are already fully loaded by call time. Best-effort +
    # idempotent (via qbo_sales_receipt_id) + a harmless no-op for orders with no stored
    # qbo_lines_json (invoice-based kinds not yet converted to paid-only).
    try:
        from . import qbo_sale as _qsale
        if _o:
            _qsale.book_sale_on_payment(cx, _o)
    except Exception as _qe:
        print(f"[orders] qbo sale booking skipped for #{oid}: {_qe!r}", flush=True)
    # Alt-pay parity: a membership bought by Zelle/check/owner-recorded payment must
    # deliver the real membership grant too -- the card path does this via the
    # settlement hub (_SETTLEMENT_DEPS.grant_membership_line). Fires ONLY here, on the
    # full-payment (mark-paid) transition. Injected hook -> no app import (circular).
    # Idempotent per order_ref inside the hook; best-effort so a grant hiccup never
    # fails the payment record.
    if _membership_grant_hook and _o:
        try:
            _membership_grant_hook(cx, _o)
        except Exception as _me:
            print(f"[orders] membership grant on payment skipped for #{oid}: {_me!r}", flush=True)
    # Alt-pay parity: credit the referrer, as the card path's settlement hub does.
    settle_referrals_on_payment(cx, _o)
    return {"order_id": oid, "status": "new", "pay_status": "paid",
            "pay_method": method, "paid_cents": amount_cents,
            "message": f"Payment recorded for order #{oid}"
                       + (f" via {method}" if method else "") + " — now in fulfillment."}


action(key="orders.confirm", module="orders", title="Confirm proposed invoice",
       description="Mark a proposed invoice confirmed (customer agreed).",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_confirm_exec)
action(key="orders.record_payment", module="orders", title="Record payment",
       description="Record payment on a proposed/confirmed invoice or an unpaid Cart "
                   "order (e.g. in-person check/cash) and move it into fulfillment.",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_record_payment_exec)
_NO_TAKEN_WORDS = ("", "false", "no", "0", "none")


def wants_already_taken(value):
    """True when a request's already_taken names any line: True, "all", a slug or a
    non-empty list. False, 0, blank and the words false, no or none mean nothing was
    taken by hand (review round 1)."""
    if value is None or isinstance(value, bool):
        return bool(value)
    if isinstance(value, (int, float)):
        return value != 0          # a non-zero number defers; the settle then asks for slugs
    if isinstance(value, str):
        return value.strip().lower() not in _NO_TAKEN_WORDS
    if isinstance(value, (list, tuple)):
        return any(str(v or "").strip() for v in value)
    return True


def can_settle_as_no_charge(order):
    """Whether mark_no_charge would accept this order as it stands: unpaid, live, $0,
    not GrooveKart, and not made $0 by credit or points."""
    o = order or {}
    return (o.get("pay_status") != "paid" and (o.get("status") or "") != "cancelled"
            and int(o.get("total_cents") or 0) == 0
            and (o.get("source") or "") != "groovekart"
            and int(o.get("ship_credit_applied_cents") or 0) == 0
            and int(o.get("points_redeemed_cents") or 0) == 0)


def _no_charge_taken_slugs(order, already_taken, units):
    """The slugs whose bottles were already taken off the shelf by hand. `already_taken`
    is True or "all" for every counted line, else a list of slugs. A slug that is not a
    counted line of this order is refused, so a typo cannot pass unnoticed."""
    if not wants_already_taken(already_taken):
        return []
    if already_taken is True or (isinstance(already_taken, str)
                                 and already_taken.strip().lower() == "all"):
        return sorted(units)
    if isinstance(already_taken, str):
        already_taken = [already_taken]
    if not isinstance(already_taken, (list, tuple)):
        raise ValueError("already_taken must be a list of product slugs, or true for all")
    out = []
    for s in already_taken:
        slug = str(s or "").strip()
        if slug not in units:
            raise ValueError(f"{slug or '(blank)'} is not a counted line on order "
                             f"#{order.get('id')}")
        out.append(slug)
    return sorted(set(out))


def _no_charge_mark_taken(cx, oid, slugs, units, now):
    """Record each hand-taken line as held by this order: qty is the line's qty and
    taken is at least that. An existing row with less taken is raised, never lowered.
    Caller holds the transaction. Returns [{slug, before, after}] for rows it changed,
    where before/after are (qty, taken) and before is None for a new row."""
    changed = []
    for slug in slugs:
        q = int(units[slug])
        row = cx.execute("SELECT qty, taken FROM stock_order_moves WHERE order_id=? "
                         "AND slug=?", (oid, slug)).fetchone()
        if row is None:
            cx.execute("INSERT INTO stock_order_moves (order_id, slug, qty, taken, "
                       "sold_at, updated_at) VALUES (?,?,?,?,?,?)",
                       (oid, slug, q, q, now, now))
            changed.append({"slug": slug, "before": None, "after": (q, q)})
            continue
        before = (int(row[0]), int(row[1]))
        after = (q, max(before[1], q))
        if after != before:
            cx.execute("UPDATE stock_order_moves SET qty=?, taken=?, updated_at=? "
                       "WHERE order_id=? AND slug=?", (after[0], after[1], now, oid, slug))
            changed.append({"slug": slug, "before": before, "after": after})
    return changed


def mark_no_charge(cx, order_id, *, already_taken=None, catalog=None):
    """Settle a $0 order as a gift: paid, by 'no charge', with no payment row.

    Refused unless the total is $0, the order is not cancelled and not already paid,
    it is not a GrooveKart order, and no ship credit or points made it $0 (those are
    paid with credit and go through Record payment, which spends the credit). Every
    one of those conditions is in the UPDATE's WHERE too, so a change that lands after
    the read cannot be overwritten. Proposed or confirmed moves to 'new', as Record
    payment does. Nothing is emailed and no paid-order reward or grant fires, with one
    exception: a paid ebook on the order is delivered to the buyer's Library
    (_grant_paid_ebooks). Glen ruled that no-charge and $0 orders deliver ebooks
    (platform tab, 2026-11-30: "yes").

    The stock sync commits on its own, so it cannot share the settle's transaction.
    Instead the call is safe to repeat: on an order already settled as no charge it
    re-runs the portal receipt and the stock sync, both idempotent, and refuses
    nothing. A crash between the settle and the sync is healed by running it again.

    `already_taken`: lines whose bottles were taken off the count by hand before this
    order existed. Each gets a stock_order_moves row holding its qty as already taken,
    so the sync takes nothing for it, and a cancel puts it back once, as it would for
    any paid order. Written in the same transaction as the paid flag.

    Returns (order, already_taken slugs, marker rows changed, resumed)."""
    from dashboard import stock_counts as _stock
    oid = int(order_id)
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    if (order.get("status") or "") == "cancelled":
        raise ValueError(f"order #{oid} is cancelled")
    resumed = order.get("pay_status") == "paid" and is_no_charge(order)
    if order.get("pay_status") == "paid" and not resumed:
        raise ValueError(f"order #{oid} is already marked paid")
    total = int(order.get("total_cents") or 0)
    if total != 0:
        raise ValueError(f"order #{oid} totals ${total / 100:.2f}; only a $0 order "
                         "can be settled as no charge")
    if (order.get("source") or "") == "groovekart":
        raise ValueError(f"order #{oid} is a GrooveKart order")
    if (int(order.get("ship_credit_applied_cents") or 0) > 0
            or int(order.get("points_redeemed_cents") or 0) > 0):
        raise ValueError(f"order #{oid} is $0 because credit or points cover it; "
                         "record it as a payment so the credit is spent")
    # The markers are written from these items, so the guarded UPDATE below also pins
    # them: an edit that lands after this read refuses the settle (review round 2).
    _raw = cx.execute("SELECT COALESCE(items_json,'') FROM orders WHERE id=?",
                      (oid,)).fetchone()
    items_seen = str(_raw[0]) if _raw else ""
    # Units come from the same read the guard pins, so the markers and the pin
    # describe one set of lines (review round 3).
    units = _stock.units_for_items(_stock._parse_items(items_seen), _stock._catalog(catalog))
    taken = _no_charge_taken_slugs(order, already_taken, units)
    now = _now()
    if taken:
        _stock.ensure_tables(cx)   # before the lock: table setup must not end the transaction
    try:
        changed = []
        # The order row is locked first (a row lock on Postgres, the write lock on
        # SQLite), so a cancel or edit cannot land between the guard and the markers.
        if resumed:
            cur = cx.execute(
                "UPDATE orders SET updated_at=updated_at WHERE id=? "
                "AND COALESCE(pay_status,'')='paid' "
                "AND LOWER(TRIM(COALESCE(pay_method,'')))=? "
                "AND COALESCE(status,'')<>'cancelled' "
                "AND COALESCE(items_json,'')=?",
                (oid, NO_CHARGE_METHOD, items_seen))
        else:
            cur = cx.execute(
                "UPDATE orders SET status=CASE WHEN status IN ('proposed','confirmed') "
                "THEN 'new' ELSE status END, pay_status='paid', pay_method=?, "
                "paid_cents=0, paid_at=?, updated_at=? WHERE id=? "
                "AND COALESCE(pay_status,'')<>'paid' "
                "AND COALESCE(status,'')<>'cancelled' AND COALESCE(total_cents,0)=0 "
                "AND COALESCE(ship_credit_applied_cents,0)=0 "
                "AND COALESCE(points_redeemed_cents,0)=0 "
                "AND COALESCE(source,'')<>'groovekart' "
                "AND COALESCE(items_json,'')=?",
                (NO_CHARGE_METHOD, now, now, oid, items_seen))
        if cur.rowcount != 1:
            raise ValueError(f"order #{oid} changed while it was being settled")
        if taken:
            changed = _no_charge_mark_taken(cx, oid, taken, units, now)
        cx.commit()
    except Exception:
        _safe_rollback(cx)
        raise
    _ensure_portal_receipt(cx, oid)
    _grant_paid_ebooks(cx, oid)
    _stock_sync(cx, oid)
    return get_order(cx, oid), taken, changed, resumed


def set_delivered_on(cx, order_id, delivered_on):
    """Set or clear the day a $0 order was delivered, then sync its stock.
    Set before its bottles leave, a later date keeps them on the shelf until that day,
    and a past or blank date lets them go now. Once they have left, the date only
    dates the delivery on the family statement. Refused for an order that costs money
    or is paid with credit or points, a cancelled order and a GrooveKart order.
    Returns the order."""
    import re as _re
    oid = int(order_id)
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    if (order.get("status") or "") == "cancelled":
        raise ValueError(f"order #{oid} is cancelled")
    if (order.get("source") or "") == "groovekart":
        raise ValueError(f"order #{oid} is a GrooveKart order")
    if int(order.get("total_cents") or 0) != 0:
        raise ValueError(f"order #{oid} is not a $0 order; only a $0 order takes a "
                         "delivered date")
    if (int(order.get("ship_credit_applied_cents") or 0) > 0
            or int(order.get("points_redeemed_cents") or 0) > 0):
        raise ValueError(f"order #{oid} is paid with credit or points; only a gift at "
                         "$0 takes a delivered date")
    d = str(delivered_on or "").strip()
    if d:
        if not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            raise ValueError("delivered date must be YYYY-MM-DD")
        try:
            datetime.strptime(d, "%Y-%m-%d")
        except ValueError:
            raise ValueError(f"{d} is not a real date")
    try:
        cur = cx.execute("UPDATE orders SET delivered_on=?, updated_at=? WHERE id=? "
                         "AND COALESCE(total_cents,0)=0 "
                         "AND COALESCE(status,'')<>'cancelled'",
                         (d or None, _now(), oid))
        if cur.rowcount != 1:
            raise ValueError(f"order #{oid} changed while its date was being set")
        cx.commit()
    except Exception:
        _safe_rollback(cx)
        raise
    _stock_sync(cx, oid)
    return get_order(cx, oid)


def _set_delivered_on_exec(params, ctx):
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    o = set_delivered_on(cx, oid, params.get("delivered_on"))
    d = o.get("delivered_on") or ""
    return {"order_id": oid, "delivered_on": d,
            "message": (f"Order #{oid} delivered on {d}." if d
                        else f"Order #{oid} delivered date cleared.")}


action(key="orders.set_delivered_on", module="orders", title="Set delivered date",
       description="Set the day a $0 order was delivered. Its bottles leave the shelf "
                   "on that day, and the family statement lists it in that month.",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_set_delivered_on_exec)


def correct_name(cx, oid, old_name, new_name):
    """Correct the customer name an order copied (Glen, 2026-12-04: "Dalla Guardia",
    two words). Compare-and-set: the order's name must still read exactly `old_name`.
    The ship-to name in the address is corrected too when it reads the same. Nothing
    else changes but updated_at: no totals, status, stock, mail or ledger."""
    old = old_name or ""
    new = " ".join((new_name or "").split())
    if not old.strip() or not new:
        raise ValueError("both the old and the new name are needed")
    if old == new:
        raise ValueError("the new name is the same as the old one")
    row = cx.execute("SELECT name, address_json FROM orders WHERE id=?", (oid,)).fetchone()
    if not row:
        raise ValueError(f"order #{oid} not found")
    cur_name, raw_addr = row[0], row[1]
    if (cur_name or "") != old:      # exact, as stored (review round 2)
        raise ValueError(f"order #{oid} does not read {old!r}; nothing changed")
    try:
        addr = json.loads(raw_addr or "{}")
    except ValueError:
        addr = None
    addr_changed = isinstance(addr, dict) and (addr.get("name") or "") == old
    new_addr = raw_addr
    if addr_changed:
        addr["name"] = new
        new_addr = json.dumps(addr)
    try:
        # Compare-and-set on BOTH columns as read, so an address edited in between is
        # never overwritten with a stale copy. updated_at records the correction.
        cur = cx.execute("UPDATE orders SET name=?, address_json=?, updated_at=? "
                         "WHERE id=? AND name=? AND COALESCE(address_json,'')=?",
                         (new, new_addr, _now(), oid, cur_name, raw_addr or "")).rowcount
        if cur != 1:
            raise ValueError(f"order #{oid} changed while its name was being corrected")
        cx.commit()
    except Exception:
        _safe_rollback(cx)
        raise
    return get_order(cx, oid), addr_changed


def _correct_name_exec(params, ctx):
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    o, addr_changed = correct_name(cx, oid, params.get("old_name"), params.get("new_name"))
    return {"order_id": oid, "name": o.get("name"), "ship_to_changed": addr_changed,
            "message": f"Order #{oid} name corrected"
                       + (" (and its ship-to)." if addr_changed else ".")}


action(key="orders.correct_name", module="orders", title="Correct customer name",
       description="Fix the spelling of the name an order copied. Changes only the name "
                   "and a matching ship-to name; nothing is sent.",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_correct_name_exec)


def _mark_no_charge_exec(params, ctx):
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    o, taken, changed, resumed = mark_no_charge(
        cx, oid, already_taken=params.get("already_taken"))
    verb = "was already settled as no charge; receipt and stock re-checked" if resumed \
        else "settled as no charge"
    return {"order_id": oid, "status": o.get("status"), "pay_status": "paid",
            "pay_method": NO_CHARGE_METHOD, "paid_cents": 0, "already_taken": taken,
            "marker_rows_changed": [
                {"slug": c["slug"],
                 "before": None if c["before"] is None else
                 {"qty": c["before"][0], "taken": c["before"][1]},
                 "after": {"qty": c["after"][0], "taken": c["after"][1]}}
                for c in changed],
            "resumed": resumed,
            "message": f"Order #{oid} {verb}."
                       + (f" Already taken by hand: {', '.join(taken)}." if taken else "")}


# Owner only, like Record payment. Rae's per-user token resolves to the owner role
# (rbac.SCOPE_ROLES), so she can run it; Shaira's VA token cannot.
action(key="orders.mark_no_charge", module="orders", title="Settle as no charge",
       description="Settle a $0 invoice as a gift: marks it paid by 'no charge', takes "
                   "its bottles off the shelf, and pays out no points, credit or grants.",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_mark_no_charge_exec)
action(key="orders.send_invoice", module="orders", title="Send & publish invoice",
       description="Email the customer a pay-link for a proposed/confirmed invoice.",
       risk_tier=LOW_WRITE, permission=(OWNER, OPS))(_send_invoice_exec)


def _set_tracking_exec(params, ctx):
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    tn = str(params.get("tracking_number", "")).strip()
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    set_order_tracking(cx, oid, tn)
    status = order.get("status") if order.get("status") in ("done", "delivered") else "shipped"
    set_order_status(cx, oid, status)
    return {"order_id": oid, "tracking_number": tn, "status": status,
            "message": f"Order #{oid} tracking updated" + (f" ({tn})." if tn else ".")}


action(key="orders.set_tracking", module="orders", title="Set tracking + ship",
       description="Record a tracking number and mark the order shipped.",
       risk_tier=LOW_WRITE, permission=(OWNER, OPS, VA))(_set_tracking_exec)


def _create_label_exec(params, ctx):
    from dashboard import easypost as EP
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    if not EP.label_api_configured():
        return {"order_id": oid, "handoff": EP.CLICKNSHIP_URL,
                "message": "No label API configured. Buy the label on USPS Click-N-Ship, "
                           "then use Ship + tracking to record the number."}
    from_addr = (ctx or {}).get("from_address") or EP.ship_from()
    from dashboard import shipping as SH
    order["shipping_box_size"] = SH.box_size_for_charged_cents(
        order.get("shipping_cents"))
    out = EP.buy_label(order, from_addr)
    set_order_label(cx, oid, out.get("label_url", ""), out.get("tracking_number"))
    return {"order_id": oid, "tracking_number": out.get("tracking_number", ""),
            "label_url": out.get("label_url", ""),
            "message": f"Label bought for order #{oid} (tracking {out.get('tracking_number','')})."}


action(key="orders.create_label", module="orders", title="Create shipping label",
       description="Buy a USPS label (EasyPost) or hand off to Click-N-Ship.",
       risk_tier=LOW_WRITE, permission=(OWNER, OPS, VA))(_create_label_exec)


def _fulfill_lines_exec(params, ctx):
    """Record a shipment: qty sent per line. Shortfall stays backordered; when
    every line is cleared the order is marked done, else it stays shipped."""
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    if order.get("status") not in ("new", "packed", "shipped"):
        raise ValueError(
            f"order #{oid} is '{order.get('status')}' — only paid orders in "
            "fulfillment (new/packed/shipped) can be fulfilled")
    note = params.get("note")
    tracking_number = str(params.get("tracking_number") or "").strip()
    if tracking_number:
        set_order_tracking(cx, oid, tracking_number)
    recorded = []
    for ln in (params.get("lines") or []):
        try:
            idx = int(ln.get("index"))
            q = int(ln.get("qty") or 0)
        except (TypeError, ValueError):
            continue
        got = record_fulfillment(cx, oid, idx, ln.get("slug"), q, note=note)
        if got > 0:
            recorded.append({"index": idx, "qty": got})
    if not recorded:
        raise ValueError("no quantities to record")
    back = order_backorder_units(cx, oid)
    new_status = "done" if back <= 0 else "shipped"
    set_order_status(cx, oid, new_status)
    sent = sum(r["qty"] for r in recorded)
    return {"order_id": oid, "fulfilled": recorded, "backorder_units": back,
            "tracking_number": tracking_number or order.get("tracking_number") or "",
            "status": new_status,
            "message": f"Order #{oid}: recorded {sent} unit(s) shipped"
                       + (f", {back} still backordered." if back else " — fully fulfilled.")}


action(key="orders.fulfill_lines", module="orders", title="Record shipment (fulfill lines)",
       description="Record qty shipped per line; backorder = ordered minus fulfilled.",
       risk_tier=LOW_WRITE, permission=(OWNER, OPS, VA))(_fulfill_lines_exec)


def _gmail_send_tracking(to, subject, html):
    """Best-effort customer email via the inbox Gmail sender. Production-only;
    returns False (not an error) when Gmail is unavailable."""
    try:
        from dashboard.inbox import send_email
        send_email(to, subject, html, from_name="Dr. Glen Swartwout")
        return True
    except Exception as e:
        print(f"[orders] tracking email skipped: {e!r}", flush=True)
        return False


def _send_tracking_exec(params, ctx):
    from dashboard import tracking as T
    cx = (ctx or {}).get("cx") or (params or {}).get("cx")
    if cx is None:
        raise ValueError("no db connection")
    oid = int(params["order_id"])
    order = get_order(cx, oid)
    if not order:
        raise ValueError(f"order #{oid} not found")
    tn = order.get("tracking_number") or ""
    if not tn:
        raise ValueError("order has no tracking number yet (create a label or set tracking first)")
    email = order.get("email") or ""
    # Re-send guard: if this tracking number was already notified, do not email
    # the customer again (avoids a duplicate email on a second button press).
    try:
        T.init_tracking_schema(cx)
    except Exception:
        pass
    existed = cx.execute("SELECT id FROM shipments WHERE tracking_number=?", (tn,)).fetchone()
    if existed:
        set_order_tracking(cx, oid, tn, shipment_id=existed[0])
        return {"order_id": oid, "tracking_number": tn, "emailed": False,
                "message": f"Tracking {tn} was already sent for order #{oid}."}
    em = T.build_tracking_email(tn, order.get("name"))
    sent = _gmail_send_tracking(email, em.get("subject", "tracking number"), em.get("html", "")) if email else False
    try:
        T.record_shipment(cx, tracking_number=tn, recipient_name=order.get("name"),
                          resolved_email=email, status=("sent" if sent else "drafted"),
                          order_uuid=order.get("external_ref"))
        sh = cx.execute("SELECT id FROM shipments WHERE tracking_number=?", (tn,)).fetchone()
        if sh:
            set_order_tracking(cx, oid, tn, shipment_id=sh[0])
    except Exception as e:
        print(f"[orders] shipment record: {e!r}", flush=True)
    verb = "sent to" if sent else "drafted for"
    return {"order_id": oid, "tracking_number": tn, "emailed": sent,
            "message": f"Tracking {tn} {verb} {email or 'customer'}."}


action(key="orders.send_tracking", module="orders", title="Send tracking email",
       description="Email the customer their tracking number and record the shipment.",
       risk_tier=LOW_WRITE, permission=(OWNER, OPS, VA))(_send_tracking_exec)


def open_fulfillment_orders(cx):
    """Open (new/packed) orders as [{created_at, source}] — the single source of
    the fulfillment-queue read. Shared by orders_signal and b2b_signal so the
    home board reads the queue once per load (request-cached during aggregation)."""
    from dashboard.signals import request_cached

    def _read():
        # An order held in an OPEN household batch is owned by that batch (it
        # ships combined on release), so it must not also count as an
        # individually-open fulfillment order. Released/cancelled holds no longer
        # match, so their orders re-count. Lazily ensure the holds table exists —
        # this read runs from the home-board signal path, which doesn't init it.
        from dashboard import household_holds as _hh
        _hh.init_hold_tables(cx)
        cur = cx.execute(
            "SELECT created_at, source FROM orders WHERE status IN ('new','packed') "
            "AND (hold_group_id IS NULL "
            "OR hold_group_id NOT IN (SELECT id FROM household_holds WHERE status='open'))")
        return [{"created_at": row[0], "source": row[1]} for row in cur.fetchall()]

    return request_cached("orders:open_fulfillment", _read)


@_signal("orders")
def orders_signal(cx, actor=None, now=None):
    try:
        rows = open_fulfillment_orders(cx)
    except Exception:
        return {"level": GRAY, "summary": "Not yet wired", "top_actions": [], "count": 0}
    n = len(rows)
    if n == 0:
        return {"level": GREEN, "summary": "No orders to fulfill", "top_actions": [], "count": 0}
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(hours=24)
    aging = 0
    for r in rows:
        try:
            ts = datetime.fromisoformat(r["created_at"])
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts < cutoff:
                aging += 1
        except Exception:
            pass
    level = RED if aging else AMBER
    summary = f"{n} to fulfill" + (f", {aging} aging over 24h" if aging else "")
    return {"level": level, "summary": summary,
            "top_actions": [{"label": "Open orders board", "href": "/console/orders"}],
            "count": n}


def effective_shipping_cents(pickup, computed_cents):
    """Shipping for an order: 0 when it's a pickup (no shipping), else the
    computed amount. Single source of the pickup-shipping rule."""
    if pickup:
        return 0
    try:
        return int(computed_cents or 0)
    except (TypeError, ValueError):
        return 0


def channel_on_edit(pickup, existing_channel):
    """Channel for an edited order. The pickup checkbox is authoritative, so
    unchecking it returns a pickup order to 'retail' and shipping is charged
    again. Any other channel (e.g. wholesale) is preserved untouched."""
    if pickup:
        return "pickup"
    if (existing_channel or "") == "pickup":
        return "retail"
    return existing_channel or "retail"


# Registers orders.link_fmp_clients_by_name (card #844). Imported here, at the end, so
# every process that loads the order actions loads this one too. fmp_client_links does
# not import this module, so there is no cycle.
import dashboard.fmp_client_links  # noqa: E402,F401
