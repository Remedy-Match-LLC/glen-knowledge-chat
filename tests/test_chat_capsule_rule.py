"""Every client chat path tells the model never to say a capsule can be opened (log 4153).

28 Dec 2026: asked "Can I open a Fibrosolve capsule and mix it into food?", the chat said yes,
with applesauce and refill tips. A prompt rule only (dashboard/capsule_rule.py). Routes are
stubbed as in test_cds_standing_rule_routes.py: the stream stub records the request and
raises, so nothing reaches the model or mail.

29 Dec 2026: a question about opening a capsule no longer reaches the model at all: code writes
the whole answer (dashboard/fixed_answers.py, tests/test_fixed_answers_capsule.py). The routes
here are asked a capsule question that does reach the model, so the rule is still checked
where the model is asked."""
import hashlib
import importlib
import json
import os
import re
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
            "with this exception only:") in cr.RULE


def test_the_rule_names_microbiomes_directions_as_allowed():
    """Glen, 2026-10-13: Microbiome's directions say to open the capsule, then close it and
    swallow it. The rule must not forbid them."""
    assert "Microbiome is the only product whose directions say to open a capsule" in cr.RULE
    assert "one such case" not in cr.RULE and "a product's own approved directions" not in cr.RULE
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
        "query": "How should I take Fibrosolve capsules?", "level": "self-healing",
        "mode": "brief", "history": [{"role": "user", "content": "hello"}]}))
    assert s.count(cr.RULE) == 1


def test_begin_match_sends_it(appmod):
    s = _system(appmod, appmod.app.test_client().post("/begin/match/chat", json={
        "query": "Can I open the capsules for my son?", "for_whom": "me"}))
    assert s.count(cr.RULE) == 1


def test_concierge_sends_it(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "is_member", lambda sid, email: True)
    s = _system(appmod, appmod.app.test_client().post("/begin/concierge/chat", json={
        "query": "How should I take the capsule?"}))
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
        f"/api/portal/{token}/chat", data=json.dumps({"query": "How should I take the capsules?"}),
        content_type="application/json"))
    assert s.count(cr.RULE) == 1


def test_practitioner_assist_sends_it(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "_practitioner_session_pid", lambda: 1)
    s = _system(appmod, appmod.app.test_client().post("/api/practitioner/assist", json={
        "query": "How should my patient take the capsules?"}))
    assert s.count(cr.RULE) == 1


def test_fireside_sends_it(appmod):
    r = appmod.app.test_client(use_cookies=False).post(
        "/begin/fireside/agent", json={"message": "How should I take the capsule?"},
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
                                      json={"query": "How should I take the capsules?"})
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

EXCEPTION = "with this exception only:"
MICROBIOME = "Microbiome is the only product whose directions say to open a capsule"


def _together(system, rule=None):
    assert system.count((rule or cr.RULE).strip()) == 1
    i, j, k = (system.index(x) for x in ("Never tell anyone a capsule can be opened", EXCEPTION, MICROBIOME))
    assert i < j < k and k - i < 400        # one block, in this order


def test_chat_sends_the_rule_with_the_microbiome_exception(appmod):
    _together(_system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "How do I take Microbiome?", "level": "self-healing", "mode": "brief",
        "history": [{"role": "user", "content": "hello"}]})))


def test_chat_with_a_capsule_question_sends_both(appmod):
    _together(_system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "How should I take Fibrosolve capsules?", "level": "health-care",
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
        "message": "How should I take Fibrosolve capsules?",
        "history": [], "email": "a@example.invalid"})
    assert r.status_code == 200
    systems = _scoped_system(appmod)
    assert len(systems) == 1
    assert systems[0].count(cr.SCOPED_RULE) == 1
    _together(systems[0], cr.SCOPED_RULE)
    # Round 2: scoped_reply forbids Remedy Match links and off-catalogue products.
    for part in APPROVED_SIZE4:
        assert part not in systems[0]
    assert "remedymatch.com" not in systems[0] and "Empty Vegicaps Size 4" not in systems[0]


# ---- Card 1667: the size 4 capsule answer -------------------------------------------------

# The approved text, pinned here so CI checks it without the vault.
APPROVED_SIZE4 = (
    'Alternatively, you can encapsulate the small amount of powder to avoid unpleasant tastes.',
    'We can supply very small size "4" capsules for you to use this way, and if the remedy is '
    'in an enteric capsule, this is actually essential to get the best benefits.',
    '[Empty Vegicaps Size 4](https://remedymatch.com/resources/391-empty-vegicaps-size-4)',
)
SPEC = os.path.expanduser("~/AI-Training/knowledge/07 Knowledge-Base/chat-wording/"
                          "2026-12-28-enteric-size4-answer.md")
SPEC_MD5 = "df7d9f2f27026d7184df348e4fd55643"
NEVER_FOR_A_CHILD = ('Never give it for a child or for a nursing mother. For a child or a nursing '
                     'mother, say: "Please ask us before you open a capsule."')


def test_the_exceptions_are_named_entries():
    assert [e["name"] for e in cr.EXCEPTIONS] == ["microbiome-directions", "size-4-capsule (card 1667)"]
    # 2026-12-29 live fault: only Microbiome's entry goes in the prompt; size 4 waits for code.
    assert cr.RULE.count(cr.EXCEPTIONS[0]["text"]) == 1
    assert cr.EXCEPTIONS[1]["text"] not in cr.RULE


def test_the_size4_answer_is_the_approved_text_byte_for_byte():
    assert cr.SIZE4_ANSWER == APPROVED_SIZE4
    assert 'size "4" capsules' in cr.SIZE4_ANSWER[1]   # the page's quotes are kept
    for part in APPROVED_SIZE4:                        # 2026-12-29: out of every prompt
        assert part not in cr.RULE and part not in cr.SCOPED_RULE


def test_the_size4_answer_matches_the_spec_file():
    """Lines 10, 12 and 14 of the approved spec file, read from the vault where it exists."""
    if not os.path.exists(SPEC):
        pytest.skip("the vault spec file is not on this machine; APPROVED_SIZE4 pins it")
    raw = open(SPEC, "rb").read()
    assert hashlib.md5(raw).hexdigest() == SPEC_MD5
    lines = raw.decode("utf-8").split("\n")
    para1, para2 = (lines[n - 1][2:] for n in (10, 12))   # drop the "> " quote mark
    link = re.search(r"\[Empty Vegicaps Size 4\]\([^)]*\)", lines[13]).group(0)
    assert (para1, para2, link) == cr.SIZE4_ANSWER
    for part in (para1, para2, link):
        assert part not in cr.RULE


def test_the_size4_answer_is_for_adults_and_drcaps_only():
    size4 = cr.EXCEPTIONS[1]["text"]
    assert size4.startswith("For an adult asking about opening a capsule of ")
    assert NEVER_FOR_A_CHILD in size4
    for name in cr.DRCAPS:
        assert name in size4
    assert "Spike Shield" not in size4                 # DRcaps since card 1878, not on card 1667
    assert "DHT Blocker" not in size4                  # DRcaps since card 1867, not on card 1667


SIZE4_SLUGS = {"glutathione-syntropy", "lipid-zyme", "scar-silk", "alkalize-bicarbonate-blend",
               "lens-zyme", "vitamin-c-syntropy", "clear-the-way", "fibrosolve"}


def test_the_size4_products_are_pinned_and_still_drcaps():
    """Round 2: the list is pinned in capsule_rule.py. A drift in capsule_copy fails here."""
    from dashboard import capsule_copy
    assert isinstance(cr.SIZE4_SLUGS, tuple)
    assert set(cr.SIZE4_SLUGS) == SIZE4_SLUGS and len(cr.SIZE4_SLUGS) == 8
    for slug in cr.SIZE4_SLUGS:
        assert capsule_copy.CAPSULE_BY_SLUG.get(slug) == "drcaps", slug
    drcaps = {s for s, k in capsule_copy.CAPSULE_BY_SLUG.items() if k == "drcaps"}
    # Card 1878 made DHT Blocker and Spike Shield DRcaps (2026-12-31). Card 1667 named
    # neither, so the size 4 answer is not widened to them.
    # Vitreous Vitality joined on Glen's protease rule (2026-12-31); also not widened.
    assert drcaps - SIZE4_SLUGS == {"microbiome", "dht-blocker", "spike-shield",
                                    "vitreous-vitality"}


def test_an_unknown_slug_raises():
    with pytest.raises(ValueError):
        cr._names(("fibrosolve", "no-such-product"))


def test_chat_sends_microbiome_but_not_size4(appmod):
    system = _system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "How should I take Fibrosolve capsules?", "level": "health-care",
        "mode": "brief", "history": [{"role": "user", "content": "hello"}]}))
    assert system.count(cr.EXCEPTIONS[0]["text"]) == 1
    for part in APPROVED_SIZE4:                        # 2026-12-29 live fault: never in the prompt
        assert part not in system
    assert system.count(cr.LINE) >= 1


def test_the_child_gated_chat_still_sends_the_rule_and_the_child_limit(appmod, monkeypatch):
    """A child question goes through the child and nursing gate; the rule still goes with it."""
    gated, real = [], appmod._not_for_children

    def spy(*a, **k):
        out = real(*a, **k)
        gated.append(getattr(out, "gate", None) or bool(out))
        return out
    monkeypatch.setattr(appmod, "_not_for_children", spy)
    system = _system(appmod, appmod.app.test_client().post("/chat", json={
        "query": "Can I open a Fibrosolve capsule for my 6 year old?", "level": "health-care",
        "mode": "brief", "history": [{"role": "user", "content": "hello"}]}))
    assert system.count(cr.RULE.strip()) == 1
    assert NEVER_FOR_A_CHILD not in system            # it lived inside the size 4 entry
    for part in APPROVED_SIZE4:
        assert part not in system
    assert gated and any(gated)                       # the gate did fire for this question


def test_microbiome_keeps_only_its_own_directions():
    """Coordinator, 28 Dec 2026: Microbiome is DRcaps, but the size 4 answer is not for it."""
    size4 = cr.EXCEPTIONS[1]["text"]
    listed = size4.split("opening a capsule of ", 1)[1].split(", you may give", 1)[0]
    assert "Microbiome" not in listed.split(", ")
    assert "Microbiome" not in cr.DRCAPS
    assert "Microbiome is the only product" in cr.EXCEPTIONS[0]["text"]


def test_no_prompt_carries_any_size4_text():
    """2026-12-29 live fault: no fragment of the size 4 answer reaches any prompt."""
    for rule in (cr.RULE, cr.SCOPED_RULE):
        for frag in ('size "4"', "Size 4", "vegicaps-size-4", "encapsulate", "enteric capsule",
                     "card 1667", "size-4"):
            assert frag not in rule, frag
        # The base rule covers everyone, a child included.
        assert "Never tell anyone a capsule can be opened" in rule
        assert cr.LINE in rule
