"""The tracking watcher finds a recipient by name in the People hub, then E4L. Never GHL.

people-08's check of 7 Dec 2026: a tracking draft said "No email on file" for a client
whose address the People hub had, because the watcher read GHL, the board, FileMaker and
Gmail, and never the hub or E4L. GHL is cancelled on 12 Dec 2026.

Every person here is invented. No client's real name or address is used.
"""
import sqlite3

import pytest

import cns_tracking_watcher as cns
from cns_tracking_watcher import handle_confirmation
from dashboard import tracking_name_lookup as tnl
from dashboard.tracking import init_tracking_schema, shipment_by_tracking

TRACKING = "9405530109355381515251"


def confirmation(name, street="77 FICTION LN", city_line="NOWHERE OR 97000-0000 US"):
    return f"""
<a href="x?orderUUID=019e3cbe-bd74-7a99-8876-2269d7f83860">order</a>
<td class="item-contents-column"><table><tr><td>
  <p class="bold">Priority Mail&#174;</p>
  <a href="x?tLabelsB08522452499405530109355381515251"> 4208522452499405530109355381515251</a>
  <p class="bold">Shipped To:</p>
  <p class="pt-5">{name}</p>
  <p class="pt-5">{street}</p>
  <p class="pt-5">{city_line}</p>
</td></tr></table></td><td class="item-total-column"><p>$11.99</p></td>
"""


def _people_table(cx):
    cx.execute("""CREATE TABLE people (
        id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,
        first_name TEXT DEFAULT '', last_name TEXT DEFAULT '', name TEXT DEFAULT '',
        phone TEXT DEFAULT '', address1 TEXT DEFAULT '', address2 TEXT DEFAULT '',
        city TEXT DEFAULT '', state TEXT DEFAULT '', zip TEXT DEFAULT '',
        country TEXT DEFAULT '', tags TEXT DEFAULT '[]', order_count INTEGER DEFAULT 0,
        last_order_date TEXT DEFAULT '')""")
    cx.commit()


def add_person(cx, email, name="", first="", last=""):
    cx.execute("INSERT INTO people (email, name, first_name, last_name) VALUES (?,?,?,?)",
               (email, name, first, last))
    cx.commit()


@pytest.fixture
def e4l(tmp_path, monkeypatch):
    """A fixture e4l.db. Never the real one on this Mac."""
    path = str(tmp_path / "e4l.db")
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE e4l_clients (client_id INTEGER PRIMARY KEY, name TEXT, "
                  "email TEXT, species TEXT)")
        c.execute("CREATE TABLE e4l_scans (scan_id INTEGER PRIMARY KEY, client_id INTEGER, "
                  "scan_date TEXT)")
    monkeypatch.setenv("E4L_DB", path)

    def add(name, email):
        with sqlite3.connect(path) as c:
            c.execute("INSERT INTO e4l_clients (name, email) VALUES (?,?)", (name, email))
    return add


@pytest.fixture
def cx(tmp_path, e4l):
    conn = sqlite3.connect(str(tmp_path / "chat_log.db"))
    init_tracking_schema(conn)
    _people_table(conn)
    yield conn
    conn.close()


def _capture():
    calls = []

    def fn(to, subject, html, text):
        calls.append({"to": to, "subject": subject, "html": html, "text": text})
        return f"id_{len(calls)}"
    fn.calls = calls
    return fn


def run(cx, name, harvest=None, addr=None, html=None):
    sends, drafts = _capture(), _capture()
    res = handle_confirmation(html or confirmation(name), "m1", cx,
                              lambda n: tnl.find_by_name(cx, n), drafts,
                              harvest_fn=harvest, send_fn=sends, auto_send=True,
                              dry_run=False,
                              address_resolve=(lambda s: addr) if addr is not None else None)
    return res[0], sends.calls, drafts.calls


# ── The 7 Dec case: a person only the People hub knows ─────────────────────

def test_a_hub_only_person_is_sent_their_tracking_email(cx):
    add_person(cx, "marian.doyle@example.com", name="Marian Doyle")
    r, sends, drafts = run(cx, "Marian Doyle")
    assert r["confidence"] == "hub" and r["status"] == "sent"
    assert [s["to"] for s in sends] == ["marian.doyle@example.com"] and drafts == []
    assert "No email on file" not in sends[0]["text"]


def test_a_hub_only_person_with_a_capitalised_label_and_first_last_columns(cx):
    """USPS prints labels in capitals, and many hub rows hold the name only in
    first_name and last_name."""
    add_person(cx, "marian.doyle@example.com", first="Marian", last="Doyle")
    r, sends, _ = run(cx, "MARIAN DOYLE")
    assert r["confidence"] == "hub" and [s["to"] for s in sends] == ["marian.doyle@example.com"]


def test_before_this_change_the_same_person_was_no_email_on_file(cx):
    """The failure being fixed: with no name source, the draft says No email on file."""
    add_person(cx, "marian.doyle@example.com", name="Marian Doyle")
    sends_, drafts_ = _capture(), _capture()
    res = handle_confirmation(confirmation("Marian Doyle"), "m1", cx, lambda n: None,
                              drafts_, send_fn=sends_, auto_send=True, dry_run=False)
    assert res[0]["status"] == "needs_review" and sends_.calls == []
    assert "No email on file for Marian Doyle" in drafts_.calls[0]["text"]


# ── Order: the hub, then E4L ───────────────────────────────────────────────

def test_an_e4l_only_person_is_found_after_the_hub(cx, e4l):
    e4l("Tobias Quill", "tobias.quill@example.com")
    r, sends, _ = run(cx, "Tobias Quill")
    assert r["confidence"] == "e4l" and [s["to"] for s in sends] == ["tobias.quill@example.com"]


def test_the_hub_decides_before_e4l(cx, e4l):
    add_person(cx, "hub.address@example.com", name="Tobias Quill")
    e4l("Tobias Quill", "e4l.address@example.com")
    r, sends, _ = run(cx, "Tobias Quill")
    assert r["confidence"] == "hub" and [s["to"] for s in sends] == ["hub.address@example.com"]


def test_ghl_is_never_called_by_the_runner(tmp_path, monkeypatch, e4l):
    """run_watch must not import or call the GHL name search any more."""
    from dashboard import ghl

    def _boom(*a, **k):
        raise AssertionError("the GHL name search was called")
    monkeypatch.setattr(ghl, "find_contact_by_name", _boom)
    from tests.test_cns_cron_endpoint import FakeGmail
    db_file = str(tmp_path / "w.db")
    with sqlite3.connect(db_file) as c:
        init_tracking_schema(c)
        _people_table(c)
        add_person(c, "cyndi.test@example.com", name="Cyndi O'Brien")
    sent = []
    monkeypatch.setattr(cns, "make_persist_contact", lambda: None)
    monkeypatch.setattr(cns, "make_ghl_send_fn",
                        lambda: (lambda **k: sent.append(k["to"]) or "msg_1"))
    summary = cns.run_watch(live=True, auto_send=True, days=1, db_file=db_file,
                            service=FakeGmail())
    assert summary["shipments"] == 1
    assert sent == ["cyndi.test@example.com"], "the hub's address was not used"


# ── Never guess between two people ─────────────────────────────────────────

def test_two_hub_people_with_one_name_and_different_emails_are_not_guessed(cx):
    add_person(cx, "first.lena@example.com", name="Lena Marsh")
    add_person(cx, "second.lena@example.com", first="Lena", last="Marsh")
    harvested = []
    r, sends, drafts = run(cx, "Lena Marsh",
                           harvest=lambda n: harvested.append(n) or {"email": "x@example.com"})
    assert sends == [] and r["status"] == "needs_review" and r["confidence"] == "conflict"
    assert harvested == [], "harvest is name-only and would pick one of them"
    assert "2 people in People hub" in r["review_reason"]
    assert drafts[0]["to"] is None


def test_two_e4l_people_with_one_name_are_not_guessed(cx, e4l):
    e4l("Lena Marsh", "first.lena@example.com")
    e4l("LENA MARSH", "second.lena@example.com")
    r, sends, _ = run(cx, "Lena Marsh")
    assert sends == [] and r["confidence"] == "conflict"
    assert "E4L" in r["review_reason"]


def test_a_hub_conflict_is_not_broken_by_e4l(cx, e4l):
    add_person(cx, "first.lena@example.com", name="Lena Marsh")
    add_person(cx, "second.lena@example.com", name="Lena Marsh ")
    e4l("Lena Marsh", "first.lena@example.com")
    r, sends, _ = run(cx, "Lena Marsh")
    assert sends == [] and r["confidence"] == "conflict"


def test_a_board_order_at_the_address_still_settles_a_name_conflict(cx):
    """The address is not a name guess. Glen, 2026-09-22: the address comes first."""
    add_person(cx, "first.lena@example.com", name="Lena Marsh")
    add_person(cx, "second.lena@example.com", name="Lena  Marsh")
    r, sends, _ = run(cx, "Lena Marsh",
                      addr={"email": "second.lena@example.com", "source": "board",
                            "conflict": False})
    assert [s["to"] for s in sends] == ["second.lena@example.com"]


def test_the_board_outranks_a_different_hub_email(cx):
    add_person(cx, "hub.address@example.com", name="Tobias Quill")
    r, sends, _ = run(cx, "Tobias Quill",
                      addr={"email": "board.address@example.com", "source": "board",
                            "conflict": False})
    assert [s["to"] for s in sends] == ["board.address@example.com"]


def test_filemaker_against_the_hub_is_a_conflict_naming_the_hub(cx):
    add_person(cx, "hub.address@example.com", name="Tobias Quill")
    r, sends, _ = run(cx, "Tobias Quill",
                      addr={"email": "fmp.address@example.com", "source": "fmp",
                            "conflict": False})
    assert sends == [] and r["confidence"] == "conflict"
    assert "People hub" in r["review_reason"] and "GHL" not in r["review_reason"]


# ── What counts as the same name ───────────────────────────────────────────

def test_a_longer_name_containing_the_label_is_not_a_match(cx):
    add_person(cx, "rose@example.com", name="Rosemarian Doyle")
    assert tnl.find_by_name(cx, "Marian Doyle") is None


def test_a_one_word_label_matches_nothing(cx):
    add_person(cx, "marian@example.com", name="Marian")
    assert tnl.find_by_name(cx, "Marian") is None


def test_an_unreadable_hub_is_never_guessed_past(tmp_path, e4l):
    """No people table: the read fails, E4L is not asked, and the box goes to review."""
    e4l("Tobias Quill", "tobias.quill@example.com")
    conn = sqlite3.connect(str(tmp_path / "bare.db"))
    init_tracking_schema(conn)
    found = tnl.find_by_name(conn, "Tobias Quill")
    assert found["confidence"] == "lookup-failed" and found["email"] is None
    r, sends, _ = run(conn, "Tobias Quill", harvest=lambda n: {"email": "x@example.com"})
    assert sends == [] and r["status"] == "needs_review"


def test_the_lookup_leaves_the_connection_row_factory_as_it_found_it(cx):
    add_person(cx, "marian.doyle@example.com", name="Marian Doyle")
    assert cx.row_factory is None
    tnl.find_by_name(cx, "Marian Doyle")
    assert cx.row_factory is None
    # A tuple-reading caller on the same connection still works.
    run(cx, "Marian Doyle")
    row = shipment_by_tracking(cx, TRACKING)
    assert row is not None


def test_a_second_person_spelled_with_other_spacing_still_makes_a_conflict(cx):
    """A narrow search would find only the first spelling and call it unique."""
    add_person(cx, "first.cyn@example.com", name="Cyndi O'Brien")
    add_person(cx, "second.cyn@example.com", name="Cyndi  O Brien")
    found = tnl.find_by_name(cx, "CYNDI O'BRIEN")
    assert found["confidence"] == "conflict" and found["email"] is None


def test_too_many_surname_rows_is_not_read_as_unique(cx, monkeypatch):
    monkeypatch.setattr(tnl, "_HUB_LIMIT", 3)
    for i in range(3):
        add_person(cx, f"p{i}@example.com", name=f"Person{i} Marsh")
    add_person(cx, "lena@example.com", name="Lena Marsh")
    found = tnl.find_by_name(cx, "Lena Marsh")
    assert found["confidence"] == "lookup-failed"


@pytest.mark.parametrize("label", ["Cyndi OBrien", "CYNDI O BRIEN", "Cyndi O'Brien"])
def test_every_spelling_of_a_label_finds_every_namesake(cx, label):
    """Round 2: a key of 'obrien' found only one of three spellings of one name."""
    add_person(cx, "a.cyn@example.com", name="Cyndi OBrien")
    add_person(cx, "b.cyn@example.com", name="Cyndi O Brien")
    add_person(cx, "c.cyn@example.com", name="Cyndi O'Brien")
    found = tnl.find_by_name(cx, label)
    assert found["confidence"] == "conflict" and "3 people" in found["reason"]


# ── Review round 1 ─────────────────────────────────────────────────────────

def test_an_accented_namesake_is_found_so_one_match_is_not_unique(cx):
    add_person(cx, "a.jm@example.com", name="José Muñoz")
    add_person(cx, "b.jm@example.com", name="Jose Munoz")
    found = tnl.find_by_name(cx, "JOSE MUNOZ")
    assert found["confidence"] == "conflict" and "2 people" in found["reason"]


def test_an_accented_hub_name_matches_a_plain_label(cx):
    add_person(cx, "a.jm@example.com", name="José Muñoz")
    assert tnl.find_by_name(cx, "JOSE MUNOZ")["email"] == "a.jm@example.com"


@pytest.mark.parametrize("label,key", [("CYNDI O'BRIEN", "br___"), ("JOSE MUNOZ", "m___z"),
                                       ("TOBIAS QUILL", "ll")])
def test_the_search_key(label, key):
    assert tnl._search_key(label) == key


@pytest.mark.parametrize("kind", ["corrupt", "no-table"])
def test_an_unreadable_e4l_is_never_guessed_past(tmp_path, monkeypatch, kind):
    path = tmp_path / "e4l.db"
    if kind == "corrupt":
        path.write_bytes(b"this is not a database" * 50)
    elif kind == "no-table":
        sqlite3.connect(str(path)).close()
    monkeypatch.setenv("E4L_DB", str(path))
    conn = sqlite3.connect(str(tmp_path / "chat_log.db"))
    init_tracking_schema(conn)
    _people_table(conn)
    found = tnl.find_by_name(conn, "Tobias Quill")
    assert found["confidence"] == "lookup-failed" and found["source"] == "E4L"
    harvested = []
    r, sends, _ = run(conn, "Tobias Quill",
                      harvest=lambda n: harvested.append(n) or {"email": "x@example.com"})
    assert sends == [] and harvested == [] and r["status"] == "needs_review"


# ── Review round 3 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["Mary Ono", "John Smith III", "Ann Coe"])
def test_a_surname_of_only_accentable_letters_is_still_looked_up(cx, name):
    add_person(cx, "a.x@example.com", name=name)
    add_person(cx, "b.x@example.com", name=f"{name} ")
    found = tnl.find_by_name(cx, name.upper())
    assert found is not None and found["confidence"] == "conflict"


def test_e4l_at_its_limit_is_not_read_as_unique(cx, e4l, monkeypatch):
    monkeypatch.setattr(tnl, "_E4L_LIMIT", 2)
    e4l("Tobias Quill", "t@example.com")
    e4l("Anna Quill", "a@example.com")
    assert tnl.find_by_name(cx, "Tobias Quill")["confidence"] == "lookup-failed"


def test_e4l_without_its_scans_table_is_unreadable(tmp_path, monkeypatch):
    path = str(tmp_path / "e4l.db")
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE e4l_clients (client_id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
    monkeypatch.setenv("E4L_DB", path)
    conn = sqlite3.connect(str(tmp_path / "chat_log.db"))
    _people_table(conn)
    assert tnl.find_by_name(conn, "Tobias Quill")["confidence"] == "lookup-failed"


def test_a_raising_name_lookup_is_never_guessed_past(cx):
    def boom(name):
        raise RuntimeError("lookup down")
    harvested = []
    sends, drafts = _capture(), _capture()
    res = handle_confirmation(confirmation("Tobias Quill"), "m1", cx, boom, drafts,
                              harvest_fn=lambda n: harvested.append(n) or {"email": "x@example.com"},
                              send_fn=sends, auto_send=True, dry_run=False)
    assert sends.calls == [] and harvested == [] and res[0]["status"] == "needs_review"


def test_a_failing_ghl_contact_save_does_not_stop_the_tracking_email(cx):
    def persist(identity, name):
        raise RuntimeError("GHL cancelled")
    sends, drafts = _capture(), _capture()
    res = handle_confirmation(confirmation("Tobias Quill"), "m1", cx, lambda n: None, drafts,
                              harvest_fn=lambda n: {"email": "tq@example.com"},
                              persist_contact=persist, send_fn=sends, auto_send=True,
                              dry_run=False)
    assert [s["to"] for s in sends.calls] == ["tq@example.com"] and res[0]["status"] == "sent"


# ── e4l.db absent on this host (production, 7 Dec 2026) ───────────────────

def test_an_absent_e4l_is_skipped_and_the_harvest_still_runs(tmp_path, monkeypatch):
    """Production has no e4l.db until the db-sync runs. Absent must not send every
    name the hub misses to review; it falls through as before E4L was added."""
    monkeypatch.setenv("E4L_DB", str(tmp_path / "absent-e4l.db"))
    conn = sqlite3.connect(str(tmp_path / "chat_log.db"))
    init_tracking_schema(conn)
    _people_table(conn)
    stats = {}
    assert tnl.find_by_name(conn, "Tobias Quill", stats=stats) is None
    assert stats == {"e4l_absent": 1}
    r, sends, _ = run(conn, "Tobias Quill", harvest=lambda n: {"email": "tq@example.com"})
    assert r["confidence"] == "harvested" and [s["to"] for s in sends] == ["tq@example.com"]


def test_an_absent_e4l_still_lets_the_address_step_send(tmp_path, monkeypatch):
    monkeypatch.setenv("E4L_DB", str(tmp_path / "absent-e4l.db"))
    conn = sqlite3.connect(str(tmp_path / "chat_log.db"))
    init_tracking_schema(conn)
    _people_table(conn)
    r, sends, _ = run(conn, "Tobias Quill",
                      addr={"email": "fmp.tq@example.com", "source": "fmp", "conflict": False})
    assert r["confidence"] == "address-fmp" and [s["to"] for s in sends] == ["fmp.tq@example.com"]


def test_an_absent_e4l_is_logged_once_per_run_with_a_count(tmp_path, monkeypatch, capsys):
    from tests.test_cns_cron_endpoint import FakeGmail
    monkeypatch.setenv("E4L_DB", str(tmp_path / "absent-e4l.db"))
    db_file = str(tmp_path / "w.db")
    with sqlite3.connect(db_file) as c:
        init_tracking_schema(c)
        _people_table(c)
    monkeypatch.setattr(cns, "make_persist_contact", lambda: None)
    summary = cns.run_watch(live=False, days=1, db_file=db_file, service=FakeGmail())
    out = capsys.readouterr().out
    assert summary["e4l_absent_lookups"] >= 1
    assert out.count("e4l.db absent on this host") == 1
    assert "@" not in out.split("e4l.db absent")[1].splitlines()[0]
