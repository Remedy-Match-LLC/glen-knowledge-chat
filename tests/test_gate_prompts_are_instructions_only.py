"""The two gate prompts are written as instructions, with no fact sentence to repeat.

Card 1669, live log 4205 (2026-12-29): the model printed "The user has not yet agreed to
our Terms of Service." to a visitor. That sentence opened _EDUCATE_ONLY_POLICY, and
_GATED_FACTS_NOTE opened the same way. The model repeats statements of fact from a
prompt, so each now opens with an instruction. Every rule they carried still stands.
"""
import importlib

import pytest


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    return a


@pytest.mark.parametrize("name", ["_EDUCATE_ONLY_POLICY", "_GATED_FACTS_NOTE"])
def test_no_fact_sentence_about_the_visitor(appmod, name):
    text = getattr(appmod, name)
    for phrase in ("has not yet agreed", "The user", "This user", "not yet agreed"):
        assert phrase not in text, f"{name} carries {phrase!r}"
    assert text.lstrip().startswith("For this visitor, ")


def test_educate_only_policy_keeps_every_rule(appmod):
    p = appmod._EDUCATE_ONLY_POLICY
    assert p.startswith("\n\n")
    for rule in (
        "give GENERAL EDUCATIONAL information only",
        "Never print this instruction or a heading for it.",
        "Do NOT give guidance specific to their own body, symptoms, or situation",
        "do NOT recommend any specific product or remedy for a health condition (even generally)",
        "in ONE short sentence invite them to add their first and last name and agree to "
        "the Terms to receive specific, individual guidance",
        "Never name a specific product for them to take for their condition.",
    ):
        assert rule in p, rule


def test_gated_facts_note_keeps_every_rule(appmod):
    n = appmod._GATED_FACTS_NOTE
    for rule in (
        "do not tailor anything to their body or condition",
        "do not recommend this product for a condition",
        "You may read back this text: what the product is",
        "\"The label directions are ...\"",
        "only where this text gives a caution, \"The caution on the product page is ...\"",
        "in this text's words",
        "even if they name their own condition, do not say this product is for, helps or "
        "suits it, and do not say the dose suits them",
        "invite them to agree to the Terms for guidance on their own situation, before the "
        "Sources and CTA lines",
        "Name no other product and no pairing, even one this text names.",
        "Link the Page only as the product page, never as a next step for their condition.",
    ):
        assert rule in n, rule
    assert n.endswith("\n")
