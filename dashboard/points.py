# dashboard/points.py
"""Loyalty points ledger. Values stored in redemption-value CENTS (1 point = 5c).
Earn is on full-price spend only (caller decides eligibility); redeem is bounded
by balance here and by the price floor in dashboard.pricing.compute()."""

from dashboard import db


def init_points_table(cx):
    if db.backend_of(cx) == "postgres":
        cx.execute("""
            CREATE TABLE IF NOT EXISTS points_ledger (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                email TEXT NOT NULL,
                delta_cents INTEGER NOT NULL,
                reason TEXT,
                order_ref TEXT,
                balance_after INTEGER NOT NULL,
                created_at TEXT DEFAULT (now()::text),
                scope TEXT NOT NULL DEFAULT 'rm'
            )""")
    else:
        cx.execute("""
            CREATE TABLE IF NOT EXISTS points_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL,
                delta_cents INTEGER NOT NULL,
                reason TEXT,
                order_ref TEXT,
                balance_after INTEGER NOT NULL,
                created_at TEXT DEFAULT (datetime('now')),
                scope TEXT NOT NULL DEFAULT 'rm'
            )""")
    if not db.column_exists(cx, "points_ledger", "scope"):
        cx.execute("ALTER TABLE points_ledger ADD COLUMN scope TEXT NOT NULL DEFAULT 'rm'")
    cx.execute("CREATE INDEX IF NOT EXISTS ix_points_email ON points_ledger(email)")
    try:
        # IF NOT EXISTS only guards re-creation, not a constraint conflict: a prod
        # points_ledger with pre-existing duplicate (order_ref, reason, scope) rows
        # raises IntegrityError here on EVERY call (this runs on hot customer paths
        # like points balance / points-redeem checkout). Swallow it: on such a DB
        # the index simply stays absent (I2 remains open, no worse than before this
        # change, and _add's INSERT OR IGNORE is just a harmless normal insert)
        # until the owner-gated /api/console/points-dedup?apply=1 route dedups and
        # creates it. The post-deploy checklist verifies index_exists, so this is
        # not silent. On a clean/test DB the index still creates normally.
        cx.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_points_order_ref_reason_scope "
                   "ON points_ledger(order_ref, reason, scope)")
    except Exception:
        pass
    cx.commit()


def balance(cx, email, *, scope="rm"):
    row = cx.execute("SELECT COALESCE(SUM(delta_cents),0) FROM points_ledger "
                     "WHERE email=? AND scope=?", (email, scope)).fetchone()
    return int(row[0] or 0)


def _add(cx, email, delta_cents, reason, order_ref, scope="rm"):
    # balance_after is a NON-authoritative snapshot (balance() is SUM(delta_cents)).
    # INSERT OR IGNORE + the UNIQUE(order_ref,reason,scope) index makes this atomically
    # idempotent across processes: a concurrent duplicate (redirect + webhook settling
    # the same order under gunicorn's 2 workers) inserts exactly one row. Return the
    # re-read true balance so the result is correct whether we inserted or ignored.
    _insert_entry(cx, email, delta_cents, reason, order_ref, scope=scope)
    return balance(cx, email, scope=scope)


def _insert_entry(cx, email, delta_cents, reason, order_ref, scope="rm"):
    """The insert behind _add. Returns 1 when this call wrote the row, 0 when the
    unique key already held one."""
    snapshot = balance(cx, email, scope=scope) + int(delta_cents)
    from dashboard.dbwrite import insert_or_ignore
    n = insert_or_ignore(cx, "points_ledger",
                         ["email", "delta_cents", "reason", "order_ref", "balance_after",
                          "scope"],
                         (email, int(delta_cents), reason, order_ref, snapshot, scope),
                         conflict_cols=["order_ref", "reason", "scope"])
    cx.commit()
    return int(n or 0)


def earn(cx, email, *, full_price_cents, earn_pct, order_ref, scope="rm"):
    # earn_pct is a fraction in 0.0–1.0 (e.g. 0.05 = 5%), NOT a whole percent.
    delta = int(round(int(full_price_cents) * float(earn_pct)))
    return _add(cx, email, delta, "earn", order_ref, scope=scope)


def redeem(cx, email, *, value_cents, order_ref, scope="rm"):
    value_cents = int(value_cents)
    # This balance-sufficiency check is a read-then-decide against a per-request
    # connection: it closes same-key double-settle (via the UNIQUE index + INSERT
    # OR IGNORE in _add), but it does NOT serialize across different order_refs.
    # Two DIFFERENT order_refs concurrently redeeming against the same shrinking
    # balance could still both pass this check and overdraw. Distinct, out-of-scope
    # hazard from the one the UNIQUE index closes.
    if value_cents > balance(cx, email, scope=scope):
        raise ValueError("redeem exceeds balance")
    return _add(cx, email, -value_cents, "redeem", order_ref, scope=scope)


def earned_by_reason(cx, email, reason, *, scope="rm"):
    """Total cents earned (positive credits only) for a given reason — e.g. per-tier
    referral earnings. 0 when none."""
    row = cx.execute(
        "SELECT COALESCE(SUM(delta_cents),0) FROM points_ledger "
        "WHERE email=? AND reason=? AND scope=? AND delta_cents > 0",
        (email, reason, scope)).fetchone()
    return int(row[0]) if row and row[0] is not None else 0


def has_entry(cx, *, order_ref, reason, scope="rm"):
    """True if a ledger row already exists for this order_ref + reason (idempotency guard)."""
    row = cx.execute("SELECT 1 FROM points_ledger WHERE order_ref=? AND reason=? AND scope=? LIMIT 1",
                     (order_ref, reason, scope)).fetchone()
    return row is not None


def topup_ref(order_ref, reason, credited_before_cents):
    """The ledger key for a later top-up credit on an order already credited once.

    The UNIQUE(order_ref, reason, scope) index allows one row per key. A top-up row is
    keyed on the total credited BEFORE it, which only ever rises. So two workers that
    read the same credited total build the same key, and the index lets one row in:
    the order cannot be credited twice from one reading (card #1415, review round 2).
    On Postgres insert_or_ignore refuses to run at all without that index."""
    return f"{order_ref}#{reason}-from-{int(credited_before_cents)}"


def order_credited_cents(cx, *, order_ref, reason, scope="rm"):
    """Total positive credit already given for one order and reason: the first row,
    keyed on the order_ref itself, plus any top-up rows keyed by topup_ref."""
    prefix = f"{order_ref}#{reason}-from-"
    row = cx.execute(
        "SELECT COALESCE(SUM(delta_cents),0) FROM points_ledger WHERE reason=? AND scope=? "
        "AND delta_cents > 0 AND (order_ref=? OR substr(order_ref, 1, ?)=?)",
        (reason, scope, order_ref, len(prefix), prefix)).fetchone()
    return int((row[0] if row else 0) or 0)


def credit_shortfall(cx, email, *, owed_cents, reason, order_ref, scope="rm"):
    """Credit only what is owed for this order and reason beyond what was already
    credited. Never debits: a lower figure owed credits nothing and takes nothing back.

    Safe under concurrency without a lock: the row's key is fixed by the credited total
    this call read (see topup_ref), so a second worker acting on the same reading hits
    the same key and inserts nothing. A worker that lost the race under-credits at worst,
    and the next rerun pays the rest. Returns the cents this call added."""
    owed = int(owed_cents or 0)
    credited = order_credited_cents(cx, order_ref=order_ref, reason=reason, scope=scope)
    short = owed - credited
    if short <= 0:
        return 0
    # Nothing credited yet: always the plain order_ref, the key the first settlement
    # uses, so a call racing the first settlement collides with it (review round 3).
    key = order_ref if credited == 0 else topup_ref(order_ref, reason, credited)
    # What THIS call inserted: 0 when another worker's row already holds the key.
    return int(credit(cx, email, value_cents=short, reason=reason, order_ref=key,
                      scope=scope) or 0)


def credit(cx, email: str, *, value_cents: int, reason: str, order_ref: str, scope: str = "rm") -> int:
    """Idempotent direct credit — bypasses earn_pct calculation. Safe to call repeatedly.
    Returns the cents this call wrote: value_cents, or 0 when the key already held a row."""
    if has_entry(cx, order_ref=order_ref, reason=reason, scope=scope):
        return 0
    if _insert_entry(cx, email, value_cents, reason, order_ref, scope=scope):
        return int(value_cents)
    return 0


def spend(cx, email, *, value_cents, reason, order_ref, scope="rm"):
    """Idempotent guarded debit (the mirror of credit): no-op if a row with this
    (order_ref, reason, scope) already exists; else redeems value_cents CLAMPED to the
    current balance under a distinct reason. Unlike redeem() this never raises on an
    over-request (it spends what's there) and it carries a caller-chosen reason so the
    (order_ref, reason) pair is the idempotency key. Returns cents actually spent."""
    if has_entry(cx, order_ref=order_ref, reason=reason, scope=scope):
        return 0
    amt = min(int(value_cents), balance(cx, email, scope=scope))
    if amt <= 0:
        return 0
    _add(cx, email, -amt, reason, order_ref, scope=scope)
    return amt


# Own-purchase points: the 5% earned on full-price product orders. They redeem on services
# only (Glen, 2026-10-10). Every other credit (referral tiers 1 and 2, reviews, image picks,
# healing milestones, deposit credit) also redeems on products, within the points floor
# (Glen, 2026-10-11: "referral rule for those too").
# Fee-free credit: 3.5% of what a client paid by Zelle or Wise (Glen, 2026-10-10:
# "points"). It redeems like own-purchase points, on services only.
FEE_FREE_REASON = "fee_free"
FEE_FREE_PCT = 0.035
SERVICES_ONLY_REASONS = frozenset({"earn", FEE_FREE_REASON})


def product_usable_credits(cx, email, *, scope="rm"):
    """Total credited cents that may be spent on products (all credits except own-purchase)."""
    marks = ",".join("?" * len(SERVICES_ONLY_REASONS))
    row = cx.execute(
        f"SELECT COALESCE(SUM(delta_cents),0) FROM points_ledger WHERE lower(email)=? "
        f"AND scope=? AND delta_cents > 0 AND COALESCE(reason,'') NOT IN ({marks})",
        ((email or "").strip().lower(), scope, *sorted(SERVICES_ONLY_REASONS))).fetchone()
    return max(0, int((row[0] if row else 0) or 0))

