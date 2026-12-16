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
    ({"_source_ns": "consultations", "name": "Jane Example", "source": "obsidian/05 Clients"}, "Dr. Glen's clinical experience"),
    ({"_source_ns": "case-studies", "name": "Jane Example"}, "Dr. Glen's clinical experience"),
    ({"_source_ns": "", "source": "x"}, "Dr. Glen's notes"), ({}, "Dr. Glen's notes"), (None, "Dr. Glen's notes"),
    ({"_source_ns": "mentors", "name": "Johanna Budwig"}, "Johanna Budwig"),
    ({"_source_ns": "glen-authored-works", "book": "Healing Glaucoma"}, "Healing Glaucoma"),
    ({"_source_ns": "glen-authored-works", "book": "dry-eye"}, "dry-eye"),
    ({"_source_ns": "clinical-references", "book": "None", "author": "X"}, "Published reference"),
    ({"_source_ns": "training", "book": "00 System/plans/x.md"}, "Dr. Glen's teaching"),
    ({"_source_ns": "e4l-protocols", "name": "Neurosensory - Large Intestine"}, "Neurosensory - Large Intestine"),
])
def test_the_label_is_a_title_or_plain_words(meta, label):
    assert public_label(meta) == label


def test_a_field_that_is_an_origin_is_dropped_and_a_protocol_is_kept():
    assert public_field({"source_type": "clinical-protocol"}) == "clinical-protocol"
    assert public_field({"field": "zoom-transcript"}) == public_field({"field": "a/b.md"}) == ""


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
    assert pc._sources_shown({"markdown": "Real copy about the formula."}, page) == page
