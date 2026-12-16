"""Every AI product text is written with the product's own warning in view (2026-12-16).
Before this the writers never saw it, and sold warned formulas as "for anyone"."""
import types

import pytest

from dashboard import product_content as pc
from dashboard import sales_copy as sc

W = "Do not use if you are pregnant. Not for anyone under 18."
P = {"name": "Sample", "slug": "sample", "description": "A formula.", "ingredients": ["Iodine 150 mcg"]}


@pytest.mark.parametrize("section", sc.NARRATIVE_SECTIONS)
@pytest.mark.parametrize("extra", [{}, {"url": "https://x.test/infoceuticals/1"}])
def test_a_page_section_gets_the_warning_and_the_rule(section, extra):
    _, user = sc.build_section_prompt(section, {**P, **extra, "warning": W})
    assert W in user and "Never call it safe or gentle" in user
    assert user.index(W) < user.index("Task:")
    assert "who it is for." not in user.split("Task:")[1]


@pytest.mark.parametrize("section", sc.NARRATIVE_SECTIONS)
@pytest.mark.parametrize("none", [{}, {"warning": ""}, {"warning": "  "}, {"warning": None}])
def test_a_product_without_a_warning_is_asked_exactly_as_before(section, none):
    system, user = sc.build_section_prompt(section, {**P, **none})
    assert "WARNING" not in user
    assert user.endswith(f"Task: {sc.SECTION_BRIEFS[section]}\n\nReturn only the copy itself, "
                         "with no headings, labels, or preamble.")


@pytest.mark.parametrize("write, reply", [
    (lambda p: pc._generate_card(p, {"text": "copy"}), '{"description": "d", "ingredients": [], "benefits": []}'),
    (lambda p: pc._generate_how_it_works(p, {"text": "copy"}), "text"),
    (lambda p: pc._generate_learn_more(p, {"text": "copy"}, []), "text")])
def test_the_card_how_it_works_and_learn_more_get_it_too(monkeypatch, write, reply):
    sent = []

    def create(**kw):
        sent.append(kw["messages"][0]["content"])
        return types.SimpleNamespace(content=[types.SimpleNamespace(text=reply)])
    client = types.SimpleNamespace(messages=types.SimpleNamespace(create=create))
    monkeypatch.setattr(pc, "_clients", lambda: (None, client, None))
    write({**P, "warning": W})
    write(P)
    assert W in sent[0] and "Never call it safe or gentle" in sent[0]
    assert "WARNING" not in sent[1]


@pytest.mark.parametrize("end", [
    "\n\n## Sources\n\nNo research sources were provided for this product.",
    "\n\n---\n\n## Sources\n\n*No research sources were retrieved for this product.*\n",
    "\n\n## Sources\n\nNo research sources have been provided for this product.",
    "\n\n## Sources\n\nNo clinical research sources were provided for this formula."])
def test_the_writers_note_about_missing_sources_is_not_shown(end):
    assert pc._hide_replies({"markdown": "Copy." + end}) == {"markdown": "Copy."}


@pytest.mark.parametrize("text", [
    "Copy.\n\n## Sources\n\n- [A study](https://pubmed.ncbi.nlm.nih.gov/1/)",
    "Copy.\n\n## Sources\n\nNo research sources were provided for zinc.\n\n- [A study](https://x.test/1)",
    "Copy.\n\n## Sources\n\nNo research sources were provided for zinc. For magnesium: [A study](https://x.test/1).",
    "No research sources were provided to the panel, the paper says."])
def test_real_sources_and_ordinary_text_stay(text):
    assert pc._hide_replies({"markdown": text}) == {"markdown": text}
