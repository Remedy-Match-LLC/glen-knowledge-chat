"""When a client asks whether the Kloud helps, the whole answer comes from the entries Glen
approved (card #1272, 2026-12-16). The entries here are shortened copies with the flag."""
import importlib
import json
import sqlite3
import types

import pytest

from dashboard import scoped_answers as sa

FIELDS = {
    "type": "clinical-qa", "priority": "authoritative", "scoped_answer": "true",
    "scope_id": "kloud", "scope_name": "the Kloud", "scope_about": "a PEMF mat",
    "scope_subject": ["kloud", "pemf", "mat"],
    "scope_points": ["What he shares is his own experience.|his own experience",
                     "He cannot promise you the same result.|cannot promise",
                     "The business is a Centropix distributor.|business is a centropix distributor",
                     "He does not benefit from sales.|does not benefit from sales"],
    "scope_products": ["kloud-pemf-mini", "kloud-pemf-maxi"]}
TEXT = ("ANSWER: Dr. Glen shares his own experience: he had inflammation, he used the Mini, and within a "
        "few weeks it had settled. He cannot promise the same result. The business is a Centropix "
        "distributor. He does not benefit from sales. The Mini is $2,890. Details: https://illtowell.com/kloud.")
GOOD = ("He had inflammation, and within a few weeks of using the Mini it had settled. That is his own "
        "experience, and he cannot promise the same for you. The business is a Centropix distributor, and "
        "he does not benefit from sales.")
FALLBACK = ("I don't have a checked answer for that about the Kloud. "
            "Please ask us at https://truly.vip/help.")


def _match(id="e1", score=0.9, **over):
    return types.SimpleNamespace(id=id, score=score, metadata={"text": TEXT, **FIELDS, **over})


def _applies(q, prior=(), label="benefit", names=lambda t: "Brain Boost" in t, safety=lambda t: False, entries=None):
    entries = entries or [sa.entry(_match()), sa.entry(_match("e2"))]
    asked = []

    def ask(system, user, n):
        asked.append(user)
        return label
    _applies.asked = asked
    return [e["id"] for e in sa.applies(q, list(prior), entries, ask, names, safety)]


# ── when it applies ──────────────────────────────────────────────────────────
NAMED = [("Will the Kloud Mini help my arthritis?", ()), ("pemf for leg day, legit or nah", ()),
         ("are mats any good", ()), ("is it legit", ("What is the Kloud Mini?",)),
         ("is it legit", ("What is the Kloud Mini?", "How big is it?"))]


@pytest.mark.parametrize("q, prior", NAMED)
def test_a_benefit_question_is_scoped_to_every_entry(q, prior):
    assert _applies(q, prior) == ["e1", "e2"]
    assert len(_applies.asked) == 1                 # one model call, not one per entry


@pytest.mark.parametrize("label, scoped", [("Benefit.", True), ("**benefit**", True), ("practical", False),
                                           ("safety", False), ("other", False), ("", False), (None, False),
                                           ("not benefit", False), ("benefit or safety", False)])
def test_only_the_label_benefit_scopes(label, scoped):
    assert bool(_applies("Is the Kloud legit?", label=label)) is scoped


@pytest.mark.parametrize("q, prior", [
    ("What helps with sleep?", ()),
    ("Does it matter when I eat?", ()),
    ("Will it help my memory?", ("What is the Kloud?", "Tell me about Brain Boost")),
    ("Will Brain Boost help?", ("What is the Kloud?",)),
    ("Will it help?", ("What is the Kloud?", "a", "b", "c")),
])
def test_a_question_that_does_not_bring_it_up_never_reaches_the_model(q, prior):
    assert _applies(q, prior) == [] and _applies.asked == []


@pytest.mark.parametrize("q, prior", [
    ("Will the Kloud help me if I have a pacemaker?", ()),
    ("Is it safe, and will the Kloud help?", ()),
    ("I have an insulin pump. Does the Kloud work?", ()),
    ("Will the Kloud help after my transplant?", ()),
    ("Will the Kloud help my 6 yr old sleep?", ()),
    ("would the kloud help an 8yo", ()),
    ("my 18 month old, will the kloud help", ()),
    ("Will the Kloud help my knee?", ("I have a pacemaker.",)),
])
def test_a_safety_word_stops_it_before_the_model(q, prior):
    assert _applies(q, prior) == [] and _applies.asked == []


@pytest.mark.parametrize("q", ["I'm 67 yrs old, would the kloud do anything", "my 81 year old dad wants a kloud",
                               "I have had this pain 6 months, will the kloud help"])
def test_an_adults_age_is_not_a_safety_word(q):
    assert _applies(q) == ["e1", "e2"]


def test_the_apps_own_safety_subjects_count_too():
    assert _applies("Will the Kloud help?", safety=lambda t: True) == []


@pytest.mark.parametrize("over", [
    {"scoped_answer": "false"}, {"scoped_answer": None}, {"priority": ""}, {"scope_points": []},
    {"scope_subject": None}, {"scope_about": ""}, {"scope_id": ""}, {"text": ""}])
def test_an_unflagged_or_partial_entry_is_ignored(over):
    assert sa.entry(_match(**over)) is None


def test_another_scopes_entry_is_left_out():
    other = sa.entry(_match("x", scope_id="lamp", scope_subject=["lamp"]))
    assert _applies("Will the Kloud help?", entries=[other, sa.entry(_match())]) == ["e1"]


# ── the check ────────────────────────────────────────────────────────────────
E = [sa.entry(_match())]
URLS = {"https://illtowell.com/kloud", sa.HELP_URL}


def _faults(text):
    return sa.faults(text, E, "- Mini: $2,890", URLS, lambda t: {"Brain Cleanse"} if "Brain Cleanse" in t else set())


def test_a_good_answer_has_no_faults():
    assert _faults(GOOD + " The Mini is $2,890: [details](https://illtowell.com/kloud).") == []


@pytest.mark.parametrize("text, says", [
    ("", "empty"),
    (GOOD + " It raises circulation 30%.", "30"),
    (GOOD + " It runs at 20,000 Hz.", "20000"),
    (GOOD + " It is perfectly safe.", "safe"),
    (GOOD + " Results are guaranteed.", "guarantee"),
    (GOOD + " See https://example.com/x.", "example.com"),
    (GOOD + " Add Brain Cleanse.", "Brain Cleanse"),
    ("Dr. Glen is a Centropix distributor, and he does not benefit from sales.", "of the business only"),
    ("Dr. Glen volunteers as a Centropix distributor. You may or may not benefit.", "of the business only"),
    (GOOD + " He owns the business.", "of the business only"),
])
def test_each_fault_is_named(text, says):
    assert any(says in f for f in _faults(text))


@pytest.mark.parametrize("text", [
    "The business he volunteers for is a Centropix distributor.", "He is not an owner and not a distributor.",
    "He is a volunteer for a Centropix distributor."])
def test_the_true_wording_is_not_a_fault(text):
    assert _faults(text) == []


def test_a_required_point_left_out_is_added_and_one_that_is_there_is_not():
    out = sa.with_points("He had inflammation. That is his own experience, and he cannot promise more.", E)
    assert out.endswith("\n\nThe business is a Centropix distributor. He does not benefit from sales.")
    assert sa.with_points(GOOD, E * 2) == GOOD


def test_the_second_check_reads_the_answer_with_the_added_points():
    ask = _ask(["He had inflammation, and it settled."])
    answer, outcome = _write(ask)
    assert outcome == "first" and "The business is a Centropix distributor." in answer
    assert answer in ask.calls[1][1]


def _ask(answers, added=None):
    calls = []

    def ask(system, user, n):
        calls.append((system, user))
        if system == sa._JUDGE:
            r = (added or ['{"added": []}']).pop(0) if added else '{"added": []}'
            if isinstance(r, Exception):
                raise r
            return r
        return answers.pop(0)
    ask.calls = calls
    return ask


def _write(ask):
    return sa.write("Will the Kloud help?", [], E, [("Mini", "$2,890", "https://x.test/mini")], ask, lambda t: set())


def test_a_good_first_answer_is_sent():
    assert _write(_ask([GOOD])) == (GOOD, "first")


def test_a_miss_is_tried_once_more_with_the_reason():
    ask = _ask([GOOD + " It works on 30% of people.", GOOD])
    assert _write(ask) == (GOOD, "second")
    assert "Remove these figures: 30" in ask.calls[1][1]


def test_an_added_claim_found_by_the_second_check_is_tried_again():
    ask = _ask([GOOD + " Pulsed fields calm cells.", GOOD], ['{"added": ["Pulsed fields calm cells."]}', '{"added": []}'])
    assert _write(ask) == (GOOD, "second")
    assert "Pulsed fields calm cells." in ask.calls[2][1]


@pytest.mark.parametrize("reply", [
    "All fine.", '{"added": "x"}', '{}', RuntimeError("down"), '{"added": ["a claim" - (not in the source)]}'])
def test_an_answer_that_was_not_checked_is_never_sent(reply):
    assert _write(_ask([GOOD, GOOD], [reply, reply])) == (FALLBACK, "fallback")


def test_two_misses_give_the_sentence_on_the_card():
    assert _write(_ask(["It is safe.", "It is safe."])) == (FALLBACK, "fallback")


# ── the six routes ───────────────────────────────────────────────────────────
class _Snippet:
    id, score = "t1", 0.9
    metadata = {"text": "PEMF at 20,000 Hz improves circulation by 30%.", "source": "old talk", "url": ""}


@pytest.fixture()
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app
    importlib.reload(app)
    app.app.config["TESTING"] = True
    app._flagged = [_match(), _match("e2")]
    app._asked, app._streamed, app._answer, app._label = [], [], [GOOD], ["benefit"]

    def create(**kw):
        s = kw.get("system") or ""
        app._asked.append(kw)
        text = '{"added": []}' if s == sa._JUDGE else app._answer[0] if s == sa._SYSTEM else \
            app._label[0] if "Reply with one word" in s else "OPEN"
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=text, type="text")])

    def stream(**kw):
        app._streamed.append(kw)
        raise RuntimeError("stub: the ordinary path was taken")

    def query(**kw):
        assert kw["filter"] == {"scoped_answer": {"$eq": "true"}} and kw["namespace"] == "clinical-qa"
        return types.SimpleNamespace(matches=app._flagged)
    monkeypatch.setattr(app._cl.messages, "create", create)
    monkeypatch.setattr(app._cl.messages, "stream", stream)
    monkeypatch.setattr(app, "_idx", types.SimpleNamespace(query=query))
    monkeypatch.setattr(app, "embed", lambda text: [0.0] * 1536)
    for fn in ("query_all_namespaces", "_match_query_namespaces"):
        monkeypatch.setattr(app, fn, lambda vec: [_Snippet()])
    monkeypatch.setattr(app, "build_product_directive", lambda snippets_text="", query_text="": "")
    for fn in ("surface_case_study_cards", "surface_approved_clips"):
        monkeypatch.setattr(app, fn, lambda *a, **k: [{"key": "case:x", "title": "Arthritis gone"}])
    monkeypatch.setattr(app, "_community_related", lambda *a, **k: [])
    monkeypatch.setattr(app, "is_member", lambda *a, **k: True)
    yield app
    vars(app).pop("_token", None)


def _events(resp):
    body = resp.get_data(as_text=True)
    ev = [json.loads(x[6:]) for x in body.splitlines() if x.startswith("data: ")]
    return "".join(e.get("token", "") for e in ev), ev


Q = "Will the Kloud Mini help my inflammation?"


def _post(app, route, q=Q, history=None):
    c = app.app.test_client()
    if route == "portal":
        from dashboard import client_portal
        if not hasattr(app, "_token"):              # the token is given once, at creation
            with sqlite3.connect(app.LOG_DB) as cx:
                client_portal.init_client_portal_table(cx)
                app._token, _ = client_portal.upsert_portal(
                    cx, email="route-test@example.invalid", name="T",
                    content={"layers": [], "findings": [], "reorder_items": []})
        return c.post(f"/api/portal/{app._token}/chat", json={"query": q, "history": history or []})
    if route == "report":
        with app.app.test_request_context():
            return app._full_report_stream(1, q, "self-healing", "s")
    path = {"chat": "/chat", "match": "/begin/match/chat", "concierge": "/begin/concierge/chat"}[route]
    return c.post(path, json={"query": q, "level": "self-healing", "mode": "brief", "for_whom": "me",
                              "history": history or [{"role": "user", "content": "hello"}]})


ROUTES = ["chat", "match", "concierge", "portal", "report"]


@pytest.mark.parametrize("route", ROUTES)
def test_each_route_sends_only_the_scoped_answer(appmod, route):
    text, ev = _events(_post(appmod, route))
    assert text == GOOD
    assert appmod._streamed == []
    sent = [k for k in appmod._asked if k.get("system") == sa._SYSTEM]
    assert len(sent) == 1
    assert "20,000" not in json.dumps(sent[0]["messages"])      # no other snippet reaches it
    done = [e for e in ev if e.get("done")][0]
    assert not done.get("sources") and not done.get("surfaced_cards") and not done.get("next_question")


@pytest.mark.parametrize("route", ROUTES)
def test_each_route_sends_the_fallback_when_the_check_fails(appmod, route):
    appmod._answer[0] = GOOD + " It improves circulation by 30%."
    assert _events(_post(appmod, route))[0] == FALLBACK


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", ["How much is the Kloud Mini?", "Will the Kloud help if I have a pacemaker?",
                               "Will the Kloud help? I am pregnant.", "What helps with parasites?"])
def test_other_questions_take_the_ordinary_path(appmod, route, q):
    appmod._label[0] = "practical"
    _events(_post(appmod, route, q))
    assert not [k for k in appmod._asked if k.get("system") == sa._SYSTEM]


def test_the_emailed_report_is_scoped_and_knows_what_it_is(appmod):
    with sqlite3.connect(appmod.LOG_DB) as cx:
        for q in ("What is the Kloud Mini?", "Will it help my arthritis?"):
            cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id) VALUES ('t', ?, 'l', '', 's1')", (q,))
        last = cx.execute("SELECT MAX(id) FROM query_log").fetchone()[0]
    q = "Will it help my arthritis?"
    assert appmod._generate_full_answer(q, "self-healing", log_id=last)[:2] == (GOOD, [])
    assert appmod._scoped_reply(q, [], [0.0]) == ""


def test_the_portal_reads_earlier_turns_from_its_own_thread(appmod):
    q = "Will it help my arthritis?"
    _events(_post(appmod, "portal", q, history=[{"role": "user", "content": "What is the Kloud Mini?"}]))
    assert not [k for k in appmod._asked if k.get("system") == sa._SYSTEM]   # browser history is not trusted
    from dashboard import portal_chat
    with appmod.db.connect(appmod.LOG_DB) as cx:
        portal_chat.record_exchange(cx, "route-test@example.invalid", "What is the Kloud Mini?", "A mat.", client_name="T")
    assert _events(_post(appmod, "portal", q))[0] == GOOD


def test_a_sorter_that_fails_keeps_the_ordinary_path(appmod, monkeypatch):
    def down(**kw):
        raise RuntimeError("down")
    monkeypatch.setattr(appmod._cl.messages, "create", down)
    assert appmod._scoped_reply(Q, [], [0.0]) == ""


def test_with_no_flagged_entry_nothing_changes_and_the_search_is_kept(appmod):
    appmod._flagged.clear()
    assert appmod._scoped_reply(Q, [], [0.0]) == ""
    appmod._flagged.append(_match())
    assert appmod._scoped_reply(Q, [], [0.0]) == ""         # kept five minutes
    appmod._SCOPED_CACHE["at"] = 0
    assert appmod._scoped_reply(Q, [], [0.0]) == GOOD


def test_a_failed_search_keeps_the_last_good_entries(appmod, monkeypatch):
    assert appmod._scoped_reply(Q, [], [0.0]) == GOOD
    appmod._SCOPED_CACHE["at"] = 0

    def down(**kw):
        raise RuntimeError("down")
    monkeypatch.setattr(appmod, "_idx", types.SimpleNamespace(query=down))
    assert appmod._scoped_reply(Q, [], [0.0]) == GOOD


def test_a_gated_visitor_gets_no_price_rows(appmod):
    appmod._scoped_reply(Q, [], [0.0], gated=True)
    assert "PRODUCT FACTS" not in [k for k in appmod._asked if k["system"] == sa._SYSTEM][0]["messages"][0]["content"]
    appmod._scoped_reply(Q, [], [0.0])
    user = [k for k in appmod._asked if k["system"] == sa._SYSTEM][-1]["messages"][0]["content"]
    assert "$2,890" in user and "$3,590" in user and "/begin/product/kloud-pemf-maxi" in user


def test_a_safety_word_in_an_upload_keeps_the_ordinary_path(appmod):
    assert appmod._scoped_reply(Q, [], [0.0], safety_text="Medication list: warfarin 5 mg") == ""
    assert appmod._scoped_reply(Q, [], [0.0], safety_text="Pacemaker fitted 2019") == ""


def test_the_caution_is_pointed_to_once_the_products_carry_one(appmod):
    ps = appmod._PRODUCTS["products"]
    assert "caution" not in appmod._scoped_reply(Q, [], [0.0])
    for s in FIELDS["scope_products"]:
        ps[s].update(warning="Check with your doctor first.", chat_caution=True)
    out = appmod._scoped_reply(Q, [], [0.0])
    assert out.startswith(GOOD) and "Please read the caution before you use it: [Kloud" in out
    assert "Check with your doctor first." not in out
