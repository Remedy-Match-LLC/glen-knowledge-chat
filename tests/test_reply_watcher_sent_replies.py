"""Our emailed replies are copied into the client's portal chat (Glen, 6 Dec 2026:
"yes, build both, show replies in their chat"), and inbox mail is read whether or not
it was already opened in Gmail."""
import base64
import sqlite3

import reply_watcher as rw


def _b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def _msg(mid, thread, frm, to="", cc="", body="hi", date=1000, labels=("SENT",),
         subject="Re: your question"):
    headers = [{"name": "From", "value": frm}, {"name": "To", "value": to},
               {"name": "Subject", "value": subject},
               {"name": "Date", "value": "Sat, 6 Dec 2026 10:00:00 -1000"}]
    if cc:
        headers.append({"name": "Cc", "value": cc})
    return {"id": mid, "threadId": thread, "labelIds": list(labels),
            "internalDate": str(date),
            "payload": {"headers": headers, "mimeType": "text/plain",
                        "body": {"data": _b64(body)}},
            "snippet": body[:40]}


class _Call:
    def __init__(self, fn):
        self.fn = fn

    def execute(self):
        return self.fn()


class _FakeGmail:
    """Answers by query and id; records every call so a write would be seen."""

    def __init__(self, sent=(), inbox=(), threads=None):
        self.sent = {m["id"]: m for m in sent}
        self.inbox = {m["id"]: m for m in inbox}
        self.threads_map = threads or {}
        self.calls = []

    def users(self):
        return self

    def labels(self):
        outer = self

        class L:
            def list(self, **kw):
                return _Call(lambda: {"labels": [{"id": "L1", "name": "AMG_PROCESSED"},
                                                 {"id": "L2", "name": "AMG_NONUSER"}]})

            def create(self, **kw):
                outer.calls.append(("labels.create", kw))
                return _Call(lambda: {"id": "LX"})
        return L()

    def messages(self):
        outer = self

        class M:
            def list(self, **kw):
                outer.calls.append(("list", kw.get("q")))
                q = kw.get("q") or ""
                pool = outer.sent if "in:sent" in q else (
                    outer.inbox if "in:inbox" in q else {})
                return _Call(lambda: {"messages": [{"id": i} for i in reversed(list(pool))]})

            def get(self, **kw):
                outer.calls.append(("get", kw["id"]))
                m = outer.sent.get(kw["id"]) or outer.inbox.get(kw["id"])
                return _Call(lambda: m)

            def modify(self, **kw):
                outer.calls.append(("modify", kw))
                return _Call(lambda: {})
        return M()

    def threads(self):
        outer = self

        class T:
            def get(self, **kw):
                outer.calls.append(("thread", kw["id"]))
                return _Call(lambda: {"messages": outer.threads_map.get(kw["id"], [])})
        return T()


def _db(tmp_path, portals=("client@x.com",)):
    db = str(tmp_path / "t.db")
    with sqlite3.connect(db) as cx:
        cx.execute("CREATE TABLE client_portals(id INTEGER PRIMARY KEY, token_hash TEXT, "
                   "email TEXT, name TEXT, content_json TEXT, created_at TEXT, updated_at TEXT)")
        cx.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT, name TEXT)")
        for e in portals:
            cx.execute("INSERT INTO client_portals(email,name,content_json) VALUES(?,?,?)",
                       (e, "C", "{}"))
    return db


def _rows(db):
    with sqlite3.connect(db) as cx:
        try:
            return cx.execute("SELECT email,role,author,content FROM portal_chat_messages "
                              "ORDER BY id").fetchall()
        except sqlite3.OperationalError:
            return []


CLIENT_IN = _msg("in1", "t1", "Client <client@x.com>", to="me@x.com", date=500,
                 labels=("INBOX",), body="What dose of magnesium?")
REPLY = _msg("s1", "t1", "Dr. Glen Swartwout <me@x.com>", to="Client <client@x.com>",
             date=900, body="Two capsules at night.\n\nOn Fri, Dec 5 Client wrote:\n> What dose")


def test_reply_to_portal_client_is_copied_as_a_practitioner_message(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    out = rw.import_sent_replies(svc, db)
    rows = _rows(db)
    assert out["sent_imported"] == 1
    assert len(rows) == 1
    email, role, author, content = rows[0]
    assert (email, role, author) == ("client@x.com", "practitioner", "Dr. Glen Swartwout")
    assert content.startswith("Sent by email.")
    assert "Two capsules at night." in content
    assert "What dose" not in content          # the quoted client text is dropped
    assert not any(c[0] in ("modify", "labels.create") for c in svc.calls)


def test_each_sent_message_is_read_once_and_copied_once(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    rw.import_sent_replies(svc, db)
    svc.calls.clear()
    out = rw.import_sent_replies(svc, db)
    assert out["sent_seen"] == 0 and out["sent_imported"] == 0
    assert not [c for c in svc.calls if c[0] == "get"]
    assert len(_rows(db)) == 1


def test_a_new_thread_we_started_is_not_copied(tmp_path):
    """A report, receipt or notice we send first is not a reply."""
    db = _db(tmp_path)
    notice = _msg("s2", "t2", "Dr. Glen <me@x.com>", to="client@x.com", date=900,
                  body="Your report is ready")
    svc = _FakeGmail(sent=[notice], threads={"t2": [notice]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0
    assert _rows(db) == []


def test_client_writing_only_after_our_message_does_not_count(tmp_path):
    db = _db(tmp_path)
    ours = _msg("s3", "t3", "Dr. Glen <me@x.com>", to="client@x.com", date=400)
    later = _msg("in3", "t3", "client@x.com", to="me@x.com", date=800, labels=("INBOX",))
    svc = _FakeGmail(sent=[ours], threads={"t3": [ours, later]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_someone_else_in_the_thread_does_not_make_it_a_reply_to_the_client(tmp_path):
    db = _db(tmp_path)
    other_in = _msg("in4", "t4", "other@x.com", to="me@x.com", date=300, labels=("INBOX",))
    ours = _msg("s4", "t4", "Dr. Glen <me@x.com>", to="client@x.com, other@x.com", date=900)
    svc = _FakeGmail(sent=[ours], threads={"t4": [other_in, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_no_portal_means_no_copy(tmp_path):
    db = _db(tmp_path, portals=())
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0
    assert _rows(db) == []


def test_cc_client_who_wrote_in_is_copied_too(tmp_path):
    db = _db(tmp_path)
    ours = _msg("s5", "t1", "Dr. Glen <me@x.com>", to="rae@x.com", cc="client@x.com",
                date=900, body="Copying Rae.")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1


def test_a_mailing_is_never_copied(tmp_path):
    many = ", ".join(f"p{i}@x.com" for i in range(11)) + ", client@x.com"
    db = _db(tmp_path)
    ours = _msg("s6", "t1", "Dr. Glen <me@x.com>", to=many, date=900)
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_dry_run_writes_nothing_and_remembers_nothing(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    rw.import_sent_replies(svc, db, dry_run=True)
    assert _rows(db) == []
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1


def test_inbox_query_no_longer_needs_unread(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail()
    rw._scan_and_process(svc, db, False, 50, "L1", "L2")
    q = [c[1] for c in svc.calls if c[0] == "list"][0]
    assert "is:unread" not in q
    assert "in:inbox" in q and "-label:AMG_PROCESSED" in q and "-label:AMG_NONUSER" in q


def test_a_failing_message_is_retried_next_run(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    good = svc.threads

    def broken():
        raise RuntimeError("gmail down")
    svc.threads = broken
    assert rw.import_sent_replies(svc, db)["sent_errored"] == 1
    svc.threads = good
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1


def test_client_email_then_our_reply_read_in_order_in_one_run(tmp_path, monkeypatch):
    """The full watcher: the client's email lands first, then our reply after it, so
    the morning check sees the client as answered."""
    db = _db(tmp_path)
    monkeypatch.setattr("dashboard.zelle_email_import.process_notifications",
                        lambda *a, **k: {})
    svc = _FakeGmail(sent=[REPLY], inbox=[CLIENT_IN], threads={"t1": [CLIENT_IN, REPLY]})
    out = rw.process_inbox_replies(svc=svc, db_path=db)
    rows = _rows(db)
    assert out["portal_imported"] == 1 and out["sent_imported"] == 1
    assert [r[1] for r in rows] == ["client", "practitioner"]
    from dashboard import db as _db_mod, portal_chat
    with _db_mod.connect(db) as cx:
        msgs, _ = portal_chat.inbound_since(cx, "2000-01-01T00:00:00Z")
    assert msgs[0]["human_reply_after"] is True


def test_a_large_backlog_is_opened_oldest_first_and_capped(tmp_path, monkeypatch):
    db = _db(tmp_path, portals=())
    monkeypatch.setattr(rw, "SENT_FETCH_MAX", 3)
    sent = [_msg(f"s{i}", f"t{i}", "me@x.com", to="a@x.com", date=i) for i in range(5)]
    svc = _FakeGmail(sent=sent)
    out = rw.import_sent_replies(svc, db)
    assert out["sent_seen"] == 3
    assert [c[1] for c in svc.calls if c[0] == "get"] == ["s0", "s1", "s2"]
    svc.calls.clear()
    assert rw.import_sent_replies(svc, db)["sent_seen"] == 2
