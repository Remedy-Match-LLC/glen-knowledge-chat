import sqlite3
from dashboard import portal_view as pv
from dashboard import household as hh


def _rae_approves_all(cx):
    """Rae approved these invoices (Glen, 2026-12-21): stamp each row's fingerprint."""
    from dashboard import invoice_approval as _ia
    cols = [r[1] for r in cx.execute("PRAGMA table_info(orders)").fetchall()]
    for c in _ia.APPROVAL_COLUMNS:          # the block reads these in its own SELECT
        if c not in cols:
            cx.execute(f"ALTER TABLE orders ADD COLUMN {c} "
                       f"{'TEXT' if c in ('rae_approved_fp', 'source', 'email', 'items_json') else 'INTEGER'}")
    cur = cx.execute("SELECT * FROM orders")
    names = [d[0] for d in cur.description]
    for r in cur.fetchall():
        o = dict(zip(names, tuple(r)))
        cx.execute("UPDATE orders SET rae_approved_fp=? WHERE id=?", (_ia.fingerprint(o), o["id"]))
    cx.commit()

def _cx():
    cx = sqlite3.connect(":memory:"); cx.row_factory = sqlite3.Row
    hh.init_household_tables(cx)
    cx.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, email TEXT, total_cents INTEGER, "
               "invoice_token TEXT, items_json TEXT, pay_status TEXT, status TEXT, "
               "source TEXT)")   # source: the block skips store orders (2026-12-02)
    cx.execute("INSERT INTO orders VALUES (1,'michael@x.com',5000,'tok1','[{\"slug\":\"a\"}]','','open','in-house')")
    _rae_approves_all(cx)
    return cx

def test_block_hides_items_when_amount_only():
    cx = _cx()
    hh.add_member(cx, "steve@x.com", "michael@x.com", relationship="partner")
    hh.set_pay_consent(cx, "steve@x.com", "michael@x.com", 1, share_scope="amount_only")
    block = pv._caregiver_pay_block(cx, "steve@x.com", True)
    assert len(block["orders"]) == 1
    o = block["orders"][0]
    assert o["order_id"] == 1 and o["amount_dollars"] == "50.00"
    assert o["items"] is None  # amount_only hides line items

def test_block_empty_without_consent_and_when_disabled():
    cx = _cx()
    hh.add_member(cx, "steve@x.com", "michael@x.com", relationship="partner")
    assert pv._caregiver_pay_block(cx, "steve@x.com", True)["orders"] == []   # no consent
    hh.set_pay_consent(cx, "steve@x.com", "michael@x.com", 1)
    assert pv._caregiver_pay_block(cx, "steve@x.com", False) == {"members": [], "orders": []}  # flag off

def test_block_firewall_keys_only():
    """Structural firewall: block dict keys are exactly {members, orders}, and each
    order dict's keys are a subset of the whitelisted set — no clinical field can
    ride along, no matter what the block's internals do."""
    cx = _cx()
    hh.add_member(cx, "steve@x.com", "michael@x.com", relationship="partner")
    hh.set_pay_consent(cx, "steve@x.com", "michael@x.com", 1, share_scope="line_items")
    block = pv._caregiver_pay_block(cx, "steve@x.com", True)
    assert set(block.keys()) == {"members", "orders"}
    allowed = {"order_id", "beneficiary_email", "beneficiary_name",
               "amount_dollars", "token", "items"}
    assert block["orders"], "expected at least one order to check keys against"
    for o in block["orders"]:
        assert set(o.keys()) <= allowed


def test_block_recovers_from_an_aborted_shared_transaction():
    inner = _cx()
    hh.add_member(inner, "steve@x.com", "michael@x.com", relationship="partner")
    hh.set_pay_consent(inner, "steve@x.com", "michael@x.com", 1,
                       share_scope="line_items")

    class AbortedConnection:
        def __init__(self):
            self.aborted = True

        def execute(self, sql, params=()):
            if self.aborted:
                raise RuntimeError("current transaction is aborted")
            return inner.execute(sql, params)

        def rollback(self):
            inner.rollback()
            self.aborted = False

    block = pv._caregiver_pay_block(AbortedConnection(), "steve@x.com", True)
    assert block["members"][0]["member_email"] == "michael@x.com"
    assert block["orders"][0]["order_id"] == 1
