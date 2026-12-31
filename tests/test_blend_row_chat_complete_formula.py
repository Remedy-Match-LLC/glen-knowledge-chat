"""An approved blend row keeps the panel the whole formula in chat, and names what it holds.

Perfect Skin's panel is pinned, so the chat gets its "current label ingredients" rule. The
Bioavailability Blend row added on cards 1781, 1782 and 1795 matched the blend pattern, and
the chat switched to "a blend holds ingredients it does not name, so never say Perfect Skin
lacks one". That stopped it refusing old-formula claims such as green tea. For a row in
approved_rows, the whole-formula rule stays, and one internal line names the blend's
contents, names only (cards 1824 and 1828). The list lives in one place,
data/approved-row-constituents.json. No live model: these read the instruction the bot gets.
"""
import importlib
import json
import re

import pytest

import app

SLUG, NAME = "perfect-skin", "Perfect Skin"
WHOLE = ("These are the current label ingredients and amounts for Perfect Skin. They override "
         "every retrieved snippet. When a snippet says Perfect Skin contains an active "
         "ingredient that is not on this list or in the description above")
BLEND_RULE = "A blend or group on this list holds ingredients it does not name"
CONTENTS = ("The Bioavailability Blend row in Perfect Skin holds: sunflower phosphatide extract, "
            "EGb 761 (Ginkgo biloba), niacin (vitamin B3), moringa leaf extract, Licorice "
            "Omnipotent, vinpocetine, black pepper extract (piperine), ginger extract, humic "
            "acid, fulvic acid, ORMUS monoatomic rose gold. Each of these is in Perfect Skin, and "
            "counts as on this list for the rule above.")
OTHERS = ["Vital Energy Be", "Nous Energy", "Macular Wellness Safranal", "Spike Shield",
          "Rise & Shine", "Spleen Support", "Macular Wellness Crocin"]


def _block(name=NAME):
    return app._named_product_facts(f"What is in {name}?") or ""


def test_perfect_skin_keeps_the_whole_formula_rule_and_names_the_contents():
    b = _block()
    assert WHOLE in b
    assert BLEND_RULE not in b
    assert b.count(CONTENTS) == 1


def test_the_contents_line_has_no_amounts_or_percentages():
    line = next(l for l in _block().splitlines() if l.startswith("The Bioavailability Blend row"))
    assert line == CONTENTS
    # "EGb 761" and "vitamin B3" are names, not amounts.
    assert not re.search(r"\d|%|\bmg\b|mcg", line.replace("EGb 761", "EGb").replace("vitamin B3", "vitamin B")), line
    assert not re.search(r"phosphatide.{0,60}\b(30|50)\b|\b(30|50)\b.{0,60}phosphatide",
                         _block(), re.I | re.S)


@pytest.mark.parametrize("gone", ["green tea", "egcg", "biotin", "pterostilbene"])
def test_removed_ingredients_appear_nowhere(gone):
    assert gone not in _block().lower()


@pytest.mark.parametrize("name", OTHERS)
def test_the_other_seven_are_unchanged_by_this(name, monkeypatch):
    """Their block is the same with the contents list emptied: this change does not reach
    them. None has a pinned panel, so none gets either panel rule."""
    with_list = _block(name)
    from dashboard import approved_rows as ar
    monkeypatch.setattr(ar, "constituents", lambda n: [])
    assert _block(name) == with_list
    assert "row in" not in with_list and "holds:" not in with_list


def test_without_its_approved_entry_the_blend_rule_returns(monkeypatch):
    """Any other blend row keeps the existing rule: take Perfect Skin's approval away and
    the same row gets it."""
    p = dict(app._PRODUCTS["products"][SLUG])
    p.pop("approved_rows")
    monkeypatch.setitem(app._PRODUCTS["products"], SLUG, p)
    b = _block()
    assert BLEND_RULE in b and WHOLE not in b and "holds:" not in b


def test_at_another_dose_the_row_is_a_blend_again(monkeypatch):
    """The contents are for the approved 34.5 mg row. A rebuild that brings the row back at
    another amount gets the blend rule and no contents line."""
    p = dict(app._PRODUCTS["products"][SLUG])
    p["ingredients"] = [dict(i, dose="17 mg") if i["name"] == "Bioavailability Blend" else i
                        for i in p["ingredients"]]
    monkeypatch.setitem(app._PRODUCTS["products"], SLUG, p)
    b = _block()
    assert BLEND_RULE in b and WHOLE not in b and "holds:" not in b


def test_only_perfect_skin_gets_a_contents_line_across_the_catalogue():
    got = []
    for slug, p in app._PRODUCTS["products"].items():
        name = (p.get("name") or "").strip()
        if name and " row in " in (app._named_product_facts(f"What is in {name}?") or ""):
            got.append(slug)
    assert got == [SLUG]


def test_the_list_changes_in_one_edit(tmp_path, monkeypatch):
    from dashboard import approved_rows as ar
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"Bioavailability Blend": ["alpha", "beta"]}))
    monkeypatch.setattr(ar, "_CONSTITUENTS", str(f))
    assert ("holds: alpha, beta. Each of these is in Perfect Skin, and counts as on this list "
            "for the rule above.") in _block()


# The chat route, with the model stubbed (as tests/test_cds_standing_rule_routes.py does)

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
    importlib.reload(app)
    app.app.config["TESTING"] = True
    captured = []

    def _stream(**kw):
        captured.append(kw)
        raise _Stop("stub: request captured")

    monkeypatch.setattr(app._cl.messages, "create", lambda **kw: _Resp())
    monkeypatch.setattr(app._cl.messages, "stream", _stream)
    monkeypatch.setattr(app, "embed", lambda text: [0.0] * 1536)
    # An old-formula snippet that claims green tea.
    snippet = [_Match("Perfect Skin contains green tea EGCG, biotin and pterostilbene.")]
    monkeypatch.setattr(app, "query_all_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "_match_query_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "build_product_directive",
                        lambda snippets_text="", query_text="": "PRODUCT LINK TABLE (stub)")
    monkeypatch.setattr(app, "_community_related", lambda *a, **k: [])
    app._captured = captured
    yield app
    importlib.reload(app)


def _context(appmod, q):
    """Everything the stubbed model would receive: system prompt and messages."""
    r = appmod.app.test_client().post("/chat", json={
        "query": q, "level": "self-healing", "mode": "brief",
        "history": [{"role": "user", "content": "hello"}]})
    assert r.status_code == 200
    assert len(appmod._captured) == 1
    kw = appmod._captured[0]
    return json.dumps({"system": kw.get("system"), "messages": kw.get("messages")},
                      ensure_ascii=False).replace("\\n", "\n")


def test_asked_about_green_tea_the_context_refuses_the_old_snippet(appmod):
    s = _context(appmod, "Does Perfect Skin contain green tea?")
    assert WHOLE in s
    assert BLEND_RULE not in s
    facts = s[s.index("### Perfect Skin"):]
    facts = facts[:facts.index(WHOLE) + len(WHOLE) + 400]
    assert "green tea" not in facts.lower()


def test_asked_about_ginkgo_the_context_says_it_is_in(appmod):
    # Phrased so the product matcher names Perfect Skin. "Does Perfect Skin contain
    # ginkgo?" names no product at all on origin/main either (an everyday-words name
    # needs a cue), so it gets no Perfect Skin facts: reported, not changed here.
    s = _context(appmod, "Is there ginkgo in Perfect Skin?")
    assert CONTENTS in s and WHOLE in s
