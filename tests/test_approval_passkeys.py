"""Passkey-signed approval cards (Glen, platform tab, 30 Nov 2026).

The tests sign with a real P-256 key the way an Apple passkey does, so the server's
check runs on genuine ECDSA signatures, not a stub.
"""
import base64
import hashlib
import json
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from dashboard import approvals as A

SECRET = "test-console-secret"
RP = "illtowell.com"
ORIGIN = "https://illtowell.com"


def b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


class Device:
    """Stands in for Glen's phone: holds the private key, signs like WebAuthn."""

    def __init__(self, kind="ec"):
        self.kind = kind
        self.key = ec.generate_private_key(ec.SECP256R1()) if kind == "ec" \
            else ed25519.Ed25519PrivateKey.generate()
        self.cred = b"cred-" + kind.encode()

    @property
    def alg(self):
        return -7 if self.kind == "ec" else -8

    def spki(self):
        return b64u(self.key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))

    def client_data(self, challenge, kind="webauthn.get", origin=ORIGIN, **extra):
        d = {"type": kind, "challenge": b64u(challenge), "origin": origin}
        d.update(extra)
        return json.dumps(d).encode()

    def auth_data(self, rp=RP, flags=0x05):
        return hashlib.sha256(rp.encode()).digest() + bytes([flags]) + b"\x00\x00\x00\x00"

    def sign(self, challenge, *, rp=RP, flags=0x05, origin=ORIGIN, kind="webauthn.get"):
        ad = self.auth_data(rp, flags)
        cdj = self.client_data(challenge, kind=kind, origin=origin)
        msg = ad + hashlib.sha256(cdj).digest()
        sig = self.key.sign(msg, ec.ECDSA(hashes.SHA256())) if self.kind == "ec" \
            else self.key.sign(msg)
        return {"credential_id": b64u(self.cred), "authenticator_data": b64u(ad),
                "client_data_json": b64u(cdj), "signature": b64u(sig)}


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parent.parent
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    import app as appmod
    import dashboard
    monkeypatch.setattr(dashboard, "CONSOLE_SECRET", SECRET)
    monkeypatch.setattr(A, "_db_path_fn", lambda: str(tmp_path / "approvals.db"))
    monkeypatch.delenv("APPROVAL_RP_ID", raising=False)
    return appmod.app.test_client()


H = {"X-Console-Key": SECRET}


def _rc(token):
    """The random challenge stored with a registration link."""
    cx = A._connect()
    try:
        A.init_tables(cx)
        return A.register_challenge(cx, token)
    finally:
        cx.close()


def _register(c, dev):
    link = c.post("/api/approvals/register-link", headers=H).get_json()
    token = link["url"].split("t=")[1]
    cdj = dev.client_data(_rc(token), kind="webauthn.create")
    return c.post("/approve/passkey/register", json={
        "t": token, "credential_id": b64u(dev.cred), "public_key": dev.spki(),
        "alg": dev.alg, "client_data_json": b64u(cdj)})


def _card(c, body="Print the Shields Up label, version 3."):
    r = c.post("/api/approvals", headers=H,
               json={"pillar": "production", "title": "Label wording", "body": body})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["id"]


def _shown(c, cid):
    cx = A._connect()
    try:
        return A.shown_digest(A.get_card(cx, cid))
    finally:
        cx.close()


def _decide(c, dev, cid, decision="approved", note="", **sign_kw):
    ch = c.post(f"/approve/{cid}/challenge", json={"decision": decision, "note": note,
                                                   "shown": _shown(c, cid)})
    assert ch.status_code == 200, ch.get_json()
    a = dev.sign(base64.urlsafe_b64decode(ch.get_json()["challenge"] + "=="), **sign_kw)
    return c.post(f"/approve/{cid}/decide", json=dict(a, decision=decision, note=note))


# ---- the happy paths ----------------------------------------------------------------

@pytest.mark.parametrize("kind", ["ec", "ed"])
def test_signed_approval_is_stored(env, kind):
    dev = Device(kind)
    assert _register(env, dev).status_code == 200
    cid = _card(env)
    r = _decide(env, dev, cid)
    assert r.status_code == 200, r.get_json()
    card = env.get(f"/api/approvals/{cid}", headers=H).get_json()["card"]
    assert card["status"] == "decided" and card["decision"] == "approved"
    assert card["signature"] and card["client_data_json"] and card["authenticator_data"]


def test_approved_with_changes_signs_the_note(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    r = _decide(env, dev, cid, "approved_with_changes", "Use 60 capsules, not 90.")
    assert r.status_code == 200, r.get_json()
    card = env.get(f"/api/approvals/{cid}", headers=H).get_json()["card"]
    assert card["note"] == "Use 60 capsules, not 90."
    signed = json.loads(base64.urlsafe_b64decode(card["client_data_json"] + "=="))
    want = A.challenge_for(card, "approved_with_changes", "Use 60 capsules, not 90.")
    assert base64.urlsafe_b64decode(signed["challenge"] + "==") == want


def test_changes_need_a_note(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    r = env.post(f"/approve/{cid}/challenge", json={
        "decision": "approved_with_changes", "note": "  ", "shown": _shown(env, cid)})
    assert r.status_code == 400 and "write the change" in r.get_json()["error"]
    # and decide() refuses it too, even with a valid signature over the empty note
    cx = A._connect()
    card = A.get_card(cx, cid)
    cx.close()
    a = dev.sign(A.challenge_for(card, "approved_with_changes", ""))
    r = env.post(f"/approve/{cid}/decide", json=dict(a, decision="approved_with_changes", note=""))
    assert r.status_code == 400


# ---- forgeries ----------------------------------------------------------------------

def test_unregistered_key_is_refused(env):
    _register(env, Device())
    other = Device()
    other.key = ec.generate_private_key(ec.SECP256R1())  # same cred id, different key
    cid = _card(env)
    r = _decide(env, other, cid)
    assert r.status_code == 400 and "verify" in r.get_json()["error"]
    assert env.get(f"/api/approvals/{cid}", headers=H).get_json()["card"]["status"] == "open"


def test_signature_for_other_words_is_refused(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    a = dev.sign(hashlib.sha256(b"something else").digest())
    r = env.post(f"/approve/{cid}/decide", json=dict(a, decision="approved", note=""))
    assert r.status_code == 400 and "different words" in r.get_json()["error"]


def test_signature_cannot_move_to_another_card(env):
    dev = Device()
    _register(env, dev)
    first = _card(env)
    second = _card(env)  # same pillar, title and body; only the random id differs
    ch = env.post(f"/approve/{first}/challenge",
                  json={"decision": "approved", "shown": _shown(env, first)}).get_json()
    a = dev.sign(base64.urlsafe_b64decode(ch["challenge"] + "=="))
    r = env.post(f"/approve/{second}/decide", json=dict(a, decision="approved", note=""))
    assert r.status_code == 400


def test_decision_cannot_be_swapped(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    ch = env.post(f"/approve/{cid}/challenge",
                  json={"decision": "declined", "shown": _shown(env, cid)}).get_json()
    a = dev.sign(base64.urlsafe_b64decode(ch["challenge"] + "=="))
    r = env.post(f"/approve/{cid}/decide", json=dict(a, decision="approved", note=""))
    assert r.status_code == 400


@pytest.mark.parametrize("kw,needle", [
    ({"flags": 0x01}, "Face ID"),                     # presence without verification
    ({"rp": "evil.example"}, "another site"),
    ({"origin": "https://evil.example"}, "another site"),
    ({"kind": "webauthn.create"}, "type"),
])
def test_bad_assertions_are_refused(env, kw, needle):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    r = _decide(env, dev, cid, **kw)
    assert r.status_code == 400 and needle in r.get_json()["error"]


def test_a_card_is_decided_once(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    assert _decide(env, dev, cid).status_code == 200
    ch = env.post(f"/approve/{cid}/challenge", json={"decision": "declined", "shown": _shown(env, cid)})
    assert ch.status_code == 409


def test_editing_the_card_after_approval_breaks_the_proof(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    _decide(env, dev, cid)
    cx = A._connect()
    cx.execute("UPDATE approval_cards SET body=? WHERE id=?", ("Refund $500.", cid))
    cx.commit()
    card = A.get_card(cx, cid)
    key = A.passkeys(cx)[0]
    cx.close()
    with pytest.raises(A.VerifyError):
        A.verify_assertion(
            public_key_b64u=key["public_key"], alg=key["alg"],
            authenticator_data=A.unb64u(card["authenticator_data"]),
            client_data_json=A.unb64u(card["client_data_json"]),
            signature=A.unb64u(card["signature"]),
            challenge=A.challenge_for(card, card["decision"], card["note"]))


# ---- registration -------------------------------------------------------------------

def test_registration_needs_a_link(env):
    dev = Device()
    cdj = dev.client_data(b"x" * 32, kind="webauthn.create")
    r = env.post("/approve/passkey/register", json={
        "t": "made-up", "credential_id": b64u(dev.cred), "public_key": dev.spki(),
        "alg": -7, "client_data_json": b64u(cdj)})
    assert r.status_code == 400
    assert env.get("/approve/passkey?t=made-up").status_code == 404


def test_only_one_passkey(env):
    spare = env.post("/api/approvals/register-link", headers=H).get_json()["url"]
    assert _register(env, Device()).status_code == 200
    assert env.post("/api/approvals/register-link", headers=H).status_code == 409
    dev = Device("ed")
    cdj = dev.client_data(_rc(spare.split("t=")[1]), kind="webauthn.create")
    r = env.post("/approve/passkey/register", json={
        "t": spare.split("t=")[1], "credential_id": b64u(dev.cred),
        "public_key": dev.spki(), "alg": -8, "client_data_json": b64u(cdj)})
    assert r.status_code == 400 and "already" in r.get_json()["error"]
    assert len(env.get("/approve/passkey?t=x").get_data(as_text=True)) > 0


def test_registration_link_is_single_use(env, tmp_path):
    link = env.post("/api/approvals/register-link", headers=H).get_json()
    token = link["url"].split("t=")[1]
    dev = Device()
    cdj = dev.client_data(_rc(token), kind="webauthn.create")
    body = {"t": token, "credential_id": b64u(dev.cred), "public_key": dev.spki(),
            "alg": -7, "client_data_json": b64u(cdj)}
    assert env.post("/approve/passkey/register", json=body).status_code == 200
    cx = A._connect()
    cx.execute("DELETE FROM approval_passkeys")
    cx.commit()
    cx.close()
    assert env.post("/approve/passkey/register", json=body).status_code == 400


def test_registration_checks_origin(env):
    link = env.post("/api/approvals/register-link", headers=H).get_json()
    dev = Device()
    cdj = dev.client_data(_rc(link["url"].split("t=")[1]), kind="webauthn.create",
                          origin="https://evil.example")
    r = env.post("/approve/passkey/register", json={
        "t": link["url"].split("t=")[1], "credential_id": b64u(dev.cred),
        "public_key": dev.spki(), "alg": -7, "client_data_json": b64u(cdj)})
    assert r.status_code == 400


# ---- access -------------------------------------------------------------------------

def test_api_needs_the_console_key(env):
    assert env.post("/api/approvals", json={"pillar": "p", "title": "t", "body": "b"}
                    ).status_code == 401
    cid = _card(env)
    assert env.get(f"/api/approvals/{cid}").status_code == 401
    assert env.post("/api/approvals/register-link").status_code == 401


def test_page_escapes_card_text(env):
    cid = _card(env, body="<script>alert(1)</script>")
    page = env.get(f"/approve/{cid}").get_data(as_text=True)
    assert "<script>alert(1)" not in page and "&lt;script&gt;alert(1)" in page


def test_unknown_card_is_404(env):
    assert env.get("/approve/nope").status_code == 404
    assert env.post("/approve/nope/challenge", json={"decision": "approved"}).status_code == 404


def test_a_racing_second_decision_is_refused(env, monkeypatch):
    """Two taps at once both read the card as open. The UPDATE must let only one win."""
    dev = Device()
    _register(env, dev)
    cid = _card(env)
    cx = A._connect()
    stale = A.get_card(cx, cid)
    ch_a = A.challenge_for(stale, "approved", "")
    ch_d = A.challenge_for(stale, "declined", "")
    A.decide(cx, cid, decision="approved", note="", **dev.sign(ch_a))
    real = A.get_card
    monkeypatch.setattr(A, "get_card", lambda c, i: stale if i == cid else real(c, i))
    with pytest.raises(A.VerifyError):
        A.decide(cx, cid, decision="declined", note="", **dev.sign(ch_d))
    monkeypatch.setattr(A, "get_card", real)
    assert A.get_card(cx, cid)["decision"] == "approved"
    cx.close()


def test_words_swapped_after_the_page_loaded_are_refused(env):
    """A session with database access changes the body after Glen opened the page."""
    dev = Device()
    _register(env, dev)
    cid = _card(env, body="Approve the label wording.")
    shown = _shown(env, cid)
    cx = A._connect()
    cx.execute("UPDATE approval_cards SET body=? WHERE id=?", ("Refund $500.", cid))
    cx.commit()
    cx.close()
    r = env.post(f"/approve/{cid}/challenge", json={"decision": "approved", "shown": shown})
    assert r.status_code == 409 and "changed" in r.get_json()["error"]


def test_the_page_carries_the_fingerprint_of_what_it_shows(env):
    cid = _card(env)
    assert _shown(env, cid) in env.get(f"/approve/{cid}").get_data(as_text=True)


def test_two_first_registrations_cannot_both_land(env):
    """The NOT EXISTS check is skipped here to model two racing requests."""
    cx = A._connect()
    A.init_tables(cx)
    t1, t2 = A.create_register_link(cx), A.create_register_link(cx)
    real = A.passkeys
    A.passkeys = lambda c: []
    try:
        for t, dev in ((t1, Device()), (t2, Device("ed"))):
            cdj = dev.client_data(A.register_challenge(cx, t), kind="webauthn.create")
            try:
                A.register_first_passkey(cx, token=t, credential_id=b64u(dev.cred),
                                         public_key=dev.spki(), alg=dev.alg,
                                         client_data_json=b64u(cdj))
            except A.VerifyError:
                pass
    finally:
        A.passkeys = real
    assert len(A.passkeys(cx)) == 1
    cx.close()


def test_a_challenge_from_another_link_is_refused(env):
    a = env.post("/api/approvals/register-link", headers=H).get_json()["url"].split("t=")[1]
    b = env.post("/api/approvals/register-link", headers=H).get_json()["url"].split("t=")[1]
    dev = Device()
    cdj = dev.client_data(_rc(b), kind="webauthn.create")
    r = env.post("/approve/passkey/register", json={
        "t": a, "credential_id": b64u(dev.cred), "public_key": dev.spki(), "alg": -7,
        "client_data_json": b64u(cdj)})
    assert r.status_code == 400 and "different words" in r.get_json()["error"]


@pytest.mark.parametrize("body", [
    "Label wording\u202e.txt",          # bidi override
    "Approve\u200bthis",                 # zero width space
    "Approve\x00this",                   # NUL
    "Approve.\n\n\n\nRefund $500.",    # pushed below the fold
    "Approve.\n \n \n \nRefund $500.", # the same with spaces on the blank lines
    "Approve\u034fthis",                 # combining grapheme joiner (category Mn)
    "Approve\u2028this",                 # line separator
])
def test_hidden_characters_are_refused(env, body):
    r = env.post("/api/approvals", headers=H,
                 json={"pillar": "production", "title": "Label", "body": body})
    assert r.status_code == 400


def test_a_bad_note_is_refused_before_signing(env):
    _register(env, Device())
    cid = _card(env)
    for note in ("x" * (A.MAX_NOTE + 1), "Use 60\u202e"):
        r = env.post(f"/approve/{cid}/challenge", json={
            "decision": "approved_with_changes", "note": note, "shown": _shown(env, cid)})
        assert r.status_code == 400


def test_key_code_matches_the_page_formula():
    spki = Device().spki()
    h = hashlib.sha256(base64.urlsafe_b64decode(spki + "==")).hexdigest()[:8].upper()
    assert A.key_code(spki) == h[:4] + "-" + h[4:]


def test_hidden_characters_written_straight_to_the_database_are_refused(env):
    dev = Device()
    _register(env, dev)
    cid = _card(env, body="Approve the label.")
    shown_before = _shown(env, cid)
    cx = A._connect()
    cx.execute("UPDATE approval_cards SET body=? WHERE id=?", ("Approve\u202e.lebal", cid))
    cx.commit()
    card = A.get_card(cx, cid)
    cx.close()
    assert env.get(f"/approve/{cid}").status_code == 409
    r = env.post(f"/approve/{cid}/challenge",
                 json={"decision": "approved", "shown": A.shown_digest(card)})
    assert r.status_code == 409 and "hidden" in r.get_json()["error"]
    a = dev.sign(A.challenge_for(card, "approved", ""))
    r = env.post(f"/approve/{cid}/decide", json=dict(a, decision="approved", note=""))
    assert r.status_code == 400 and "hidden" in r.get_json()["error"]
    assert shown_before


def test_ordinary_text_passes():
    assert A.clean_text_error("Shields Up, 60 caps.\n\nUse \u201cor as guided\u201d. Caf\u00e9 \U0001F33F",
                              multiline=True) == ""
