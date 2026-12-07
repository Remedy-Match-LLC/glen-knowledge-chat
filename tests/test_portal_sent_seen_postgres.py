"""The sent-reply ledger must work on Postgres, where prod runs (SQLite-only SQL
silently broke a push for weeks in Nov 2026).

Runs when BIOFIELD_PG_TEST_DSN names a throwaway database; skipped otherwise (CI)."""
import os

import pytest

DSN = os.environ.get("BIOFIELD_PG_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="BIOFIELD_PG_TEST_DSN not set")


def test_sent_ledger_on_postgres(monkeypatch):
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", DSN)
    from dashboard import db, portal_chat as pc
    with db.connect("unused") as cx:
        for t in ("portal_sent_seen", "portal_email_imports", "portal_chat_messages"):
            cx.execute(f"DROP TABLE IF EXISTS {t}")
        cx.commit()
        assert pc.sent_start_ms(cx, create=False) is None      # no table: dry run safe
        assert pc.unseen_sent(cx, ["a", "b"]) == ["a", "b"]
        assert pc.sent_start_ms(cx, now_ms=1234) == 1234
        assert pc.sent_start_ms(cx, now_ms=9999) == 1234
        pc.mark_sent_seen(cx, "a", "imported")
        pc.mark_sent_failed(cx, "b", 2)
        assert pc.unseen_sent(cx, ["a", "b", "c"]) == ["b", "c"]
        pc.mark_sent_failed(cx, "b", 2)
        assert pc.unseen_sent(cx, ["a", "b", "c"]) == ["c"]
        mid, created = pc.import_email_once(cx, "x@x.com", "Sent by email.\n\nhi",
                                            "sent:m1:x@x.com", author="Dr. Glen",
                                            role=pc.PRACTITIONER)
        assert created and pc.import_email_once(
            cx, "x@x.com", "Sent by email.\n\nhi", "sent:m1:x@x.com",
            role=pc.PRACTITIONER) == (mid, False)
        assert pc.list_messages(cx, "x@x.com")[0]["role"] == "practitioner"
        for t in ("portal_sent_seen", "portal_email_imports", "portal_chat_messages"):
            cx.execute(f"DROP TABLE IF EXISTS {t}")
        cx.commit()
