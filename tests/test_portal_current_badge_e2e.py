"""Browser check for card 1780 (Glen, 2026-12-30): "fix the issue marking previous
scans as 'current'".

In the Scan History list, "Current" badges the member's NEWEST reading, whichever
reading is on screen. The reading on screen is its own idea: its row is highlighted
and marked "Viewing". Real Flask app, real Chromium, synthetic members only.
Which reading the page lands on is NOT changed here; the Abby-shape case pins that.
"""
import sqlite3
import threading

import pytest

pytest.importorskip("playwright.sync_api")
from playwright.sync_api import sync_playwright  # noqa: E402

ROWS_JS = """() => [...document.querySelectorAll(
    'section[data-panel="history"] .histrow[data-scan]')].map(r => ({
  date: r.dataset.scan,
  current: [...r.querySelectorAll('.pill')].some(p => p.textContent.trim() === 'Current'),
  viewing: [...r.querySelectorAll('.pill')].some(p => p.textContent.trim() === 'Viewing'),
  highlighted: r.classList.contains('is-viewing')
      && getComputedStyle(r).backgroundColor !== 'rgba(0, 0, 0, 0)',
  aria: r.getAttribute('aria-current'),
  shown: r.offsetParent !== null,
}))"""


@pytest.fixture
def live(monkeypatch, tmp_path):
    import app as appmod
    import werkzeug.serving
    monkeypatch.setattr(appmod, "LOG_DB", str(tmp_path / "chat_log.db"))
    appmod._init_auth_tables()
    monkeypatch.setattr(appmod, "_PORTAL_SHELL_ENABLED", True)
    monkeypatch.setenv("PORTAL_SCAN_HISTORY_ENABLED", "1")
    monkeypatch.setattr(appmod, "_portal_tos_agreed", lambda email: True)
    appmod.app.config["TESTING"] = True
    srv = werkzeug.serving.make_server("127.0.0.1", 0, appmod.app, threaded=True)
    port = srv.socket.getsockname()[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}", appmod
    srv.shutdown()
    t.join()


def _member(appmod, email, *, reports=(), reveals=(), pointer=None):
    from dashboard import biofield_reveals as br
    from dashboard import client_portal as cp
    from dashboard import portal_biofield_reports as pbr
    from dashboard import portal_identity as pi
    cx = sqlite3.connect(appmod.LOG_DB)
    cp.init_client_portal_table(cx)
    content = {"greeting": "Aloha,"}
    if pointer:
        content["current_scan_date"] = pointer
    token, _ = cp.upsert_portal(cx, email, "Badge Test", content)
    pbr.init_table(cx)
    for sd in reports:
        pbr.upsert_report(cx, email, sd, "scan-" + sd, {
            "greeting": "Report " + sd,
            "layers": [{"n": 1, "title": "Layer " + sd, "meaning": "m",
                        "remedy": "Calm", "dosing": "1 daily"}]}, "confirmed")
    br.init_table(cx)
    for sd in reveals:
        br.upsert(cx, email, sd, {"greeting": "Reveal " + sd},
                  [{"name": "Calm", "slug": "calm", "meaning": "m", "dosing": "1 daily"}], "e4l")
    pi._ensure_people_table(cx)
    cx.execute("INSERT OR IGNORE INTO people (email, name, roles, created_at, updated_at) "
               "VALUES (?,?,?,?,?)", (email, "Badge Test", '["client"]', "t", "t"))
    cx.commit()
    cx.close()
    return token


def _rows(page):
    page.evaluate("() => showDoor('scans')")
    page.wait_for_selector('section[data-panel="history"] .histrow[data-scan]', state="attached")
    return {r["date"]: r for r in page.evaluate(ROWS_JS)}


def _open(page, url):
    page.goto(url)
    page.wait_for_function("window.__portalLastLoadedAt > 0", timeout=30000)


def _view(page, date):
    """Pick a reading from Scan History, as a member does, and wait for the reload."""
    t0 = page.evaluate("window.__portalLastLoadedAt")
    page.evaluate("() => showDoor('scans')")
    page.click(f'section[data-panel="history"] .histrow[data-scan="{date}"]')
    page.wait_for_function(f"window.__portalLastLoadedAt > {t0}", timeout=30000)


def _assert_marks(rows, newest, viewing):
    for d, r in rows.items():
        assert r["current"] is (d == newest), (d, rows)
        assert r["viewing"] is (d == viewing), (d, rows)
        assert r["highlighted"] is (d == viewing), (d, rows)
        assert r["aria"] == ("true" if d == viewing else None), (d, rows)


def test_reveal_newest_authored_older_abby_shape(live):
    """A pinned authored June report and a newer reveal-only December reading."""
    base, appmod = live
    token = _member(appmod, "abby-shape@example.invalid", reports=["2026-06-30"],
                    reveals=["2026-12-28"], pointer="2026-06-30")
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": 1100, "height": 1300})
        _open(page, f"{base}/portal/{token}")
        rows = _rows(page)
        assert list(rows) == ["2026-12-28", "2026-06-30"]
        # Lands on June, unchanged; the badge is on December, the newest.
        _assert_marks(rows, newest="2026-12-28", viewing="2026-06-30")
        _view(page, "2026-12-28")
        _assert_marks(_rows(page), newest="2026-12-28", viewing="2026-12-28")
        b.close()


def test_badge_on_newest_while_viewing_older(live):
    base, appmod = live
    token = _member(appmod, "older@example.invalid",
                    reports=["2026-07-02", "2026-07-09", "2026-08-01"])
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        _open(page, f"{base}/portal/{token}")
        _view(page, "2026-07-02")
        rows = _rows(page)
        assert all(r["shown"] for r in rows.values()), rows
        _assert_marks(rows, newest="2026-08-01", viewing="2026-07-02")
        b.close()


def test_badge_on_newest_while_viewing_newest(live):
    base, appmod = live
    token = _member(appmod, "newest@example.invalid", reports=["2026-07-02", "2026-08-01"])
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        _open(page, f"{base}/portal/{token}")
        _assert_marks(_rows(page), newest="2026-08-01", viewing="2026-08-01")
        _view(page, "2026-07-02")
        _view(page, "2026-08-01")
        _assert_marks(_rows(page), newest="2026-08-01", viewing="2026-08-01")
        b.close()


def test_single_reading_shows_both_marks_on_one_row(live):
    base, appmod = live
    token = _member(appmod, "single@example.invalid", reports=["2026-09-01"])
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page()
        _open(page, f"{base}/portal/{token}")
        rows = _rows(page)
        assert list(rows) == ["2026-09-01"]
        _assert_marks(rows, newest="2026-09-01", viewing="2026-09-01")
        labels = page.evaluate("""() => [...document.querySelectorAll(
            'section[data-panel="history"] .histrow .pill')].map(p => p.textContent.trim())""")
        assert labels == ["Current", "Viewing"]
        b.close()
