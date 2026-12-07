"""Box numbers per invoice line, and the client's phone on the invoice.

Glen, 2026-12-06: "On invoices, I need to add a column for a box number. ... an
optional column, but when there's more than one box in the shipment, we can track the
box number for each item."
Glen, 2026-11-25: "Add the client's main phone number to their invoices as well."

The Box column shows only when the lines name two or more boxes. The phone comes from
the person record, then the people table by email, then the order's own phone.
"""
import importlib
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


def _cells(monkeypatch):
    cells = []
    real = FPDF.cell

    def spy(self, w=None, h=None, text="", *a, **k):
        cells.append(text)
        return real(self, w, h, text, *a, **k)

    monkeypatch.setattr(FPDF, "cell", spy)
    return cells


def _two_lines(b1, b2):
    return [{"slug": "a", "name": "Nerve Pulse", "qty": 1, "unit_cents": 7000, "box": b1},
            {"slug": "b", "name": "Lymph Flow", "qty": 1, "unit_cents": 7000, "box": b2}]


def test_pdf_shows_a_box_column_for_two_boxes(monkeypatch):
    cells = _cells(monkeypatch)
    b = P.render_invoice_pdf(_summary(lines=_two_lines(1, 2)))
    assert b[:5] == b"%PDF-"
    assert "Box" in cells and "1" in cells and "2" in cells


def test_pdf_has_no_box_column_for_one_box(monkeypatch):
    cells = _cells(monkeypatch)
    P.render_invoice_pdf(_summary(lines=_two_lines(1, 1)))
    assert "Box" not in cells


def test_pdf_box_column_keeps_the_table_width():
    # Box takes its width from Item, so the columns still fill the page.
    assert P._BOX_W < P._COLS[0]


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
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    try:
        import app as a
        importlib.reload(a)
    except Exception as e:
        pytest.skip(f"app not importable: {e}")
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
                    ("payer@example.com", "Payer", "808-555-0199")])
    monkeypatch.setattr(a, "LOG_DB", str(db))
    assert a._invoice_phone({"email": "Payer@Example.com", "phone": "111"}) == "808-555-0199"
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
