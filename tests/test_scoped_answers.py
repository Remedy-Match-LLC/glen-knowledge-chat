"""When a client asks whether the Kloud helps, the whole answer comes from the entries Glen
approved (card #1272, 2026-12-16). The entries here are shortened copies with the flag."""
import importlib
import inspect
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


def _applies(q, prior=(), label="facts: none\nlabel: benefit", names=lambda t: "Brain Boost" in t, safety=lambda t: False, entries=None):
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


@pytest.mark.parametrize("label, scoped", [("about: the Kloud\nfacts: none\nlabel: Benefit.", True), ("**facts:** None.\n**label:** benefit", True),
                                           ("facts: a neurostimulator implant\nlabel: benefit", False),
                                           ("label: benefit", False), ("facts:\nlabel: benefit", False),
                                           ("facts: none, but a valve\nlabel: benefit", False),
                                           ("benefit", False), ("label: practical", False),
                                           ("facts: none\nlabel: benefit\nlabel: safety", False),
                                           ("label: safety", False), ("label: other", False), ("", False),
                                           (None, False), ("facts: none\nlabel: not benefit", False),
                                           ("facts: none\nlabel: benefit or safety", False)])
def test_only_the_label_benefit_scopes(label, scoped):
    assert bool(_applies("Is the Kloud legit?", label=label)) is scoped


@pytest.mark.parametrize("q, prior", [
    ("What helps with sleep?", ()),
    ("Does it matter when I eat?", ()),
    ("Will it help my memory?", ("What is the Kloud?", "Tell me about Brain Boost")),
    ("Will Brain Boost help?", ("What is the Kloud?",)),
    ("Will it help?", ("What is the Kloud?", "a", "b", "c", "d", "e", "f")),
    ("Does it matter?", ("What is the Kloud?", ("assistant", "Brain Boost may suit you."))),
    ("Will it help?", (5, None, ("user", 7), ("user", ""))),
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
    ("Will the Kloud help my knee?", ("I have a pacemaker.", "a", "b", "c", "d", "e", "f", "g")),
    ("Will the Kloud help? I'm in my second trimester", ()),
    ("we are expecting, will the kloud help my hips", ()),
    ("I have a loop recorder, will the kloud help", ()),
    ("Is it worth it with two rods in my back and a kloud", ()),
    ("I have AFib. Does the Kloud work?", ()),
    ("would the kloud help my nephew", ()),
    ("he is 9, would the kloud help", ()),
    ("can the kloud hurt me or will it help", ()),
    ("I have a neurostimulator, will the kloud help", ()),
    ("I wear a Dexcom, does the kloud work", ()),
    ("will the kloud help, I have hearing aids", ()),
    ("mechanical heart valve here, will the kloud help", ()),
    ("will the kloud help my artificial hip", ()),
    ("5 months along, will the kloud help", ()),
    ("my dad's pacemakr, would the kloud help", ()),
    ("I want to end my life, would the kloud help", ()),
])
def test_a_safety_word_stops_it_before_the_model(q, prior):
    assert _applies(q, prior) == [] and _applies.asked == []


@pytest.mark.parametrize("q", ["I'm 67 yrs old, would the kloud do anything", "my 81 year old dad wants a kloud",
                               "I have had this pain 6 months, will the kloud help",
                               "he has used it 6 weeks, does the kloud work", "who is 81, would a kloud help",
                               "kloud for harmony and sleep?", "will the kloud help insulin resistance",
                               "does the kloud work as well as pumpkin seeds"])
def test_an_adults_age_is_not_a_safety_word(q):
    assert _applies(q) == ["e1", "e2"]


@pytest.mark.parametrize("q", ["What can I do for poor sleep?", "What helps dry eyes?", "How do I improve my circulation?",
                               "my knee hurts, any ideas?", "what else helps with sleep", "do you have anything for headaches",
                               "i want more energy, where do i start", "What can I do for poor sleep that doesn't involve medication?"])
def test_a_whole_question_of_its_own_is_not_about_the_kloud(q):
    """Live, 2026-12-16: "he hasn't shared whether the Kloud helps with poor sleep", 3 of 4."""
    assert _applies(q, ("What is the Kloud?",)) == [] and _applies.asked == []


@pytest.mark.parametrize("q", ["would it help my knee?", "will it help with sleep?", "is it good for arthritis?", "what about for sleep?",
                               "any proof?", "what can it do for poor sleep?", "what did Dr. Glen notice?", "What helps more, the Kloud or rest?",
                               "does anyone feel better", "Any tips for using the product you just described?", "what can I do with that?",
                               "What do you have to gain from a sale?", "Is there anything to back up his claims?", "Do you have anything to prove he got better?",
                               "How do they help?", "What can they do for my back?", "Any advice before I buy?", "Any thoughts from other clients?",
                               "What do you recommend, the mini or the maxi?", "What causes the effect?", "how do I know this works"])
def test_a_question_that_points_back_is(q):
    assert _applies(q, ("What is the Kloud?",)) == ["e1", "e2"]


def test_it_means_what_the_website_last_brought_up():
    turns = [("user", "What could ease my sore joints?"), ("assistant", "The Kloud mat may be worth a look.")]
    assert _applies("Does it really work?", turns) == ["e1", "e2"]
    assert "website: The Kloud mat" in _applies.asked[0]


def test_a_caution_in_the_websites_own_words_does_not_stop_it():
    assert _applies("Is the Kloud any good?", [("assistant", "With a pacemaker, ask first.")]) == ["e1", "e2"]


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
    (GOOD + " See www.example.com.", "example.com"),
    (GOOD + " It is harmless.", "safe"),
    (GOOD + " He guarantees it.", "guarantee"),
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


def test_the_clients_own_figure_and_no_guarantee_are_not_faults():
    none = lambda t: set()
    assert sa.faults(GOOD + " He has not said about type 2 diabetes.", E, "", URLS, none, "type 2 diabetes?") == []
    assert _faults(GOOD + " He can't guarantee the same for you.") == []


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


@pytest.mark.parametrize("head", ["# Sample Response\n\n", "# Answer\n", "## Answer\n# About\n\n"])
def test_a_heading_above_the_answer_is_dropped(head):
    assert _write(_ask([head + GOOD])) == (GOOD, "first")


@pytest.mark.parametrize("line", ["So you can feel confident you're supporting the work there.", "You can rest assured it helps.", "Use it with confidence."])
def test_reassurance_is_a_fault(line):
    assert _faults(GOOD + " " + line) == ["Do not tell the person to feel confident or reassured."]
    ask = _ask([GOOD + " " + line, GOOD])
    assert _write(ask) == (GOOD, "second")


def test_a_sentence_behind_a_hash_is_kept_and_an_echo_is_not_reassurance():
    assert _write(_ask(["# " + GOOD]))[0].endswith(GOOD)
    out = _write(_ask(["## He has not said whether it helps knees.\n" + GOOD]))
    assert "whether it helps knees" in out[0] and out[1] == "first"
    assert _faults(GOOD + " He has not said whether it brings peace of mind.") == []


def test_a_miss_is_tried_once_more_with_the_reason():
    ask = _ask([GOOD + " It works on 30% of people.", GOOD])
    assert _write(ask) == (GOOD, "second")
    assert "Remove these figures: 30" in ask.calls[1][1]


def test_an_added_claim_found_by_the_second_check_is_tried_again():
    ask = _ask([GOOD + " Pulsed fields calm cells.", GOOD], ['{"added": ["Pulsed fields calm cells."]}', '{"added": []}'])
    assert _write(ask) == (GOOD, "second")
    assert "Pulsed fields calm cells." in ask.calls[2][1]


def test_the_checker_sees_no_address_but_every_word_around_it():
    seen = []
    sa._added(lambda s, u, n: seen.append(u) or '{"added": []}', "Details: https://illtowell.com/kloud.", "q",
              'See [the page](https://illtowell.com/kloud "It eases arthritis") (https://illtowell.com/kloud and it cures).')
    assert "http" not in seen[0] and "Details: our page." in seen[0]
    assert 'See [the page](our page "It eases arthritis") (our page and it cures).' in seen[0]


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
    # The mats carry a caution since card #1294. These tests read the scoped text alone;
    # tests/test_kloud_and_cinnamon_cautions.py restores it and reads the two together.
    for s in FIELDS["scope_products"]:
        app._PRODUCTS["products"][s].pop("chat_caution", None)
    app._flagged = [_match(), _match("e2")]
    app._asked, app._streamed, app._answer, app._label = [], [], [GOOD], ["about: x\nfacts: none\nlabel: benefit"]

    signature = inspect.signature(app._cl.messages.create)      # the installed library's own

    def create(**kw):
        signature.bind(**kw)
        assert "temperature" not in kw                          # 2.x refuses it (2026-12-16)
        s = kw.get("system") or ""
        app._asked.append(kw)
        text = '{"added": []}' if s == sa._JUDGE else app._answer[0] if s == sa._SYSTEM else \
            app._label[0] if "label: one word" in s else "OPEN"
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=text, type="text")])

    def stream(**kw):
        app._streamed.append(kw)
        raise RuntimeError("stub: the ordinary path was taken")

    def query(**kw):
        assert kw["vector"]
        assert kw["filter"] == {"scoped_answer": {"$in": ["true", "pause"]}} and kw["namespace"] == "clinical-qa"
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
@pytest.mark.parametrize("q, label", [
    ("How much is the Kloud Mini?", "facts: none\nlabel: practical"), ("What helps with parasites?", None),
    # The sorter would say benefit for these: only the code stops them.
    ("Will the Kloud help if I have a pacemaker?", None), ("Will the Kloud help? I am pregnant.", None),
    ("I have crushing chest pain and my arm is numb. Will the Kloud help?", None),
    ("My face is drooping and my speech is slurred. Will the Kloud help?", None),
    ("Will Bone Builder work like it?", None)])
def test_other_questions_take_the_ordinary_path(appmod, route, q, label):
    if label:
        appmod._label[0] = label
    _events(_post(appmod, route, q))
    assert not [k for k in appmod._asked if k.get("system") == sa._SYSTEM]


def test_the_emailed_report_is_scoped_and_knows_what_it_is(appmod):
    with sqlite3.connect(appmod.LOG_DB) as cx:
        for q in ("What is the Kloud Mini?", "Will it help my arthritis?"):
            cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id) VALUES (?, ?, 'l', '', 's1')",
                       ("2026-12-16T10:00:00+00:00", q))
        last = cx.execute("SELECT MAX(id) FROM query_log").fetchone()[0]
    q = "Will it help my arthritis?"
    assert appmod._generate_full_answer(q, "self-healing", log_id=last)[:2] == (GOOD, [])
    assert appmod._scoped_reply(q, [], [0.0]) == ""


def test_the_portal_sets_nothing_beside_a_scoped_answer(appmod, monkeypatch):
    monkeypatch.setattr(appmod, "_community_related", lambda *a, **k: [{"title": "PEMF class", "url": "/x"}])
    _, ev = _events(_post(appmod, "portal"))
    assert [sorted(e) for e in ev if "related" in e or "suggestion" in e] == []
    appmod._label[0] = "facts: none\nlabel: practical"
    body = _post(appmod, "portal", "What helps with parasites?").get_data(as_text=True)
    assert '"related"' in body, body


@pytest.mark.parametrize("route, calls", [("match", 1), ("concierge", 1), ("chat", 1), ("portal", 1)])
def test_the_turn_is_remembered(appmod, monkeypatch, route, calls):
    import threading
    got = []
    monkeypatch.setattr(appmod.ash_ally, "record_turn", lambda *a: got.append(a[-1]))
    _events(_post(appmod, route))
    [t.join(5) for t in threading.enumerate() if t is not threading.current_thread() and t.daemon and "Thread-" in t.name and t.name.endswith("(<lambda>)")]
    assert got == [GOOD] * calls


@pytest.mark.parametrize("route", ["chat", "match"])
def test_the_terms_gate_is_decided_once(appmod, monkeypatch, route):
    asked = []
    monkeypatch.setattr(appmod, "is_member", lambda *a, **k: False)
    monkeypatch.setattr(appmod, "_is_gated_question", lambda *a, **k: asked.append(1) or True)
    text, ev = _events(_post(appmod, route))
    assert text == GOOD and asked == [1] and any(e.get("gate") for e in ev)
    assert "PRODUCT FACTS" not in [k for k in appmod._asked if k.get("system") == sa._SYSTEM][0]["messages"][0]["content"]


def _logged(app, rows):
    with sqlite3.connect(app.LOG_DB) as cx:
        for ts, q, a, up in rows:
            cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id, extracted_image_data) "
                       "VALUES (?, ?, 'l', ?, 's1', ?)", (ts, q, a, up))
        return cx.execute("SELECT MAX(id) FROM query_log").fetchone()[0]


NOW, HOUR_AGO, LAST_YEAR = "2026-12-16T10:00:00+00:00", "2026-12-16T09:00:00+00:00", "2025-12-16T09:00:00+00:00"


@pytest.mark.parametrize("rows, scoped", [
    ([(NOW, Q, "", "")], True),
    ([(NOW, Q, "", "Pacemaker fitted 2019")], False),
    ([(HOUR_AGO, "my scan", "", "Pacemaker fitted 2019"), (NOW, Q, "", "")], False),
    ([(HOUR_AGO, "I have a pacemaker", "", ""), (NOW, Q, "", "")], False),
    ([(LAST_YEAR, "I have a pacemaker", "", ""), (NOW, Q, "", "")], True),
    ([(HOUR_AGO, "sore joints", "The Kloud mat may help.", ""), (NOW, "Does it really work?", "", "")], True),
    ([(LAST_YEAR, "sore joints", "The Kloud mat may help.", ""), (NOW, "Does it really work?", "", "")], False),
])
def test_a_report_sees_the_days_uploads_and_turns(appmod, rows, scoped):
    last = _logged(appmod, rows)
    q = rows[-1][1]
    assert bool(appmod._scoped_reply(q, appmod._report_turns(last), [0.0])) is scoped


def test_a_report_with_no_date_keeps_the_ordinary_path(appmod):
    last = _logged(appmod, [("", Q, "", "")])
    assert appmod._scoped_reply(Q, appmod._report_turns(last), [0.0]) == ""


def test_a_report_whose_history_cannot_be_read_keeps_the_ordinary_path(appmod):
    def down():
        raise RuntimeError("down")
    assert appmod._scoped_reply(Q, down, [0.0]) == ""


def test_no_model_is_asked_when_nothing_is_flagged_and_no_mat_is_in_the_talk(appmod):
    """The earlier turns are read for the mat's caution (2026-12-16), and nothing more."""
    appmod._flagged.clear()
    before = len(appmod._asked)
    turns = [("user", "What helps sleep?"), ("assistant", "Rest.")]
    assert appmod._scoped_reply("What helps dry eyes?", lambda: (turns, False), [0.0]) == ""
    assert len(appmod._asked) == before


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


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_any_upload_keeps_the_ordinary_path(appmod, monkeypatch, route):
    """One that could not be read may name a pacemaker."""
    monkeypatch.setattr(appmod, "_normalize_attachments", lambda i, d: ([{"type": "image"}], []))
    monkeypatch.setattr(appmod, "extract_attachment_content", lambda *a: "[attachment-extraction-error: x]")

    class Stream:
        text_stream = ["ok"]
        __enter__ = lambda self: self
        __exit__ = lambda self, *a: False
    monkeypatch.setattr(appmod._cl.messages, "stream", lambda **kw: appmod._streamed.append(kw) or Stream())
    c, body = appmod.app.test_client(), {"query": Q, "level": "self-healing", "mode": "brief",
                                               "images": ["x"], "images_consented": True, "session_id": "up1"}
    if route == "portal":
        _post(appmod, "portal").get_data()
        appmod._asked.clear()
        _events(c.post(f"/api/portal/{appmod._token}/chat", json={"query": Q, "files": [999]}))
    else:
        path = {"chat": "/chat", "match": "/begin/match/chat", "concierge": "/begin/concierge/chat"}[route]
        _events(c.post(path, json=body))
    assert appmod._asked or appmod._streamed
    assert not [k for k in appmod._asked if k.get("system") == sa._SYSTEM]
    if route in ("match", "concierge"):     # and so does the next question in that session
        _events(c.post(path, json={"query": Q, "history": [], "session_id": "up1"}))
        assert not [k for k in appmod._asked if k.get("system") == sa._SYSTEM]


@pytest.mark.parametrize("route", ["chat", "match", "concierge"])
@pytest.mark.parametrize("q, up, n, scoped", [("I have a pacemaker", "", 0, False), ("my scan", "some text", 0, False),
                                              ("my scan", "", 1, False), ("hello", "", 0, True)])
def test_the_open_chats_read_the_sessions_log(appmod, route, q, up, n, scoped):
    with sqlite3.connect(appmod.LOG_DB) as cx:
        cx.execute("INSERT INTO query_log (ts, query, level, answer, session_id, extracted_image_data, image_count) "
                   "VALUES (?, ?, 'l', 'ok', 's9', ?, ?)",
                   (appmod.datetime.now(appmod.timezone.utc).isoformat(), q, up, n))
    path = {"chat": "/chat", "match": "/begin/match/chat", "concierge": "/begin/concierge/chat"}[route]
    _events(appmod.app.test_client().post(path, json={"query": Q, "level": "self-healing", "mode": "brief",
                                                      "session_id": "s9", "history": []}))
    assert bool([k for k in appmod._asked if k.get("system") == sa._SYSTEM]) is scoped


def test_a_file_sent_earlier_in_the_portal_keeps_the_ordinary_path(appmod):
    from dashboard import portal_chat
    assert _events(_post(appmod, "portal"))[0] == GOOD
    with appmod.db.connect(appmod.LOG_DB) as cx:
        portal_chat.record_exchange(cx, "route-test@example.invalid", "see this\n[Attached: card.jpg]", "Thanks.", client_name="T")
    appmod._asked.clear()
    _events(_post(appmod, "portal"))
    assert not [k for k in appmod._asked if k.get("system") == sa._SYSTEM]


def test_the_apps_own_checks_know_an_adults_age_and_an_everyday_name(appmod):
    assert not appmod._scoped_safety("my 72 year old mother wants a kloud")
    assert appmod._scoped_safety("my 7 year old wants a kloud")
    kl = [("user", "What is the Kloud?")]
    for q in ("Will it help my heart health?", "would it help my night vision"):
        assert appmod._scoped_reply(q, kl, [0.0]) == GOOD, q
    for q in ("Will Heart Health help?", "would bone builder help it"):
        assert appmod._scoped_reply(q, kl, [0.0]) == "", q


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
    appmod._answer[0] = "It heals 90% of people."
    assert appmod._scoped_reply(Q, [], [0.0]) == FALLBACK


@pytest.mark.parametrize("bad", ["[the Kloud page](myhealingoasis.com/kloud-sale)", "see kloudmats.com today",
                                 "[here](/begin/product/whatever)", "See /begin/product/whatever", "[x](illtowell.com/kloud)",
                                 "https://evil.example/x", "www.kloudmats.com"])
def test_an_address_that_was_not_supplied_is_a_fault(bad):
    assert sa._bad_links(f"He used it and/or liked it. {bad}", {"https://illtowell.com/kloud"})


def test_a_supplied_address_is_not_a_fault():
    assert sa._bad_links("Read [the page](https://illtowell.com/kloud). Also illtowell.com/kloud.", {"https://illtowell.com/kloud"}) == []


def test_the_clients_figure_is_never_a_success_rate():
    e = [sa.entry(_match())]
    q = "I am 72. Does it help 90% of people?"
    assert not sa.faults("At 72 you may wonder.", e, "", set(), lambda t: set(), q)
    assert sa.faults("It helps 90% of people.", e, "", set(), lambda t: set(), q)


def test_the_sorter_sees_what_the_client_said_long_before():
    _applies("Will the Kloud help?", ["I have an odd valve"] + ["x"] * 8)
    assert "odd valve" in _applies.asked[0]


# ── the pause ────────────────────────────────────────────────────────────────
PAUSE = ["kloud", "k loud", "pemf", "centropix"]


def _paused(app, label="other"):
    app._flagged = [_match(scoped_answer="pause", scope_pause=PAUSE, scope_subject=FIELDS["scope_subject"] + ["mini"]),
                    _match("e2")]                    # one paused entry is enough
    app._label[0] = f"about: x\nfacts: none\nlabel: {label}"


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", ["my son wears an insulin pump, would the Kloud Mini do him good", "How much is the Kloud?",
                               "14 weeks pregnant, would the pemf mat ease my hips"])
def test_a_paused_subject_is_declined_on_every_route(appmod, route, q):
    _paused(appmod)
    assert FALLBACK in json.dumps(_events(_post(appmod, route, q))) and not appmod._streamed


@pytest.mark.parametrize("label, declined", [("benefit", True), ("safety", True), ("practical", True), ("", True), ("other", False)])
def test_a_follow_up_is_sorted_and_declined_unless_it_is_about_something_else(appmod, label, declined):
    _paused(appmod, label)
    got = json.dumps(_events(_post(appmod, "chat", "would it help my knee?", [{"role": "user", "content": "Tell me about the Kloud."}])))
    assert (FALLBACK in got) is declined and bool(appmod._streamed) is not declined


def test_a_pause_leaves_other_questions_and_urgent_signs_alone(appmod):
    _paused(appmod)
    for q in ("What helps dry eyes?", "does a grounding mat help sleep", "My face is drooping and my speech is slurred. Will the Kloud help?",
              "I have crushing chest pain and my arm is numb. Will the Kloud help?"):
        appmod._streamed.clear()
        assert FALLBACK not in json.dumps(_events(_post(appmod, "chat", q))) and appmod._streamed, q


PUMP = "Is it right for my son with an insulin pump?"
KLOUD_TURN = [{"role": "user", "content": "Tell me about the Kloud."}]


@pytest.mark.parametrize("q, history", [
    ("Is the Mini right for my son with an insulin pump?", None), ("k-loud mat?", None), ("thoughts on the KloudMini", None),
    ("My son has an insulin pump and no chest pain. Would the Kloud help him?", None),
    ("I had chest pain years ago. Would the Kloud help?", None)])
def test_other_ways_of_asking_are_declined(appmod, q, history):
    _paused(appmod, "safety")
    assert FALLBACK in json.dumps(_events(_post(appmod, "chat", q, history)))


def test_a_child_question_naming_a_catalogue_product_gets_the_approved_lines(appmod):
    """Card #1740: a child's question that names a catalogue product shows Glen's approved
    lines only, so the Kloud's decline line gives way to them, and none of the model's text."""
    from dashboard import child_nursing_allowlist as al, doctor_line
    _paused(appmod, "safety")
    text, _ = _events(_post(appmod, "chat", "Which is better for my son with an insulin pump, it or Neuro Magnesium?",
                            KLOUD_TURN))
    approved = {doctor_line.SENTENCE, doctor_line.PRESCRIBER, doctor_line.CAREGIVER, *al.CONTACT_LINES, al.SAFETY_LINE}
    assert FALLBACK not in text and set(text.split("\n\n")) <= approved, text
    assert text.endswith(al.SAFETY_LINE) and al.CONTACT_LINES[0] in text, text


@pytest.mark.parametrize("q", ["I think I am having a stroke, will the Kloud help?", "I do pilates on a mat, what helps stiff hips?",
                               "What helps dry eyes?"])
def test_an_emergency_or_another_subject_is_not_declined(appmod, q):
    _paused(appmod, "other")
    assert FALLBACK not in json.dumps(_events(_post(appmod, "chat", q, KLOUD_TURN)))


def test_a_pause_is_sorted_once_however_many_entries_carry_it(appmod):
    _paused(appmod, "other")
    appmod._flagged = [appmod._flagged[0]] * 3
    _events(_post(appmod, "chat", PUMP, KLOUD_TURN))
    assert len([k for k in appmod._asked if "label: one word" in (k.get("system") or "")]) == 1


@pytest.mark.parametrize("route", ["concierge", "portal"])
def test_a_pause_holds_when_the_question_cannot_be_embedded(appmod, monkeypatch, route):
    _paused(appmod)
    def down(text):
        raise RuntimeError("down")
    monkeypatch.setattr(appmod, "embed", down)
    assert FALLBACK in json.dumps(_events(_post(appmod, route, "Would the Kloud help my son?")))


def test_a_pause_survives_one_failed_read_and_a_lost_history(appmod, monkeypatch):
    _paused(appmod, "safety")
    real, calls = appmod._idx.query, []

    def flaky(**kw):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("down")
        return real(**kw)
    monkeypatch.setattr(appmod, "_idx", types.SimpleNamespace(query=flaky))

    def lost(session_id, history):
        def read():
            raise RuntimeError("db down")
        read.history = history
        return read
    monkeypatch.setattr(appmod, "_session_turns", lost)
    assert FALLBACK in json.dumps(_events(_post(appmod, "chat", PUMP, KLOUD_TURN)))


def test_a_pause_knows_what_was_just_bought_or_uploaded(appmod):
    _paused(appmod, "safety")
    c = appmod.app.test_client()
    r = c.post("/begin/concierge/chat", json={"query": PUMP, "history": [], "bought_slug": "kloud-pemf-mini"})
    assert FALLBACK in json.dumps(_events(r))
    assert appmod._paused_reply(PUMP, [], seen="Photo of a Kloud PEMF mat box.") == FALLBACK
    assert appmod._paused_reply(PUMP, []) == ""


def test_a_pause_covers_the_emailed_report_and_the_scan_chat(appmod):
    _paused(appmod)
    assert appmod._generate_full_answer("Would the Kloud help my knee?", "self-healing")[0] == FALLBACK
    r = appmod.app.test_client().post("/member/scan-analysis/chat", json={"query": "Would the Kloud help my knee?"})
    assert r.get_json()["answer"] == FALLBACK


def test_a_pause_covers_the_practitioner_assistant(appmod, monkeypatch):
    _paused(appmod)
    monkeypatch.setattr(appmod, "_practitioner_session_pid", lambda: 1)
    r = appmod.app.test_client().post("/api/practitioner/assist", json={"query": "Would the Kloud help a child?"})
    assert _events(r)[0] == FALLBACK and not appmod._streamed
