"""sync_people_from_ghl carries GHL's per-channel email DND to the hub.

v1 /contacts/ has only the all-channel `dnd` flag, which read false on all 13 of 25
sampled contacts whose email DND was active. The sync now reads v2 POST
/contacts/search once per run and adds `email_dnd` and `email_dnd_message`. Any v2
failure must leave the payload exactly as it was before this existed.
"""
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

import console_push_cron as cron  # noqa: E402
from dashboard import ghl_email  # noqa: E402

EMAIL_SERVICE = "Received Permanent Bounce/Spam/Unsubscribe from Email Service"

V1_CONTACTS = [
    {"id": "c1", "email": "one@example.com", "firstName": "One", "tags": ["email bounced"],
     "dnd": False, "dateUpdated": "2026-09-15T00:00:00Z"},
    {"id": "c2", "email": "two@example.com", "firstName": "Two", "tags": [],
     "dnd": False, "dateUpdated": "2026-09-15T00:00:00Z"},
]

V2_C1 = {"id": "c1", "dndSettings": {"Email": {"status": "active", "message": EMAIL_SERVICE}},
         "searchAfter": [1, "c1"]}
V2_C2 = {"id": "c2", "dndSettings": {}, "searchAfter": [2, "c2"]}

# The payload keys the sync sent before this change.
BEFORE_KEYS = {"email", "first_name", "last_name", "name", "phone", "dob", "city", "state",
               "country", "island", "source", "ghl_id", "tags", "dnd", "organizations",
               "last_contact_date"}


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


@pytest.fixture
def ghl(monkeypatch):
    """Fake v1 list, v2 search and the Render upsert. `v2` is a queue of responses:
    (status, contacts) tuples or exceptions, consumed one per search call."""
    state = {"v2": [], "v2_calls": [], "posted": [],
             "v1_status": {}, "total": None,
             "secrets": {"GHL_PIT": "pit-fake", "GHL_LOCATION_ID": "loc-fake"}}
    monkeypatch.setattr(cron, "GHL_API_KEY", "v1-fake")
    monkeypatch.setattr(cron, "_get_secret", lambda name: state["secrets"].get(name, ""))
    monkeypatch.setattr(cron.time, "sleep", lambda s: None)

    def fake_get(url, headers=None, params=None, timeout=None):
        assert url == "https://rest.gohighlevel.com/v1/contacts/"
        failure = state["v1_status"].get(params["page"])
        if isinstance(failure, Exception):
            raise failure
        if failure:
            return _Resp(failure, {})
        return _Resp(200, {"contacts": V1_CONTACTS if params["page"] == 1 else []})

    def fake_post(url, headers=None, json=None, timeout=None):
        if url == "https://services.leadconnectorhq.com/contacts/search":
            state["v2_calls"].append({"headers": headers, "body": dict(json)})
            nxt = state["v2"].pop(0) if state["v2"] else (200, [])
            if isinstance(nxt, Exception):
                raise nxt
            status, contacts = nxt
            body = {"contacts": contacts}
            if state["total"] is not None:
                body["total"] = state["total"]
            return _Resp(status, body if status == 200 else {"message": "no"})
        if url.startswith(cron.RENDER_BASE + "/api/people"):
            state["posted"].extend(json)
            return _Resp(200, {"inserted": len(json), "updated": 0})
        raise AssertionError(f"unexpected POST {url}")

    monkeypatch.setattr(cron.requests, "get", fake_get)
    monkeypatch.setattr(cron.requests, "post", fake_post)
    return state


def _by_id(posted):
    return {p["ghl_id"]: p for p in posted}


def _baseline(ghl):
    """What the sync posts with no v2 read at all."""
    pit = ghl["secrets"].pop("GHL_PIT")
    cron.sync_people_from_ghl()
    out = [dict(p) for p in ghl["posted"]]
    ghl["posted"].clear()
    ghl["v2_calls"].clear()
    ghl["secrets"]["GHL_PIT"] = pit
    return out


def test_the_payload_carries_email_dnd(ghl):
    ghl["v2"] = [(200, [V2_C1, V2_C2])]
    cron.sync_people_from_ghl()

    people = _by_id(ghl["posted"])
    assert people["c1"]["email_dnd"] == "active"
    assert people["c1"]["email_dnd_message"] == EMAIL_SERVICE
    assert "email_dnd" not in people["c2"], "no email DND settings means no new field"
    assert set(people["c2"]) == BEFORE_KEYS

    call = ghl["v2_calls"][0]
    assert call["headers"]["User-Agent"] == ghl_email._UA
    assert "python" not in call["headers"]["User-Agent"].lower()
    assert call["headers"]["Version"] == "2021-07-28"
    assert call["headers"]["Authorization"] == "Bearer pit-fake"
    assert call["body"] == {"locationId": "loc-fake", "pageLimit": 100}


def test_pages_are_followed_with_search_after(ghl, monkeypatch):
    monkeypatch.setattr(cron, "GHL_V2_PAGE", 1)
    ghl["v2"] = [(200, [V2_C2]), (200, [V2_C1]), (200, [])]
    cron.sync_people_from_ghl()
    assert ghl["v2_calls"][1]["body"]["searchAfter"] == [2, "c2"]
    assert _by_id(ghl["posted"])["c1"]["email_dnd"] == "active"


@pytest.mark.parametrize("failure", [(403, []), (500, []), RuntimeError("cloudflare 1010")])
def test_a_failed_v2_read_leaves_the_payload_as_before(ghl, failure):
    before = _baseline(ghl)
    assert all(set(p) == BEFORE_KEYS for p in before)

    ghl["v2"] = [failure]
    cron.sync_people_from_ghl()

    assert len(ghl["v2_calls"]) == 1, "the v2 read was never attempted"
    assert ghl["posted"] == before


def test_a_failure_on_a_later_page_carries_nothing(ghl, monkeypatch):
    before = _baseline(ghl)
    monkeypatch.setattr(cron, "GHL_V2_PAGE", 1)
    ghl["v2"] = [(200, [V2_C1]), (500, [])]
    cron.sync_people_from_ghl()
    assert len(ghl["v2_calls"]) == 2
    assert ghl["posted"] == before, "a partial read must be discarded"


def test_no_token_means_no_v2_call_and_the_old_payload(ghl):
    before = _baseline(ghl)
    assert ghl["v2_calls"] == []
    assert all("email_dnd" not in p for p in before)


# v1 down (503 to everyone from 15 Dec 2026): the v2 read stands in, so opt-outs still land.

FULL_C1 = {**V2_C1, "email": "One@example.com", "firstName": "One", "tags": ["email bounced"],
           "dnd": False, "dateUpdated": "2026-12-16T00:00:00Z", "dateOfBirth": 12345,
           "customFields": [{"id": "Hu7x2xN60nOG3fMT0uZY", "value": ["x"]}],
           "additionalEmails": [{"email": "old@example.com"}]}
FULL_C2 = {**V2_C2, "email": "two@example.com", "firstName": "Two", "tags": [], "dnd": True}


@pytest.mark.parametrize("failure", [503, 500, RuntimeError("reset")])
def test_v1_down_still_carries_opt_outs_and_bounces(ghl, failure):
    ghl["v1_status"], ghl["total"] = {1: failure}, 2
    ghl["v2"] = [(200, [FULL_C1, FULL_C2])]
    assert cron.sync_people_from_ghl() == 0
    people = _by_id(ghl["posted"])
    assert people["c1"]["email"] == "one@example.com"
    assert people["c1"]["email_dnd"] == "active" and people["c1"]["email_dnd_message"] == EMAIL_SERVICE
    assert people["c1"]["tags"] == ["email bounced"]
    assert people["c1"]["additional_emails"] == ["old@example.com"]
    assert people["c2"]["dnd"] is True
    assert set(people["c2"]) == BEFORE_KEYS


def test_v1_failing_part_way_sends_the_rest_from_v2_and_never_the_older_copy(ghl):
    ghl["v1_status"], ghl["total"] = {2: 503}, 3
    c3 = {**FULL_C2, "id": "c3", "email": "three@example.com"}
    ghl["v2"] = [(200, [{**FULL_C1, "email": "older@example.com"}, FULL_C2, c3])]
    assert cron.sync_people_from_ghl(batch_size=2) == 0
    assert [(p["ghl_id"], p["email"]) for p in ghl["posted"]] == [
        ("c1", "one@example.com"), ("c2", "two@example.com"), ("c3", "three@example.com")]


def test_the_stand_in_sends_every_page_and_batch_with_its_values(ghl, monkeypatch):
    monkeypatch.setattr(cron, "GHL_V2_PAGE", 2)
    ghl["v1_status"], ghl["total"] = {1: 503}, 3
    c3 = {"id": "c3", "email": "three@example.com", "firstName": "Third", "lastName": "Person",
          "phone": "+15550100", "city": "Hilo", "state": "HI", "country": "US",
          "source": "web", "tags": ["email bounced"], "dnd": True, "searchAfter": [3, "c3"],
          "dateUpdated": "2026-12-16T01:02:03Z", "dndSettings": {}}
    ghl["v2"] = [(200, [FULL_C1, FULL_C2]), (200, [c3])]
    assert cron.sync_people_from_ghl(batch_size=2) == 0
    assert [p["ghl_id"] for p in ghl["posted"]] == ["c1", "c2", "c3"]
    assert _by_id(ghl["posted"])["c3"] == {
        "email": "three@example.com", "first_name": "Third", "last_name": "Person",
        "name": "Third Person", "phone": "+15550100", "dob": "", "city": "Hilo", "state": "HI",
        "country": "US", "island": "Hawaii", "source": "web", "ghl_id": "c3",
        "tags": ["email bounced"], "dnd": True, "organizations": [],
        "last_contact_date": "2026-12-16"}


@pytest.mark.parametrize("body", [{}, {"error": "x"}, {"contacts": []}, {"contacts": None}])
def test_v1_answering_200_without_contacts_uses_the_stand_in(ghl, monkeypatch, body):
    ghl["total"] = 2
    ghl["v2"] = [(200, [FULL_C1, FULL_C2])]
    monkeypatch.setattr(cron.requests, "get", lambda *a, **k: _Resp(200, body))
    assert cron.sync_people_from_ghl() == 0
    assert set(_by_id(ghl["posted"])) == {"c1", "c2"}


def test_v1_down_and_a_short_v2_read_sends_what_it_has_and_reports_an_error(ghl):
    ghl["v1_status"], ghl["total"] = {1: 503}, 3
    ghl["v2"] = [(200, [FULL_C1, FULL_C2])]
    assert cron.sync_people_from_ghl() > 0
    assert set(_by_id(ghl["posted"])) == {"c1", "c2"}


def test_both_routes_down_posts_nothing_and_reports_an_error(ghl):
    ghl["v1_status"] = {1: 503}
    ghl["v2"] = [(500, [])]
    assert cron.sync_people_from_ghl() > 0 and ghl["posted"] == []


@pytest.mark.parametrize("v2,total", [([(500, [])], 2), ([(200, [FULL_C1])], 2)])
def test_opt_outs_not_fully_read_is_an_error_even_when_v1_works(ghl, v2, total):
    ghl["total"], ghl["v2"] = total, v2
    assert cron.sync_people_from_ghl() == 1
    assert set(_by_id(ghl["posted"])) == {"c1", "c2"}


def test_v1_working_never_uses_the_stand_in(ghl):
    ghl["total"] = 1
    ghl["v2"] = [(200, [{**FULL_C1, "email": "stand-in@example.com"}])]
    assert cron.sync_people_from_ghl() == 0
    assert [p["email"] for p in ghl["posted"]] == ["one@example.com", "two@example.com"]


@pytest.mark.parametrize("page2", [{"contacts": []}, {"contacts": None}, {"contacts": "x"}, {}])
def test_contacts_v1_leaves_out_come_from_v2(ghl, monkeypatch, page2):
    ghl["total"] = 3
    c3 = {**FULL_C1, "id": "c3", "email": "three@example.com", "additionalEmails": []}
    ghl["v2"] = [(200, [FULL_C1, FULL_C2, c3])]
    monkeypatch.setattr(cron.requests, "get", lambda *a, params, **k: _Resp(
        200, {"contacts": V1_CONTACTS} if params["page"] == 1 else page2))
    assert cron.sync_people_from_ghl(batch_size=2) == 0
    assert [p["ghl_id"] for p in ghl["posted"]] == ["c1", "c2", "c3"]
    assert _by_id(ghl["posted"])["c3"]["email_dnd"] == "active"


def test_a_429_is_waited_out_and_the_opt_outs_still_land(ghl, monkeypatch):
    waits = []
    monkeypatch.setattr(cron.time, "sleep", waits.append)
    ghl["v1_status"], ghl["total"] = {1: 503}, 2
    ghl["v2"] = [(429, []), (429, []), (200, [FULL_C1, FULL_C2])]
    assert cron.sync_people_from_ghl() == 0
    assert _by_id(ghl["posted"])["c1"]["email_dnd"] == "active"
    assert waits[:2] == [11, 11]


def test_a_429_that_never_clears_gives_up_and_reports_an_error(ghl):
    ghl["v1_status"] = {1: 503}
    ghl["v2"] = [(429, [])] * 9
    assert cron.sync_people_from_ghl() > 0
    assert len(ghl["v2_calls"]) == 4 and ghl["posted"] == []


def test_a_429_on_a_later_page_retries_that_page_and_the_waits_are_shared(ghl, monkeypatch):
    monkeypatch.setattr(cron, "GHL_V2_PAGE", 1)
    slept = []
    monkeypatch.setattr(cron.time, "sleep", slept.append)
    ghl["v1_status"], ghl["total"] = {1: 503}, 2
    ghl["v2"] = [(429, []), (200, [FULL_C1]), (429, []), (429, []), (200, [FULL_C2]), (200, [])]
    assert cron.sync_people_from_ghl() == 0
    assert [c["body"].get("searchAfter") for c in ghl["v2_calls"]] == [
        None, None, [1, "c1"], [1, "c1"], [1, "c1"], [2, "c2"]]
    assert [w for w in slept if w > 1] == [11, 11, 22]
    assert [p["ghl_id"] for p in ghl["posted"]] == ["c1", "c2"]
