"""Correct the customer name an order copied (Glen, 2026-12-04: "Dalla Guardia", two
words). Compare-and-set, owner only, and nothing else on the order changes."""
import json
import sqlite3

import pytest

from dashboard import orders as O
from dashboard import actions as A

OLD, NEW = "Desi DallaGuardia", "Desi Dalla Guardia"


@pytest.fixture
def cx(tmp_path):
    c = sqlite3.connect(str(tmp_path / "chat_log.db"))
    c.row_factory = sqlite3.Row
    O.init_orders_table(c)
    yield c
    c.close()


def _order(cx, name=OLD, ship=OLD, status="delivered"):
    oid = O.upsert_order(cx, source="in-house", external_ref="R1", email="d@x.com",
                         name=name, items=[{"slug": "x", "name": "X", "qty": 1,
                                            "unit_cents": 1000}],
                         total_cents=1000, address={"name": ship, "city": "Hilo"},
                         status=status)
    cx.commit()
    return oid


def _snapshot(cx, oid):
    r = dict(cx.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone())
    r.pop("updated_at", None)
    return r


def test_it_corrects_the_name_and_a_matching_ship_to_and_nothing_else(cx):
    oid = _order(cx)
    before = _snapshot(cx, oid)
    o, addr = O.correct_name(cx, oid, OLD, NEW)
    assert o["name"] == NEW and o["address"]["name"] == NEW and addr is True
    after = _snapshot(cx, oid)
    changed = {k for k in before if before[k] != after[k]}
    assert changed == {"name", "address_json"}
    assert json.loads(after["address_json"])["city"] == "Hilo"


def test_a_different_ship_to_name_is_left_alone(cx):
    oid = _order(cx, ship="Someone Else")
    o, addr = O.correct_name(cx, oid, OLD, NEW)
    assert o["name"] == NEW and o["address"]["name"] == "Someone Else" and addr is False


def test_it_refuses_when_the_order_no_longer_reads_the_old_name(cx):
    oid = _order(cx, name="Desi Dalla Guardia")
    with pytest.raises(ValueError):
        O.correct_name(cx, oid, OLD, NEW)


@pytest.mark.parametrize("old,new", [("", NEW), (OLD, ""), (OLD, "  "), (OLD, OLD)])
def test_it_refuses_blank_or_unchanged_names(cx, old, new):
    oid = _order(cx)
    with pytest.raises(ValueError):
        O.correct_name(cx, oid, old, new)
    assert _snapshot(cx, oid)["name"] == OLD


def test_the_action_is_owner_only():
    a = A.get_action("orders.correct_name")
    assert a is not None and tuple(a.permission) == ("owner",)
