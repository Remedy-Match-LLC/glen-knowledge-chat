"""/atlas/ask is open to anyone and shows stored text word for word. It read every store the chat
searches, client consultations included, until 2026-12-17. It may read only what is published."""
from types import SimpleNamespace

import app

PUBLISHED = {"websites", "youtube-transcripts", "rumble-transcripts"}


def test_only_published_stores_are_read(monkeypatch):
    asked = []

    def query_ns(vec, ns, k):
        asked.append(ns)
        return [SimpleNamespace(score=0.9 if ns == "websites" else 0.5, metadata={"text": f"from {ns}."})]
    monkeypatch.setattr(app, "embed", lambda t: [0.0])
    monkeypatch.setattr(app, "query_ns", query_ns)
    monkeypatch.setattr(app, "query_all_namespaces", lambda v: [SimpleNamespace(score=1, metadata={"text": "CLIENT"})])
    got = app.app.test_client().post("/atlas/ask", json={"question": "what is magnesium?"}).get_json()
    assert set(asked) == PUBLISHED == set(app.ATLAS_NAMESPACES)
    assert "CLIENT" not in got["answer"]
    assert got["answer"].index("from websites.") < got["answer"].index("from youtube-transcripts.")


def test_a_failed_search_still_answers(monkeypatch):
    def broken(t):
        raise RuntimeError("down")
    monkeypatch.setattr(app, "embed", broken)
    got = app.app.test_client().post("/atlas/ask", json={"question": "what is magnesium?"})
    # 2026-12-30: a failed search answers with the approved text, never the error's.
    from dashboard import visitor_error
    assert got.status_code == 200
    assert got.get_json()["answer"].startswith(visitor_error.APPROVED)
    assert "down" not in got.get_json()["answer"]
