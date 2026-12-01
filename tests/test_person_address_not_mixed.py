"""A person's stored address is one address, never parts of two.

2026-12-01: Steve Fox's record read a Pinole city on a Newton street, ZIP and "Apt. 305".
Two writers mixed it. A contact sync sends city and state with no street or ZIP, and it
overwrote those two fields alone. An in-house order save overwrote only the fields its
address filled, and it also filed a ship-to the order sent to someone else."""
import json
import sqlite3

import pytest

from tests.test_people_name_not_address import _app, _person, _upsert  # noqa: F401
from tests.test_inhouse_order_entry import _people_db


@pytest.fixture
def app_db(monkeypatch, tmp_path):
    app = _app()
    db = str(tmp_path / "chat_log.db")
    monkeypatch.setattr(app, "LOG_DB", db)
    app._init_people_table()
    from dashboard import customers as C
    with sqlite3.connect(db) as cx:
        C.add_people_address_columns(cx)
        cx.execute("INSERT INTO people (email, name, tags, address1, address2, city, state, zip,"
                   " country, created_at, updated_at) VALUES ('s@x.com','Steve Fox','[]',"
                   "'12 Elm St','Apt. 305','Newton','MA','02459','US','','')")
        cx.commit()
    return app, db


def test_a_sync_never_moves_the_city_off_a_stored_street(app_db):
    app, db = app_db
    _upsert(app, db, {"email": "s@x.com", "city": "Pinole", "state": "CA", "country": "US"})
    p = _person(db, "s@x.com")
    assert (p["address1"], p["city"], p["state"], p["zip"]) == ("12 Elm St", "Newton", "MA", "02459")


def test_a_sync_still_fills_a_city_when_no_street_is_stored(app_db):
    app, db = app_db
    _upsert(app, db, {"email": "n@x.com", "name": "New Person", "city": "Hilo", "state": "HI"})
    with sqlite3.connect(db) as cx:
        cx.execute("UPDATE people SET city='' WHERE email='n@x.com'")
        cx.commit()
    _upsert(app, db, {"email": "n@x.com", "city": "Kona", "state": "HI"})
    assert _person(db, "n@x.com")["city"] == "Kona"


def test_a_sync_still_updates_other_fields_beside_a_street(app_db):
    app, db = app_db
    _upsert(app, db, {"email": "s@x.com", "phone": "555-0100", "city": "Pinole"})
    p = _person(db, "s@x.com")
    assert p["phone"] == "555-0100" and p["city"] == "Newton"


def test_an_order_address_with_a_street_replaces_the_whole_address():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 305",
                                      "city": "Newton", "state": "MA", "zip": "02459"})
    C.upsert_person_address(cx, pid, {"address1": "9 Bay Rd", "city": "Hercules",
                                      "state": "CA", "zip": "94547", "country": "us"})
    p = C.get_person(cx, pid)
    assert (p["address1"], p["address2"], p["city"], p["state"], p["zip"], p["country"]) == \
        ("9 Bay Rd", "", "Hercules", "CA", "94547", "US")


def test_an_order_address_without_a_street_only_fills():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "city": "Newton", "zip": "02459"})
    C.upsert_person_address(cx, pid, {"phone": "555-0100"})
    p = C.get_person(cx, pid)
    assert p["address1"] == "12 Elm St" and p["zip"] == "02459" and p["phone"] == "555-0100"


def test_the_order_save_skips_a_ship_to_for_someone_else():
    """The in-house order save checks the lines before filing the ship-to."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parent.parent / "app.py").read_text()
    i = src.index("_cust.upsert_person_address(cx, person_id, {**addr_in")
    guard = src[i - 400:i]
    assert "_cust._shipped_for_someone_else(" in guard and "json.dumps(items_rec)" in guard
    from dashboard import customers as C
    assert C._shipped_for_someone_else(
        {"name": "Marvin Fox"}, "Steve Fox", json.dumps([{"note": "For Marvin"}]))


def test_a_street_less_order_address_never_moves_the_city():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "city": "Newton", "zip": "02459"})
    C.upsert_person_address(cx, pid, {"city": "Hercules", "state": "CA"})
    p = C.get_person(cx, pid)
    assert (p["city"], p["state"], p["zip"]) == ("Newton", "", "02459")     # not even a blank


def test_the_same_street_keeps_the_apartment():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 305",
                                      "city": "Newton", "zip": "02459"})
    C.upsert_person_address(cx, pid, {"address1": "12 ELM ST", "phone": "555-0100"})
    p = C.get_person(cx, pid)
    assert p["address2"] == "Apt. 305" and p["phone"] == "555-0100"


def test_a_sync_leaves_even_a_blank_part_beside_a_street(app_db):
    app, db = app_db
    with sqlite3.connect(db) as cx:
        cx.execute("UPDATE people SET state='' WHERE email='s@x.com'")
        cx.commit()
    _upsert(app, db, {"email": "s@x.com", "city": "Pinole", "state": "CA"})
    p = _person(db, "s@x.com")
    assert (p["city"], p["state"]) == ("Newton", "")


def test_a_new_apartment_on_the_same_street_replaces_the_old_one():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 305",
                                      "city": "Newton", "zip": "02459"})
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 101",
                                      "city": "Newton", "zip": "02459"})
    assert C.get_person(cx, pid)["address2"] == "Apt. 101"


def test_plain_tuple_rows_still_see_the_stored_street():
    import sqlite3 as _s
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 305",
                                      "city": "Newton", "zip": "02459"})
    cx.row_factory = None
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "phone": "555-0100"})
    cx.row_factory = _s.Row
    assert C.get_person(cx, pid)["address2"] == "Apt. 305"


def test_a_blank_city_does_not_hide_the_zip():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="s@x.com", name="Steve Fox")
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 305",
                                      "city": "Newton", "zip": "02459"})
    C.upsert_person_address(cx, pid, {"street": "12 Elm St", "address2": "Apt. 101",
                                      "city": " ", "zip": "02459"})
    assert C.get_person(cx, pid)["address2"] == "Apt. 101"
