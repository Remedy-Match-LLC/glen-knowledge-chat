"""Cron jobs wait out a deploy's 502s instead of failing.

A deploy cutover makes the web service answer 502 for 1 to 2.5 minutes. Seen at
02:45 and 19:01 UTC on 22 Dec 2026: glen-sequence-tick (no retry) and
glen-reply-watcher (about 20 s of retry) both exited 1 and Render emailed a failure.
Both now retry 502/503/504 and connection errors for about 4 minutes. Any other
status fails at once, and a read timeout is never retried.

The HTTP layer is stubbed at urlopen and time.sleep is patched, so nothing waits and
nothing reaches the network.
"""

import importlib
import io
import json
import socket
import sys
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
for _p in (str(REPO), str(REPO / "scripts")):
    if _p not in sys.path:
        sys.path.insert(0, _p)


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http_error(code):
    return urllib.error.HTTPError("https://example.invalid", code, "x", {},
                                  io.BytesIO(b"err"))


@pytest.fixture
def http(monkeypatch):
    """Script urlopen: each call pops the next outcome. Sleeps are recorded."""
    import _cron_http
    _cron_http = importlib.reload(_cron_http)
    state = {"outcomes": [], "calls": 0, "sleeps": [], "now": 0.0}

    def fake_urlopen(req, timeout=None):
        state["calls"] += 1
        out = state["outcomes"].pop(0) if state["outcomes"] else _http_error(502)
        if isinstance(out, BaseException):
            raise out
        return _Resp(out)

    def fake_sleep(s):
        state["sleeps"].append(s)
        state["now"] += s

    monkeypatch.setattr(_cron_http.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(_cron_http.time, "sleep", fake_sleep)
    monkeypatch.setattr(_cron_http.time, "monotonic", lambda: state["now"])
    state["mod"] = _cron_http
    return state


@pytest.fixture
def tick(monkeypatch, http):
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    monkeypatch.setenv("WEB_URL", "https://example.invalid")
    mod = importlib.import_module("run_sequence_tick")
    mod = importlib.reload(mod)
    # The script imported the names before the fixture reloaded _cron_http.
    monkeypatch.setattr(mod, "post_with_retry", http["mod"].post_with_retry)
    return mod


@pytest.fixture
def watcher(monkeypatch, http):
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    monkeypatch.setenv("WEB_URL", "https://example.invalid")
    mod = importlib.import_module("run_reply_watcher_cron")
    mod = importlib.reload(mod)
    monkeypatch.setattr(mod, "post_with_retry", http["mod"].post_with_retry)
    # The two piggyback legs are not under test here.
    monkeypatch.setattr(mod, "run_cns_tracking", lambda: None)
    monkeypatch.setattr(mod, "run_usps_status", lambda: None)
    return mod


OK_TICK = json.dumps({"ok": True, "sent": 0}).encode()
OK_WATCH = json.dumps({"ok": True, "processed": 1, "errored": 0}).encode()


# --- the shared helper ------------------------------------------------------

def test_deploy_backoff_fits_well_inside_a_15_minute_schedule(http):
    m = http["mod"]
    assert 180 <= sum(m.DEPLOY_BACKOFF) <= 300
    assert m.DEPLOY_BUDGET <= 300


def test_a_read_timeout_is_not_retried(http):
    http["outcomes"] = [socket.timeout("read timed out"), OK_TICK]
    m = http["mod"]
    with pytest.raises(socket.timeout):
        m.post_with_retry("https://example.invalid/x", {},
                          backoff=m.DEPLOY_BACKOFF, budget=m.DEPLOY_BUDGET)
    assert http["calls"] == 1


def test_the_budget_stops_retries_early(http):
    m = http["mod"]
    with pytest.raises(urllib.error.HTTPError):
        m.post_with_retry("https://example.invalid/x", {},
                          backoff=(10, 20, 30, 60, 60, 60), budget=60)
    assert http["sleeps"] == [10, 20, 30]


# --- glen-sequence-tick -----------------------------------------------------

def test_tick_502_then_200_succeeds(tick, http):
    http["outcomes"] = [_http_error(502), _http_error(503), OK_TICK]
    assert tick.main() == 0
    assert http["calls"] == 3
    assert http["sleeps"] == [10, 20]


def test_tick_connection_error_is_retried(tick, http):
    http["outcomes"] = [urllib.error.URLError(ConnectionRefusedError()), OK_TICK]
    assert tick.main() == 0
    assert http["calls"] == 2


def test_tick_repeated_502s_give_up_after_the_budget(tick, http, capsys):
    http["outcomes"] = [_http_error(502)] * 20
    assert tick.main() == 1
    assert http["calls"] == 7
    assert sum(http["sleeps"]) == 240
    assert "tick failed: HTTP 502" in capsys.readouterr().out


def test_tick_504_is_retried_because_sends_are_claimed(tick, http):
    http["outcomes"] = [_http_error(504), OK_TICK]
    assert tick.main() == 0
    assert http["calls"] == 2


def test_tick_400_fails_at_once(tick, http):
    http["outcomes"] = [_http_error(400), OK_TICK]
    assert tick.main() == 1
    assert http["calls"] == 1
    assert http["sleeps"] == []


# --- glen-reply-watcher -----------------------------------------------------

def test_watcher_502_then_200_succeeds(watcher, http):
    http["outcomes"] = [_http_error(502), _http_error(503), _http_error(502), OK_WATCH]
    watcher.main()  # no SystemExit
    assert http["calls"] == 4
    assert http["sleeps"] == [10, 20, 30]


def test_watcher_repeated_502s_give_up_with_exit_1(watcher, http):
    http["outcomes"] = [_http_error(502)] * 20
    with pytest.raises(SystemExit) as ex:
        watcher.main()
    assert ex.value.code == 1
    assert http["calls"] == 7
    assert sum(http["sleeps"]) == 240


def test_watcher_400_fails_at_once(watcher, http):
    http["outcomes"] = [_http_error(400), OK_WATCH]
    with pytest.raises(SystemExit) as ex:
        watcher.main()
    assert ex.value.code == 1
    assert http["calls"] == 1


def test_watcher_does_not_retry_a_504(watcher, http):
    # No claim by key: a 504 may mean the first run is still working.
    http["outcomes"] = [_http_error(504), OK_WATCH]
    with pytest.raises(SystemExit) as ex:
        watcher.main()
    assert ex.value.code == 1
    assert http["calls"] == 1
    assert http["sleeps"] == []
