"""Console "Add client" (Glen, 7 Dec 2026, Bridge chat: "We're going to build an add
client button in our console").

Staff add a client by name and email, with an optional welcome note. The route makes the
people row and a pending portal, then sends the existing portal welcome once, never to a
blocked address. A send that does not go out releases the once-guard."""
import json
import sqlite3

import pytest

from dashboard import portal_welcome as pw
from tests.test_portal_login_next import client  # noqa: F401


@pytest.fixture
def add(client, monkeypatch):
    c, appmod = client
    sent = []

    def fake_send(to, name, login_url, note=None):
        sent.append({"to": to, "name": name, "login_url": login_url, "note": note})
        return fake_send.via, None
    fake_send.via = "ses"
    monkeypatch.setattr(appmod, "send_portal_welcome_email", fake_send)
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "k-test")
    # No send route configured, so a console-log result proves nothing went out.
    monkeypatch.setattr(appmod, "GHL_MAGIC_WORKFLOW", "")
    for k in ("BULK_VIA_GHL", "SMTP_HOST", "SMTP_USER", "SMTP_PASS"):
        monkeypatch.delenv(k, raising=False)

    def post(body, key="k-test"):
        h = {"X-Console-Key": key} if key else {}
        return c.post("/api/console/clients/add", json=body, headers=h)
    return post, appmod, sent, fake_send


def _db(appmod):
    return sqlite3.connect(appmod.LOG_DB)


def _rows(appmod, sql, args=()):
    cx = _db(appmod)
    try:
        return cx.execute(sql, args).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        cx.close()


def test_without_the_console_key_it_refuses_and_writes_nothing(add):
    post, appmod, sent, _ = add
    r = post({"name": "Kai Lee", "email": "kai@example.com"}, key="wrong")
    assert r.status_code == 401
    assert sent == []
    assert _rows(appmod, "SELECT 1 FROM people WHERE email='kai@example.com'") == []


@pytest.mark.parametrize("body,err", [
    ({"email": "kai@example.com"}, "name required"),
    ({"name": "Kai", "email": "kai"}, "a valid email is required"),
    ({"name": "Kai", "email": "kai@example"}, "a valid email is required"),
    ({"name": "Kai", "email": "kai @example.com"}, "a valid email is required"),
])
def test_it_needs_a_name_and_a_real_email(add, body, err):
    post, _, sent, _ = add
    r = post(body)
    assert r.status_code == 400 and r.get_json()["error"] == err
    assert sent == []


def test_a_new_client_gets_a_record_a_pending_portal_and_one_welcome(add):
    post, appmod, sent, _ = add
    r = post({"name": "kai lee", "email": "Kai@Example.com", "note": "Glad you're here."})
    j = r.get_json()
    assert r.status_code == 200 and j["ok"] is True
    assert j["welcome"] == "sent" and j["email"] == "kai@example.com"
    assert j["person_existed"] is False and j["portal_existed"] is False
    assert len(_rows(appmod, "SELECT id FROM people WHERE email='kai@example.com'")) == 1
    portal = _rows(appmod, "SELECT content_json FROM client_portals WHERE email='kai@example.com'")
    assert json.loads(portal[0][0]) == {"biofield_status": "pending"}
    assert len(sent) == 1
    assert sent[0]["to"] == "kai@example.com"
    assert sent[0]["login_url"].endswith("/portal/login")
    assert sent[0]["note"] == "Glad you're here."
    assert _rows(appmod, "SELECT 1 FROM portal_welcome_sent WHERE email='kai@example.com'")


def test_a_second_add_sends_nothing(add):
    post, _, sent, _ = add
    post({"name": "Kai Lee", "email": "kai@example.com"})
    r = post({"name": "Kai Lee", "email": "kai@example.com", "note": "again"})
    assert r.get_json()["welcome"] == "already-sent"
    assert r.get_json()["person_existed"] is True and r.get_json()["portal_existed"] is True
    assert len(sent) == 1


def test_an_existing_person_and_portal_are_left_exactly_as_they_were(add):
    post, appmod, sent, _ = add
    from dashboard import client_portal as cp
    from dashboard import portal_identity as pi
    cx = _db(appmod)
    pi._ensure_people_table(cx)
    cx.execute("INSERT INTO people (email, name, roles, created_at, updated_at) "
               "VALUES ('ana@example.com','Ana Maria Pua','[\"client\"]','t','t')")
    cp.init_client_portal_table(cx)
    cp.upsert_portal(cx, "ana@example.com", "Ana Maria Pua", {"layers": [{"n": 1}]})
    cx.commit()
    before = cx.execute("SELECT token_hash, name, content_json, updated_at FROM client_portals "
                        "WHERE email='ana@example.com'").fetchone()
    cx.close()
    r = post({"name": "Wrong Name", "email": "ana@example.com"})
    assert r.get_json()["welcome"] == "sent"
    after = _rows(appmod, "SELECT token_hash, name, content_json, updated_at FROM client_portals "
                          "WHERE email='ana@example.com'")[0]
    assert after == before
    assert _rows(appmod, "SELECT name FROM people WHERE email='ana@example.com'") == [("Ana Maria Pua",)]
    assert sent[0]["name"] == "Ana Maria Pua"


def test_a_blocked_address_is_added_but_never_welcomed(add):
    post, appmod, sent, _ = add
    from dashboard import email_suppression as es
    cx = _db(appmod)
    es.init_table(cx)
    es.add(cx, "blocked@example.com", "hard", "test", "test")
    cx.commit()
    cx.close()
    r = post({"name": "B Lock", "email": "blocked@example.com"})
    assert r.get_json()["welcome"] == "skipped-suppressed"
    assert sent == []
    assert _rows(appmod, "SELECT 1 FROM people WHERE email='blocked@example.com'")
    assert not _rows(appmod, "SELECT 1 FROM portal_welcome_sent WHERE email='blocked@example.com'")


@pytest.mark.parametrize("via", ["console-log", "skipped:opted-out"])
def test_a_welcome_that_did_not_go_out_can_be_tried_again(add, via):
    # An empty result after an attempt is not proof; see the "unknown" tests below.
    post, appmod, sent, fake = add
    fake.via = via
    r = post({"name": "Kai Lee", "email": "kai@example.com"})
    assert r.get_json()["welcome"] == "not-sent" and r.get_json()["ok"] is False
    assert not _rows(appmod, "SELECT 1 FROM portal_welcome_sent WHERE email='kai@example.com'")
    fake.via = "ses"
    r = post({"name": "Kai Lee", "email": "kai@example.com"})
    assert r.get_json()["welcome"] == "sent"
    assert len(sent) == 2


def test_preview_writes_nothing_and_sends_nothing(add):
    post, appmod, sent, _ = add
    r = post({"name": "Kai Lee", "email": "kai@example.com", "note": "See you Tuesday.",
              "preview": True})
    j = r.get_json()
    assert j["preview"] is True and j["already_welcomed"] is False
    assert j["subject"] == "Your Healing Oasis portal is ready"
    assert "See you Tuesday." in j["text"] and "/portal/login" in j["text"]
    assert sent == []
    assert _rows(appmod, "SELECT 1 FROM people WHERE email='kai@example.com'") == []
    assert _rows(appmod, "SELECT 1 FROM client_portals WHERE email='kai@example.com'") == []
    assert _rows(appmod, "SELECT 1 FROM portal_welcome_sent WHERE email='kai@example.com'") == []


def test_preview_says_when_a_welcome_already_went(add):
    post, _, _, _ = add
    post({"name": "Kai Lee", "email": "kai@example.com"})
    r = post({"name": "Kai Lee", "email": "kai@example.com", "preview": True})
    assert r.get_json()["already_welcomed"] is True


def test_an_added_client_can_then_sign_in_by_email(add, client, monkeypatch):
    post, appmod, _, _ = add
    c, _ = client
    post({"name": "Kai Lee", "email": "kai@example.com"})
    got = {}
    monkeypatch.setattr(appmod, "_send_full_report_email",
                        lambda to, name, subject, body, **kw: got.update(to=to, body=body) or ("t", None))
    assert c.post("/portal/login-request", json={"email": "kai@example.com"}).status_code == 200
    assert got.get("to") == "kai@example.com" and "/portal/login-verify?token=" in got["body"]


# ── The email builder ───────────────────────────────────────────────────────

# sha256 of subject|text|html from origin/main's builder before this change (c93d5f88).
# Recomputed 8 Dec 2026 after the em dashes were removed (Glen's copy rule).
_BASELINE = {
    "Kai Lee": "63c6bf5d8f24c8eb4e699401ad5dbc8d6f3c9e3c6aaee66f70ed0976cc94b937",
    "": "2b9ec2b892d93ae05ab29f0336adbe6377ddde831dab259b7bf2ed5cd3e84f31",
}


@pytest.mark.parametrize("name", ["Kai Lee", ""])
@pytest.mark.parametrize("note", ["__omit__", None, "", "  \n "])
def test_no_note_leaves_the_welcome_byte_identical_to_before(name, note):
    import hashlib
    args = (name, "https://h/portal/login") + (() if note == "__omit__" else (note,))
    s, t, h = pw.welcome_email_content(*args)
    assert hashlib.sha256((s + "|" + t + "|" + h).encode()).hexdigest() == _BASELINE[name]


def test_the_note_goes_in_after_the_greeting_and_is_escaped_in_html():
    s, text, html = pw.welcome_email_content("Kai Lee", "https://h/portal/login",
                                             "Line one <b>&\nLine two")
    assert text.startswith("Aloha Kai,\n\nLine one <b>&\nLine two\n\nYour personal")
    assert "<p>Aloha Kai,</p><p>Line one &lt;b&gt;&amp;<br>Line two</p><p>Your personal" in html
    assert "<b>&" not in html.split("</p>")[1]


def test_the_note_keeps_its_wording_and_lines():
    assert pw.clean_note("  a\r\n\r\n\r\nb  ") == "a\n\n\nb"
    assert pw.clean_note("x" * 5000) == "x" * 5000


def test_a_note_over_the_limit_is_refused_not_cut(add):
    post, appmod, sent, _ = add
    r = post({"name": "Kai Lee", "email": "kai@example.com", "note": "x" * (pw.NOTE_MAX_CHARS + 1)})
    assert r.status_code == 400 and "over" in r.get_json()["error"]
    assert sent == []
    assert _rows(appmod, "SELECT 1 FROM people WHERE email='kai@example.com'") == []


def test_preview_creates_no_tables(add):
    post, appmod, _, _ = add
    cx = _db(appmod)
    before = sorted(r[0] for r in cx.execute("SELECT name FROM sqlite_master"))
    cx.close()
    r = post({"name": "Kai Lee", "email": "kai@example.com", "preview": True})
    assert r.status_code == 200 and r.get_json()["preview"] is True
    cx = _db(appmod)
    after = sorted(r[0] for r in cx.execute("SELECT name FROM sqlite_master"))
    cx.close()
    assert after == before


def test_a_sender_that_raises_keeps_the_guard_because_it_may_have_sent(add, monkeypatch):
    post, appmod, _, _ = add
    def boom(*a, **k):
        raise RuntimeError("smtp down")
    monkeypatch.setattr(appmod, "send_portal_welcome_email", boom)
    j = post({"name": "Kai Lee", "email": "kai@example.com"}).get_json()
    assert j["welcome"] == "unknown" and j["ok"] is False and "RuntimeError" in j["error"]
    assert _rows(appmod, "SELECT 1 FROM portal_welcome_sent WHERE email='kai@example.com'")


def test_a_console_log_after_a_configured_route_keeps_the_guard(add, monkeypatch):
    post, appmod, sent, fake = add
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("SMTP_USER", "u")
    monkeypatch.setenv("SMTP_PASS", "p")
    fake.via = "console-log"
    j = post({"name": "Kai Lee", "email": "kai@example.com"}).get_json()
    assert j["welcome"] == "unknown"
    fake.via = "ses"
    j = post({"name": "Kai Lee", "email": "kai@example.com"}).get_json()
    assert j["welcome"] == "already-sent" and len(sent) == 1


def test_an_opt_out_under_a_merged_address_blocks_the_welcome(add):
    post, appmod, sent, _ = add
    from dashboard import email_suppression as es
    from dashboard import person_aliases as pal
    cx = _db(appmod)
    from dashboard import portal_identity as pi
    pi._ensure_people_table(cx)
    pal.init_tables(cx)
    es.init_table(cx)
    cx.execute("INSERT INTO email_aliases (alias_email, canonical_email) "
               "VALUES ('old@example.com','new@example.com')")
    es.add(cx, "old@example.com", "optout", "test", "test")
    cx.commit()
    cx.close()
    assert post({"name": "Kai Lee", "email": "new@example.com", "preview": True}).get_json()["suppressed"] is True
    assert post({"name": "Kai Lee", "email": "new@example.com"}).get_json()["welcome"] == "skipped-suppressed"
    assert sent == []


def test_the_greeting_uses_the_tidied_name(add):
    post, _, sent, _ = add
    post({"name": "kai lee", "email": "kai@example.com"})
    assert sent[0]["name"] == "Kai Lee"


def test_the_greeting_is_escaped_in_html():
    _, _, html = pw.welcome_email_content("<i>Kai</i> Lee", "https://h/portal/login")
    assert "<i>" not in html.split("</p>")[0]


def test_a_note_at_the_limit_with_padding_is_accepted_and_cleaned(add):
    post, _, sent, _ = add
    note = "\r\n  " + "x" * pw.NOTE_MAX_CHARS + "  \r\n"
    r = post({"name": "Kai Lee", "email": "kai@example.com", "note": note})
    assert r.status_code == 200 and sent[0]["note"] == "x" * pw.NOTE_MAX_CHARS


def test_a_block_recorded_after_the_first_check_still_stops_the_send(add, monkeypatch):
    post, appmod, sent, _ = add
    from dashboard import email_suppression as es
    real_mark = pw.mark_welcome_sent

    def mark_then_block(cx, email):
        ok = real_mark(cx, email)
        es.add(cx, email, "hard", "test", "test", commit=False)
        return ok
    monkeypatch.setattr(pw, "mark_welcome_sent", mark_then_block)
    r = post({"name": "Kai Lee", "email": "kai@example.com"})
    assert r.get_json()["welcome"] == "not-sent"
    assert sent == []


def test_a_failed_guard_release_is_reported_not_hidden(add, monkeypatch):
    post, appmod, _, fake = add
    fake.via = "console-log"
    def fail(cx, email):
        raise RuntimeError("db gone")
    monkeypatch.setattr(pw, "release_welcome_sent", fail)
    r = post({"name": "Kai Lee", "email": "kai@example.com"})
    assert r.get_json()["welcome"] == "not-sent-guard-held" and r.get_json()["ok"] is False


def test_a_welcome_to_a_merged_address_counts_as_sent(add):
    post, appmod, sent, _ = add
    from dashboard import person_aliases as pal
    cx = _db(appmod)
    pal.init_tables(cx)
    cx.execute("INSERT INTO email_aliases (alias_email, canonical_email) "
               "VALUES ('old@example.com','new@example.com')")
    pw.mark_welcome_sent(cx, "old@example.com")
    cx.commit()
    cx.close()
    r = post({"name": "Kai Lee", "email": "new@example.com", "preview": True})
    assert r.get_json()["already_welcomed"] is True
    r = post({"name": "Kai Lee", "email": "old@example.com"})
    j = r.get_json()
    assert j["email"] == "new@example.com" and j["merged_from"] == "old@example.com"
    assert j["welcome"] == "already-sent"
    assert sent == []


def test_a_welcome_with_a_note_never_takes_the_ghl_workflow(client, monkeypatch):
    _, appmod = client
    called = []
    monkeypatch.setattr(appmod, "GHL_MAGIC_WORKFLOW", "wf-test")
    monkeypatch.delenv("BULK_VIA_GHL", raising=False)
    monkeypatch.delenv("SMTP_HOST", raising=False)
    monkeypatch.setattr(appmod, "ghl_upsert_contact", lambda *a, **k: called.append(1) or (None, None, "x"))
    via, _ = appmod.send_portal_welcome_email("kai@example.com", "Kai", "https://h/portal/login", "Hi")
    assert called == [] and via == "console-log"
    appmod.send_portal_welcome_email("kai@example.com", "Kai", "https://h/portal/login")
    assert called == [1]
