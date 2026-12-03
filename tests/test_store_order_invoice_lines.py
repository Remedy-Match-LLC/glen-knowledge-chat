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
    try:
        app_module = importlib.import_module("app")
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"app not importable here: {e}")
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

    def order(source, ref, items, total, status="new", **kw):
        oid = O.upsert_order(c, source=source, external_ref=ref, email="t@example.com",
                             items=items, total_cents=total, status=status)
        kw.setdefault("status", status)   # upsert never regresses a status: set it
        c.execute("UPDATE orders SET " + ", ".join(f"{k}=?" for k in kw) + " WHERE id=?",
                  (*kw.values(), oid))
        c.commit()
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


def test_store_line_with_no_stock_qty_is_one(env):
    _oid, tok = env["order"]("groovekart", "GK-3", [{"name": "Old Line"}], 4500)
    assert _invoice(env, tok)["lines"][0]["qty"] == 1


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
    assert texts.count("$0.00") == 1 and texts[texts.index("$0.00") - 1] == "Shipping"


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
                 zelle_pay=None, store_charged=PHRASE, no_amount_due=True)
    P.render_invoice_pdf(o)
    assert "3" in texts and "Neuro Magnesium" in texts
    # No price, no amount, no subtotal. The one $0.00 left is the Shipping row.
    assert "Subtotal" not in texts
    assert texts.count("$0.00") == 1 and texts[texts.index("$0.00") - 1] == "Shipping"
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
    names = ("esc", "svcFirst", "allUnpriced", "totalSavings", "shipToText",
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


@_pytest.mark.parametrize("source,status,tracking,expect", [
    ("groovekart", "new", "", False),
    ("in-house", "delivered", "", False),
    ("in-house", "shipped", "", True),      # a partial shipment still owes the rest
    ("in-house", "done", "", False),
    ("in-house", "cancelled", "", False),
    ("in-house", "packing", "1Z999", True),
    ("in-house", "new", "", True),
    ("in-house", "packing", None, True),
])
def test_backorder_applies(source, status, tracking, expect):
    assert _o.backorder_applies(source, status, tracking) is expect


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
