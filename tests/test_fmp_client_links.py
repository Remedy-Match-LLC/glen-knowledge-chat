"""FileMaker clients linked to one app person by exact unique name (Glen, card #844,
2026-12-08): "Link 31 FileMaker clients (437 old invoices) to their app record by exact
unique name, so those invoices show in their portal?"

A link shows a client's invoices to the linked email only. A lookup by the FileMaker
row's own household email is unchanged. All names and emails here are invented.
"""
import json
import os
import sqlite3

import pytest

from dashboard import biofield_dispensed as disp
from dashboard import client_email_fills as cef
from dashboard import fmp_client_links as fl
from dashboard import fmp_orders as fo

HOUSE = "plumhouse@example.com"
ANN = "ann.plum@example.com"


def _db(tmp_path):
    cx = sqlite3.connect(str(tmp_path / "l.db"))
    fo.ensure_tables(cx)
    cef.ensure_table(cx)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, first_name TEXT, "
               "last_name TEXT, name TEXT)")
    clients = [
        ("100", "Ann", "Plum", "", HOUSE),           # links to ANN
        ("101", "Bob", "Plum", "", HOUSE),           # same household, no person
        ("200", "Cara", "Firm", "Acme Supply", "cara.firm@acme.example"),
        ("300", "Dan", "Twin", "", "twin1@example.com"),
        ("301", "Dan", "Twin", "", "twin2@example.com"),
        ("400", "Eve", "Many", "", "evehouse@example.com"),
        ("500", "Fay", "Taken", "", "fayhouse@example.com"),
        ("501", "Gus", "Other", "", "fay@example.com"),
        ("600", "Hal", "Ready", "", "hal@example.com"),
        ("700", "Ivy", "Pair", "", "pairhouse@example.com"),
        ("701", "Jon", "Pair", "", "pairhouse@example.com"),
    ]
    for cid, f, l, co, em in clients:
        cx.execute("INSERT INTO fmp_clients(id_pk,name_first,name_last,company,email) "
                   "VALUES(?,?,?,?,?)", (cid, f, l, co, em))
    invoices = {"100": 3, "101": 1, "200": 1, "300": 1, "301": 1, "400": 1, "500": 1,
                "600": 1, "700": 1, "701": 1}
    for cid, n in invoices.items():
        for k in range(n):
            cx.execute("INSERT INTO fmp_invoices(id_pk,id_fk_client,invoice_date,status,total,"
                       "outstanding) VALUES(?,?,?,?,?,?)",
                       (f"i{cid}-{k}", cid, f"2014-0{k + 1}-01", "Historical", "50", "0"))
    cx.execute("INSERT INTO fmp_invoice_items(id_pk,id_fk_invoice,description,qty) "
               "VALUES('li1','i100-0','Remedy','2')")
    people = [
        (ANN, "Ann", "Plum"),
        ("cara@example.com", "Cara", "Firm"),
        ("dan@example.com", "Dan", "Twin"),
        ("eve1@example.com", "Eve", "Many"),
        ("eve2@example.com", "Eve", "Many"),
        ("fay@example.com", "Fay", "Taken"),
        ("hal@example.com", "Hal", "Ready"),
        ("pair@example.com", "Ivy", "Pair"),
        ("pair@example.com", "Jon", "Pair"),
    ]
    for em, f, l in people:
        cx.execute("INSERT INTO people(email,first_name,last_name,name) VALUES(?,?,?,?)",
                   (em, f, l, f"{f} {l}"))
    cx.commit()
    return cx


def _ids(cx, email, fills=False):
    return sorted(r["client"]["id"] for r in fo.client_order_history(cx, email=email, fills=fills))


def test_plan_links_only_the_one_unique_name_match(tmp_path):
    cx = _db(tmp_path)
    plan = fl.plan_links(cx)
    assert plan["links"] == [{"fmp_client_id": "100", "email": ANN, "invoices": 3}]
    c = plan["counts"]
    assert c["links"] == 1 and c["link_invoices"] == 3
    assert c["has_company"] == 1
    assert c["name_not_unique_in_fmp"] == 2
    assert c["several_people_by_name"] == 1
    assert c["person_email_on_other_client"] == 1
    assert c["already_by_email"] == 1
    assert c["email_claimed_twice"] == 2
    assert c["no_person_by_name"] == 1


def test_plan_treats_an_address_inside_a_multi_address_field_as_taken(tmp_path):
    cx = _db(tmp_path)
    cx.execute("UPDATE fmp_clients SET email=? WHERE id_pk='501'",
               (f"gus@example.com; {ANN}",))
    cx.commit()
    assert ANN not in [p["email"] for p in fl.plan_links(cx)["links"]]


def test_plan_excludes_an_id_whose_duplicate_rows_disagree_on_email(tmp_path):
    cx = _db(tmp_path)
    for em in ("kimhouse@example.com", "kimother@example.com"):
        cx.execute("INSERT INTO fmp_clients(id_pk,name_first,name_last,email) "
                   "VALUES('800','Kim','Dup',?)", (em,))
    cx.execute("INSERT INTO fmp_invoices(id_pk,id_fk_client) VALUES('i800','800')")
    cx.execute("INSERT INTO people(email,first_name,last_name) "
               "VALUES('kim@example.com','Kim','Dup')")
    cx.commit()
    plan = fl.plan_links(cx)
    assert "800" not in [p["fmp_client_id"] for p in plan["links"]]
    assert plan["counts"]["dup_id_conflict"] == 1


def test_plan_treats_a_filled_email_as_taken(tmp_path):
    cx = _db(tmp_path)
    cx.execute("INSERT INTO fmp_clients(id_pk,name_first,name_last,email) "
               "VALUES('900','Zed','Nobody','')")
    cef.apply(cx, [{"fmp_client_id": "900", "email": ANN, "source": "e4l"}])
    assert fl.plan_links(cx)["links"] == []


def test_a_link_shows_by_the_linked_email(tmp_path):
    cx = _db(tmp_path)
    assert _ids(cx, ANN) == []
    assert fl.apply_links(cx, fl.plan_links(cx)["links"]) == 1
    assert _ids(cx, ANN) == ["100"]
    assert _ids(cx, ANN.upper(), fills=True) == ["100"]
    got = fo.client_order_history(cx, email=ANN)
    assert len(got[0]["orders"]) == 3


def test_a_link_never_shows_to_an_unrelated_email(tmp_path):
    cx = _db(tmp_path)
    fl.apply_links(cx, fl.plan_links(cx)["links"])
    assert _ids(cx, "bob.plum@example.com") == []
    assert _ids(cx, "plum@example.com") == []
    assert _ids(cx, "%") == []
    assert _ids(cx, "") == []


def test_the_household_email_lookup_is_unchanged(tmp_path):
    cx = _db(tmp_path)
    before = (fo.client_order_history(cx, email=HOUSE),
              fo.client_order_history(cx, email=HOUSE, fills=True))
    fl.apply_links(cx, fl.plan_links(cx)["links"])
    after = (fo.client_order_history(cx, email=HOUSE),
             fo.client_order_history(cx, email=HOUSE, fills=True))
    assert after == before
    assert sorted(r["client"]["id"] for r in after[0]) == ["100", "101"]


def test_a_link_stands_down_when_the_email_reaches_a_filemaker_row(tmp_path):
    cx = _db(tmp_path)
    fl.apply_links(cx, fl.plan_links(cx)["links"])
    cx.execute("UPDATE fmp_clients SET email=? WHERE id_pk='501'", (f" {ANN.upper()} ",))
    cx.commit()
    assert _ids(cx, ANN) == []


def test_a_link_stands_down_when_a_fill_gives_the_email_to_another_client(tmp_path):
    cx = _db(tmp_path)
    fl.apply_links(cx, fl.plan_links(cx)["links"])
    cx.execute("INSERT INTO fmp_clients(id_pk,name_first,name_last,email) "
               "VALUES('900','Zed','Nobody','')")
    cef.apply(cx, [{"fmp_client_id": "900", "email": ANN, "source": "e4l"}])
    assert "100" not in _ids(cx, ANN, fills=True)
    assert "100" not in _ids(cx, ANN)


def test_a_missing_links_table_leaves_the_lookup_working(tmp_path):
    cx = _db(tmp_path)
    cx.execute("DROP TABLE fmp_client_links")
    cx.commit()
    assert _ids(cx, HOUSE) == ["100", "101"]
    assert cx.execute("SELECT count(*) FROM fmp_clients").fetchone()[0] == 11


def test_apply_is_idempotent_and_one_email_links_one_client(tmp_path):
    cx = _db(tmp_path)
    links = fl.plan_links(cx)["links"]
    assert fl.apply_links(cx, links) == 1
    assert fl.apply_links(cx, links) == 0
    assert fl.apply_links(cx, [{"fmp_client_id": "101", "email": ANN}]) == 0
    assert cx.execute("SELECT count(*) FROM fmp_client_links").fetchone()[0] == 1
    assert fl.plan_links(cx)["counts"]["already_linked"] == 1
    assert fl.plan_links(cx)["links"] == []


def test_ensure_tables_creates_the_links_table_idempotently(tmp_path):
    cx = sqlite3.connect(str(tmp_path / "e.db"))
    fo.ensure_tables(cx)
    fo.ensure_tables(cx)
    cols = [r[1] for r in cx.execute("PRAGMA table_info(fmp_client_links)").fetchall()]
    assert cols == ["fmp_client_id", "email", "source", "created_at"]


def test_the_action_dry_run_returns_counts_only_and_writes_nothing(tmp_path):
    from dashboard.actions import get_action
    from dashboard.rbac import OWNER
    cx = _db(tmp_path)
    a = get_action("orders.link_fmp_clients_by_name")
    assert a.permission == (OWNER,)
    out = a.executor({}, {"cx": cx})
    assert out["dry_run"] is True and out["written"] == 0
    assert out["counts"]["links"] == 1
    assert set(out) == {"dry_run", "counts", "written", "message"}
    assert all(isinstance(v, int) for v in out["counts"].values())
    dumped = json.dumps(out).lower()
    for secret in ("@", "plum", "ann", "100"):
        assert secret not in dumped
    assert cx.execute("SELECT count(*) FROM fmp_client_links").fetchone()[0] == 0


def test_the_action_commit_needs_the_reviewed_count(tmp_path):
    from dashboard.actions import get_action
    cx = _db(tmp_path)
    a = get_action("orders.link_fmp_clients_by_name")
    with pytest.raises(ValueError):
        a.executor({"commit": True}, {"cx": cx})
    with pytest.raises(ValueError):
        a.executor({"commit": True, "expect": 2}, {"cx": cx})
    assert cx.execute("SELECT count(*) FROM fmp_client_links").fetchone()[0] == 0
    out = a.executor({"commit": True, "expect": 1}, {"cx": cx})
    assert out["written"] == 1 and "@" not in json.dumps(out)
    assert _ids(cx, ANN) == ["100"]


def test_loading_the_order_actions_registers_the_link_action():
    """app.py imports dashboard.orders for the order actions; that import must bring
    this action with it. A fresh interpreter, so this file's own import cannot help."""
    import subprocess
    import sys
    code = ("import dashboard.orders\n"
            "from dashboard.actions import get_action\n"
            "print(get_action('orders.link_fmp_clients_by_name') is not None)")
    out = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True,
                         cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert out.stdout.strip() == "True", out.stderr[-500:]


def test_the_action_is_owner_only_through_dispatch(tmp_path):
    from dashboard import dispatch
    from dashboard.rbac import Actor
    cx = _db(tmp_path)
    res = dispatch.dispatch_action(cx, "orders.link_fmp_clients_by_name", {},
                                   Actor(role="va", name="va"))
    assert res["status"] == "denied"


def test_the_dispensed_name_filter_still_applies_to_a_linked_client(tmp_path):
    cx = _db(tmp_path)
    fl.apply_links(cx, fl.plan_links(cx)["links"])
    hist = fo.client_order_history(cx, email=ANN)
    assert len(disp.fmp_orders_for(hist, "Ann Plum", ANN)) == 3
    assert disp.fmp_orders_for(hist, "Someone Else", ANN) == []


def test_the_console_client_view_sees_the_link(tmp_path):
    from dashboard import client_360
    cx = _db(tmp_path)
    cx.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, email TEXT, status TEXT, "
               "created_at TEXT)")
    cx.commit()
    fl.apply_links(cx, fl.plan_links(cx)["links"])
    inv = client_360._invoices(cx, ANN)
    assert [c["client"]["id"] for c in inv["fmp"]] == ["100"]
    assert len(inv["legacy_orders"]) == 3


PG_DSN = os.environ.get("FMP_LINKS_PG_TEST_DSN")


@pytest.mark.skipif(not PG_DSN, reason="FMP_LINKS_PG_TEST_DSN not set (a throwaway database)")
def test_postgres_links_lookup_and_a_missing_table_keeps_the_connection_usable(monkeypatch):
    """Prod is Postgres. A failed read there aborts the whole transaction, so the link
    read must sit in a savepoint; sqlite cannot catch a lost one."""
    monkeypatch.setenv("DB_BACKEND", "postgres")
    monkeypatch.setenv("PG_DSN", PG_DSN)
    from dashboard import db
    tables = ("fmp_client_links", "client_email_fills", "people", "fmp_clients",
              "fmp_invoices", "fmp_invoice_items", "fmp_client_addresses")
    cx = db.connect("unused")
    try:
        for t in tables:
            cx.execute(f"DROP TABLE IF EXISTS {t}")
        cx.commit()
        fo.ensure_tables(cx)
        fo.ensure_tables(cx)
        cef.ensure_table(cx)
        cx.execute("CREATE TABLE people (id SERIAL PRIMARY KEY, email TEXT, first_name TEXT, "
                   "last_name TEXT, name TEXT)")
        for cid, f, l, em in (("100", "Ann", "Plum", HOUSE), ("101", "Bob", "Plum", HOUSE)):
            cx.execute("INSERT INTO fmp_clients(id_pk,name_first,name_last,company,email) "
                       "VALUES(?,?,?,'',?)", (cid, f, l, em))
            cx.execute("INSERT INTO fmp_invoices(id_pk,id_fk_client,invoice_date) "
                       "VALUES(?,?,'2014-01-01')", ("i" + cid, cid))
        cx.execute("INSERT INTO people(email,first_name,last_name,name) "
                   "VALUES(?,?,?,?)", (ANN, "Ann", "Plum", "Ann Plum"))
        cx.commit()
        plan = fl.plan_links(cx)
        assert [p["fmp_client_id"] for p in plan["links"]] == ["100"]
        assert fl.apply_links(cx, plan["links"]) == 1
        assert fl.apply_links(cx, plan["links"]) == 0
        assert _ids(cx, ANN) == ["100"]
        assert _ids(cx, ANN, fills=True) == ["100"]
        assert _ids(cx, "other@example.com") == []
        assert _ids(cx, HOUSE) == ["100", "101"]
        cx.execute("DROP TABLE fmp_client_links")
        cx.commit()
        assert _ids(cx, ANN) == []
        assert _ids(cx, HOUSE) == ["100", "101"]
        assert cx.execute("SELECT 1").fetchone()[0] == 1
    finally:
        cx.rollback()
        for t in tables:
            cx.execute(f"DROP TABLE IF EXISTS {t}")
        cx.commit()
        cx.close()
