"""Glen, 2026-12-17: "we can never use a case study or story as if it's the person's own
story." Parts 1 and 2: every stored passage that can describe a person is labelled as
someone else's, and the base rule says whose history may be called the visitor's."""
from types import SimpleNamespace

import pytest

import app


def _m(i, ns, text="A woman of 52 lost sight in one eye after toxoplasmosis.", **md):
    return SimpleNamespace(id=i, score=0.9, metadata={"text": text, "_source_ns": ns, **md})


@pytest.mark.parametrize("ns", ["clinical-qa", "case-studies", "consultations", "training-transcripts",
                                "youtube-transcripts", "websites", "glen-authored-works", "", "clinical-references"])
def test_a_passage_that_can_describe_a_person_is_labelled(ns):
    ctx, _ = app.build_context([_m("a", ns)])
    assert "[WHOSE STORY:" in ctx and "not the visitor" in ctx


@pytest.mark.parametrize("ns", ["ingredients", "e4l-protocols", "specific-formulations"])
def test_a_product_or_protocol_passage_is_not(ns):
    ctx, _ = app.build_context([_m("a", ns, text="Lutein 20 mg supports the macula.")])
    assert "[WHOSE STORY:" not in ctx


def test_the_label_covers_a_passage_in_the_first_person():
    ctx, _ = app.build_context([_m("a", "youtube-transcripts", text="I stopped my thyroid medicine when insurance ended.")])
    assert 'even when it says "I" or "my"' in ctx


def test_the_context_opens_with_the_standing_line():
    ctx, _ = app.build_context([_m("a", "clinical-qa", type="clinical-qa")])
    assert ctx.startswith("[THE PASSAGES BELOW ARE REFERENCE MATERIAL. No person they describe is the visitor.")
    assert app.build_context([])[0] == ""


@pytest.mark.parametrize("level", list(app._LEVEL_INSTRUCTIONS) + ["anything"])
def test_every_level_carries_the_rule(level):
    p = app.get_system_prompt(level)
    assert "WHOSE HISTORY IT IS" in p and "never from your own earlier replies" in p
    assert "relative's, never the visitor's" in p


def test_the_labels_count_against_the_size_cap(monkeypatch):
    monkeypatch.setattr(app, "MAX_CONTEXT_CHARS", 2000)
    ctx, sources = app.build_context([_m(str(i), "youtube-transcripts", text=f"Passage {i}. " + "x" * 80) for i in range(60)])
    assert len(ctx) <= 2000 and sum(len(x["chunks"]) for x in sources) == ctx.count("[SOURCE:")


def test_a_pasted_report_is_not_the_visitors_unless_they_say_so():
    p = app.get_system_prompt("self-healing")
    assert "unless they say a file belongs to someone else" in p
    for label in ("MEMBER CONTEXT", "THIS CLIENT'S DATA", "UPLOADED FILES"):
        assert label in p


def test_approved_wording_and_named_practitioners_are_quoted_as_they_are():
    p = app.get_system_prompt("self-healing")
    assert "wording marked APPROVED is quoted as it is" in p and "Never call this a rule" in p


@pytest.mark.parametrize("ns", sorted(app._NO_PERSON_STORES))
def test_the_exempt_stores_are_exactly_these(ns):
    assert app._NO_PERSON_STORES == {"ingredients", "e4l-protocols", "specific-formulations"}


def test_every_chat_that_carries_the_standing_rule_carries_this_one():
    import pathlib
    import re
    src = pathlib.Path(app.__file__).read_text()
    uses = [m.end() for m in re.finditer(r"\+=? _STANDING_USE_RULE", src)]
    assert len(uses) >= 6
    for at in uses:
        assert src[at:at + 25] == " + _NOT_YOUR_STORY_RULE" + src[at + 23:at + 25], src[at - 80:at + 40]


def test_the_members_own_files_come_before_the_passages():
    import pathlib
    src = pathlib.Path(app.__file__).read_text()
    assert 'context_str = _files_sec + ("\\n\\n" + context_str if context_str else "")' in src
