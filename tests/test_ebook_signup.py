"""Card #1329: the free e-book form checks for a person, and its email names the site and
carries two unsubscribe links."""
import io
import json
import re
import types

import pytest

import app
from dashboard import db, ebook_catalog as cat, ebook_signup as eb, email_suppression as es
from dashboard import ses_mail, unsubscribe as un

REAL_SEND = app._send_library_ready_mail
BOOK = cat.get("dry-eye-relief-starter")
POST = {"email": "reader@example.invalid", "ebook_slug": "healing-glaucoma-starter",
        "source_site": "healingglaucoma.com"}


@pytest.fixture
def form(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "t.db"))
    monkeypatch.setattr(app, "_EBOOK_LIMITER", app._EmailProbeLimiter())
    monkeypatch.setattr(app, "_send_library_ready_mail", lambda *a: sent.append(a))
    monkeypatch.delenv(eb.SECRET_ENV, raising=False)
    monkeypatch.delenv(eb.REFUSE_ENV, raising=False)

    def post(as_json=False, **over):
        body = {**POST, **over}
        r = app.app.test_client().post("/api/ebook/optin", **({"json": body} if as_json else {"data": body}))
        for t in __import__("threading").enumerate():
            if t.daemon and getattr(t, "_target", None):
                t.join(2) if "library" in repr(t._target) else None
        return r
    post.sent = sent
    return post


def answer(**got):
    return lambda req, timeout: io.BytesIO(json.dumps(got).encode())


@pytest.mark.parametrize("got,outcome", [
    ({"success": True, "hostname": "www.eyehealingcenter.com"}, "pass"),
    ({"success": True, "hostname": "healingglaucoma.com"}, "pass"),
    ({"success": True, "hostname": "evil.example"}, "fail"),            # a key lifted elsewhere
    ({"success": True}, "fail"),
    ({"success": False, "error-codes": ["invalid-input-response"]}, "fail"),
    ({"success": False, "error-codes": ["timeout-or-duplicate"]}, "fail"),
    ({"success": False, "error-codes": ["invalid-input-secret"]}, "error"),
])
def test_cloudflares_answer(monkeypatch, got, outcome):
    monkeypatch.setenv(eb.SECRET_ENV, "s")
    assert eb.check_person("tok", opener=answer(**got))[0] == outcome


def test_no_answer_no_token_no_secret(monkeypatch):
    def down(*a, **k):
        raise OSError("down")
    assert eb.check_person("tok", opener=down) == ("no-secret", None)
    monkeypatch.setenv(eb.SECRET_ENV, "s")
    assert eb.check_person("tok", opener=down) == ("error", None)
    for junk in (b"null", b"[1]", b'{"error-codes": 5}', b"<html>"):
        assert eb.check_person("tok", opener=lambda *a, **k: io.BytesIO(junk))[0] == "error"
    assert eb.check_person("", opener=down) == ("missing", None)


@pytest.mark.parametrize("outcome,refused", [
    ("pass", None), ("fail", ("human_check", 403)), ("missing", ("human_check", 403)),
    ("error", ("try_later", 503)), ("no-secret", ("try_later", 503))])
def test_refusals_wait_for_the_switch_and_then_fail_shut(monkeypatch, outcome, refused):
    monkeypatch.delenv(eb.REFUSE_ENV, raising=False)
    assert eb.refusal(outcome) is None
    monkeypatch.setenv(eb.REFUSE_ENV, "on")
    assert eb.refusal(outcome) == refused


@pytest.mark.parametrize("as_json", [True, False])
def test_the_route_reads_both_fields_either_way(form, monkeypatch, capsys, as_json):
    seen = []
    monkeypatch.setattr(eb, "check_person", lambda tok, ip="": seen.append(tok) or ("fail", None))
    r = form(as_json, **{eb.TOKEN_FIELD: "tok", eb.TRAP_FIELD: ""})
    assert r.status_code == 200 and seen == ["tok"]                      # only logged so far
    out = capsys.readouterr().out
    assert "site=healingglaucoma.com check=fail accepted" in out and "reader@" not in out
    monkeypatch.setenv(eb.REFUSE_ENV, "on")
    r = form(as_json, email="two@example.invalid")
    assert r.status_code == 403 and r.get_json()["error"] == "human_check"
    assert r.headers["Access-Control-Allow-Origin"] == "*"
    r = form(as_json, email="three@example.invalid", **{eb.TRAP_FIELD: "x"})
    assert r.status_code == 403
    with db.connect(app.LOG_DB) as cx:
        for t in ("client_portals", "ebook_grants", "ebook_library_welcome_sent"):
            assert {x[0] for x in cx.execute(f"SELECT email FROM {t}")} == {POST["email"]}, t


def test_one_visitor_cannot_sign_up_many_addresses(form):
    codes = [form(email=f"a{i}@example.invalid").status_code for i in range(12)]
    assert codes == [200] * 10 + [503] * 2
    assert form(email="a0@example.invalid").status_code == 200          # their own again is fine


@pytest.mark.parametrize("label,site", [
    ("dryeyelab.com", "eyehealingcenter.com"), ("cataractlab.com", "eyehealingcenter.com"),
    ("eyehealingcenter.com", "eyehealingcenter.com"), ("www.RefreshingVision.com", "refreshingvision.com"),
    ("", "eyehealingcenter.com"), ("win money at evil.example", "eyehealingcenter.com")])
def test_the_email_names_only_our_own_sites(label, site):
    subject, body = eb.message("r@example.invalid", BOOK, label, "https://x/portal/t")
    assert f"entered on {site} to ask for a free first look at Dry Eye Relief." in body
    assert "evil" not in body and subject == "Dry Eye Relief: read or listen to a free first look"


def test_every_book_reads_plainly():
    for b in cat.all():
        subject, body = eb.message("r@example.invalid", b, b["site"], "https://x/portal/t")
        assert not re.search("starter|—", subject + body + b["title"], re.I)
        assert body.startswith("Aloha,\n") and body.count("/email/unsubscribe?") == 2
        assert body.rstrip().endswith(un.POSTAL) and "https://x/portal/t" in body
    assert cat.get("macular-regeneration-starter")["book"] == "Macular Regeneration"


def test_the_sent_message_has_one_footer_and_the_one_click_headers():
    subject, body = eb.message("r@example.invalid", BOOK, "", "https://x/portal/t")
    m = ses_mail.build_message("r@example.invalid", subject, body, unsubscribe_scope=un.GLOBAL, own_footer=True)
    assert m["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click" and "/email/unsubscribe?" in m["List-Unsubscribe"]
    assert un.unsubscribe_url("r@example.invalid", un.GLOBAL) in m["List-Unsubscribe"]
    text = m.get_content()
    assert text.count(un.POSTAL) == 1 and "signed up at Remedy Match" not in text
    assert "signed up at Remedy Match" in ses_mail.build_message(
        "r@example.invalid", "s", "b", unsubscribe_scope=un.GLOBAL).get_content()      # others keep theirs


def links(email):
    body = eb.message(email, BOOK, "", "https://x/portal/t")[1]
    return [u[u.index("/email/"):] for u in re.findall(r"https?://\S+/email/unsubscribe\S+", body)]


def test_the_narrow_link_stops_only_free_book_emails(form):
    narrow, every = links(POST["email"])
    c = app.app.test_client()
    for link in (narrow, every):
        c.head(link)
        c.options(link)
    page = c.get(narrow).get_data(as_text=True)
    assert "free book emails" in page and "any other email" in page
    with db.connect(app.LOG_DB) as cx:
        es.init_table(cx)
        assert not es.scope_opted_out(cx, POST["email"], un.FREE_BOOKS)                # opening it changes nothing
        assert not es.is_suppressed(cx, POST["email"])
    assert c.post(narrow).status_code == 200
    with db.connect(app.LOG_DB) as cx:
        es.init_table(cx)
        assert es.scope_opted_out(cx, POST["email"], un.FREE_BOOKS)
        assert not es.is_suppressed(cx, POST["email"])                                 # all other mail goes on
        assert ses_mail.block_reason(cx, POST["email"], marketing=True) is None
    assert form().status_code == 200 and form.sent == []
    assert c.post(every).status_code == 200
    with db.connect(app.LOG_DB) as cx:
        assert es.is_suppressed(cx, POST["email"])


def test_the_links_cannot_be_swapped(form):
    narrow, _ = links(POST["email"])
    assert app.app.test_client().post(narrow.replace("free-books", "global")).status_code == 400


T0, T1 = "2026-10-28", "2026-12-17T19:24:00"


def seed(people=("known@example.invalid",)):
    with db.connect(app.LOG_DB) as cx:
        es.init_table(cx)
        cx.execute("CREATE TABLE people (email TEXT, tags TEXT)")
        cx.execute("CREATE TABLE ebook_library_welcome_sent (email TEXT, ebook_slug TEXT, sent_at TEXT, PRIMARY KEY(email, ebook_slug))")
        for p in people:
            cx.execute("INSERT INTO people VALUES (?, '[]')", (p,))
        for e, at in ((POST["email"], "2026-11-02T01"), ("b@example.invalid", "2026-11-03T01"), ("dead@example.invalid", "2026-11-04T01"),
                      ("known@example.invalid", "2026-11-05T01"), ("early@example.invalid", "2026-10-01T01"), ("late@example.invalid", "2026-12-18T01")):
            cx.execute("INSERT INTO ebook_library_welcome_sent VALUES (?,?,?)", (e, POST["ebook_slug"], at))
        es.add(cx, "dead@example.invalid", "hard", "bounce", "ses")
        cx.commit()


@pytest.fixture
def hold(form, monkeypatch):
    seed()
    monkeypatch.setattr(app, "_portal_open_is_owner", lambda: True)
    return lambda **b: app.app.test_client().post("/api/console/ebook-signup-hold", json=b)


def test_the_hold_covers_the_approved_group_and_nobody_else(hold):
    r = hold(start=T0, end=T1).get_json()
    digest = r["now"].pop("digest")
    assert r["written"] == 0 and r["now"] == {"signups": 3, "held": 0, "blocked_otherwise": 1, "not_blocked": 2, "held_outside_group": 0}
    assert hold(start=T0, end=T1, apply=3, digest=digest).status_code == 409
    assert hold(start=T0, end=T1, apply=2).status_code == 409
    assert hold(start=T0, end=T1, apply=2, digest="0" * 16).status_code == 409      # same size, others
    with db.connect(app.LOG_DB) as cx:
        assert not es.is_suppressed(cx, POST["email"])
    r = hold(start=T0, end=T1, apply=2, digest=digest).get_json()
    assert r["written"] == 2 and r["now"]["held"] == 2 and r["now"]["not_blocked"] == 0
    with db.connect(app.LOG_DB) as cx:
        assert es.suppression_reason(cx, "dead@example.invalid") == "hard"
        for e in ("known", "early", "late"):
            assert not es.is_suppressed(cx, e + "@example.invalid")
        assert ses_mail.block_reason(cx, POST["email"], marketing=False) is None       # an order still confirms
        assert cx.execute("SELECT COUNT(*) FROM ebook_library_welcome_sent").fetchone()[0] == 6
    assert hold(undo=True).get_json()["lifted"] == 2


def test_the_hold_needs_the_owner(hold, monkeypatch):
    monkeypatch.setattr(app, "_portal_open_is_owner", lambda: False)
    assert hold(start=T0, end=T1, apply=2).status_code == 401


def test_a_held_person_who_passes_the_check_gets_the_book(form, hold, monkeypatch):
    assert hold(start=T0, end=T1, apply=2, digest=hold(start=T0, end=T1).get_json()["now"]["digest"]).status_code == 200
    assert form().status_code == 200 and form.sent == []                   # no check passed: still held
    monkeypatch.setattr(eb, "check_person", lambda tok, ip="": ("pass", "eyehealingcenter.com"))
    assert form(email="dead@example.invalid").status_code == 200 and form.sent == []   # a dead address stays blocked
    assert form().status_code == 200
    assert [a[0] for a in form.sent] == [POST["email"]]
    assert "entered on eyehealingcenter.com" in form.sent[0][3]             # where they really were
    assert form().status_code == 200 and len(form.sent) == 1                # once
    with db.connect(app.LOG_DB) as cx:
        assert cx.execute("SELECT DISTINCT source_site FROM ebook_grants WHERE email=?", (POST["email"],)).fetchall()


def test_the_site_cloudflare_saw_is_the_one_kept(form, monkeypatch):
    monkeypatch.setattr(eb, "check_person", lambda tok, ip="": ("pass", "eyehealingcenter.com"))
    form()
    with db.connect(app.LOG_DB) as cx:
        assert cx.execute("SELECT source_site FROM ebook_grants").fetchone()[0] == "eyehealingcenter.com"


def test_no_send_when_the_optout_check_fails(form, monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(app, "_library_ready_via_ses", lambda *a: sent.append(a) or "ses")
    monkeypatch.setattr(app, "_send_full_report_email", lambda *a, **k: sent.append(a) or ("ghl", None))
    monkeypatch.setattr(es, "scope_opted_out", lambda *a: 1 / 0)
    assert REAL_SEND("r@example.invalid", "", "s", "b", "x") is None and sent == []


def test_an_optout_made_while_held_is_never_lifted(form, hold, monkeypatch):
    assert hold(start=T0, end=T1, apply=2, digest=hold(start=T0, end=T1).get_json()["now"]["digest"]).status_code == 200
    app.app.test_client().post(links(POST["email"])[1])
    monkeypatch.setattr(eb, "check_person", lambda tok, ip="": ("pass", "healingglaucoma.com"))
    assert form().status_code == 200 and form.sent == []
    assert hold(undo=True).get_json()["lifted"] == 1


@pytest.mark.parametrize("which", [0, 1])
def test_an_unsubscribe_between_the_request_and_the_send_counts(tmp_path, monkeypatch, which):
    monkeypatch.setattr(app, "LOG_DB", str(tmp_path / "t.db"))
    sent = []
    monkeypatch.setattr(app, "_library_ready_via_ses", lambda *a: sent.append(a) or "ses")
    assert app._send_library_ready_mail("r@example.invalid", "", "s", "b", "x") == "ses"
    app.app.test_client().post(links("r@example.invalid")[which])
    assert app._send_library_ready_mail("r@example.invalid", "", "s", "b", "x") == "suppressed" and len(sent) == 1


def test_the_real_send_carries_one_footer_the_headers_and_the_forms_site(form, monkeypatch):
    raw = []
    monkeypatch.setenv("SES_SEND_ENABLED", "1")
    monkeypatch.setenv("SES_CONFIGURATION_SET", "x")
    real = ses_mail.send
    client = types.SimpleNamespace(send_email=lambda **k: raw.append(k["Content"]["Raw"]["Data"].decode()) or {"MessageId": "m"})
    monkeypatch.setattr(ses_mail, "send", lambda *a, **k: real(*a, client=client, **k))
    with db.connect(app.LOG_DB) as cx:
        es.init_table(cx)
    subject, body = eb.message("r@gmail.com", BOOK, "", "https://x/portal/t")
    assert app._library_ready_via_ses("r@gmail.com", subject, body) == "ses"
    assert raw[0].count("351 Wailuku Drive") == 1 and "signed up at Remedy Match" not in raw[0]
    assert "List-Unsubscribe-Post" in raw[0]
    assert form(ebook_slug="dry-eye-relief-starter", source_site="refreshingvision.com").status_code == 200
    assert "entered on refreshingvision.com" in form.sent[0][3]


def test_the_limit_is_per_visitor_and_cloudflare_gets_the_token(form, monkeypatch):
    c = app.app.test_client()
    def go(ip, i):
        return c.post("/api/ebook/optin", data={**POST, "email": f"v{i}@example.invalid"},
                      headers={"X-Forwarded-For": f"{ip}, 172.68.1.1"}).status_code
    assert [go("66.8.150.120", i) for i in range(11)][-1] == 503
    assert go("66.8.150.121", 50) == 200
    seen = {}
    monkeypatch.setenv(eb.SECRET_ENV, "s")
    def opener(req, timeout):
        seen["body"] = req.data.decode()
        return io.BytesIO(b'{"success": true, "hostname": "healingglaucoma.com"}')
    assert eb.check_person("tok-9", "66.8.150.120", opener=opener) == ("pass", "healingglaucoma.com")
    assert "response=tok-9" in seen["body"] and "remoteip=66.8.150.120" in seen["body"]


def test_erasing_a_client_keeps_their_opt_out():
    from dashboard import client_erasure
    assert "email_scope_optouts" in client_erasure.PROTECTED


@pytest.mark.parametrize("trap", ["x", "  "])
def test_a_filled_trap_is_refused_even_while_the_check_only_logs(form, trap, monkeypatch):
    monkeypatch.setattr(eb, "check_person", lambda tok, ip="": ("pass", "healingglaucoma.com"))
    assert form(**{eb.TRAP_FIELD: trap}).status_code == 403 and form.sent == []


def test_a_real_block_takes_over_a_hold_and_stays(form, hold, monkeypatch):
    digest = hold(start=T0, end=T1).get_json()["now"]["digest"]
    assert hold(start=T0, end=T1, apply=2, digest=digest).status_code == 200
    with db.connect(app.LOG_DB) as cx:
        assert es.add(cx, POST["email"], "hard", "bounce", "ghl", overwrite=False) == 1
        assert es.add_ghl_refusals(cx, ["b@example.invalid"]) == 1
        cx.commit()
    monkeypatch.setattr(eb, "check_person", lambda tok, ip="": ("pass", "healingglaucoma.com"))
    assert form().status_code == 200 and form.sent == []
    assert hold(undo=True).get_json()["lifted"] == 0
    with db.connect(app.LOG_DB) as cx:
        assert es.suppression_reason(cx, POST["email"]) == "hard" and es.is_suppressed(cx, "b@example.invalid")


def test_a_held_person_still_gets_their_invoice(form, hold, monkeypatch):
    from dashboard import inbox
    digest = hold(start=T0, end=T1).get_json()["now"]["digest"]
    hold(start=T0, end=T1, apply=2, digest=digest)
    monkeypatch.setattr(inbox, "_db_path", lambda: app.LOG_DB)
    monkeypatch.setattr(inbox, "_is_undeliverable", lambda e: False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    class Reached(Exception):
        pass
    def service(*a, **k):
        raise Reached
    monkeypatch.setattr(inbox, "_get_gmail_service", service)
    with pytest.raises(Reached):                                   # past the block, at Gmail's door
        inbox.send_email(POST["email"], "Invoice", "x")
    assert inbox.send_email("dead@example.invalid", "Invoice", "x") == {"skipped": "suppressed"}
    with db.connect(app.LOG_DB) as cx:
        assert es.is_suppressed(cx, POST["email"]) and not es.blocks_service_mail(cx, POST["email"])
    assert app._send_full_report_email(POST["email"], "", "s", "b", bulk=True) == ("suppressed", None)
    with db.connect(app.LOG_DB) as cx:                             # they later ask to stop
        cx.execute("INSERT INTO people VALUES (?, '[\"consent:unsubscribed\"]')", (POST["email"],))
        cx.commit()
        assert es.blocks_service_mail(cx, POST["email"])


def test_the_link_in_our_mail_stops_a_held_persons_service_mail_too(form, hold):
    digest = hold(start=T0, end=T1).get_json()["now"]["digest"]
    hold(start=T0, end=T1, apply=2, digest=digest)
    app.app.test_client().post(links(POST["email"])[1])
    with db.connect(app.LOG_DB) as cx:
        assert es.suppression_reason(cx, POST["email"]) == "optout" and es.blocks_service_mail(cx, POST["email"])
        es.add_optout(cx, "dead@example.invalid", "x")
        assert es.suppression_reason(cx, "dead@example.invalid") == "hard"
    assert hold(undo=True).get_json()["lifted"] == 1                  # the other one


def test_a_hold_stops_promotion_and_bulk_but_not_a_welcome(form, hold, monkeypatch):
    from dashboard import inbox, sales_pages_actions
    import inspect
    digest = hold(start=T0, end=T1).get_json()["now"]["digest"]
    hold(start=T0, end=T1, apply=2, digest=digest)
    monkeypatch.setattr(inbox, "_db_path", lambda: app.LOG_DB)
    monkeypatch.setattr(inbox, "_is_undeliverable", lambda e: False)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(ses_mail, "deliver", lambda *a, **k: ("ses", "m-1"))
    stopped = {"skipped": "suppressed"}
    assert inbox.send_email(POST["email"], "s", "b", promo=True) == stopped
    assert inbox.send_bulk(POST["email"], "s", "b", unsubscribe_scope=un.GLOBAL) == stopped
    assert inbox.send_bulk(POST["email"], "s", "b") != stopped
    assert app._send_full_report_email(POST["email"], "", "s", "b", promo=True) == ("suppressed", None)
    monkeypatch.setattr(inbox, "_get_gmail_service", lambda: 1 / 0)
    monkeypatch.setattr(app, "_review_token_mint", lambda *a: "t")
    assert app._send_review_invite(POST["email"], "", "neuro-magnesium") is True      # skipped before Gmail
    assert "promo=True" in inspect.getsource(sales_pages_actions)
