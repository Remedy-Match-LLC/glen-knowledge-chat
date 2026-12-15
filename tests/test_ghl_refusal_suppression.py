"""Recording an unsubscribe GHL refused to mail, and undoing it (Glen, card #1232)."""
import logging
import sqlite3

import pytest

from dashboard import email_suppression as es

ADD = "/api/console/email-suppression/ghl-refusals"
REMOVE = ADD + "/remove"
KEY = {"X-Console-Key": "testkey"}


@pytest.fixture
def env(monkeypatch, tmp_path):
    import app
    path = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", path)
    monkeypatch.setattr(app, "CONSOLE_SECRET", "testkey")
    with sqlite3.connect(path) as cx:
        es.init_table(cx)
        es.add(cx, "dead@x.com", "hard", "NXDOMAIN", "bounce-scan")
        es.add(cx, "dnd@x.com", "ghl-dnd", "GHL email DND", "ghl")
    return app.app.test_client(), path


def _rows(path):
    with sqlite3.connect(path) as cx:
        return {r[0]: r[1:] for r in cx.execute(
            "SELECT email, bounce_type, reason, source FROM email_suppression")}


OURS = ("ghl-dnd", "GHL email service: unsubscribed", "ghl-send-refusal")


def test_writes_the_fixed_row_and_leaves_existing_rows_alone(env):
    c, path = env
    before = _rows(path)
    r = c.post(ADD, json={"emails": [" New@X.com ", "new@x.com", "dead@x.com", "dnd@x.com"]}, headers=KEY)
    assert r.get_json() == {"ok": True, "received": 3, "added": 1, "already_listed": 2}
    assert _rows(path) == {**before, "new@x.com": OURS}
    again = c.post(ADD, json={"emails": ["new@x.com"]}, headers=KEY).get_json()
    assert (again["added"], again["already_listed"]) == (0, 1)
    with sqlite3.connect(path) as cx:
        assert es.is_suppressed(cx, "NEW@x.com")


@pytest.mark.parametrize("body,code", [
    ({"emails": []}, 400), ({"emails": "a@x.com"}, 400), ([], 400), ({}, 400),
    ({"emails": ["a@x.com"], "source": "mine"}, 400),
    ({"emails": [f"a{i}@x.com" for i in range(101)]}, 413)])
def test_bad_requests_write_nothing(env, body, code):
    c, path = env
    before = _rows(path)
    assert c.post(ADD, json=body, headers=KEY).status_code == code
    assert _rows(path) == before


@pytest.mark.parametrize("bad", ["nope", "", None, 5, "a@b", "a@x.com,b@x.com", "A <a@x.com>",
                                 "mailto:a@x.com", "(a@x.com)", "a@x.com.", "\u200ba@x.com", "a\x00@x.com",
                                 "a" * 250 + "@x.com", "a@" + "a." * 50000])
def test_one_bad_entry_refuses_all_and_names_only_its_position(env, bad):
    c, path = env
    before = _rows(path)
    r = c.post(ADD, json={"emails": ["good@x.com", bad]}, headers=KEY)
    assert r.status_code == 400 and r.get_json()["positions"] == [1]
    assert _rows(path) == before and "good@x.com" not in r.get_data(as_text=True)


def test_the_console_tool_cannot_write_the_removable_label(env):
    from dashboard import email_suppression_actions as act
    _, path = env
    before = _rows(path)
    with sqlite3.connect(path) as cx, pytest.raises(ValueError):
        act._exec_add({"source": " ghl-send-refusal ", "entries": [{"email": "dead@x.com"}]}, {"cx": cx})
    assert _rows(path) == before


def test_ordinary_odd_addresses_are_accepted(env):
    c, _ = env
    r = c.post(ADD, json={"emails": ["o'brien+list@mail.example.co.uk", "a_b-c.d@x-y.org"]}, headers=KEY)
    assert r.get_json()["added"] == 2


def test_a_hundred_addresses_are_accepted(env):
    c, _ = env
    r = c.post(ADD, json={"emails": [f"a{i}@x.com" for i in range(100)]}, headers=KEY)
    assert r.get_json()["added"] == 100


def test_remove_takes_only_a_row_this_path_wrote(env):
    c, path = env
    before = _rows(path)
    c.post(ADD, json={"emails": ["new@x.com"]}, headers=KEY)
    for other in ("dead@x.com", "dnd@x.com", "absent@x.com"):
        assert c.post(REMOVE, json={"email": other}, headers=KEY).get_json()["removed"] == 0
    assert c.post(REMOVE, json={"email": " NEW@x.com"}, headers=KEY).get_json()["removed"] == 1
    assert _rows(path) == before
    for body in ({}, [], {"email": ""}, {"email": ["new@x.com"]}):
        assert c.post(REMOVE, json=body, headers=KEY).status_code == 400


@pytest.mark.parametrize("later", ["bounce", "optout", "hourly sync"])
def test_a_later_bounce_or_opt_out_is_not_removable(env, later):
    c, path = env
    c.post(ADD, json={"emails": ["new@x.com"]}, headers=KEY)
    with sqlite3.connect(path) as cx:
        if later == "bounce":
            es.add(cx, "new@x.com", "hard", "gone", "ses")
        elif later == "hourly sync":
            es.add(cx, "new@x.com", "ghl-dnd", "GHL email DND", "ghl", overwrite=False)
            es.add(cx, "new@x.com", "hard", "other", "ghl", overwrite=False)   # kept as it is
        else:
            es.add_optout(cx, "new@x.com", "unsubscribe-link:global")
    assert c.post(REMOVE, json={"email": "new@x.com"}, headers=KEY).get_json()["removed"] == 0
    with sqlite3.connect(path) as cx:
        assert es.suppression_reason(cx, "new@x.com") == {"bounce": "hard"}.get(later, "ghl-dnd")


@pytest.mark.parametrize("url,body", [(ADD, {"emails": ["new@x.com"]}), (REMOVE, {"email": "ours@x.com"})])
def test_both_fail_closed_without_the_key(env, monkeypatch, url, body):
    import app
    import dashboard
    c, path = env
    c.post(ADD, json={"emails": ["ours@x.com"]}, headers=KEY)
    before = _rows(path)
    assert c.post(url, json=body).status_code == 401
    assert c.post(url, json=body, headers={"X-Console-Key": "wrong"}).status_code == 401
    monkeypatch.setattr(app, "CONSOLE_SECRET", "")      # an absent secret must not open it
    monkeypatch.setattr(dashboard, "CONSOLE_SECRET", "")
    assert c.post(url, json=body).status_code == 401
    assert _rows(path) == before


def test_logs_and_errors_carry_no_address(env, monkeypatch, caplog):
    c, _ = env
    with caplog.at_level(logging.INFO):
        c.post(ADD, json={"emails": ["secret@x.com"]}, headers=KEY)
        c.post(REMOVE, json={"email": "secret@x.com"}, headers=KEY)

        def boom(*a, **k):
            raise RuntimeError("secret@x.com")
        monkeypatch.setattr(es, "add_ghl_refusals", boom)
        r = c.post(ADD, json={"emails": ["secret@x.com"]}, headers=KEY)
    assert r.status_code == 500 and "@x.com" not in r.get_data(as_text=True)
    assert "secret@x.com" not in caplog.text and "1 added" in caplog.text


def test_the_tracking_email_is_held_as_a_draft_with_no_recipient(env):
    import cns_tracking_watcher as w
    c, path = env
    c.post(ADD, json={"emails": ["new@x.com"]}, headers=KEY)
    sent, drafts = [], []
    with sqlite3.connect(path) as cx:
        out = w._send_via_ses(cx, lambda *a, **k: sent.append(a), "new@x.com", {}, [], {}, "m1", 1.0,
                              None, lambda to: drafts.append(to) or "d1", {}, {})
    assert out[0] == "suppressed" and sent == [] and drafts == [None]


_PG = __import__("os").environ.get("BIOFIELD_PG_TEST_DSN")


@pytest.mark.skipif(not _PG, reason="BIOFIELD_PG_TEST_DSN not set")
def test_counts_takeover_and_undo_on_postgres(monkeypatch):
    """Production is Postgres. Needs a throwaway database; skipped in CI."""
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", _PG)
    from dashboard import db
    with db.connect("unused") as cx:
        assert db.backend_of(cx) == "postgres"
        cx.execute("DROP TABLE IF EXISTS email_suppression")
        es.init_table(cx)
        es.add(cx, "dead@x.com", "hard", "NXDOMAIN", "bounce-scan")
        assert es.add_ghl_refusals(cx, ["New@x.com", "b@x.com", "dead@x.com"]) == 2
        assert es.add_ghl_refusals(cx, ["new@x.com", "b@x.com"]) == 0
        es.add(cx, "b@x.com", "ghl-dnd", "GHL email DND", "ghl", overwrite=False)
        es.add(cx, "dead@x.com", "optout", "x", "ghl", overwrite=False)
        assert [es.remove_ghl_refusal(cx, e) for e in ("new@x.com", "b@x.com", "dead@x.com")] == [1, 0, 0]
        cx.commit()
        assert es.suppression_reasons(cx, ["b@x.com"])["b@x.com"] == "ghl-dnd"
        assert es._table_reason(cx, "dead@x.com") == "hard"
        # A sync passing over a row it does not change must not lock it: the person's own
        # unsubscribe would wait, then fail.
        es.add(cx, "dead@x.com", "hard", "y", "ghl", overwrite=False, commit=False)
        with db.connect("unused") as other:
            other.execute("SET LOCAL lock_timeout = '500ms'")
            es.add_optout(other, "dead@x.com", "unsubscribe-link")
        cx.rollback()
