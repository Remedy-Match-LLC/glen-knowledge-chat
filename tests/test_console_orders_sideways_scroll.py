"""Orders board keeps all 8 stages on one row and scrolls sideways (Glen, 2026-12-01).

Rae zooms in to read the board. The old media queries wrapped the stages into rows of 4
or 3 at her zoom. Now the board scrolls sideways instead.
"""
import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "static" / "console-orders.html").read_text()


def _rules(selector):
    return re.findall(r"\.cols\s*\{([^}]*)\}", CSS)


def test_board_scrolls_sideways():
    rules = _rules(".cols")
    assert len(rules) == 1, rules
    assert "overflow-x:auto" in rules[0].replace(" ", "")
    assert "repeat(8,minmax(145px,1fr))" in rules[0].replace(" ", "")


def test_no_media_query_wraps_the_stages():
    assert not re.search(r"@media[^{]*\{\s*\.cols\s*\{", CSS)


def test_top_scroll_bar_sits_above_the_board_and_follows_it():
    top = CSS.index('id="board-top-scroll"')
    assert top < CSS.index('id="board"')
    assert "board.scrollLeft = top.scrollLeft" in CSS
    assert "top.scrollLeft = board.scrollLeft" in CSS
    assert "inner.style.width = board.scrollWidth + 'px'" in CSS
