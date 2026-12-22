"""Cron jobs wait out a deploy's 502s instead of failing.

A deploy cutover makes the web service answer 502 for 1 to 2.5 minutes. Seen at
02:45 and 19:01 UTC on 22 Dec 2026: glen-sequence-tick (no retry) and
glen-reply-watcher (about 20 s of retry) both exited 1 and Render emailed a failure.

- The sequence tick claims each send by key, so its POST retries 502/503/504 and
  connection errors under a hard wall-clock deadline.
- The reply watcher has no claim, so its POST keeps main's short retry. It first
  waits for the app with a side-effect-free GET, then POSTs once.

urlopen is stubbed; time.sleep and time.monotonic are patched to a fake clock, so
nothing waits and nothing reaches the network.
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


OK_TICK = json.dumps({"ok": True, "sent": 0}).encode()
OK_WATCH = json.dumps({"ok": True, "processed": 1, "errored": 0}).encode()
OK_PAGE = b"<html></html>"


@pytest.fixture
def http(monkeypatch):
    """Script urlopen per method: each call pops the next outcome for its method.

    An outcome is bytes (200 body), an exception, or ("slow", seconds, outcome) to
    advance the fake clock inside the request. Each call records its timeout.
    """
    import _cron_http
    _cron_http = importlib.reload(_cron_http)
    st = {"GET": [], "POST": [], "calls": [], "sleeps": [], "now": 0.0}

    def fake_urlopen(req, timeout=None):
        m = req.get_method()
        st["calls"].append((m, req.full_url, timeout))
        if len(st["calls"]) > 200:   # a loop with no working deadline fails, not hangs
            raise RuntimeError("no deadline stopped the loop")
        out = st[m].pop(0) if st[m] else _http_error(502)
        if isinstance(out, tuple) and out[0] == "slow":
            st["now"] += min(out[1], timeout)
            out = out[2] if out[1] <= timeout else socket.timeout("timed out")
        if isinstance(out, BaseException):
            raise out
        return _Resp(out)

    def fake_sleep(s):
        st["sleeps"].append(s)
        st["now"] += s

    monkeypatch.setattr(_cron_http.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(_cron_http.time, "sleep", fake_sleep)
    monkeypatch.setattr(_cron_http.time, "monotonic", lambda: st["now"])
    st["mod"] = _cron_http
    st["count"] = lambda m: sum(1 for c in st["calls"] if c[0] == m)
    return st


def _load(monkeypatch, http, name, names):
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    monkeypatch.setenv("WEB_URL", "https://example.invalid")
    mod = importlib.reload(importlib.import_module(name))
    # The script imported these before the fixture reloaded _cron_http.
    for n in names:
        monkeypatch.setattr(mod, n, getattr(http["mod"], n))
    return mod


@pytest.fixture
def tick(monkeypatch, http):
    return _load(monkeypatch, http, "run_sequence_tick", ["post_with_retry"])


@pytest.fixture
def watcher(monkeypatch, http):
    mod = _load(monkeypatch, http, "run_reply_watcher_cron",
                ["post_with_retry", "wait_until_up"])
    # The two piggyback legs are not under test here.
    monkeypatch.setattr(mod, "run_cns_tracking", lambda: None)
    monkeypatch.setattr(mod, "run_usps_status", lambda: None)
    return mod


# --- glen-sequence-tick: POST retried, claim by key -------------------------

def test_tick_502_then_200_succeeds(tick, http):
    http["POST"] = [_http_error(502), _http_error(503), OK_TICK]
    assert tick.main() == 0
    assert http["count"]("POST") == 3
    assert http["sleeps"] == [10, 20]


def test_tick_504_and_connection_error_are_retried(tick, http):
    http["POST"] = [_http_error(504), urllib.error.URLError(ConnectionRefusedError()),
                    OK_TICK]
    assert tick.main() == 0
    assert http["count"]("POST") == 3


def test_tick_repeated_502s_give_up_with_exit_1(tick, http, capsys):
    http["POST"] = [_http_error(502)] * 20
    assert tick.main() == 1
    assert http["count"]("POST") == 7
    assert http["now"] <= http["mod"].DEPLOY_DEADLINE
    assert "tick failed: HTTP 502" in capsys.readouterr().out


def test_tick_400_fails_at_once(tick, http):
    http["POST"] = [_http_error(400), OK_TICK]
    assert tick.main() == 1
    assert http["count"]("POST") == 1
    assert http["sleeps"] == []


def test_tick_deadline_holds_when_requests_are_slow(tick, http):
    # Every attempt takes 50 s before its 502. Without a real deadline that would be
    # 7 x 50 s + 240 s of waits = 590 s.
    http["POST"] = [("slow", 50, _http_error(502))] * 20
    assert tick.main() == 1
    assert http["now"] <= http["mod"].DEPLOY_DEADLINE
    # The deadline stopped it, not the end of the backoff schedule (7 attempts).
    assert http["count"]("POST") == 4
    # Each attempt's timeout is cut to the time left, never more than 120 s.
    timeouts = [c[2] for c in http["calls"]]
    assert all(t <= 120 for t in timeouts)
    assert timeouts[-1] < 120


# --- glen-reply-watcher: GET until up, then POST once -----------------------

def test_watcher_posts_once_after_the_get_saw_502s(watcher, http):
    http["GET"] = [_http_error(502), _http_error(503), _http_error(502), OK_PAGE]
    http["POST"] = [OK_WATCH]
    watcher.main()  # no SystemExit
    assert http["count"]("GET") == 4
    assert http["count"]("POST") == 1
    assert [c[0] for c in http["calls"]] == ["GET"] * 4 + ["POST"]
    assert http["calls"][0][1] == "https://example.invalid/"


def test_watcher_never_widens_its_post_retry_on_502(watcher, http):
    # App up for the GET, then the POST sees 502s: main's original schedule only,
    # (5, 15) => 3 attempts, then exit 1.
    http["GET"] = [OK_PAGE]
    http["POST"] = [_http_error(502)] * 20
    with pytest.raises(SystemExit) as ex:
        watcher.main()
    assert ex.value.code == 1
    assert http["count"]("POST") == 3
    assert http["sleeps"] == [5, 15]


def test_watcher_exits_1_when_the_app_stays_down(watcher, http):
    http["GET"] = [_http_error(502)] * 50
    with pytest.raises(SystemExit) as ex:
        watcher.main()
    assert ex.value.code == 1
    assert http["count"]("POST") == 0
    assert http["now"] <= http["mod"].DEPLOY_DEADLINE


def test_watcher_get_deadline_holds_when_requests_are_slow(watcher, http):
    # The GET backoff repeats its last wait forever, so only the deadline stops it.
    http["GET"] = [("slow", 40, _http_error(502))] * 50
    with pytest.raises(SystemExit):
        watcher.main()
    assert http["count"]("GET") < 50
    assert http["count"]("POST") == 0
    assert http["now"] <= http["mod"].DEPLOY_DEADLINE
    assert all(c[2] <= http["mod"].READY_TIMEOUT for c in http["calls"])


def test_watcher_get_counts_any_app_answer_as_up(watcher, http):
    http["GET"] = [_http_error(404)]
    http["POST"] = [OK_WATCH]
    watcher.main()
    assert http["count"]("POST") == 1
