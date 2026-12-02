"""Owner route: set one person's stored address, whole, from one of their orders.

2026-12-01: Steve Fox's record held a Pinole city on a Newton street and ZIP. Glen ruled
his Hercules address permanent, and no route could correct a stored address without
creating an order."""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

from dashboard import rbac as _rbac

HERC = {"name": "Steve Fox", "address1": "1 Bay Rd", "address2": "City of Hercules",
        "city": "HERCULES", "state": "CA", "zip": "94547-1771", "country": "us"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    db = str(tmp_path / "chat_log.db")
    from dashboard import orders as O, customers as C
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        cx.execute("""CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL, first_name TEXT DEFAULT '', last_name TEXT DEFAULT '',
            name TEXT DEFAULT '', phone TEXT DEFAULT '', city TEXT DEFAULT '',
            state TEXT DEFAULT '', country TEXT DEFAULT '', island TEXT DEFAULT '',
            created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '')""")
        C.add_people_address_columns(cx)
        O.init_orders_table(cx)
        cx.execute("INSERT INTO people (email, name, address1, address2, city, state, zip, country)"
                   " VALUES ('s@x.com','Steve Fox','12 Elm St','Apt. 305','Pinole','CA','02459','US')")
        cx.execute("INSERT INTO people (email, name) VALUES ('o@x.com','Other')")
        O.upsert_order(cx, source="in-house", external_ref="INH-341", email="s@x.com",
                       name="Steve Fox", address=HERC)
        O.upsert_order(cx, source="in-house", external_ref="INH-9", email="o@x.com",
                       name="Other", address=HERC)
        O.upsert_order(cx, source="in-house", external_ref="INH-10", email="s@x.com",
                       name="Steve Fox", address={"city": "Pinole"})
        cx.commit()
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        import app as appmod
        importlib.reload(appmod)
    except Exception as e:
        pytest.skip(f"app not importable: {e}")
    monkeypatch.setattr(appmod, "LOG_DB", db)
    appmod.app.config["TESTING"] = True
    monkeypatch.setattr(appmod, "_bos_actor", lambda: _rbac.Actor(role="owner", name="glen"))
    return appmod, appmod.app.test_client(), db


def _ids(db):
    with sqlite3.connect(db) as cx:
        p = {e: i for i, e in cx.execute("SELECT id, email FROM people")}
        o = {r: i for i, r in cx.execute("SELECT id, external_ref FROM orders")}
    return p, o


def _row(db, pid):
    with sqlite3.connect(db) as cx:
        cx.row_factory = sqlite3.Row
        return dict(cx.execute("SELECT * FROM people WHERE id=?", (pid,)).fetchone())


URL = "/api/people/{}/address-from-order"


def test_dry_run_shows_and_writes_nothing(env):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-341"]}).get_json()
    assert r["ok"] and r["applied"] is False and r["after"]["city"] == "HERCULES"
    assert _row(db, p["s@x.com"])["city"] == "Pinole"


def _fp(c, pid, oid):
    return c.post(URL.format(pid), json={"order_id": oid}).get_json()["fingerprint"]


def test_apply_needs_the_previewed_fingerprint(env):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-341"], "apply": True,
                                               "fingerprint": "stale"})
    assert r.status_code == 409 and _row(db, p["s@x.com"])["city"] == "Pinole"


@pytest.mark.parametrize("oid", [True, 1.0, "1"])
def test_order_id_must_be_a_whole_number(env, oid):
    appmod, c, db = env
    p, o = _ids(db)
    assert c.post(URL.format(p["s@x.com"]), json={"order_id": oid}).status_code == 400


def test_apply_replaces_the_whole_address(env):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-341"], "apply": True,
               "fingerprint": _fp(c, p["s@x.com"], o["INH-341"])}).get_json()
    assert r["ok"] and r["applied"]
    row = _row(db, p["s@x.com"])
    assert (row["address1"], row["address2"], row["city"], row["state"], row["zip"],
            row["country"]) == ("1 Bay Rd", "City of Hercules", "HERCULES", "CA",
                                "94547-1771", "US")


def test_another_persons_order_is_refused(env):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-9"], "apply": True})
    assert r.status_code == 409 and _row(db, p["s@x.com"])["city"] == "Pinole"


def test_a_partial_ship_to_is_refused(env):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-10"], "apply": True})
    assert r.status_code == 422


@pytest.mark.parametrize("body,code", [(None, 400), ({"order_id": "x"}, 400),
                                       ({"order_id": 99999}, 404)])
def test_bad_input(env, body, code):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json=body) if body is not None else \
        c.post(URL.format(p["s@x.com"]), data="[]", content_type="application/json")
    assert r.status_code == code


def test_not_owner_is_refused(env, monkeypatch):
    appmod, c, db = env
    monkeypatch.setattr(appmod, "_bos_actor", lambda: None)
    p, o = _ids(db)
    assert c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-341"]}).status_code == 401


@pytest.mark.parametrize("apply", ["true", "false", 1, "1"])
def test_only_json_true_writes(env, apply):
    appmod, c, db = env
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-341"], "apply": apply}).get_json()
    assert r["applied"] is False and _row(db, p["s@x.com"])["city"] == "Pinole"


def test_a_malformed_ship_to_is_refused(env):
    appmod, c, db = env
    from dashboard import orders as O
    with sqlite3.connect(db) as cx:
        O.upsert_order(cx, source="in-house", external_ref="INH-11", email="s@x.com",
                       name="Steve Fox", address={"address1": {"v": "x"}, "city": ["x"]})
        cx.commit()
    p, o = _ids(db)
    r = c.post(URL.format(p["s@x.com"]), json={"order_id": o["INH-11"], "apply": True})
    assert r.status_code == 422 and _row(db, p["s@x.com"])["city"] == "Pinole"
