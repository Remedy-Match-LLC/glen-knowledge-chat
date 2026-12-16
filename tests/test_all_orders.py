"""The All Orders page (card #1243): one read-only list of live and past orders."""
import json
import sqlite3
from pathlib import Path

import pytest

from dashboard import all_orders as ao, fmp_orders, orders

ROOT = Path(__file__).resolve().parent.parent
H = {"X-Console-Key": "test-secret"}


def _store(n, **k):
    return {"store_number": n, "order_code": "ABC", "ordered_on": "2024-05-17", "email": "Ann@x.com",
            "name": "Ann", "total_cents": 8994, "payment": "Credit Card",
            "items": [{"name": "Drops", "qty": "2", "price": "$39.97", "total": "$79.94"}], **k}


def _fill(cx):
    fmp_orders.ensure_tables(cx)
    orders.init_orders_table(cx)
    ao.init_table(cx)
    cx.execute("INSERT INTO fmp_clients (id_pk,name_first,name_last,email) VALUES ('1','Ann','Lee','ann@x.com')")

    def inv(i, d, st, t, cid="1"):
        cx.execute("INSERT INTO fmp_invoices (id_pk,id_fk_client,invoice_date,status,total) VALUES (?,?,?,?,?)",
                   (i, cid, d, st, t))
    inv("23", "1999-05-21", "Historical", "10")
    inv("23", "2022-01-01", "Active", "20")             # the other file's own number 23
    inv("17000", "2024-12-14", "Active", "700", "")     # one number used twice: both stay
    inv("17000", "2025-01-11", "Active", "700", "")
    inv("900", "2024-05-20", "Active", "89.94")         # store order 184, typed in later
    inv("901", "2024-07-01", "Active", "55")            # near store order 185, other total
    for a, i, d in (("healing-oasis:5", "23", "Old tea"), ("77", "23", "New tea")):
        cx.execute("INSERT INTO fmp_invoice_items (id_pk,id_fk_invoice,description,qty,ext_price) "
                   "VALUES (?,?,?,'1','10')", (a, i, d))
    ao.add_store_orders(cx, [ao.clean_store_order(_store(184)),
                             ao.clean_store_order(_store(185, ordered_on="2024-07-03"))])
    cx.execute("INSERT INTO orders (id,created_at,source,external_ref,email,name,items_json,total_cents,status) "
               "VALUES (5,'2026-12-01T00:00:00','groovekart','1030','bo@x.com','Bo',?,1000,'new')",
               (json.dumps([{"name": "Mat", "stock_qty": 3}]),))
    cx.commit()


@pytest.fixture
def cx(tmp_path):
    c = sqlite3.connect(tmp_path / "t.db")
    _fill(c)
    yield c
    c.close()


def _by(entries, number):
    return [e for e in entries if e["number"] == number]


def test_every_record_is_counted_and_both_invoices_17000_show(cx):
    rows, counts = ao.build(cx)
    assert counts["records"] == 9 == sum(counts["by_place"].values())
    assert counts["by_place"] == {ao.REMEDY_MATCH: 5, ao.HEALING_OASIS: 1, ao.STORE: 3}
    assert [e["date"] for e in _by(rows, "17000")] == ["2025-01-11", "2024-12-14"]
    assert rows[0]["date"] == "2026-12-01" and rows[-1]["date"] == "1999-05-21"


def test_a_store_order_typed_into_filemaker_shows_once(cx):
    rows, counts = ao.build(cx)
    (one,) = _by(rows, "184")
    assert (one["placed"], one["also_in"], one["maybe_same"]) == (ao.STORE, [
        {"place": ao.REMEDY_MATCH, "number": "900", "key": "rm:900:1", "date": "2024-05-20"}], False)
    assert not _by(rows, "900") and counts["joined"] == 1
    assert ao.search(rows, q="900")[0] == [one] == ao.search(rows, q="#184")[0]


def test_a_different_total_is_marked_not_joined(cx):
    rows, _ = ao.build(cx)
    assert _by(rows, "185")[0]["maybe_same"] and _by(rows, "901")[0]["maybe_same"]
    assert not _by(rows, "1030")[0]["maybe_same"]


def test_orders_more_than_14_days_apart_stay_apart(cx):
    cx.execute("UPDATE fmp_invoices SET invoice_date='2024-06-01' WHERE id_pk='900'")
    rows, _ = ao.build(cx)
    assert _by(rows, "900") and not _by(rows, "184")[0]["also_in"]


def test_one_invoice_is_never_joined_to_two_store_orders(cx):
    ao.add_store_orders(cx, [ao.clean_store_order(_store(186))])
    rows, counts = ao.build(cx)
    assert len(_by(rows, "184")) == len(_by(rows, "186")) == 1 and counts["joined"] == 1


def test_lines_come_from_the_right_file(cx):
    assert [x["name"] for x in ao.lines(cx, "ho:23:1")] == ["Old tea"]
    assert [x["name"] for x in ao.lines(cx, "rm:23:1")] == ["New tea"]
    assert ao.lines(cx, "store:184")[0]["qty"] == "2"
    assert ao.lines(cx, "app:5") == [{"name": "Mat", "qty": "3", "total": ""}]
    for bad in ("", "x:1", "app:zz"):
        with pytest.raises(ValueError):
            ao.lines(cx, bad)


def test_search(cx):
    rows, _ = ao.build(cx)
    assert ao.search(rows, q="17000")[1] == 2
    assert ao.search(rows, q="BO")[1] == 1
    assert ao.search(rows, place=ao.REMEDY_MATCH)[1] == 5      # a joined one counts in both
    assert len(ao.search(rows, limit=2, offset=1)[0]) == 2


def test_a_stored_order_is_never_changed(cx):
    assert ao.add_store_orders(cx, [ao.clean_store_order(_store(184, name="Other"))]) == 0
    assert cx.execute("SELECT name FROM past_store_orders WHERE store_number=184").fetchone()[0] == "Ann"


@pytest.mark.parametrize("bad", [
    {"store_number": "8"}, {"store_number": True}, {"store_number": 0}, {"total_cents": -1}, {"store_number": 2**31},
    {"ordered_on": "05-17-2024"}, {"name": None}, {"items": "x"}, {"items": [{"name": "a"}]}])
def test_a_bad_row_is_refused(bad):
    with pytest.raises(ValueError):
        ao.clean_store_order(_store(1, **bad))


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as appmod
    db = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(appmod, "LOG_DB", db)
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "test-secret")
    monkeypatch.setenv("CONSOLE_SECRET", "test-secret")
    c = sqlite3.connect(db)
    _fill(c)
    c.close()
    appmod.app.config["TESTING"] = True
    t = appmod.app.test_client()
    t.db = db
    return t


def test_both_routes_need_the_owner(client):
    assert client.get("/api/console/all-orders").status_code == 401
    assert client.post("/api/console/past-store-orders", json={"orders": [_store(9)]}).status_code == 401


def test_the_list_and_its_lines(client):
    d = client.get("/api/console/all-orders?limit=3", headers=H).get_json()
    assert d["ok"] and len(d["orders"]) == 3 and d["total"] == 8
    assert client.get("/api/console/all-orders?key_of=store:184", headers=H).get_json()["lines"]
    assert client.get("/api/console/all-orders?key_of=app:zz", headers=H).status_code == 404
    assert client.get("/api/console/all-orders?limit=x", headers=H).status_code == 400


def test_the_import_previews_then_writes_only_its_own_table(client):
    def tables():
        with sqlite3.connect(client.db) as c:
            return {t: c.execute(f"SELECT * FROM {t}").fetchall()
                    for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    before, body = tables(), {"orders": [_store(9), _store(184)]}
    r = client.post("/api/console/past-store-orders", json=body, headers=H).get_json()
    assert r == {"ok": True, "committed": False, "received": 2, "added": 1} and tables() == before
    assert client.post("/api/console/past-store-orders?commit=1", json=body, headers=H).get_json()["added"] == 1
    after = tables()
    assert [t for t in after if after[t] != before.get(t)] == ["past_store_orders"]


@pytest.mark.parametrize("body", [None, {}, {"orders": []}, {"orders": [1]}, {"orders": [_store(9), _store(9)]}])
def test_the_import_refuses_a_bad_body(client, body):
    assert client.post("/api/console/past-store-orders?commit=1", json=body, headers=H).status_code == 400


def test_nothing_else_reads_the_past_store_orders():
    """Stock, sales, reports and mail must never see them (the card's promise)."""
    users = {p.name for p in [ROOT / "app.py", *(ROOT / "dashboard").glob("*.py")]
             if "past_store_orders" in p.read_text(errors="replace").replace("api_console_past_store_orders", "")}
    # person_merge_discover only names it, to leave it as it is.
    assert users <= {"all_orders.py", "app.py", "person_merge_discover.py"}
    src = (ROOT / "app.py").read_text()
    assert not [l for l in src.splitlines() if "past_store_orders" in l and "SELECT" in l.upper()]


def test_the_page_is_served_and_linked(client):
    assert "Originally placed" in client.get("/console/all-orders").get_data(as_text=True)
    assert "/console/all-orders" in (ROOT / "static" / "op-nav.js").read_text()


def _app(cx, oid, day, cents, email="ann@x.com"):
    cx.execute("INSERT INTO orders (id,created_at,source,external_ref,email,name,items_json,total_cents,status) "
               "VALUES (?,?,'in-house',?,?,'Ann','[]',?,'shipped')", (oid, day, f"r{oid}", email, cents))


def test_a_chain_never_joins_orders_more_than_14_days_apart(cx):
    """Store 17 May, FileMaker 20 May, app 2 June: each near the next, 16 days end to end."""
    _app(cx, 50, "2024-06-02", 8994)
    rows, counts = ao.build(cx)
    assert counts["joined"] == 1 and _by(rows, "50") and [a["number"] for a in _by(rows, "184")[0]["also_in"]] == ["900"]


def test_a_joined_order_is_still_marked_beside_a_different_total(cx):
    _app(cx, 51, "2024-05-18", 11000)
    rows, _ = ao.build(cx)
    assert _by(rows, "51")[0]["maybe_same"] and _by(rows, "184")[0]["maybe_same"]


def test_the_live_record_leads_when_the_store_number_matches(cx):
    ao.add_store_orders(cx, [ao.clean_store_order(_store(1030, ordered_on="2026-11-30", total_cents=1000))])
    (one,) = _by(ao.build(cx)[0], "1030")
    assert one["keys"] == ["app:5", "store:1030"]


def test_a_matching_store_number_with_another_total_shows_both_marked(cx):
    ao.add_store_orders(cx, [ao.clean_store_order(_store(1030, ordered_on="2026-11-30", total_cents=999))])
    two = _by(ao.build(cx)[0], "1030")
    assert len(two) == 2 and all(e["maybe_same"] for e in two)


def test_shared_invoice_numbers_are_counted_per_file(cx):
    assert [ao.sharing(cx, k) for k in ("rm:17000:1", "rm:23:1", "ho:23:1", "store:184")] == [2, 1, 1, 1]
    cx.execute("INSERT INTO fmp_invoices (id_pk,status) VALUES ('23','Historical')")
    assert [ao.sharing(cx, k) for k in ("rm:23:1", "ho:23:1")] == [1, 2]


def test_each_file_keys_its_own_items(cx):
    """The keys build() gives out, not hand-written ones, open the right file's items."""
    got = {e["placed"]: ao.lines(cx, e["keys"][0])[0]["name"] for e in _by(ao.build(cx)[0], "23")}
    assert got == {ao.HEALING_OASIS: "Old tea", ao.REMEDY_MATCH: "New tea"}


def test_exactly_14_days_joins_and_15_does_not(cx):
    for day, joined in (("2024-05-31", 1), ("2024-06-01", 0)):
        cx.execute("UPDATE fmp_invoices SET invoice_date=? WHERE id_pk='900'", (day,))
        assert ao.build(cx)[1]["joined"] == joined, day


def test_blank_emails_free_and_cancelled_orders_never_pair(cx):
    base = ao.build(cx)[1]
    cx.execute("INSERT INTO fmp_invoices (id_pk,id_fk_client,invoice_date,status,total) "
               "VALUES ('950','','2024-03-01','Historical','25'), ('951','1','2023-03-01','Active','0')")
    _app(cx, 60, "2024-03-01", 2500, email="")
    _app(cx, 61, "2023-03-01", 0)
    _app(cx, 62, "2024-07-01", 5500)
    cx.execute("UPDATE orders SET status='cancelled' WHERE id=62")
    now = ao.build(cx)[1]
    assert (now["joined"], now["maybe_same"]) == (base["joined"], base["maybe_same"])
    assert now["shown"] == base["shown"] + 5


def test_an_invoice_with_no_client_shows_no_name(cx):
    cx.execute("INSERT INTO fmp_clients (id_pk,name_first,name_last,email) VALUES ('','Not','Them','not@x.com')")
    assert {(e["name"], e["email"]) for e in _by(ao.build(cx)[0], "17000")} == {("", "")}


def test_a_client_number_with_two_people_shows_both_and_joins_nothing(cx):
    cx.execute("INSERT INTO fmp_clients (id_pk,name_first,name_last,email) VALUES ('1','Zed','Roe','zed@x.com')")
    rows, counts = ao.build(cx)
    (one,) = _by(rows, "900")
    assert (one["name"], one["email"]) == ("Ann Lee or Zed Roe", "ann@x.com or zed@x.com")
    assert counts["joined"] == 0 and ao.search(rows, q="zed@x.com")[1] > 0


def test_a_replaced_order_says_so(cx):
    orders.init_orders_table(cx)
    if "superseded_by_order_id" not in [r[1] for r in cx.execute("PRAGMA table_info(orders)")]:
        cx.execute("ALTER TABLE orders ADD COLUMN superseded_by_order_id INTEGER")
    _app(cx, 70, "2026-01-01", 100)
    cx.execute("UPDATE orders SET superseded_by_order_id=71 WHERE id=70")
    assert _by(ao.build(cx)[0], "70")[0]["status"] == "replaced by order 71"
