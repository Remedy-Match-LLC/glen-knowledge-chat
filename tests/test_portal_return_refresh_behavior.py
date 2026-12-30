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
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


class _State:
    status = "ready"
    view_delay = 0.0
    chat_delay = 0.0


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
            if _State.view_delay:
                time.sleep(_State.view_delay)
            self._send(200, VIEW)
        elif path.endswith("/recommendations"):
            self._send(200, None)
        elif path.startswith("/api/portal/"):
            self._send(200, dict(PORTAL, biofield_status=_State.status))
        else:
            self._send(200, {})

    def do_POST(self):
        if urlparse(self.path).path.endswith("/chat"):
            if _State.chat_delay:
                time.sleep(_State.chat_delay)
            self._send(200, b'data: {"token": "Aloha."}\n\ndata: {"done": true}\n\n',
                       "text/event-stream")
        else:
            self._send(200, {"ok": True})

    def log_message(self, *_args):
        pass


def _open_portal(status="ready"):
    _State.status = status
    _State.view_delay = 0.0
    _State.chat_delay = 0.0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    playwright = sync_playwright().start()
    browser = playwright.chromium.launch()
    pg = browser.new_page(viewport={"width": 900, "height": 500})
    # A stand-in for the browser's speech recogniser, so dictation can be driven.
    pg.add_init_script("""
        window.SpeechRecognition = function(){ window.__fakeRecognition = this; };
        window.SpeechRecognition.prototype.start = function(){};
        window.SpeechRecognition.prototype.stop = function(){};
    """)
    pg.goto(f"{base}/portal/test-token")
    pg.wait_for_function("window.__portalLastLoadedAt > 0")
    pg.wait_for_selector("#chatInput")
    # Room to scroll. body survives render(), which replaces only #app.
    pg.evaluate("document.body.style.paddingBottom = '4000px'")

    def close():
        browser.close()
        playwright.stop()
        server.shutdown()
        thread.join()
    return pg, close


@pytest.fixture()
def page():
    pg, close = _open_portal()
    yield pg
    close()


@pytest.fixture()
def pending_page():
    pg, close = _open_portal(status="pending")
    yield pg
    close()


def _return_after_thirty_seconds(pg):
    """Age the last load past the 30 s window, then fire the return events."""
    aged = pg.evaluate("""() => {
        window.__portalLastLoadedAt = Date.now() - 31000;
        const aged = window.__portalLastLoadedAt;
        window.dispatchEvent(new Event('focus'));
        document.dispatchEvent(new Event('visibilitychange'));
        return aged;
    }""")
    pg.wait_for_timeout(400)
    return aged


def _wait_for_refresh_after(pg, aged):
    pg.wait_for_function(f"window.__portalLastLoadedAt > {aged}")


def _loaded_at(pg):
    return pg.evaluate("window.__portalLastLoadedAt")


def _mark_composer(pg):
    pg.evaluate("document.getElementById('chatInput').dataset.probe = 'original'")


def _composer_is_original(pg):
    return pg.evaluate("document.getElementById('chatInput').dataset.probe === 'original'")


def _type_in_chat(pg, text):
    # Real key presses, so the browser fires trusted "input" events.
    pg.locator("#chatInput").click()
    pg.keyboard.type(text)


def _clear_chat_by_hand(pg):
    pg.locator("#chatInput").click()
    pg.keyboard.press("Control+A")
    pg.keyboard.press("Meta+A")
    pg.keyboard.press("Backspace")


def test_part_typed_chat_text_survives_return_after_focus_left(page):
    _type_in_chat(page, "half a question about my rem")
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


def test_focused_field_with_typed_text_keeps_focus_text_and_scroll(page):
    _type_in_chat(page, "I want to ask")
    page.evaluate("window.scrollTo(0, 700)")
    scroll_before = page.evaluate("window.scrollY")
    _mark_composer(page)

    _return_after_thirty_seconds(page)

    assert page.evaluate("document.activeElement && document.activeElement.id") == "chatInput"
    assert page.locator("#chatInput").input_value() == "I want to ask"
    assert _composer_is_original(page)
    assert page.evaluate("window.scrollY") == scroll_before


def test_skipped_refresh_is_owed_and_runs_once_she_stops(page):
    _type_in_chat(page, "never mind")
    aged = _return_after_thirty_seconds(page)
    assert _loaded_at(page) == aged
    assert page.evaluate("_portalRefreshOwed") is True

    # She deletes her text and clicks away: the owed refresh runs once.
    _clear_chat_by_hand(page)
    page.evaluate("document.activeElement.blur()")
    _wait_for_refresh_after(page, aged)
    assert page.evaluate("_portalRefreshOwed") is False


def test_focused_empty_field_is_idle_and_keeps_cursor_and_scroll(page):
    # Placing the cursor alone must not stop new reports arriving (PR #1355),
    # and the refresh must not take the cursor or move the page.
    page.locator("#chatInput").focus()
    page.evaluate("window.scrollTo(0, 600)")
    scroll_before = page.evaluate("window.scrollY")
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)

    assert page.evaluate("document.activeElement && document.activeElement.id") == "chatInput"
    assert page.evaluate("window.scrollY") == scroll_before


def test_focused_empty_chat_box_after_a_send_does_not_block_refresh(page):
    _type_in_chat(page, "What does my scan say?")
    page.keyboard.press("Enter")
    page.wait_for_function("""() => {
        const i = document.getElementById('chatInput');
        return !window.__portalChatInFlight && !i.disabled && document.activeElement === i;
    }""")
    assert page.locator("#chatInput").input_value() == ""
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)


def test_no_rebuild_while_a_chat_reply_is_on_its_way(page):
    # A rebuild mid-reply would detach the bubble the answer streams into.
    _State.chat_delay = 1.5
    _type_in_chat(page, "Is this safe with my remedies?")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__portalChatInFlight === true")
    aged = _return_after_thirty_seconds(page)
    assert _loaded_at(page) == aged
    page.wait_for_function("window.__portalChatInFlight === false")
    assert "Aloha." in page.locator("#shellChatThread").inner_text()


def test_text_set_by_code_or_in_a_read_only_field_does_not_block(page):
    # Code (or browser autofill) filling a field is not the member typing.
    page.evaluate("document.getElementById('chatInput').value = 'filled by code'")
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)

    # Typed text in a field that is now read-only cannot be lost by her.
    _type_in_chat(page, "typed")
    page.evaluate("document.getElementById('chatInput').readOnly = true")
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)


def test_typing_while_a_background_load_is_in_flight_survives(page):
    # The guard after the fetch: she is idle when the load starts and types
    # before the response arrives.
    _State.view_delay = 1.5
    page.evaluate("""() => {
        window.__bgLoad = load({preserveActiveIntake:true, background:true});
    }""")
    _type_in_chat(page, "typed during the wait")
    page.evaluate("window.scrollTo(0, 650)")
    scroll_before = page.evaluate("window.scrollY")
    _mark_composer(page)

    assert page.evaluate("window.__bgLoad") is False
    _State.view_delay = 0.0
    assert page.locator("#chatInput").input_value() == "typed during the wait"
    assert _composer_is_original(page)
    assert page.evaluate("window.scrollY") == scroll_before
    assert page.evaluate("_portalRefreshOwed") is True


def test_idle_return_still_refreshes_and_keeps_scroll(page):
    # PR #1355: new reports and events must still appear when nothing is being edited.
    page.evaluate("window.scrollTo(0, 800)")
    scroll_before = page.evaluate("window.scrollY")
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)

    assert page.evaluate("window.scrollY") == scroll_before


PREPARING_CARD = "document.querySelector('#biofield-section.prep')"


def test_pending_poll_does_not_run_out_while_she_types(pending_page):
    # Reviewer's repro, round 2: pending, then ready, chat in use, about 21 polls
    # (past PP_MAX = 20), then she stops. The analysis must appear.
    page = pending_page
    assert page.evaluate(f"!!{PREPARING_CARD}")
    _State.status = "ready"
    _type_in_chat(page, "while I wait")
    polls_before = page.evaluate("_ppPolls")

    for _ in range(21):
        page.evaluate("pollPending()")
    page.wait_for_timeout(300)

    assert page.evaluate("_ppPolls") == polls_before
    assert page.locator("#chatInput").input_value() == "while I wait"

    _clear_chat_by_hand(page)
    page.evaluate("document.activeElement.blur()")
    page.wait_for_function(f"!{PREPARING_CARD}")
    assert page.evaluate("_ppTimer") is None


def test_pending_poll_with_focused_empty_chat_reaches_the_analysis(pending_page):
    page = pending_page
    _State.status = "ready"
    page.locator("#chatInput").focus()
    for _ in range(21):
        page.evaluate("pollPending()")
    page.evaluate("document.activeElement.blur()")
    page.wait_for_function(f"!{PREPARING_CARD}")


# Round 3 (final review of fa331dd8).

def _count_chat_blurs(pg):
    pg.evaluate("""() => {
        window.__chatBlurs = 0;
        document.getElementById('chatInput').addEventListener('blur', () => window.__chatBlurs++);
    }""")


def test_background_refresh_keeps_the_composer_node_and_never_blurs_it(page):
    # A phone keyboard closes when the focused box is replaced or blurred, and
    # focus() from code does not reopen it on iOS. Keep the node itself.
    page.locator("#chatInput").focus()
    _mark_composer(page)
    _count_chat_blurs(page)

    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)

    assert _composer_is_original(page)
    assert page.evaluate("window.__chatBlurs") == 0
    assert page.evaluate("document.activeElement && document.activeElement.id") == "chatInput"
    # The rail around it was still rebuilt, and there is still one composer.
    assert page.evaluate("document.querySelectorAll('#chatInput').length") == 1
    assert page.evaluate("document.querySelectorAll('#shellComposer').length") == 1


def test_tap_into_box_while_a_refresh_fetch_is_out_keeps_keyboard(page):
    _State.view_delay = 1.5
    page.evaluate("""() => {
        window.__bgLoad = load({preserveActiveIntake:true, background:true});
    }""")
    page.locator("#chatInput").click()
    _mark_composer(page)
    _count_chat_blurs(page)
    assert page.evaluate("window.__bgLoad") is True
    assert _composer_is_original(page)
    assert page.evaluate("window.__chatBlurs") == 0


def test_a_kept_composer_sends_each_message_once(page):
    # The composer outlives render(), so its Enter handler must be wired once.
    # A second handler is masked today only because the first empties the box.
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)
    page.evaluate("""() => {
        window.__sendCalls = 0;
        const real = window.sendChatMessage;
        window.sendChatMessage = function(){ window.__sendCalls++; return real.apply(this, arguments); };
    }""")
    _type_in_chat(page, "one message")
    page.keyboard.press("Enter")
    page.wait_for_function("!window.__portalChatInFlight && window.__sendCalls > 0")
    page.wait_for_timeout(200)
    assert page.evaluate("window.__sendCalls") == 1


def _send_and_finish(pg, text):
    _type_in_chat(pg, text)
    pg.keyboard.press("Enter")
    pg.wait_for_function("""() => !window.__portalChatInFlight &&
        document.getElementById('shellChatThread').innerText.includes('Aloha.')""")


def test_finished_answer_survives_a_return_refresh(page):
    _send_and_finish(page, "What should I take first?")
    aged = _return_after_thirty_seconds(page)
    _wait_for_refresh_after(page, aged)
    thread = page.locator("#shellChatThread")
    assert thread.is_visible()
    assert "Aloha." in thread.inner_text()
    assert "What should I take first?" in thread.inner_text()


def test_finished_answer_survives_the_pending_poll(pending_page):
    page = pending_page
    _send_and_finish(page, "Is my report ready?")
    loaded = _loaded_at(page)
    page.evaluate("pollPending()")
    page.wait_for_function(f"window.__portalLastLoadedAt > {loaded}")
    thread = page.locator("#shellChatThread")
    assert thread.is_visible()
    assert "Aloha." in thread.inner_text()


def test_dictated_words_count_as_her_text(page):
    page.evaluate("""() => window.__fakeRecognition.onresult(
        {results: [[{transcript: 'my dictated words'}]]})""")
    assert page.locator("#chatInput").input_value() == "my dictated words"
    assert page.evaluate("portalHasActiveEditing()") is True
    aged = _return_after_thirty_seconds(page)
    assert _loaded_at(page) == aged
    assert page.locator("#chatInput").input_value() == "my dictated words"


def test_attachment_wait_counts_as_a_send_in_flight(page):
    # The wait disables the box. Without the flag set first, a redraw could land.
    page.evaluate("""() => {
        const until = Date.now() + 1500;
        window.PortalChatAttach = {
            busy: () => Date.now() < until,
            ready: () => [{}],
            take: () => ({new_files: [], files: [], names: ['notes.txt']}),
        };
    }""")
    _type_in_chat(page, "here is my file")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__chatSendWaiting === true")
    assert page.evaluate("window.__portalChatInFlight") is True
    aged = _return_after_thirty_seconds(page)
    assert _loaded_at(page) == aged


def test_panel_opened_during_a_return_refresh_is_not_rebuilt(page):
    _State.view_delay = 1.5
    page.evaluate("""() => {
        window.__portalLastLoadedAt = Date.now() - 31000;
        window.dispatchEvent(new Event('focus'));
    }""")
    page.evaluate("""() => {
        showTab('account');
        document.querySelector('[data-panel="account"]').dataset.probe = 'original';
    }""")
    page.wait_for_timeout(2500)
    assert page.evaluate(
        "document.querySelector('[data-panel=\"account\"]').dataset.probe") == "original"
    assert page.evaluate("document.querySelector('[data-panel=\"account\"]').hidden") is False


# Round 4.

def _count_chat_posts(pg):
    pg.evaluate("""() => {
        window.__chatPosts = 0;
        const real = window.fetch;
        window.fetch = function(url){
            if(String(url).endsWith('/chat')) window.__chatPosts++;
            return real.apply(this, arguments);
        };
    }""")


def test_empty_send_posts_nothing(page):
    _count_chat_posts(page)
    page.locator("#chatInput").click()
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)
    assert page.evaluate("window.__chatPosts") == 0
    assert page.evaluate("!!window.__portalChatInFlight") is False


def test_home_exchange_shows_once_after_opening_the_ask_door(page):
    _send_and_finish(page, "What does terrain mean?")
    page.evaluate("showDoor('learn')")
    page.wait_for_timeout(200)
    thread = page.locator("#shellChatThread")
    assert thread.is_hidden()
    assert page.evaluate("document.getElementById('shellChatThread').children.length") == 0
    visible_copies = page.evaluate("""() => Array.from(document.querySelectorAll('.chat-bubble'))
        .filter(b => b.getClientRects().length > 0 && b.innerText.includes('What does terrain mean?'))
        .length""")
    assert visible_copies == 1
    assert "Aloha." in page.locator("#chatMsgs").inner_text()


def test_a_second_send_does_not_release_the_first_sends_hold(page):
    _State.chat_delay = 1.5
    _type_in_chat(page, "first question")
    page.keyboard.press("Enter")
    page.wait_for_function("window.__portalChatInFlight === true")
    # The Messages card box reaches sendChatMessage with nothing to send.
    page.evaluate("sendChatMessage()")
    assert page.evaluate("window.__portalChatInFlight") is True
    aged = _return_after_thirty_seconds(page)
    assert _loaded_at(page) == aged
    page.wait_for_function("window.__portalChatInFlight === false")
