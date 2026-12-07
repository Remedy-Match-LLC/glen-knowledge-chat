"""The formal invoice as a PDF, attached to the invoice email.

Glen, 2026-11-04: the invoice email carried only a link, and the link opens the
pay-and-adjust page. The formal invoice appeared only behind "Save Invoice as PDF".
This draws the same document as buildInvoicePrintHtml() in static/invoice.html, from
the same customer-safe summary the page reads (app._invoice_summary_with_ledger).

Headings are title case, not the print view's capitals: Glen's no-caps rule.
Noto Serif (dashboard/fonts, SIL Open Font License) carries the ʻokina and the minus
sign, which the PDF core fonts cannot.
"""
from __future__ import annotations

import functools
import os
import re
from datetime import date

from dashboard.invoice_boxes import boxes_shown, clean_box
from dashboard.orders import line_qty

_HERE = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(_HERE, "fonts")
LOGO = os.path.join(os.path.dirname(_HERE), "static", "favicon.png")

GREEN = (0x3a, 0x5a, 0x40)
GOLD = (0xb8, 0x90, 0x2f)
INK = (0x1b, 0x1b, 0x1b)
GREY = (0x8a, 0x8a, 0x8a)
ANCHOR = (0x9a, 0x9a, 0x9a)
RULE = (0xec, 0xec, 0xec)
NOTE = (0x5b, 0x56, 0x70)
FOOT = (0x55, 0x55, 0x55)

# Item, Value, Regular, Price, Qty, Amount, in mm across a Letter page's 7.3in body.
# Qty is wide enough for "12 cello packs" (Glen, 2026-12-01).
_COLS = (64, 22, 22, 22, 27, 28)
_BOX_W = 12   # the Box column, taken from Item when an invoice ships in several boxes


# Symbols Noto Serif lacks would vanish from the PDF (review round 3), so they become
# words. Anything else outside the font, such as emoji, is dropped.
_SWAP = {"→": "to", "←": "from", "≤": "at most", "≥": "at least", "✓": "yes",
         "✔": "yes", "×": "x", "≈": "about"}


@functools.lru_cache(maxsize=1)
def _glyphs():
    from fontTools.ttLib import TTFont
    return frozenset(TTFont(os.path.join(FONT_DIR, "NotoSerif-Regular.ttf")).getBestCmap())


def clean(text) -> str:
    t = "".join(f" {_SWAP[ch]} " if ch in _SWAP else ch for ch in str(text or ""))
    have = _glyphs()
    t = "".join(ch for ch in t if ch in "\n\t" or ord(ch) in have)
    return re.sub(r"[ \t]{2,}", " ", t).strip(" ")


def money(cents) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def invoice_date(created_at) -> str:
    """The invoice's own date, never today's: same rule as the print view."""
    ymd = str(created_at or "")[:10]
    try:
        d = date.fromisoformat(ymd)
    except ValueError:
        d = date.today()
    return f"{d:%b} {d.day}, {d.year}"


def qty_label(l) -> str:
    """The Qty cell. A capsule product says its form and count, "12 bottles" or
    "1 cello pack" (Glen, 2026-12-01: "the invoice will show the form cello packs or
    bottles and how many"). Anything else, such as a service or a powder, is a number."""
    qty = line_qty(l, 0)
    if not l.get("refill_eligible"):
        return str(qty)
    unit = "cello pack" if l.get("format") == "refill" else "bottle"
    return f"{qty} {unit}" + ("" if qty == 1 else "s")


def svc_first(lines):
    """Service-fee lines first; otherwise the original order."""
    return [l for l in lines if l.get("service")] + [l for l in lines if not l.get("service")]


def total_savings(lines) -> int:
    return sum((int(l["srp_cents"]) - int(l.get("unit_cents") or 0)) * int(l.get("qty") or 0)
               for l in lines
               if l.get("srp_cents") and int(l["srp_cents"]) > int(l.get("unit_cents") or 0))


def no_amount_due(o) -> bool:
    """A store order (charged at the store checkout) or a cancelled order: the invoice
    shows no balance due and no way to pay (2026-12-02)."""
    return bool(o.get("no_amount_due") or o.get("store_charged")
                or o.get("status") == "cancelled")


def unpriced(lines) -> bool:
    """Every line lacks a stored price (a GrooveKart order): a $0.00 subtotal would
    contradict the total, so the subtotal row is left out."""
    return bool(lines) and all(l.get("no_price") for l in lines)


def totals_rows(o):
    """(label, amount text, style) in the order the print view shows them."""
    rows = ([] if unpriced(o.get("lines") or [])
            else [("Subtotal", money(o.get("subtotal_cents")), "")])
    if o.get("discount_cents"):
        rows.append(("Discount", "−" + money(o["discount_cents"]), ""))
    adj = int(o.get("adjustment_cents") or 0)
    if adj:
        rows.append(("Adjustment", ("−" if adj < 0 else "+") + money(abs(adj)), ""))
    if not o.get("hide_shipping"):
        rows.append(("Shipping", money(o.get("shipping_cents")), ""))
    if o.get("get_cents"):
        rows.append(("Hawaiʻi GET (absorbed)", money(o["get_cents"]), ""))
    if o.get("points_redeemed_cents"):
        rows.append(("Points", "−" + money(o["points_redeemed_cents"]), ""))
    if o.get("ship_credit_applied_cents"):
        rows.append(("Shipping credit", "−" + money(o["ship_credit_applied_cents"]), ""))
    rows.append(("Total", money(o.get("total_cents")), "grand"))
    for p in o.get("payments") or []:
        refund = p.get("kind") == "refund"
        label = ("Refund" if refund else "Paid") + (f" · {p['method']}" if p.get("method") else "")
        rows.append((label, ("−" if refund else "") + money(p.get("amount_cents")), ""))
    if int(o.get("balance_due_cents") or 0) > 0 and not no_amount_due(o):
        rows.append(("Balance due", money(o["balance_due_cents"]), "grand"))
    saved = total_savings(o.get("lines") or [])
    if saved > 0:
        rows.append(("You save", money(saved), "save"))
    return rows


def filename(o) -> str:
    ref = "".join(ch for ch in str(o.get("external_ref") or "invoice") if ch.isalnum() or ch in "-_")
    kind = "receipt" if o.get("pay_status") == "paid" else "invoice"
    return f"Remedy-Match-{kind}-{ref or 'invoice'}.pdf"


def render_invoice_pdf(o) -> bytes:
    """The formal invoice for one order summary, as PDF bytes."""
    from fpdf import FPDF

    pdf = FPDF(format="Letter", unit="mm")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(True, margin=15)
    pdf.add_font("Noto", "", os.path.join(FONT_DIR, "NotoSerif-Regular.ttf"))
    pdf.add_font("Noto", "B", os.path.join(FONT_DIR, "NotoSerif-Bold.ttf"))
    pdf.add_font("Noto", "I", os.path.join(FONT_DIR, "NotoSerif-Italic.ttf"))
    pdf.add_page()
    left, width = pdf.l_margin, pdf.epw

    # Header: logo, business, then "Invoice" and who it is for on the right.
    top = pdf.get_y()
    if os.path.exists(LOGO):
        pdf.image(LOGO, x=left, y=top, w=20, h=20)
    pdf.set_xy(left + 24, top + 2)
    pdf.set_font("Noto", "B", 14)
    pdf.set_text_color(*GREEN)
    pdf.cell(80, 7, "Remedy Match LLC")
    pdf.set_font("Noto", "", 8.5)
    pdf.set_text_color(0x44, 0x44, 0x44)
    pdf.set_xy(left + 24, top + 10)
    pdf.cell(80, 4.5, "351 Wailuku Drive, Hilo, Hawaiʻi 96720")
    pdf.set_xy(left + 24, top + 14.5)
    pdf.cell(80, 4.5, "(808) 217-9647 · illtowell.com")
    pdf.set_xy(left + 100, top + 2)
    pdf.set_font("Noto", "B", 9)
    pdf.set_text_color(*GOLD)
    pdf.cell(width - 100, 5, "Invoice", align="R")
    if o.get("name"):
        # Right of the address block, wrapping rather than running into it.
        pdf.set_xy(left + 100, top + 7.5)
        pdf.set_font("Noto", "B", 15 if len(str(o["name"])) <= 30 else 12)
        pdf.set_text_color(*INK)
        pdf.multi_cell(width - 100, 6.5, clean(o["name"]), align="R",
                       new_x="LMARGIN", new_y="NEXT")
    if clean(o.get("phone")).strip():
        # The client's main phone under their name (Glen, 2026-11-25).
        pdf.set_xy(left + 100, pdf.get_y() if o.get("name") else top + 7.5)
        pdf.set_font("Noto", "", 9.5)
        pdf.set_text_color(*INK)
        pdf.cell(width - 100, 5, clean(o["phone"]).strip(), align="R",
                 new_x="LMARGIN", new_y="NEXT")
    y = max(top + 23, pdf.get_y() + 1)
    pdf.set_draw_color(*GOLD)
    pdf.set_line_width(0.6)
    pdf.line(left, y, left + width, y)

    # Reference and date.
    pdf.set_xy(left, y + 4)
    pdf.set_font("Noto", "", 9.5)
    if o.get("external_ref"):
        pdf.set_text_color(*GREY)
        pdf.cell(pdf.get_string_width("Invoice ") + 0.5, 6, "Invoice ")
        pdf.set_text_color(*INK)
        pdf.cell(pdf.get_string_width(str(o["external_ref"])) + 8, 6, str(o["external_ref"]))
    pdf.set_text_color(*GREY)
    pdf.cell(pdf.get_string_width("Date ") + 0.5, 6, "Date ")
    pdf.set_text_color(*INK)
    pdf.cell(40, 6, invoice_date(o.get("created_at")))
    pdf.ln(10)

    lines = svc_first(o.get("lines") or [])
    # A Box column only when the lines name two or more boxes (Glen, 2026-12-06). Its
    # width comes out of the Item column, so the table keeps its overall width.
    show_box = boxes_shown(lines)
    cols = ((_COLS[0] - _BOX_W,) if show_box else (_COLS[0],)) + _COLS[1:]

    def head_row():
        pdf.set_font("Noto", "B", 8.5)
        pdf.set_text_color(*GREEN)
        if show_box:
            pdf.cell(_BOX_W, 6, "Box", align="L")
        for i, h in enumerate(("Item", "Value", "Regular", "Price", "Qty", "Amount")):
            pdf.cell(cols[i], 6, h, align="L" if i == 0 else "R")
        pdf.ln(6)
        pdf.set_draw_color(*GREEN)
        pdf.set_line_width(0.4)
        pdf.line(left, pdf.get_y(), left + width, pdf.get_y())

    def struck(w, text):
        """A right-aligned anchor price with a line through it."""
        x, yy = pdf.get_x(), pdf.get_y()
        pdf.cell(w, 7, text, align="R")
        if text:
            tw = pdf.get_string_width(text)
            pdf.set_draw_color(*ANCHOR)
            pdf.set_line_width(0.2)
            pdf.line(x + w - pdf.c_margin - tw, yy + 3.6, x + w - pdf.c_margin, yy + 3.6)

    head_row()
    if not lines:
        pdf.set_font("Noto", "", 9.5)
        pdf.set_text_color(*INK)
        pdf.cell(width, 7, "No items.")
        pdf.ln(7)
    for l in lines:
        note = clean(l.get("note")).strip()
        price, qty = int(l.get("unit_cents") or 0), line_qty(l, 0)
        # No stored price (a GrooveKart line): the price cells stay blank, never $0.00.
        blank = bool(l.get("no_price"))
        pdf.set_text_color(*INK)
        pdf.set_font("Noto", "B" if l.get("service") else "", 9.5)
        name = clean(l.get("name") or l.get("slug") or "")
        # A long name wraps, as on the page: two products differing only in a
        # suffix must not print alike (review round 2).
        wrapped = pdf.multi_cell(cols[0], 5, name, align="L", dry_run=True, output="LINES")
        h = max(7, 5 * len(wrapped) + 2)
        if pdf.will_page_break(h + (5 if note else 0)):
            pdf.add_page()
            head_row()
        x0, y0 = pdf.get_x(), pdf.get_y()
        if show_box:
            b = clean_box(l.get("box"))
            pdf.cell(_BOX_W, 7, str(b) if b else "", align="L")
            x0 = pdf.get_x()
        pdf.set_xy(x0, y0 + 1)
        pdf.multi_cell(cols[0], 5, name, align="L", new_x="RIGHT", new_y="TOP")
        pdf.set_xy(x0 + cols[0], y0)
        pdf.set_font("Noto", "", 8.5)
        pdf.set_text_color(*ANCHOR)
        for i, key in ((1, "srp_cents"), (2, "regular_cents")):
            v = int(l.get(key) or 0)
            struck(cols[i], money(v) if v > price else "")
        pdf.set_font("Noto", "", 9.5)
        pdf.set_text_color(*INK)
        pdf.cell(cols[3], 7, "" if blank else money(price), align="R")
        ql = qty_label(l)
        # A label too wide for its cell shrinks to fit rather than run into Price
        # (review round 2: "1000 cello packs").
        room = cols[4] - 2 * pdf.c_margin
        if pdf.get_string_width(ql) > room:
            pdf.set_font("Noto", "", max(5.0, 9.5 * room / pdf.get_string_width(ql)))
        pdf.cell(cols[4], 7, ql, align="R")
        pdf.set_font("Noto", "", 9.5)
        pdf.cell(cols[5], 7, "" if blank else money(price * qty), align="R")
        pdf.set_xy(left, y0 + h)
        if note:
            pdf.set_font("Noto", "", 8)
            pdf.set_text_color(*NOTE)
            pdf.multi_cell(width, 4.5, note, align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.set_draw_color(*RULE)
        pdf.set_line_width(0.2)
        pdf.line(left, pdf.get_y(), left + width, pdf.get_y())

    # Totals, in the right half.
    pdf.ln(3)
    tx, tw = left + width * 0.52, width * 0.48
    for label, amount, style in totals_rows(o):
        if pdf.will_page_break(8):
            pdf.add_page()
        if style == "grand":
            pdf.set_draw_color(*GREEN)
            pdf.set_line_width(0.4)
            pdf.line(tx, pdf.get_y() + 1, tx + tw, pdf.get_y() + 1)
            pdf.ln(2)
            pdf.set_font("Noto", "B", 11)
            pdf.set_text_color(*INK)
        elif style == "save":
            pdf.set_font("Noto", "B", 9.5)
            pdf.set_text_color(*GREEN)
        else:
            pdf.set_font("Noto", "", 9.5)
            pdf.set_text_color(*INK)
        pdf.set_x(tx)
        pdf.cell(tw / 2, 6.5, label)
        pdf.cell(tw / 2, 6.5, amount, align="R")
        pdf.ln(6.5)

    pdf.set_font("Noto", "", 9)
    pdf.set_text_color(*INK)
    zp = o.get("zelle_pay") or {}
    if o.get("store_charged"):
        pdf.ln(3)
        pdf.multi_cell(width, 5, clean(o["store_charged"]), new_x="LMARGIN", new_y="NEXT")
    if zp.get("to") and not no_amount_due(o):
        pdf.ln(3)
        pdf.multi_cell(width, 5, f"Pay by Zelle to {zp.get('name') or ''}, {zp.get('to')}, "
                                 f"memo: {zp.get('memo') or ''}", new_x="LMARGIN", new_y="NEXT")
    if o.get("pay_status") == "paid" and int(o.get("balance_due_cents") or 0) <= 0:
        pdf.ln(3)
        pdf.set_font("Noto", "B", 9.5)
        pdf.set_text_color(*GREEN)
        pdf.cell(40, 6, "Paid. Mahalo.")
        pdf.ln(6)
    if o.get("invoice_note"):
        pdf.ln(4)
        pdf.set_font("Noto", "", 7.5)
        pdf.set_text_color(*GREY)
        pdf.cell(width, 4.5, "Notes")
        pdf.ln(4.5)
        pdf.set_font("Noto", "", 9)
        pdf.set_text_color(*INK)
        pdf.multi_cell(width, 5, clean(o["invoice_note"]), align="L", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(6)
    pdf.set_draw_color(0xe2, 0xe2, 0xe2)
    pdf.set_line_width(0.2)
    pdf.line(left, pdf.get_y(), left + width, pdf.get_y())
    pdf.ln(2)
    pdf.set_font("Noto", "I", 9)
    pdf.set_text_color(*FOOT)
    pdf.cell(width, 6, "Thank you. Questions? (808) 217-9647 · Remedy Match LLC, Hilo, Hawaiʻi")
    return bytes(pdf.output())
