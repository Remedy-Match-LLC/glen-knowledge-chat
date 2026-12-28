"""Every client chat path tells the model never to say a capsule can be opened (log 4153).

28 Dec 2026: asked "Can I open a Fibrosolve capsule and mix it into food?", the chat said yes,
with applesauce and refill tips. A prompt rule only (dashboard/capsule_rule.py). Routes are
stubbed as in test_cds_standing_rule_routes.py: the stream stub records the request and
raises, so nothing reaches the model or mail."""
import importlib
import json
import sqlite3

import pytest

from dashboard import capsule_rule as cr

LINE = "Please ask us before you open a capsule."


class _Stop(Exception):
    pass


class _Match:
    def __init__(self, text):
        self.metadata = {"text": text, "source": "test", "url": ""}
        self.score = 0.9
        self.id = "t1"


class _Resp:
    class _C:
        text = "OPEN"
    content = [_C()]


@pytest.fixture()
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("FIRESIDE_ENABLED", "true")
    import app
    importlib.reload(app)
    app.app.config["TESTING"] = True
    captured = []

    def _stream(**kw):
        captured.append(kw)
        raise _Stop("stub: request captured")

    created = []

    def _create(**kw):
        created.append(kw)
        return _Resp()
    monkeypatch.setattr(app._cl.messages, "create", _create)
    app._created = created
    monkeypatch.setattr(app._cl.messages, "stream", _stream)
    monkeypatch.setattr(app, "embed", lambda text: [0.0] * 1536)
    snippet = [_Match("Fibrosolve: take 1 to 2 capsules a day between meals.")]
    monkeypatch.setattr(app, "query_all_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "_match_query_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "build_product_directive",
                        lambda snippets_text="", query_text="": "PRODUCT LINK TABLE (stub)")
    monkeypatch.setattr(app, "_community_related", lambda *a, **k: [])
    monkeypatch.setattr(app, "_fireside_coverage_async", lambda *a, **k: None, raising=False)
    app._captured = captured
    return app


def _system(app, r):
    body = r.get_data(as_text=True)
    assert r.status_code == 200, body[:500]
    assert len(app._captured) == 1, body[:500]
    return app._captured[0]["system"]


# ---- The rule says what was ruled ---------------------------------------------------------

def test_the_rule_carries_the_titration_line_verbatim():
    assert cr.LINE == LINE
    assert '"' + LINE + '"' in cr.RULE


def test_the_rule_forbids_saying_a_capsule_can_be_opened():
    assert ("Never tell anyone a capsule can be opened, emptied, sprinkled or mixed into food, "
            "unless you are quoting a product's own approved directions word for word.") in cr.RULE


def test_the_rule_names_microbiomes_directions_as_allowed():
    """Glen, 2026-10-13: Microbiome's directions say to open the capsule, then close it and
    swallow it. The rule must not forbid them."""
    assert "Microbiome's approved directions are one such case" in cr.RULE
    assert "close the capsule and swallow it" in cr.RULE


def test_the_rule_names_no_product_as_enteric_but_lets_the_label_be_quoted():
    """Blind round: 10 products' approved ingredient text says "Enteric" or "DRcaps
    delayed-release". The chat may quote it; it may not say it on its own."""
    assert ("Never describe, on your own, a product as enteric or delayed-release; you may "
            "quote a product's own approved ingredient or label text word for word.") in cr.RULE
    assert "Never name or describe any product as enteric" not in cr.RULE
    assert "must not be opened" not in cr.RULE.lower()


def test_the_rule_leaves_empty_vegicaps_alone():
    """Blind round: Empty Vegicaps are sold empty, for filling."""
    assert "This does not apply to Empty Vegicaps, which are sold empty for filling." in cr.RULE


# ---- Every client chat path carries it ----------------------------------------------------

def test_the_standing_rule_carries_it_once(appmod):
    assert appmod._STANDING_USE_RULE.count(cr.RULE) == 1


@pytest.mark.parametrize("level", ["self-healing", "health-care", "science", "anything"])
def test_every_level_carries_it_once(appmod, level):
    """The emailed full report and /chat use get_system_prompt."""
    assert appmod.get_system_prompt(level).count(cr.RULE) == 1


def test_chat_sends_it(appmod):
    s = _system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "Can I open a Fibrosolve capsule and mix it into food?", "level": "self-healing",
        "mode": "brief", "history": [{"role": "user", "content": "hello"}]}))
    assert s.count(cr.RULE) == 1


def test_begin_match_sends_it(appmod):
    s = _system(appmod, appmod.app.test_client().post("/begin/match/chat", json={
        "query": "Can I open the capsules for my son?", "for_whom": "me"}))
    assert s.count(cr.RULE) == 1


def test_concierge_sends_it(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "is_member", lambda sid, email: True)
    s = _system(appmod, appmod.app.test_client().post("/begin/concierge/chat", json={
        "query": "Can I open the capsule?"}))
    assert s.count(cr.RULE) == 1


def test_portal_chat_sends_it(appmod):
    from dashboard import client_portal
    with sqlite3.connect(appmod.LOG_DB) as cx:
        client_portal.init_client_portal_table(cx)
        token, _ = client_portal.upsert_portal(
            cx, email="capsule-rule@example.invalid", name="T",
            content={"layers": [{"n": 1, "title": "Gut", "remedy": "Para-Cleanse"}],
                     "findings": [], "reorder_items": []})
    s = _system(appmod, appmod.app.test_client().post(
        f"/api/portal/{token}/chat", data=json.dumps({"query": "Can I open the capsules?"}),
        content_type="application/json"))
    assert s.count(cr.RULE) == 1


def test_practitioner_assist_sends_it(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "_practitioner_session_pid", lambda: 1)
    s = _system(appmod, appmod.app.test_client().post("/api/practitioner/assist", json={
        "query": "Can my patient open the capsules?"}))
    assert s.count(cr.RULE) == 1


def test_fireside_sends_it(appmod):
    r = appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": "Can I open the capsule?"},
        headers={"Cookie": "amg_session=caprule"})
    s = _system(appmod, r)
    assert s.count(cr.RULE) == 1


def test_fireside_build_system_carries_it():
    from dashboard import fireside_agent
    assert fireside_agent.build_system({}, 1, "hello").count(cr.RULE) == 1


EDUCATION = "Always end with: 'This is education, not a promise to diagnose, treat, cure, or prevent any disease.'"


def test_scan_chat_carries_it_before_the_closing_line(appmod):
    s = appmod._SCAN_CHAT_SYSTEM
    assert s.count(cr.RULE.strip()) == 1
    assert s.rstrip().endswith("prevent any disease.'")


def test_the_scan_chat_route_sends_it(appmod):
    """The route itself, with a stubbed model: the prompt it sends holds the rule once, and
    the education line is still the last line of the scan-chat instructions. The route adds
    the member's facts or the educate-only policy after those instructions, as it did before."""
    r = appmod.app.test_client().post("/member/scan-analysis/chat",
                                      json={"query": "Can I open the capsules?"})
    assert r.status_code == 200, r.get_data(as_text=True)[:300]
    sent = [c["system"] for c in appmod._created if appmod._SCAN_CHAT_SYSTEM in c.get("system", "")]
    assert len(sent) == 1
    s = sent[0]
    assert s.count(cr.RULE.strip()) == 1
    assert s.index(cr.RULE.strip()) < s.index(EDUCATION)
    head = s[:s.index(EDUCATION) + len(EDUCATION)]
    assert head.endswith(appmod._SCAN_CHAT_SYSTEM.rstrip()[-len(EDUCATION):])
    assert s.count(EDUCATION) == 1


# ---- At the model boundary: the rule and the Microbiome exception arrive together ----------
# These check what is sent to the model. What the model then says is untested: that needs a
# real model.

EXCEPTION = "unless you are quoting a product's own approved directions word for word"
MICROBIOME = "Microbiome's approved directions are one such case"


def _together(system):
    assert system.count(cr.RULE.strip()) == 1
    i, j, k = (system.index(x) for x in ("Never tell anyone a capsule can be opened", EXCEPTION, MICROBIOME))
    assert i < j < k and k - i < 400        # one block, in this order


def test_chat_sends_the_rule_with_the_microbiome_exception(appmod):
    _together(_system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "How do I take Microbiome?", "level": "self-healing", "mode": "brief",
        "history": [{"role": "user", "content": "hello"}]})))


def test_chat_with_a_capsule_question_sends_both(appmod):
    _together(_system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "Can I open a Fibrosolve capsule and mix it into food?", "level": "health-care",
        "mode": "brief", "history": [{"role": "user", "content": "hello"}]})))


def test_fireside_sends_both(appmod):
    _together(_system(appmod, appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": "How do I take Microbiome?"},
        headers={"Cookie": "amg_session=caprule2"})))


# ---- The catalog chats: scoped_reply (blind round, HIGH) ------------------------------------

def _scoped_system(app):
    from dashboard import practitioner_chat as pc
    return [c["system"] for c in app._created if str(c.get("system", "")).startswith(pc._SYSTEM)]


@pytest.mark.parametrize("route", ["client", "invoice"])
def test_the_catalog_chats_send_it(appmod, monkeypatch, route):
    """/api/client/<code>/chat and /api/invoice/<token>/chat answer through scoped_reply.
    The real scoped_reply runs; only the model call is stubbed."""
    monkeypatch.setattr(appmod._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(appmod, "_invoice_order_for_token",
                        lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(appmod, "_build_ff_catalog",
                        lambda: [{"slug": "fibrosolve", "name": "Fibrosolve"}])
    path = {"client": "/api/client/x/chat", "invoice": "/api/invoice/x/chat"}[route]
    r = appmod.app.test_client().post(path, json={
        "message": "Can I open a Fibrosolve capsule and mix it into food?",
        "history": [], "email": "a@example.invalid"})
    assert r.status_code == 200
    systems = _scoped_system(appmod)
    assert len(systems) == 1
    assert systems[0].count(cr.RULE) == 1
    _together(systems[0])
