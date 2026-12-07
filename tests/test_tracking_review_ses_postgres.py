"""The new SQL in the tracking and review-ready SES paths, on a real Postgres.

Production is Postgres. SQLite accepts SQL that Postgres refuses, and an aborted
Postgres transaction blocks every later write on the connection. Runs when
BIOFIELD_PG_TEST_DSN names a throwaway database; skipped otherwise (CI)."""
import os

import pytest

DSN = os.environ.get("BIOFIELD_PG_TEST_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="BIOFIELD_PG_TEST_DSN not set")

TO = "tobias.quill@example.com"


@pytest.fixture
def pg(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", DSN)
    monkeypatch.setenv("E4L_DB", str(tmp_path / "no-e4l.db"))
    from dashboard import db
    with db.connect("unused") as cx:
        assert db.backend_of(cx) == "postgres"
        for t in ("shipments", "people", "email_suppression", "supplement_review_notices",
                  "supplement_reviews"):
            cx.execute(f"DROP TABLE IF EXISTS {t}")
        cx.commit()
        yield cx


def _people(cx):
    cx.execute("""CREATE TABLE people (id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        email TEXT UNIQUE NOT NULL, name TEXT DEFAULT '', first_name TEXT DEFAULT '',
        last_name TEXT DEFAULT '', phone TEXT DEFAULT '', address1 TEXT DEFAULT '',
        address2 TEXT DEFAULT '', city TEXT DEFAULT '', state TEXT DEFAULT '',
        zip TEXT DEFAULT '', country TEXT DEFAULT '', tags TEXT DEFAULT '[]',
        order_count INTEGER DEFAULT 0, last_order_date TEXT DEFAULT '')""")
    cx.commit()


def test_the_hub_lookup_and_an_ses_send_record_on_postgres(pg):
    from cns_tracking_watcher import handle_confirmation
    from dashboard import email_suppression as es
    from dashboard import tracking_name_lookup as tnl
    from dashboard.tracking import init_tracking_schema
    from tests.test_tracking_name_lookup import confirmation
    cx = pg
    init_tracking_schema(cx)
    _people(cx)
    es.init_table(cx)
    cx.execute("INSERT INTO people (email, name) VALUES (?, ?)", (TO, "Tobias Quill"))
    cx.commit()
    assert tnl.find_by_name(cx, "TOBIAS QUILL")["email"] == TO

    seen = []

    def ses(cx_, to, subject, html, text):
        seen.append(cx_.execute("SELECT status FROM shipments").fetchall())
        return "ses", "ses-1"
    ses.channel = "ses"
    drafts = []

    def run():
        return handle_confirmation(confirmation("Tobias Quill"), "m1", cx,
                                   lambda n: tnl.find_by_name(cx, n),
                                   lambda **k: drafts.append(k) or "d",
                                   send_fn=ses, auto_send=True, dry_run=False)
    r = run()[0]
    assert r["status"] == "sent" and r["record_error"] is None
    assert [tuple(x) for x in seen[0]] == [("sending",)]
    row = cx.execute("SELECT status, notification_channel, draft_id FROM shipments").fetchone()
    assert tuple(row) == ("sent", "ses", "ses-1")
    assert run()[0]["action"] == "skipped (already processed)"
    assert len(seen) == 1 and drafts == []


def test_an_unreadable_suppression_list_leaves_the_connection_usable(pg):
    from cns_tracking_watcher import handle_confirmation
    from dashboard.tracking import init_tracking_schema
    from tests.test_tracking_name_lookup import confirmation
    cx = pg
    init_tracking_schema(cx)       # no email_suppression table: the check fails

    def ses(*a, **k):
        raise AssertionError("sent past an unreadable suppression list")
    ses.channel = "ses"
    r = handle_confirmation(confirmation("Tobias Quill"), "m1", cx,
                            lambda n: {"email": TO, "confidence": "hub"},
                            lambda **k: "d", send_fn=ses, auto_send=True, dry_run=False)[0]
    assert r["status"] == "send_failed" and r["record_error"] is None
    assert cx.execute("SELECT status FROM shipments").fetchone()[0] == "send_failed"


def test_the_review_notice_record_on_postgres(pg):
    from dashboard import supplement_review_notify as srn
    cx = pg
    srn.init_notice_table(cx)
    srn.init_notice_table(cx)                      # idempotent
    owned, claim = srn._claim(cx, 7, TO)
    assert owned
    again, _ = srn._claim(cx, 7, TO)
    assert not again, "a second claim on a sending row must lose"
    srn._settle(cx, 7, claim, "failed")
    retry, claim2 = srn._claim(cx, 7, TO)
    assert retry, "a failed notice may be claimed again"
    srn._settle(cx, 7, claim2, "sent", "ses-1")
    assert srn._notice(cx, 7)[0] == "sent"
    srn._record_ghl(cx, 8, TO, "ghl-1")
    srn._record_ghl(cx, 8, TO, "ghl-2")            # ON CONFLICT DO NOTHING
    assert tuple(cx.execute("SELECT channel, status, message_id FROM "
                            "supplement_review_notices WHERE review_id=8").fetchone()) \
        == ("ghl", "sent", "ghl-1")


def test_an_accented_namesake_is_found_on_postgres(pg):
    from dashboard import tracking_name_lookup as tnl
    cx = pg
    _people(cx)
    cx.execute("INSERT INTO people (email, name) VALUES (?, ?)", ("a@example.com", "José Muñoz"))
    cx.execute("INSERT INTO people (email, name) VALUES (?, ?)", ("b@example.com", "Jose Munoz"))
    cx.commit()
    assert tnl.find_by_name(cx, "JOSE MUNOZ")["confidence"] == "conflict"
