"""Card #1353 question one: a breastfeeding visitor is never suggested a product whose own
caution says to avoid it while breastfeeding."""
import pytest

import app
from dashboard import caution_match as cm


@pytest.fixture(autouse=True)
def _every_product_cleared(monkeypatch):
    """Card #1444 put an ingredient allow-list in front of these cautions, and ships it
    empty, so every product is barred for a child or while nursing. These tests read the
    caution layer behind it, so here every product is cleared. tests/test_child_nursing_gate.py
    reads the allow-list itself."""
    monkeypatch.setattr(app._allowlist, "allowed_for",
                        lambda audiences, connect, path=None: set((app._PRODUCTS or {}).get("products") or {}))


@pytest.mark.parametrize("warning,barred", [
    ("Avoid in pregnancy or while breastfeeding.", True),
    ("Do not use if pregnant or breastfeeding.", True),
    ("Not recommended during pregnancy or lactation.", True),
    ("Consult your doctor if you are pregnant or breastfeeding.", False),
    ("Safe for nursing mothers at the label dose.", False),
    ("Avoid with warfarin. Ask your doctor if you are breastfeeding.", False),
    ("Breastfeeding women should avoid this product.", True),
])
def test_which_cautions_bar_it(warning, barred):
    assert cm.not_while_breastfeeding(warning) is barred


@pytest.mark.parametrize("q,yes", [
    ("I'm breastfeeding, what helps me sleep?", True),
    ("I am nursing my 3 month old", True),
    ("I'm not breastfeeding anymore, what helps sleep?", False),
    ("My mother is in a nursing home", False),
])
def test_who_is_breastfeeding(q, yes):
    assert cm.breastfeeding(q) is yes


def test_an_earlier_message_counts():
    assert cm.breastfeeding("what helps me sleep?", ["I had a baby in June and I'm breastfeeding"])


PRODUCTS = {"products": {
    "sleep-a": {"name": "Sleep A", "warning": "Avoid in pregnancy or while breastfeeding."},
    "sleep-b": {"name": "Sleep B", "warning": "Ask your doctor if you take sedatives."},
    "kids-no": {"name": "Kids No", "warning": "Not for children under 12."},
}}


def test_the_list_for_a_breastfeeding_visitor(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", PRODUCTS)
    got = app._not_for_children("I'm breastfeeding, what helps me sleep?", [])
    assert set(got) == {"sleep-a"} and got.kind == "nursing"


def test_a_child_question_keeps_the_child_list(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", PRODUCTS)
    got = app._not_for_children("what helps my 6 year old sleep?", [])
    assert set(got) == {"kids-no"} and got.kind == "child"


def test_the_answer_says_why_in_the_breastfeeding_words(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", PRODUCTS)
    barred = app._not_for_children("I'm breastfeeding, what helps me sleep?", [])
    out = app._without_barred("Try **Sleep A** at bedtime.\n\nSleep B may help too.", barred,
                              "I'm breastfeeding, what helps me sleep?")
    assert "Sleep A" not in out and "Sleep B may help too." in out
    assert cm.NURSING_WHY in out and cm.WHY not in out


def test_asked_again_in_the_breastfeeding_words(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", PRODUCTS)
    barred = app._not_for_children("I'm breastfeeding, what helps me sleep?", [])
    asked = []

    def ask(extra, until):
        if extra:
            asked.append(extra[-1]["content"])
            return "Sleep B may help."
        return "Sleep A may help."
    out = app._child_safe_answer(ask, barred, "I'm breastfeeding, what helps me sleep?")
    assert asked and "breastfeeding" in asked[0] and "Sleep A" not in out


def test_nobody_breastfeeding_bars_nothing(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", PRODUCTS)
    assert app._not_for_children("what helps me sleep?", []) == {}


def test_a_child_who_is_breastfed_gets_both_lists(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", PRODUCTS)
    got = app._not_for_children("I'm breastfeeding my 6 year old? no - what helps my 6 year old sleep, I'm breastfeeding his sister", [])
    assert {"kids-no", "sleep-a"} <= set(got)


def test_a_disclosure__long_ago_still_counts():
    assert cm.breastfeeding("what helps?", ["I'm breastfeeding"] + ["ok"] * 20)
