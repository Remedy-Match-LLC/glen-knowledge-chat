"""Card 1830 (Glen, 2026-12-30): seven stored copies of his own Rife article plus the
"just say no" passage are hidden from every search. Ids only, never a phrase filter.

The default Pinecone namespace is the empty string. NAMESPACES passes "" to query_ns, so
the hide list must be keyed "". A "__default__" key would never match and hide nothing.
These tests drive the real retrieval path with Pinecone stubbed."""
from types import SimpleNamespace

DEFAULT_ID = "doc_id:15827-chunk:4"
WEBSITE_ID = "website:mentorshipu_com_20167ade:1"
LINEAGE_ID = "mentor:gunther-enderlein:4"


def _store(monkeypatch, by_ns):
    import app
    asked = []

    def query(**k):
        asked.append(k)
        ids = by_ns.get(k["namespace"], [])
        return SimpleNamespace(matches=[SimpleNamespace(id=i, metadata={}) for i in ids][:k["top_k"]])
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=query))
    return app, asked


def test_the_default_namespace_is_the_empty_string_in_the_search_list():
    import app
    assert "" in app.NAMESPACES
    assert "__default__" not in app.NAMESPACES


def test_the_rife_copy_in_the_default_namespace_is_dropped(monkeypatch):
    app, asked = _store(monkeypatch, {"": [DEFAULT_ID, "doc_id:99999-chunk:1"]})
    assert [m.id for m in app.query_ns([0.0], "", 8)] == ["doc_id:99999-chunk:1"]
    assert asked[0]["namespace"] == ""


def test_the_full_chat_search_drops_it_through_the_default_namespace(monkeypatch):
    app, _ = _store(monkeypatch, {"": [DEFAULT_ID, "doc_id:15827-chunk:5", "doc_id:15827-chunk:6",
                                       "doc_id:15827-chunk:7"]})
    ids = [m.id for m in app.query_all_namespaces([0.0])]
    assert ids == ["doc_id:15827-chunk:7"]


def test_the_website_copy_is_dropped(monkeypatch):
    app, _ = _store(monkeypatch, {"websites": [WEBSITE_ID, "website:mentorshipu_com_20167ade:2",
                                               "website:other_page:1"]})
    assert [m.id for m in app.query_ns([0.0], "websites", 8)] == ["website:other_page:1"]


def test_the_other_two_stores_drop_theirs(monkeypatch):
    app, _ = _store(monkeypatch, {
        "glen-authored-works": ["wiz:rife-html:1", "wiz:rife-html:2"],
        "mentors": ["mentor:royal-raymond-rife:2", "research:royal-raymond-rife-mentorshipu:chunk:0001",
                    "mentor:royal-raymond-rife:3"]})
    assert [m.id for m in app.query_ns([0.0], "glen-authored-works", 8)] == ["wiz:rife-html:2"]
    assert [m.id for m in app.query_ns([0.0], "mentors", 8)] == ["mentor:royal-raymond-rife:3"]


def test_enderlein_lineage_passage_stays_searchable(monkeypatch):
    app, _ = _store(monkeypatch, {"mentors": [LINEAGE_ID]})
    assert [m.id for m in app.query_ns([0.0], "mentors", 8)] == [LINEAGE_ID]


def test_hidden_passages_never_crowd_out_the_rest(monkeypatch):
    hidden = ["doc_id:15827-chunk:4", "doc_id:15827-chunk:5", "doc_id:15827-chunk:6"]
    app, asked = _store(monkeypatch, {"": hidden + ["a", "b"]})
    assert [m.id for m in app.query_ns([0.0], "", 2)] == ["a", "b"]
    assert asked[0]["top_k"] == 2 + app.HIDDEN_ENTRY_COUNT


def test_the_hide_list_carries_ids_only_and_exactly_these_eight():
    from dashboard import hidden_entries as h
    card_1830 = {ns: set(v) for ns, v in h.HIDDEN_ENTRIES.items() if ns != "clinical-qa"}
    assert card_1830 == {
        "": {"doc_id:15827-chunk:4", "doc_id:15827-chunk:5", "doc_id:15827-chunk:6"},
        "glen-authored-works": {"wiz:rife-html:1"},
        "mentors": {"mentor:royal-raymond-rife:2", "research:royal-raymond-rife-mentorshipu:chunk:0001"},
        "websites": {"website:mentorshipu_com_20167ade:1", "website:mentorshipu_com_20167ade:2"},
    }
    assert "__default__" not in h.HIDDEN_ENTRIES
