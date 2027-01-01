import sqlite3
from dashboard import notify_state as N


def _cx(tmp_path):
    cx = sqlite3.connect(str(tmp_path / "t.db")); N.init_table(cx); return cx


def test_defaults_and_decide_taper(tmp_path):
    cx = _cx(tmp_path)
    d = N.decide(N.get_state(cx, "a@x.com"))
    assert d["eligible"] is True and d["variant"] == 0
    N.incr_notify(cx, "a@x.com"); N.incr_notify(cx, "a@x.com")     # count=2
    d = N.decide(N.get_state(cx, "a@x.com"))
    assert d["eligible"] is True and d["variant"] == 0             # 3rd: first letter (card 1849)
    N.incr_notify(cx, "a@x.com")                                    # count=3
    assert N.decide(N.get_state(cx, "a@x.com"))["eligible"] is False  # quiet after 3


def test_opt_out_suppresses_and_in_overrides(tmp_path):
    cx = _cx(tmp_path)
    for _ in range(5): N.incr_notify(cx, "b@x.com")
    N.set_opt(cx, "b@x.com", "in")
    assert N.decide(N.get_state(cx, "b@x.com"))["eligible"] is True
    N.set_opt(cx, "b@x.com", "out")
    assert N.decide(N.get_state(cx, "b@x.com"))["eligible"] is False


def test_engaged_keeps_eligible_past_cap(tmp_path):
    cx = _cx(tmp_path)
    for _ in range(4): N.incr_notify(cx, "c@x.com")
    N.mark_engaged(cx, "c@x.com")
    assert N.decide(N.get_state(cx, "c@x.com"))["eligible"] is True


def test_email_by_phone_reverse_lookup(tmp_path):
    cx = _cx(tmp_path)
    N.set_phone(cx, "ph@x.com", "+1 (555) 123-9999")
    assert N.email_by_phone(cx, "5551239999") == "ph@x.com"
    assert N.email_by_phone(cx, "+15551239999") == "ph@x.com"   # last-10 digits match
    assert N.email_by_phone(cx, "0000000000") is None


def test_card_1849_never_last_reminder_and_second_stays(tmp_path):
    # Glen, card 1849 (2026-12-31): notice 1 -> letter 0, notice 2 -> letter 1, notice 3
    # and every later one -> letter 0. Variant 2 ("Last reminder ... We won't keep
    # nudging") is never chosen, for engaged, opted-in or untouched clients.
    cx = _cx(tmp_path)
    N.mark_engaged(cx, "e@x.com"); N.set_opt(cx, "i@x.com", "in")
    for who in ("e@x.com", "i@x.com", "u@x.com"):
        seen = []
        for _ in range(20):
            d = N.decide(N.get_state(cx, who))
            if not d["eligible"]:
                break
            seen.append(d["variant"]); N.incr_notify(cx, who)
        assert seen[:3] == [0, 1, 0], (who, seen)
        assert 2 not in seen, (who, seen)
        assert all(v == 0 for v in seen[2:]), (who, seen)
    # untouched client still stops after three notices
    assert N.decide(N.get_state(cx, "u@x.com"))["eligible"] is False
