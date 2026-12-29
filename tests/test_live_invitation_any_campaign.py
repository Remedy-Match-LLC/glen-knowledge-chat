"""GET /api/console/live-invitation for any campaign, not only the community one.

Marketing's check_week_sent.py read only weekly-live-community-<date>, so it was blind to
weekly-live-masterclass-<date>. These pin the three forms: ?date alone (unchanged),
?campaign_id, and ?date&all=1, each with rows=1, and the 500 on a database error.
"""
import os
import sqlite3

import pytest

os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("PINECONE_API_KEY", "test-key")

from dashboard import email_suppression as es

DAY = "2026-12-30"
COMMUNITY = f"weekly-live-community-{DAY}"
MASTER = f"weekly-live-masterclass-{DAY}"
CLAIM_ONLY = f"weekly-live-special-{DAY}"
OTHER_DAY = "weekly-live-masterclass-2027-01-06"
URL = "/api/console/live-invitation"
HEAD = {"X-Console-Key": "route-key"}


def _seed(path):
    cx = sqlite3.connect(path)
    cx.execute("CREATE TABLE weekly_live_invitation_runs (campaign_id TEXT PRIMARY KEY,"
               "target_date TEXT,campaign_name TEXT,subject TEXT,status TEXT,"
               "counts_json TEXT,started_at TEXT,updated_at TEXT)")
    cx.execute("CREATE TABLE weekly_live_invitation_recipients (id INTEGER PRIMARY KEY "
               "AUTOINCREMENT,campaign_id TEXT,email TEXT,contact_id TEXT,message_id TEXT,"
               "status TEXT,error TEXT,queued_at TEXT,updated_at TEXT,"
               "UNIQUE(campaign_id,email))")
    cx.execute("CREATE TABLE weekly_live_invitation_day_claims (target_date TEXT NOT NULL,"
               "email TEXT NOT NULL,campaign_id TEXT NOT NULL,claimed_at TEXT,"
               "PRIMARY KEY(target_date,email))")
    cx.execute("CREATE TABLE people (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE,"
               " first_name TEXT DEFAULT '', name TEXT DEFAULT '', tags TEXT DEFAULT '[]')")
    es.init_table(cx)
    es.add(cx, "c.bounced@example.com", "hard", "test", "test")
    cx.execute("INSERT INTO weekly_live_invitation_runs VALUES (?,?,?,?,?,?,?,?)",
               (COMMUNITY, DAY, "c", "s", "verified_sent", '{"transport": "ses"}',
                "2026-12-29T10:00", "2026-12-29T11:00"))
    for email, status in (("c.one@example.com", "sent"), ("c.two@example.com", "sending"),
                          ("c.bounced@example.com", "suppressed")):
        cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status)"
                   " VALUES (?,?,?)", (COMMUNITY, email, status))
    # MasterClass on the same date: recipient rows only, no run row and no claim, so
    # all=1 can find it only through the recipients table's date suffix.
    for email, status in (("m.one@example.com", "queued"), ("m.two@example.com", "sent")):
        cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status)"
                   " VALUES (?,?,?)", (MASTER, email, status))
    # Only a day claim, nothing else: still discovered by all=1.
    cx.execute("INSERT INTO weekly_live_invitation_day_claims VALUES (?,?,?,?)",
               (DAY, "s.one@example.com", CLAIM_ONLY, "t"))
    # Another date entirely: never listed for DAY.
    cx.execute("INSERT INTO weekly_live_invitation_recipients (campaign_id,email,status)"
               " VALUES (?,?,?)", (OTHER_DAY, "x@example.com", "sent"))
    cx.commit()
    cx.close()


@pytest.fixture
def client(monkeypatch, tmp_path):
    import app as appmod
    path = str(tmp_path / "chat_log.db")
    _seed(path)
    monkeypatch.setattr(appmod, "LOG_DB", path)
    monkeypatch.setattr(appmod, "CONSOLE_SECRET", "route-key")
    return appmod.app.test_client()


def _get(client, query):
    return client.get(f"{URL}?{query}", headers=HEAD)


# ── 1. ?date alone is unchanged ─────────────────────────────────────────────

def test_date_alone_returns_exactly_the_old_community_record(client):
    r = _get(client, f"date={DAY}")
    assert r.status_code == 200
    assert r.get_json() == {
        "ok": True, "campaign_id": COMMUNITY,
        "run": {"status": "verified_sent", "started_at": "2026-12-29T10:00",
                "updated_at": "2026-12-29T11:00", "transport": "ses"},
        "recipients": 3, "by_status": {"sent": 1, "sending": 1, "suppressed": 1},
        "reached": 1, "uncertain": 1}


def test_date_alone_with_rows(client):
    body = _get(client, f"date={DAY}&rows=1").get_json()
    by = {row["email"]: row for row in body["rows"]}
    assert set(by) == {"c.one@example.com", "c.two@example.com", "c.bounced@example.com"}
    assert by["c.bounced@example.com"]["suppression"] == "hard"
    assert "recorded" not in body and "claims" not in body


def test_date_alone_still_rejects_a_bad_date(client):
    assert _get(client, "date=next").status_code == 400
    assert client.get(f"{URL}?date={DAY}").status_code == 401


# ── 2. ?campaign_id ─────────────────────────────────────────────────────────

def test_a_masterclass_campaign_id_reads_its_own_rows(client):
    body = _get(client, f"campaign_id={MASTER}").get_json()
    assert body["campaign_id"] == MASTER and body["run"] is None
    assert (body["recipients"], body["reached"], body["uncertain"]) == (2, 2, 0)
    assert body["recorded"] is True and body["claims"] == 0 and "rows" not in body
    assert "@" not in str(body)


def test_campaign_id_with_rows(client):
    body = _get(client, f"campaign_id={MASTER}&rows=1").get_json()
    assert sorted(r["email"] for r in body["rows"]) == ["m.one@example.com",
                                                       "m.two@example.com"]


def test_the_community_id_matches_the_date_form(client):
    by_id = _get(client, f"campaign_id={COMMUNITY}").get_json()
    by_date = _get(client, f"date={DAY}").get_json()
    assert by_id.pop("recorded") is True and by_id.pop("claims") == 0
    assert by_id == by_date


def test_an_unknown_valid_id_is_a_zero_record_not_a_404(client):
    r = _get(client, "campaign_id=weekly-live-nothing-2027-02-03")
    assert r.status_code == 200
    body = r.get_json()
    assert body["ok"] is True and body["recorded"] is False and body["run"] is None
    assert body["claims"] == 0
    assert (body["recipients"], body["reached"], body["uncertain"]) == (0, 0, 0)
    assert body["by_status"] == {}


@pytest.mark.parametrize("bad", [
    "Weekly-live-community-2026-12-30",       # uppercase
    "weekly_live_community-2026-12-30",       # underscore
    "weekly-live-community-2026-02-30",       # not a real date
    "weekly-live-community-2026-1-30",        # not ISO
    "weekly-live-community",                  # no date
    "2026-12-30",                             # nothing before the date
    "-2026-12-30",
    "weekly-live-community-2026-12-30-extra", # date not at the end
    "weekly-live-community-2026-12-30%0A",    # trailing newline
    "weekly-live-community-2026-12-3%D9%A0",  # a non-ASCII digit
    "weekly live-2026-12-30",
    "",
    "a" * 70 + "-2026-12-30",                 # 81 characters
])
def test_a_bad_campaign_id_is_a_400(client, bad):
    assert _get(client, f"campaign_id={bad}").status_code == 400


def test_eighty_characters_is_allowed(client):
    cid = "a" * 69 + "-2026-12-30"
    assert len(cid) == 80
    assert _get(client, f"campaign_id={cid}").status_code == 200


def test_date_must_match_the_campaign_ids_date(client):
    assert _get(client, f"campaign_id={MASTER}&date=2026-12-23").status_code == 400
    r = _get(client, f"campaign_id={MASTER}&date={DAY}")
    assert r.status_code == 200 and r.get_json()["recipients"] == 2


def test_campaign_id_and_all_together_is_a_400(client):
    assert _get(client, f"campaign_id={MASTER}&date={DAY}&all=1").status_code == 400


# ── 3. ?date&all=1 ──────────────────────────────────────────────────────────

def test_all_lists_every_campaign_on_the_date(client):
    body = _get(client, f"date={DAY}&all=1").get_json()
    assert body["ok"] is True and body["date"] == DAY
    by = {c["campaign_id"]: c for c in body["campaigns"]}
    assert set(by) == {COMMUNITY, MASTER, CLAIM_ONLY}
    assert by[MASTER]["recipients"] == 2 and by[MASTER]["recorded"] is True
    assert by[COMMUNITY]["reached"] == 1 and by[COMMUNITY]["run"]["transport"] == "ses"
    # A day claim is evidence: the sender claims a person before mailing them.
    assert by[CLAIM_ONLY]["recorded"] is True and by[CLAIM_ONLY]["claims"] == 1
    assert by[CLAIM_ONLY]["recipients"] == 0 and by[CLAIM_ONLY]["run"] is None
    assert "@" not in str(body)
    one = dict(by[COMMUNITY])
    one.pop("recorded")
    one.pop("claims")
    assert one == _get(client, f"date={DAY}").get_json()


def test_all_with_rows(client):
    body = _get(client, f"date={DAY}&all=1&rows=1").get_json()
    by = {c["campaign_id"]: c for c in body["campaigns"]}
    assert len(by[COMMUNITY]["rows"]) == 3 and len(by[MASTER]["rows"]) == 2
    assert by[CLAIM_ONLY]["rows"] == []


def test_all_on_an_empty_date_is_an_empty_list(client):
    body = _get(client, "date=2027-03-03&all=1").get_json()
    assert body == {"ok": True, "date": "2027-03-03", "campaigns": []}


def test_all_finds_a_run_with_no_rows(client, tmp_path):
    import app as appmod
    cx = sqlite3.connect(appmod.LOG_DB)
    cx.execute("INSERT INTO weekly_live_invitation_runs (campaign_id,target_date,status) "
               "VALUES ('weekly-live-runonly-2027-01-13','2027-01-13','started')")
    cx.commit()
    cx.close()
    body = _get(client, "date=2027-01-13&all=1").get_json()
    assert [c["campaign_id"] for c in body["campaigns"]] == [
        "weekly-live-runonly-2027-01-13"]
    assert body["campaigns"][0]["recorded"] is True


def test_all_needs_a_valid_date(client):
    assert _get(client, "all=1").status_code == 400
    assert _get(client, "date=2026-13-01&all=1").status_code == 400


def test_a_claim_only_campaign_id_is_recorded(client):
    body = _get(client, f"campaign_id={CLAIM_ONLY}").get_json()
    assert (body["claims"], body["recipients"], body["recorded"]) == (1, 0, True)


def test_claims_count_only_that_campaign(client):
    import app as appmod
    cx = sqlite3.connect(appmod.LOG_DB)
    cx.execute("INSERT INTO weekly_live_invitation_day_claims VALUES (?,?,?,?)",
               (DAY, "m.one@example.com", MASTER, "t"))
    cx.execute("INSERT INTO weekly_live_invitation_day_claims VALUES (?,?,?,?)",
               (DAY, "m.two@example.com", MASTER, "t"))
    cx.commit()
    cx.close()
    by = {c["campaign_id"]: c for c in _get(client, f"date={DAY}&all=1").get_json()["campaigns"]}
    assert (by[MASTER]["claims"], by[CLAIM_ONLY]["claims"], by[COMMUNITY]["claims"]) == (2, 1, 0)


# ── one read snapshot ───────────────────────────────────────────────────────

@pytest.mark.parametrize("query", [f"date={DAY}&all=1", f"campaign_id={MASTER}"])
def test_the_reads_share_one_snapshot(client, monkeypatch, query):
    """The first statement opens the snapshot and every read runs inside it."""
    import app as appmod
    real = appmod.db.connect
    seen = []

    def traced(*a, **k):
        cx = real(*a, **k)
        cx.set_trace_callback(lambda sql: seen.append((sql, cx.in_transaction)))
        return cx
    monkeypatch.setattr(appmod.db, "connect", traced)
    assert _get(client, query).status_code == 200
    assert seen[0][0] == "BEGIN"
    selects = [inside for sql, inside in seen if sql.lstrip().upper().startswith("SELECT")]
    assert len(selects) >= 3 and all(selects)


# ── 5. a database error is a 500, from real failing SQL ─────────────────────

def _drop(table):
    import app as appmod
    cx = sqlite3.connect(appmod.LOG_DB)
    cx.execute(f"ALTER TABLE {table} RENAME TO {table}_gone")
    cx.commit()
    left = {r[0] for r in cx.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    cx.close()
    assert table not in left and f"{table}_gone" in left     # the rename really landed


@pytest.mark.parametrize("table", ["weekly_live_invitation_runs",
                                   "weekly_live_invitation_recipients",
                                   "weekly_live_invitation_day_claims"])
@pytest.mark.parametrize("query", [f"campaign_id={MASTER}", f"date={DAY}&all=1",
                                   f"date={DAY}&all=1&rows=1"])
def test_a_missing_table_is_a_500_never_an_empty_record(client, monkeypatch, table, query):
    """What production does with the error. 169 test files that run earlier in the full
    suite set app.config["TESTING"] = True and never restore it. In testing mode Flask
    re-raises instead of answering 500, so this pins both switches off for itself."""
    import app as appmod
    monkeypatch.setitem(appmod.app.config, "TESTING", False)
    monkeypatch.setitem(appmod.app.config, "PROPAGATE_EXCEPTIONS", False)
    _drop(table)
    r = _get(client, query)
    assert r.status_code == 500
    assert b"campaign" not in r.data        # Flask's error page, not a record
    still = sqlite3.connect(appmod.LOG_DB)
    try:                                    # the route created nothing on its read path
        names = {n for (n,) in still.execute("SELECT name FROM sqlite_master")}
    finally:
        still.close()
    assert table not in names
