"""Box numbers per invoice line, and the client's phone on the invoice.

Glen, 2026-12-06: "On invoices, I need to add a column for a box number. ... an
optional column, but when there's more than one box in the shipment, we can track the
box number for each item."
Glen, 2026-11-25: "Add the client's main phone number to their invoices as well."

The Box column shows only when the lines name two or more boxes. The phone comes from
the person record, then the people table by email, then the order's own phone.
"""
import importlib
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fpdf import FPDF

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from dashboard import client_invoice_lines as CIL  # noqa: E402
from dashboard import invoice_pdf as P  # noqa: E402
from dashboard.invoice_boxes import boxes_shown, clean_box  # noqa: E402
from tests.test_invoice_pdf_attached import _summary  # noqa: E402

INVOICE_HTML = (REPO / "static" / "invoice.html").read_text()
ORDER_HTML = (REPO / "static" / "order-new.html").read_text()


@pytest.mark.parametrize("value,want", [
    (1, 1), (2, 2), (99, 99), ("3", 3), (" 4 ", 4), (5.0, 5),
    (0, None), (100, None), (-1, None), ("", None), (None, None), ("two", None),
    (2.5, None), (True, None), ("1e2", None), ("-2", None),
])
def test_clean_box(value, want):
    assert clean_box(value) == want


def test_box_column_needs_two_different_boxes():
    assert not boxes_shown([])
    assert not boxes_shown([{"box": 1}, {"box": 1}, {}])
    assert not boxes_shown([{"box": 2}])
    assert boxes_shown([{"box": 1}, {"box": 2}])
    assert boxes_shown([{"box": 1}, {}, {"box": "2"}])
    assert not boxes_shown([{"box": 1}, {"box": 0}, {"box": "x"}])


def _known(slug):
    return True


def test_client_edit_keeps_the_owner_box_and_cannot_set_one():
    stored = [{"slug": "a", "qty": 1, "box": 1}, {"slug": "b", "qty": 1, "box": 2}]
    posted = [{"slug": "a", "qty": 3, "i": 0, "box": 7},
              {"slug": "b", "qty": 1, "i": 1},
              {"slug": "c", "qty": 1, "box": 5}]
    out = CIL.rebuild(posted, stored, known=_known)
    assert [l.get("box") for l in out] == [1, 2, None]


def _cells(monkeypatch, widths=None):
    cells = []
    real = FPDF.cell

    def spy(self, w=None, h=None, text="", *a, **k):
        cells.append(text)
        if widths is not None:
            widths.append((w, text, self.get_y()))
        return real(self, w, h, text, *a, **k)

    monkeypatch.setattr(FPDF, "cell", spy)
    return cells


def _two_lines(b1, b2):
    return [{"slug": "a", "name": "Nerve Pulse", "qty": 1, "unit_cents": 7000, "box": b1},
            {"slug": "b", "name": "Lymph Flow", "qty": 1, "unit_cents": 7000, "box": b2}]


def test_pdf_shows_a_box_column_for_two_boxes(monkeypatch):
    widths = []
    _cells(monkeypatch, widths)
    b = P.render_invoice_pdf(_summary(lines=_two_lines(3, 7)))
    assert b[:5] == b"%PDF-"
    # The Box cells, in order: the header, then each line's own box.
    assert [t for w, t, _ in widths if w == P._BOX_W] == ["Box", "3", "7"]


def test_pdf_box_column_blank_for_an_unboxed_line(monkeypatch):
    widths = []
    _cells(monkeypatch, widths)
    lines = _two_lines(1, 2) + [{"slug": "c", "name": "C", "qty": 1, "unit_cents": 100}]
    P.render_invoice_pdf(_summary(lines=lines))
    assert [t for w, t, _ in widths if w == P._BOX_W] == ["Box", "1", "2", ""]


def test_pdf_multi_box_long_names_across_pages(monkeypatch):
    widths = []
    _cells(monkeypatch, widths)
    long = "Very Long Product Name That Must Wrap Within The Narrower Item Column " * 2
    lines = [{"slug": f"s{i}", "name": long + str(i), "qty": 1, "unit_cents": 100,
              "box": 1 + i % 3} for i in range(40)]
    b = P.render_invoice_pdf(_summary(lines=lines))
    assert b[:5] == b"%PDF-"
    boxes = [t for w, t, _ in widths if w == P._BOX_W]
    # One header per page, and every line's box in order.
    assert [t for t in boxes if t != "Box"] == [str(1 + i % 3) for i in range(40)]
    assert boxes.count("Box") >= 2


def test_pdf_has_no_box_column_for_one_box(monkeypatch):
    cells = _cells(monkeypatch)
    P.render_invoice_pdf(_summary(lines=_two_lines(1, 1)))
    assert "Box" not in cells


def test_pdf_box_column_keeps_the_table_width(monkeypatch):
    # Box takes its width from Item, so the header row still sums to the page width.
    widths = []
    _cells(monkeypatch, widths)
    P.render_invoice_pdf(_summary(lines=_two_lines(1, 2)))
    heads = ["Box", "Item", "Value", "Regular", "Price", "Qty", "Amount"]
    y = next(yy for w, t, yy in widths if t == "Box")
    row = [(w, t) for w, t, yy in widths if yy == y and t in heads]
    assert [t for _, t in row] == heads
    assert abs(sum(w for w, _ in row) - sum(P._COLS)) < 0.01


def test_pdf_prints_the_phone_only_when_on_file(monkeypatch):
    cells = _cells(monkeypatch)
    P.render_invoice_pdf(_summary(phone="(808) 555-0101"))
    assert "(808) 555-0101" in cells
    cells.clear()
    P.render_invoice_pdf(_summary(phone=""))
    assert not any("555" in str(c) for c in cells)


def test_pages_carry_box_and_phone():
    assert "box:l.box" in INVOICE_HTML                 # linesFromOrder keeps it
    assert "PRINT_HEADER(\"Invoice\", o.name, o.phone)" in INVOICE_HTML
    assert "ORDER.phone" in INVOICE_HTML
    assert "b.box=bx" in ORDER_HTML                     # the builder sends it
    assert "box:l.box||\"\"" in ORDER_HTML              # edit mode loads it


def _js_fn(html, name):
    start = html.index("function " + name + "(")
    depth, i = 0, html.index("{", start)
    while True:
        if html[i] == "{":
            depth += 1
        elif html[i] == "}":
            depth -= 1
            if depth == 0:
                return html[start:i + 1]
        i += 1


def test_invoice_page_box_rule_matches_the_server():
    js = (_js_fn(INVOICE_HTML, "boxNum") + "\n" + _js_fn(INVOICE_HTML, "boxesShown") + "\n"
          "const cases = [[[{box:1},{box:2}], true], [[{box:1},{box:1},{}], false],"
          " [[{box:'2'},{box:3}], true], [[{box:0},{box:100}], false], [[], false]];\n"
          "for (const [l, want] of cases) if (boxesShown(l) !== want)"
          " { console.log('FAIL', JSON.stringify(l)); process.exit(1); }\n")
    try:
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        pytest.skip("node not installed")
    assert r.returncode == 0, r.stdout + r.stderr


def _app(tmp_path, monkeypatch):
    # No skip on an import failure: a broken app must fail these tests (review round 2).
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as a
    importlib.reload(a)
    return a


def test_priced_line_keeps_a_valid_box(tmp_path, monkeypatch):
    a = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(a, "_get_product", lambda slug: {
        "slug": slug, "name": slug.title(), "price_cents": 6997} if slug in ("a", "b") else None)
    priced = a._price_inhouse_invoice(
        [{"slug": "a", "qty": 1, "box": "2"}, {"slug": "b", "qty": 1, "box": 300}],
        email="", pickup=True, ship=None)
    recs = priced["items_rec"]
    assert recs[0]["box"] == 2
    assert "box" not in recs[1]
    # Edit Invoice reloads it from the stored lines.
    assert a._lines_from_items(recs)[0]["box"] == 2
    # The customer view carries it.
    monkeypatch.setattr(a, "_capsule_formats_ok", lambda p: False)
    assert a._invoice_line_view(recs[0])["box"] == 2
    assert "box" not in a._invoice_line_view(recs[1])


def _people_db(path, rows):
    cx = sqlite3.connect(path)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, name TEXT, phone TEXT)")
    cx.executemany("INSERT INTO people (email, name, phone) VALUES (?,?,?)", rows)
    cx.commit()
    cx.close()


def test_phone_comes_from_people_then_the_order(tmp_path, monkeypatch):
    a = _app(tmp_path, monkeypatch)
    db = tmp_path / "people.db"
    _people_db(db, [("payer@example.com", "Payer", ""),
                    ("payer@example.com", "Payer", "808-555-0199"),
                    ("payer@example.com", "Payer", " 808-555-0199 "),
                    ("house@example.com", "Parent", "808-555-0001"),
                    ("house@example.com", "Child", "808-555-0002")])
    monkeypatch.setattr(a, "LOG_DB", str(db))
    assert a._invoice_phone({"email": "Payer@Example.com", "phone": "111"}) == "808-555-0199"
    # A shared household email with two different phones: neither is guessed.
    assert a._invoice_phone({"email": "house@example.com", "phone": "444"}) == "444"
    assert a._invoice_phone({"email": "house@example.com"}) == ""
    # No phone on the person record: the order's own phone.
    assert a._invoice_phone({"email": "none@example.com", "phone": " 222 "}) == "222"
    # Nothing on file: left out.
    assert a._invoice_phone({"email": "none@example.com"}) == ""


def test_phone_lookup_failure_never_breaks_the_invoice(tmp_path, monkeypatch):
    a = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(a, "LOG_DB", str(tmp_path / "missing-dir" / "x.db"))
    assert a._invoice_phone({"email": "x@example.com", "phone": "333"}) == "333"


def test_invoice_summary_sends_the_phone(tmp_path, monkeypatch):
    a = _app(tmp_path, monkeypatch)
    monkeypatch.setattr(a, "_invoice_phone", lambda order: "808-555-0142")
    s = a._invoice_summary({"id": 1, "email": "x@example.com", "status": "proposed",
                            "items": [], "total_cents": 0})
    assert s["phone"] == "808-555-0142"


def test_linked_person_phone_wins_and_never_falls_to_the_email(tmp_path, monkeypatch):
    a = _app(tmp_path, monkeypatch)
    db = tmp_path / "people.db"
    _people_db(db, [("house@example.com", "Other", "808-555-0002")])
    monkeypatch.setattr(a, "LOG_DB", str(db))
    from dashboard import customers as cust
    phones = {7: "808-555-0007", 8: ""}
    monkeypatch.setattr(cust, "get_person", lambda cx, pid: {"phone": phones.get(pid, "")})
    assert a._invoice_phone({"person_id": 7, "email": "house@example.com"}) == "808-555-0007"
    # The linked record has no phone: the order's own, never another record on the email.
    assert a._invoice_phone({"person_id": 8, "email": "house@example.com", "phone": "555"}) == "555"
    assert a._invoice_phone({"person_id": 8, "email": "house@example.com"}) == ""


def test_printed_header_shows_a_phone_without_a_name():
    js = (_js_fn(INVOICE_HTML, "esc") + "\n"
          + INVOICE_HTML[INVOICE_HTML.index("const PRINT_HEADER"):
                         INVOICE_HTML.index("function buildInvoicePrintHtml")]
          + "\nconst a = PRINT_HEADER('Invoice', '', '808-555-0101');"
          + "\nconst b = PRINT_HEADER('Invoice', 'N', '');"
          + "\nif (!a.includes('808-555-0101') || b.includes('pd-title-ph')) process.exit(1);")
    try:
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        pytest.skip("node not installed")
    assert r.returncode == 0, r.stdout + r.stderr


# Round 1: two re-pricing routes rebuilt lines from slug, qty and price only, so a
# box was erased. The client's membership choice and the owner's grant keep it.
from tests.test_grant_member_access import _seed_order, _spy_pricer, env  # noqa: E402,F401

BOXED = [{"slug": "fiber-cleanse", "name": "Fiber Cleanse", "qty": 1, "unit_cents": 6997,
          "box": 1},
         {"slug": "lymph-flow", "name": "Lymph Flow", "qty": 2, "unit_cents": 6997, "box": 2}]


def test_grant_member_access_keeps_boxes(env, monkeypatch):
    appmod, db, O = env
    oid = _seed_order(appmod, db, O, items=BOXED)
    captured = {}
    _spy_pricer(appmod, monkeypatch, captured)
    r = appmod.app.test_client().post(f"/api/orders/{oid}/grant-member-access", json={})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert {l["slug"]: l.get("box") for l in captured["lines"]} == {
        "fiber-cleanse": 1, "lymph-flow": 2}


def test_client_membership_toggle_keeps_boxes(env, monkeypatch):
    appmod, db, O = env
    items = BOXED + [{"slug": "membership:month", "name": "Membership", "qty": 1,
                      "unit_cents": 0, "kind": "membership"}]
    oid = _seed_order(appmod, db, O, items=items)
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        order = O.get_order(cx, oid)
    from dashboard import invoice_approval as _ia
    order["rae_approved_fp"] = _ia.fingerprint(order)   # Rae approved it (2026-12-21)
    monkeypatch.setattr(appmod, "_invoice_order_for_token", lambda _t: order)
    calls = []
    real = appmod._reprice_and_persist_invoice

    def spy(cx, order_, lines_in, **k):
        calls.append([dict(l) for l in lines_in])
        return real(cx, order_, lines_in, **k)

    # The persisting re-price, not the membership offer preview that follows it.
    monkeypatch.setattr(appmod, "_reprice_and_persist_invoice", spy)
    r = appmod.app.test_client().post("/api/invoice/tok/membership", json={"action": "remove"})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert len(calls) == 1
    assert {l["slug"]: l.get("box") for l in calls[0]} == {"fiber-cleanse": 1, "lymph-flow": 2}
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        saved = O.get_order(cx, oid)["items"]
    assert {l["slug"]: l.get("box") for l in saved} == {"fiber-cleanse": 1, "lymph-flow": 2}


# Round 3: run the page code itself, not substrings of it.
def _node(js):
    try:
        r = subprocess.run(["node", "-e", js], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        pytest.skip("node not installed")
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout


def _print_js():
    names = ("esc", "boxNum", "boxesShown", "svcFirst", "allUnpriced", "totalSavings",
             "shipToText", "zellePrintLine", "buildInvoicePrintHtml")
    head = INVOICE_HTML[INVOICE_HTML.index("const PRINT_HEADER"):
                        INVOICE_HTML.index("function buildInvoicePrintHtml")]
    money = "const money = c => '$' + (Number(c || 0) / 100).toFixed(2);\n"
    return money + "\n".join(_js_fn(INVOICE_HTML, n) for n in names) + "\n" + head


def test_printed_invoice_box_column_lines_up():
    out = _node(_print_js() + """
const lines = [{slug:'a', name:'A', qty:1, unit_cents:100, box:2, note:'take daily'},
               {slug:'b', name:'B', qty:1, unit_cents:100, box:'<b>1</b>'},
               {slug:'c', name:'C', qty:1, unit_cents:100, box:3}];
const multi = buildInvoicePrintHtml({lines, name:'N', phone:'<i>808</i>', total_cents:300});
const one = buildInvoicePrintHtml({lines:[{slug:'a', name:'A', qty:1, unit_cents:100, box:1}],
                                   name:'N', total_cents:100});
console.log(JSON.stringify({multi, one}));""")
    import json
    d = json.loads(out)
    multi, one = d["multi"], d["one"]
    assert "<th>Box</th>" in multi and "<th>Box</th>" not in one
    assert "<td>2</td><td>A</td>" in multi and "<td>3</td><td>C</td>" in multi
    assert "<b>1</b>" not in multi and "<td></td><td>B</td>" in multi   # a bad box is blank
    assert 'colspan="7"' in multi and 'colspan="7"' not in one
    assert "<i>808</i>" not in multi and "&lt;i&gt;808&lt;/i&gt;" in multi


def test_on_screen_lines_show_box_only_for_several():
    js = ("const esc = " + _js_fn(INVOICE_HTML, "esc").replace("function esc", "function")
          + ";\n" + _js_fn(INVOICE_HTML, "boxNum") + "\n" + _js_fn(INVOICE_HTML, "boxesShown")
          + "\n" + _js_fn(INVOICE_HTML, "svcFirst") + "\n" + _js_fn(INVOICE_HTML, "svcAnchor")
          + "\nconst money = c => '$' + (c/100).toFixed(2);\n"
          + "const els = {}; const $ = id => (els[id] = els[id] || {style:{}, innerHTML:''});\n"
          + "let ORDER = {editable:false}, LINES;\n"
          + _js_fn(INVOICE_HTML, "renderLines")
          + "\nLINES=[{name:'A',qty:1,unit_cents:1,box:1},{name:'B',qty:1,unit_cents:1,box:2}];"
          + "renderLines(); const a = $('lines').innerHTML;"
          + "LINES=[{name:'A',qty:1,unit_cents:1,box:1},{name:'B',qty:1,unit_cents:1,box:1}];"
          + "renderLines(); const b = $('lines').innerHTML;"
          + "console.log(JSON.stringify([a, b]));")
    import json
    a, b = json.loads(_node(js))
    assert a.count('class="bx"') == 2 and "Box 1" in a and "Box 2" in a
    assert 'class="bx"' not in b


def test_order_builder_sends_and_edits_the_box():
    js = (_js_fn(ORDER_HTML, "boxNum") + "\n" + _js_fn(ORDER_HTML, "linesPayload") + "\n"
          + "let checkDirty = () => {};\n" + _js_fn(ORDER_HTML, "setBox") + "\n"
          + "let LINES = [{slug:'a', qty:1, box:''}, {slug:'b', qty:1, box:''}];\n"
          + "setBox(0, '4'); setBox(1, '120');\n"
          + "console.log(JSON.stringify([LINES.map(l => l.box), linesPayload()]));")
    import json
    boxes, payload = json.loads(_node(js))
    assert boxes == [4, ""]
    assert payload[0]["box"] == 4 and "box" not in payload[1]


def test_order_builder_column_widths_follow_the_box_column():
    # Box is column 8, so the wide Note rule must point at column 9.
    heads = re.findall(r"<th[^>]*>([^<]*)</th>",
                       ORDER_HTML[ORDER_HTML.index('<table class="lines">'):
                                  ORDER_HTML.index("</tr></thead>")])
    assert heads.index("Box") == 7 and heads[8].startswith("Note")
    assert "td:nth-child(9) { min-width:310px; }" in ORDER_HTML


def test_biofield_merges_keep_the_box():
    from dashboard import biofield_invoice as BI
    existing = [{"slug": "kept-one", "qty": 1, "box": 2}]
    merged = BI.merge_manual_invoice_lines([{"slug": "new-one", "qty": 1}], existing)
    assert {l["slug"]: l.get("box") for l in merged}["kept-one"] == 2
    merged = BI.merge_household_lines([{"slug": "new-one", "qty": 1}], existing, "Tag")
    assert {l["slug"]: l.get("box") for l in merged}["kept-one"] == 2


def test_pdf_names_print_right_of_the_box_column(monkeypatch):
    seen = []
    real_mc = FPDF.multi_cell

    def spy(self, w=None, h=None, text="", *a, **k):
        # The real draw moves right after it; the dry run that measures wrapping does not.
        if text in ("Nerve Pulse", "Lymph Flow") and k.get("new_x") == "RIGHT":
            seen.append((self.get_x(), w))
        return real_mc(self, w, h, text, *a, **k)

    monkeypatch.setattr(FPDF, "multi_cell", spy)
    P.render_invoice_pdf(_summary(lines=_two_lines(1, 2)))
    assert len(seen) == 2
    for x, w in seen:
        assert abs(x - (15 + P._BOX_W)) < 0.01      # left margin 15, then the Box cell
        assert abs(w - (P._COLS[0] - P._BOX_W)) < 0.01
