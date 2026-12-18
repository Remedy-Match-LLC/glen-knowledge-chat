"""Card #1353: the other chats a visitor can type into also have their reply judged when the
visitor named a medicine, a condition, a pregnancy, breastfeeding, a device or a child."""
import types

from tests.test_intake_public_routes import client, _start  # noqa: F401 - fixture
from tests.test_fireside_routes import _reload_app, _FakeCl, _post, _tokens


def _judge(appmod, monkeypatch):
    seen = []

    def careful(text, ask_again=None):
        seen.append(text)
        return "JUDGED"
    monkeypatch.setattr(appmod, "_careful", careful)
    return seen


def _intake_say(client, monkeypatch, said):
    tok = _start(client).get_json()["token"]
    fake = types.SimpleNamespace(content=[types.SimpleNamespace(
        type="text", text='{"say":"It is safe with that.","updates":{},"done":false}')])
    monkeypatch.setattr(client._appmod._cl.messages, "create", lambda **k: fake)
    return client.post(f"/api/intake/public/chat?token={tok}",
                       json={"messages": [{"role": "user", "content": said}]}).get_json()["say"]


def test_the_public_intake_reply_is_judged_when_a_medicine_is_named(client, monkeypatch):
    seen = _judge(client._appmod, monkeypatch)
    assert _intake_say(client, monkeypatch, "I take warfarin every day") == "JUDGED"
    assert seen == ["It is safe with that."]


def test_the_public_intake_reply_is_left_alone_otherwise(client, monkeypatch):
    seen = _judge(client._appmod, monkeypatch)
    assert _intake_say(client, monkeypatch, "I sleep badly") == "It is safe with that."
    assert seen == []


def test_a_fireside_reply_is_judged_whole(monkeypatch, tmp_path):
    appmod = _reload_app(monkeypatch, tmp_path)
    seen = _judge(appmod, monkeypatch)
    monkeypatch.setattr(appmod, "_cl", _FakeCl(["Magnesium is ", "safe with warfarin."]))
    body = _post(appmod, "I'm on warfarin, what helps sleep?").get_data(as_text=True)
    assert _tokens(body) == "JUDGED" and seen == ["Magnesium is safe with warfarin."]


def test_a_fireside_reply_streams_as_before_otherwise(monkeypatch, tmp_path):
    appmod = _reload_app(monkeypatch, tmp_path)
    seen = _judge(appmod, monkeypatch)
    monkeypatch.setattr(appmod, "_cl", _FakeCl(["Rest ", "well."]))
    assert _tokens(_post(appmod, "what helps sleep?").get_data(as_text=True)) == "Rest well." and seen == []


def test_careful_if_named_reads_earlier_turns():
    import app
    seen = []
    orig = app._careful
    try:
        app._careful = lambda t, a=None: seen.append(t) or "J"
        assert app._careful_if_named("x", "what helps?", [{"role": "user", "content": "I'm pregnant"}]) == "J"
        assert app._careful_if_named("x", "what helps?", [{"role": "assistant", "content": "I'm pregnant"}]) == "x"
    finally:
        app._careful = orig
