"""Task 7: the token-authed customer control to add/remove the membership line on
an unpaid invoice, repricing the order live. No owner auth on this path."""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

FFS = ["paracleanse", "nerve-repair", "neuroceramides",
       "microbiome", "oxygen-cleanse", "macular-wellness-lycopene"]


def _client(tmp_path, monkeypatch, *, email="toggle-nonmember@example.com"):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    db = str(tmp_path / "chat_log.db")
    from dashboard import orders as O
    # At today's list price ($70): Rae's approval is judged against what she approved,
    # so a removal that reprices above it would wait for her (card #1419).
    items = [{"slug": s, "qty": 1, "name": s, "unit_cents": 7000, "line_cents": 7000}
             for s in FFS]
    with sqlite3.connect(db) as cx:
        O.init_orders_table(cx)
        O.upsert_order(cx, source="inhouse", external_ref="INH-TOGGLE-1",
                       email=email, name="Toggle Tester", items=items,
                       total_cents=6 * 7000, status="proposed")
        cx.commit()
        # Rae approved these invoices (2026-12-21). They are raised after the rule's
        # cutoff, so the import-time grandfather does not stamp them.
        from dashboard import invoice_approval as _ia
        cx.row_factory = sqlite3.Row
        for _r in cx.execute("SELECT id FROM orders").fetchall():
            _ia.approve(cx, _r[0], by="rae", via="test")
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    try:
        import app as appmod
        importlib.reload(appmod)
    except Exception as e:
        pytest.skip(f"app not importable: {e}")
    # Point the invoice-token module at the same db the fixture seeded (order id=1).
    from dashboard import practitioner_portal as PP
    monkeypatch.setattr(PP, "_LOG_DB", Path(db))
    token = PP.create_order_invoice_token(1)
    appmod.app.config["TESTING"] = True
    return appmod, appmod.app.test_client(), token


def test_add_then_remove_membership_reprices(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch)

    add = client.post(f"/api/invoice/{token}/membership",
                      json={"action": "add", "tier": "month"})
    assert add.status_code == 200, add.data
    j = add.get_json()["order"]
    assert any(l["slug"] == "membership:month" for l in j["lines"])
    ff = [l for l in j["lines"] if l["slug"] != "membership:month"]
    assert all(l["unit_cents"] < 7000 for l in ff)      # products now member-priced

    rem = client.post(f"/api/invoice/{token}/membership", json={"action": "remove"})
    assert rem.status_code == 200, rem.data
    j2 = rem.get_json()["order"]
    assert not any(l["slug"] == "membership:month" for l in j2["lines"])
    ff2 = [l for l in j2["lines"] if l["slug"] != "membership:month"]
    assert all(l["unit_cents"] == 7000 for l in ff2)    # reverted to list, $70 since 2026-10


def test_add_is_idempotent(tmp_path, monkeypatch):
    """Adding twice keeps exactly one membership line (strip-then-append)."""
    appmod, client, token = _client(tmp_path, monkeypatch)
    client.post(f"/api/invoice/{token}/membership", json={"action": "add", "tier": "month"})
    r = client.post(f"/api/invoice/{token}/membership", json={"action": "add", "tier": "month"})
    lines = r.get_json()["order"]["lines"]
    assert sum(1 for l in lines if l["slug"] == "membership:month") == 1


def test_unoffered_tier_rejected(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch)
    r = client.post(f"/api/invoice/{token}/membership",
                    json={"action": "add", "tier": "year_prepay"})
    assert r.status_code == 400


def test_bad_action_rejected(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch)
    r = client.post(f"/api/invoice/{token}/membership", json={"action": "frobnicate"})
    assert r.status_code == 400


def test_paid_invoice_blocked(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch)
    with sqlite3.connect(str(tmp_path / "chat_log.db")) as cx:
        cx.execute("UPDATE orders SET pay_status='paid' WHERE id=1")
        cx.commit()
    r = client.post(f"/api/invoice/{token}/membership",
                    json={"action": "add", "tier": "month"})
    assert r.status_code == 409


def test_cancelled_invoice_blocked(tmp_path, monkeypatch):
    """A cancelled (still unpaid) order can't be repriced by the customer.

    Glen, 2026-09-19: a cancelled order with no replacement shows the "invalid or
    expired" page, so its link now finds no order at all (404) before this route's
    own 409 guard is reached. Either way nothing is repriced."""
    appmod, client, token = _client(tmp_path, monkeypatch)
    with sqlite3.connect(str(tmp_path / "chat_log.db")) as cx:
        cx.execute("UPDATE orders SET status='cancelled' WHERE id=1")
        cx.commit()
    r = client.post(f"/api/invoice/{token}/membership",
                    json={"action": "add", "tier": "month"})
    assert r.status_code == 404
    assert "invalid or expired" in (r.get_json().get("error") or "")
    with sqlite3.connect(str(tmp_path / "chat_log.db")) as cx:
        items = cx.execute("SELECT items_json FROM orders WHERE id=1").fetchone()[0]
    assert "membership" not in (items or ""), "a cancelled order was repriced"


def test_already_member_blocked(tmp_path, monkeypatch):
    """A buyer who already owns a paid membership can't add another."""
    appmod, client, token = _client(tmp_path, monkeypatch, email="already-member@example.com")
    from datetime import datetime, timedelta
    # App boot (reload) created the real memberships table; insert an active tier grant.
    with sqlite3.connect(str(tmp_path / "chat_log.db")) as cx:
        cx.execute(
            "INSERT INTO memberships (id, email, granted_at, expires_at, source) "
            "VALUES (?,?,?,?,?)",
            ("m-toggle-1", "already-member@example.com", datetime.utcnow().isoformat(),
             (datetime.utcnow() + timedelta(days=30)).isoformat(), "membership_month"))
        cx.commit()
    r = client.post(f"/api/invoice/{token}/membership",
                    json={"action": "add", "tier": "month"})
    assert r.status_code == 409


def test_offer_injected_for_unpaid_nonmember(tmp_path, monkeypatch):
    """api_invoice_get surfaces membership_offer for an unpaid non-member."""
    appmod, client, token = _client(tmp_path, monkeypatch)
    r = client.get(f"/api/invoice/{token}")
    assert r.status_code == 200
    offer = r.get_json()["order"].get("membership_offer")
    assert offer is not None
    assert offer["tier"] == "month"
    assert offer["gross_cents"] == 10000
    assert offer["savings_cents"] > 0
    assert "month" in offer["offered_tiers"]


# ── the ASH-certification membership (bonus_cert) owns the group, 2026-09-25 ─

def _grant(tmp_path, email, source, days=30):
    from datetime import datetime, timedelta
    with sqlite3.connect(str(tmp_path / "chat_log.db")) as cx:
        cx.execute("INSERT INTO memberships (id, email, granted_at, expires_at, source) "
                   "VALUES (?,?,?,?,?)",
                   ("g-" + source + email, email, datetime.utcnow().isoformat(),
                    (datetime.utcnow() + timedelta(days=days)).isoformat(), source))
        cx.commit()


def test_a_cert_holder_sees_no_join_offer(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch, email="cert-inv@example.com")
    _grant(tmp_path, "cert-inv@example.com", "bonus_cert")
    assert client.get(f"/api/invoice/{token}").get_json()["order"].get("membership_offer") is None


def test_a_cert_holder_cannot_add_membership(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch, email="cert-add@example.com")
    _grant(tmp_path, "cert-add@example.com", "bonus_cert")
    r = client.post(f"/api/invoice/{token}/membership", json={"action": "add", "tier": "month"})
    assert r.status_code == 409


def test_a_line_added_before_the_cert_can_still_be_removed(tmp_path, monkeypatch):
    """Round 2: the offer card holds the only Remove button; hiding it trapped the line."""
    appmod, client, token = _client(tmp_path, monkeypatch, email="cert-trap@example.com")
    assert client.post(f"/api/invoice/{token}/membership",
                       json={"action": "add", "tier": "month"}).status_code == 200
    _grant(tmp_path, "cert-trap@example.com", "bonus_cert")
    assert client.get(f"/api/invoice/{token}").get_json()["order"].get("membership_offer") is not None
    assert client.post(f"/api/invoice/{token}/membership",
                       json={"action": "remove"}).status_code == 200


def test_toggle_keeps_the_owners_discount_adjustment_and_shipping(tmp_path, monkeypatch):
    # Glen, 2026-10-22: "keep them". Adding membership once dropped all three.
    appmod, client, token = _client(tmp_path, monkeypatch)
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        # "in-house" is what every owner-built invoice stores (review round 3).
        cx.execute("UPDATE orders SET source='in-house', discount_cents=1500, "
                   "adjustment_cents=-700, shipping_cents=1234 WHERE id=1")
        cx.commit()
        from dashboard import invoice_approval as _ia
        cx.row_factory = sqlite3.Row
        _ia.approve(cx, 1, by="rae", via="test")   # Rae approved it (2026-12-21)
    for action in ("add", "remove"):
        r = client.post(f"/api/invoice/{token}/membership",
                        json={"action": action, "tier": "month"})
        assert r.status_code == 200, r.data
        with sqlite3.connect(db) as cx:
            got = cx.execute("SELECT discount_cents, adjustment_cents, shipping_cents "
                             "FROM orders WHERE id=1").fetchone()
        assert tuple(got) == (1500, -700, 1234), (action, got)
        # What the client sees adds up from those same three, and matches what is stored.
        o = r.get_json()["order"]
        assert (o["discount_cents"], o["adjustment_cents"], o["shipping_cents"]) == (1500, -700, 1234)
        assert o["total_cents"] == o["subtotal_cents"] - 1500 - 700 + 1234, (action, o)
        with sqlite3.connect(db) as cx:
            assert cx.execute("SELECT total_cents FROM orders WHERE id=1").fetchone()[0] == o["total_cents"]



def test_a_checkout_orders_engine_discount_is_not_applied_again(tmp_path, monkeypatch):
    appmod, client, token = _client(tmp_path, monkeypatch)
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        cx.execute("UPDATE orders SET source='reorder', discount_cents=4200 WHERE id=1")
        cx.commit()
    r = client.post(f"/api/invoice/{token}/membership", json={"action": "add", "tier": "month"})
    assert r.status_code == 200, r.data
    assert r.get_json()["order"]["discount_cents"] == 0
