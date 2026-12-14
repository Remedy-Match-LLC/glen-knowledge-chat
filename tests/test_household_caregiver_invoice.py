"""A household member billed with a caregiver shares the caregiver's invoice.

14 Dec 2026, from a live case (invented people here). A member's intake bills to her
caregiver: prod put the member's five lines on the caregiver's open order, each marked
billed_for. Then the local app:
  - refused to store the order against the member's test ("already stored for test"),
  - opened the member's cancelled September order from View invoice (a dead link),
  - and on the caregiver's next raise would have dropped all five member lines.
"""
import sqlite3

import pytest

from biofield_local_app import create_app
from dashboard import biofield_invoice as bfi
from dashboard import biofield_progress as bp
from dashboard.biofield_authoring import add_chain_row, create_test, init_auth_tables

CARER = "carer@x.com"
MEMBER = "member@x.com"
SHARED = 368
DEAD = 191


def _member_line(slug):
    return {"slug": slug, "qty": 1, "source": "biofield", "billed_for": MEMBER,
            "note": "For Mia", "unit_cents": 4000}


CARER_ITEMS = [{"slug": "liver-support", "qty": 1, "source": "biofield", "unit_cents": 5000}]
MEMBER_ITEMS = [_member_line("es1"), _member_line("es2")]


# ---- the merge ----------------------------------------------------------------------

def test_the_caregivers_raise_keeps_the_members_lines():
    new = [{"slug": "sleep", "qty": 1, "source": "biofield"}]
    merged = bfi.merge_manual_invoice_lines(new, CARER_ITEMS + MEMBER_ITEMS,
                                            own_email=CARER)
    slugs = [l["slug"] for l in merged]
    assert "liver-support" not in slugs                  # her own old line refreshed
    assert "sleep" in slugs and "es1" in slugs and "es2" in slugs
    es1 = next(l for l in merged if l["slug"] == "es1")
    assert es1["billed_for"] == MEMBER and es1["note"] == "For Mia"
    assert es1["unit_cents"] == 4000          # her stored price, never repriced


def test_one_remedy_for_both_stays_two_lines():
    new = [{"slug": "es1", "qty": 1, "source": "biofield"}]
    merged = bfi.merge_manual_invoice_lines(new, MEMBER_ITEMS, own_email=CARER)
    assert [l["slug"] for l in merged].count("es1") == 2


def test_a_line_billed_for_this_intake_is_refreshed():
    merged = bfi.merge_manual_invoice_lines([], MEMBER_ITEMS, own_email=MEMBER)
    assert merged == []


# ---- the list's email fallback ------------------------------------------------------

def _o(i, status="proposed", pay="unpaid"):
    return {"id": i, "email": MEMBER, "status": status, "pay_status": pay,
            "biofield": True}


def test_the_list_skips_a_cancelled_unpaid_order_when_another_exists():
    o, basis = bp.match_order({"email": MEMBER}, None, [_o(120), _o(DEAD, "cancelled")])
    assert o["id"] == 120 and basis == "email"


def test_the_list_still_shows_a_cancelled_order_when_it_is_the_only_one():
    o, _ = bp.match_order({"email": MEMBER}, None, [_o(DEAD, "cancelled")])
    assert o["id"] == DEAD


def test_a_paid_cancelled_order_is_not_dead():
    o, _ = bp.match_order({"email": MEMBER}, None,
                          [_o(120), _o(DEAD, "cancelled", "paid")])
    assert o["id"] == DEAD


# ---- who may share ------------------------------------------------------------------

def test_my_caregiver_link_to_another_order_shares_nothing():
    sources = {"a2": "caregiver", "a1": "invoice"}
    assert bp.caregiver_shared(sources, "a2", "a1", True) is True
    assert bp.caregiver_shared(sources, "a2", "a1", False) is False
    assert bp.caregiver_shared(sources, "a1", "a2", False) is True
    assert bp.caregiver_shared({"a3": "invoice", "a1": "invoice"}, "a3", "a1", True) is False


# ---- the routes ---------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("CONSOLE_SECRET", raising=False)
    import dashboard as _d
    monkeypatch.setattr(_d, "CONSOLE_SECRET", "", raising=False)
    import dashboard.biofield_e4l as _be
    monkeypatch.setattr(_be, "species_from_e4l", lambda e4l_db, email: "Human")
    monkeypatch.setattr(bfi, "default_edit_order_link", lambda oid: f"edit/{oid}")


@pytest.fixture
def house(tmp_path):
    db = str(tmp_path / "t.db")
    with sqlite3.connect(db) as cx:
        init_auth_tables(cx)
        carer = create_test(cx, name="Sara Carer", email=CARER, date="2026-12-14")
        add_chain_row(cx, carer, layer=1, head="", most_affected="", remedy="Sleep")
        member = create_test(cx, name="Mia Member", email=MEMBER, date="2026-12-14")
        add_chain_row(cx, member, layer=1, head="", most_affected="", remedy="ES1")
        other = create_test(cx, name="Olga Other", email="other@x.com", date="2026-12-14")
        add_chain_row(cx, other, layer=1, head="", most_affected="", remedy="Sleep")
    st = {"shared_items": list(CARER_ITEMS), "creates": [], "published": [],
          "shared_status": "proposed", "fetch_error": None, "paid": True}

    def latest(email):
        if email == CARER:
            return {"ok": True, "order_id": SHARED, "status": "proposed",
                    "pay_status": "unpaid", "items": st["shared_items"]}
        if email == MEMBER:
            return {"ok": True, "order_id": DEAD, "status": "cancelled",
                    "pay_status": "unpaid", "items": []}
        return {"ok": False, "error": "No Biofield invoice found for this client."}

    def create(customer, lines, replace_open=False, invoice_note=None,
               update_order_id=None, idempotency_key="", supply_months=None):
        st["creates"].append({"email": customer["email"], "lines": lines,
                              "update": update_order_id})
        out = {"ok": True, "order_id": SHARED, "total_cents": 1, "error": None,
               "accepted_slugs": [l["slug"] for l in lines]}
        if customer["email"] == MEMBER:
            out.update(billed_to_caregiver=True, caregiver_email=CARER)
        return out

    def fetch(ids):
        if st["fetch_error"]:
            return [], st["fetch_error"]
        extra = ([{"id": 400, "status": "proposed", "pay_status": "unpaid",
                   "email": CARER, "total_cents": 900}] if st.get("replaced") else [])
        return extra + [{"id": SHARED, "status": st["shared_status"], "pay_status": "unpaid",
                 "email": CARER, "total_cents": 900,
                 "superseded_by_order_id": 400 if st.get("replaced") else None},
                {"id": DEAD, "status": "cancelled", "pay_status": "unpaid",
                 "email": MEMBER}], None

    app = create_app(
        db_path=db,
        invoice_fetch_catalog=lambda: [{"slug": "sleep", "name": "Sleep"},
                                       {"slug": "es1", "name": "ES1"}],
        invoice_create=create, invoice_latest=latest,
        invoice_link=lambda oid: {"ok": True, "print_url": f"inv/{oid}"},
        invoice_paid_check=lambda email: ({"paid": True, "order_id": 1} if st["paid"]
                                          else {"paid": False}),
        invoice_publish=lambda oid: st["published"].append(oid) or {"ok": True},
        order_fetch=fetch, auto_publish=lambda *a, **k: None)
    app.testing = True
    c = app.test_client()
    c.db, c.st, c.carer, c.member, c.other = db, st, carer, member, other
    return c


def _links(c):
    with sqlite3.connect(c.db) as cx:
        return bp.stored_links(cx), bp.link_sources(cx)


def test_both_tests_hold_the_caregivers_order(house):
    assert house.post(f"/author/{house.carer}/invoice").get_json()["ok"]
    j = house.post(f"/author/{house.member}/invoice").get_json()
    assert j["ok"], j
    assert "Not stored" not in (j.get("warning") or "")
    assert f"Sara Carer&#x27;s invoice #{SHARED}" in j["warning"]   # escaped for innerHTML
    assert f"shared with intake {house.carer}" in j["warning"]
    links, sources = _links(house)
    assert links[house.carer] == SHARED and links[house.member] == SHARED
    assert sources[house.member] == "caregiver"


def test_view_and_edit_open_the_shared_order_not_the_dead_one(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    v = house.get(f"/author/{house.member}/invoice/view").get_json()
    assert v["ok"] and v["order_id"] == SHARED and v["print_url"] == f"inv/{SHARED}"
    s = house.get(f"/author/{house.member}/invoice/status").get_json()
    assert s["exists"] and s["order_id"] == SHARED


def test_view_never_opens_a_cancelled_unpaid_order(house):
    r = house.get(f"/author/{house.member}/invoice/view")
    assert r.status_code == 404
    assert f"order #{DEAD}, is cancelled" in r.get_json()["error"]
    assert house.get(f"/author/{house.member}/invoice/status").get_json()["exists"] is False


def test_publish_works_from_the_members_intake(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    r = house.post(f"/author/{house.member}/invoice/publish", json={"order_id": SHARED})
    assert r.status_code == 200, r.get_json()
    assert house.st["published"] == [SHARED]


def test_the_caregivers_next_raise_keeps_the_members_lines(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    house.st["shared_items"] = list(CARER_ITEMS) + list(MEMBER_ITEMS)
    j = house.post(f"/author/{house.carer}/invoice").get_json()
    assert j["ok"], j
    sent = house.st["creates"][-1]
    assert sent["update"] == SHARED
    kept = [l for l in sent["lines"] if l.get("billed_for") == MEMBER]
    assert sorted(l["slug"] for l in kept) == ["es1", "es2"]
    links, _ = _links(house)
    assert links[house.carer] == SHARED and links[house.member] == SHARED


def test_an_unrelated_test_still_cannot_hold_the_order(house):
    house.post(f"/author/{house.carer}/invoice")
    with sqlite3.connect(house.db) as cx:
        ok, why = bp.link_order(cx, house.other, SHARED)
    assert not ok and house.carer in why


def test_a_stored_order_cancelled_since_is_not_opened(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    house.st["shared_status"] = "cancelled"
    r = house.get(f"/author/{house.member}/invoice/view")
    assert r.status_code == 404 and r.get_json()["ok"] is False


def test_an_unreadable_stored_order_is_reported_not_guessed(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    house.st["fetch_error"] = "timed out"
    r = house.get(f"/author/{house.member}/invoice/view")
    assert r.status_code == 502 and f"order #{SHARED}" in r.get_json()["error"]
    assert house.get(f"/author/{house.member}/invoice/status").get_json()["exists"] is False


@pytest.mark.parametrize("carer_first", [True, False])
def test_another_person_on_the_caregivers_email_is_still_refused(house, carer_first):
    """Round 2: a member-only caregiver link must not open the order to anyone."""
    if carer_first:
        house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    # A second person on the caregiver's own email arrives after.
    with sqlite3.connect(house.db) as cx:
        lodger = create_test(cx, name="Lee Lodger", email=CARER, date="2026-12-14")
        add_chain_row(cx, lodger, layer=1, head="", most_affected="", remedy="Sleep")
    n = len(house.st["creates"])
    r = house.post(f"/author/{lodger}/invoice")
    assert r.status_code == 409 and "Not raised" in r.get_json()["error"]
    assert len(house.st["creates"]) == n


# ---- round 1, 14 Dec 2026 ----------------------------------------------------------

def test_a_stranger_cannot_publish_an_order_only_the_member_holds(house):
    house.post(f"/author/{house.member}/invoice")          # the caregiver never raised
    r = house.post(f"/author/{house.other}/invoice/publish", json={"order_id": SHARED})
    assert r.status_code == 409 and house.st["published"] == []


def test_the_caregiver_raises_onto_an_order_only_the_member_holds(house):
    house.post(f"/author/{house.member}/invoice")
    j = house.post(f"/author/{house.carer}/invoice").get_json()
    assert j["ok"], j
    links, sources = _links(house)
    assert links[house.carer] == SHARED and sources[house.member] == "caregiver"


def test_the_header_fee_draft_stores_a_caregiver_link(house):
    """The header opens a fee draft for a new intake. Billed to the caregiver, its
    link must be a caregiver link, or the caregiver is locked out."""
    house.post(f"/author/{house.carer}/invoice")
    house.st["paid"] = False
    with sqlite3.connect(house.db) as cx:
        fresh = create_test(cx, name="", email="", date="2026-12-14")
    n = len(house.st["creates"])
    house.post(f"/author/{fresh}/header", json={"name": "Mia Member", "email": MEMBER,
                                                 "date": "2026-12-14"})
    assert len(house.st["creates"]) == n + 1                 # the fee draft was raised
    links, sources = _links(house)
    assert links[fresh] == SHARED and sources[fresh] == "caregiver"
    house.st["paid"] = True
    j = house.post(f"/author/{house.carer}/invoice").get_json()
    assert j["ok"], j


# ---- round 3, 14 Dec 2026 ----------------------------------------------------------

def test_a_household_merge_with_a_pet_keeps_the_members_lines():
    """The caregiver has a pet on her email, so the household merge runs instead."""
    merged = bfi.merge_household_lines(
        [{"slug": "z", "qty": 1, "source": "biofield"}], CARER_ITEMS + MEMBER_ITEMS, "",
        own_tags={""}, known_tags={"For Skylar"}, own_email=CARER)
    kept = [l for l in merged if l.get("billed_for") == MEMBER]
    assert sorted(l["slug"] for l in kept) == ["es1", "es2"]
    assert all(l["unit_cents"] == 4000 for l in kept)
    assert "liver-support" not in [l["slug"] for l in merged]


def test_the_create_call_reads_prods_caregiver_reply(monkeypatch):
    import json
    import urllib.request
    monkeypatch.setenv("CONSOLE_SECRET", "fake")

    class _R:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self.body).encode()

    reply = {"ok": True, "order_id": SHARED, "billed_to_caregiver": True,
             "caregiver_email": CARER, "totals": {}}
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: _R(reply))
    out = bfi.default_create_order({"name": "M", "email": MEMBER}, [{"slug": "es1", "qty": 1}])
    assert out["billed_to_caregiver"] is True and out["caregiver_email"] == CARER
    reply.pop("billed_to_caregiver")
    out = bfi.default_create_order({"name": "M", "email": MEMBER}, [{"slug": "es1", "qty": 1}])
    assert out["billed_to_caregiver"] is False


def test_the_caregiver_publishes_an_order_only_the_member_holds(house):
    house.post(f"/author/{house.member}/invoice")
    r = house.post(f"/author/{house.carer}/invoice/publish", json={"order_id": SHARED})
    assert r.status_code == 200, r.get_json()
    assert house.st["published"] == [SHARED]


def _list_publish(house, tid, oid):
    return house.post(f"/author/{tid}/progress/invoice-publish",
                      json={"confirm": True, "order_id": oid, "amount_cents": 900,
                            "recipient": CARER})


def test_the_list_acts_on_the_shared_order_from_the_members_row(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    r = _list_publish(house, house.member, SHARED)
    assert r.status_code == 200, r.get_json()


def test_a_replaced_shared_order_keeps_the_caregiver_link(house):
    house.post(f"/author/{house.carer}/invoice")
    house.post(f"/author/{house.member}/invoice")
    house.st["replaced"] = True
    r = _list_publish(house, house.member, 400)
    assert r.status_code == 200, r.get_json()
    links, sources = _links(house)
    assert links[house.member] == 400 and sources[house.member] == "caregiver"
