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
# For endpoints with no claim by key: a 504 may mean the request is still running.
NO_504_RETRY_STATUS = {502, 503}
# Waits (seconds) before each retry; total attempts = len(backoff) + 1.
DEFAULT_BACKOFF = (5, 15)
# Long enough to wait out a deploy cutover, when the web service answers 502 for
# 1 to 2.5 minutes (seen 02:45 and 19:01 UTC on 22 Dec 2026). The waits sum to
# 240 s. Only for crons whose endpoint is safe to re-run; the others keep the short
# default. A connection or 5xx failure means the request did not run to completion
# there, and a read timeout is never retried (see post_with_retry).
DEPLOY_BACKOFF = (10, 20, 30, 60, 60, 60)
# Wall-clock cap for DEPLOY_BACKOFF callers: no retry starts past this many seconds,
# so a run stays well inside a 15-minute schedule even if each attempt is slow.
DEPLOY_BUDGET = 300


def post_with_retry(url, headers, *, data=b"{}", timeout=300,
                    backoff=DEFAULT_BACKOFF, label="cron", budget=None,
                    retry_status=RETRY_STATUS):
    """POST `url` and return the response body as bytes.

    Retries on transient 5xx (RETRY_STATUS) and connection-level errors with the
    given backoff. On the final failed attempt the underlying urllib error is
    re-raised so the caller can log it and pick an exit code. HTTPError bodies
    are left unread, so the caller can still `e.read()` them.

    `budget` (seconds), when given, stops retrying once the elapsed time plus the
    next wait would pass it; the last error is then re-raised.

    `retry_status` narrows which statuses are retried. A 504 can mean the app got
    the request and is still working, so an endpoint with no claim by key should
    pass NO_504_RETRY_STATUS and fail a 504 at once.

    A read timeout (the server accepted the request and may still be working) is
    NOT retried: a second POST could run the job alongside the first.
    """
    max_attempts = len(backoff) + 1
    start = time.monotonic()

    def _may_retry(attempt):
        if attempt >= max_attempts:
            return False
        if budget is None:
            return True
        return time.monotonic() - start + backoff[attempt - 1] <= budget

    for attempt in range(1, max_attempts + 1):
        try:
            req = urllib.request.Request(
                url, data=data, method="POST", headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            # HTTPError is a subclass of URLError, so it must be caught first.
            if e.code in retry_status and _may_retry(attempt):
                wait = backoff[attempt - 1]
                print(f"[{label}] HTTP {e.code} (transient); "
                      f"retry {attempt}/{max_attempts - 1} in {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise
        except urllib.error.URLError as e:
            # Connection refused/reset while the web service spins up — also transient.
            if _may_retry(attempt):
                wait = backoff[attempt - 1]
                print(f"[{label}] connection error {e.reason!r} (transient); "
                      f"retry {attempt}/{max_attempts - 1} in {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise
