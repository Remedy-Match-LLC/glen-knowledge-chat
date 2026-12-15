"""Mark store (GrooveKart) orders paid from Authorize.net.

WHY. The GrooveKart order webhook carries no payment field, so every store order lands
unpaid and someone had to mark it paid by hand. Four paid orders sat unpaid that way
(plan: platform/plans/2026-12-14-store-orders-paid-from-card-processor.md). The store's
cart number is the card processor's invoice number, so the charge can be found.

WHAT IT DOES, every 15 minutes, behind STORE_PAID_CAPTURE_ENABLED (off unless set):
  * For each unpaid, not-cancelled store order with a cart number: find Authorize.net
    transactions whose invoiceNumber is that cart. Exactly one charge that reads
    capturedPendingSettlement or settledSuccessfully, for the order's exact total, is
    recorded through order_payments.add_payment with external_ref "authnet:<transId>".
  * A charge recorded while still capturedPendingSettlement is rechecked each run until
    it settles. If it is voided or declined instead, its payment row is voided, the order
    goes back to unpaid, and a card is posted for Glen.
  * Anything else (a different amount, two charges, a refund, a card holder whose last
    name is not on the order, two orders on one cart, a transaction voided before, an
    order that changed or already has a payment) is left alone and listed. It never
    guesses.
  * A newly paid order that already shows a tracking number or label gets a card (or,
    if the card cannot be posted, a note on the order), so a mailed order does not
    join the pack list silently.
  * A failed read is listed and skips only what it concerns. Three failed passes in a
    row post one card a day.

Glen's rule (15 Dec 2026, card #1196): no text here says an order is unshipped or should
be shipped. Where shipping matters it looks for a tracking number first and says either
what it found, or "no tracking number found" and where it looked.
"""
import json
import os
import re
import socket
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from dashboard import db, order_payments, orders

FLAG = "STORE_PAID_CAPTURE_ENABLED"
LOOKBACK_FLAG = "STORE_PAID_CAPTURE_LOOKBACK_DAYS"
JOB = "store_paid_capture"
METHOD = "Authorize.net"          # the console's payment-method name for this rail
SOURCE = "authnet"
REF_PREFIX = "authnet:"
ACTOR = "store-paid-capture"

CAPTURED = "capturedPendingSettlement"
SETTLED = "settledSuccessfully"
PAID_STATUSES = (CAPTURED, SETTLED)
# A recorded charge in any of these states did not bring the money in (or lost it):
# reversed like a void, with a card. Glen's review, round 3, 15 Dec 2026.
REVERSED_STATUSES = ("voided", "declined", "expired", "generalError", "settlementError",
                     "failedReview", "communicationError", "returnedItem", "chargeback")
# Still on its way to settlement: keep watching, no card.
PENDING_STATUSES = ("pendingFinalSettlement", "pendingSettlement", "updatingSettlement",
                    "underReview", "FDSPendingReview", "FDSAuthorizedPendingReview",
                    "approvedReview", "authorizedPendingCapture")
DATE_WINDOW_DAYS = 7              # the charge must fall within a week of the order
# A settled charge can still come back as a chargeback or a returned item. Its watch
# stays open this long after the charge and is read at most once a day.
SETTLED_RECHECK_DAYS = 120
STUCK_READS = 3                   # failed reads in a row that keep every pass counted failed
REFUND_STATUSES = ("refundSettledSuccessfully", "refundPendingSettlement")

PAGE = 1000
MAX_PAGES = 20
LEASE_MINUTES = 30              # renewed, and ownership re-checked, before each write
_BATCH_CACHE = {}                 # settled batchId -> transactions; a settled batch never changes
_BATCH_CACHE_MAX = 200


def enabled(environ=None):
    """Off unless the flag is set to a true word. Absent means off."""
    env = os.environ if environ is None else environ
    return str(env.get(FLAG, "")).strip().lower() in ("1", "true", "yes", "on")


def lookback_days(environ=None):
    env = os.environ if environ is None else environ
    try:
        n = int(str(env.get(LOOKBACK_FLAG, "") or "30").strip())
    except ValueError:
        n = 30
    return max(1, min(31, n))     # Authorize.net allows at most 31 days per batch query


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat()


def cents(amount):
    """Authorize.net amounts are decimal dollars. Exact, never through a float sum."""
    try:
        return int((Decimal(str(amount)) * 100).quantize(Decimal("1")))
    except (InvalidOperation, TypeError, ValueError):
        return None


def ensure_tables(cx):
    cx.execute("""
        CREATE TABLE IF NOT EXISTS authnet_capture_watch (
            trans_id     TEXT PRIMARY KEY,
            order_id     INTEGER NOT NULL,
            payment_id   INTEGER,
            amount_cents INTEGER NOT NULL,
            status       TEXT NOT NULL,
            created_at   TEXT NOT NULL,
            checked_at   TEXT,
            settled_at   TEXT,
            reversed_at  TEXT
        )
    """)
    # ship_check_pending: 1 from the payment's own commit until the shipping warning is
    # posted or noted (or nothing was found). reversal_done: "voiding" while a reversal
    # runs, then what it did ("voided,unpaid", "voided" or "none"), so an interrupted
    # one is finished and a retried card says the same thing. read_failures and
    # next_try_at: back-off for a watch whose details read keeps failing.
    pg = db.backend_of(cx) == "postgres"
    for col in ("ship_check_pending INTEGER NOT NULL DEFAULT 0", "reversal_done TEXT",
                "read_failures INTEGER NOT NULL DEFAULT 0", "next_try_at TEXT"):
        if not db.column_exists(cx, "authnet_capture_watch", col.split()[0]):
            # Postgres: IF NOT EXISTS, so two workers adding it at once cannot collide.
            cx.execute("ALTER TABLE authnet_capture_watch ADD COLUMN "
                       + ("IF NOT EXISTS " if pg else "") + col)
    cx.execute("""
        CREATE TABLE IF NOT EXISTS job_health (
            job                  TEXT PRIMARY KEY,
            consecutive_failures INTEGER NOT NULL DEFAULT 0,
            last_error           TEXT,
            updated_at           TEXT
        )
    """)
    cx.execute("""
        CREATE TABLE IF NOT EXISTS job_leases (
            job        TEXT PRIMARY KEY,
            holder     TEXT,
            held_until TEXT NOT NULL
        )
    """)
    cx.commit()


# ── one runner at a time: both gunicorn workers start the scheduler ──────────────

class LeaseLost(Exception):
    """Another worker took the run. Stop before the next write."""


def _claim_lease(cx, holder, now):
    cx.execute("INSERT INTO job_leases (job, holder, held_until) VALUES (?,?,?) "
               "ON CONFLICT(job) DO NOTHING", (JOB, "", "1970-01-01T00:00:00+00:00"))
    cur = cx.execute("UPDATE job_leases SET holder=?, held_until=? "
                     "WHERE job=? AND held_until<?",
                     (holder, _iso(now + timedelta(minutes=LEASE_MINUTES)), JOB, _iso(now)))
    cx.commit()
    return cur.rowcount == 1


def _hold(cx, holder):
    """Renew the lease, and prove it is still ours, right before a write."""
    cur = cx.execute("UPDATE job_leases SET held_until=? WHERE job=? AND holder=?",
                     (_iso(_now() + timedelta(minutes=LEASE_MINUTES)), JOB, holder))
    cx.commit()
    if cur.rowcount != 1:
        raise LeaseLost("lease lost to another worker; stopped before writing")


def _release_lease(cx, holder):
    try:
        cx.execute("UPDATE job_leases SET held_until=? WHERE job=? AND holder=?",
                   ("1970-01-01T00:00:00+00:00", JOB, holder))
        cx.commit()
    except Exception as e:  # noqa: BLE001
        print(f"[store-paid] lease release failed: {e!r}", flush=True)


# ── Authorize.net reads ─────────────────────────────────────────────────────────

def default_auth():
    """merchantAuthentication from the money module. Raises if either part is missing,
    so a missing credential is an error, never a quiet empty list."""
    from dashboard import money
    login, key = getattr(money, "AN_LOGIN", ""), getattr(money, "AN_KEY", "")
    if not login or not key:
        raise RuntimeError("Authorize.net credentials are not set")
    return {"name": login, "transactionKey": key}


def _check(data):
    from dashboard.money import _an_raise_on_error
    _an_raise_on_error(data)
    return data or {}


def _paged(an_post, request_name, fields, auth):
    """(transactions, complete). Incomplete when the page cap is reached on a full page:
    there may be more, so the caller must not treat the list as the whole answer."""
    out, page = [], 1
    while True:
        req = {"merchantAuthentication": auth}
        req.update(fields)
        req["sorting"] = {"orderBy": "submitTimeUTC", "orderDescending": True}
        req["paging"] = {"limit": PAGE, "offset": page}
        txns = _check(an_post({request_name: req})).get("transactions") or []
        out.extend(txns)
        if len(txns) < PAGE:
            return out, True
        if page >= MAX_PAGES:
            return out, False
        page += 1


def settled_window(days, now):
    """At most `days` calendar days, today included: never past Authorize.net's 31."""
    start = now - timedelta(days=max(1, days) - 1)
    return start.strftime("%Y-%m-%dT00:00:00Z"), now.strftime("%Y-%m-%dT23:59:59Z")


def fetch_transactions(an_post, auth, *, days, now):
    """(transactions, complete). Unsettled transactions plus those in settled batches
    of the window. One entry per transId; a settled copy wins over an unsettled one."""
    by_id, complete = {}, True
    rows, ok = _paged(an_post, "getUnsettledTransactionListRequest", {}, auth)
    complete = complete and ok
    for t in rows:
        if t.get("transId"):
            by_id[str(t["transId"])] = t
    first, last = settled_window(days, now)
    batches = _check(an_post({"getSettledBatchListRequest": {
        "merchantAuthentication": auth,
        "firstSettlementDate": first,
        "lastSettlementDate": last,
    }})).get("batchList") or []
    for b in batches:
        bid = str(b.get("batchId") or "")
        if not bid:
            continue
        txns = _BATCH_CACHE.get(bid)
        if txns is None:
            txns, ok = _paged(an_post, "getTransactionListRequest", {"batchId": bid}, auth)
            complete = complete and ok
            if ok and b.get("settlementState") == SETTLED:
                if len(_BATCH_CACHE) >= _BATCH_CACHE_MAX:
                    _BATCH_CACHE.pop(next(iter(_BATCH_CACHE)))
                _BATCH_CACHE[bid] = txns
        for t in txns:
            if t.get("transId"):
                by_id[str(t["transId"])] = t
    return list(by_id.values()), complete


def _by_invoice(txns):
    idx = {}
    for t in txns:
        inv = str(t.get("invoiceNumber") or "").strip()
        if inv:
            idx.setdefault(inv, []).append(t)
    return idx


# ── shipping check (Glen's rule, card #1196) ─────────────────────────────────────

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
# USPS (22 or 26 digits starting 9) and UPS (1Z + 16). A word like "shipped" is not proof.
# Spaces or dashes inside the number are allowed and stripped ("9400 1118 ...").
TRACKING_RE = re.compile(r"\b(9(?:[ \-]?\d){21}(?:(?:[ \-]?\d){4})?|"
                         r"1Z(?:[ \-]?[0-9A-Z]){16})\b")


def _ms(iso):
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


def _has_table(cx, table):
    return db.column_exists(cx, table, "id")


def shipping_check(cx, order, sent_mail_search=None):
    """Look for a tracking number before any text speaks about shipping.

    Returns {"found": [...], "looked": [...], "text": str}. The text names what was
    found, or says "no tracking number found" and lists where it looked. It never says
    an order is unshipped or asks for it to be shipped."""
    found, looked, gaps = [], [], []
    oid = order.get("id")
    looked.append("the order's tracking number and label fields")
    if (order.get("tracking_number") or "").strip():
        found.append(f"tracking number {order['tracking_number'].strip()} on the order")
    if (order.get("label_url") or "").strip():
        found.append("a shipping label on the order")

    looked.append("the app's shipment records")
    try:
        if _has_table(cx, "shipments"):
            if order.get("shipment_id"):
                r = cx.execute("SELECT tracking_number FROM shipments WHERE id=?",
                               (order["shipment_id"],)).fetchone()
                if r and r[0]:
                    found.append(f"tracking number {r[0]} in shipment #{order['shipment_id']}")
            for r in cx.execute("SELECT id, tracking_number, linked_order_ids FROM shipments "
                                "WHERE linked_order_ids LIKE ?", (f"%{oid}%",)).fetchall():
                try:
                    ids = [int(v) for v in json.loads(r[2] or "[]")]
                except (TypeError, ValueError):
                    ids = []
                if oid in ids and r[1] and r[0] != order.get("shipment_id"):
                    found.append(f"tracking number {r[1]} in shipment #{r[0]}")
        if order.get("group_shipment_id") and _has_table(cx, "combined_shipments"):
            r = cx.execute("SELECT tracking_number, label_url FROM combined_shipments "
                           "WHERE id=?", (order["group_shipment_id"],)).fetchone()
            if r and (r[0] or r[1]):
                found.append(f"combined shipment #{order['group_shipment_id']}"
                             + (f" with tracking number {r[0]}" if r[0] else " with a label"))
        if _has_table(cx, "order_fulfillments"):
            r = cx.execute("SELECT COUNT(*) FROM order_fulfillments WHERE order_id=?",
                           (oid,)).fetchone()
            if r and int(r[0] or 0) > 0:
                found.append(f"{int(r[0])} fulfillment record(s) on the order")
    except Exception as e:  # noqa: BLE001
        gaps.append(f"the shipment records could not be read ({type(e).__name__})")
        try:
            cx.rollback()
        except Exception:  # noqa: BLE001
            pass

    email = (order.get("email") or "").strip()
    if sent_mail_search is None:
        gaps.append("Sent mail was not checked: no mail search is wired to this job")
    elif not _EMAIL_RE.match(email):
        gaps.append("Sent mail was not checked: the order has no usable email address")
    else:
        try:
            cx.commit()           # no transaction stays open across the mail search
        except Exception:  # noqa: BLE001
            pass
        try:
            res = sent_mail_search(email, order.get("created_at") or "") or {}
            mailbox = res.get("mailbox") or "the console inbox"
            looked.append(f"Sent mail to {email} in the {mailbox} mailbox")
            after = _ms(order.get("created_at"))
            for m in res.get("messages") or []:
                if after is None or int(m.get("date_ms") or 0) <= after:
                    continue
                hit = TRACKING_RE.search(f"{m.get('subject') or ''} {m.get('text') or ''}")
                if hit:
                    when = datetime.fromtimestamp(int(m["date_ms"]) / 1000, timezone.utc)
                    number = re.sub(r"[ \-]", "", hit.group(1))
                    found.append(f"tracking number {number} in Sent mail to {email} "
                                 f"on {when:%d %b %Y} ({mailbox})")
                    if len(found) >= 5:
                        break
        except Exception as e:  # noqa: BLE001
            looked.append(f"Sent mail to {email}")
            gaps.append(f"Sent mail could not be searched ({type(e).__name__})")

    if found:
        text = "Shipping record found: " + "; ".join(found) + "."
    else:
        text = "No tracking number found. Looked in: " + "; ".join(looked) + "."
    if gaps:
        text += " " + ". ".join(gaps) + "."
    return {"found": found, "looked": looked, "text": text}


# ── the run ─────────────────────────────────────────────────────────────────────

def _candidates(cx, since_iso):
    rows = cx.execute(
        "SELECT * FROM orders WHERE source='groovekart' "
        "AND COALESCE(pay_status,'unpaid')='unpaid' AND COALESCE(status,'')<>'cancelled' "
        "AND superseded_by_order_id IS NULL "
        "AND store_cart_id IS NOT NULL AND store_cart_id<>'' AND created_at>=? "
        "ORDER BY id", (since_iso,)).fetchall()
    return [orders._row_to_dict(r) for r in rows]


def _active_payments(cx, order_id):
    return cx.execute("SELECT id, external_ref FROM order_payments WHERE order_id=? "
                      "AND kind='payment' AND status='active'", (order_id,)).fetchall()


def _summary(t):
    return {"trans_id": str(t.get("transId")), "status": t.get("transactionStatus"),
            "amount_cents": cents(t.get("settleAmount"))}


def _words(text):
    return " " + " ".join(re.sub(r"[^a-z]+", " ", str(text or "").casefold()).split()) + " "


def _payer_matches(order, t):
    """The card holder's last name appears, whole, in the order's name. Case ignored."""
    last = _words(t.get("lastName")).strip()
    return bool(last) and f" {last} " in _words(order.get("name"))


def _zip5(value):
    """The five digits of a real US ZIP, else "". A placeholder or a foreign code must
    not match another one."""
    m = re.fullmatch(r"(\d{5})(?:-?\d{4})?", str(value or "").strip())
    return m.group(1) if m and m.group(1) != "00000" else ""


def _order_zips(order):
    """ZIPs the order is known by: its ship-to, and the shop's delivery and billing."""
    addr = order.get("address") if isinstance(order.get("address"), dict) else {}
    zips = [addr.get("zip") or addr.get("postal_code") or addr.get("postcode")
            or addr.get("postalCode")]
    try:
        blocks = json.loads(order.get("store_addresses_json") or "{}")
    except (TypeError, ValueError):
        blocks = {}
    if isinstance(blocks, dict):
        zips += [b.get("postcode") for b in blocks.values() if isinstance(b, dict)]
    return {z for z in map(_zip5, zips) if z}


def _payer_details_match(order, details):
    """Glen, 15 Dec 2026: "a spouse's card should count as a match". When the name
    differs, the charge's billing ZIP or customer email must match the order."""
    if _zip5((details.get("billTo") or {}).get("zip")) in _order_zips(order):
        return True
    want_mail = str(order.get("email") or "").strip().casefold()
    got_mail = str((details.get("customer") or {}).get("email") or "").strip().casefold()
    return bool(want_mail) and want_mail == got_mail


def _only_paid_charge(order, idx):
    """The one captured or settled charge on the order's cart, else None."""
    txns = idx.get(str(order.get("store_cart_id") or "").strip()) or []
    paid = [t for t in txns if t.get("transactionStatus") in PAID_STATUSES]
    return paid[0] if len(paid) == 1 else None


def _within_window(order, t):
    a, b = _ms(order.get("created_at")), _ms(t.get("submitTimeUTC"))
    return a is not None and b is not None and abs(a - b) <= DATE_WINDOW_DAYS * 86400000


def _other_orders_on_cart(cx, order):
    rows = cx.execute("SELECT id FROM orders WHERE store_cart_id=? AND id<>? "
                      "AND COALESCE(status,'')<>'cancelled' ORDER BY id",
                      (str(order["store_cart_id"]).strip(), order["id"])).fetchall()
    return [int(r[0]) for r in rows]


def _never_again(cx, tid):
    """A transaction already reversed, or whose payment row was voided by anyone, is
    never recorded again."""
    w = cx.execute("SELECT status, reversed_at FROM authnet_capture_watch WHERE trans_id=?",
                   (tid,)).fetchone()
    if w and (w[1] or w[0] in REVERSED_STATUSES):
        return f"transaction {tid} was reversed before"
    v = cx.execute("SELECT order_id FROM order_payments WHERE external_ref=? "
                   "AND status='void' LIMIT 1", (REF_PREFIX + tid,)).fetchone()
    if v:
        return f"a payment from transaction {tid} was voided before, on order #{v[0]}"
    return None


def _changed(cx, snap, tid):
    """What changed on the order since the pass read it. Locks the row first: a row lock
    on Postgres, the write lock on SQLite, held until add_payment commits."""
    cx.execute("UPDATE orders SET updated_at=updated_at WHERE id=?", (snap["id"],))
    cur = orders.get_order(cx, snap["id"]) or {}
    diffs = []
    if int(cur.get("total_cents") or 0) != int(snap.get("total_cents") or 0):
        diffs.append("total")
    if str(cur.get("store_cart_id") or "") != str(snap.get("store_cart_id") or ""):
        diffs.append("cart number")
    if cur.get("status") == "cancelled":
        diffs.append("cancelled")
    if cur.get("superseded_by_order_id"):
        diffs.append("superseded")
    if (cur.get("pay_status") or "unpaid") != "unpaid":
        diffs.append("payment status")
    if [r for r in _active_payments(cx, snap["id"]) if (r[1] or "") != REF_PREFIX + tid]:
        diffs.append("another payment")
    return diffs


def _note_on_order(cx, oid, text):
    o = orders.get_order(cx, oid) or {}
    stamp = _now().strftime("%Y-%m-%d")
    notes = ((o.get("notes") or "").rstrip() + "\n" if o.get("notes") else "")
    cx.execute("UPDATE orders SET notes=?, updated_at=? WHERE id=?",
               (f"{notes}[store paid check {stamp}] {text}", _iso(_now()), oid))
    cx.commit()


def _post(card, title, body, key):
    if card is None:
        # TODO: no card path passed in. The Bridge list is written by
        # /Users/remedymatch/AI-Training/00 System/scripts/post-card.py on Glen's Mac.
        print(f"[store-paid] CARD NOT POSTED: {title}. {body}", flush=True)
        return False
    try:
        return bool(card(title, body, key))
    except Exception as e:  # noqa: BLE001
        print(f"[store-paid] card post failed ({key}): {e!r}", flush=True)
        return False


def _status_sentence(order):
    st = order.get("status") or "blank"
    if st in ("new", "packed"):
        return (f"Its status is {st}, so it now shows on the pack list. "
                "Check the shipping record below before packing it. ")
    return f"Its status is {st}. "


def _record(cx, order, t, now, result, card, sent_mail_search, holder):
    tid = str(t["transId"])
    st = t.get("transactionStatus")
    amt = cents(t.get("settleAmount"))
    _hold(cx, holder)
    diffs = _changed(cx, order, tid)
    if diffs:
        cx.commit()
        result["left_alone"].append({
            "order_id": order["id"], "cart": order["store_cart_id"], "trans_id": tid,
            "reason": "the order changed since this pass read it: " + ", ".join(diffs)})
        return
    claimed = cx.execute(
        "INSERT INTO authnet_capture_watch (trans_id, order_id, amount_cents, status, "
        "created_at, checked_at, settled_at, ship_check_pending) VALUES (?,?,?,?,?,?,?,1) "
        "ON CONFLICT(trans_id) DO NOTHING",
        (tid, order["id"], amt, st, _iso(now), _iso(now),
         _iso(now) if st == SETTLED else None)).rowcount
    if not claimed:
        w = cx.execute("SELECT order_id FROM authnet_capture_watch WHERE trans_id=?",
                       (tid,)).fetchone()
        if w and int(w[0]) != int(order["id"]):
            cx.commit()
            result["left_alone"].append({
                "order_id": order["id"], "cart": order["store_cart_id"],
                "reason": f"transaction {tid} is already recorded against order #{w[0]}"})
            return
        cx.execute("UPDATE authnet_capture_watch SET ship_check_pending=1 WHERE trans_id=?",
                   (tid,))
    # add_payment commits: the payment and the pending marker land together.
    row = order_payments.add_payment(
        cx, order["id"], amt, METHOD, source=SOURCE, external_ref=REF_PREFIX + tid,
        note=f"Store cart {order['store_cart_id']}; Authorize.net {st}", actor=ACTOR)
    cx.execute("UPDATE authnet_capture_watch SET payment_id=? WHERE trans_id=?",
               (row["id"] if row else None, tid))
    cx.commit()
    entry = {"order_id": order["id"], "cart": order["store_cart_id"], "trans_id": tid,
             "status": st, "amount_cents": amt}
    result["recorded"].append(entry)
    _ship_warning(cx, order["id"], tid, amt, card, sent_mail_search, holder, entry)


def _ship_warning(cx, oid, tid, amt, card, sent_mail_search, holder, entry, caveat=""):
    """Glen's rule: an order that may already be in the mail must not join the pack list
    without a word. Card first; a note on the order if the card fails. The watch's
    pending marker is cleared only once that is done, or when nothing was found."""
    fresh = orders.get_order(cx, oid) or {"id": oid}
    ship = shipping_check(cx, fresh, sent_mail_search)
    entry["shipping_check"] = ship["text"]
    if ship["found"]:
        title = f"Store order #{oid} marked paid: a shipping record is on file"
        body = (f"Order #{oid}"
                f"{' (' + fresh['name'] + ')' if fresh.get('name') else ''} was marked paid "
                f"from Authorize.net transaction {tid} (${int(amt or 0) / 100:,.2f}). "
                + caveat + _status_sentence(fresh) + f"{ship['text']}")
        entry["card_posted"] = _post(card, title, body, f"store-paid-capture:shipped:{oid}")
        if not entry["card_posted"]:
            _note_on_order(cx, oid, caveat + ship["text"])     # raises if it cannot write
            entry["noted_on_order"] = True
    _hold(cx, holder)
    cx.execute("UPDATE authnet_capture_watch SET ship_check_pending=0 WHERE trans_id=?",
               (tid,))
    cx.commit()


def _payment_still_stands(cx, oid, tid):
    """An active payment from this charge on an order that is not cancelled."""
    o = orders.get_order(cx, oid) or {}
    if not o or (o.get("status") or "") == "cancelled":
        return False
    return cx.execute("SELECT 1 FROM order_payments WHERE order_id=? AND kind='payment' "
                      "AND external_ref=? AND status='active' LIMIT 1",
                      (oid, REF_PREFIX + tid)).fetchone() is not None


def _retry_ship_warnings(cx, now, result, card, sent_mail_search, holder):
    rows = cx.execute("SELECT trans_id, order_id, amount_cents, status, reversed_at, next_try_at, "
                      "read_failures FROM authnet_capture_watch WHERE ship_check_pending=1").fetchall()
    cx.commit()
    for r in rows:
        tid, oid, amt, st, rev, next_try, failures = tuple(r)
        try:
            stuck = int(failures or 0) >= STUCK_READS
            # Its status could not be read: wait, but only until the reads are stuck.
            if next_try and next_try > _iso(now) and not stuck:
                continue
            if rev or st in REVERSED_STATUSES or not _payment_still_stands(cx, int(oid), tid):
                _hold(cx, holder)
                cx.execute("UPDATE authnet_capture_watch SET ship_check_pending=0 "
                           "WHERE trans_id=?", (tid,))
                cx.commit()
                continue
            entry = {"order_id": oid, "trans_id": tid, "retry": True}
            caveat = "The charge's current status could not be read. " if stuck else ""
            _ship_warning(cx, int(oid), str(tid), amt, card, sent_mail_search, holder, entry,
                          caveat)
            result.setdefault("ship_warnings_retried", []).append(entry)
        except LeaseLost:
            raise
        except Exception as e:  # noqa: BLE001
            try:
                cx.rollback()
            except Exception:  # noqa: BLE001
                pass
            result["errors"].append(f"shipping warning for transaction {tid}: {e!r}")


def _match(cx, order, idx, now, result, card, sent_mail_search, holder, payer_details):
    cart = str(order["store_cart_id"]).strip()
    total = int(order.get("total_cents") or 0)
    txns = idx.get(cart) or []
    base = {"order_id": order["id"], "cart": cart, "order_total_cents": total,
            "transactions": [_summary(t) for t in txns]}
    others = _other_orders_on_cart(cx, order)
    if others:
        cx.commit()
        result["left_alone"].append(dict(base, reason=(
            "order " + ", ".join(f"#{i}" for i in others) + " shares this cart number")))
        return
    if not txns:
        cx.commit()
        result["no_transaction"].append(order["id"])
        return
    refunds = [t for t in txns if t.get("transactionStatus") in REFUND_STATUSES]
    paid = [t for t in txns if t.get("transactionStatus") in PAID_STATUSES]
    reason = None
    if refunds:
        reason = "a refund is recorded on this cart"
    elif not paid:
        reason = "no captured or settled charge on this cart"
    elif len(paid) > 1:
        reason = f"{len(paid)} charges on this cart"
    else:
        tid = str(paid[0].get("transId"))
        if cents(paid[0].get("settleAmount")) != total:
            reason = "the charge differs from the order total"
        elif total <= 0:
            reason = "the order total is zero"
        elif not _within_window(order, paid[0]):
            reason = (f"the charge is not within {DATE_WINDOW_DAYS} days of the order, "
                      "or its time is missing")
        elif not _payer_matches(order, paid[0]):
            d = payer_details.get(tid)
            if d is None:
                reason = ("the card holder's last name is not in the order's name, and the "
                          "charge's details could not be read")
            elif not _payer_details_match(order, d):
                reason = ("the card holder's last name is not in the order's name, and "
                          "neither the billing ZIP nor the customer email matches the order")
        if not reason:
            reason = _never_again(cx, tid)
        if not reason and [r for r in _active_payments(cx, order["id"])
                           if (r[1] or "") != REF_PREFIX + tid]:
            reason = "the order already has another payment recorded"
    cx.commit()
    if reason:
        result["left_alone"].append(dict(base, reason=reason))
        return
    _record(cx, order, paid[0], now, result, card, sent_mail_search, holder)


def _set_unpaid(cx, order_id):
    """After a reversal: the order reads unpaid, unless other payments still cover it or
    a person has since marked it paid another way (pay_method is no longer ours).
    True only when a row changed."""
    # The ledger alone: balance() would read the order's own paid_cents back as a
    # legacy payment once the voided row was the only one, and call it still paid.
    bal = order_payments.balance(cx, order_id)
    net = int(bal["ledger_paid_cents"] - bal["refunded_cents"])
    if net >= int(bal["invoice_cents"]):
        return False
    cur = cx.execute("UPDATE orders SET pay_status='unpaid', paid_cents=?, paid_at=NULL, "
                     "pay_method=NULL, updated_at=? WHERE id=? AND pay_status='paid' "
                     "AND COALESCE(pay_method,'') IN ('', ?)",
                     (max(0, net), _iso(_now()), order_id, METHOD))
    cx.commit()
    return cur.rowcount > 0


def _covering_methods(cx, oid):
    """Methods of the active ledger payments when they cover the order, else ""."""
    bal = order_payments.balance(cx, oid)
    if int(bal["ledger_paid_cents"] - bal["refunded_cents"]) < int(bal["invoice_cents"]):
        return ""
    rows = cx.execute("SELECT method FROM order_payments WHERE order_id=? "
                      "AND kind='payment' AND status='active' ORDER BY id", (oid,)).fetchall()
    return ", ".join(dict.fromkeys(r[0] or "method not recorded" for r in rows))


def _apply_reversal(cx, oid, tid, st, now, resume):
    """Void the active payment from this charge and, only if this reversal voided one,
    set the order unpaid. "voiding" is committed first, so a pass killed part-way is
    finished by the next: on resume a void row counts as ours only when it carries this
    job's own void reason, so a person's void is never taken for it. Returns what was
    done."""
    reason = f"Authorize.net transaction {tid} {st}"
    if not resume:
        cx.execute("UPDATE authnet_capture_watch SET status=?, checked_at=?, "
                   "reversal_done='voiding' WHERE trans_id=?", (st, _iso(now), tid))
        cx.commit()
    pay = cx.execute("SELECT id FROM order_payments WHERE order_id=? AND kind='payment' "
                     "AND external_ref=? AND status='active'",
                     (oid, REF_PREFIX + tid)).fetchone()
    cx.commit()                   # nothing of ours stays open while void() runs
    voided = False
    if pay:
        order_payments.void(cx, pay[0], reason, actor=ACTOR)
        voided = True
    elif resume:
        voided = cx.execute("SELECT 1 FROM order_payments WHERE order_id=? AND kind='payment' "
                            "AND external_ref=? AND status='void' AND void_reason=? LIMIT 1",
                            (oid, REF_PREFIX + tid, reason)).fetchone() is not None
    done = "none"
    if voided:
        unpaid = _set_unpaid(cx, oid)
        if resume and not unpaid:
            unpaid = (orders.get_order(cx, oid) or {}).get("pay_status") == "unpaid"
        done = "voided,unpaid" if unpaid else "voided"
    cx.execute("UPDATE authnet_capture_watch SET reversal_done=? WHERE trans_id=?",
               (done, tid))
    cx.commit()
    return done


def _reverse(cx, w, st, now, result, card, sent_mail_search, holder, first):
    """first=True, when the status has just changed: void the active payment from this
    charge and, only if one was voided, set the order unpaid. What was done is stored on
    the watch. A retry (first=False) only posts the card, worded from what was stored,
    so it cannot undo a payment entered by hand since. The watch is closed
    (reversed_at) only once the card is posted, so a failed post retries next pass."""
    tid, oid = str(w["trans_id"]), int(w["order_id"])
    _hold(cx, holder)
    if first or w.get("reversal_done") == "voiding":
        done = _apply_reversal(cx, oid, tid, st, now, resume=not first)
    else:
        r = cx.execute("SELECT reversal_done FROM authnet_capture_watch WHERE trans_id=?",
                       (tid,)).fetchone()
        done = (r[0] if r else None) or "none"
        cx.commit()
    voided, unpaid = "voided" in done, "unpaid" in done
    order = orders.get_order(cx, oid) or {"id": oid}
    ship = shipping_check(cx, order, sent_mail_search)
    amount = f"${int(w['amount_cents'] or 0) / 100:,.2f}"
    reads = order.get("pay_status") or "unpaid"
    cover = _covering_methods(cx, oid)
    if cover:
        now_reads = f"It still reads {reads}: other payments cover it ({cover}). "
    elif reads == "paid" and order.get("pay_method"):
        now_reads = f"It now reads paid by {order['pay_method']}. "
    else:
        now_reads = f"It now reads {reads}. "
    if unpaid:
        title = f"Store order #{oid}: card charge {st}, order set back to unpaid"
        did = (f"The payment recorded from it was voided and order #{oid} was set back to "
               "unpaid. ")
    elif voided:
        title = f"Store order #{oid}: card charge {st}, payment voided"
        did = (f"The payment recorded from it was voided. Order #{oid} was not changed. "
               + now_reads)
    else:
        title = f"Store order #{oid}: card charge {st}, order left as it is"
        did = (f"No active payment from it was found, so nothing was voided and order "
               f"#{oid} was left as it is. " + now_reads)
    body = (f"Authorize.net transaction {tid} ({amount}) for store order #{oid}"
            f"{' (' + order['name'] + ')' if order.get('name') else ''} now reads {st}. "
            + did
            + ("Nothing else made when it was paid was reversed: points, referral reward, "
               "membership grant, ebook grant, portal receipt and the stock count stand. "
               if voided else "")
            + ship["text"])
    posted = _post(card, title, body, f"store-paid-capture:reversed:{tid}")
    if posted:
        _hold(cx, holder)
        cx.execute("UPDATE authnet_capture_watch SET reversed_at=? WHERE trans_id=?",
                   (_iso(now), tid))
        cx.commit()
    result["reversed"].append({"order_id": oid, "trans_id": tid, "status": st,
                               "payment_voided": voided, "set_unpaid": unpaid,
                               "order_reads": reads, "card_posted": posted,
                               "card_title": title, "card_body": body})


_WATCH_COLS = ("trans_id", "order_id", "payment_id", "amount_cents", "status",
               "created_at", "checked_at", "settled_at", "reversed_at", "reversal_done",
               "read_failures", "next_try_at")


def _open_watches(cx, now):
    """Captured charges to recheck; settled ones younger than SETTLED_RECHECK_DAYS and
    not read in the last day; and reversals whose card is not yet posted."""
    marks = ",".join("?" for _ in REVERSED_STATUSES)
    rows = cx.execute(
        "SELECT trans_id, order_id, payment_id, amount_cents, status, "
        "created_at, checked_at, settled_at, reversed_at, reversal_done, "
        "read_failures, next_try_at "
        "FROM authnet_capture_watch WHERE reversed_at IS NULL AND ("
        f"status=? OR status IN ({marks}) OR "
        "(status=? AND created_at>=? AND (checked_at IS NULL OR checked_at<=?))"
        ") ORDER BY created_at",
        (CAPTURED,) + REVERSED_STATUSES
        + (SETTLED, _iso(now - timedelta(days=SETTLED_RECHECK_DAYS)),
           _iso(now - timedelta(days=1)))).fetchall()
    return [dict(zip(_WATCH_COLS, tuple(r))) for r in rows]


def _backoff(failures):
    """Seconds to wait after this many failed reads in a row: 1 hour, doubling, 1 day cap."""
    return min(86400, 3600 * 2 ** max(0, int(failures) - 1))


def _read_details(an_post, auth, watches, errors, failed, now):
    """transId -> transaction for each captured or settled watch whose back-off has run
    out. A failed read is listed, its watch skipped this pass, and its id put in
    `failed` so the write phase can set the next try."""
    out = {}
    for w in watches:
        if w["status"] not in (CAPTURED, SETTLED):
            continue
        if w.get("next_try_at") and w["next_try_at"] > _iso(now):
            continue
        try:
            out[w["trans_id"]] = (_check(an_post({"getTransactionDetailsRequest": {
                "merchantAuthentication": auth, "transId": w["trans_id"]}}))
                .get("transaction") or {})
        except Exception as e:  # noqa: BLE001
            errors.append(f"transaction {w['trans_id']}: {e}")
            failed.add(w["trans_id"])
    return out


def _note_read_results(cx, watches, details, failed, now, holder):
    """Back-off bookkeeping, written after the reads: reset on a good read, push the next
    try out on a failed one."""
    by_id = {w["trans_id"]: w for w in watches}
    for tid in details:
        if int(by_id[tid].get("read_failures") or 0) or by_id[tid].get("next_try_at"):
            _hold(cx, holder)
            cx.execute("UPDATE authnet_capture_watch SET read_failures=0, next_try_at=NULL "
                       "WHERE trans_id=?", (tid,))
            cx.commit()
    for tid in failed:
        n = int(by_id[tid].get("read_failures") or 0) + 1
        _hold(cx, holder)
        cx.execute("UPDATE authnet_capture_watch SET read_failures=?, next_try_at=? "
                   "WHERE trans_id=?",
                   (n, _iso(now + timedelta(seconds=_backoff(n))), tid))
        cx.commit()


def _recheck_one(cx, w, details, now, result, card, sent_mail_search, holder):
    if w["status"] in REVERSED_STATUSES:            # reversed before; card still owed
        _reverse(cx, w, w["status"], now, result, card, sent_mail_search, holder, False)
        return
    if w["trans_id"] not in details:                 # its read failed this pass
        return
    st = details[w["trans_id"]].get("transactionStatus") or ""
    if st in REVERSED_STATUSES:
        _reverse(cx, w, st, now, result, card, sent_mail_search, holder, True)
        return
    _hold(cx, holder)
    if st == SETTLED and w["status"] == SETTLED:
        cx.execute("UPDATE authnet_capture_watch SET checked_at=? WHERE trans_id=?",
                   (_iso(now), w["trans_id"]))
    elif st == SETTLED:
        cx.execute("UPDATE authnet_capture_watch SET status=?, checked_at=?, settled_at=? "
                   "WHERE trans_id=?", (st, _iso(now), _iso(now), w["trans_id"]))
        result["settled"].append({"order_id": w["order_id"], "trans_id": w["trans_id"]})
    elif st == CAPTURED or st in PENDING_STATUSES:
        cx.execute("UPDATE authnet_capture_watch SET checked_at=? WHERE trans_id=?",
                   (_iso(now), w["trans_id"]))
    else:
        cx.execute("UPDATE authnet_capture_watch SET checked_at=? WHERE trans_id=?",
                   (_iso(now), w["trans_id"]))
        cx.commit()
        reason = f"recorded charge now reads {st or 'nothing'}; left as it is"
        result["left_alone"].append({"order_id": w["order_id"], "trans_id": w["trans_id"],
                                     "reason": reason})
        _post(card, f"Store order #{w['order_id']}: card charge reads {st or 'nothing'}",
              f"Authorize.net transaction {w['trans_id']} on store order #{w['order_id']} "
              f"reads {st or 'nothing'}, a status this check does not know. The order and "
              "its payment were left as they are. It is rechecked every 15 minutes.",
              f"store-paid-capture:unknown:{w['trans_id']}")
    cx.commit()


def _recheck(cx, watches, details, now, result, card, sent_mail_search, holder):
    """One watch at a time: a failure is listed and the next watch still runs."""
    for w in watches:
        try:
            _recheck_one(cx, w, details, now, result, card, sent_mail_search, holder)
        except LeaseLost:
            raise
        except Exception as e:  # noqa: BLE001
            try:
                cx.rollback()
            except Exception:  # noqa: BLE001
                pass
            result["errors"].append(f"transaction {w['trans_id']}: {e!r}")


def _read_payer_details(an_post, auth, cands, idx, errors):
    """Details for each lone charge whose card holder's last name is not on its order.
    Read here, with the other reads, before any write. None marks a failed read."""
    out = {}
    for o in cands:
        t = _only_paid_charge(o, idx)
        if not t or _payer_matches(o, t):
            continue
        tid = str(t.get("transId"))
        try:
            out[tid] = (_check(an_post({"getTransactionDetailsRequest": {
                "merchantAuthentication": auth, "transId": tid}})).get("transaction") or {})
        except Exception as e:  # noqa: BLE001
            out[tid] = None
            errors.append(f"transaction {tid}: {e}")
    return out


def _note_health(cx, errors, now, card):
    """Count failed passes in a row. From the third, one card a day.

    A pass is not clean while an open watch has failed its last STUCK_READS reads or
    more, even if back-off meant it was not read this pass: otherwise a watch failing
    behind a long back-off would reset the count and the card would never fire."""
    try:
        for w in _open_watches(cx, now):
            if int(w["read_failures"] or 0) < STUCK_READS:
                continue
            line = (f"transaction {w['trans_id']}: {int(w['read_failures'])} details reads "
                    "in a row have failed; backing off")
            if line not in errors:
                errors.append(line)
        cx.execute("INSERT INTO job_health (job, consecutive_failures, updated_at) "
                   "VALUES (?,0,?) ON CONFLICT(job) DO NOTHING", (JOB, _iso(now)))
        if not errors:
            cx.execute("UPDATE job_health SET consecutive_failures=0, updated_at=? "
                       "WHERE job=?", (_iso(now), JOB))
            cx.commit()
            return
        cx.execute("UPDATE job_health SET consecutive_failures=consecutive_failures+1, "
                   "last_error=?, updated_at=? WHERE job=?", (errors[0][:500], _iso(now), JOB))
        n = int(cx.execute("SELECT consecutive_failures FROM job_health WHERE job=?",
                           (JOB,)).fetchone()[0])
        cx.commit()
    except Exception as e:  # noqa: BLE001
        print(f"[store-paid] health record failed: {e!r}", flush=True)
        return
    if n >= 3:
        _post(card, "Store paid check is failing",
              f"The check that marks store orders paid from Authorize.net has failed "
              f"{n} passes in a row. Orders paid in that time still read unpaid. "
              f"Latest error: {errors[0][:300]}",
              f"store-paid-capture:failing:{now:%Y-%m-%d}")


def run(cx, *, an_post, auth=None, card=None, sent_mail_search=None, now=None,
        environ=None, holder=None):
    """One pass. Returns what it did, what it left alone, and any errors. Never raises
    for a failed read: that read's work is skipped and listed in "errors".

    Order of work: read the database, commit, read Authorize.net, then write. No
    transaction is open during an Authorize.net call."""
    result = {"ran": False, "recorded": [], "settled": [], "reversed": [],
              "left_alone": [], "no_transaction": [], "errors": []}
    if not enabled(environ):
        result["skipped"] = f"{FLAG} is off"
        return result
    now = now or _now()
    holder = holder or f"{socket.gethostname()}:{os.getpid()}"
    errors = result["errors"]
    claimed = False
    try:
        ensure_tables(cx)
        if not _claim_lease(cx, holder, now):
            result["skipped"] = "another worker holds the run"
            return result
        claimed = True
        if not db.column_exists(cx, "orders", "store_cart_id"):
            orders.init_orders_table(cx)
        order_payments.ensure_table(cx)
        days = lookback_days(environ)
        cands = _candidates(cx, _iso(now - timedelta(days=days)))
        watches = _open_watches(cx, now)
        pending = cx.execute("SELECT COUNT(*) FROM authnet_capture_watch "
                             "WHERE ship_check_pending=1").fetchone()[0]
        cx.commit()
        result["ran"] = True
        if not cands and not watches and not pending:
            _note_health(cx, errors, now, card)
            return result
        try:
            auth = auth or default_auth()
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
            _note_health(cx, errors, now, card)
            return result

        # Reads. Nothing below writes until these are done.
        idx = None
        if cands:
            try:
                txns, complete = fetch_transactions(an_post, auth, days=days, now=now)
                if complete:
                    idx = _by_invoice(txns)
                else:
                    errors.append("Authorize.net list incomplete: the page cap was reached; "
                                  "no order matched this pass")
            except Exception as e:  # noqa: BLE001
                errors.append(f"transaction lists: {e}")
        failed = set()
        details = _read_details(an_post, auth, watches, errors, failed, now)
        payer_details = (_read_payer_details(an_post, auth, cands, idx, errors)
                         if idx is not None else {})

        # Writes.
        try:
            _note_read_results(cx, watches, details, failed, now, holder)
            _recheck(cx, watches, details, now, result, card, sent_mail_search, holder)
            _retry_ship_warnings(cx, now, result, card, sent_mail_search, holder)
            if idx is not None:
                for o in cands:
                    try:
                        _match(cx, o, idx, now, result, card, sent_mail_search, holder,
                               payer_details)
                    except LeaseLost:
                        raise
                    except Exception as e:  # noqa: BLE001
                        try:
                            cx.rollback()
                        except Exception:  # noqa: BLE001
                            pass
                        errors.append(f"order #{o['id']}: {e!r}")
        except LeaseLost as e:
            try:
                cx.rollback()
            except Exception:  # noqa: BLE001
                pass
            errors.append(str(e))
            return result
        _note_health(cx, errors, now, card)
        return result
    except Exception as e:  # noqa: BLE001  (anything not caught per watch or per order)
        try:
            cx.rollback()
        except Exception:  # noqa: BLE001
            pass
        errors.append(f"pass failed: {e!r}")
        _note_health(cx, errors, now, card)
        return result
    finally:
        if claimed:
            _release_lease(cx, holder)


def log_line(result):
    """One line for the Render log."""
    if result.get("skipped"):
        return f"[store-paid] skipped: {result['skipped']}"
    return ("[store-paid] recorded=%d settled=%d reversed=%d left_alone=%d "
            "no_transaction=%d errors=%d %s" % (
                len(result["recorded"]), len(result["settled"]), len(result["reversed"]),
                len(result["left_alone"]), len(result["no_transaction"]),
                len(result["errors"]),
                json.dumps({"recorded": result["recorded"],
                            "reversed": [{k: v for k, v in r.items() if k != "card_body"}
                                         for r in result["reversed"]],
                            "left_alone": result["left_alone"],
                            "errors": result["errors"]}, default=str)))
