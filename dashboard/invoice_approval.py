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
# What Rae approved, kept while a client's own edits carry her approval: lines and money
# as JSON. Client edits are judged against it, not only against the step before, so a
# run of small carried steps cannot add up to more than she approved (card #1419).
BASE_COL = "rae_approved_base"

NOT_APPROVED = "Rae has not approved this invoice yet."
HOLDING = "This invoice is being finalised. You will receive it shortly."
ONLY_RAE = ("Only Rae or Glen can approve an invoice, signed in with their own email link. "
            "The master key cannot.")
STALE = "This invoice changed after you opened it. Reload and check it again."

_MARK = "grandfather-before-rule"
_CUTOFF = "grandfather-cutoff"


class StaleApproval(ValueError):
    """Rae was shown different content from what the invoice holds now."""

_LINE_KEYS = ("slug", "name", "qty", "unit_cents", "line_cents")
_MONEY_KEYS = ("total_cents", "discount_cents", "adjustment_cents", "shipping_cents",
               "get_cents", "points_redeemed_cents")


def _now():
    # Microseconds: two approvals in one second still start two waiting spells.
    return datetime.now(timezone.utc).isoformat()


def ensure_columns(cx):
    """Additive: the four approval columns on orders. Safe on both backends.
    The grandfather cutoff is recorded first, before any column exists, so every
    order raised after the rule shipped is later than it."""
    missing = [c for c in COLUMNS if not db.column_exists(cx, "orders", c)]
    if missing:
        record_cutoff(cx)
    for col in missing:
        cx.execute(f"ALTER TABLE orders ADD COLUMN {col} TEXT")
    if not db.column_exists(cx, "orders", BASE_COL):
        cx.execute(f"ALTER TABLE orders ADD COLUMN {BASE_COL} TEXT")
    cx.commit()


def snapshot(order):
    """The approved content as JSON: each line's slug, format, quantity and price, and
    the money figures. Stored as rae_approved_base."""
    o = order or {}
    lines = []
    for it in _items(o):
        if isinstance(it, dict):
            lines.append({k: it.get(k) for k in _LINE_KEYS + ("format",)})
        else:
            lines.append(it)
    doc = {"items": lines, **{k: _int(o.get(k)) for k in _MONEY_KEYS}}
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str)


def base_of(order):
    """The approved content Rae signed off (snapshot), or None when none is stored
    or it cannot be read."""
    raw = (order or {}).get(BASE_COL)
    if not raw:
        return None
    try:
        doc = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return doc if isinstance(doc, dict) and isinstance(doc.get("items"), list) else None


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


# The columns is_approved reads. A caller that lists invoices selects these in the
# same SELECT, so approval is decided from the content it actually fetched.
APPROVAL_COLUMNS = ("source", "email", "items_json", "rae_approved_fp") + _MONEY_KEYS


def approval_sql(alias=""):
    """'source, email, ...' for a SELECT; with alias 'o', 'o.source, o.email, ...'."""
    pre = f"{alias}." if alias else ""
    return ", ".join(pre + c for c in APPROVAL_COLUMNS)


def approved_row(values):
    """is_approved for the APPROVAL_COLUMNS values of one fetched row, in that
    order: the row's own content against the row's own rae_approved_fp."""
    return is_approved(dict(zip(APPROVAL_COLUMNS, tuple(values))))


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
    approves only what she was shown. Approving content already approved the same
    way is a no-op (already_approved): the original time and approver are kept."""
    return approve_once(cx, order_id, by=by, via=via, now=now, seen_fp=seen_fp)[0]


def approve_once(cx, order_id, *, by, via, now=None, seen_fp=None):
    """approve(), returning (fingerprint, written). written is False when nothing was
    stored: the content already carried this approval, or the approval on the order
    changed after it was read here (another click or path got there first)."""
    from dashboard import orders as _orders
    # Read before the order: an ask-again after this point changes the mark, and the
    # UPDATE below then writes nothing, even if the approval columns look as they did.
    asked = _ask_again_mark(cx, order_id)
    order = _orders.get_order(cx, int(order_id))
    if not order:
        raise ValueError(f"order #{order_id} not found")
    fp = fingerprint(order)
    if seen_fp is not None and seen_fp != fp:
        raise StaleApproval(STALE)
    if already_approved(order, via):
        return fp, False    # a second click: the first approval stands, nothing written
    # Conditional on the approval read above (fingerprint, time and path: a
    # compare-and-set): a request that read
    # the order before another click or a newer approval landed writes nothing, so an
    # older request never replaces a newer approval. The second clause keeps a racing
    # duplicate of the same approval from rewriting it even if the read was fresh.
    cur = cx.execute(
        "UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, rae_approved_by=?, "
        f"rae_approved_via=?, {BASE_COL}=? WHERE id=? "
        "AND COALESCE(rae_approved_fp,'')=? AND COALESCE(rae_approved_at,'')=? "
        "AND COALESCE(rae_approved_via,'')=? AND NOT ("
        "COALESCE(rae_approved_fp,'')=? AND COALESCE(rae_approved_via,'')=? "
        "AND COALESCE(rae_approved_at,'')<>'') "
        "AND COALESCE((SELECT done_at FROM invoice_approval_marks WHERE name=?),'')=?",
        (fp, now or _now(), str(by or ""), str(via or ""), snapshot(order),
         int(order_id), str(order.get("rae_approved_fp") or ""),
         str(order.get("rae_approved_at") or ""), str(order.get("rae_approved_via") or ""),
         fp, str(via or ""), _ask_mark_name(order_id), asked))
    written = cur.rowcount == 1
    cx.commit()
    return fp, written


def _ask_mark_name(order_id):
    return f"ask-again:{int(order_id)}"


def _ask_again_mark(cx, order_id):
    """When ask_again last cleared this order's approval, or '' if never. An approve
    that read the order before that moment writes nothing (approve_once), so a click
    in flight cannot restore an approval Rae was asked to give again."""
    _init_marks(cx)
    row = cx.execute("SELECT done_at FROM invoice_approval_marks WHERE name=?",
                     (_ask_mark_name(order_id),)).fetchone()
    return str(row[0] or "") if row else ""


def already_approved(order, via):
    """True when the order's current content already carries an approval made the
    same way (Glen, 2026-12-31: Rae clicked Approve and saw nothing change, so she
    may click again). approve() then writes nothing: the first time, approver and
    baseline stand. A content change alters the fingerprint, so a changed invoice
    is approvable again. An approval made another way (before-rule, client-edit) is
    replaced by an explicit one."""
    o = order or {}
    return (bool(o.get("rae_approved_at")) and bool(o.get("rae_approved_fp"))
            and o.get("rae_approved_fp") == fingerprint(o)
            and str(o.get("rae_approved_via") or "") == str(via or ""))


NO_APPROVAL_NEEDED = ("This order does not need Rae's approval: it was placed and paid "
                      "at a checkout, so there is no invoice to put in her queue.")
NOT_SETTLED = "The one-time before-rule stamp has not run yet. Try again after a restart."
APPROVED_SINCE = "The approval changed since you read it; nothing changed"
MISSING_AT = "Send the approval time you read (rae_approved_at)"
NOT_SENDABLE = ("This order is cancelled or replaced, so nothing of it would be sent. "
                "Nothing changed.")


class AskRefused(ValueError):
    """ask_again refused the request and changed nothing. str(e) is the reason."""


class ApprovedSince(AskRefused):
    """The approval the caller saw is no longer the one on the order."""


class MissingApprovalTime(AskRefused):
    """The caller sent no readable rae_approved_at."""


class ApprovalNotNeeded(AskRefused):
    """The order is not one Rae approves (a customer checkout order)."""


class NotSendable(AskRefused):
    """The order is cancelled or replaced: nothing of it would be sent."""


class NotSettled(AskRefused):
    """grandfather() has not run, so it could stamp the cleared order again."""


def ask_again(cx, order_id, *, by, seen_at):
    """Put an approved invoice back in Rae's queue (Glen, 2026-12-22, order 358: a
    'before-rule' invoice that was never actually sent). Clears the four approval
    columns on this one order and nothing else. Returns True when it moved the order
    to waiting, False when it was already waiting (nothing done).

    The waiting email is keyed by spell(), which reads "never" once the approval is
    cleared. A "never" notice row left from an earlier waiting spell would mute the
    email for this new one, so it is removed here, and only on the transition.

    grandfather() is the only code that stamps an order without Rae, and it runs once
    behind its marker row. Without that marker it could stamp this order again, so
    this refuses until the marker exists.

    seen_at is rae_approved_at as the caller read it. Only that approval is cleared:
    if Rae approved again in between (or a retry arrives after she did), the approval
    on the order is a newer one and this raises ApprovedSince, changing nothing."""
    from dashboard import orders as _orders
    order = _orders.get_order(cx, int(order_id))
    if not order:
        raise LookupError(f"order #{order_id} not found")
    if not needs_approval(order):
        raise ApprovalNotNeeded(NO_APPROVAL_NEEDED)
    if (order.get("status") or "") == "cancelled" or order.get("superseded_by_order_id"):
        raise NotSendable(NOT_SENDABLE)
    if not seen_at or _parse_when(seen_at) is None:
        raise MissingApprovalTime(MISSING_AT)
    if not is_approved(order):
        return False
    if str(seen_at) != str(order.get("rae_approved_at") or ""):
        raise ApprovedSince(APPROVED_SINCE)
    _init_marks(cx)
    if not cx.execute("SELECT 1 FROM invoice_approval_marks WHERE name=?",
                      (_MARK,)).fetchone():
        raise NotSettled(NOT_SETTLED)
    init_notice_table(cx)
    # Conditional on the approval just read: a concurrent second click clears nothing.
    cur = cx.execute("UPDATE orders SET rae_approved_fp=NULL, rae_approved_at=NULL, "
                     "rae_approved_by=NULL, rae_approved_via=NULL, rae_approved_base=NULL "
                     "WHERE id=? AND rae_approved_fp=? AND rae_approved_at=?",
                     (int(order_id), order.get("rae_approved_fp"), str(seen_at)))
    if cur.rowcount != 1:
        cx.commit()
        raise ApprovedSince(APPROVED_SINCE)
    cx.execute("DELETE FROM rae_invoice_notices WHERE order_id=? AND spell='never'",
               (int(order_id),))
    # Moves an approve that read the order before this clear onto a refused write.
    dbwrite.insert_or_replace(cx, "invoice_approval_marks", ("name", "done_at"),
                              (_ask_mark_name(order_id), _now()), conflict_cols=("name",))
    cx.commit()
    print(f"[rae-approval] ask-again order #{int(order_id)} by {by!s}: approval "
          f"cleared (was via={order.get('rae_approved_via')!s} "
          f"by={order.get('rae_approved_by')!s})", flush=True)
    return True


def notice_sent_this_spell(cx, order):
    """True when a waiting notice row exists for the order's current spell, whoever
    wrote it (this request, the sweep, or another route)."""
    init_notice_table(cx)
    return cx.execute("SELECT 1 FROM rae_invoice_notices WHERE order_id=? AND spell=?",
                      (int(order["id"]), spell(order))).fetchone() is not None


def only_known_lines(before, after):
    """True when every product on `after` was already on `before`. A client may change
    quantities, points, plan and membership on the approved invoice; a product that
    was not on it is new content Rae has not seen. Membership lines are the client's
    own membership choice and are allowed."""
    known = {str((it or {}).get("slug") or "").strip().lower()
             for it in _items(before or {}) if isinstance(it, dict)}
    for it in _items(after or {}):
        if not isinstance(it, dict):
            return False
        slug = str(it.get("slug") or "").strip().lower()
        if slug.startswith("membership:"):
            continue
        if slug not in known:
            return False
    return True


def _membership_cents(order):
    """What the membership lines on the order charge, in cents."""
    n = 0
    for it in _items(order or {}):
        if not isinstance(it, dict):
            continue
        if not str(it.get("slug") or "").strip().lower().startswith("membership:"):
            continue
        lc = it.get("line_cents")
        if lc is None:
            n += _int(it.get("qty")) * _int(it.get("unit_cents"))
        else:
            n += _int(lc)
    return n


def total_rose(before, after):
    """True when the client's change raised what they will pay by more than their own
    membership choice explains.

    Glen, card #1407 (2026-12-22): a client's change keeps Rae's approval only when the
    total does not rise; a rising total is the figure she approves. Glen, card #1419
    (2026-12-22): a membership the client adds to their own invoice goes through and
    keeps her approval. So the membership lines are set aside, and what is left (the
    products, points, shipping and adjustments) must not rise. Adding a membership
    raises only the membership part, and the member prices it brings lower the rest.

    total_cents is already net of points, so applying points lowers it and removing
    them raises it. An unreadable total counts as risen, so a doubt sends the invoice
    back to her."""
    try:
        t_after = int((after or {}).get("total_cents"))
        t_before = int((before or {}).get("total_cents"))
    except (TypeError, ValueError):
        return True
    if t_after <= t_before:
        return False
    # The total rose. It keeps the approval only when the membership alone explains it:
    # the membership part rose, and nothing else the client controls did.
    if any(not isinstance(it, dict) for it in _items(after or {})):
        return True                     # an unreadable line: a doubt goes to Rae
    if not _membership_lines_readable(after):
        return True                     # a membership line whose figures disagree
    if _membership_slugs(before) or not _membership_slugs(after):
        return True                     # no membership added: a price rise or a tier
                                        # change on one already there is not an add
    if _membership_cents(after) <= _membership_cents(before):
        return True
    if _int((after or {}).get("points_redeemed_cents")) < _int(
            (before or {}).get("points_redeemed_cents")):
        return True                     # points taken off
    for k in ("shipping_cents", "adjustment_cents"):
        if _int((after or {}).get(k)) > _int((before or {}).get(k)):
            return True
    if any(q > _product_qty(before).get(slug, 0) for slug, q in _product_qty(after).items()):
        return True                     # more of a product, or a new one
    rest_after = t_after - _membership_cents(after)
    rest_before = t_before - _membership_cents(before)
    return rest_after > rest_before


def _membership_lines_readable(order):
    """True when every membership line has a whole quantity and unit price, and its
    line total (when given) is their product."""
    for it in _items(order or {}):
        if not isinstance(it, dict):
            return False
        if not str(it.get("slug") or "").strip().lower().startswith("membership:"):
            continue
        try:
            q, u = int(it.get("qty")), int(it.get("unit_cents"))
        except (TypeError, ValueError):
            return False
        if q < 0 or u < 0:
            return False
        lc = it.get("line_cents")
        if lc is not None:
            try:
                if int(lc) != q * u:
                    return False
            except (TypeError, ValueError):
                return False
    return True


def _membership_slugs(order):
    """The membership slugs on the order (one per tier)."""
    return {str(it.get("slug") or "").strip().lower() for it in _items(order or {})
            if isinstance(it, dict)
            and str(it.get("slug") or "").strip().lower().startswith("membership:")}


def _product_qty(order):
    """Quantity per product slug and format (bottle or refill), membership lines left
    out. A format change counts as more of the new format."""
    out = {}
    for it in _items(order or {}):
        if not isinstance(it, dict):
            continue
        slug = str(it.get("slug") or "").strip().lower()
        if slug.startswith("membership:"):
            continue
        key = (slug, str(it.get("format") or "bottle").strip().lower())
        out[key] = out.get(key, 0) + _int(it.get("qty"))
    return out


def carry(cx, order_id, *, prior_fp, expected_fp, via, before):
    """Carry an approval across a change the client made on their own invoice page.
    Carries only when Rae's approval still names the pre-edit content (prior_fp), the
    invoice now holds exactly what the client's update produced (expected_fp), and
    (`before`, the pre-edit order, is required) the client added no product that was not on
    the invoice Rae approved and the total did not rise beyond the client's own
    membership choice (cards #1407, #1419). Anything else, such as a staff edit in between or a new
    product, is not carried. Returns True when the approval moved to the new content.
    Keeps who approved it."""
    from dashboard import orders as _orders
    if not prior_fp or not expected_fp:
        return False
    order = _orders.get_order(cx, int(order_id))
    if not order or fingerprint(order) != expected_fp:
        return False
    if not before:
        return False                    # no pre-edit snapshot: nothing to judge by
    # Judged twice: against the step before, and against what Rae approved. An order
    # approved before the baseline existed takes the pre-edit content as its baseline.
    base = base_of(before)
    if base is None:
        if before.get(BASE_COL):
            return False                # a stored baseline that cannot be read
        base = json.loads(snapshot(before))
    for ref in (before, base):
        if not only_known_lines(ref, order) or total_rose(ref, order):
            return False
    seen_at = before.get("rae_approved_at")
    if not seen_at:
        return False
    # Conditional on the approval the edit started from: if Rae approved again in
    # between (same content, new time and baseline), her new approval is left alone.
    cur = cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, "
                     f"rae_approved_via=?, {BASE_COL}=? WHERE id=? AND rae_approved_fp=? "
                     "AND rae_approved_at=?",
                     (expected_fp, _now(), str(via or ""), json.dumps(
                         base, sort_keys=True, separators=(",", ":"), default=str),
                      int(order_id), prior_fp, str(seen_at)))
    n = cur.rowcount
    cx.commit()
    return n == 1


def _init_marks(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS invoice_approval_marks ("
               "name TEXT PRIMARY KEY, done_at TEXT)")
    cx.commit()


# orders._SENDABLE_INVOICE: the stages an invoice can still be sent from. An unpaid
# 'new' order has entered the kanban but its invoice may never have gone out.
_DRAFT_STATUSES = ("proposed", "confirmed", "new")


def already_out(order):
    """True when an invoice had already gone out before the rule: it was emailed,
    published to the portal, paid, or moved past the sendable stages (packed,
    shipped, delivered, done; cancelled too, as nothing of it waits). An unsent,
    unpaid proposed, confirmed or new order is not out yet."""
    o = order or {}
    if o.get("invoice_sent_at") or _int(o.get("portal_published")) == 1 or is_paid(o):
        return True
    return (o.get("status") or "proposed") not in _DRAFT_STATUSES


def grandfather(cx):
    """Once only: every order raised before the cutoff that had already gone out
    (already_out) is stamped approved ('before-rule'). Unsent drafts wait for Rae. A marker row stops a later restart from approving new invoices.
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
            if not already_out(o):
                continue        # an unsent draft: it waits for Rae
            cx.execute("UPDATE orders SET rae_approved_fp=?, rae_approved_at=?, "
                       "rae_approved_via='before-rule' WHERE id=? AND rae_approved_fp IS NULL",
                       (fingerprint(o), at, o["id"]))
            n += 1
    dbwrite.insert_or_ignore(cx, "invoice_approval_marks", ("name", "done_at"),
                             (_MARK, _now()), conflict_cols=("name",))
    cx.commit()
    return n


# ── the email to Rae ────────────────────────────────────────────────────────
#
# One email per order per waiting spell. A spell starts when an approved invoice
# (or one never approved) stops being approved, and ends when Rae approves it. The
# spell is named by the approval it lost: rae_approved_at, or "never". Saving the
# invoice again inside a spell sends nothing more.

DIGEST_AT = 4      # this many or more waiting at once: one email that lists them all


def spell(order):
    return str((order or {}).get("rae_approved_at") or "never")


def init_notice_table(cx):
    cx.execute("CREATE TABLE IF NOT EXISTS rae_invoice_notices ("
               "order_id INTEGER NOT NULL, spell TEXT NOT NULL, fingerprint TEXT, "
               "sent_at TEXT, PRIMARY KEY (order_id, spell))")
    cx.commit()


def notice_due(cx, order):
    """True when Rae should hear about this invoice: it waits for her, is not
    cancelled or replaced, and she has not been told during this waiting spell.
    Paid orders count: an invoice paid by phone still waits for her approval."""
    if not order or not needs_approval(order) or is_approved(order):
        return False
    if (order.get("status") or "") == "cancelled" or order.get("superseded_by_order_id"):
        return False
    row = cx.execute("SELECT 1 FROM rae_invoice_notices WHERE order_id=? AND spell=?",
                     (int(order["id"]), spell(order))).fetchone()
    return row is None


def _who_and_total(order):
    name = str(order.get("name") or order.get("email") or f"Order #{order.get('id')}").strip()
    return name, f"${_int(order.get('total_cents')) / 100:,.2f}"


def notice_text(order, link):
    """(subject, plain, html): the client's name, the total in dollars, one link."""
    import html as _html
    name, total = _who_and_total(order)
    subject = f"Invoice waiting for you: {name}"
    plain = f"Client: {name}\nTotal: {total}\nApprove it here: {link}\n"
    html = (f"<p>Client: {_html.escape(name)}<br>Total: {total}<br>"
            f"<a href=\"{_html.escape(link, quote=True)}\">Approve it here</a></p>")
    return subject, plain, html


def digest_text(orders, link_for):
    """(subject, plain, html) for several waiting invoices: one line each."""
    import html as _html
    rows = [(_who_and_total(o), link_for(o["id"])) for o in orders]
    subject = f"{len(rows)} invoices waiting for you"
    plain = "\n".join(f"{n}, {t}: {l}" for (n, t), l in rows) + "\n"
    html = "".join(f"<p>{_html.escape(n)}, {t}: <a href=\"{_html.escape(l, quote=True)}\">"
                   f"Approve it here</a></p>" for (n, t), l in rows)
    return subject, plain, html


def send_notices(cx, order_ids, *, send, link_for):
    """Email Rae about each listed invoice that waits for her and has had no email in
    this waiting spell. Best-effort: never raises. `send(subject, plain, html)`
    delivers; `link_for(order_id)` builds the console link. Returns the ids told."""
    from dashboard import orders as _orders
    try:
        init_notice_table(cx)
    except Exception as e:  # noqa: BLE001
        print(f"[rae-approval] notice table: {e!r}", flush=True)
        _safe_rollback(cx)
        return []
    claimed = []
    for oid in dict.fromkeys(int(i) for i in (order_ids or []) if i):
        try:
            order = _orders.get_order(cx, oid)
            if not notice_due(cx, order):
                continue
            ok = _claim_notice(cx, oid, spell(order), fingerprint(order))
            cx.commit()
            if ok:              # only the worker whose insert landed sends
                claimed.append(order)
        except Exception as e:  # noqa: BLE001
            print(f"[rae-approval] notice for #{oid} skipped: {e!r}", flush=True)
            _safe_rollback(cx)
    if not claimed:
        return []
    try:
        if len(claimed) >= DIGEST_AT:
            send(*digest_text(claimed, link_for))
        else:
            for o in list(claimed):
                try:
                    send(*notice_text(o, link_for(o["id"])))
                except Exception as e:  # noqa: BLE001
                    print(f"[rae-approval] email for #{o['id']} failed: {e!r}", flush=True)
                    _forget(cx, [o])
                    claimed.remove(o)
    except Exception as e:  # noqa: BLE001
        # Not sent: forget the claims so the next sweep tries again.
        print(f"[rae-approval] digest email failed: {e!r}", flush=True)
        _forget(cx, claimed)
        return []
    return [o["id"] for o in claimed]


def waiting_order_ids(cx):
    """Every invoice of the required sources that waits for Rae now, paid or not."""
    from dashboard import orders as _orders
    marks = ",".join("?" for _ in REQUIRED_SOURCES)
    rows = cx.execute(
        f"SELECT * FROM orders WHERE source IN ({marks}) "
        "AND COALESCE(status,'')<>'cancelled' AND superseded_by_order_id IS NULL "
        "ORDER BY id", REQUIRED_SOURCES).fetchall()
    out = []
    for r in rows:
        o = _orders._row_to_dict(r)
        if not is_approved(o):
            out.append(o["id"])
    return out


def sweep(cx, *, send, link_for):
    """Email Rae about any waiting invoice she has not heard about in its current
    waiting spell, whatever path changed it. Best-effort: never raises."""
    try:
        ids = waiting_order_ids(cx)
    except Exception as e:  # noqa: BLE001
        print(f"[rae-approval] sweep skipped: {e!r}", flush=True)
        _safe_rollback(cx)
        return []
    return send_notices(cx, ids, send=send, link_for=link_for)


def _forget(cx, orders):
    try:
        for o in orders:
            cx.execute("DELETE FROM rae_invoice_notices WHERE order_id=? AND spell=?",
                       (int(o["id"]), spell(o)))
        cx.commit()
    except Exception:  # noqa: BLE001
        _safe_rollback(cx)


def _claim_notice(cx, oid, spell_key, fp):
    """Insert the notice row; True only when THIS call inserted it. Two workers
    racing on the same order and spell: exactly one gets True."""
    if db.backend_of(cx) == "postgres":
        sql = ("INSERT INTO rae_invoice_notices (order_id, spell, fingerprint, sent_at) "
               "VALUES (?,?,?,?) ON CONFLICT (order_id, spell) DO NOTHING")
    else:
        sql = ("INSERT OR IGNORE INTO rae_invoice_notices (order_id, spell, fingerprint, "
               "sent_at) VALUES (?,?,?,?)")
    return cx.execute(sql, (int(oid), spell_key, fp, _now())).rowcount == 1


def _safe_rollback(cx):
    try:
        cx.rollback()
    except Exception:
        pass
