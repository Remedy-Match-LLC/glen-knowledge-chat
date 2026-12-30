"""A background refresh on return must not move or wipe what a member is typing.

Member report, 2026-12-30: "when I go to place the cursor so that I can write
something, the page scrolls to another area." Clicking back into the page after
focus sat in a cross-origin iframe (the results video, the practitioner finder) or
another app fires window "focus". refreshPortalWhenReturning() then called load(),
whose render() replaces #app and the shell composer (#chatInput) and re-runs
showTab(), which scrolls the restored panel into view.

These tests drive the real page in Chromium with fake API responses.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402


STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
PORTAL_HTML = STATIC_DIR / "client-portal.html"

PORTAL = {
    "name": "Portal Test",
    "biofield_status": "ready",
    "scan_history_enabled": True,
    "scan_dates": [],
    "layers": [],
    "findings": [],
    "reorder_items": [],
    "messages": [],
    "tos_agreed": True,
    "element_backdrop_enabled": False,
}
VIEW = {
    "hub_enabled": True,
    "shell_enabled": True,
    "biofield": {"visible": False},
    "health_profile": {"enabled": False},
    "oasis": {"enabled": False},
    "cart": {"enabled": False, "count": 0},
    "remedies": {"enabled": False},
}


class _Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type="application/json"):
        payload = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/portal/"):
            self._send(200, PORTAL_HTML.read_bytes(), "text/html; charset=utf-8")
        elif path.startswith("/static/"):
            asset = STATIC_DIR / path.removeprefix("/static/")
            if asset.is_file():
                self._send(200, asset.read_bytes(), "application/octet-stream")
            else:
                self._send(404, {})
        elif path.endswith("/view"):
            self._send(200, VIEW)
        elif path.endswith("/recommendations"):
            self._send(200, None)
        elif path.startswith("/api/portal/"):
            self._send(200, PORTAL)
        else:
            self._send(200, {})

    def do_POST(self):
        self._send(200, {"ok": True})

    def log_message(self, *_args):
        pass


@pytest.fixture()
def page():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        pg = browser.new_page(viewport={"width": 900, "height": 500})
        pg.goto(f"{base}/portal/test-token")
        pg.wait_for_function("window.__portalLastLoadedAt > 0")
        pg.wait_for_selector("#chatInput")
        # Room to scroll. body survives render(), which replaces only #app.
        pg.evaluate("document.body.style.paddingBottom = '4000px'")
        yield pg
        browser.close()
    server.shutdown()
    thread.join()


def _return_after_thirty_seconds(pg):
    """Age the last load past the 30 s window, then fire the return events."""
    pg.evaluate("""() => {
        window.__portalLastLoadedAt = Date.now() - 31000;
        window.dispatchEvent(new Event('focus'));
        document.dispatchEvent(new Event('visibilitychange'));
    }""")
    pg.wait_for_timeout(400)


def _mark_composer(pg):
    pg.evaluate("document.getElementById('chatInput').dataset.probe = 'original'")


def _composer_is_original(pg):
    return pg.evaluate("document.getElementById('chatInput').dataset.probe === 'original'")


def test_part_typed_chat_text_survives_return_after_focus_left(page):
    page.locator("#chatInput").fill("half a question about my rem")
    # Focus leaves the field (a click on the video or another app), then 30 s pass.
    page.evaluate("document.activeElement.blur()")
    page.evaluate("window.scrollTo(0, 900)")
    scroll_before = page.evaluate("window.scrollY")
    assert scroll_before > 0
    _mark_composer(page)

    _return_after_thirty_seconds(page)

    assert page.locator("#chatInput").input_value() == "half a question about my rem"
    assert _composer_is_original(page), "the composer was rebuilt under the member"
    assert page.evaluate("window.scrollY") == scroll_before


def test_focused_field_keeps_focus_text_and_scroll_on_return(page):
    page.locator("#chatInput").click()
    page.keyboard.type("I want to ask")
    page.evaluate("window.scrollTo(0, 700)")
    scroll_before = page.evaluate("window.scrollY")
    _mark_composer(page)

    _return_after_thirty_seconds(page)

    assert page.evaluate("document.activeElement && document.activeElement.id") == "chatInput"
    assert page.locator("#chatInput").input_value() == "I want to ask"
    assert _composer_is_original(page)
    assert page.evaluate("window.scrollY") == scroll_before


def test_focused_empty_field_is_not_rebuilt_on_return(page):
    # Placing the cursor is enough: she clicks in, then the page must not move.
    page.locator("#chatInput").focus()
    page.evaluate("window.scrollTo(0, 600)")
    scroll_before = page.evaluate("window.scrollY")
    _mark_composer(page)

    _return_after_thirty_seconds(page)

    assert page.evaluate("document.activeElement && document.activeElement.id") == "chatInput"
    assert _composer_is_original(page)
    assert page.evaluate("window.scrollY") == scroll_before


def test_idle_return_still_refreshes_and_keeps_scroll(page):
    # PR #1355: new reports and events must still appear when nothing is being edited.
    page.evaluate("window.scrollTo(0, 800)")
    scroll_before = page.evaluate("window.scrollY")
    loaded_before = page.evaluate("window.__portalLastLoadedAt")

    _return_after_thirty_seconds(page)
    page.wait_for_function(f"window.__portalLastLoadedAt > {loaded_before}")

    assert page.evaluate("window.scrollY") == scroll_before
