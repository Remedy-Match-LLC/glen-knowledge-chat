"""The public finder hides a certification-track practitioner's raw email/phone
by default (contact is via the inquiry form). A practitioner who opts in
(show_contact=true) has email/phone published. Website + cert level always stay;
non-cert rows are unchanged. The internal show_contact flag is stripped from the
payload."""
import pytest


@pytest.fixture
def client(monkeypatch):
    import app as appmod

    monkeypatch.setattr(appmod.pf_geocode, "geocode_place",
                        lambda place, country=None: (30.0, -97.0))

    rows = [
        {"id": "1", "name": "Cert Student", "tier": "panel_in_cert",
         "email": "cert@personal.com", "phone": "555-111-2222",
         "website": "https://linkedin.com/in/certstudent",
         "modules_completed": 0, "show_contact": False,
         "city": "Austin", "state": "TX"},
        {"id": "2", "name": "Certified Pro", "tier": "panel_certified",
         "email": "pro@personal.com", "phone": "555-333-4444",
         "website": "", "modules_completed": 7, "show_contact": True,
         "city": "Mesa", "state": "AZ"},
        {"id": "3", "name": "Directory Org", "tier": "org_member",
         "email": "org@clinic.com", "phone": "555-999-0000",
         "website": "https://clinic.com", "modules_completed": None,
         "city": "Austin", "state": "TX"},
    ]
    rows.append({"id": "4", "name": "Licensed Signup", "tier": "org_member",
                 "email": "lic@personal.com", "phone": "555-777-8888",
                 "website": "https://lic.com", "show_contact": False,
                 "city": "Austin", "state": "TX"})
    rows.append({"id": "5", "name": "Licensed Opted In", "tier": "org_member",
                 "email": "in@personal.com", "phone": "555-121-3434",
                 "website": "", "show_contact": True,
                 "city": "Austin", "state": "TX"})
    monkeypatch.setattr(appmod.pf_db, "run_search", lambda **kw: [dict(r) for r in rows])
    # ids 4 and 5 signed up through the portal; 3 is a scraped directory row.
    monkeypatch.setattr(appmod, "_pf_directory_ids",
                        lambda ids: {i for i in map(str, ids) if i in ("3",)})

    appmod.app.config["TESTING"] = True
    return appmod.app.test_client()


def test_cert_row_without_optin_redacts_keeps_website_and_level(client):
    r = client.get("/api/practitioner-finder/search?location=Austin&country=US")
    assert r.status_code == 200
    by_name = {p["name"]: p for p in r.get_json()["practitioners"]}

    cert = by_name["Cert Student"]
    assert cert["email"] is None and cert["phone"] is None      # redacted (no opt-in)
    assert cert["website"] == "https://linkedin.com/in/certstudent"  # kept
    assert cert["modules_completed"] == 0                        # level kept
    assert "show_contact" not in cert                            # internal flag stripped


def test_cert_row_with_optin_shows_contact(client):
    r = client.get("/api/practitioner-finder/search?location=Mesa&country=US")
    assert r.status_code == 200
    by_name = {p["name"]: p for p in r.get_json()["practitioners"]}

    certified = by_name["Certified Pro"]
    assert certified["email"] == "pro@personal.com"             # opted in -> shown
    assert certified["phone"] == "555-333-4444"
    assert certified["modules_completed"] == 7
    assert "show_contact" not in certified                      # internal flag stripped


def test_non_cert_row_always_shows_contact(client):
    r = client.get("/api/practitioner-finder/search?location=Austin&country=US")
    assert r.status_code == 200
    by_name = {p["name"]: p for p in r.get_json()["practitioners"]}

    org = by_name["Directory Org"]
    assert org["email"] == "org@clinic.com"
    assert org["phone"] == "555-999-0000"
    assert "show_contact" not in org


def _by_name(client):
    r = client.get("/api/practitioner-finder/search?location=Austin&country=US")
    assert r.status_code == 200
    return {p["name"]: p for p in r.get_json()["practitioners"]}


def test_a_portal_signup_outside_the_cert_tiers_is_masked(client):
    """2026-12-01: a licensed sign-up (org_member) showed email and phone with the
    switch off, though the settings page says they are hidden."""
    lic = _by_name(client)["Licensed Signup"]
    assert lic["email"] is None and lic["phone"] is None
    assert lic["website"] == "https://lic.com"
    assert "show_contact" not in lic


def test_a_portal_signup_who_opted_in_shows_contact(client):
    p = _by_name(client)["Licensed Opted In"]
    assert p["email"] == "in@personal.com" and p["phone"] == "555-121-3434"


def test_a_scraped_directory_row_is_unchanged(client):
    org = _by_name(client)["Directory Org"]
    assert org["email"] == "org@clinic.com" and org["phone"] == "555-999-0000"


def test_an_unconfirmed_row_is_masked(client, monkeypatch):
    """A failed lookup, or a row deleted between search and lookup, returns no
    confirmation. The row is masked: fail closed."""
    import app as appmod
    monkeypatch.setattr(appmod, "_pf_directory_ids", lambda ids: set())
    rows = _by_name(client)
    assert rows["Directory Org"]["email"] is None
    assert rows["Licensed Signup"]["phone"] is None
    assert rows["Certified Pro"]["email"] == "pro@personal.com"   # opted in


def test_the_lookup_fails_closed_when_the_database_fails(monkeypatch):
    import app as appmod
    import db_supabase

    def boom():
        raise RuntimeError("down")
    monkeypatch.setattr(db_supabase, "supabase_cursor", boom)
    assert appmod._pf_directory_ids(["4"]) == set()
    assert appmod._pf_directory_ids([]) == set()


def test_the_lookup_sql_keeps_only_directory_rows_and_uses_the_uuid_index():
    import app as appmod
    sql = appmod._PF_DIRECTORY_IDS_SQL
    for col in ("portal_role", "license_number", "resale_license_number",
                "qualification_completed_at", "wholesale_unlocked_at"):
        assert f"{col} IS NULL" in sql      # a retired portal row stays masked
    assert "id = ANY(%s::uuid[])" in sql and "::text" not in sql


def test_a_successful_lookup_returns_string_ids(monkeypatch):
    """psycopg2 hands back uuid values; the helper must return the same strings the
    search rows carry, or every directory row would be masked."""
    import contextlib
    import uuid
    import app as appmod
    import db_supabase

    d = uuid.UUID("15bdb38b-c3fa-4acc-b8fc-d3a9b54cd931")
    seen = {}

    class Cur:
        def execute(self, sql, params):
            seen["sql"], seen["params"] = sql, params

        def fetchall(self):
            return [{"id": d}]

    monkeypatch.setattr(db_supabase, "supabase_cursor", contextlib.contextmanager(lambda: (yield Cur())))
    got = appmod._pf_directory_ids([str(d), "424cf135-a9ce-425b-a972-6d20138a5faf"])
    assert got == {str(d)}
    assert seen["params"] == ([str(d), "424cf135-a9ce-425b-a972-6d20138a5faf"],)
