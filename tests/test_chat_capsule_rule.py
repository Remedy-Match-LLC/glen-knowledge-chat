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


def test_the_rule_names_no_product_as_enteric():
    assert "Never name or describe any product as enteric, enteric-coated or delayed-release." in cr.RULE
    assert "must not be opened" not in cr.RULE.lower()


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
