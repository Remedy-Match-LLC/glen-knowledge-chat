"""Smoke tests for the local Biofield Analysis viewer (standalone Flask app)."""
import json
import sqlite3

import pytest
from biofield_local_app import create_app
from dashboard.biofield_stress import add_voice_stress, init_stress_tables


@pytest.fixture(autouse=True)
def _species_known(monkeypatch):
    """These tests are about a person's chain. A blank species now asks Glen first
    (2026-10-01), so the client is known to be a person here."""
    import dashboard.biofield_e4l as _be
    monkeypatch.setattr(_be, "species_from_e4l", lambda e4l_db, email: "Human")


@pytest.fixture(autouse=True)
def _no_console_gate(monkeypatch):
    # Functional tests run without the console key (the gate is tested separately).
    monkeypatch.delenv("CONSOLE_SECRET", raising=False)
    # dashboard/__init__.py captures CONSOLE_SECRET at import; reloading
    # app does not reset it, so clear the copy the guard actually reads.
    import dashboard as _d; monkeypatch.setattr(_d, "CONSOLE_SECRET", "", raising=False)


def _seed(db):
    cx = sqlite3.connect(db)
    cx.executescript("""
      CREATE TABLE fmp_snap_clients (id_pk TEXT, email TEXT, name_first TEXT, name_last TEXT);
      CREATE TABLE fmp_snap_client_biofield_test (id_pk TEXT, id_fk_client TEXT, date_test TEXT);
      CREATE TABLE fmp_snap_client_active_main_stress (id_pk TEXT, layer TEXT);
      CREATE TABLE fmp_snap_client_causal_chain
        (id_pk TEXT, id_fk_test TEXT, id_fk_active_stress TEXT, head_chain TEXT, most_affected TEXT);
      CREATE TABLE fmp_snap_client_remedy
        (id_fk_causal_chain TEXT, remedy TEXT, dosage TEXT, frequency TEXT, timing TEXT);
    """)
    cx.execute("INSERT INTO fmp_snap_clients VALUES ('5','lz@x.com','Lewis','Zardo')")
    cx.execute("INSERT INTO fmp_snap_client_biofield_test VALUES ('10','5','2026-06-01')")
    cx.execute("INSERT INTO fmp_snap_client_active_main_stress VALUES ('100','1')")
    cx.execute("INSERT INTO fmp_snap_client_causal_chain VALUES ('200','10','100','Acid','Liver')")
    cx.execute("INSERT INTO fmp_snap_client_remedy VALUES ('200','Sterol Max','3 caps','daily','with food')")
    cx.commit()


def test_console_key_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("CONSOLE_SECRET", "k")
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    assert client.get("/").status_code == 401            # blocked without the key
    # The launcher's ?key= unlocks, then REDIRECTS to strip the key from the URL.
    # Flask's dev server logs full request lines, so leaving the key in the URL
    # wrote Glen's live console secret to disk on every navigation.
    r = client.get("/?key=k")
    assert r.status_code == 302, r.status_code
    assert "key=" not in r.headers.get("Location", "")
    assert "rm_biofield_key" in r.headers.get("Set-Cookie", "")
    client.set_cookie("rm_biofield_key", "k")
    assert client.get("/").status_code == 200            # the cookie carries it


def test_index_works_without_snapshot(tmp_path):
    # fresh machine: no fmp_snap_* tables -> home page still renders (no 500)
    db = str(tmp_path / "chat_log.db")
    r = create_app(db).test_client().get("/")
    assert r.status_code == 200


def test_index_lists_tests(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    r = client.get("/")
    assert r.status_code == 200
    assert b"Lewis Zardo" in r.data and b"/test/10" in r.data


def test_client_photo_framing_returns_saved_face_focus(tmp_path):
    from dashboard import client_photos
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        client_photos.put(cx, "pam@example.com", b"portrait", "image/jpeg")
        client_photos.set_framing(cx, "pam@example.com", 51, 27, 1.2)
    r = create_app(db).test_client().get("/client-photo-framing/pam@example.com")
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "focus_x": 51.0, "focus_y": 27.0, "zoom": 1.2}


def test_client_photo_pulls_portal_image_and_framing_into_local_store(tmp_path):
    from dashboard import client_photos
    db = str(tmp_path / "chat_log.db")
    calls = []
    def fetch(email):
        calls.append(email)
        return {"blob": b"new-portal-photo", "content_type": "image/webp",
                "source": "portal-self", "focus_x": 47, "focus_y": 29, "zoom": 1.8}
    client = create_app(db, fetch_client_photo=fetch).test_client()

    framing = client.get("/client-photo-framing/pam@example.com").get_json()
    photo = client.get("/client-photo/pam@example.com")

    assert framing == {"ok": True, "focus_x": 47.0, "focus_y": 29.0, "zoom": 1.8}
    assert photo.data == b"new-portal-photo" and photo.mimetype == "image/webp"
    assert calls == ["pam@example.com"]  # paired framing/image requests share refresh
    with sqlite3.connect(db) as cx:
        assert client_photos.get(cx, "pam@example.com")["source"] == "portal-self"


def test_view_portal_redirects_to_clients_stable_portal(tmp_path):
    from dashboard.biofield_authoring import init_auth_tables, create_test
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        init_auth_tables(cx)
        tid = create_test(cx, "Jane", "Jane@Example.com", "2026-08-08")
    seen = {}
    def fetch(email, name):
        seen.update(email=email, name=name)
        return "https://illtowell.com/portal/stable-token"
    r = create_app(db, portal_link_fetch=fetch).test_client().get(f"/author/{tid}/view-portal")
    assert r.status_code == 302
    assert r.headers["Location"] == "https://illtowell.com/portal/stable-token"
    assert seen == {"email": "jane@example.com", "name": "Jane"}


def test_report_page_renders(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    r = client.get("/test/10")
    assert r.status_code == 200
    assert b"Sterol Max" in r.data and b"Causal Chain Report" in r.data


def test_notes_save_generate_and_show(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    seen = {}

    def fake(system, user):
        seen["user"] = user
        return "Aloha Lewis,\n\nYour body identified the right starting points."

    client = create_app(db, complete=fake).test_client()
    assert client.post("/test/10/notes", json={"notes": "mercury hx"}).status_code == 200
    assert b"mercury hx" in client.get("/test/10").data            # notes prefilled
    g = client.post("/test/10/generate", json={"notes": "mercury hx"}).get_json()
    assert g["narrative"].startswith("Aloha Lewis")
    assert "mercury hx" in seen["user"]                            # notes reached the model
    assert b"Aloha Lewis" in client.get("/test/10").data           # saved + shown


def test_video_script_generate_and_audio(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)

    def fake_llm(system, user):
        return "Aloha Lewis, here is the short walkthrough."

    def fake_tts(text):
        return b"ID3" + text.encode("utf-8")[:8]   # pretend mp3 bytes

    client = create_app(db, complete=fake_llm, tts=fake_tts).test_client()
    g = client.post("/test/10/video-generate", json={"notes": ""}).get_json()
    assert g["script"].startswith("Aloha Lewis")
    assert b"short walkthrough" in client.get("/test/10").data       # saved + shown
    a = client.post("/test/10/audio", json={}).get_json()
    assert a["url"] == "/audio/test_10.mp3" and a["bytes"] > 0
    served = client.get("/audio/test_10.mp3")
    assert served.status_code == 200 and served.data.startswith(b"ID3")


def test_authoring_flow(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    r = client.post("/author/new")
    assert r.status_code in (302, 308)
    tid = r.headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    assert tid.startswith("a")
    assert client.get("/author/" + tid).status_code == 200
    assert client.post("/author/" + tid + "/header",
                       json={"name": "Jane Doe", "email": "j@x.com", "date": "2026-06-23"}
                       ).status_code == 200
    rid = client.post("/author/" + tid + "/row",
                      json={"layer": "1", "head": "Acid", "most_affected": "Liver",
                            "remedy": "Sterol Max", "dosage": "3 caps",
                            "frequency": "daily", "timing": "with food"}).get_json()["rid"]
    rep = client.get("/test/" + tid)
    assert rep.status_code == 200 and b"Sterol Max" in rep.data and b"Jane Doe" in rep.data
    assert client.post(f"/author/{tid}/row/{rid}", json={"remedy": "Sterol Max XR"}).status_code == 200
    assert b"Sterol Max XR" in client.get("/test/" + tid).data
    assert client.post(f"/author/{tid}/row/{rid}", json={"schedule_slots": [
        "Mid-morning", "Mid-afternoon", "Bedtime"
    ]}).status_code == 200
    assert client.post(f"/author/{tid}/row/{rid}", json={
        "dosage": "1 capsule", "frequency": "twice a day", "timing": "between meals",
        "reset_schedule_from_dosing": True,
    }).status_code == 200
    refreshed = client.get("/test/" + tid).data
    assert b"1 capsule" in refreshed and b"between meals" in refreshed
    assert b"Mid-morning" in refreshed and b"Mid-afternoon" in refreshed
    with sqlite3.connect(db) as cx:
        assert cx.execute("SELECT schedule_slot FROM biofield_auth_chain WHERE id=?",
                          (rid,)).fetchone()[0] == ""
    assert client.post(f"/author/{tid}/row/{rid}/delete", json={}).status_code == 200
    author = client.get("/author/" + tid).data
    assert b"Acid" in author and b"Liver" in author
    assert b"Sterol Max XR" not in author
    cat = client.get("/api/catalog?q=x")
    assert cat.status_code == 200 and "catalog" in cat.get_json()


def test_new_test_header_creates_biofield_fee_line_once(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    calls = []
    client = create_app(
        db,
        invoice_latest=lambda email: {"ok": False},
        invoice_paid_check=lambda email: {"paid": False},
        invoice_create=lambda customer, lines, **kwargs:
            calls.append((customer, lines)) or {"ok": True, "order_id": 41},
    ).test_client()
    tid = client.post("/author/new").headers["Location"].rsplit("/", 1)[-1]
    payload = {"name": "New Client", "email": "new@x.com", "date": "2026-08-12"}
    first = client.post(f"/author/{tid}/header", json=payload).get_json()
    assert first["invoice"]["ok"] is True
    assert calls[0][1] == [{"slug": "biofield-analysis", "qty": 1}]


def test_new_test_header_uses_pending_prepayment_without_new_fee(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    calls = []
    client = create_app(
        db,
        invoice_latest=lambda email: {"ok": False},
        invoice_paid_check=lambda email: {"paid": True, "order_id": 37},
        invoice_create=lambda *args, **kwargs: calls.append(args),
    ).test_client()
    tid = client.post("/author/new").headers["Location"].rsplit("/", 1)[-1]
    out = client.post(f"/author/{tid}/header", json={
        "name": "Prepaid", "email": "prepaid@x.com", "date": "2026-08-12"}).get_json()
    assert out["invoice"] == {"ok": True, "order_id": 37, "reason": "prepaid"}
    assert calls == []


def test_deepgram_token_endpoint(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db, deepgram_token=lambda: "tok-123").test_client()
    r = client.get("/api/deepgram-token")
    assert r.status_code == 200 and r.get_json()["key"] == "tok-123"


def test_session_transcript_saves_to_notes(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    tid = client.post("/author/new").headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    r = client.post(f"/author/{tid}/session", json={"transcript": "BSI 21 phase 2 toxicity"})
    assert r.status_code == 200 and r.get_json()["ok"]
    assert b"BSI 21 phase 2 toxicity" in client.get("/test/" + tid).data  # -> notes -> narrative


def test_interpret_fills_chain_rows_from_transcript(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)

    def fake(system, user):
        return json.dumps({"header": "BSI 21x1/1x1; phase 2 toxicity", "layers": [
            {"layer": 1, "head": "Large Intestine Meridian",
             "most_affected": "Large Intestine Meridian", "remedy": "Microbiome"},
            {"layer": 2, "head": "Toxicity", "most_affected": "Toxicity",
             "remedy": "Neuro-Magnesium"}]})

    client = create_app(db, interpret_complete=fake).test_client()
    tid = client.post("/author/new").headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    client.post(f"/author/{tid}/session", json={"transcript": "large intestine meridian head and tail balanced by microbiome"})
    r = client.post(f"/author/{tid}/interpret", json={}).get_json()
    assert r["added"] == 2
    report = client.get("/test/" + tid).data
    assert b"Microbiome" in report and b"Neuro-Magnesium" in report
    assert b"Large Intestine Meridian" in report


def test_delete_confirm_and_unconfirmed_from_interpret(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)

    def fake(system, user):
        return json.dumps({"layers": [
            {"layer": 1, "head": "Acid", "most_affected": "Liver", "remedy": "Sterol Max"}]})

    client = create_app(db, interpret_complete=fake).test_client()
    tid = client.post("/author/new").headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    client.post(f"/author/{tid}/session", json={"transcript": "acid balanced by sterol max"})
    client.post(f"/author/{tid}/interpret", json={})
    assert b"rline unconf" in client.get("/author/" + tid).data        # voice rows highlighted
    assert client.post(f"/author/{tid}/confirm-all", json={}).status_code == 200
    assert b"rline unconf" not in client.get("/author/" + tid).data    # confirmed -> no highlight
    assert client.post(f"/author/{tid}/delete", json={}).status_code == 200
    assert ("/author/" + tid).encode() not in client.get("/").data     # gone from the list


def test_depth_match_flagged_in_report(tmp_path):
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    tid = client.post("/author/new").headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    rid = client.post(f"/author/{tid}/row",
                      json={"layer": "1", "head": "Mercury", "most_affected": "Brain",
                            "remedy": "Gut Binder", "dosage": "1", "frequency": "daily",
                            "timing": "with food"}).get_json()["rid"]
    # 1 = nucleus (deep), 5 = gut (shallow): Glen, 14 November 2026.
    client.post(f"/author/{tid}/depth", json={"rid": rid, "side": "stress", "rank": 1})
    client.post(f"/author/{tid}/depth", json={"rid": rid, "side": "remedy", "rank": 5})
    assert b"may not reach" in client.get("/test/" + tid).data
    # Depth selects are present per remedy line (hidden by default, shown via toggle).
    ed = client.get("/author/" + tid)
    assert b"Nucleoplasm" in ed.data and b"class=dcol" in ed.data and b"depthbtn" in ed.data


def test_report_view_shows_voice_stress_balanced_via_head_match(tmp_path):
    """Regression: report route must pass chain_rows (not bare remedy names) to
    list_stresses so the label-match path (head -> label) fires for voice stresses.
    Before the fix the voice stress appeared Active in the printed report even though
    the author/edit view correctly showed it Balanced."""
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db).test_client()
    # create an authored test with a chain row whose head matches a voice stress label
    tid = client.post("/author/new").headers["Location"].rstrip("/").rsplit("/", 1)[-1]
    client.post(f"/author/{tid}/row",
                json={"layer": "1", "head": "Acid", "most_affected": "Liver",
                      "remedy": "Sterol Max", "dosage": "3 caps",
                      "frequency": "daily", "timing": "with food"})
    # add a voice stress whose label matches the chain row head ("Acid")
    cx = sqlite3.connect(db)
    init_stress_tables(cx)
    add_voice_stress(cx, tid, "Acid")
    cx.close()
    # the report view must show the voice stress in the "Stresses balanced" section
    html = client.get("/test/" + tid).data.decode()
    assert "Stresses balanced" in html
    assert "Acid" in html.split("Stresses balanced")[1]


def test_add_one_from_remedy_set_sets_driver_head_full_tail_name_and_dosing(tmp_path):
    # Adding a remedy from the Minimal Remedy Set as a new layer must:
    #  - set the HEAD to a single functional term (the root 'Driver'-level stressor
    #    among those covered), while the TAIL keeps the full covered-stressor list,
    #  - store the CANONICAL catalog name (the set/coverage map holds a lowercased
    #    synthesis name like 'heart health' -> must become 'Heart Health'), and
    #  - auto-fill dosing from the FF, like scan-imported layers.
    from dashboard.biofield_authoring import init_auth_tables, create_test
    from dashboard import biofield_stress as st
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    cx.execute("CREATE TABLE fmp_snap_products(id_pk TEXT,product_name TEXT,dosage TEXT,dosage_freq TEXT,dosage_timing TEXT)")
    cx.execute("INSERT INTO fmp_snap_products VALUES('1','Heart Health','1 capsule','daily','between meals')")
    tid = create_test(cx, "Test Pt", "t@x.com", "2026-07-08")   # -> "a1"
    tnum = tid.lstrip("a")
    st.seed_from_scan(cx, tnum,
                      [{"code": "ED5", "name": "Circulation Driver"},
                       {"code": "EI2", "name": "Heart – Lung Integrator"}],
                      {"heart health": ["ED5", "EI2"]})         # coverage keyed by the lowercased name
    st.save_remedy_set(cx, tnum, ["heart health"])
    cx.commit()
    client = create_app(db).test_client()
    r = client.post("/author/%s/remedy-set/add-one" % tid, json={"remedy": "heart health"})
    assert r.status_code == 200 and r.get_json()["added"] == 1
    head, tail, remedy, dosage, freq, timing = cx.execute(
        "SELECT head, most_affected, remedy, dosage, frequency, timing "
        "FROM biofield_auth_chain WHERE test_id=? AND layer=1", (int(tnum),)).fetchone()
    cx.close()
    assert head == "Circulation Driver"                        # single root driver stressor
    assert set(tail.split(", ")) == {"Circulation Driver", "Heart – Lung Integrator"}  # full list
    assert (remedy, dosage, freq, timing) == ("Heart Health", "1 capsule", "daily", "between meals")


def test_invoice_route_returns_order_id_and_links(tmp_path):
    # Slice 1 of the invoice-access panel: /author/<id>/invoice returns order_id +
    # print_url (the /invoice/<token> view/print/PDF link) so the panel can offer
    # Open-invoice and Edit-in-Orders actions.
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support", "1 cap", "daily", "with food")
    cx.commit()

    def fake_catalog():
        return [{"name": "Liver Support", "slug": "liver-support"}]

    def fake_create(customer, lines, replace_open=False, invoice_note=None,
                    idempotency_key=""):
        return {"ok": True, "order_id": 42, "external_ref": "ER42", "total_cents": 30000,
                "accepted_slugs": [l["slug"] for l in lines]}

    def fake_link(order_id):
        return {"ok": True, "print_url": "https://illtowell.com/invoice/tok123?print=1"}

    client = create_app(db, invoice_fetch_catalog=fake_catalog,
                        invoice_create=fake_create, invoice_link=fake_link).test_client()
    j = client.post("/author/%s/invoice" % tid, json={}).get_json()
    assert j["ok"] is True
    assert j["order_id"] == 42
    assert j["print_url"] == "https://illtowell.com/invoice/tok123?print=1"
    assert "orders_url" in j                              # present (empty without CONSOLE_SECRET)


def test_reraise_invoice_preserves_manual_lines(tmp_path):
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support",
                  "1 cap", "daily", "with food")
    cx.commit()
    captured = {}

    def fake_create(customer, lines, replace_open=False, invoice_note=None,
                    update_order_id=None, idempotency_key=""):
        captured.update(lines=lines, replace_open=replace_open,
                        update_order_id=update_order_id)
        return {"ok": True, "order_id": 43, "total_cents": 10000}

    latest = lambda email: {
        "ok": True, "order_id": 42, "status": "proposed", "pay_status": "unpaid",
        "portal_published": False,
        "items": [
            {"slug": "old-remedy", "qty": 1, "source": "biofield"},
            {"slug": "owner-added", "qty": 2, "source": "self"},
        ],
    }
    client = create_app(
        db,
        invoice_fetch_catalog=lambda: [
            {"name": "Liver Support", "slug": "liver-support"},
            {"name": "Owner Added", "slug": "owner-added"},
        ],
        invoice_create=fake_create,
        invoice_link=lambda oid: {"ok": True, "print_url": "x"},
        invoice_latest=latest,
    ).test_client()
    assert client.post("/author/%s/invoice" % tid, json={}).get_json()["ok"]
    assert captured["update_order_id"] == 42
    assert {"slug": "owner-added", "qty": 2, "source": "self"} in captured["lines"]
    assert not any(line["slug"] == "old-remedy" for line in captured["lines"])


def test_default_orders_link():
    import importlib
    from dashboard import biofield_invoice as bi
    import os
    old = {k: os.environ.get(k) for k in ("CONSOLE_SECRET", "PUBLIC_BASE_URL")}
    try:
        os.environ["CONSOLE_SECRET"] = "sekret key"
        os.environ["PUBLIC_BASE_URL"] = "https://illtowell.com/"
        url = bi.default_orders_link(42)
        assert url == "https://illtowell.com/console/orders?order=42&key=sekret%20key"
        assert bi.default_orders_link(None) == ""
        os.environ.pop("CONSOLE_SECRET")
        assert bi.default_orders_link(42) == ""           # unconfigured -> empty
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_per_client_tabs_and_invoice_view_page(tmp_path):
    # The per-client tab strip (Edit / Report / Invoice / Portal) appears on the
    # editor and report pages, and the Invoice tab has its own page hosting the
    # fee/invoice panel.
    from dashboard.biofield_authoring import init_auth_tables, create_test
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Bob", "bob@x.com", "2026-07-08")
    cx.commit()
    client = create_app(db).test_client()

    ed = client.get("/author/" + tid).data.decode()
    assert ("/author/" + tid + "/invoice-view") in ed       # Invoice tab target
    for lbl in (">Edit<", ">Report<", ">Invoice<", ">View Client Portal<", ">Edit Portal<"):
        assert lbl in ed

    rep = client.get("/test/" + tid).data.decode()
    assert ("/author/" + tid + "/invoice-view") in rep      # tabs on the report page too

    inv = client.get("/author/" + tid + "/invoice-view")
    assert inv.status_code == 200
    body = inv.data.decode()
    assert "wfnav" in body                                   # per-client tab strip present
    assert ("Invoice &mdash; Bob" in body or "Invoice — Bob" in body)  # invoice page heading
    assert "feepanel" in body                                # hosts the fee/invoice panel


def test_invoice_publish_route_requires_order_id(tmp_path):
    # The local Publish button posts {order_id}; the route validates + delegates to
    # the prod publish endpoint. Without an order_id it 400s; with no console config
    # the delegated call reports unavailable (never crashes).
    from dashboard.biofield_authoring import init_auth_tables, create_test
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
    cx.commit()
    client = create_app(db).test_client()
    r = client.post("/author/%s/invoice/publish" % tid, json={})
    assert r.status_code == 400 and r.get_json()["ok"] is False
    r2 = client.post("/author/%s/invoice/publish" % tid, json={"order_id": 42})
    assert r2.get_json()["ok"] is False        # no CONSOLE_SECRET -> unavailable, not a crash


def test_default_publish_invoice_unconfigured():
    import os
    from dashboard import biofield_invoice as bi
    old = os.environ.pop("CONSOLE_SECRET", None)
    try:
        assert bi.default_publish_invoice(42)["ok"] is False
        assert bi.default_publish_invoice(None)["ok"] is False
    finally:
        if old is not None:
            os.environ["CONSOLE_SECRET"] = old


def test_invoice_view_shows_client_options_reference(tmp_path):
    # Decision #3: the Invoice page also shows a secondary "Client options & pricing"
    # reference card (analysis price data-sourced from fee_state; $300 standard here).
    from dashboard.biofield_authoring import init_auth_tables, create_test
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Ref Pt", "ref@x.com", "2026-07-08")
    cx.commit()
    body = create_app(db).test_client().get("/author/%s/invoice-view" % tid).data.decode()
    assert "Client options &amp; pricing" in body
    assert "$300" in body and "$997" in body          # data-sourced standard + value
    assert "No subscription" in body


def test_build_portal_seed_from_authored_flat_format():
    # Slice 1 (Hand off to Rae): build a portal-seed from the authored chain in the
    # composer's FLAT format (remedy=name string, title=head) — the automation of the
    # by-hand seed-build, so no nested-remedy "[object Object]" and no stale content.
    import sqlite3
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_handoff
    cx = sqlite3.connect(":memory:")
    init_auth_tables(cx)
    tid = create_test(cx, "Bob Ross", "bob@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Liver Meridian", "Liver", "Liver Support", "1 capsule", "daily", "with food")
    add_chain_row(cx, tid, 2, "Mercury", "Brain", "Glutathione Syntropy", "1 capsule", "", "")
    cx.commit()
    slugs = {"Liver Support": "liver-support", "Glutathione Syntropy": "glutathione-syntropy"}
    content = biofield_handoff.build_portal_seed(cx, tid, lambda nm: slugs.get(nm), name="Bob Ross")
    assert content["greeting"].startswith("Aloha Bob")
    L = content["layers"]
    assert [x["remedy"] for x in L] == ["Liver Support", "Glutathione Syntropy"]
    assert L[0]["title"] == "Liver Meridian" and isinstance(L[0]["remedy"], str)   # flat, not object
    assert L[0]["dosing"] == "1 capsule daily with food"
    assert content["reorder_items"] == [
        {"slug": "liver-support", "name": "Liver Support"},
        {"slug": "glutathione-syntropy", "name": "Glutathione Syntropy"}]
    # No BSI spoken for this test -> the seed carries no terrain reading.
    assert content["phase"] is None and content["location"] == ""


def test_build_portal_seed_carries_terrain_reading():
    import sqlite3
    from dashboard.biofield_authoring import (
        init_auth_tables, create_test, add_chain_row, update_terrain)
    from dashboard import biofield_handoff
    cx = sqlite3.connect(":memory:")
    init_auth_tables(cx)
    tid = create_test(cx, "Bob Ross", "bob@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Liver Meridian", "Liver", "Liver Support", "1 capsule", "daily", "with food")
    update_terrain(cx, tid, phase=4, location="Toxicity")
    cx.commit()
    content = biofield_handoff.build_portal_seed(cx, tid, lambda nm: None, name="Bob Ross")
    assert content["phase"] == 4 and content["location"] == "Toxicity"


def test_handoff_route_graceful(tmp_path):
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support", "1 cap", "daily", "")
    cx.commit()
    client = create_app(db, invoice_fetch_catalog=lambda: [{"name": "Liver Support", "slug": "liver-support"}]).test_client()
    j = client.post("/author/%s/handoff" % tid, json={}).get_json()
    assert j["ok"] is False        # no CONSOLE_SECRET in test -> push reports failure, no crash
    # a test with no authored layers -> 400 before any push
    tid2 = create_test(cx, "Empty", "empty@x.com", "2026-07-08"); cx.commit()
    r2 = client.post("/author/%s/handoff" % tid2, json={})
    assert r2.status_code == 400


def test_report_remedies_for_invoice_qty():
    # qty = the line's Bottles field, default 1 (Glen 2026-09-25). Liver Support at
    # twice a day used to bill 2 from the 30-day rule; it now bills 1 unless set.
    from dashboard import biofield_handoff, biofield_invoice
    cx = sqlite3.connect(":memory:")
    cx.execute("CREATE TABLE fmp_snap_products (product_name TEXT, doses_per_bottle INTEGER)")
    cx.execute("INSERT INTO fmp_snap_products VALUES ('Liver Support', 30)")  # 2/day*30/30 = 2
    cx.commit()
    # sqlite in-memory can't be reopened by path; use a temp file instead
    import tempfile, os
    fd, path = tempfile.mkstemp(suffix=".db"); os.close(fd)
    dcx = sqlite3.connect(path)
    dcx.execute("CREATE TABLE fmp_snap_products (product_name TEXT, doses_per_bottle INTEGER)")
    dcx.execute("INSERT INTO fmp_snap_products VALUES ('Liver Support', 30)")
    dcx.commit(); dcx.close()
    rep = {"layers": [
        {"remedy": "Liver Support", "frequency": "twice a day"},   # was 2; now 1
        {"remedy": "Brain Cleanse", "frequency": "daily", "bottles": 3},  # set: 3
        {"remedy": "Infoceutical X", "frequency": "daily"},        # no FMP row -> qty 1
        {"remedy": "", "frequency": "daily"},                      # skipped (no name)
    ]}
    out = biofield_handoff.report_remedies_for_invoice(path, rep, biofield_invoice.bottles_needed)
    os.unlink(path)
    assert out == [{"name": "Liver Support", "qty": 1}, {"name": "Brain Cleanse", "qty": 3},
                   {"name": "Infoceutical X", "qty": 1}]


def test_build_invoice_lines_include_fee_false():
    # A client who already PAID the analysis: invoice remedies only (no fee line).
    from dashboard import biofield_invoice
    cat = [{"name": "Liver Support", "slug": "liver-support"}]
    built = biofield_invoice.build_invoice_lines(
        {"email": "x@x.com"}, [{"name": "Liver Support", "qty": 2}], cat, include_fee=False)
    # source='biofield' is load-bearing, not decoration: merge_manual_invoice_lines
    # keys off it to tell authored-analysis remedies from invoice-editor additions,
    # so assert it rather than loosening the comparison.
    assert built["lines"] == [
        {"slug": "liver-support", "qty": 2, "source": "biofield"}]     # no biofield-analysis
    # no remedies + no fee -> empty (caller skips the raise)
    assert biofield_invoice.build_invoice_lines({}, [], cat, include_fee=False)["lines"] == []


def test_handoff_skips_raise_when_analysis_paid(tmp_path, monkeypatch):
    # Pre-paid analysis, no remedies (like Steve Fox): handoff pushes the analysis but
    # raises NO invoice, reporting already_paid + the paid order id.
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_invoice
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Steve Fox", "sf@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support", "1 cap", "daily", "")
    cx.commit()
    monkeypatch.setattr(biofield_invoice, "default_handoff_push", lambda *a, **k: {"ok": True})
    created_calls = []
    client = create_app(
        db,
        invoice_fetch_catalog=lambda: [],   # remedy doesn't resolve -> skipped, like Steve's $300-only
        invoice_create=lambda c, lines, replace_open=False, invoice_note=None,
                               idempotency_key="": created_calls.append(lines) or {"ok": True, "order_id": 9},
        invoice_paid_check=lambda email: {"paid": True, "order_id": 37},
    ).test_client()
    j = client.post("/author/%s/handoff" % tid, json={}).get_json()
    assert j["ok"] is True
    assert j["invoice"]["ok"] is False and j["invoice"]["already_paid"] is True
    assert j["invoice"]["order_id"] == 37
    assert created_calls == []        # no order raised for a paid analysis-only intake


def test_handoff_raises_remedies_only_when_paid(tmp_path, monkeypatch):
    # Pre-paid analysis WITH remedies: raise a remedy-only invoice (fee line dropped).
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_invoice
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    cx.execute("CREATE TABLE fmp_snap_products (product_name TEXT, doses_per_bottle INTEGER)")
    tid = create_test(cx, "Paid Pat", "pp@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support", "1 cap", "daily", "")
    cx.commit()
    monkeypatch.setattr(biofield_invoice, "default_handoff_push", lambda *a, **k: {"ok": True})
    captured = {}
    client = create_app(
        db,
        invoice_fetch_catalog=lambda: [{"name": "Liver Support", "slug": "liver-support"}],
        invoice_create=lambda c, lines, replace_open=False, invoice_note=None,
                               idempotency_key="": captured.update(lines=lines) or {"ok": True, "order_id": 5, "total_cents": 3000},
        invoice_paid_check=lambda email: {"paid": True, "order_id": 37},
    ).test_client()
    j = client.post("/author/%s/handoff" % tid, json={}).get_json()
    assert j["invoice"]["ok"] is True and j["invoice"]["already_paid"] is True
    slugs = [l["slug"] for l in captured["lines"]]
    assert "biofield-analysis" not in slugs and "liver-support" in slugs   # fee dropped


def test_handoff_route_raises_invoice(tmp_path, monkeypatch):
    # With the portal push succeeding, the handoff ALSO raises the invoice (proposed
    # order) from the authored remedies + the Biofield Analysis fee.
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_invoice
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    cx.execute("CREATE TABLE fmp_snap_products (product_name TEXT, doses_per_bottle INTEGER)")
    cx.execute("INSERT INTO fmp_snap_products VALUES ('Liver Support', 30)")
    tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support", "1 cap", "twice a day", "")
    cx.commit()
    # portal push succeeds (bypass prod); capture the order lines the raise sends
    monkeypatch.setattr(biofield_invoice, "default_handoff_push", lambda *a, **k: {"ok": True})
    captured = {}
    def fake_create(cust, lines, replace_open=False, invoice_note=None,
                    idempotency_key=""):
        captured["lines"] = lines
        return {"ok": True, "order_id": 77, "total_cents": 130000, "external_ref": "INH-x"}
    client = create_app(
        db,
        invoice_fetch_catalog=lambda: [{"name": "Liver Support", "slug": "liver-support"}],
        invoice_create=fake_create,
        invoice_latest=lambda email: {"ok": False},     # never reach prod from a test
    ).test_client()
    j = client.post("/author/%s/handoff" % tid, json={}).get_json()
    assert j["ok"] is True
    assert j["invoice"]["ok"] is True and j["invoice"]["order_id"] == 77
    slugs = [l["slug"] for l in captured["lines"]]
    assert slugs[0] == "biofield-analysis"           # fee always first
    # 1 bottle unless the line sets more (Glen 2026-09-25), carrying the authored-
    # analysis provenance through order creation (see build_invoice_lines).
    assert {"slug": "liver-support", "qty": 1,
            "source": "biofield"} in captured["lines"]


def test_delete_only_remedy_can_remove_entire_layer(tmp_path):
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        init_auth_tables(cx)
        tid = create_test(cx, "Pt", "pt@x.com", "2026-08-04")
        rid = add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support")
    client = create_app(db).test_client()

    response = client.post(f"/author/{tid}/row/{rid}/delete",
                           json={"remove_layer": True, "layer_rids": [rid]})

    assert response.get_json()["ok"] is True
    with sqlite3.connect(db) as cx:
        assert cx.execute("SELECT 1 FROM biofield_auth_chain WHERE id=?", (rid,)).fetchone() is None


def test_delete_layer_returns_covered_stress_to_unbalanced(tmp_path):
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_stress as st
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        init_auth_tables(cx)
        tid = create_test(cx, "Pt", "pt@x.com", "2026-08-04")
        rid = add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support")
        st.add_stress(cx, tid, "Loose ends", source="scan", balance="required")
        sid = cx.execute("SELECT id FROM biofield_auth_stress WHERE test_id=?", (int(tid[1:]),)).fetchone()[0]
        assert st.cover_stress(cx, tid, sid, [rid]) == "loose ends"
    client = create_app(db).test_client()

    response = client.post(f"/author/{tid}/row/{rid}/delete",
                           json={"remove_layer": True, "layer_rids": [rid]})

    assert response.get_json()["ok"] is True
    with sqlite3.connect(db) as cx:
        data = st.list_stresses(cx, tid, [])
        assert {s["code"] for s in data["active"]} == {"loose ends"}
        assert {s["code"] for s in data["unassigned"]} == {"loose ends"}
        assert cx.execute("SELECT 1 FROM biofield_auth_remedy_coverage WHERE test_id=?",
                          (int(tid[1:]),)).fetchone() is None


def test_delete_layer_keeps_coverage_when_remedy_exists_on_another_layer(tmp_path):
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_stress as st
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        init_auth_tables(cx)
        tid = create_test(cx, "Pt", "pt@x.com", "2026-08-04")
        rid1 = add_chain_row(cx, tid, 1, "Head one", "", "Liver Support")
        rid2 = add_chain_row(cx, tid, 2, "Head two", "", "Liver Support")
        st.add_stress(cx, tid, "Loose ends", source="scan", balance="required")
        sid = cx.execute("SELECT id FROM biofield_auth_stress WHERE test_id=?", (int(tid[1:]),)).fetchone()[0]
        st.cover_stress(cx, tid, sid, [rid1])
    client = create_app(db).test_client()

    client.post(f"/author/{tid}/row/{rid1}/delete",
                json={"remove_layer": True, "layer_rids": [rid1]})

    with sqlite3.connect(db) as cx:
        data = st.list_stresses(cx, tid, [{"layer": 1, "head": "Head two",
                                          "remedy": "Liver Support", "rid": rid2}])
        assert {s["code"] for s in data["balanced"]} == {"loose ends"}


def test_handoff_never_creates_service_only_invoice_when_products_do_not_resolve(
        tmp_path, monkeypatch):
    """A completed intake with remedies must fail visibly instead of minting a
    successful invoice containing only the Biofield Analysis service line."""
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_invoice
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Unmapped Remedy", "1 cap", "daily", "")
    cx.commit()
    monkeypatch.setattr(biofield_invoice, "default_handoff_push", lambda *a, **k: {"ok": True})
    created = []
    client = create_app(
        db,
        invoice_fetch_catalog=lambda: [],
        invoice_create=lambda *a, **k: created.append(a) or {"ok": True, "order_id": 77},
    ).test_client()

    result = client.post(f"/author/{tid}/handoff", json={}).get_json()

    assert result["ok"] is True
    assert result["invoice"]["ok"] is False
    assert "service-only" in result["invoice"]["error"]
    assert created == []



def test_handoff_bills_the_largest_count_for_a_remedy_on_two_layers(tmp_path, monkeypatch):
    """One remedy on two layers is one product. The handoff invoice bills its largest
    count, whichever layer holds it, as the Intake invoice does (Glen 2026-09-25)."""
    from dashboard.biofield_authoring import (init_auth_tables, create_test, add_chain_row,
                                              ordered_chain, update_chain_row)
    from dashboard import biofield_invoice
    monkeypatch.setattr(biofield_invoice, "default_handoff_push", lambda *a, **k: {"ok": True})
    for first, second in ((3, 1), (1, 3)):
        db = str(tmp_path / f"h{first}{second}.db")
        cx = sqlite3.connect(db)
        init_auth_tables(cx)
        tid = create_test(cx, "Pt", "pt@x.com", "2026-07-08")
        add_chain_row(cx, tid, 1, "A", "a", "Liver Support", "1 cap", "daily", "")
        add_chain_row(cx, tid, 2, "B", "b", "Liver Support", "1 cap", "daily", "")
        rows = ordered_chain(cx, tid)
        update_chain_row(cx, rows[0]["id"], bottles=first)
        update_chain_row(cx, rows[1]["id"], bottles=second)
        cx.commit()
        captured = {}
        def fake_create(cust, lines, replace_open=False, invoice_note=None, idempotency_key=""):
            captured["lines"] = lines
            return {"ok": True, "order_id": 1, "total_cents": 1, "external_ref": "INH"}
        client = create_app(
            db,
            invoice_fetch_catalog=lambda: [{"name": "Liver Support", "slug": "liver-support"}],
            invoice_create=fake_create,
            invoice_latest=lambda email: {"ok": False},
        ).test_client()
        assert client.post("/author/%s/handoff" % tid, json={}).get_json()["ok"] is True
        got = [l for l in captured["lines"] if l["slug"] == "liver-support"]
        assert len(got) == 1 and got[0]["qty"] == 3, (first, second, got)


def test_narrative_save_and_generate_return_the_check_warnings(tmp_path):
    """Clinical, 2026-09-25: a narrative naming a product off the chain is flagged to
    Glen on save, and after a generate whose retry still fails. A clean one is not."""
    db = str(tmp_path / "chat_log.db")
    _seed(db)
    client = create_app(db, complete=lambda s, u: "Aloha Lewis,\n\nLiver Support aids the liver.",
                        scan_lookup=lambda email, client_id=None: None).test_client()
    bad = client.post("/test/10/narrative",
                      json={"narrative": "Liver Support aids the liver."}).get_json()
    assert any("Liver Support" in w for w in bad["warnings"]), bad
    ok = client.post("/test/10/narrative",
                     json={"narrative": "Sterol Max supports the acid layer."}).get_json()
    assert ok["warnings"] == []
    g = client.post("/test/10/generate", json={"notes": ""}).get_json()
    assert any("Liver Support" in w for w in g["warnings"]), g


def test_view_portal_asks_the_server_for_a_staff_pass(tmp_path, monkeypatch):
    """"View Client Portal" opens the portal as staff, so the default link fetch asks for
    a one-time staff pass (Glen, 2026-09-26: "fix those two paths")."""
    import biofield_local_app as bla
    from dashboard.biofield_authoring import init_auth_tables, create_test
    db = str(tmp_path / "chat_log.db")
    with sqlite3.connect(db) as cx:
        init_auth_tables(cx)
        tid = create_test(cx, "Jane", "jane@example.com", "2026-08-08")
    sent = {}

    class _Resp:
        ok = True
        status_code = 200
        def json(self):
            return {"url": "https://myhealingoasis.com/portal/t?sp=pass"}

    def _post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, body=json)
        return _Resp()

    monkeypatch.setattr(bla.requests, "post", _post)
    r = create_app(db).test_client().get(f"/author/{tid}/view-portal")
    assert r.status_code == 302
    assert sent["url"].endswith("/admin/portal/get-or-create-link")
    assert sent["body"]["staff_open"] is True
    assert r.headers["Location"].endswith("?sp=pass")


def test_handoff_counts_remedies_and_layers_apart(tmp_path, monkeypatch):
    # Glen, 2026-12-21: two remedies on one layer read "7 layers pushed". The hand-off
    # reports remedies and the layers they sit on separately.
    from dashboard.biofield_authoring import init_auth_tables, create_test, add_chain_row
    from dashboard import biofield_invoice
    db = str(tmp_path / "chat_log.db")
    cx = sqlite3.connect(db)
    init_auth_tables(cx)
    tid = create_test(cx, "Two On One", "two@x.com", "2026-07-08")
    add_chain_row(cx, tid, 1, "Head", "Tail", "Liver Support", "1 cap", "daily", "")
    add_chain_row(cx, tid, 2, "Head2", "Tail2", "Kidney Support", "1 cap", "daily", "")
    add_chain_row(cx, tid, 2, "Head2", "Tail2", "Lymph Flow", "1 cap", "daily", "")
    cx.commit()
    pushed = []
    monkeypatch.setattr(biofield_invoice, "default_handoff_push",
                        lambda email, name, content, **k: pushed.append(content) or {"ok": True})
    client = create_app(
        db, invoice_fetch_catalog=lambda: [],
        invoice_paid_check=lambda email: {"paid": True, "order_id": 37},
    ).test_client()
    j = client.post("/author/%s/handoff" % tid, json={}).get_json()
    assert j["ok"] is True
    assert (j["remedy_count"], j["layer_count"]) == (3, 2)
    # The count is of what the push received, never of the authored chain.
    sent = [L for L in pushed[0]["layers"] if (L.get("remedy") or "").strip()]
    assert j["remedy_count"] == len(sent)
    assert {"layers", "remedies", "email", "invoice"} <= set(j)   # old keys unchanged


def test_handoff_message_says_remedies_on_layers():
    from dashboard import biofield_report_html as h
    import inspect
    src = inspect.getsource(h)
    assert "layers pushed'" not in src
    assert ("var m=' '+nr+(nr===1?' remedy':' remedies')+' pushed on '+nl"
            "+(nl===1?' layer':' layers');") in src.replace('"\n        "', "")
    assert "var nr=j.remedy_count,nl=j.layer_count;" in src


def test_handoff_counts_only_what_was_pushed():
    # A remedy whose Analysis section is off is not pushed, so it is not counted
    # (review, 2026-12-21).
    import biofield_local_app as bla
    content = {"layers": [
        {"n": 1, "title": "Allergy", "remedy": "Immune Modulation"},
        {"n": 2, "title": "Liver", "remedy": "IOP Syntropy"},
        {"n": 2, "title": "Liver", "remedy": "OcuFlow Bedtime"},
        {"n": 3, "title": "Off Section", "remedy": ""},
        {"n": 4, "title": "", "remedy": "Vitality"},
        {"n": 5, "title": "", "remedy": "Lymph Flow"},
    ]}
    assert bla._handoff_counts(content) == {"remedy_count": 5, "layer_count": 4}
