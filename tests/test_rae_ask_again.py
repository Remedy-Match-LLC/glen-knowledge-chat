"""Ask Rae again: put an approved invoice back in her queue (Glen, 2026-12-22).

Some 'before-rule' invoices were stamped approved at rollout but never sent. Glen
approved sending order 358 "once Rae has approved it". POST
/api/console/order/<oid>/ask-rae clears the approval on that one order, emails Rae
the usual waiting notice once, and changes nothing else.
"""
import sys
from pathlib import Path

repo = Path(__file__).resolve().parent.parent
if str(repo) not in sys.path:
    sys.path.insert(0, str(repo))

from dashboard import invoice_approval as IA  # noqa: E402
from dashboard import orders as O  # noqa: E402
from tests.test_rae_invoice_approval import (  # noqa: E402,F401
    SHAIRA_TOK, _backdate, _caregiver, _cx, _inhouse, _mem, _paths_closed, env)

_APPROVAL = set(IA.COLUMNS) | {IA.BASE_COL}


def _before_rule(env):
    """A manual invoice raised and emailed before the rule, then grandfathered."""
    oid = env["create"]()
    with _cx(env["db"]) as cx:
        _backdate(cx, oid)
        IA.grandfather(cx)
    o = env["order"](oid)
    assert IA.is_approved(o) and o["rae_approved_via"] == "before-rule"
    env["rae"].clear()          # the email she had when it was first created
    return oid


def _seen(env, oid):
    """rae_approved_at as the console reads it from the order GET."""
    return env["staff"]("get", f"/api/console/order/{oid}/approve").get_json()["rae_approved_at"]


def _ask(env, oid, seen=None, who="staff"):
    at = _seen(env, oid) if seen is None else seen
    return env[who]("post", f"/api/console/order/{oid}/ask-rae", json={"rae_approved_at": at})


def test_a_before_rule_order_goes_back_to_waiting(env):
    oid = _before_rule(env)
    r = _ask(env, oid)
    assert r.status_code == 200, r.get_data(as_text=True)
    j = r.get_json()
    assert j["requeued"] is True and j["rae_approved"] is False
    assert j["needs_rae_approval"] is True
    o = env["order"](oid)
    assert all(o.get(c) is None for c in IA.COLUMNS)
    assert not IA.is_approved(o) and IA.held_from_client(o)
    assert IA.state(o)["rae_approved"] is False


def test_the_client_paths_are_closed_again(env, monkeypatch):
    payer = _caregiver(env, monkeypatch)
    oid = _before_rule(env)
    tok = env["token"](oid)
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET invoice_token=? WHERE id=?", (tok, oid))
        cx.commit()
        IA.approve(cx, oid, by=None, via="before-rule")   # stamped as at rollout
    assert _ask(env, oid).status_code == 200
    _paths_closed(env, oid)
    # Caregiver pay: refused, and the payer's block leaves it out.
    from dashboard import portal_view as PV
    r = env["c"].post("/api/portal/tokpat/caregiver-pay", json={"order_id": oid})
    assert r.status_code == 409 and "being finalised" in r.get_json()["error"]
    with _cx(env["db"]) as cx:
        assert PV._caregiver_pay_block(cx, payer, True)["orders"] == []
    # Paylinks: draft and sent refuse.
    for path in ("draft", "sent"):
        r = env["staff"]("post", f"/api/console/paylink/{oid}/{path}", json={})
        assert r.status_code == 409 and "Rae has not approved" in r.get_json()["error"]
    # The portal reorder module leaves it out.
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET portal_published=1 WHERE id=?", (oid,))
        cx.commit()
    mod = env["app"]._portal_reorder_module("tess@example.com") or {}
    assert [r for r in mod.get("reorder", []) if r.get("current_invoice")] == []


def test_payer_links_leave_out_a_requeued_sibling():
    from dashboard import payer_links as PL, household as HH
    cx = _mem()
    HH.init_household_tables(cx)
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY, email TEXT, first_name TEXT)")
    HH.add_member(cx, "steve@x.com", "michael@x.com", "Michael Hill", "partner")
    HH.set_pay_consent(cx, "steve@x.com", "michael@x.com", 1)
    ids = []
    for email, ref in (("steve@x.com", "S1"), ("michael@x.com", "M1")):
        oid = _inhouse(cx, ref=ref, email=email)
        cx.execute("UPDATE orders SET group_shipment_id=9, invoice_token=?, "
                   "invoice_sent_at='2026-12-01T00:00:00' WHERE id=?", (f"tok{oid}", oid))
        cx.commit()
        IA.approve(cx, oid, by=None, via="before-rule")
        ids.append(oid)
    IA.grandfather(cx)                              # sets the marker; stamps nothing new
    got = PL.plan(cx, O.get_order(cx, ids[0]))
    assert [[o["id"] for o in listed] for _p, listed, _k in got] == [ids]
    seen = O.get_order(cx, ids[1])["rae_approved_at"]
    assert IA.ask_again(cx, ids[1], by="glen", seen_at=seen) is True
    got = PL.plan(cx, O.get_order(cx, ids[0]))
    assert ids[1] not in [o["id"] for _p, listed, _k in got for o in listed]


def test_rae_is_emailed_once_and_a_second_call_does_nothing(env):
    oid = _before_rule(env)
    seen = _seen(env, oid)
    j = _ask(env, oid, seen=seen).get_json()
    assert j["rae_emailed"] is True
    assert len(env["rae"]) == 1
    assert f"/console/orders?order={oid}" in env["rae"][0][1]
    snap = dict(env["order"](oid))
    r = _ask(env, oid, seen=seen)                   # the same request again
    assert r.status_code == 200
    j = r.get_json()
    # Nothing done, and she has had the notice for this spell.
    assert j["requeued"] is False and j["rae_emailed"] is True
    assert len(env["rae"]) == 1
    assert dict(env["order"](oid)) == snap
    # The sweep agrees she has heard about this spell.
    assert env["app"]._sweep_rae_waiting() == []
    assert len(env["rae"]) == 1


def test_a_second_cycle_emails_her_again(env):
    """Approve, ask again, approve, ask again: each new waiting spell gets an email,
    even though a cleared approval always names the spell 'never'."""
    from tests.test_rae_invoice_approval import _approve
    oid = _before_rule(env)
    _ask(env, oid)
    assert len(env["rae"]) == 1
    _approve(env, oid)
    assert _ask(env, oid).get_json()["requeued"] is True
    assert len(env["rae"]) == 2


def test_only_owner_or_ops_may_ask(env):
    oid = _before_rule(env)
    body = {"rae_approved_at": _seen(env, oid)}     # valid: only auth can refuse it
    r = env["c"].post(f"/api/console/order/{oid}/ask-rae",
                      headers={"X-Console-Key": SHAIRA_TOK}, json=body)
    assert r.status_code == 403
    r = env["c"].post(f"/api/console/order/{oid}/ask-rae", json=body)
    assert r.status_code == 401
    assert IA.is_approved(env["order"](oid))
    assert env["rae"] == []
    # Rae's own sign-in is an owner too.
    r = _ask(env, oid, who="as_rae")
    assert r.status_code == 200 and r.get_json()["requeued"] is True


def test_a_store_order_is_refused(env):
    with _cx(env["db"]) as cx:
        oid = _inhouse(cx, ref="GK-1", source="groovekart", email="tess@example.com")
    snap = dict(env["order"](oid))
    r = _ask(env, oid)
    assert r.status_code == 409
    assert "does not need Rae's approval" in r.get_json()["error"]
    assert dict(env["order"](oid)) == snap
    assert env["rae"] == []
    assert _ask(env, 999999, seen="x").status_code == 404


def test_nothing_else_on_the_order_changes(env):
    oid = _before_rule(env)
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET pay_status='paid', portal_published=1 WHERE id=?",
                   (oid,))
        cx.commit()
        # A different path from the grandfather stamp, so it writes and sets a name:
        # approving again the same way is a no-op since 2026-12-31.
        IA.approve(cx, oid, by="before-rule-test", via="before-rule-test")
    before = dict(env["order"](oid))
    sent_before = list(env["sent"])
    assert _ask(env, oid).status_code == 200
    after = dict(env["order"](oid))
    assert set(before) == set(after)
    changed = {k for k in before if before[k] != after[k]}
    assert changed == _APPROVAL, changed
    # Nothing went to the client.
    assert env["sent"] == sent_before


def test_grandfather_never_stamps_it_again(env, monkeypatch):
    oid = _before_rule(env)
    assert _ask(env, oid).status_code == 200
    with _cx(env["db"]) as cx:
        assert IA.grandfather(cx) == 0
    env["app"]._migrate_orders_rae_approval()       # a restart
    assert not IA.is_approved(env["order"](oid))


def test_it_refuses_while_grandfather_has_not_run(env):
    """Without the marker row grandfather would stamp the cleared order back."""
    oid = _before_rule(env)
    with _cx(env["db"]) as cx:
        cx.execute("DELETE FROM invoice_approval_marks WHERE name='grandfather-before-rule'")
        cx.commit()
    r = _ask(env, oid)
    assert r.status_code == 409
    assert IA.is_approved(env["order"](oid))
    assert env["rae"] == []


def test_a_fresh_approval_since_the_read_is_not_cleared(env):
    """Rae approves again between the console's read and the ask: her new approval
    stands. A retry carrying the old approval does the same."""
    from tests.test_rae_invoice_approval import _approve
    oid = _before_rule(env)
    old = _seen(env, oid)
    assert _ask(env, oid, seen=old).status_code == 200
    _approve(env, oid)
    fresh = dict(env["order"](oid))
    assert IA.is_approved(fresh)
    rae_before = len(env["rae"])
    r = _ask(env, oid, seen=old)                     # the retried request
    assert r.status_code == 409
    assert r.get_json()["error"] == "The approval changed since you read it; nothing changed"
    assert dict(env["order"](oid)) == fresh
    assert len(env["rae"]) == rae_before
    # No approval time, or one that is not a time: refused with its own message.
    for bad in ("", "garbage"):
        r = _ask(env, oid, seen=bad)
        assert r.status_code == 409
        assert r.get_json()["error"] == "Send the approval time you read (rae_approved_at)"
    assert dict(env["order"](oid)) == fresh


def test_cancelled_and_replaced_orders_are_refused(env):
    oid = _before_rule(env)
    for change in ("status='cancelled'", "superseded_by_order_id=999"):
        with _cx(env["db"]) as cx:
            cx.execute("UPDATE orders SET status='delivered', superseded_by_order_id=NULL "
                       "WHERE id=?", (oid,))
            cx.commit()
        seen = _seen(env, oid)
        with _cx(env["db"]) as cx:
            cx.execute(f"UPDATE orders SET {change} WHERE id=?", (oid,))
            cx.commit()
        snap = dict(env["order"](oid))
        r = _ask(env, oid, seen=seen)
        assert r.status_code == 409, change
        assert "cancelled or replaced" in r.get_json()["error"]
        assert dict(env["order"](oid)) == snap
    assert env["rae"] == []


def test_a_paid_delivered_order_is_accepted(env):
    """Order 358 is paid and delivered: it still goes back to Rae."""
    oid = _before_rule(env)
    with _cx(env["db"]) as cx:
        cx.execute("UPDATE orders SET pay_status='paid', status='delivered' WHERE id=?",
                   (oid,))
        cx.commit()
    r = _ask(env, oid)
    assert r.status_code == 200 and r.get_json()["requeued"] is True
    o = env["order"](oid)
    assert o["pay_status"] == "paid" and o["status"] == "delivered"
    assert not IA.is_approved(o)
    assert len(env["rae"]) == 1


def test_the_update_itself_checks_the_approval_time(env):
    """The read matched, but the approval changed before the write: nothing cleared."""
    oid = _before_rule(env)
    seen = _seen(env, oid)
    real = O.get_order

    def stale_read(cx, i):
        o = real(cx, i)
        if o and int(i) == oid:
            cx.execute("UPDATE orders SET rae_approved_at='2026-12-22T09:00:00+00:00', "
                       "rae_approved_by='rae', rae_approved_via='console-button' "
                       "WHERE id=?", (oid,))
            cx.commit()
        return o
    import pytest as _pt
    with _cx(env["db"]) as cx:
        O_get = O.get_order
        O.get_order = stale_read
        try:
            with _pt.raises(IA.ApprovedSince):
                IA.ask_again(cx, oid, by="t", seen_at=seen)
        finally:
            O.get_order = O_get
    o = env["order"](oid)
    assert IA.is_approved(o) and o["rae_approved_by"] == "rae"


def test_a_failed_email_is_sent_by_the_next_sweep(env, monkeypatch):
    oid = _before_rule(env)

    def boom(*a):
        raise RuntimeError("smtp down")
    monkeypatch.setattr(env["app"], "_rae_waiting_send", boom)
    j = _ask(env, oid).get_json()
    assert j["requeued"] is True and j["rae_emailed"] is False
    assert env["rae"] == []
    monkeypatch.setattr(env["app"], "_rae_waiting_send", lambda *a: env["rae"].append(a))
    assert env["app"]._sweep_rae_waiting() == [oid]
    assert len(env["rae"]) == 1
    assert env["app"]._sweep_rae_waiting() == []
