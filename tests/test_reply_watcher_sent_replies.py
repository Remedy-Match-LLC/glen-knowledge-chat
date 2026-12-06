"""Our emailed replies are copied into the client's portal chat (Glen, 6 Dec 2026:
"yes, build both, show replies in their chat"), and inbox mail is read whether or not
it was already opened in Gmail."""
import base64
import sqlite3

import reply_watcher as rw


def _b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def _msg(mid, thread, frm, to="", cc="", body="hi", date=1000, labels=("SENT",),
         subject="Re: your question", reply_to=None, bcc=""):
    headers = [{"name": "From", "value": frm}, {"name": "To", "value": to},
               {"name": "Subject", "value": subject},
               {"name": "Message-ID", "value": f"<{mid}@mail>"},
               {"name": "Date", "value": "Sat, 6 Dec 2026 10:00:00 -1000"}]
    if cc:
        headers.append({"name": "Cc", "value": cc})
    if bcc:
        headers.append({"name": "Bcc", "value": bcc})
    if reply_to:
        headers.append({"name": "In-Reply-To", "value": f"<{reply_to}@mail>"})
        headers.append({"name": "References", "value": f"<{reply_to}@mail>"})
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
                ids = list(reversed(list(pool)))      # newest first, like Gmail
                size = kw.get("maxResults") or 100
                start = int(kw.get("pageToken") or 0)
                page = ids[start:start + size]
                resp = {"messages": [{"id": i} for i in page]}
                if start + size < len(ids):
                    resp["nextPageToken"] = str(start + size)
                return _Call(lambda: resp)

            def get(self, **kw):
                outer.calls.append(("get", kw["id"]))
                m = outer.sent.get(kw["id"]) or outer.inbox.get(kw["id"]) or next(
                    (x for t in outer.threads_map.values() for x in t
                     if x["id"] == kw["id"]), None)
                if m is None:
                    raise KeyError(kw["id"])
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


def _db(tmp_path, portals=("client@x.com",), start=0):
    db = str(tmp_path / "t.db")
    with sqlite3.connect(db) as cx:
        cx.execute("CREATE TABLE client_portals(id INTEGER PRIMARY KEY, token_hash TEXT, "
                   "email TEXT, name TEXT, content_json TEXT, created_at TEXT, updated_at TEXT)")
        cx.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT, name TEXT)")
        for e in portals:
            cx.execute("INSERT INTO client_portals(email,name,content_json) VALUES(?,?,?)",
                       (e, "C", "{}"))
    if start is not None:
        from dashboard import db as _dbm, portal_chat
        with _dbm.connect(db) as cx:
            portal_chat.sent_start_ms(cx, now_ms=start)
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
             date=900, reply_to="in1",
             body="Two capsules at night.\n\nOn Fri, Dec 5 Client wrote:\n> What dose")


def test_reply_to_portal_client_is_copied_as_a_practitioner_message(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    out = rw.import_sent_replies(svc, db)
    rows = _rows(db)
    assert out["sent_imported"] == 1
    assert [r[1] for r in rows] == ["client", "practitioner"]   # question, then answer
    email, role, author, content = rows[1]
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
    assert len(_rows(db)) == 2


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
    ours = _msg("s4", "t4", "Dr. Glen <me@x.com>", to="client@x.com, other@x.com", date=900,
                reply_to="in4")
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
                date=900, body="Copying Rae.", reply_to="in1")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1


def test_a_mailing_is_never_copied(tmp_path):
    many = ", ".join(f"p{i}@x.com" for i in range(11)) + ", client@x.com"
    db = _db(tmp_path)
    ours = _msg("s6", "t1", "Dr. Glen <me@x.com>", to=many, date=900, reply_to="in1")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_dry_run_writes_nothing_and_remembers_nothing(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    rw.import_sent_replies(svc, db, dry_run=True)
    assert _rows(db) == []
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1


def test_dry_run_before_any_real_run_creates_no_table(tmp_path):
    db = _db(tmp_path, start=None)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    rw.import_sent_replies(svc, db, dry_run=True)
    with sqlite3.connect(db) as cx:
        names = {r[0] for r in cx.execute("SELECT name FROM sqlite_master")}
    assert "portal_sent_seen" not in names
    assert not [c for c in svc.calls if c[0] in ("get", "list")]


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


def test_a_large_backlog_is_opened_oldest_first_and_capped(tmp_path, monkeypatch):
    db = _db(tmp_path, portals=())
    monkeypatch.setattr(rw, "SENT_FETCH_MAX", 3)
    sent = [_msg(f"s{i}", f"t{i}", "me@x.com", to="a@x.com", date=i + 1) for i in range(5)]
    svc = _FakeGmail(sent=sent)
    out = rw.import_sent_replies(svc, db)
    assert out["sent_seen"] == 3
    assert [c[1] for c in svc.calls if c[0] == "get"] == ["s0", "s1", "s2"]
    svc.calls.clear()
    assert rw.import_sent_replies(svc, db)["sent_seen"] == 2


def test_automated_message_in_a_thread_the_client_wrote_in_is_not_copied(tmp_path):
    """A receipt or notice that only shares the thread answers nothing."""
    db = _db(tmp_path)
    notice = _msg("s7", "t1", "Dr. Glen <me@x.com>", to="client@x.com", date=900,
                  body="Your receipt")
    svc = _FakeGmail(sent=[notice], threads={"t1": [CLIENT_IN, notice]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_reply_to_someone_else_is_not_a_reply_to_the_client(tmp_path):
    db = _db(tmp_path)
    other_in = _msg("in8", "t1", "other@x.com", to="me@x.com", date=600, labels=("INBOX",))
    ours = _msg("s8", "t1", "Dr. Glen <me@x.com>", to="client@x.com", date=900,
                reply_to="in8")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, other_in, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_bcc_counts_toward_the_mailing_limit(tmp_path):
    db = _db(tmp_path)
    bcc = ", ".join(f"p{i}@x.com" for i in range(11))
    ours = _msg("s9", "t1", "Dr. Glen <me@x.com>", to="client@x.com", bcc=bcc, date=900,
                reply_to="in1")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_a_reply_with_only_quoted_text_is_not_copied(tmp_path):
    """Gmail's snippet would bring back the quoted history, so it is never used."""
    db = _db(tmp_path)
    ours = _msg("s10", "t1", "Dr. Glen <me@x.com>", to="client@x.com", date=900,
                reply_to="in1", body="On Fri, Dec 5 Client wrote:\n> What dose")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0
    assert _rows(db) == []


def test_mail_sent_before_the_first_run_is_not_copied(tmp_path):
    db = _db(tmp_path, start=5000)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_first_real_run_records_its_start(tmp_path):
    db = _db(tmp_path, start=None)
    svc = _FakeGmail()
    rw.import_sent_replies(svc, db)
    q = [c[1] for c in svc.calls if c[0] == "list"][0]
    assert q.startswith("in:sent after:")
    from dashboard import db as _dbm, portal_chat
    with _dbm.connect(db) as cx:
        assert portal_chat.sent_start_ms(cx, create=False) > 1_700_000_000_000


def test_listing_pages_past_seen_ids_to_reach_new_ones(tmp_path, monkeypatch):
    """New mail is newest; listing stops at the first page with nothing new."""
    db = _db(tmp_path, portals=())
    sent = [_msg(f"s{i}", f"t{i}", "me@x.com", to="a@x.com", date=i + 1) for i in range(250)]
    svc = _FakeGmail(sent=sent)
    monkeypatch.setattr(rw, "SENT_FETCH_MAX", 1000)
    assert rw.import_sent_replies(svc, db)["sent_seen"] == 250
    svc.sent["s250"] = _msg("s250", "t250", "me@x.com", to="a@x.com", date=999)
    svc.calls.clear()
    assert rw.import_sent_replies(svc, db)["sent_seen"] == 1
    # Page one holds the new id plus seen ones; page two holds nothing new, so stop.
    assert len([c for c in svc.calls if c[0] == "list"]) == 2


def test_a_message_that_always_fails_is_given_up(tmp_path):
    db = _db(tmp_path)
    svc = _FakeGmail(sent=[REPLY], threads={"t1": [CLIENT_IN, REPLY]})

    def broken():
        raise RuntimeError("denied")
    svc.threads = broken
    for _ in range(rw.SENT_MAX_TRIES):
        assert rw.import_sent_replies(svc, db)["sent_errored"] == 1
    assert rw.import_sent_replies(svc, db)["sent_errored"] == 0


def test_reply_lands_above_a_follow_up_still_unread(tmp_path, monkeypatch):
    """Question A was in the chat; our reply to A and the client's follow-up B arrive
    in one run. B must not look answered by the reply to A."""
    db = _db(tmp_path)
    monkeypatch.setattr("dashboard.zelle_email_import.process_notifications",
                        lambda *a, **k: {})
    follow = _msg("in2", "t1", "Client <client@x.com>", to="me@x.com", date=950,
                  labels=("INBOX", "UNREAD"), body="And with food?")
    svc = _FakeGmail(sent=[REPLY], inbox=[follow],
                     threads={"t1": [CLIENT_IN, REPLY, follow]})
    rw.process_inbox_replies(svc=svc, db_path=db)
    assert [r[1] for r in _rows(db)] == ["client", "practitioner", "client"]
    from dashboard import db as _dbm, portal_chat
    with _dbm.connect(db) as cx:
        msgs, _ = portal_chat.inbound_since(cx, "2000-01-01T00:00:00Z")
    assert msgs[-1]["human_reply_after"] is False


def test_read_inbox_mail_reaches_the_chat_without_personalizing_or_a_todo(tmp_path,
                                                                          monkeypatch):
    db = _db(tmp_path)
    with sqlite3.connect(db) as cx:
        cx.execute("INSERT INTO users(id,email,name) VALUES(7,'client@x.com','C')")
    monkeypatch.setattr("dashboard.zelle_email_import.process_notifications",
                        lambda *a, **k: {})
    called = []
    monkeypatch.setattr("incentive_engine.process_reply",
                        lambda **k: called.append(k) or {})
    read = _msg("in5", "t5", "Client <client@x.com>", to="me@x.com", date=500,
                labels=("INBOX",), body="Opened already")
    svc = _FakeGmail(inbox=[read])
    out = rw.process_inbox_replies(svc=svc, db_path=db)
    assert out["portal_imported"] == 1 and out["read_not_personalized"] == 1
    assert called == []
    with sqlite3.connect(db) as cx:
        try:
            n = cx.execute("SELECT COUNT(*) FROM portal_triage").fetchone()[0]
        except sqlite3.OperationalError:
            n = 0
    assert n == 0
    mods = [c[1] for c in svc.calls if c[0] == "modify"]
    assert mods and mods[0]["body"] == {"addLabelIds": ["L1"]}


def test_mixed_case_recipient_matches_the_portal(tmp_path):
    db = _db(tmp_path)
    ours = _msg("s11", "t1", "Dr. Glen <me@x.com>", to="Client <CLIENT@X.com>", date=900,
                reply_to="in1", body="Yes, with food.")
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1


def test_question_and_answer_in_one_cycle_land_in_order(tmp_path, monkeypatch):
    """The client writes, Glen reads and replies, and one run sees both. The question
    must sit above the answer and count as answered."""
    db = _db(tmp_path)
    monkeypatch.setattr("dashboard.zelle_email_import.process_notifications",
                        lambda *a, **k: {})
    svc = _FakeGmail(sent=[REPLY], inbox=[CLIENT_IN], threads={"t1": [CLIENT_IN, REPLY]})
    out = rw.process_inbox_replies(svc=svc, db_path=db)
    assert [r[1] for r in _rows(db)] == ["client", "practitioner"]
    assert out["portal_already_imported"] == 1          # the inbox scan found it done
    from dashboard import db as _dbm, portal_chat
    with _dbm.connect(db) as cx:
        msgs, _ = portal_chat.inbound_since(cx, "2000-01-01T00:00:00Z")
    assert msgs[0]["human_reply_after"] is True
    with sqlite3.connect(db) as cx:
        try:
            n = cx.execute("SELECT COUNT(*) FROM portal_triage").fetchone()[0]
        except sqlite3.OperationalError:
            n = 0
    assert n == 0                                       # answered, so no to-do


def test_references_alone_without_in_reply_to_is_not_a_reply(tmp_path):
    db = _db(tmp_path)
    ours = _msg("s12", "t1", "Dr. Glen <me@x.com>", to="client@x.com", date=900,
                body="Hello")
    ours["payload"]["headers"].append({"name": "References", "value": "<in1@mail>"})
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, ours]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 0


def test_ten_recipients_is_a_reply_eleven_is_a_mailing(tmp_path):
    nine = ", ".join(f"p{i}@x.com" for i in range(9))
    db = _db(tmp_path)
    ten = _msg("s13", "t1", "Dr. Glen <me@x.com>", to="client@x.com, " + nine, date=900,
               reply_to="in1", body="To ten.")
    svc = _FakeGmail(sent=[ten], threads={"t1": [CLIENT_IN, ten]})
    assert rw.import_sent_replies(svc, db)["sent_imported"] == 1
    db2 = _db(tmp_path / "b", start=0) if (tmp_path / "b").mkdir() is None else None
    eleven = _msg("s14", "t1", "Dr. Glen <me@x.com>", to="client@x.com, " + nine,
                  cc="p99@x.com", date=900, reply_to="in1", body="To eleven.")
    svc2 = _FakeGmail(sent=[eleven], threads={"t1": [CLIENT_IN, eleven]})
    assert rw.import_sent_replies(svc2, db2)["sent_imported"] == 0


def test_our_own_address_never_gets_a_copy(tmp_path):
    db = _db(tmp_path, portals=("client@x.com", "me@x.com"))
    mine_in = _msg("in9", "t1", "me@x.com", to="me@x.com", date=600, labels=("INBOX",))
    ours = _msg("s15", "t1", "Dr. Glen <me@x.com>", to="me@x.com, client@x.com", date=900,
                reply_to="in1", body="Noted.")
    ours["payload"]["headers"].append({"name": "References", "value": "<in9@mail>"})
    svc = _FakeGmail(sent=[ours], threads={"t1": [CLIENT_IN, mine_in, ours]})
    rw.import_sent_replies(svc, db)
    assert [r[0] for r in _rows(db) if r[1] == "practitioner"] == ["client@x.com"]


def test_dry_run_with_a_table_but_no_start_row_records_nothing(tmp_path):
    db = _db(tmp_path, start=None)
    from dashboard import db as _dbm, portal_chat
    with _dbm.connect(db) as cx:
        portal_chat.init_sent_seen_table(cx)
    rw.import_sent_replies(_FakeGmail(), db, dry_run=True)
    with _dbm.connect(db) as cx:
        assert portal_chat.sent_start_ms(cx, create=False) is None
