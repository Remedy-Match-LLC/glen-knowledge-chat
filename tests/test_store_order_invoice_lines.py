"""GrooveKart store orders on the invoice, the order board and the packing counts.

A store order's lines are written by app._gk_order_items / stock_counts.groovekart_items
as {"name", "stock_qty", "stock_slug"?}: no "qty" and no "unit_cents", on purpose. Its
total_cents is right. Every reader that wanted "qty" showed 0 at $0.00, and because
GrooveKart never says the card cleared, the invoice asked for the full total by Zelle.

Agreed with the money owner, 2026-12-02:
  1. a line with no "qty" reads "stock_qty" (dashboard.orders.line_qty);
  2. a line with no stored price shows a blank price, never $0.00;
  3. a store order says "Charged at the store checkout" in place of a balance and
     payment instructions, and nothing is marked paid;
  4. a cancelled order shows no amount due and no payment instructions;
  5. a non-store order is unchanged.

The page's JavaScript is extracted from static/*.html and executed under node, not
pattern-matched: a source grep can pass on a comment.
"""
import importlib
import json
import pathlib
import shutil
import sqlite3
import subprocess
import sys

import pytest
from fpdf import FPDF

repo = pathlib.Path(__file__).resolve().parent.parent
if str(repo) not in sys.path:
    sys.path.insert(0, str(repo))

from dashboard import invoice_pdf as P  # noqa: E402
from dashboard import orders as O  # noqa: E402

STORE_LINES = [{"name": "Neuro Magnesium", "stock_qty": 3, "stock_slug": "neuro-magnesium"},
               {"name": "Lymph Flow", "stock_qty": 1}]
PHRASE = "Charged at the store checkout"
node = shutil.which("node")


# ── 1. quantity: the shared helper and the counting readers ────────────────────

def test_line_qty_prefers_qty_then_stock_qty_then_default():
    assert O.line_qty({"qty": 2, "stock_qty": 5}) == 2
    assert O.line_qty({"qty": 0, "stock_qty": 5}) == 0      # a stored 0 stays 0
    assert O.line_qty({"stock_qty": 5}) == 5
    assert O.line_qty({"stock_qty": "4"}) == 4
    assert O.line_qty({"name": "x"}) == 1
    assert O.line_qty({"name": "x"}, 0) == 0
    assert O.line_qty({"qty": "junk"}, 0) == 0               # as int(...) or 0 gave
    assert O.line_qty(None, 0) == 0
    for bad in (float("inf"), float("-inf"), float("nan")):   # treated as absent
        assert O.line_qty({"qty": bad, "stock_qty": 2}) == 2
        assert O.line_qty({"qty": bad}, 0) == 0


def test_physical_units_and_pack_breakdown_count_store_lines():
    assert O.physical_units(STORE_LINES, {}) == 4
    pb = O.pack_breakdown(STORE_LINES, {})
    assert pb["bottle_units"] + pb["cello_pack_units"] == 4


def test_physical_units_unchanged_for_qty_lines():
    items = [{"slug": "a", "qty": 2}, {"slug": "b"}]   # a line with no qty still counts 0
    assert O.physical_units(items, {}) == 2


@pytest.fixture
def cx(tmp_path):
    c = sqlite3.connect(str(tmp_path / "o.db"))
    c.row_factory = sqlite3.Row
    O.init_orders_table(c)
    O.init_fulfillments_table(c)
    yield c
    c.close()


def test_fulfillment_reads_and_records_stock_qty(cx):
    oid = O.upsert_order(cx, source="groovekart", external_ref="GK-1",
                         items=STORE_LINES, total_cents=12300)
    f = O.fulfillment_for_order(cx, oid)
    assert [(x["ordered"], x["backordered"]) for x in f] == [(3, 3), (1, 1)]
    assert O.record_fulfillment(cx, oid, 0, "", 9) == 3   # capped at stock_qty
    # A store order never carries a backorder (fulfillment, 2 Dec): it closes by tracking.
    assert O.order_backorder_units(cx, oid) == 0
    # Nothing was written into the stored lines.
    assert O.get_order(cx, oid)["items"] == STORE_LINES


# ── the app: board, invoice summary, routes ───────────────────────────────────

@pytest.fixture
def env(tmp_path, monkeypatch):
    app_module = importlib.import_module("app")   # an import failure fails, never skips
    db = str(tmp_path / "inv.db")
    monkeypatch.setattr(app_module, "LOG_DB", db)
    from dashboard import practitioner_portal as PP
    monkeypatch.setattr(PP, "_LOG_DB", pathlib.Path(db))
    monkeypatch.setattr(app_module, "INVOICE_PAYLINK_ENABLED", True)
    monkeypatch.setattr(app_module, "_STRIPE_ACTIVE", True)
    from dashboard import inbox
    monkeypatch.setattr(inbox, "send_email", lambda *a, **k: None)
    from dashboard import order_payments as OP
    c = sqlite3.connect(db)
    c.row_factory = sqlite3.Row
    O.init_orders_table(c)
    O.init_fulfillments_table(c)
    OP.ensure_table(c)
    try:   # app adds this column on its own LOG_DB at import (_migrate_orders_portal_published)
        c.execute("ALTER TABLE orders ADD COLUMN portal_published INTEGER NOT NULL DEFAULT 0")
    except sqlite3.OperationalError:
        pass

    def order(source, ref, items, total, status="new", **kw):
        oid = O.upsert_order(c, source=source, external_ref=ref, email="t@example.com",
                             items=items, total_cents=total, status=status)
        kw.setdefault("status", status)   # upsert never regresses a status: set it
        c.execute("UPDATE orders SET " + ", ".join(f"{k}=?" for k in kw) + " WHERE id=?",
                  (*kw.values(), oid))
        c.commit()
        # Rae approves every staff invoice before it is shown or paid (2026-12-21).
        from dashboard import invoice_approval as _ia
        _ia.approve(c, oid, by="rae", via="test")
        return oid, PP.create_order_invoice_token(oid, db_path=db)

    yield dict(app=app_module, c=app_module.app.test_client(), cx=c, order=order, OP=OP)
    c.close()


def _invoice(env, tok):
    r = env["c"].get(f"/api/invoice/{tok}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["order"]


def test_board_ordered_count_and_physical_units(env):
    env["order"]("groovekart", "GK-B", STORE_LINES, 12300)
    key = env["app"].dashboard.CONSOLE_SECRET or ""
    r = env["c"].get("/api/orders", headers={"X-Console-Key": key})
    assert r.status_code == 200
    o = next(x for x in r.get_json()["data"] if x["external_ref"] == "GK-B")
    assert [f["ordered"] for f in o["fulfillment"]] == [3, 1]
    assert o["physical_units"] == 4


def test_store_invoice_lines_quantity_and_blank_price(env):
    _oid, tok = env["order"]("groovekart", "GK-2", STORE_LINES, 12300)
    o = _invoice(env, tok)
    assert [(l["qty"], l.get("no_price")) for l in o["lines"]] == [(3, True), (1, True)]
    assert o["total_cents"] == 12300
    assert o["physical_units"] == 4


def test_store_line_with_neither_key_is_zero_like_every_reader(env):
    _oid, tok = env["order"]("groovekart", "GK-3", [{"name": "Old Line"}], 4500)
    assert _invoice(env, tok)["lines"][0]["qty"] == 0


def test_store_invoice_asks_for_nothing_and_marks_nothing_paid(env):
    oid, tok = env["order"]("groovekart", "GK-4", STORE_LINES, 12300)
    o = _invoice(env, tok)
    assert o["store_charged"] == PHRASE
    assert o["no_amount_due"] is True
    assert o["payable"] is False and o["zelle_pay"] is None
    row = O.get_order(env["cx"], oid)
    assert row["pay_status"] in (None, "", "unpaid")
    assert env["cx"].execute("SELECT COUNT(*) FROM order_payments").fetchone()[0] == 0


def test_cancelled_invoice_asks_for_nothing(env, monkeypatch):
    # A cancelled unpaid order's link opens nothing already; a cancelled order with a
    # part payment still opens, and its ledger still says $30.00 owed.
    oid, tok = env["order"]("in-house", "INH-C", [{"slug": "x", "name": "X", "qty": 2,
                                                   "unit_cents": 2000, "line_cents": 4000}],
                            4000, status="cancelled", pay_status="paid")
    env["OP"].add_payment(env["cx"], oid, 1000, "Check", source="manual")
    env["cx"].commit()
    o = _invoice(env, tok)
    assert o["balance_due_cents"] == 3000            # the ledger is untouched
    assert o["no_amount_due"] is True and o["zelle_pay"] is None and o["payable"] is False
    assert o["store_charged"] is None
    texts = _spy(monkeypatch)
    monkeypatch.setattr(env["app"], "_cadence_admin_ok", lambda: True)
    assert env["c"].get(f"/api/console/invoice/{oid}/pdf").status_code == 200
    assert "Balance due" not in texts and "$30.00" not in texts


def test_non_store_invoice_unchanged(env):
    _oid, tok = env["order"]("in-house", "INH-N", [{"slug": "x", "name": "X", "qty": 2,
                                                    "unit_cents": 2000, "line_cents": 4000}],
                             4000)
    o = _invoice(env, tok)
    assert [(l["qty"], l["unit_cents"], "no_price" in l) for l in o["lines"]] == [(2, 2000, False)]
    assert o["no_amount_due"] is False and o["store_charged"] is None
    assert o["payable"] is True and o["zelle_pay"] is not None
    assert o["balance_due_cents"] == 4000


def test_console_pdf_route_for_a_store_order(env, monkeypatch):
    oid, _tok = env["order"]("groovekart", "GK-5", STORE_LINES, 12300)
    texts = _spy(monkeypatch)
    monkeypatch.setattr(env["app"], "_cadence_admin_ok", lambda: True)
    r = env["c"].get(f"/api/console/invoice/{oid}/pdf")
    assert r.status_code == 200 and r.data[:5] == b"%PDF-"
    assert PHRASE in texts and "Balance due" not in texts
    assert "3" in texts and "Subtotal" not in texts
    assert "$0.00" not in texts and "Shipping" not in texts   # no store shipping split


# ── the PDF, from a summary ───────────────────────────────────────────────────

def _spy(monkeypatch):
    texts = []
    real_cell, real_multi = FPDF.cell, FPDF.multi_cell

    def cell(self, w=None, h=None, text="", *a, **k):
        texts.append(text)
        return real_cell(self, w, h, text, *a, **k)

    def multi(self, w, h=None, text="", *a, **k):
        if not k.get("dry_run"):
            texts.append(text)
        return real_multi(self, w, h, text, *a, **k)

    monkeypatch.setattr(FPDF, "cell", cell)
    monkeypatch.setattr(FPDF, "multi_cell", multi)
    return texts


def _summary(**kw):
    o = {"name": "Test Buyer", "external_ref": "REF-1", "created_at": "2026-12-01",
         "pay_status": "unpaid", "status": "new",
         "lines": [{"name": "X", "qty": 2, "unit_cents": 2000, "line_cents": 4000}],
         "subtotal_cents": 4000, "shipping_cents": 0, "total_cents": 4000,
         "balance_due_cents": 4000, "payments": [],
         "zelle_pay": {"to": "pay@example.com", "name": "Remedy Match", "memo": "REF-1"}}
    o.update(kw)
    return o


def test_pdf_store_order(monkeypatch):
    texts = _spy(monkeypatch)
    o = _summary(lines=[{"name": "Neuro Magnesium", "qty": 3, "unit_cents": 0,
                         "line_cents": 0, "no_price": True}],
                 subtotal_cents=0, total_cents=12300, balance_due_cents=12300,
                 zelle_pay=None, store_charged=PHRASE, no_amount_due=True,
                 hide_shipping=True)
    P.render_invoice_pdf(o)
    assert "3" in texts and "Neuro Magnesium" in texts
    # No price, no amount, no subtotal, and no $0.00 Shipping row (money-6a, 2 Dec).
    assert "Subtotal" not in texts
    assert "$0.00" not in texts and "Shipping" not in texts
    assert "$123.00" in texts                   # the total stays
    assert PHRASE in texts
    assert "Balance due" not in texts
    assert not any(str(t).startswith("Pay by Zelle") for t in texts)


def test_pdf_cancelled_order(monkeypatch):
    texts = _spy(monkeypatch)
    P.render_invoice_pdf(_summary(status="cancelled"))   # even with a stray zelle_pay
    assert "Balance due" not in texts
    assert not any(str(t).startswith("Pay by Zelle") for t in texts)


def test_pdf_non_store_order_unchanged(monkeypatch):
    texts = _spy(monkeypatch)
    P.render_invoice_pdf(_summary())
    assert "Balance due" in texts and "$20.00" in texts and "$40.00" in texts
    assert "Subtotal" in texts and PHRASE not in texts
    assert any(str(t).startswith("Pay by Zelle") for t in texts)


# ── the public invoice page's JavaScript, executed ────────────────────────────

INVOICE = repo / "static" / "invoice.html"
BOARD = repo / "static" / "console-orders.html"
EDITOR = repo / "static" / "order-new.html"


def _fn(page, name):
    src = page.read_text()
    start = src.index("function %s(" % name)
    depth, i = 0, src.index("{", start)
    while True:
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return src[start:i + 1]
        i += 1


def _print_html(order):
    names = ("esc", "boxNum", "boxesShown", "svcFirst", "allUnpriced", "totalSavings", "shipToText",
             "zellePrintLine", "buildInvoicePrintHtml")
    src = INVOICE.read_text()
    header = src[src.index("const PRINT_HEADER"):src.index("function buildInvoicePrintHtml")]
    js = ("const money = c => '$' + (Number(c||0)/100).toLocaleString('en-US',"
          "{minimumFractionDigits:2,maximumFractionDigits:2});\n"
          + "\n".join(_fn(INVOICE, n) for n in names) + "\n" + header
          + "\nconsole.log(JSON.stringify(buildInvoicePrintHtml(%s)));" % json.dumps(order))
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


needs_node = pytest.mark.skipif(node is None, reason="node not installed")


@needs_node
def test_page_store_order():
    html = _print_html(_summary(
        lines=[{"name": "Neuro Magnesium", "qty": 3, "unit_cents": 0, "line_cents": 0,
                "no_price": True}],
        subtotal_cents=0, total_cents=12300, balance_due_cents=12300, zelle_pay=None,
        store_charged=PHRASE, no_amount_due=True))
    body = html[html.index("<tbody>"):html.index("</tbody>")]
    assert "$" not in body and "$123.00" in html and "Subtotal" not in html
    assert '<td class="num">3</td>' in html
    assert PHRASE in html and "Balance due" not in html and "Zelle" not in html


@needs_node
def test_page_cancelled_order():
    html = _print_html(_summary(status="cancelled", no_amount_due=True))
    assert "Balance due" not in html and "Zelle" not in html


@needs_node
def test_page_non_store_order_unchanged():
    html = _print_html(_summary(no_amount_due=False, store_charged=None))
    assert "Balance due" in html and "Pay by Zelle" in html
    assert "$20.00" in html and "Subtotal" in html and PHRASE not in html


@needs_node
def test_board_card_quantity_reads_stock_qty():
    js = (_fn(BOARD, "lineQty")
          + "\nconsole.log(JSON.stringify([lineQty({qty:2, stock_qty:5}), lineQty({stock_qty:3}),"
            " lineQty({name:'x'})]));")
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == [2, 3, 0]


def _node(js):
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


LINEQTY_CASES = ("[{qty:0, stock_qty:5}, {qty:null, stock_qty:3}, {stock_qty:'4'},"
                 " {qty:'<b>2</b>', stock_qty:1}, {qty:Infinity, stock_qty:6}, {qty:-3},"
                 " {qty:2.7}, {name:'x'}]")


@needs_node
def test_board_lineqty_explicit_zero_wins_and_output_is_a_safe_integer():
    out = _node(_fn(BOARD, "lineQty")
                + "\nconsole.log(JSON.stringify(%s.map(l => lineQty(l))));" % LINEQTY_CASES)
    assert out == [0, 3, 4, 1, 6, 0, 2, 0]


@needs_node
def test_editor_lineqty_matches_and_defaults_to_one():
    out = _node(_fn(EDITOR, "lineQty")
                + "\nconsole.log(JSON.stringify(%s.map(l => lineQty(l, 1))));" % LINEQTY_CASES)
    assert out == [0, 3, 4, 1, 6, 0, 2, 1]


def _board_fns(*names):
    src = BOARD.read_text()
    store = src[src.index("var STORE_SOURCES"):src.index(";", src.index("var STORE_SOURCES")) + 1]
    charged = src[src.index("var STORE_CHARGED"):src.index(";", src.index("var STORE_CHARGED")) + 1]
    return "\n".join([store, charged, _fn(BOARD, "isStoreOrder")]
                      + [_fn(BOARD, n) for n in names])


@needs_node
def test_board_ledger_cancelled_and_store_show_no_balance_owed():
    out = _node(_board_fns("ledgerHtml") + """
      console.log(JSON.stringify([
        ledgerHtml({status:'cancelled', source:'in-house', ledger_paid_cents:1000, ledger_balance_cents:3000}),
        ledgerHtml({status:'new', source:'groovekart', ledger_paid_cents:0, ledger_balance_cents:12300}),
        ledgerHtml({status:'new', source:'in-house', ledger_paid_cents:1000, ledger_balance_cents:3000})]));""")
    assert "Bal" not in out[0] and "$30.00" not in out[0] and "nothing owed" in out[0]
    assert PHRASE in out[1] and "Bal" not in out[1]
    assert "Bal $30.00" in out[2] and "owed" in out[2]          # non-store unchanged


@needs_node
def test_board_hides_send_invoice_for_a_store_order():
    src = BOARD.read_text()
    out = _node(_board_fns("invSentStr", "sendInvBtn") + "\n" + _fn(INVOICE, "esc") + """
      console.log(JSON.stringify([sendInvBtn({id:1, source:'groovekart'}),
                                  sendInvBtn({id:2, source:'in-house'})]));""")
    assert out[0] == "" and "Send &amp; Publish Invoice" in out[1]


@needs_node
def test_editor_balance_text_cancelled_and_store():
    out = _node(_fn(EDITOR, "balanceText") + """
      const b = {paid_cents:1000, refunded_cents:0, balance_cents:3000};
      console.log(JSON.stringify([balanceText(b,'in-house','cancelled'),
        balanceText(b,'groovekart','new'), balanceText(b,'in-house','new')]));""")
    assert "Balance" not in out[0] and "nothing owed" in out[0]
    assert PHRASE in out[1] and "Balance" not in out[1]
    assert out[2].endswith("Balance $30.00")


@needs_node
def test_page_pay_card_for_a_store_order_shows_the_phrase_and_no_pay_button():
    """setupPay, executed: even if the server slipped and sent payable, a store order
    shows the phrase and hides the methods, the amount due and the Pay button."""
    js = ("const els = {};\n"
          "const $ = id => els[id] || (els[id] = {style:{}, textContent:'', innerHTML:''});\n"
          "const money = c => '$' + (c/100).toFixed(2);\n"
          "const document = { querySelectorAll: () => [] };\n"
          + _fn(INVOICE, "esc") + "\nlet curMethod = 'card', PAY_GEN = 0;\n"
          "const ORDER = %s;\n" % json.dumps({"store_charged": PHRASE, "payable": True,
                                               "pay_amount_cents": 12300,
                                               "paylink_enabled": True})
          + _fn(INVOICE, "setupPay")
          + "\nsetupPay();\nconsole.log(JSON.stringify({notice: els['pay-notice'].innerHTML,"
            " hidden: ['pay-methods','pay-btn','pay-due'].map(i => els[i].style.display),"
            " btn: els['pay-btn'].textContent}));")
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert PHRASE in out["notice"]
    assert out["hidden"] == ["none", "none", "none"] and "Pay" not in out["btn"]


# ── Fulfillment, 2 Dec: no backorder on store or shipped orders ──────────────

import pytest as _pytest
from dashboard import orders as _o


@_pytest.mark.parametrize("source,status,tracking,has_rows,expect", [
    ("groovekart", "new", "", False, False),
    ("groovekart", "delivered", "", True, False),   # store orders never
    ("in-house", "delivered", "", False, False),
    ("in-house", "delivered", "", True, True),      # a delivered partial shipment
    ("in-house", "done", "", False, False),
    ("in-house", "done", "", True, True),
    ("in-house", "shipped", "", False, True),       # a partial shipment still owes the rest
    ("in-house", "cancelled", "", True, False),
    ("in-house", "packing", "1Z999", False, True),
    ("in-house", "new", "", False, True),
    ("in-house", "packing", None, False, True),
])
def test_backorder_applies(source, status, tracking, has_rows, expect):
    assert _o.backorder_applies(source, status, tracking, has_rows) is expect


def _bo_cx():
    import json as _j
    import sqlite3 as _s
    cx = _s.connect(":memory:")
    cx.row_factory = _s.Row
    _o.init_orders_table(cx)
    _o.init_fulfillments_table(cx)
    rows = [("groovekart", "new", "", [{"name": "A", "stock_qty": 3, "stock_slug": "a"}]),
            ("in-house", "delivered", "", [{"name": "B", "slug": "b", "qty": 5}]),
            ("in-house", "packing", "1Z1", [{"name": "C", "slug": "c", "qty": 2}]),
            ("in-house", "new", "", [{"name": "D", "slug": "d", "qty": 4}])]
    ids = []
    for i, (src, st, tn, items) in enumerate(rows):
        cur = cx.execute("INSERT INTO orders (external_ref, source, status, tracking_number, "
                         "items_json, total_cents, email, name, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (f"r{i}", src, st, tn, _j.dumps(items), 100, f"p{i}@x.test", "P", "2026-12-01"))
        ids.append(cur.lastrowid)
    cx.commit()
    return cx, ids


def test_only_an_open_unshipped_order_counts_as_backordered():
    cx, ids = _bo_cx()
    assert [_o.order_backorder_units(cx, i) for i in ids] == [0, 0, 2, 4]


def test_the_reorder_list_skips_store_and_shipped_orders():
    cx, _ = _bo_cx()
    assert {r["slug"]: r["units_backordered"] for r in _o.backorder_rollup(cx)} == {"c": 2, "d": 4}


def _partial_cx():
    """Delivered and done orders, each with or without a recorded partial shipment."""
    import json as _j
    import sqlite3 as _s
    cx = _s.connect(":memory:")
    cx.row_factory = _s.Row
    _o.init_orders_table(cx)
    _o.init_fulfillments_table(cx)
    rows = [("in-house", "delivered", "dp", True), ("in-house", "delivered", "dn", False),
            ("in-house", "done", "xp", True), ("in-house", "done", "xn", False),
            ("groovekart", "delivered", "gk", True)]
    ids = []
    for i, (src, st, slug, part) in enumerate(rows):
        oid = cx.execute("INSERT INTO orders (external_ref, source, status, items_json, "
                         "total_cents, email, name, created_at) VALUES (?,?,?,?,?,?,?,?)",
                         (f"p{i}", src, st, _j.dumps([{"name": slug, "slug": slug, "qty": 5}]),
                          100, f"q{i}@x.test", "P", "2026-12-01")).lastrowid
        if part:
            cx.execute("INSERT INTO order_fulfillments (order_id, line_index, slug, qty, "
                       "fulfilled_at) VALUES (?,?,?,?,?)", (oid, 0, slug, 2, "2026-12-01"))
        ids.append(oid)
    cx.commit()
    return cx, ids


def test_a_delivered_partial_shipment_keeps_its_backorder():
    cx, ids = _partial_cx()
    assert [_o.order_backorder_units(cx, i) for i in ids] == [3, 0, 3, 0, 0]
    assert {r["slug"]: r["units_backordered"] for r in _o.backorder_rollup(cx)} == {"dp": 3, "xp": 3}


def test_board_backorder_for_delivered_partials(env):
    oid_p, _ = env["order"]("in-house", "BO-P", [{"slug": "a", "name": "A", "qty": 5}], 100,
                            status="delivered")
    oid_n, _ = env["order"]("in-house", "BO-N", [{"slug": "b", "name": "B", "qty": 5}], 100,
                            status="delivered")
    env["cx"].execute("INSERT INTO order_fulfillments (order_id, line_index, slug, qty, "
                      "fulfilled_at) VALUES (?,?,?,?,?)", (oid_p, 0, "a", 2, "2026-12-01"))
    env["cx"].commit()
    key = env["app"].dashboard.CONSOLE_SECRET or ""
    data = env["c"].get("/api/orders?include_cancelled=1",
                        headers={"X-Console-Key": key}).get_json()["data"]
    by = {o["external_ref"]: o["backorder_units"] for o in data}
    assert by["BO-P"] == 3 and by["BO-N"] == 0


# ── pay, claim, send and the portal: a store or cancelled order is never money to pay ──

def _no_side_effects(env, monkeypatch):
    seen = {"stripe": 0, "email": 0}
    from dashboard import stripe_pay, inbox
    monkeypatch.setattr(stripe_pay, "create_checkout_session",
                        lambda *a, **k: seen.__setitem__("stripe", seen["stripe"] + 1)
                        or {"url": "https://stripe.test/s"})
    monkeypatch.setattr(inbox, "send_email",
                        lambda *a, **k: seen.__setitem__("email", seen["email"] + 1))
    return seen


@pytest.mark.parametrize("kind", ["store", "cancelled"])
def test_pay_and_claim_refuse_store_and_cancelled_orders(env, monkeypatch, kind):
    seen = _no_side_effects(env, monkeypatch)
    if kind == "store":
        oid, tok = env["order"]("groovekart", "GK-P", STORE_LINES, 12300)
    else:   # a cancelled order whose link still opens: part-paid, ledger owing $30
        oid, tok = env["order"]("in-house", "INH-PC", [{"slug": "x", "name": "X", "qty": 2,
                                                        "unit_cents": 2000, "line_cents": 4000}],
                                4000, status="cancelled", pay_status="claimed")
        env["OP"].add_payment(env["cx"], oid, 1000, "Check", source="manual")
        env["cx"].execute("UPDATE orders SET pay_status='claimed' WHERE id=?", (oid,))
        env["cx"].commit()
    before = O.get_order(env["cx"], oid)["pay_status"]
    for method in ("card", "zelle", "wise"):
        r = env["c"].post(f"/api/invoice/{tok}/pay", json={"method": method})
        assert 400 <= r.status_code < 500, (method, r.status_code)
        body = r.get_json()
        assert body["ok"] is False and "pay_instructions" not in body
    for method in ("zelle", "wise"):
        r = env["c"].post(f"/api/invoice/{tok}/claim-paid", json={"method": method})
        assert 400 <= r.status_code < 500 and r.get_json()["ok"] is False
    assert seen == {"stripe": 0, "email": 0}
    assert O.get_order(env["cx"], oid)["pay_status"] == before


def test_pay_still_works_for_an_open_non_store_order(env, monkeypatch):
    seen = _no_side_effects(env, monkeypatch)
    _oid, tok = env["order"]("in-house", "INH-OK", [{"slug": "x", "name": "X", "qty": 2,
                                                     "unit_cents": 2000, "line_cents": 4000}], 4000)
    r = env["c"].post(f"/api/invoice/{tok}/pay", json={"method": "card"})
    assert r.status_code == 200 and seen["stripe"] == 1


def test_send_invoice_refuses_a_store_order(env, monkeypatch):
    seen = _no_side_effects(env, monkeypatch)
    monkeypatch.setenv("INVOICE_PAYLINK_ENABLED", "1")
    oid, _ = env["order"]("groovekart", "GK-S", STORE_LINES, 12300)
    with pytest.raises(ValueError, match="store checkout"):
        O._send_invoice_exec({"order_id": oid}, {"cx": env["cx"]})
    row = env["cx"].execute("SELECT COALESCE(portal_published,0) FROM orders WHERE id=?",
                            (oid,)).fetchone()
    assert row[0] == 0 and seen["email"] == 0


def test_portal_never_lists_a_store_or_cancelled_order_to_pay(env):
    for src, ref, st in (("groovekart", "GK-V", "new"), ("in-house", "INH-X", "cancelled"),
                         ("in-house", "INH-V", "new")):
        oid, tok = env["order"](src, ref, [{"slug": "x", "name": "X", "qty": 1,
                                            "unit_cents": 100, "line_cents": 100}], 100, status=st)
        env["cx"].execute("UPDATE orders SET portal_published=1, invoice_token=? WHERE id=?",
                          (tok, oid))
    env["cx"].commit()
    got = env["app"]._published_invoices_for(env["cx"], "t@example.com")
    assert len(got) == 1   # only the open in-house invoice
    from dashboard import portal_view as PV, household as HH
    HH_orig = HH.payable_members_for
    try:
        HH.payable_members_for = lambda cx, email: [
            {"member_email": "t@example.com", "label": "M", "pay_share_scope": "amounts"}]
        block = PV._caregiver_pay_block(env["cx"], "payer@example.com", True)
    finally:
        HH.payable_members_for = HH_orig
    assert [o["amount_dollars"] for o in block["orders"]] == ["1.00"]
    assert len(block["orders"]) == 1


def test_payment_refusal_names_store_and_cancelled_orders(env):
    """The refusal itself, not only the route's outcome: a cancelled order is also
    refused later by is_payable, so the route test alone cannot see this branch."""
    refuse = env["app"]._invoice_payment_refusal
    assert "store checkout" in refuse({"source": "groovekart", "status": "new"})
    assert "cancelled" in refuse({"source": "in-house", "status": "cancelled"})
    from dashboard import invoice_approval as _ia
    approved = {"source": "in-house", "status": "new"}
    approved["rae_approved_fp"] = _ia.fingerprint(approved)   # Rae approved it (2026-12-21)
    assert refuse(approved) is None


# ── Round 3: the callers, executed ────────────────────────────────────────────

from tests.test_portal_reorder_module import client  # noqa: E402,F401  (a fixture)

def _scoped(page, names, body, store=None):
    """Run page functions with every name they do not define resolved through one
    object: a recorded value if the test or the code set it, else an inert stub. The
    functions run unedited, so a mutation in them changes the result."""
    text = page.read_text()

    def one(n):
        f = _fn(page, n)
        at = text.index("function %s(" % n)
        return ("async " + f) if text[max(0, at - 6):at] == "async " else f

    src = "\n".join(one(n) for n in names)
    js = """
const STUB = new Proxy(function(){}, {
  get: (t, k) => k === Symbol.toPrimitive ? (() => '') : (k === 'then' ? undefined : STUB),
  apply: () => STUB, construct: () => STUB});
const STORE = %s;
STORE.ELS = {};
STORE.STORE = STORE;   // so the test body can read what the code recorded
STORE.$ = id => STORE.ELS[id] || (STORE.ELS[id] = {id, style:{}, textContent:'', innerHTML:'',
  value:'', classList:{add(){}, remove(){}}});
const LOCAL = new Set(%s);
const SCOPE = new Proxy(STORE, {
  has: (t, k) => typeof k === 'string' && (k in t || (!LOCAL.has(k) && !(k in globalThis))),
  get: (t, k) => k === Symbol.unscopables ? undefined : (k in t ? t[k] : STUB),
  set: (t, k, v) => { t[k] = v; return true; }});
new Function('SCOPE', 'with (SCOPE) {' + %s + '\\nreturn (async () => {' + %s + '})(); }')(SCOPE)
  .then(out => console.log(JSON.stringify(out)), e => { console.error(e); process.exit(1); });
""" % (json.dumps(store or {}), json.dumps(list(names)), json.dumps(src), json.dumps(body))
    return _node(js)


def test_qty_label_falls_back_to_stock_qty():
    assert P.qty_label({"stock_qty": 3}) == "3"
    assert P.qty_label({"stock_qty": 2, "refill_eligible": True}) == "2 bottles"
    assert P.qty_label({"qty": 0, "stock_qty": 5}) == "0"


def test_caregiver_pay_refuses_a_store_order(env, monkeypatch):
    seen = _no_side_effects(env, monkeypatch)
    monkeypatch.setenv("CAREGIVER_PAY_ENABLED", "1")
    from dashboard import household as HH
    monkeypatch.setattr(HH, "can_pay", lambda cx, payer, ben: True)
    monkeypatch.setattr(env["app"], "_portal_record_for", lambda cx, tok: {"email": "payer@example.com"})
    gk, _ = env["order"]("groovekart", "GK-CG", STORE_LINES, 12300)
    ok, _ = env["order"]("in-house", "INH-CG", [{"slug": "x", "name": "X", "qty": 1,
                                                 "unit_cents": 100, "line_cents": 100}], 100)
    r = env["c"].post("/api/portal/tok/caregiver-pay", json={"order_id": gk})
    assert r.status_code == 409 and "store checkout" in r.get_json()["error"]
    assert seen["stripe"] == 0
    r = env["c"].post("/api/portal/tok/caregiver-pay", json={"order_id": ok})
    assert r.status_code == 200 and seen["stripe"] == 1      # the guard is store-only


def test_caregiver_block_fallback_query_skips_store_orders():
    """Force the block's first orders query to fail, so its fallback query runs."""
    from dashboard import portal_view as PV, household as HH
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    HH.init_household_tables(c)
    c.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, email TEXT, total_cents INTEGER, "
              "invoice_token TEXT, items_json TEXT, pay_status TEXT, status TEXT, source TEXT)")
    c.execute("INSERT INTO orders VALUES (1,'m@x.com',5000,'t1','[]','','new','groovekart')")
    c.execute("INSERT INTO orders VALUES (2,'m@x.com',700,'t2','[]','','new','in-house')")
    # Rae approved the in-house invoice (Glen, 2026-12-21).
    from dashboard import invoice_approval as _ia
    for _c in ("rae_approved_fp",) + _ia.APPROVAL_COLUMNS[5:]:   # read by the block
        c.execute(f"ALTER TABLE orders ADD COLUMN {_c} "
                  f"{'TEXT' if _c == 'rae_approved_fp' else 'INTEGER'}")
    _o2 = dict(c.execute("SELECT * FROM orders WHERE id=2").fetchone())
    c.execute("UPDATE orders SET rae_approved_fp=? WHERE id=2", (_ia.fingerprint(_o2),))
    HH.add_member(c, "p@x.com", "m@x.com", relationship="partner")
    HH.set_pay_consent(c, "p@x.com", "m@x.com", 1, share_scope="amount_only")

    class FailFirstOrdersQuery:
        def __init__(self, cx):
            self.cx, self.failed = cx, False

        def execute(self, sql, *a):
            if "FROM orders" in sql and not self.failed:
                self.failed = True
                raise sqlite3.OperationalError("forced: first orders query")
            return self.cx.execute(sql, *a)

        def __getattr__(self, name):
            return getattr(self.cx, name)

    proxy = FailFirstOrdersQuery(c)
    block = PV._caregiver_pay_block(proxy, "p@x.com", True)
    assert proxy.failed, "the first query never ran, so the fallback was not exercised"
    assert [o["order_id"] for o in block["orders"]] == [2]


def test_portal_reorder_list_never_shows_a_store_order_as_money_to_pay(client):
    from tests.test_portal_reorder_module import _seed_portal, _seed_order as _seed
    c, appmod = client
    email = "storebuyer@example.com"
    tok = _seed_portal(appmod, email)
    _seed(appmod, source="in-house", email=email, slugs_qty=[("nous-energy", 1)],
          status="done", external_ref="INH-HIST")
    _seed(appmod, source="groovekart", email=email, slugs_qty=[("nous-energy", 2)],
          status="new", external_ref="GK-OPEN")
    appmod._migrate_orders_portal_published()
    with sqlite3.connect(appmod.LOG_DB) as cx:
        cx.execute("UPDATE orders SET pay_status='paid' WHERE external_ref='INH-HIST'")
        cx.execute("UPDATE orders SET portal_published=1, pay_status='unpaid', "
                   "invoice_token='gk-token' WHERE external_ref='GK-OPEN'")
        cx.commit()
    rows = c.get(f"/api/portal/{tok}").get_json()["reorder"]
    assert any(r["slug"] == "nous-energy" for r in rows)     # the row exists
    assert all("current_invoice" not in r for r in rows)


@needs_node
def test_page_payments_card_for_a_cancelled_order_shows_no_balance_due():
    names = ("esc", "row", "renderPayments")
    body = """
      STORE.money = c => '$' + (Number(c||0)/100).toFixed(2);
      STORE.ORDER = %s;
      renderPayments();
      return STORE.ELS['payments-list'].innerHTML;"""
    cancelled = {"status": "cancelled", "no_amount_due": True, "balance_due_cents": 3000,
                 "payments": [{"kind": "payment", "date": "2026-12-01", "method": "Check",
                               "amount_cents": 1000}]}
    html = _scoped(INVOICE, names, body % json.dumps(cancelled))
    assert "$10.00" in html and "Balance due" not in html
    html = _scoped(INVOICE, names, body % json.dumps(dict(cancelled, status="new",
                                                           no_amount_due=False)))
    assert "Balance due" in html and "$30.00" in html          # non-store unchanged


@needs_node
@pytest.mark.parametrize("kind", ["store", "cancelled"])
def test_page_pay_block_from_the_real_summary(env, kind):
    """The server's own summary, fed to the page's setupPay: no pay card to use."""
    if kind == "store":
        _oid, tok = env["order"]("groovekart", "GK-PB", STORE_LINES, 12300)
    else:
        oid, tok = env["order"]("in-house", "INH-PB", [{"slug": "x", "name": "X", "qty": 2,
                                                        "unit_cents": 2000, "line_cents": 4000}],
                                4000, status="cancelled", pay_status="paid")
        env["OP"].add_payment(env["cx"], oid, 1000, "Check", source="manual")
        env["cx"].commit()
    order = _invoice(env, tok)
    out = _scoped(INVOICE, ("esc", "setupPay"), """
      STORE.money = c => '$' + (Number(c||0)/100).toFixed(2);
      STORE.document = {querySelectorAll: () => [], querySelector: () => ({})};
      STORE.curMethod = 'card'; STORE.PAY_GEN = 0; STORE.ORDER = %s;
      setupPay();
      const E = STORE.ELS;
      return {card: E['pay-card'].style.display, notice: (E['pay-notice']||{}).innerHTML || '',
              btn: (E['pay-btn']||{}).textContent || '', due: (E['pay-due']||{}).innerHTML || ''};"""
                  % json.dumps(order))
    assert "Pay $" not in out["btn"] and "Amount due" not in out["due"]
    if kind == "store":
        assert PHRASE in out["notice"]
    else:
        assert out["card"] == "none"


def _editor_load(order, bal):
    names = ("esc", "lineQty", "balanceText", "renderPayments", "loadOrderForEdit")
    return _scoped(EDITOR, names, """
      const order = %s;
      STORE.fetch = async () => ({status: 200, json: async () => ({data: [order]})});
      await loadOrderForEdit(order.id);
      renderPayments([], %s);
      return {lines: STORE.LINES, source: STORE.INV_SOURCE,
              send: STORE.ELS['send-inv-btn'].style.display,
              balance: STORE.ELS['pay-balance'].textContent};""" % (
        json.dumps(order), json.dumps(bal)))


BAL = {"paid_cents": 0, "refunded_cents": 0, "balance_cents": 12300}


@needs_node
def test_editor_loads_a_store_order():
    out = _editor_load({"id": 7, "source": "groovekart", "status": "new",
                        "items": STORE_LINES}, BAL)
    assert [l["qty"] for l in out["lines"]] == [3, 1]
    assert out["source"] == "groovekart"
    assert out["send"] == "none"
    assert PHRASE in out["balance"] and "Balance $" not in out["balance"]


@needs_node
def test_editor_loads_a_non_store_order_unchanged():
    out = _editor_load({"id": 8, "source": "in-house", "status": "new",
                        "items": [{"slug": "x", "name": "X", "qty": 2, "unit_cents": 2000},
                                  {"slug": "y", "name": "Y"}]}, BAL)
    assert [l["qty"] for l in out["lines"]] == [2, 1]
    assert out["send"] == "inline-block" and out["balance"].endswith("Balance $123.00")


@needs_node
def test_board_card_and_shipment_group_show_store_quantities():
    names = ("esc", "lineQty", "cardHtml", "shipmentCardHtml")
    out = _scoped(BOARD, names, """
      const o = {id: 5, source: 'groovekart', status: 'new', items: %s, total_cents: 12300};
      return {card: cardHtml(o), group: shipmentCardHtml(9, [o])};""" % json.dumps(STORE_LINES))
    for html in (out["card"], out["group"]):
        assert "3x Neuro Magnesium" in html and "1x Lymph Flow" in html


# ── money-6a, 2 Dec: a cancelled store order never says "charged"; no $0 shipping ──

def test_cancelled_store_order_says_cancelled_not_charged(env):
    # pay_status paid keeps the link open, as for the in-house cancelled case above.
    _oid, tok = env["order"]("groovekart", "GK-C1", STORE_LINES, 12300,
                             status="cancelled", pay_status="paid")
    o = _invoice(env, tok)
    assert o["store_charged"] == "Order cancelled"
    assert o["no_amount_due"] is True and o["payable"] is False


def test_store_invoice_hides_a_zero_shipping_line_only(env):
    _oid, tok = env["order"]("groovekart", "GK-S1", STORE_LINES, 12300)
    assert _invoice(env, tok)["hide_shipping"] is True
    _oid2, tok2 = env["order"]("in-house", "INH-S1", [{"name": "X", "slug": "x", "qty": 1,
                                                       "unit_cents": 1000}], 1000)
    assert _invoice(env, tok2)["hide_shipping"] is False


def test_pdf_keeps_the_shipping_row_when_not_hidden(monkeypatch):
    texts = _spy(monkeypatch)
    P.render_invoice_pdf(_summary())
    assert "Shipping" in texts


@needs_node
def test_page_store_order_has_no_shipping_row():
    html = _print_html(_summary(store_charged=PHRASE, no_amount_due=True, hide_shipping=True))
    assert "Shipping" not in html
    assert "Shipping" in _print_html(_summary(no_amount_due=False, store_charged=None))


@needs_node
def test_board_and_editor_say_order_cancelled_for_a_cancelled_store_order():
    out = _node(_board_fns("ledgerHtml") + """
      console.log(JSON.stringify([ledgerHtml({status:'cancelled', source:'groovekart',
        ledger_paid_cents:0, ledger_balance_cents:12300})]));""")
    assert "Order cancelled" in out[0] and "Charged" not in out[0]
    out = _node(_fn(EDITOR, "balanceText") + """
      const b = {paid_cents:0, refunded_cents:0, balance_cents:12300};
      console.log(JSON.stringify([balanceText(b,'groovekart','cancelled')]));""")
    assert "Order cancelled" in out[0] and "Charged" not in out[0]


def test_a_cancelled_store_order_is_refused_as_cancelled_not_charged():
    import app as appmod
    msg = appmod._invoice_payment_refusal({"source": "groovekart", "status": "cancelled"})
    assert "cancelled" in msg and "charged" not in msg
    assert "charged" in appmod._invoice_payment_refusal({"source": "groovekart", "status": "new"})


def test_pdf_cancelled_store_order_says_cancelled(monkeypatch):
    texts = _spy(monkeypatch)
    P.render_invoice_pdf(_summary(status="cancelled", store_charged="Order cancelled",
                                  no_amount_due=True, hide_shipping=True, zelle_pay=None))
    assert "Order cancelled" in texts and PHRASE not in texts and "Balance due" not in texts


def _totals_html(order):
    js = ("const els = {};\n"
          "const $ = id => els[id] || (els[id] = {style:{}, textContent:'', innerHTML:''});\n"
          "const money = c => '$' + ((Number(c)||0)/100).toFixed(2);\n"
          "const document = { querySelectorAll: () => [] };\n"
          + "\n".join(_fn(INVOICE, n) for n in ("row", "allUnpriced", "totalSavings", "renderTotals"))
          + "\nconst ORDER = %s;\nrenderTotals();\nconsole.log(JSON.stringify(els['totals'].innerHTML));"
          % json.dumps(order))
    r = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_on_screen_totals_hide_a_store_zero_shipping_row_only():
    base = {"lines": [], "subtotal_cents": 0, "shipping_cents": 0, "total_cents": 12300}
    assert "Shipping" not in _totals_html(dict(base, hide_shipping=True))
    assert "Shipping" in _totals_html(dict(base, hide_shipping=False))
