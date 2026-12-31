"""The approved blend line is printed under its row, visible without a hover.

Glen, 2026-12-30: "printed under the row where everyone sees it". A real Chromium renders the
product page's own ingredient renderer (renderIngredientsBody) and its own CSS, fed the
route's own JSON, and checks the line is visible with the pointer elsewhere. A product
outside approved_rows prints no line. Skipped where Playwright or its browser is missing.
"""
import importlib
import json
import re
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

PAGE = (Path(__file__).parents[1] / "static" / "begin-product.html").read_text(encoding="utf-8")
TEXT = "Bioavailability Blend, 34.5 mg"
APPROVED = "vital-energy-be"
NOT_APPROVED = "thermogenesis"   # lists the blend at 34.5 mg, not in approved_rows


def _renderer():
    m = re.search(r"\n    function renderIngredientsBody\(body\)\{.*?\n    \}\n", PAGE, flags=re.S)
    assert m, "renderIngredientsBody not found"
    return m.group(0)


def _css():
    return "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", PAGE, flags=re.S))


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    return a


def _body(appmod, slug):
    r = appmod.app.test_client().get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200
    return next(s for s in r.get_json()["sections"] if s["id"] == "ingredients")["body"]


@pytest.fixture
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:  # no browser binary installed
            pytest.skip(f"chromium unavailable: {e}")
        yield b
        b.close()


def _render(browser, body):
    page = browser.new_page()
    page.set_content("<!doctype html><html><head><style>" + _css() + "</style></head>"
                     "<body><div id='root'></div><script>" + _renderer()
                     + "document.getElementById('root').appendChild(renderIngredientsBody("
                     + json.dumps(body) + "));</script></body></html>")
    page.mouse.move(0, 0)  # pointer away from every row: nothing is hovered
    return page


def _blend_li(page):
    return page.locator(".sp-ingredients li", has=page.locator(".sp-ing-name",
                                                               has_text="Bioavailability Blend"))


def test_the_line_is_visible_under_the_row_without_a_hover(appmod, browser):
    page = _render(browser, _body(appmod, APPROVED))
    li = _blend_li(page)
    assert li.count() == 1
    note = li.locator(".sp-ing-row-note")
    assert note.count() == 1
    assert note.is_visible()
    assert note.inner_text() == TEXT
    # Printed below the name, not beside it or in a pop-up.
    name_box = li.locator(".sp-ing-name").bounding_box()
    note_box = note.bounding_box()
    assert note_box["y"] >= name_box["y"] + name_box["height"] - 1
    assert not page.locator("#entityPop.show").count()


def test_a_product_outside_approved_rows_prints_no_line(appmod, browser):
    page = _render(browser, _body(appmod, NOT_APPROVED))
    assert _blend_li(page).count() == 1
    assert page.locator(".sp-ing-row-note").count() == 0
    assert TEXT not in page.inner_text("body")
