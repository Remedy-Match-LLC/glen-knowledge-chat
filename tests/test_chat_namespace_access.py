"""The chat's namespace list: what it must reach, and what it must never reach.

Written 2026-09-04 alongside connecting five namespaces. An audit that day found 34,849
vectors (43% of the index) that no code path in the app could reach. Five were connected on
Glen's ruling; four were deliberately left out because they hold named client records.

The exclusions are the point of this file. A future change that quietly adds one of them
should fail here rather than reach a client.

An excluded namespace does not have to exist yet. Two capture namespaces were added on
2026-09-11 while both were absent from the index, because the gap that mattered was that
connecting them would have been a one-line change nothing would have caught.
"""
import re
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "app.py"


def _namespaces():
    """Read NAMESPACES out of app.py without importing it (import needs credentials)."""
    src = APP.read_text()
    m = re.search(r"^NAMESPACES\s*=\s*\[(.*?)\]", src, re.S | re.M)
    assert m, "NAMESPACES list not found in app.py"
    body = re.sub(r"#.*", "", m.group(1))          # strip comments
    return re.findall(r'"([^"]*)"', body)


PHI_NAMESPACES = {
    "healing-oasis-records",   # named clients, dates, clinical findings
    "e4l-scans",               # client names, ids, scan dates
    "zyto-sessions",           # carries a client field
    "personal-notes",          # internal notes naming staff
    "consultations",           # client consultations (Glen, card #1356, 2026-12-17)
    "business",                # named client reports among business notes (card #1356)
    "training",                # class calls, histories may remain (card #1356)
    "training-transcripts",    # recorded classes, people named with their health (card #1364)
    # Added 2026-09-11 on Glen's ruling. Written by com.glen.sessions-daily-extract, which
    # reads screen text, audio and Claude sessions from Glen's whole desktop. The material
    # is undifferentiated: a 7-day sample of 20,319 capture blocks carried 8,846 email
    # addresses, 880 phone numbers and 779 hex strings of 32+ characters, and nothing in
    # that pipeline inspects any of it. Neither namespace exists right now, because the
    # job is retired and captures-raw was deleted on 2026-09-09. They are listed BEFORE
    # they exist deliberately: adding either to NAMESPACES would have been a one-line
    # change that no test caught.
    "captures-raw",            # raw desktop capture text, unfiltered
    "business-operations",     # promoted extracts from the same capture stream
}


def test_client_record_namespaces_are_never_in_the_chat_list():
    """The one that matters. These hold named people."""
    leaked = PHI_NAMESPACES & set(_namespaces())
    assert not leaked, (
        f"{sorted(leaked)} hold named client records and must not be searchable by the chat. "
        "If this is intentional, it needs a privacy decision, not a code change."
    )


def test_glens_published_material_is_connected():
    ns = set(_namespaces())
    for expected in ("websites", "youtube-transcripts", "rumble-transcripts"):
        assert expected in ns, f"{expected} is Glen's own published material and should be searchable"


def test_third_party_references_are_connected_and_attributed():
    """clinical-references is other authors' books. Connecting it without the authorship
    guard would let the model quote Stargrove or Trivieri as Glen's own position."""
    assert "clinical-references" in set(_namespaces())
    src = APP.read_text()
    # Match the guard by what it does, not by one spelling of the condition. An earlier
    # version of this test pinned the exact expression and went red on a refactor that
    # only broadened the guard to cover `citations` as well.
    guard = re.search(r'_ref_ns in \((.{0,120}?)\)(.{0,900})', src, re.S)
    assert guard, "the third-party authorship guard is gone from build_context"
    covered, body = guard.group(1), guard.group(2)
    for ns in ("clinical-references", "citations"):
        assert ns in covered, f"{ns} is no longer covered by the authorship guard"
    assert "NOT Dr. Swartwout" in body, (
        "the authorship note no longer says the material is not Glen's own position"
    )


def test_no_duplicate_namespaces():
    ns = _namespaces()
    assert len(ns) == len(set(ns)), f"duplicate namespace in NAMESPACES: {ns}"


# ── Glen's documented connections to the reference works ──────────────────────
# Glen's ruling 2026-09-04: when the chat quotes one of the third-party books, it should
# say what his connection to it is. The risk being guarded here is the opposite of the
# usual one: not that a connection is missed, but that one is INVENTED. A book with no
# documented tie must get plain attribution and nothing more.

def _connect():
    import importlib.util, sys, types
    # _glen_connection_to is a pure function on metadata; extract it rather than importing
    # app.py, which needs credentials at import time.
    src = APP.read_text()
    start = src.index("_GLEN_BOOK_CONNECTIONS = [")
    end = src.index("def build_context(matches):")
    ns = {}
    exec(compile(src[start:end], "app_excerpt", "exec"), ns)
    return ns["_glen_connection_to"]


def test_contributed_book_states_he_wrote_a_chapter():
    note = _connect()({"author": "Larry Trivieri Jr. + Burton Goldberg (eds.)",
                       "book": "Alternative Medicine: The Definitive Guide"})
    assert "contributing author" in note
    assert "Chapter 77" in note


def test_ibis_states_the_research_team_connection():
    note = _connect()({"author": "Mitchell Bebel Stargrove + Health Resources Unlimited",
                       "book": None})
    assert "IBIS research team" in note


def test_a_book_that_cites_glen_says_so():
    """Read from the vector's own cites_glen metadata, not a hardcoded author list, so a
    newly ingested book that cites him is covered the moment it lands."""
    note = _connect()({"author": "Alex Stark", "cites_glen": "True",
                       "cites_work": "Electromagnetic Pollution Solutions (Aerai, 1991)"})
    assert "CITES" in note
    assert "Electromagnetic Pollution Solutions" in note


def test_stargroves_other_works_note_the_ibis_collaboration_without_overclaiming():
    """Glen's ruling: note the IBIS working relationship on Stargrove's other books too,
    but do not imply he contributed to a book he did not write."""
    ibis = _connect()({"author": "Mitchell Bebel Stargrove + Health Resources Unlimited",
                       "book": "IBIS"})
    assert "was on the IBIS research team" in ibis

    other = _connect()({"author": "Mitchell Bebel Stargrove + Lori Beth Stargrove",
                        "book": "Herb, Nutrient and Drug Interactions"})
    assert "IBIS research team" in other
    assert "without implying he contributed to this particular book" in other


def test_citations_namespace_is_connected():
    assert "citations" in set(_namespaces())


def test_an_unconnected_book_gets_NO_invented_connection():
    """The important one. Silence is the correct answer for an author Glen has no
    documented tie to. Inventing a relationship would be worse than giving none."""
    for meta in ({"author": "Some Other Author", "book": "A Book He Has No Link To"},
                 {"author": "", "book": ""},
                 {}):
        assert _connect()(meta) == "", f"invented a connection for {meta}"


T, D = "qa-toxoplasmosis-retinal-scarring-2026-03", "qa-client-protocol-review-2026-04-t2d-vision"


def _store(monkeypatch, ids):
    from types import SimpleNamespace
    import app
    asked = []

    def query(**k):
        asked.append(k)
        return SimpleNamespace(matches=[SimpleNamespace(id=i, metadata={}) for i in ids][:k["top_k"]])
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=query))
    return app, asked


def test_the_two_client_cases_are_hidden_from_every_search(monkeypatch):
    app, _ = _store(monkeypatch, [T, D + ":1", T + "-v2", T + ":notes", "qa-wet-amd-protocol-2026-04", "qa-kloud-caution"])
    assert [m.id for m in app.query_ns([0.0], "clinical-qa", 8)] == [
        T + "-v2", T + ":notes", "qa-wet-amd-protocol-2026-04", "qa-kloud-caution"]


def test_hidden_entries_never_crowd_out_the_rest(monkeypatch):
    app, asked = _store(monkeypatch, [T, D, "qa-a", "qa-b"])
    assert [m.id for m in app.query_ns([0.0], "clinical-qa", 2)] == ["qa-a", "qa-b"]
    assert asked[0]["top_k"] == 2 + app.HIDDEN_ENTRY_COUNT


def test_other_stores_are_not_filtered_or_over_fetched(monkeypatch):
    app, asked = _store(monkeypatch, [T, "x:1"])
    # websites holds hidden entries since card 1830, so a store with none is used here.
    assert [m.id for m in app.query_ns([0.0], "youtube-transcripts", 8)] == [T, "x:1"]
    assert asked[0]["top_k"] == 8


def test_the_scoped_answer_list_never_holds_them(monkeypatch):
    from types import SimpleNamespace
    import app
    from dashboard import scoped_answers as sa
    monkeypatch.setattr(app, "_SCOPED_CACHE", {"at": 0.0, "entries": []})
    monkeypatch.setattr(app, "_idx", SimpleNamespace(query=lambda **k: SimpleNamespace(
        matches=[SimpleNamespace(id=T, metadata={}), SimpleNamespace(id="qa-ok", metadata={})])))
    seen = []
    monkeypatch.setattr(sa, "entry", lambda m: seen.append(m.id) or {"id": m.id})
    app._scoped_entries([0.0])
    assert seen == ["qa-ok"]


def test_every_public_search_goes_through_the_one_list(monkeypatch):
    import app
    seen = []
    monkeypatch.setattr(app, "query_ns", lambda vec, ns, k: seen.append(ns) or [])
    app.query_all_namespaces([0.0])
    assert set(seen) == set(app.NAMESPACES)
    assert not {"consultations", "business", "training", "training-transcripts"} & set(seen)


def test_glens_own_search_keeps_every_store():
    import app
    assert {"consultations", "business", "training", "training-transcripts"} <= set(app._KB_FULL_NAMESPACES)
    # Each hidden entry is one passage in the live store (read 2026-12-18), so the over-fetch
    # covers them all. A chunked entry would need its chunks counted here.
    assert app.HIDDEN_ENTRY_COUNT >= sum(len(v) for v in app.HIDDEN_ENTRIES.values())


def test_the_personal_email_pool_never_holds_them(monkeypatch):
    from types import SimpleNamespace
    import pinecone_content_pool as pool
    fetched = []

    def fetch(ids, namespace):
        fetched.extend(ids)
        return SimpleNamespace(vectors={i: SimpleNamespace(metadata={"text": "x", "topics": ["t"]}) for i in ids})
    monkeypatch.setattr(pool, "_list_clinical_qa_ids", lambda: (T, D + ":0", "qa-ok", "qa-kloud-caution"))
    monkeypatch.setattr(pool, "_get_pinecone_index", lambda: SimpleNamespace(fetch=fetch))
    got = pool.fetch_pool_for_audience("both", max_entries=10)
    assert sorted(e["id"] for e in got) == ["qa-kloud-caution", "qa-ok"] and T not in fetched
