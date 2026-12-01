"""The invoice PDF says each capsule line's form and count (Glen, 2026-12-01).

His words, relayed by money-6a: "the invoice will show the form cello packs or bottles
and how many". A line's `format` is "refill" for a cello pack, otherwise a bottle.
"""
import pytest
from fpdf import FPDF

from dashboard import invoice_pdf as P
from tests.test_invoice_pdf_attached import _summary


@pytest.mark.parametrize("line,want", [
    ({"qty": 12, "format": "bottle", "refill_eligible": True}, "12 bottles"),
    ({"qty": 1, "format": "bottle", "refill_eligible": True}, "1 bottle"),
    ({"qty": 1, "format": "refill", "refill_eligible": True}, "1 cello pack"),
    ({"qty": 3, "format": "refill", "refill_eligible": True}, "3 cello packs"),
    ({"qty": 2, "refill_eligible": True}, "2 bottles"),            # no format: a bottle
    ({"qty": 1, "format": "bottle", "service": True}, "1"),        # a service
    ({"qty": 4, "format": "bottle", "refill_eligible": False}, "4"),  # a powder
])
def test_qty_label(line, want):
    assert P.qty_label(line) == want


def test_the_pdf_prints_the_form(monkeypatch):
    cells = []
    real = FPDF.cell

    def spy(self, w=None, h=None, text="", *a, **k):
        cells.append(text)
        return real(self, w, h, text, *a, **k)

    monkeypatch.setattr(FPDF, "cell", spy)
    lines = [{"slug": "nerve-pulse", "name": "Nerve Pulse", "qty": 12, "unit_cents": 7000,
              "format": "bottle", "refill_eligible": True},
             {"slug": "lymph-flow", "name": "Lymph Flow", "qty": 1, "unit_cents": 7000,
              "format": "refill", "refill_eligible": True}]
    b = P.render_invoice_pdf(_summary(lines=lines))
    assert b[:5] == b"%PDF-"
    assert "12 bottles" in cells and "1 cello pack" in cells


def test_the_columns_still_fill_the_page():
    assert sum(P._COLS) == 185


def test_a_long_label_shrinks_to_fit_its_cell(monkeypatch):
    seen = []
    real = FPDF.cell

    def spy(self, w=None, h=None, text="", *a, **k):
        if text.endswith("cello packs"):
            seen.append((w, self.get_string_width(text), self.c_margin))
        return real(self, w, h, text, *a, **k)

    monkeypatch.setattr(FPDF, "cell", spy)
    lines = [{"slug": "x", "name": "X", "qty": 100000, "unit_cents": 100,
              "format": "refill", "refill_eligible": True}]
    P.render_invoice_pdf(_summary(lines=lines))
    (w, tw, m), = seen
    assert tw <= w - 2 * m + 0.01
