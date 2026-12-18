"""A case-study card shows a client's story and name. It shows only with a consent record
(Glen's testimonial rule, card #1358)."""
from types import SimpleNamespace

import app


def _match(i, **md):
    return SimpleNamespace(id=i, score=0.95, metadata={"condition": f"c{i}", "text": "Story.", **md})


def test_only_consented_stories_become_cards(monkeypatch):
    hits = [_match(1), _match(2, consent="no"), _match(3, consent="Yes", name="A Person")]
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=lambda **k: SimpleNamespace(matches=hits)))
    cards = app.surface_case_study_cards([0.0], max_cards=3)
    assert [c["key"] for c in cards] == ["case:c3"]


def test_no_consent_anywhere_means_no_card(monkeypatch):
    hits = [_match(1, name="A Person"), _match(2)]
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=lambda **k: SimpleNamespace(matches=hits)))
    assert app.surface_case_study_cards([0.0], max_cards=3) == []


def test_the_legacy_mark_shows(monkeypatch):
    hits = [_match(1, consent="legacy, Glen's word, 17 December 2026"), _match(2, consent="legacy")]
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=lambda **k: SimpleNamespace(matches=hits)))
    assert [c["key"] for c in app.surface_case_study_cards([0.0], max_cards=3)] == ["case:c1"]
