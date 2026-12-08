"""Order 346 (7 Dec 2026) stored the client's email as the order name and the ship-to
name. Some people rows hold the email in `name`, and the reveals page and the order
page pass it through. Rule: never store an address as an order name. Use the record's
first/last name, else leave it blank.
"""
import json
import sqlite3

from tests.test_orders_manual_pickup_pref import env  # noqa: F401  (fixture)


def _people(db, email, name, first="", last=""):
    with sqlite3.connect(db) as cx:
        cx.execute("CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, email TEXT, "
                   "name TEXT, first_name TEXT, last_name TEXT, tags TEXT)")
        cols = {r[1] for r in cx.execute("PRAGMA table_info(people)")}
        for c in ("first_name", "last_name", "tags"):
            if c not in cols:
                cx.execute(f"ALTER TABLE people ADD COLUMN {c} TEXT")
        cx.execute("INSERT INTO people (email, name, first_name, last_name, tags) "
                   "VALUES (?,?,?,?,'[]')", (email, name, first, last))


def _post(appmod, email, name):
    body = {"customer": {"name": name, "email": email},
            "lines": [{"slug": "mix", "qty": 1}], "pickup": True}
    r = appmod.app.test_client().post("/api/orders/manual", json=body)
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()["order_id"]


def _row(db, oid):
    with sqlite3.connect(db) as cx:
        nm, aj = cx.execute("SELECT name, address_json FROM orders WHERE id=?", (oid,)).fetchone()
    return nm, json.loads(aj or "{}")


def test_an_email_as_name_becomes_first_and_last(env):
    appmod, db = env
    _people(db, "ally@x.com", "ally@x.com", "Ally", "Fuku")
    nm, addr = _row(db, _post(appmod, "ally@x.com", "ally@x.com"))
    assert nm == "Ally Fuku"
    assert addr.get("name") == "Ally Fuku"


def test_an_email_as_name_with_no_first_last_is_left_blank(env):
    appmod, db = env
    nm, addr = _row(db, _post(appmod, "nobody@x.com", "nobody@x.com"))
    assert nm == ""
    assert "@" not in (addr.get("name") or "")


def test_a_real_name_is_kept(env):
    appmod, db = env
    _people(db, "kai@x.com", "kai@x.com", "Other", "Name")
    nm, _ = _row(db, _post(appmod, "kai@x.com", "Kai Lee"))
    assert nm == "Kai Lee"


def test_reveals_brief_never_names_a_client_by_address(env):
    appmod, db = env
    _people(db, "ally@x.com", "ally@x.com", "Ally", "Fuku")
    _people(db, "bare@x.com", "bare@x.com")
    with sqlite3.connect(db) as cx:
        assert appmod._people_brief(cx, "ally@x.com")["client_name"] == "Ally Fuku"
        assert appmod._people_brief(cx, "bare@x.com")["client_name"] == ""


def test_a_name_with_an_at_sign_that_is_not_an_address_is_kept(env):
    appmod, db = env
    _people(db, "clinic@x.com", "Kai @ North Clinic", "Other", "Name")
    nm, _ = _row(db, _post(appmod, "clinic@x.com", "Kai @ North Clinic"))
    assert nm == "Kai @ North Clinic"
    with sqlite3.connect(db) as cx:
        assert appmod._people_brief(cx, "clinic@x.com")["client_name"] == "Kai @ North Clinic"


def test_a_real_people_name_wins_over_first_last(env):
    appmod, db = env
    _people(db, "sam@x.com", "Sam Real", "", "")
    nm, addr = _row(db, _post(appmod, "sam@x.com", "sam@x.com"))
    assert nm == "Sam Real"
    assert addr.get("name") == "Sam Real"


def test_a_typed_ship_to_name_is_used_when_nothing_else_names_them(env):
    appmod, db = env
    body = {"customer": {"name": "typed@x.com", "email": "typed@x.com",
                         "address": {"name": "Typed Person"}},
            "lines": [{"slug": "mix", "qty": 1}], "pickup": True}
    r = appmod.app.test_client().post("/api/orders/manual", json=body)
    assert r.status_code == 200, r.get_data(as_text=True)
    nm, _ = _row(db, r.get_json()["order_id"])
    assert nm == "Typed Person"


def _email_of(db, oid):
    with sqlite3.connect(db) as cx:
        return cx.execute("SELECT email FROM orders WHERE id=?", (oid,)).fetchone()[0]


def test_an_address_typed_as_name_with_no_email_becomes_the_email(env):
    appmod, db = env
    oid = _post(appmod, "", "Typed@X.com")
    nm, _ = _row(db, oid)
    assert "@" not in (nm or "")
    assert _email_of(db, oid) == "typed@x.com"


def test_a_padded_address_is_still_caught(env):
    appmod, db = env
    nm, _ = _row(db, _post(appmod, "pad@x.com", "  pad@x.com  "))
    assert "@" not in (nm or "")


def test_mixed_case_record_is_found(env):
    appmod, db = env
    _people(db, "Mixed@X.com", "Mixed@X.com", "Mia", "Ku")
    nm, _ = _row(db, _post(appmod, "Mixed@X.com", "Mixed@X.com"))
    assert nm == "Mia Ku"


def test_a_first_name_holding_the_address_is_not_used(env):
    appmod, db = env
    _people(db, "f@x.com", "f@x.com", "f@x.com", "")
    nm, _ = _row(db, _post(appmod, "f@x.com", "f@x.com"))
    assert nm == ""


def test_brief_looks_up_by_the_email_argument(env):
    appmod, db = env
    _people(db, "ally2@x.com", "other@x.com", "Ally", "Two")
    with sqlite3.connect(db) as cx:
        assert appmod._people_brief(cx, "ally2@x.com")["client_name"] == "Ally Two"
