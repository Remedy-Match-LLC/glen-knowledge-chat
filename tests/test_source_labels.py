"""The chat never shows where a note is kept, or a client's name, as its source (2026-12-16)."""
import json
import types

import pytest

from dashboard import product_content as pc
from dashboard.source_labels import public_field, public_label


@pytest.mark.parametrize("meta, label", [
    ({"_source_ns": "clinical-qa", "source": "Dr. Glen's sent email reply, approved on its Bridge card (drafts 47 & 32)"}, "Dr. Glen's clinical position"),
    ({"_source_ns": "clinical-qa", "name": "reply Q&A draft 52"}, "Dr. Glen's clinical position"),
    ({"_source_ns": "ingredients", "source": "apple-notes"}, "Ingredient reference"),
    ({"_source_ns": "consultations", "name": "Jane Example", "source": "obsidian/05 Clients"}, "Dr. Glen's clinical notes"),
    ({"_source_ns": "case-studies", "name": "Jane Example"}, "Case studies"),
    ({"_source_ns": "business", "name": "Jane Example"}, "Dr. Glen's notes"),
    ({"_source_ns": "added-later", "name": "Jane Example"}, "Dr. Glen's notes"),
    ({"_source_ns": "", "source": "x"}, "Dr. Glen's notes"), ({}, "Dr. Glen's notes"), (None, "Dr. Glen's notes"),
    ({"_source_ns": "mentors", "name": "Johanna Budwig"}, "Johanna Budwig"),
    ({"_source_ns": "glen-authored-works", "book": "Healing Glaucoma"}, "Healing Glaucoma"),
    ({"_source_ns": "glen-authored-works", "book": "dry-eye"}, "Dry eye"),
    ({"_source_ns": "clinical-references", "book": "None", "author": "X"}, "Research reference"),
    ({"_source_ns": "clinical-references", "book": "Vitamin D/K2"}, "Vitamin D/K2"),
    ({"_source_ns": "glen-authored-works", "book": "notes.xlsx"}, "Dr. Glen's writing"),
    ({"_source_ns": "training", "book": "10 Steps to Better Sleep"}, "10 Steps to Better Sleep"),
    ({"_source_ns": "training", "book": "Notes.PDF"}, "Training material"),
    ({"_source_ns": "training", "book": "OBSIDIAN export"}, "Training material"),
    ({"_source_ns": "glen-authored-works", "book": "The Drive to Heal"}, "The Drive to Heal"),
    ({"_source_ns": "e4l-protocols", "name": "CNS-Heart-Matrix"}, "CNS-Heart-Matrix"),
    ({"_source_ns": "mentors", "name": "Electric Universe / Plasma Cosmology"}, "Electric Universe / Plasma Cosmology"),
    ({"_source_ns": "training", "book": "00 System/plans/x.md"}, "Training material"),
    ({"_source_ns": "e4l-protocols", "name": "Neurosensory - Large Intestine"}, "Neurosensory - Large Intestine"),
])
def test_the_label_is_a_title_or_plain_words(meta, label):
    assert public_label(meta) == label


def test_only_a_subject_or_a_protocol_is_kept_as_the_field():
    for raw in ("zoom-transcript", "a/b.md", "epub", "text-file", "research-markdown", "speaking-archive"):
        assert public_field({"_source_ns": "mentors", "field": raw}) == ""
    both = "Biology/Medicine/Biochemistry"
    assert public_field({"_source_ns": "mentors", "field": both}) == both
    assert public_field({"_source_ns": "consultations", "field": "Jane Example"}) == ""
    assert public_field({"_source_ns": "clinical-qa", "source_type": "clinical-protocol"}) == "clinical-protocol"


def test_the_context_and_the_sources_carry_no_origin():
    import app
    m = [types.SimpleNamespace(id=str(i), score=.9 - i / 10, metadata=d) for i, d in enumerate([
        {"_source_ns": "clinical-qa", "type": "clinical-qa", "source": "email-clinical-qa", "text": "One."},
        {"_source_ns": "clinical-qa", "type": "clinical-qa", "source": "glen-correction-x", "text": "Two.",
         "source_type": "clinical-protocol"},
        {"_source_ns": "consultations", "name": "Jane Example", "source": "obsidian/05 Clients", "text": "Three."}])]
    ctx, src = app.build_context(m)
    for raw in ("email-clinical-qa", "glen-correction", "obsidian", "Jane"):
        assert raw not in ctx and raw not in json.dumps(src)
    assert app._has_protocol_source(src)            # not hidden by the plain note with the same label
    assert all(t in ctx for t in ("One.", "Two.", "Three.")) and len(src) == 3


def test_a_hidden_refusal_leaves_no_box_with_the_old_store_page():
    page = [{"label": "Product page", "url": "https://old.test/p"}]
    no = {"markdown": "I appreciate the request, but I'm unable to write this deep-dive as requested."}
    assert pc._hide_replies(no)["markdown"] == "" and pc._sources_shown(no, page) == []
    study = [{"label": "A study", "url": "https://s.test"}]
    assert pc._sources_shown(no, page + study) == [] == pc._sources_shown({"markdown": ""}, page)
    assert pc._sources_shown({"description": "Copy."}, page) == page
    assert pc._sources_shown({"markdown": "Real copy about the formula."}, page) == page


def test_a_page_saved_with_no_text_opens_no_box(monkeypatch):
    monkeypatch.setattr(pc, "_cache_get", lambda *a: {
        "content": {"markdown": ""}, "sources": [{"label": "Product page"}], "generated_at": "2026-12-16"})
    assert pc.get_or_generate({"slug": "x"}, "learn_more")["sources"] == []
