"""GET /api/console/people/by-tag: who holds a tag in the People hub.

Marketing's filter_audience.py reads this in place of GoHighLevel's contact search
(GoHighLevel is cancelled 12 Dec 2026). It must answer with the same people the
weekly live invitation's SES sender reads, so both go through dashboard.people_by_tag.
"""
import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

FAKE_KEY = "ci-fake-bytag"
OWNER = {"X-Console-Key": FAKE_KEY}
URL = "/api/console/people/by-tag"


def _insert(path, rows):
    cx = sqlite3.connect(path)
    for email, tags in rows:
        cx.execute("INSERT INTO people (email, first_name, name, tags, created_at, updated_at) "
                   "VALUES (?, 'First', 'First Last', ?, 't', 't')",
                   (email, tags if isinstance(tags, str) else json.dumps(tags)))
    cx.commit()
    cx.close()


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as appmod
    monkeypatch.setattr(appmod, "LOG_DB", str(tmp_path / "chat_log.db"))
    appmod._init_auth_tables()
    appmod._init_people_table()
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", FAKE_KEY)
    appmod.app.config["TESTING"] = True
    _insert(appmod.LOG_DB, [
        ("Zed@Example.com", ["pb:member"]),
        ("amy@example.com", ["PB:Member ", "e4l account"]),     # case and padding still match
        ("  bob@example.com ", ["pb:member"]),                   # stripped
        ("not-an-address", ["pb:member"]),                       # no usable address
        ("", ["pb:member"]),
        ("cy@example.com", ["pb:member-old"]),                   # whole tag only
        ("dee@example.com", "not json"),                         # unreadable tags
        ("eve@example.com", ["consent:unsubscribed", "pb:member"]),  # no suppression here
    ])
    return appmod.app.test_client(), appmod


def test_returns_sorted_lowercased_emails_for_the_tag(client):
    c, _ = client
    r = c.get(URL + "?tag=pb:member", headers=OWNER)
    assert r.status_code == 200
    d = r.get_json()
    assert d == {"ok": True, "tag": "pb:member", "count": 4,
                 "emails": ["amy@example.com", "bob@example.com",
                            "eve@example.com", "zed@example.com"]}


def test_no_names_or_other_fields_leave(client):
    c, _ = client
    d = c.get(URL + "?tag=pb:member", headers=OWNER).get_json()
    assert set(d) == {"ok", "tag", "count", "emails"}
    assert all(isinstance(e, str) and "@" in e and " " not in e for e in d["emails"])
    assert "First" not in json.dumps(d)


def test_the_tag_is_echoed_as_asked_for_and_matched_case_blind(client):
    c, _ = client
    d = c.get(URL + "?tag=E4L%20Account", headers=OWNER).get_json()
    assert d["tag"] == "E4L Account"
    assert d["emails"] == ["amy@example.com"] and d["count"] == 1


def test_a_tag_nobody_holds_is_ok_with_count_zero(client):
    c, _ = client
    r = c.get(URL + "?tag=nobody-has-this", headers=OWNER)
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "tag": "nobody-has-this", "count": 0, "emails": []}


def test_a_database_error_is_a_500_never_an_empty_list(client, monkeypatch):
    c, appmod = client
    with sqlite3.connect(appmod.LOG_DB) as cx:
        cx.execute("DROP TABLE people")
    r = c.get(URL + "?tag=nobody-has-this", headers=OWNER)
    assert r.status_code == 500
    d = r.get_json()
    assert d["ok"] is False and d["error"]
    assert "emails" not in d and "count" not in d


def test_empty_and_error_are_distinguishable(client):
    """The same tag answers 200/ok/0 while the table is there, and 500/not-ok once it is not."""
    c, appmod = client
    empty = c.get(URL + "?tag=nobody-has-this", headers=OWNER)
    with sqlite3.connect(appmod.LOG_DB) as cx:
        cx.execute("DROP TABLE people")
    broken = c.get(URL + "?tag=nobody-has-this", headers=OWNER)
    assert (empty.status_code, empty.get_json()["ok"]) == (200, True)
    assert (broken.status_code, broken.get_json()["ok"]) == (500, False)


@pytest.mark.parametrize("query", ["", "?tag=", "?tag=%20%20", "?tag=a%00b",
                                   "?tag=" + "x" * 201, "?tag=a&tag=b", "?other=pb:member"])
def test_an_empty_or_invalid_tag_is_a_400(client, query):
    c, _ = client
    r = c.get(URL + query, headers=OWNER)
    assert r.status_code == 400
    d = r.get_json()
    assert d["ok"] is False and d["error"] and "emails" not in d


@pytest.mark.parametrize("headers", [{}, {"X-Console-Key": "wrong"}, {"X-Console-Key": ""}])
def test_a_missing_or_wrong_key_is_a_401(client, headers):
    c, _ = client
    r = c.get(URL + "?tag=pb:member", headers=headers)
    assert r.status_code == 401
    assert "emails" not in (r.get_json() or {})


def test_no_console_secret_configured_refuses(client, monkeypatch):
    """The other console gates open when CONSOLE_SECRET is unset. This one hands out
    addresses, so it refuses instead."""
    c, appmod = client
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "")
    r = c.get(URL + "?tag=pb:member")
    assert r.status_code == 401


def test_the_response_is_not_cached(client):
    c, _ = client
    r = c.get(URL + "?tag=pb:member", headers=OWNER)
    assert "no-store" in r.headers.get("Cache-Control", "")


def test_the_route_and_the_sender_return_the_same_people(client, monkeypatch):
    """Drift guard: the SES sender's tag sets and this route read through one function."""
    c, appmod = client
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_bytag_under_test",
        Path(__file__).parents[1] / "scripts" / "weekly_live_invitation.py")
    weekly = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(weekly)
    monkeypatch.setattr(weekly.appmod, "LOG_DB", appmod.LOG_DB)
    monkeypatch.setattr(weekly, "_authoritative_access_sets", lambda: (set(), set()))
    monkeypatch.setattr(weekly, "_board_emails", lambda: set())
    _, tag_sets, _, _ = weekly._build_audience_local()
    for tag in weekly.SOURCE_TAGS:
        route = c.get(URL + "?tag=" + tag.replace(" ", "%20"), headers=OWNER).get_json()
        assert route["emails"] == sorted(tag_sets[tag]), tag


def test_the_sender_calls_the_shared_matcher(client, monkeypatch):
    """Through the caller: replacing the shared matcher changes the sender's audience."""
    c, appmod = client
    from dashboard import people_by_tag
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_bytag_shared",
        Path(__file__).parents[1] / "scripts" / "weekly_live_invitation.py")
    weekly = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(weekly)
    monkeypatch.setattr(weekly.appmod, "LOG_DB", appmod.LOG_DB)
    monkeypatch.setattr(weekly, "_authoritative_access_sets", lambda: (set(), set()))
    monkeypatch.setattr(weekly, "_board_emails", lambda: set())
    monkeypatch.setattr(people_by_tag, "emails_with_tag",
                        lambda hub, tag: ["only@example.com"])
    _, tag_sets, _, _ = weekly._build_audience_local()
    assert tag_sets == {t: {"only@example.com"} for t in weekly.SOURCE_TAGS}
    route = c.get(URL + "?tag=pb:member", headers=OWNER).get_json()
    assert route["emails"] == ["only@example.com"]


def test_a_va_token_is_refused(client):
    """A scoped VA token is not an owner. It must not receive the address list."""
    c, appmod = client
    appmod._init_workspace_schema()
    with appmod.db.connect(appmod.LOG_DB) as cx:
        cx.execute("INSERT INTO workspace_users (name, display_name, scope) VALUES (?,?,?)",
                   ("va1", "va1", "workspace:va1"))
        uid = cx.execute("SELECT id FROM workspace_users WHERE name='va1'").fetchone()[0]
        cx.execute("INSERT INTO access_tokens (token, user_id) VALUES (?,?)", ("va-tok", uid))
        cx.commit()
    r = c.get(URL + "?tag=pb:member", headers={"X-Console-Key": "va-tok"})
    assert r.status_code == 401


def test_a_tag_on_either_of_two_case_duplicate_rows_counts(client):
    """people.email is unique only as written. The lower id holding no tag must not hide
    the tag on the other row (review round 2)."""
    c, appmod = client
    _insert(appmod.LOG_DB, [("Dup@Example.com", []), ("dup@example.com", ["pb:member"])])
    d = c.get(URL + "?tag=pb:member", headers=OWNER).get_json()
    assert d["emails"].count("dup@example.com") == 1
    assert d["count"] == len(d["emails"]) == 5


def test_the_sender_and_the_route_share_the_hub_reader(client, monkeypatch):
    """Through the caller: replacing the shared reader changes both, so the sender cannot
    go back to its own SQL or address rule unnoticed (review round 1)."""
    c, appmod = client
    from dashboard import people_by_tag
    spec = importlib.util.spec_from_file_location(
        "weekly_live_invitation_bytag_reader",
        Path(__file__).parents[1] / "scripts" / "weekly_live_invitation.py")
    weekly = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(weekly)
    monkeypatch.setattr(weekly.appmod, "LOG_DB", appmod.LOG_DB)
    monkeypatch.setattr(weekly, "_authoritative_access_sets", lambda: (set(), set()))
    monkeypatch.setattr(weekly, "_board_emails", lambda: set())
    fake = {"reader@example.com": ("R", "R R", list(weekly.SOURCE_TAGS))}
    monkeypatch.setattr(people_by_tag, "hub_people", lambda cx: fake)
    _, tag_sets, _, _ = weekly._build_audience_local()
    assert tag_sets == {t: {"reader@example.com"} for t in weekly.SOURCE_TAGS}
    assert c.get(URL + "?tag=pb:member", headers=OWNER).get_json()["emails"] == [
        "reader@example.com"]


def test_case_duplicates_keep_the_tag_and_the_lower_id_names_in_either_order(client):
    """Tagged row first, untagged row after: the later row must not overwrite the tag.
    The greeting name the sender reads comes from the lower id (review round 3)."""
    c, appmod = client
    from dashboard import people_by_tag
    cx = sqlite3.connect(appmod.LOG_DB)
    cx.execute("INSERT INTO people (email, first_name, name, tags, created_at, updated_at) "
               "VALUES ('rev@example.com', 'Low', 'Low Id', '[\"pb:member\"]', 't', 't')")
    cx.execute("INSERT INTO people (email, first_name, name, tags, created_at, updated_at) "
               "VALUES ('Rev@Example.com', 'High', 'High Id', '[]', 't', 't')")
    cx.commit()
    hub = people_by_tag.hub_people(cx)
    cx.close()
    assert hub["rev@example.com"][:2] == ("Low", "Low Id")
    d = c.get(URL + "?tag=pb:member", headers=OWNER).get_json()
    assert "rev@example.com" in d["emails"]


def test_non_string_tag_elements_are_ignored_not_a_500(client):
    c, appmod = client
    _insert(appmod.LOG_DB, [("odd@example.com", '[1, null, {"a": 2}, "pb:member"]')])
    r = c.get(URL + "?tag=pb:member", headers=OWNER)
    assert r.status_code == 200 and "odd@example.com" in r.get_json()["emails"]


def test_a_broken_shared_module_is_a_500_not_an_empty_list(client, monkeypatch):
    import sys
    c, _ = client
    import dashboard
    import dashboard.people_by_tag  # noqa: F401 - loaded, so delattr below has a target
    monkeypatch.setitem(sys.modules, "dashboard.people_by_tag", None)
    monkeypatch.delattr(dashboard, "people_by_tag")
    r = c.get(URL + "?tag=pb:member", headers=OWNER)
    assert r.status_code == 500
    d = r.get_json()
    assert d["ok"] is False and "emails" not in d
