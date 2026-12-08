"""The one GHL_OFF rule, shared by the app and by the jobs that run on their own.

GoHighLevel is cancelled on 12 Dec 2026. GHL_OFF set to 1, true or yes (any case,
surrounding spaces ignored) stops every GHL call. Anything else, or unset, leaves GHL on.

This module imports nothing but `os`, on purpose. console_push_cron.py and the two
sync-ghl-*.py drains run without the dashboard package (which needs Flask), so they
import this file directly. dashboard.ghl imports it too, so the four readers cannot
drift apart (review round 3).
"""
import os

GHL_OFF_ENV = "GHL_OFF"
TRUTHY = ("1", "true", "yes")


def is_off_value(raw):
    """True when `raw` turns GHL off: 1, true or yes, any case, spaces trimmed."""
    return (raw or "").strip().lower() in TRUTHY


def ghl_off():
    """GHL_OFF from the environment, read on every call."""
    return is_off_value(os.environ.get(GHL_OFF_ENV))
