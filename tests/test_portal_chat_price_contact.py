"""Portal chat: the Biofield price and Glen's address (cards #1412 and #1413, 2026-12-22).

On 21 Dec the portal chat told a member a Biofield Analysis has no set price and sent her to
a wrong Proton address that came from the knowledge store. The system prompt now carries the
price and address, and the passages and earlier replies the chat reads are scrubbed of any
Proton address. Stubbed as in test_cds_standing_rule_routes.py: nothing reaches the model.
"""
import importlib
import json
import sqlite3

import pytest

from dashboard import portal_concierge as pcz

WRONG = "healingoasis@protonmail.com"


class _Stop(Exception):
    pass


class _Match:
    def __init__(self, text):
        self.metadata = {"text": text, "source": "test", "url": ""}
        self.score = 0.9
        self.id = "t1"


class _Resp:
    class _C:
        text = "OPEN"
    content = [_C()]


def test_prompt_carries_the_price_and_address():
    s = pcz.system_prompt({})
    assert "$300, or $200 for a paid member" in s
    assert "includes a month of membership" in s
    assert "Never say it has no set price" in s
    assert "$997 price only if they ask what it normally costs" in s
    assert "give drglenswartwout@gmail.com" in s
    assert "Never give a Proton or ProtonMail address" in s


@pytest.mark.parametrize("addr", [WRONG, "HealingOasis@Proton.me", "healingoasis@pm.me",
                                  "healingoasis@protonmail.ch"])
def test_scrub_replaces_his_proton_address(addr):
    out = pcz.scrub_proton(f"Write to {addr}, thanks.")
    assert out == "Write to drglenswartwout@gmail.com, thanks."


@pytest.mark.parametrize("t", [
    "My carer is jo@protonmail.com.",                 # someone else's Proton address
    "Write to xhealingoasis@proton.me today.",        # a longer local part
    "Write to healingoasis@pm.me.example.org today.",  # not a Proton domain
    "Email support@remedymatch.com. proton therapy is not an address.",
])
def test_scrub_leaves_other_text_alone(t):
    assert pcz.scrub_proton(t) == t


def test_scrub_passes_empty_through():
    assert pcz.scrub_proton("") == "" and pcz.scrub_proton(None) is None


@pytest.fixture()
def appmod(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app
    importlib.reload(app)
    app.app.config["TESTING"] = True
    captured = []

    def _stream(**kw):
        captured.append(kw)
        raise _Stop("stub: request captured")

    monkeypatch.setattr(app._cl.messages, "create", lambda **kw: _Resp())
    monkeypatch.setattr(app._cl.messages, "stream", _stream)
    monkeypatch.setattr(app, "embed", lambda text: [0.0] * 1536)
    snippet = [_Match(f"Questions about the Biofield? Email Dr. Glen at {WRONG}.")]
    monkeypatch.setattr(app, "query_all_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "_match_query_namespaces", lambda vec: snippet)
    monkeypatch.setattr(app, "build_product_directive",
                        lambda snippets_text="", query_text="": "PRODUCT LINK TABLE (stub)")
    monkeypatch.setattr(app, "_community_related", lambda *a, **k: [])
    monkeypatch.setattr(app, "_scoped_entries", lambda q_vec: [])   # no Pinecone call
    monkeypatch.setattr(app, "_is_paid_member", lambda email: True)
    app._captured = captured
    return app


def test_portal_chat_never_shows_the_model_a_proton_address(appmod):
    from dashboard import client_portal
    with sqlite3.connect(appmod.LOG_DB) as cx:
        client_portal.init_client_portal_table(cx)
        token, _ = client_portal.upsert_portal(
            cx, email="route-test@example.invalid", name="T",
            content={"layers": [{"n": 1, "title": "Gut", "remedy": "Para-Cleanse"}],
                     "findings": [], "reorder_items": []})
    r = appmod.app.test_client().post(
        f"/api/portal/{token}/chat", content_type="application/json",
        data=json.dumps({"query": "How much is a Biofield Analysis and who do I email?",
                         "history": [{"role": "user", "content": "My carer is jo@protonmail.com."},
                                     {"role": "assistant", "content": f"Email him at {WRONG}."}]}))
    body = r.get_data(as_text=True)
    assert r.status_code == 200, body[:500]
    assert len(appmod._captured) == 1, body[:500]
    req = appmod._captured[0]
    sent = json.dumps(req["messages"])
    assert WRONG not in sent.lower()
    assert "jo@protonmail.com" in sent  # the member's own words are untouched
    # The passage and the earlier reply both reached the model, with the address swapped.
    assert sent.count("drglenswartwout@gmail.com") >= 2
    assert "$300, or $200 for a paid member" in req["system"]
    assert "They are a paid member, so their Biofield Analysis is $200." in req["system"]


@pytest.mark.parametrize("paid,line", [
    (True, "They are a paid member, so their Biofield Analysis is $200."),
    (False, "They are not a paid member, so their Biofield Analysis is $300"),
])
def test_prompt_names_the_one_price_for_this_client(paid, line):
    assert line in pcz.system_prompt({"paid_member": paid})


def test_unknown_status_names_neither():
    s = pcz.system_prompt({})
    assert "They are a paid member" not in s and "They are not a paid member" not in s
