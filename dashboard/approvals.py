"""Approval cards Glen signs with a passkey (Face ID or Touch ID).

Glen, platform tab, 30 Nov 2026: "yes" to building approvals on our console with a
Face ID or Touch ID tap. Plan: platform/plans/2026-11-30-passkey-approvals.md.

Why a passkey and not a button. Claude sessions hold CONSOLE_SECRET (so the console
cookie), drive Glen's signed-in Chrome, and hold PG_DSN (so they can write these rows
directly). None of that lets them produce a WebAuthn assertion with user verification,
which needs Glen's face or finger on his own device. So the proof is the device's
signature, kept raw beside the card, and re-checked off this server by
`00 System/scripts/verify_approval.py` against a public key pinned in the vault.

The signed challenge is sha256 of `canonical(card, decision, note)`. Editing the card
text, the decision or the note after the tap breaks the signature, and a card id is
random, so an old signature cannot be moved onto a new card.

Routes (registered from app.py):
  POST /api/approvals                    console key: create a card -> {id, url}
  GET  /api/approvals/<id>               console key: the full record, raw assertion included
  GET  /approve/<id>                     the page Glen opens; the random id is the capability
  POST /approve/<id>/challenge           {decision, note} -> challenge + allowed credentials
  POST /approve/<id>/decide              the signed assertion; verified, then stored once
  GET  /approve/passkey                  register this device's passkey (only while none exists)
  POST /approve/passkey/register
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from datetime import datetime, timezone

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from dashboard import db

DECISIONS = ("approved", "approved_with_changes", "declined")
DECISION_LABELS = {"approved": "Approved", "approved_with_changes": "Approved with changes",
                   "declined": "Declined"}
ALG_ES256 = -7
ALG_EDDSA = -8
MAX_TITLE = 200
MAX_BODY = 8000
MAX_NOTE = 2000
MAX_PILLAR = 40
REGISTER_CHALLENGE = hashlib.sha256(b"remedy-match-approval-passkey-register-v1").digest()

_db_path_fn = None


def set_db_path_fn(fn):
    global _db_path_fn
    _db_path_fn = fn


def _connect():
    return db.connect(_db_path_fn())


def rp_id() -> str:
    return (os.environ.get("APPROVAL_RP_ID") or "illtowell.com").strip()


def origin() -> str:
    return "https://" + rp_id()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def unb64u(s: str) -> bytes:
    s = (s or "").strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def init_tables(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS approval_cards (
        id                 TEXT PRIMARY KEY,
        pillar             TEXT NOT NULL,
        title              TEXT NOT NULL,
        body               TEXT NOT NULL,
        created_at         TEXT NOT NULL,
        status             TEXT NOT NULL,
        decision           TEXT,
        note               TEXT,
        credential_id      TEXT,
        authenticator_data TEXT,
        client_data_json   TEXT,
        signature          TEXT,
        decided_at         TEXT)""")
    cx.execute("""CREATE TABLE IF NOT EXISTS approval_passkeys (
        credential_id TEXT PRIMARY KEY,
        public_key    TEXT NOT NULL,
        alg           INTEGER NOT NULL,
        created_at    TEXT NOT NULL,
        label         TEXT)""")
    # One-time links for registering the first passkey, made with the console key.
    cx.execute("""CREATE TABLE IF NOT EXISTS approval_register_links (
        token      TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        used_at    TEXT)""")
    cx.commit()


# ---- the signed bytes -------------------------------------------------------------

def canonical(card: dict, decision: str, note: str) -> bytes:
    """The exact bytes whose sha256 Glen's device signs. The verify script in the vault
    builds the same bytes on its own; change one, change both."""
    return json.dumps({"v": 1, "card": card["id"], "pillar": card["pillar"],
                       "title": card["title"], "body": card["body"],
                       "decision": decision, "note": note or ""},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def challenge_for(card: dict, decision: str, note: str) -> bytes:
    return hashlib.sha256(canonical(card, decision, note)).digest()


def _clean_note(decision: str, note) -> str:
    note = (note or "").strip() if isinstance(note, str) else ""
    return note if decision == "approved_with_changes" else ""


# ---- verification (pure) ----------------------------------------------------------

class VerifyError(ValueError):
    pass


def load_public_key(spki_b64u: str):
    return serialization.load_der_public_key(unb64u(spki_b64u))


def check_client_data(client_data_json: bytes, *, kind: str, challenge: bytes) -> dict:
    try:
        cd = json.loads(client_data_json.decode("utf-8"))
    except Exception:
        raise VerifyError("client data is not JSON")
    if cd.get("type") != kind:
        raise VerifyError("client data type is not " + kind)
    if cd.get("origin") != origin():
        raise VerifyError("signed on another site")
    if cd.get("crossOrigin"):
        raise VerifyError("signed inside a frame from another site")
    try:
        got = unb64u(cd.get("challenge") or "")
    except Exception:
        raise VerifyError("challenge is not base64url")
    if not secrets.compare_digest(got, challenge):
        raise VerifyError("the signature is for different words")
    return cd


def check_authenticator_data(auth_data: bytes):
    if len(auth_data) < 37:
        raise VerifyError("authenticator data too short")
    if auth_data[:32] != hashlib.sha256(rp_id().encode()).digest():
        raise VerifyError("signed for another site")
    flags = auth_data[32]
    if not flags & 0x01:
        raise VerifyError("no user presence")
    if not flags & 0x04:
        raise VerifyError("no Face ID, Touch ID or device passcode")


def verify_assertion(*, public_key_b64u: str, alg: int, authenticator_data: bytes,
                     client_data_json: bytes, signature: bytes, challenge: bytes):
    check_client_data(client_data_json, kind="webauthn.get", challenge=challenge)
    check_authenticator_data(authenticator_data)
    signed = authenticator_data + hashlib.sha256(client_data_json).digest()
    key = load_public_key(public_key_b64u)
    try:
        if alg == ALG_ES256 and isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, signed, ec.ECDSA(hashes.SHA256()))
        elif alg == ALG_EDDSA and isinstance(key, ed25519.Ed25519PublicKey):
            key.verify(signature, signed)
        else:
            raise VerifyError("unsupported key type")
    except InvalidSignature:
        raise VerifyError("signature does not verify")


# ---- storage ----------------------------------------------------------------------

def _row_card(r) -> dict | None:
    if r is None:
        return None
    keys = ("id", "pillar", "title", "body", "created_at", "status", "decision", "note",
            "credential_id", "authenticator_data", "client_data_json", "signature",
            "decided_at")
    return dict(zip(keys, tuple(r)))


def get_card(cx, card_id: str) -> dict | None:
    return _row_card(cx.execute(
        "SELECT id, pillar, title, body, created_at, status, decision, note, credential_id,"
        " authenticator_data, client_data_json, signature, decided_at"
        " FROM approval_cards WHERE id=?", (card_id,)).fetchone())


def create_card(cx, *, pillar, title, body) -> dict:
    pillar = (pillar or "").strip() if isinstance(pillar, str) else ""
    title = (title or "").strip() if isinstance(title, str) else ""
    body = (body or "").strip() if isinstance(body, str) else ""
    if not pillar or not title or not body:
        raise ValueError("pillar, title and body are required")
    if len(pillar) > MAX_PILLAR or len(title) > MAX_TITLE or len(body) > MAX_BODY:
        raise ValueError("too long")
    cid = secrets.token_urlsafe(16)
    cx.execute("INSERT INTO approval_cards (id, pillar, title, body, created_at, status)"
               " VALUES (?, ?, ?, ?, ?, 'open')", (cid, pillar, title, body, _now()))
    cx.commit()
    return get_card(cx, cid)


def passkeys(cx) -> list:
    return [{"credential_id": r[0], "public_key": r[1], "alg": int(r[2]),
             "created_at": r[3], "label": r[4]}
            for r in cx.execute("SELECT credential_id, public_key, alg, created_at, label"
                                " FROM approval_passkeys ORDER BY created_at").fetchall()]


REGISTER_LINK_HOURS = 24


def create_register_link(cx) -> str:
    token = secrets.token_urlsafe(24)
    cx.execute("INSERT INTO approval_register_links (token, created_at) VALUES (?, ?)",
               (token, _now()))
    cx.commit()
    return token


def register_link_ok(cx, token) -> bool:
    if not isinstance(token, str) or not token:
        return False
    r = cx.execute("SELECT created_at, used_at FROM approval_register_links WHERE token=?",
                   (token,)).fetchone()
    if r is None or r[1]:
        return False
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(r[0])
    except ValueError:
        return False
    return age.total_seconds() < REGISTER_LINK_HOURS * 3600


def register_first_passkey(cx, *, token, credential_id, public_key, alg, client_data_json,
                           label="") -> dict:
    """Only while no passkey exists. Later devices need a card signed by the first one;
    that path is not built yet. The vault pin is the real trust anchor either way."""
    if not register_link_ok(cx, token):
        raise VerifyError("this registration link has expired or was used")
    if passkeys(cx):
        raise VerifyError("a passkey is already registered")
    try:
        alg = int(alg)
        cdj = unb64u(client_data_json)
        cred = unb64u(credential_id)
    except Exception:
        raise VerifyError("bad registration fields")
    if alg not in (ALG_ES256, ALG_EDDSA) or not cred:
        raise VerifyError("unsupported key type")
    check_client_data(cdj, kind="webauthn.create", challenge=REGISTER_CHALLENGE)
    try:
        key = load_public_key(public_key)
    except Exception:
        raise VerifyError("public key does not load")
    if not isinstance(key, (ec.EllipticCurvePublicKey, ed25519.Ed25519PublicKey)):
        raise VerifyError("unsupported key type")
    cx.execute("INSERT INTO approval_passkeys (credential_id, public_key, alg, created_at,"
               " label) SELECT ?, ?, ?, ?, ? WHERE NOT EXISTS"
               " (SELECT 1 FROM approval_passkeys)",
               (b64u(cred), public_key, alg, _now(), (label or "")[:80]))
    cx.execute("UPDATE approval_register_links SET used_at=? WHERE token=?", (_now(), token))
    cx.commit()
    keys = passkeys(cx)
    if len(keys) != 1 or keys[0]["credential_id"] != b64u(cred):
        raise VerifyError("a passkey is already registered")
    return keys[0]


def decide(cx, card_id: str, *, decision, note, credential_id, authenticator_data,
           client_data_json, signature) -> dict:
    card = get_card(cx, card_id)
    if card is None:
        raise LookupError("no such card")
    if card["status"] != "open":
        raise VerifyError("this card is already decided")
    if decision not in DECISIONS:
        raise VerifyError("unknown decision")
    note = _clean_note(decision, note)
    if decision == "approved_with_changes" and not note:
        raise VerifyError("write the change you want")
    if len(note) > MAX_NOTE:
        raise VerifyError("the note is too long")
    keys = {k["credential_id"]: k for k in passkeys(cx)}
    try:
        cred = b64u(unb64u(credential_id))
        ad = unb64u(authenticator_data)
        cdj = unb64u(client_data_json)
        sig = unb64u(signature)
    except Exception:
        raise VerifyError("bad assertion fields")
    key = keys.get(cred)
    if key is None:
        raise VerifyError("that passkey is not registered")
    verify_assertion(public_key_b64u=key["public_key"], alg=key["alg"],
                     authenticator_data=ad, client_data_json=cdj, signature=sig,
                     challenge=challenge_for(card, decision, note))
    cur = cx.execute(
        "UPDATE approval_cards SET status='decided', decision=?, note=?, credential_id=?,"
        " authenticator_data=?, client_data_json=?, signature=?, decided_at=?"
        " WHERE id=? AND status='open'",
        (decision, note, cred, b64u(ad), b64u(cdj), b64u(sig), _now(), card_id))
    cx.commit()
    if cur.rowcount != 1:
        raise VerifyError("this card is already decided")
    return get_card(cx, card_id)


def public_record(card: dict, key: dict | None = None) -> dict:
    """What a pillar fetches. The raw assertion goes with it so the vault script can
    re-check the signature without trusting this server."""
    out = dict(card)
    out["decision_label"] = DECISION_LABELS.get(card.get("decision") or "", "")
    out["rp_id"] = rp_id()
    if key:
        out["passkey_alg"] = key["alg"]
    return out
