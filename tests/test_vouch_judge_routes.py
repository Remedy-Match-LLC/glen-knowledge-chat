"""The chat's careful answers go through the judge (card #1353)."""
from types import SimpleNamespace

import app


class _Stream:
    def __init__(self, text):
        self.text_stream = iter([text])

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _client(answer, judge_yes, again="Magnesium supports rest. Ask your doctor whether it suits you."):
    calls = []

    def create(**k):
        calls.append(k)
        if k["model"] == "claude-haiku-4-5-20251001" and k["system"] == app._vouch_judge.SYSTEM:
            rows = [ln.split(". ", 1) for ln in k["messages"][0]["content"].split("\n") if ln[:1].isdigit()]
            txt = "\n".join(f"{n}={'YES' if any(w in t for w in judge_yes) else 'NO'}" for n, t in rows)
        else:
            txt = again
        return SimpleNamespace(content=[SimpleNamespace(text=txt)])
    return SimpleNamespace(messages=SimpleNamespace(stream=lambda **k: _Stream(answer), create=create)), calls


CALL = {"model": "claude-haiku-4-5-20251001", "max_tokens": 100, "system": "S",
        "messages": [{"role": "user", "content": "q"}]}


def test_nobody_named_anything_streams_as_before(monkeypatch):
    cl, calls = _client("Magnesium supports rest. It is safe while breastfeeding.", ("safe while",))
    monkeypatch.setattr(app, "_cl", cl)
    out = "".join(app._client_tokens("what helps sleep?", [], **dict(CALL)))
    assert out == "Magnesium supports rest. It is safe while breastfeeding." and calls == []


def test_a_products_own_caution_is_kept(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", {"products": {"x": {"name": "X", "warning": "Avoid in pregnancy or while breastfeeding; safe for most adults."}}})
    app._CAUTION_TEXTS["at"] = 0.0
    cl, _ = _client("X supports rest. Caution: Avoid in pregnancy or while breastfeeding; safe for most adults.", ("safe",), again="")
    monkeypatch.setattr(app, "_cl", cl)
    out = "".join(app._client_tokens("I'm breastfeeding", [], **dict(CALL)))
    assert "Avoid in pregnancy or while breastfeeding; safe for most adults." in out


def test_a_catalog_chat_reply_is_judged(monkeypatch):
    cl, _ = _client("x", ("safe with",))
    monkeypatch.setattr(app, "_cl", cl)
    got = app._with_closing_lines({"reply": "Calm helps. It is safe with warfarin.", "suggested_slugs": []},
                                  "I take warfarin", [])
    assert "safe with warfarin" not in got["reply"] and got["reply"].startswith("Calm helps.")


def test_a_careful_answer_arrives_paragraph_by_paragraph(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", {"products": {}})
    pulled = []

    class Stream:
        def __enter__(self): return self
        def __exit__(self, *a): return False

        @property
        def text_stream(self):
            for t in ["Rest helps.\n\n", "It is safe with warfarin.\n\n", "Magnesium supports sleep."]:
                pulled.append(t)
                yield t
    judge = _client("x", ("safe with",))[0].messages.create
    monkeypatch.setattr(app, "_cl", SimpleNamespace(messages=SimpleNamespace(stream=lambda **k: Stream(), create=judge)))
    gen = app._client_tokens("I take warfarin, what helps sleep?", [], **dict(CALL))
    first = next(gen)
    assert first == "Rest helps." and len(pulled) == 1          # sent before the answer had ended
    assert first + "".join(gen) == "Rest helps.\n\nMagnesium supports sleep."


def test_nothing_left_at_all_sends_the_doctor_sentence(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", {"products": {}})
    cl, _ = _client("It is safe with warfarin.", ("safe with",))
    monkeypatch.setattr(app, "_cl", cl)
    assert "".join(app._client_tokens("I take warfarin", [], **dict(CALL))) == app._no_vouching.doctor_line.SENTENCE


def _is_judge(c):
    return c.get("system") == app._vouch_judge.SYSTEM


def test_a_breastfeeding_visitor_never_reads_that_it_is_safe(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", {"products": {}})     # the bar has its own tests
    cl, calls = _client("Magnesium supports rest. It is safe while breastfeeding.", ("safe while",))
    monkeypatch.setattr(app, "_cl", cl)
    out = "".join(app._client_tokens("I'm breastfeeding, what helps me sleep?", [], **dict(CALL)))
    assert out == "Magnesium supports rest." and calls and all(_is_judge(c) for c in calls)   # no second answer


def test_a_barred_product_is_still_taken_out(monkeypatch):
    monkeypatch.setattr(app, "_PRODUCTS", {"products": {
        "sleep-a": {"name": "Sleep A", "warning": "Avoid in pregnancy or while breastfeeding."}}})
    cl, calls = _client("Try **Sleep A** tonight. Rest helps. It is safe while breastfeeding.", ("safe while",))
    monkeypatch.setattr(app, "_cl", cl)
    out = "".join(app._client_tokens("I'm breastfeeding, what helps me sleep?", [], **dict(CALL)))
    assert "Sleep A" not in out and "safe while" not in out and "Rest helps." in out
    assert app._caution_match.NURSING_WHY in out and all(_is_judge(c) for c in calls)
