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


MARK = "legacy, Glen's word, 17 December 2026"


def _legacy(monkeypatch, *ids):
    import hashlib
    monkeypatch.setattr(app, "_CASE_LEGACY", frozenset(hashlib.sha256(str(i).encode()).hexdigest()[:20] for i in ids))


def _cards(monkeypatch, hits):
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=lambda **k: SimpleNamespace(matches=hits)))
    return [c["key"] for c in app.surface_case_study_cards([0.0], max_cards=4)]


def test_the_legacy_mark_shows_on_a_passage_of_17_december(monkeypatch):
    _legacy(monkeypatch, 1, 2)
    assert _cards(monkeypatch, [_match(1, consent=MARK), _match(2, consent="legacy")]) == ["case:c1"]


def test_the_mark_must_be_exact(monkeypatch):
    _legacy(monkeypatch, 1, 2, 3)
    hits = [_match(1, consent=MARK + ", consent withdrawn"), _match(2, consent="legacy, Glen's word, 18 December 2026"),
            _match(3, consent="legacy, Glen\u2019s word, 17 December 2026")]
    assert _cards(monkeypatch, hits) == ["case:c3"]          # a curly apostrophe is the same mark


def test_a_later_passage_cannot_borrow_the_mark(monkeypatch):
    _legacy(monkeypatch, 1)
    assert _cards(monkeypatch, [_match(9, consent=MARK), _match(8, consent="yes")]) == ["case:c8"]


def test_no_list_means_no_legacy_card(monkeypatch):
    monkeypatch.setattr(app, "_CASE_LEGACY", frozenset())
    assert _cards(monkeypatch, [_match(1, consent=MARK)]) == []


def test_the_shipped_list_holds_the_173():
    assert len(app._case_legacy_hashes()) == 173


def test_a_missing_or_broken_list_loads_as_empty(monkeypatch, tmp_path):
    real_open = open

    def fake_open(path, *a, **k):
        if str(path).endswith("case-studies-legacy-ids.json"):
            p = tmp_path / "x.json"
            p.write_text("{not json")
            return real_open(p, *a, **k)
        return real_open(path, *a, **k)
    monkeypatch.setattr("builtins.open", fake_open)
    assert app._case_legacy_hashes() == frozenset()
