"""Card #1311 on the two chats that pick from a catalog: the products that are not for
children are neither offered to the model nor left in its reply."""
import pytest

import app


@pytest.fixture(autouse=True)
def _every_product_cleared(monkeypatch):
    """Card #1444 put an ingredient allow-list in front of these cautions, and ships it
    empty. These tests read the card #1311 layer behind it, so here every product is
    cleared. tests/test_child_nursing_gate.py reads the allow-list itself."""
    monkeypatch.setattr(app._allowlist, "allowed_for",
                        lambda audiences, connect, path=None: set((app._PRODUCTS or {}).get("products") or {}))


@pytest.mark.parametrize("route", ["client", "invoice"])
def test_the_model_is_not_offered_them(monkeypatch, route):
    offered = []

    def reply(message, history, catalog, overlay=""):
        offered.append(({c["slug"] for c in catalog}, overlay))
        return {"reply": "Try Brain Cleanse.", "suggested_slugs": ["brain-cleanse"]}
    monkeypatch.setattr(app._chat, "scoped_reply", reply)
    monkeypatch.setattr(app, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(app._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(app._pp, "client_unit_price_cents", lambda *a, **k: 100, raising=False)
    monkeypatch.setattr(app, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    c = app.app.test_client()
    for q in ("my son is 9 and sleeps badly, what helps?", "what helps me sleep?"):
        r = c.post(path, json={"message": q, "history": [], "email": "a@example.invalid"})
        assert r.status_code == 200, r.get_data(as_text=True)[:300]
        text = r.get_data(as_text=True)
        assert ("Brain Cleanse" in text) is (q == "what helps me sleep?")
    assert "brain-cleanse" not in offered[0][0] and "brain-cleanse" in offered[1][0]
    assert "NOT FOR CHILDREN" in offered[0][1].upper() and "CHILD" not in (offered[1][1] or "").upper()


def test_one_they_asked_about_can_be_explained():
    said = [{"role": "user", "content": "my son sleeps badly"}]
    cat = [{"slug": "brain-cleanse", "name": "Brain Cleanse"}, {"slug": "sleep-syntropy", "name": "Sleep Syntropy"}]
    kept, overlay = app._catalog_for("is Brain Cleanse ok for him?", said, cat)
    assert [c["slug"] for c in kept] == ["brain-cleanse"] and "Brain Cleanse" not in overlay
    r = app._with_closing_lines({"reply": "Brain Cleanse is not for children.", "suggested_slugs": ["brain-cleanse"]},
                                "is Brain Cleanse ok for him?", said)
    assert "Brain Cleanse" in r["reply"] and r["suggested_slugs"] == []
