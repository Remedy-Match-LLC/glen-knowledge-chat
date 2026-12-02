"""Phase 1 in-house order entry: proposed-invoice lifecycle (confirm /
record_payment), person_id persistence, and dashboard.customers helpers."""
import pytest
import sqlite3
import sys
from pathlib import Path

repo_root = Path(__file__).resolve().parent.parent
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))


def _orders_db():
    from dashboard import orders as O
    cx = sqlite3.connect(":memory:")
    cx.row_factory = sqlite3.Row
    O.init_orders_table(cx)
    return O, cx


def _people_db():
    """Minimal people + orders tables for the customers helpers."""
    from dashboard import customers as C, orders as O
    cx = sqlite3.connect(":memory:")
    cx.row_factory = sqlite3.Row
    cx.execute("""CREATE TABLE people (
        id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL,
        first_name TEXT DEFAULT '', last_name TEXT DEFAULT '', name TEXT DEFAULT '',
        phone TEXT DEFAULT '', city TEXT DEFAULT '', state TEXT DEFAULT '',
        country TEXT DEFAULT '', source TEXT DEFAULT '', order_count INTEGER DEFAULT 0,
        last_order_date TEXT DEFAULT '', created_at TEXT DEFAULT '', updated_at TEXT DEFAULT '')""")
    cx.commit()
    C.add_people_address_columns(cx)
    O.init_orders_table(cx)
    return C, O, cx


# ── proposed-invoice lifecycle ───────────────────────────────────────────────

def test_proposed_invoice_confirm_then_record_payment():
    O, cx = _orders_db()
    oid = O.upsert_order(cx, source="in-house", external_ref="INH-1", status="proposed",
                         email="c@x.com", name="Cara", person_id=42,
                         items=[{"slug": "bone-builder", "name": "Bone Builder", "qty": 1,
                                 "unit_cents": 7000, "line_cents": 7000}],
                         total_cents=7000)
    row = O.get_order(cx, oid)
    assert row["status"] == "proposed"
    assert row["person_id"] == 42  # person_id persisted

    ctx = {"cx": cx}
    O._confirm_exec({"order_id": oid}, ctx)
    assert O.get_order(cx, oid)["status"] == "confirmed"

    res = O._record_payment_exec({"order_id": oid, "method": "Zelle", "amount_cents": 7000}, ctx)
    paid = O.get_order(cx, oid)
    assert res["status"] == "new"
    assert paid["status"] == "new"          # enters the fulfillment board
    assert paid["pay_status"] == "paid"
    assert paid["pay_method"] == "Zelle"
    assert paid["paid_cents"] == 7000
    assert paid["paid_at"]


def test_confirm_rejects_non_proposed():
    O, cx = _orders_db()
    oid = O.upsert_order(cx, source="funnel", external_ref="INV-9", status="new")
    try:
        O._confirm_exec({"order_id": oid}, {"cx": cx})
        assert False, "expected ValueError on confirming a non-proposed order"
    except ValueError:
        pass


def test_record_payment_rejects_already_fulfilling():
    O, cx = _orders_db()
    oid = O.upsert_order(cx, source="funnel", external_ref="INV-10", status="packed")
    try:
        O._record_payment_exec({"order_id": oid, "method": "card"}, {"cx": cx})
        assert False, "expected ValueError recording payment on a packed order"
    except ValueError:
        pass


def test_record_payment_defaults_amount_to_total():
    O, cx = _orders_db()
    oid = O.upsert_order(cx, source="in-house", external_ref="INH-2", status="confirmed",
                         total_cents=12345)
    O._record_payment_exec({"order_id": oid, "method": "card"}, {"cx": cx})
    assert O.get_order(cx, oid)["paid_cents"] == 12345


def test_confirm_and_record_payment_registered_owner_only():
    from dashboard.actions import ACTION_REGISTRY
    from dashboard.rbac import OWNER
    for key in ("orders.confirm", "orders.record_payment"):
        act = ACTION_REGISTRY[key]
        assert act.permission == (OWNER,), f"{key} must be OWNER-only"


# ── customers helpers ────────────────────────────────────────────────────────

def test_find_people_matches_name_email_phone():
    C, O, cx = _people_db()
    cx.execute("INSERT INTO people (email, name, phone) VALUES (?,?,?)",
               ("jane@x.com", "Jane Smith", "808-555-1212"))
    cx.commit()
    assert C.find_people(cx, "jane")[0]["email"] == "jane@x.com"
    assert C.find_people(cx, "smith")[0]["name"] == "Jane Smith"
    assert C.find_people(cx, "jane@x")[0]["email"] == "jane@x.com"
    assert C.find_people(cx, "") == []


def test_find_people_synthesizes_name_from_first_last_when_blank():
    """A contact with an empty `name` column but populated first/last (common for
    imported records) still matches a name search — and must come back with a
    usable `name` so the order-entry picker fills the Name field, not just email."""
    C, O, cx = _people_db()
    cx.execute("INSERT INTO people (email, first_name, last_name, name) VALUES (?,?,?,?)",
               ("miriam@x.com", "Miriam Lynn", "Nelson", ""))
    cx.commit()
    hit = C.find_people(cx, "miriam")[0]
    assert hit["email"] == "miriam@x.com"
    assert hit["name"] == "Miriam Lynn Nelson"


def test_find_people_replaces_email_in_name_column():
    """Some imported records have the EMAIL copied into the `name` column while
    first/last hold the real name (repro: Miriam Lynn Nelson = "heritagecms@aol.com").
    The picker must show the real name, not the email, so an email-shaped name is
    replaced by first+last."""
    C, O, cx = _people_db()
    cx.execute("INSERT INTO people (email, first_name, last_name, name) VALUES (?,?,?,?)",
               ("heritagecms@aol.com", "Miriam Lynn", "Nelson", "heritagecms@aol.com"))
    cx.commit()
    hit = C.find_people(cx, "miriam")[0]
    assert hit["email"] == "heritagecms@aol.com"
    assert hit["name"] == "Miriam Lynn Nelson"


def test_find_people_keeps_real_name_untouched():
    """A genuine name must never be overwritten by first/last."""
    C, O, cx = _people_db()
    cx.execute("INSERT INTO people (email, first_name, last_name, name) VALUES (?,?,?,?)",
               ("jo@x.com", "Josephine", "Public", "Jo Public"))
    cx.commit()
    assert C.find_people(cx, "jo@x")[0]["name"] == "Jo Public"


def test_upsert_person_address_saves_and_normalizes_street():
    C, O, cx = _people_db()
    pid = C.find_or_create_by_email(cx, email="bob@x.com", name="Bob")
    C.upsert_person_address(cx, pid, {"street": "123 Main", "city": "Hilo",
                                      "state": "HI", "zip": "96720", "country": "us"})
    p = C.get_person(cx, pid)
    assert p["address1"] == "123 Main"
    assert p["city"] == "Hilo" and p["state"] == "HI" and p["zip"] == "96720"
    assert p["country"] == "US"


def test_last_address_for_reads_newest_order():
    C, O, cx = _people_db()
    O.upsert_order(cx, source="funnel", external_ref="INV-1", email="kim@x.com",
                   address={"street": "1 Old St", "city": "A", "state": "OR", "zip": "97000"})
    O.upsert_order(cx, source="funnel", external_ref="INV-2", email="kim@x.com",
                   address={"street": "9 New Ave", "city": "B", "state": "WA", "zip": "98000"})
    last = C.last_address_for(cx, "kim@x.com")
    assert last["address1"] == "9 New Ave"
    assert last["state"] == "WA"
    assert C.last_address_for(cx, "nobody@x.com") == {}


def test_find_or_create_by_email_is_idempotent():
    C, O, cx = _people_db()
    a = C.find_or_create_by_email(cx, email="dup@x.com", name="Dup")
    b = C.find_or_create_by_email(cx, email="DUP@x.com", name="Dup2")
    assert a == b  # case-insensitive, no duplicate person



def _orders_for(cx, O, rows):
    for n, (name, addr, items) in enumerate(rows):
        O.upsert_order(cx, source="funnel", external_ref=f"INV-{n}", email="steve@x.com",
                       name=name, address=addr, items=items)


HOME = {"name": "Steve Fox", "street": "1 Home Rd", "city": "Hercules", "state": "CA",
        "zip": "94547"}
DAD = {"name": "Marvin Fox", "street": "9 Dad St", "city": "Newton", "state": "MA",
       "zip": "02458"}


@pytest.mark.parametrize("caregiver_items,dad_addr", [
    ([{"slug": "x", "qty": 1, "note": "For Marvin"}], DAD),                      # noted line
    ([{"slug": "x", "qty": 1, "note": "for marvin."}, {"slug": "z", "qty": 1}], DAD),
])
def test_a_caregiver_order_does_not_become_the_payers_address(caregiver_items, dad_addr):
    """2026-12-01: Steve's own draft got his father's ship-to from the order Steve
    paid for him. The payer's own older address must win."""
    C, O, cx = _people_db()
    _orders_for(cx, O, [("Steve Fox", HOME, [{"slug": "y", "qty": 1}]),
                        ("Steve Fox", dad_addr, caregiver_items)])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Hercules"
    assert C.last_address_for(cx, "steve@x.com", accept=lambda a: a)["city"] == "Hercules"


@pytest.mark.parametrize("ship_name,payer,note", [
    ("Bob Jones", "Robert Jones", ""),              # a nickname
    ("Dr. Steven Jones", "Steven Jones", ""),       # a title
    ("Steve Fox", "Steve Fox", "For daily use"),    # an ordinary note
    ("Marvin Fox", "Steve Fox", "For Monday delivery"),  # note names no one on the ship-to
])
def test_an_own_order_is_never_skipped_on_a_weak_sign(ship_name, payer, note):
    C, O, cx = _people_db()
    _orders_for(cx, O, [(payer, dict(HOME, name="Old"), [{"slug": "y", "qty": 1}]),
                        (payer, dict(HOME, name=ship_name, city="NewCity"),
                         [{"slug": "y", "qty": 1, "note": note}])])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "NewCity"


def test_a_titled_recipient_is_still_caught():
    """Round 3: "Dr. Marvin Jones" hid Marvin behind the title."""
    C, O, cx = _people_db()
    _orders_for(cx, O, [("Steve Fox", HOME, [{"slug": "y", "qty": 1}]),
                        ("Steve Fox", dict(DAD, name="Dr. Marvin Fox"),
                         [{"slug": "x", "qty": 1, "note": "For Marvin"}])])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Hercules"


def test_a_blank_payer_name_skips_nothing():
    C, O, cx = _people_db()
    _orders_for(cx, O, [("", DAD, [{"slug": "x", "qty": 1, "note": "For Marvin"}])])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Newton"


def test_odd_item_fields_do_not_break_the_lookup():
    C, O, cx = _people_db()
    _orders_for(cx, O, [("Steve Fox", HOME, [{"slug": "y", "billed_for": 123},
                                             {"slug": "z", "note": {"text": "x"}}])])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Hercules"


@pytest.mark.parametrize("items", [
    [{"slug": "y", "qty": 1, "billed_for": "dad@x.com", "note": "For Marvin"}],  # merged
    [{"slug": "y", "qty": 1, "note": "For Skylar"}],                             # a pet
    [{"slug": "y", "qty": 1, "note": "For Steve"}],                              # the payer
])
def test_a_caregiver_or_pet_invoice_shipped_to_the_payer_counts(items):
    """Round 1: a merged caregiver invoice and a pet's invoice ship to the payer, under
    the payer's own ship-to name, so they are the payer's newest address."""
    C, O, cx = _people_db()
    _orders_for(cx, O, [("Steve Fox", dict(HOME, city="Old"), [{"slug": "y", "qty": 1}]),
                        ("Steve Fox", HOME, items)])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Hercules"


def test_order_293s_real_shape_is_skipped():
    """money-6a read order 293 from prod: ship-to "Marvin Fox", payer "Steve Fox",
    every line "For Marvin", one "For Marvin; With Pyrite Gem Elixir", no billed_for."""
    C, O, cx = _people_db()
    lines = [{"slug": f"s{n}", "qty": 1, "note": "For Marvin"} for n in range(5)]
    lines.append({"slug": "s5", "qty": 1, "note": "For Marvin; With Pyrite Gem Elixir"})
    _orders_for(cx, O, [("Steve Fox", HOME, [{"slug": "y", "qty": 1}]),
                        ("Steve Fox", DAD, lines)])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Hercules"


def test_a_mapping_row_still_reads():
    from dashboard import customers as C

    class Row(dict):
        def __getitem__(self, k):
            if isinstance(k, int):
                raise KeyError(k)
            return dict.__getitem__(self, k)

    class Cx:
        def execute(self, *a):
            class R:
                def fetchall(_):
                    import json
                    return [Row(address_json=json.dumps(HOME), name="Steve Fox",
                                items_json="[]")]
            return R()
    assert C.last_address_for(Cx(), "steve@x.com")["city"] == "Hercules"


def test_a_blank_ship_to_name_is_not_skipped():
    C, O, cx = _people_db()
    _orders_for(cx, O, [("Steve Fox", dict(HOME, name=""), [{"slug": "y", "qty": 1}])])
    assert C.last_address_for(cx, "steve@x.com")["city"] == "Hercules"


def test_only_caregiver_orders_give_no_address():
    C, O, cx = _people_db()
    _orders_for(cx, O, [("Steve Fox", DAD, [{"slug": "x", "qty": 1, "note": "For Marvin"}])])
    assert C.last_address_for(cx, "steve@x.com") == {}
