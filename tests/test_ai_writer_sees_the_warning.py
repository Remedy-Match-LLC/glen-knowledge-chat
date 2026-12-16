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


def test_a_bundle_gets_the_cautions_of_the_parts_it_lists():
    cat = sc._catalog()
    _, user = sc.build_section_prompt("description", cat["sleep-bundle"])
    for part in cat["sleep-bundle"]["caution_components"]:
        assert cat[part]["warning"].strip() in user
    assert "who it is for." not in user.split("Task:")[1]


def test_the_learn_more_writer_is_not_told_its_page_shows_the_warning():
    assert "already shows the warning" in sc.warning_block({"warning": W})
    block = sc.warning_block({"warning": W}, shown_here=False)
    assert "already shows" not in block and "keep it in its own words" in block


def test_the_card_is_not_asked_who_a_warned_product_helps(monkeypatch):
    sent = []

    def create(**kw):
        sent.append(kw["system"])
        return types.SimpleNamespace(content=[types.SimpleNamespace(text="{}")])
    monkeypatch.setattr(pc, "_clients", lambda: (None, types.SimpleNamespace(
        messages=types.SimpleNamespace(create=create)), None))
    pc._generate_card({**P, "warning": W}, {"text": "copy"})
    pc._generate_card(P, {"text": "copy"})
    assert "who it helps" not in sent[0] and sent[1] == pc._CARD_SYSTEM and "who it helps" in sent[1]


def test_hiding_the_note_does_not_open_a_box_with_only_the_old_store_page(monkeypatch):
    note = "Copy.\n\n## Sources\n\nNo research sources were provided for this product."
    page = {"label": "Product page", "url": "https://old.test/p"}
    row = {"content": {"markdown": note}, "sources": [page], "generated_at": "2026-12-01"}
    monkeypatch.setattr(pc, "_cache_get", lambda *a: row)
    got = pc.get_or_generate(P, "learn_more")
    assert got["content"] == {"markdown": "Copy."} and got["sources"] == []
    row["content"] = {"markdown": "Copy."}
    assert pc.get_or_generate(P, "learn_more")["sources"] == [page]


@pytest.mark.parametrize("end", [
    "\n\n## Sources\n\nNo research sources were provided for this product.",
    "\n\n---\n\n## Sources\n\n*No research sources were retrieved for this product.*\n",
    "\n\n## Sources:\n\nNo studies were provided.", "\n\n**Sources**\n\nNo sources were provided.",
    "\n\n## Sources\n\n*(No research sources retrieved for this product.)*",
    "\n\n## Sources\n\nNo research sources have been provided for this product.",
    "\n\n## Sources\n\nNo clinical research sources were provided for this formula."])
def test_the_writers_note_about_missing_sources_is_not_shown(end):
    assert pc._hide_replies({"markdown": "Copy." + end}) == {"markdown": "Copy."}


@pytest.mark.parametrize("text", [
    "Copy.\n\n## Sources\n\n- [A study](https://pubmed.ncbi.nlm.nih.gov/1/)",
    "Copy.\n\n## Sources\n\nNo research sources were provided for zinc.\n\n- [A study](https://x.test/1)",
    "Copy.\n\n## Sources\n\nNo research sources were provided for zinc. For magnesium: [A study](https://x.test/1).",
    "Copy.\n\n## Sources\n\nNo research sources were provided for zinc. Smith et al., J Nutr 2019 studied magnesium.",
    "Copy.\n\n## Sources\n\nNo research sources were provided for zinc; magnesium: Zhang et al (2016), Hypertension 68.",
    "No research sources were provided to the panel, the paper says."])
def test_real_sources_and_ordinary_text_stay(text):
    assert pc._hide_replies({"markdown": text}) == {"markdown": text}
