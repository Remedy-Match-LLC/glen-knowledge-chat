#!/usr/bin/env python3
"""Shared HTTP helper for the stdlib-only Render cron entry scripts.

Every cron container just POSTs to the web service (which holds the persistent
disk + creds and does the actual work). The web service occasionally returns a
transient 502/503/504 (cold start, brief unavailability, mid-deploy) or refuses
the connection while spinning up; those clear on their own. Retry a couple of
times before letting the caller fail the whole cron run, so a blip doesn't fire
a "cron Exited with status 1" alert for nothing. A genuine sustained outage
(all attempts fail) still surfaces — the caller decides the exit code.

Stdlib-only, same as its callers. When a cron is run as `python scripts/foo.py`,
Python puts `scripts/` on sys.path[0], so `from _cron_http import post_with_retry`
resolves.
"""
import time
import urllib.request
import urllib.error

# 5xx statuses worth retrying (transient upstream/gateway blips, not the app's fault).
RETRY_STATUS = {502, 503, 504}
# Waits (seconds) before each retry; total attempts = len(backoff) + 1.
DEFAULT_BACKOFF = (5, 15)
# Long enough to wait out a deploy cutover, when the web service answers 502 for
# 1 to 2.5 minutes (seen 02:45 and 19:01 UTC on 22 Dec 2026). The waits sum to 240 s.
DEPLOY_BACKOFF = (10, 20, 30, 60, 60, 60)
# Hard wall-clock deadline (seconds) for DEPLOY_BACKOFF callers, measured with
# time.monotonic() and including the time spent inside requests. No attempt starts
# after it, and each attempt's timeout is cut to the time left. One read already in
# flight can still finish a little past it, by at most its own timeout.
DEPLOY_DEADLINE = 270
# Per-request timeout for the readiness GET in wait_until_up.
READY_TIMEOUT = 30


def _remaining(start, deadline):
    return None if deadline is None else deadline - (time.monotonic() - start)


def post_with_retry(url, headers, *, data=b"{}", timeout=300,
                    backoff=DEFAULT_BACKOFF, label="cron", deadline=None):
    """POST `url` and return the response body as bytes.

    Retries on transient 5xx (RETRY_STATUS) and connection-level errors with the
    given backoff. On the final failed attempt the underlying urllib error is
    re-raised so the caller can log it and pick an exit code. HTTPError bodies
    are left unread, so the caller can still `e.read()` them.

    `deadline` (seconds), when given, is a hard wall-clock limit from the first
    call: the time left is checked before each attempt and before each wait, and
    urlopen gets min(timeout, time left). Past it the last error is re-raised.

    Only for endpoints that claim their work by key. A 5xx or a connection error
    does not prove the app did nothing, so a retried POST may run twice.
    """
    max_attempts = len(backoff) + 1
    start = time.monotonic()
    last = None
    for attempt in range(1, max_attempts + 1):
        left = _remaining(start, deadline)
        if left is not None and left <= 0:
            raise last
        t = timeout if left is None else min(timeout, left)
        try:
            req = urllib.request.Request(
                url, data=data, method="POST", headers=headers)
            with urllib.request.urlopen(req, timeout=t) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            # HTTPError is a subclass of URLError, so it must be caught first.
            if e.code not in RETRY_STATUS:
                raise
            last, why = e, f"HTTP {e.code}"
        except urllib.error.URLError as e:
            # Connection refused/reset while the web service spins up — also transient.
            last, why = e, f"connection error {e.reason!r}"
        if attempt >= max_attempts:
            raise last
        wait = backoff[attempt - 1]
        left = _remaining(start, deadline)
        if left is not None and wait >= left:
            raise last
        print(f"[{label}] {why} (transient); "
              f"retry {attempt}/{max_attempts - 1} in {wait}s", flush=True)
        time.sleep(wait)
    raise last


def wait_until_up(url, *, backoff=DEPLOY_BACKOFF, deadline=DEPLOY_DEADLINE,
                  timeout=READY_TIMEOUT, label="cron"):
    """GET `url` until the web service answers, or the deadline passes.

    For a cron whose POST has no claim by key and so must not be retried: wait for
    the app here with a side-effect-free GET, then POST once. Returns True when the
    app answered with anything other than 502/503/504, False at the deadline. The
    deadline is wall-clock (time.monotonic()) and includes time spent in requests;
    each GET's timeout is cut to the time left.
    """
    start = time.monotonic()
    attempt = 0
    while True:
        left = _remaining(start, deadline)
        if left <= 0:
            return False
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=min(timeout, left)) as r:
                r.read(0)
            return True
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_STATUS:
                return True        # the app itself answered; it is up
            why = f"HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:
            # A GET is safe to repeat, so a read timeout is retried here too.
            why = f"connection error {getattr(e, 'reason', e)!r}"
        wait = backoff[min(attempt, len(backoff) - 1)]
        attempt += 1
        left = _remaining(start, deadline)
        if wait >= left:
            print(f"[{label}] app still down ({why}) at the {deadline}s deadline",
                  flush=True)
            return False
        print(f"[{label}] app not up yet ({why}); checking again in {wait}s",
              flush=True)
        time.sleep(wait)
