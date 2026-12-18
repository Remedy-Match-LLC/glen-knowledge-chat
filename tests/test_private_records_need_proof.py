"""A stranger must not reach another person's chat or memory (found 2026-12-17).

1. /full-report gave out any chat's question by its number, which runs in order.
2. An email typed into a chat loaded what is remembered about that person, and filed the
   stranger's words under them. Only a signed-in visitor's memory may be read or written.
"""
import sqlite3

import pytest

import app


@pytest.fixture
def log(tmp_path, monkeypatch):
    db = tmp_path / "log.db"
    with sqlite3.connect(db) as cx:
        cx.execute("CREATE TABLE query_log (id INTEGER PRIMARY KEY, query TEXT, level TEXT, "
                   "session_id TEXT, email_sent_at TEXT)")
        cx.execute("INSERT INTO query_log VALUES (7, 'my private question', 'self-healing', 'owner-sid', NULL)")
        cx.execute("INSERT INTO query_log VALUES (8, 'no session', 'self-healing', '', NULL)")
    monkeypatch.setattr(app, "LOG_DB", str(db))
    sent = []
    monkeypatch.setattr(app, "_full_report_send_email", lambda *a, **k: (sent.append(a), app.jsonify({"ok": True}))[1])
    monkeypatch.setattr(app, "_full_report_stream", lambda *a, **k: (sent.append(a), app.jsonify({"ok": True}))[1])
    return sent


@pytest.mark.parametrize("body,cookie", [
    ({"log_id": 7, "email": "stranger@example.com"}, None),
    ({"log_id": 7}, None),
    ({"log_id": 7, "session_id": "someone-else"}, "also-not-theirs"),
    ({"log_id": 8, "session_id": ""}, ""),
])
def test_a_report_is_refused_to_anyone_else(log, body, cookie):
    c = app.app.test_client()
    if cookie is not None:
        c.set_cookie("amg_session", cookie)
    r = c.post("/full-report", json=body)
    assert r.status_code == 404 and log == []


def test_not_yours_looks_the_same_as_no_such_report(log):
    c = app.app.test_client()
    a = c.post("/full-report", json={"log_id": 7}).get_json()
    b = c.post("/full-report", json={"log_id": 99}).get_json()
    assert a == b


def test_the_asker_gets_it_by_cookie(log):
    c = app.app.test_client()
    c.set_cookie("amg_session", "owner-sid")
    assert c.post("/full-report", json={"log_id": 7, "email": "me@example.com"}).status_code == 200
    assert log and log[0][1] == "my private question"


def test_the_asker_inside_another_site_gets_it_by_the_session_it_was_given(log):
    r = app.app.test_client().post("/full-report", json={"log_id": 7, "session_id": "owner-sid"})
    assert r.status_code == 200 and len(log) == 1


def test_both_chat_pages_send_the_session_back():
    from pathlib import Path
    for page in ("index.html", "embed.html"):
        src = (Path(app.__file__).parent / "static" / page).read_text()
        assert src.count("fetch('/full-report'") == src.count("session_id: reportSession[logId]")
        assert "reportSession[evt.log_id] = evt.session_id" in src


def test_a_typed_email_proves_nothing():
    with app.app.test_request_context("/chat", method="POST", json={"email": "victim@example.com"}):
        assert app._proved_email() == ""


def test_a_signed_in_member_is_known(monkeypatch):
    monkeypatch.setattr(app, "_signed_in_email", lambda req=None: "")
    monkeypatch.setattr(app, "_email_from_cookie", lambda name: "Member@Example.com" if name == "rm_member_email" else "")
    with app.app.test_request_context("/chat"):
        assert app._proved_email() == "member@example.com"


def test_no_chat_reads_memory_by_the_email_in_the_request():
    """Every remaining overlay takes an email the server proved: a portal session, a signed
    cookie, an invoice link or a practitioner's own client. Listed so a new one is looked at."""
    import re
    from pathlib import Path
    src = (Path(app.__file__).parent / "app.py").read_text()
    calls = re.findall(r"ally_overlay\(LOG_DB, ([^)]*)\)", src)
    assert sorted(calls) == sorted(["_memory_email", "_ally_subject", "_memory_email",
                                    "_memory_email", "_subject", "email", "email", "email"]), calls


def test_a_signed_in_user_is_known(monkeypatch):
    monkeypatch.setattr(app, "_signed_in_email", lambda req=None: "user@example.com")
    with app.app.test_request_context("/chat"):
        assert app._proved_email() == "user@example.com"


def test_memory_email_comes_only_from_proof():
    import re
    from pathlib import Path
    src = (Path(app.__file__).parent / "app.py").read_text()
    sets = re.findall(r"_memory_email = ([^\n#]+)", src)
    assert len(sets) == 4 and {x.strip() for x in sets} == {"_proved_email()"}, sets


@pytest.mark.parametrize("proved,expected", [("", ""), ("owner@example.com", "owner@example.com")])
def test_client_chat_reads_and_writes_only_the_proved_memory(monkeypatch, proved, expected):
    """Through the real route: a stranger typing someone's email reaches nobody's memory."""
    seen = {"read": [], "write": []}
    monkeypatch.setattr(app._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(app, "is_member", lambda session_id, email: True)
    monkeypatch.setattr(app, "_proved_email", lambda: proved)
    monkeypatch.setattr(app.ash_ally, "ally_overlay", lambda db, e: seen["read"].append(e) or "")
    monkeypatch.setattr(app.ash_ally, "record_turn", lambda db, lock, e, q, a: seen["write"].append(e))
    monkeypatch.setattr(app._chat, "scoped_reply", lambda *a, **k: {"reply": "Hello.", "suggested_slugs": []})

    class _Now:
        def __init__(self, target, args, daemon):
            self.go = lambda: target(*args)

        def start(self):
            self.go()
    import threading
    monkeypatch.setattr(threading, "Thread", _Now)
    r = app.app.test_client().post("/api/client/ABC123/chat",
                                   json={"email": "victim@example.com", "message": "hi", "history": []})
    assert r.status_code == 200
    assert seen["read"] == [expected] and seen["write"] == [expected]


def test_match_chat_intake_and_household_need_proof():
    from pathlib import Path
    src = (Path(app.__file__).parent / "app.py").read_text()
    assert "_member_context_for_email(email)" not in src
    assert "if email and for_whom" not in src
    assert 'cx.execute("SELECT name FROM people WHERE email=?", (_memory_email,))' in src


def test_every_embed_stream_keeps_the_session():
    from pathlib import Path
    for page, loops in (("index.html", 1), ("embed.html", 3)):
        src = (Path(app.__file__).parent / "static" / page).read_text()
        assert src.count("reportSession[evt.log_id] = evt.session_id") == loops
        assert src.count("evt = JSON.parse(raw)") == loops
