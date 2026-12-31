"""No visitor ever sees a provider's error (2026-12-30, the OpenAI credit outage).

Every chat route was shown "Embedding failed: Error code: 429 - You have no credits remaining
... platform.openai.com". Each route is run here with the embedding call, the Pinecone query
and the model call each made to raise, once with that credit error and once with an
unrelated RuntimeError. The response must carry the approved sentence and nothing of the
error. Each failure writes one chat_errors row with the route and step, never the question.
Nothing here reaches a model, Pinecone or mail: every call is stubbed.
"""
import importlib
import json
import sqlite3
from types import SimpleNamespace

import pytest

from dashboard import fixed_answers, visitor_error

CREDIT = ("Error code: 429 - {'error': {'message': 'You have no credits remaining. Add credits "
          "to continue using the API at https://platform.openai.com/account/billing', "
          "'type': 'insufficient_quota', 'code': 'insufficient_quota'}}")
OTHER = "boom-internal-xyz"
QUESTION = "What helps with parasites zqxv-question-marker?"


class _Match:
    def __init__(self, text):
        self.metadata = {"text": text, "source": "test", "url": ""}
        self.score = 0.9
        self.id = "t1"


class _Resp:
    class _C:
        type = "text"
        text = "OPEN"
    content = [_C()]


class _Stream:
    text_stream = ["A grounded answer."]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def get_final_message(self):
        return _Resp()


def _exc(kind):
    return Exception(CREDIT) if kind == "credit" else RuntimeError(OTHER)


@pytest.fixture()
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app
    importlib.reload(app)
    app.app.config["TESTING"] = True
    monkeypatch.setattr(app, "build_product_directive",
                        lambda snippets_text="", query_text="": "PRODUCT LINK TABLE (stub)")
    monkeypatch.setattr(app, "_community_related", lambda *a, **k: [])
    monkeypatch.setattr(app, "is_member", lambda *a, **k: True)
    monkeypatch.setattr(app, "FIRESIDE_ENABLED", True)
    monkeypatch.setattr(app, "_practitioner_session_pid", lambda: 1)
    monkeypatch.setattr(app._pp, "practitioner_id_by_dispensary_code", lambda code: 1)
    monkeypatch.setattr(app, "_invoice_order_for_token",
                        lambda token: {"email": "inv@example.invalid", "items": []})
    monkeypatch.setattr(app, "_build_ff_catalog",
                        lambda *a, **k: [{"slug": "para-cleanse", "name": "Para-Cleanse",
                                          "description": "x"}])

    def _no_mail(*a, **k):
        raise AssertionError("a failed answer must never send mail")
    monkeypatch.setattr(app, "_send_full_report_email", _no_mail)
    monkeypatch.setattr(app, "ghl_onboard_contact", _no_mail)
    return app


def _break(app, monkeypatch, step, kind):
    """Make `step` raise; every other provider call is a harmless stub."""
    snippet = [_Match("Para-Cleanse: a gentle herbal cleanse.")]

    def _raise(*a, **k):
        raise _exc(kind)

    monkeypatch.setattr(app, "embed", _raise if step == "embedding" else (lambda t: [0.0] * 1536))
    if step == "pinecone":
        # The real query_ns and the real namespace fan-out, over an index that raises.
        monkeypatch.setattr(app, "_idx", SimpleNamespace(query=_raise))
    else:
        monkeypatch.setattr(app, "_idx", SimpleNamespace(
            query=lambda **k: SimpleNamespace(matches=[])))
        monkeypatch.setattr(app, "query_all_namespaces", lambda vec: snippet)
        monkeypatch.setattr(app, "_match_query_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app._cl.messages, "create", _raise if step == "model" else (lambda **k: _Resp()))
    monkeypatch.setattr(app._cl.messages, "stream", _raise if step == "model" else (lambda **k: _Stream()))


def _portal_token(app):
    from dashboard import client_portal
    with sqlite3.connect(app.LOG_DB) as cx:
        client_portal.init_client_portal_table(cx)
        token, _ = client_portal.upsert_portal(
            cx, email="route-test@example.invalid", name="T",
            content={"layers": [{"n": 1, "title": "Gut", "remedy": "Para-Cleanse"}],
                     "findings": [], "reorder_items": []})
    return token


def _report_log_id(app):
    return app.log_query(QUESTION, "self-healing", "brief answer", session_id="sid-ve", mode="brief")


def _call(app, monkeypatch, route):
    c = app.app.test_client()
    if route == "/chat":
        return c.post("/chat", json={"query": QUESTION, "level": "self-healing", "mode": "brief"})
    if route == "/begin/match/chat":
        return c.post(route, json={"query": QUESTION, "for_whom": "me"})
    if route == "/begin/concierge/chat":
        return c.post(route, json={"query": QUESTION})
    if route == "/begin/fireside/agent":
        return c.post(route, json={"message": QUESTION})
    if route == "/full-report":
        return c.post(route, json={"log_id": _report_log_id(app), "session_id": "sid-ve"})
    if route == "/full-report email":
        return c.post("/full-report", json={"log_id": _report_log_id(app), "session_id": "sid-ve",
                                            "email": "visitor@example.invalid", "name": "V"})
    if route == "/api/practitioner/assist":
        return c.post(route, json={"query": QUESTION})
    if route == "/api/practitioner/chat":
        return c.post(route, json={"message": QUESTION})
    if route == "/api/client/<code>/chat":
        return c.post("/api/client/DISP1/chat", json={"message": QUESTION,
                                                       "email": "c@example.invalid"})
    if route == "/api/invoice/<token>/chat":
        return c.post("/api/invoice/tok1/chat", json={"message": QUESTION})
    if route == "/api/portal/<token>/chat":
        return c.post(f"/api/portal/{_portal_token(app)}/chat",
                      data=json.dumps({"query": QUESTION}), content_type="application/json")
    if route == "/api/intake/public/chat":
        from dashboard import intake_public
        monkeypatch.setattr(intake_public, "resolve_session",
                            lambda cx, token, now: "intake@example.invalid")
        return c.post("/api/intake/public/chat?token=t", json={"messages": [
            {"role": "user", "content": QUESTION}]})
    if route == "/member/scan-analysis/chat":
        return c.post(route, json={"query": QUESTION})
    if route == "/atlas/ask":
        return c.post(route, json={"question": QUESTION})
    raise AssertionError(route)


# The steps each route actually takes. A practitioner, client-code or invoice chat names no
# Remedy Match address, so it gets the sentence without the contact lines.
ROUTES = {
    "/chat": ("embedding", "pinecone", "model"),
    "/begin/match/chat": ("embedding", "pinecone", "model"),
    "/begin/concierge/chat": ("embedding", "pinecone", "model"),
    "/begin/fireside/agent": ("model",),
    "/full-report": ("embedding", "pinecone", "model"),
    "/full-report email": ("embedding", "pinecone", "model"),
    "/api/practitioner/assist": ("embedding", "pinecone", "model"),
    "/api/practitioner/chat": ("model",),
    "/api/client/<code>/chat": ("model",),
    "/api/invoice/<token>/chat": ("model",),
    "/api/portal/<token>/chat": ("embedding", "pinecone", "model"),
    "/api/intake/public/chat": ("model",),
    "/member/scan-analysis/chat": ("model",),
    "/atlas/ask": ("embedding", "pinecone"),
}
# The practitioner, client-code and invoice chats name no Remedy Match address: they get
# the scoped sentence, with no contact lines and no "email or call us".
SCOPED = {"/api/practitioner/assist", "/api/practitioner/chat", "/api/client/<code>/chat",
          "/api/invoice/<token>/chat"}
CASES = [(r, s, k) for r, steps in ROUTES.items() for s in steps for k in ("credit", "other")]


def _rows(app):
    with sqlite3.connect(app.LOG_DB) as cx:
        return cx.execute("SELECT ts, route, step, error_type FROM chat_errors").fetchall()


@pytest.mark.parametrize("route,step,kind", CASES)
def test_no_provider_text_reaches_the_visitor(appmod, monkeypatch, route, step, kind):
    _break(appmod, monkeypatch, step, kind)
    r = _call(appmod, monkeypatch, route)
    body = r.get_data(as_text=True)
    low = body.lower()
    for bad in ("credit", "openai", "429", "error code", "insufficient_quota", OTHER.lower()):
        assert bad not in low, (bad, body[:600])
    assert "API" not in body, body[:600]
    assert str(_exc(kind)) not in body
    # Every route stops: none answers without knowledge-base grounding (concierge and portal
    # included, since 2026-12-30).
    assert "grounded" not in body, body[:600]
    if route in SCOPED:
        assert visitor_error.SCOPED in body, body[:600]
        assert "email or call us" not in body and visitor_error.APPROVED not in body, body[:600]
        assert not any(line in body for line in fixed_answers.CONTACT), body[:600]
    else:
        assert visitor_error.APPROVED in body, body[:600]
        assert all(line in body for line in fixed_answers.CONTACT), body[:600]

    # One row per failed question: the route, the step and the error type. Never the question.
    rows = _rows(appmod)
    assert [(rt, st) for _, rt, st, _ in rows] == [(route.split(" ")[0], step)], rows
    assert rows[0][3] == type(_exc(kind)).__name__
    assert all("zqxv" not in str(v) for row in rows for v in row)


def test_the_message_is_the_approved_sentence_then_the_contact_lines():
    assert visitor_error.APPROVED == ("I can't answer questions right now. "
                                      "Please email or call us and we will help.")
    assert visitor_error.text() == visitor_error.APPROVED + "\n\n" + "\n".join(fixed_answers.CONTACT)
    assert visitor_error.SCOPED == "I can't answer questions right now. Please try again shortly."
    assert visitor_error.text(scoped=True) == visitor_error.SCOPED


def test_a_failed_row_write_never_reaches_the_visitor(appmod, monkeypatch):
    _break(appmod, monkeypatch, "embedding", "credit")

    def _db_down(*a, **k):
        raise RuntimeError("db down")
    monkeypatch.setattr(appmod.db, "connect", _db_down)
    appmod._record_chat_error("/chat", "embedding", RuntimeError("x"))   # does not raise
    body = _call(appmod, monkeypatch, "/atlas/ask").get_data(as_text=True)
    assert visitor_error.APPROVED in body and "db down" not in body


def test_one_working_namespace_is_not_an_outage(appmod, monkeypatch):
    calls = []

    def query(**k):
        calls.append(k["namespace"])
        if len(calls) == 1:
            return SimpleNamespace(matches=[_Match("kept")])
        raise RuntimeError("one store down")
    monkeypatch.setattr(appmod, "_idx", SimpleNamespace(query=query))
    got = appmod.query_all_namespaces([0.0])
    assert [m.metadata["text"] for m in got] == ["kept"]
