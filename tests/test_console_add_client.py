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


@pytest.mark.parametrize("via", ["console-log", "skipped:opted-out", ""])
def test_a_welcome_that_did_not_go_out_can_be_tried_again(add, via):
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

def test_no_note_leaves_the_welcome_exactly_as_it_was():
    assert pw.welcome_email_content("Kai Lee", "https://h/portal/login") == \
        pw.welcome_email_content("Kai Lee", "https://h/portal/login", None) == \
        pw.welcome_email_content("Kai Lee", "https://h/portal/login", "  \n ")


def test_the_note_goes_in_after_the_greeting_and_is_escaped_in_html():
    s, text, html = pw.welcome_email_content("Kai Lee", "https://h/portal/login",
                                             "Line one <b>&\nLine two")
    assert text.startswith("Aloha Kai,\n\nLine one <b>&\nLine two\n\nYour personal")
    assert "<p>Aloha Kai,</p><p>Line one &lt;b&gt;&amp;<br>Line two</p><p>Your personal" in html
    assert "<b>&" not in html.split("</p>")[1]


def test_a_long_note_is_cut_and_blank_runs_folded():
    assert pw.clean_note("a\r\n\r\n\r\n\r\nb") == "a\n\nb"
    assert len(pw.clean_note("x" * 5000)) == pw.NOTE_MAX_CHARS
