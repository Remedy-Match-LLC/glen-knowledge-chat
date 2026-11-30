"""Routes for passkey-signed approval cards. Logic lives in dashboard/approvals.py."""
from __future__ import annotations

import html

from flask import Blueprint, jsonify, request

import dashboard
from dashboard import approvals as A

bp = Blueprint("approvals", __name__)

_PAGE_HEAD = """<!doctype html><html lang=en><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<meta name=robots content="noindex,nofollow">
<title>{title}</title>
<style>
:root{{--bg:#f7f5ef;--fg:#1d2a22;--muted:#5b6a60;--card:#fff;--line:#d9d4c7;--accent:#2f6b47;--bad:#8a2d2d}}
@media (prefers-color-scheme:dark){{:root{{--bg:#121814;--fg:#e8eee9;--muted:#9fb0a5;--card:#1b231e;--line:#2d3a32;--accent:#7cc496;--bad:#e08a8a}}}}
body{{margin:0;background:var(--bg);color:var(--fg);font:17px/1.5 -apple-system,system-ui,sans-serif}}
main{{max-width:640px;margin:0 auto;padding:24px 16px 48px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:18px}}
.pillar{{color:var(--muted);font-size:14px}}
h1{{font-size:22px;margin:4px 0 12px}}
.body{{white-space:pre-wrap;word-wrap:break-word}}
button{{font:inherit;padding:12px 16px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--fg);margin:8px 8px 0 0;cursor:pointer}}
button.primary{{background:var(--accent);color:#fff;border-color:var(--accent)}}
textarea{{width:100%;box-sizing:border-box;min-height:90px;font:inherit;margin-top:12px;padding:10px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--fg)}}
#msg{{margin-top:16px}} .bad{{color:var(--bad)}} .done{{color:var(--accent)}}
</style></head><body><main>"""

_JS_HELPERS = """
function b64u(buf){let s='';const b=new Uint8Array(buf);for(const x of b)s+=String.fromCharCode(x);
 return btoa(s).replace(/\\+/g,'-').replace(/\\//g,'_').replace(/=+$/,'');}
function unb64u(s){s=s.replace(/-/g,'+').replace(/_/g,'/');while(s.length%4)s+='=';
 const t=atob(s);const b=new Uint8Array(t.length);for(let i=0;i<t.length;i++)b[i]=t.charCodeAt(i);return b;}
function webauthnOk(){if(window.PublicKeyCredential&&navigator.credentials)return true;
 say('This page needs Safari. Open the link in Safari, not inside another app.','bad');return false;}
function say(t,cls){const m=document.getElementById('msg');m.textContent=t;m.className=cls||'';}
async function post(url,body){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify(body)});let j={};try{j=await r.json();}catch(e){}if(!r.ok||!j.ok)throw new Error(j.error||('Error '+r.status));return j;}
"""


def _cx():
    cx = A._connect()
    A.init_tables(cx)
    return cx


def _page(title, inner, script=""):
    return (_PAGE_HEAD.format(title=html.escape(title)) + inner
            + ("<script>" + _JS_HELPERS + script + "</script>" if script else "")
            + "</main></body></html>")


def _no_store(resp, status=200):
    if isinstance(resp, str):
        from flask import make_response
        resp = make_response(resp, status)
    resp.headers["Cache-Control"] = "private, no-store"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Frame-Options"] = "DENY"
    return resp


# ---- pillar API (console key) -----------------------------------------------------

@bp.route("/api/approvals", methods=["POST"])
@dashboard.require_console_key
def api_create_card():
    d = request.get_json(silent=True) or {}
    cx = _cx()
    try:
        card = A.create_card(cx, pillar=d.get("pillar"), title=d.get("title"),
                             body=d.get("body"))
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    finally:
        cx.close()
    return jsonify({"ok": True, "id": card["id"],
                    "url": A.origin() + "/approve/" + card["id"]})


@bp.route("/api/approvals/<card_id>", methods=["GET"])
@dashboard.require_console_key
def api_get_card(card_id):
    cx = _cx()
    try:
        card = A.get_card(cx, card_id)
        keys = {k["credential_id"]: k for k in A.passkeys(cx)}
    finally:
        cx.close()
    if card is None:
        return jsonify({"ok": False, "error": "no such card"}), 404
    return _no_store(jsonify({"ok": True,
                              "card": A.public_record(card, keys.get(card["credential_id"]))}))


@bp.route("/api/approvals/register-link", methods=["POST"])
@dashboard.require_console_key
def api_register_link():
    cx = _cx()
    try:
        if A.passkeys(cx):
            return jsonify({"ok": False, "error": "a passkey is already registered"}), 409
        token = A.create_register_link(cx)
    finally:
        cx.close()
    return jsonify({"ok": True, "url": A.origin() + "/approve/passkey?t=" + token})


# ---- Glen's pages -----------------------------------------------------------------

@bp.route("/approve/passkey", methods=["GET"])
def passkey_page():
    token = request.args.get("t", "")
    cx = _cx()
    try:
        has_key = bool(A.passkeys(cx))
        ok = A.register_link_ok(cx, token)
        challenge = A.register_challenge(cx, token) if ok else b""
    finally:
        cx.close()
    if has_key:
        return _no_store(_page("Approval passkey", "<div class=card><h1>Approval passkey</h1>"
                               "<p>A passkey is already registered.</p></div>"))
    if not ok:
        return _no_store(_page("Approval passkey", "<div class=card><h1>Approval passkey</h1>"
                               "<p>This link has expired or was used.</p></div>"), 404)
    inner = ("<div class=card><h1>Set up your approval passkey</h1>"
             "<p>This lets you approve a card with Face ID.</p>"
             "<button class=primary id=go>Create passkey</button><div id=msg></div></div>")
    script = """
const T=%s, RP=%s, CH=%s;
document.getElementById('go').onclick=async()=>{
 if(!webauthnOk())return;
 const btn=document.getElementById('go');btn.disabled=true;
 try{say('Waiting for Face ID...');
  const c=await navigator.credentials.create({publicKey:{rp:{id:RP,name:'Remedy Match approvals'},
   user:{id:new TextEncoder().encode('glen-approvals'),name:'Glen',displayName:'Glen'},
   challenge:unb64u(CH),pubKeyCredParams:[{type:'public-key',alg:-7},{type:'public-key',alg:-8}],
   authenticatorSelection:{userVerification:'required',residentKey:'preferred'},attestation:'none',timeout:120000}});
  const r=c.response;if(!r.getPublicKey)throw new Error('This browser cannot share the passkey key. Try Safari.');
  const pk=r.getPublicKey();
  await post('/approve/passkey/register',{t:T,credential_id:b64u(c.rawId),
   public_key:b64u(pk),alg:r.getPublicKeyAlgorithm(),client_data_json:b64u(r.clientDataJSON),
   label:navigator.platform||''});
  const h=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',pk)))
   .map(x=>x.toString(16).padStart(2,'0')).join('').slice(0,8).toUpperCase();
  say('Passkey saved. Your key code is '+h.slice(0,4)+'-'+h.slice(4)+'.','done');btn.remove();
 }catch(e){btn.disabled=false;say(e.message||String(e),'bad');}};
""" % (_js(token), _js(A.rp_id()), _js(A.b64u(challenge)))
    return _no_store(_page("Approval passkey", inner, script))


@bp.route("/approve/passkey/register", methods=["POST"])
def passkey_register():
    d = request.get_json(silent=True) or {}
    cx = _cx()
    try:
        key = A.register_first_passkey(
            cx, token=d.get("t"), credential_id=d.get("credential_id"),
            public_key=d.get("public_key"), alg=d.get("alg"),
            client_data_json=d.get("client_data_json"), label=d.get("label") or "")
    except A.VerifyError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    finally:
        cx.close()
    return jsonify({"ok": True, "credential_id": key["credential_id"]})


def _js(v) -> str:
    import json
    return json.dumps(v).replace("<", "\\u003c")


@bp.route("/approve/<card_id>", methods=["GET"])
def card_page(card_id):
    cx = _cx()
    try:
        card = A.get_card(cx, card_id)
    finally:
        cx.close()
    if card is None:
        return _no_store(_page("Not found", "<div class=card><p>No such card.</p></div>"), 404)
    if A.card_text_error(card):
        return _no_store(_page("Card refused", "<div class=card><p>This card has hidden"
                               " characters, so it cannot be approved.</p></div>"), 409)
    head = ("<div class=card><div class=pillar>%s</div><h1>%s</h1><div class=body>%s</div>"
            % (html.escape(card["pillar"]), html.escape(card["title"]),
               html.escape(card["body"])))
    if card["status"] != "open":
        note = ("<p>Your change: %s</p>" % html.escape(card["note"])) if card["note"] else ""
        return _no_store(_page(card["title"], head + "<p class=done>%s</p>%s</div>"
                               % (html.escape(A.DECISION_LABELS.get(card["decision"], "")),
                                  note)))
    inner = head + ("<div><button class=primary data-d=approved>Approve</button>"
                    "<button data-d=approved_with_changes>Approve with changes</button>"
                    "<button data-d=declined>Decline</button></div>"
                    "<textarea id=note hidden placeholder='The change you want'></textarea>"
                    "<button id=review hidden>Review my change</button>"
                    "<button class=primary id=send hidden>Approve with this change</button>"
                    "<div id=msg></div></div>")
    script = """
const ID=%s, SHOWN=%s;
const pre={};
// Safari wants Face ID to start straight from a tap, so fetch the fixed challenges now.
async function challenge(decision,note){return post('/approve/'+ID+'/challenge',{decision,note,shown:SHOWN});}
function busy(on){document.querySelectorAll('button').forEach(b=>b.disabled=on);}
async function sign(decision,ch,note){
 if(!webauthnOk())return;
 busy(true);
 try{say('Waiting for Face ID...');
  const a=await navigator.credentials.get({publicKey:{challenge:unb64u(ch.challenge),rpId:ch.rp_id,
   allowCredentials:ch.credential_ids.map(id=>({type:'public-key',id:unb64u(id)})),
   userVerification:'required',timeout:120000}});
  const r=a.response;
  await post('/approve/'+ID+'/decide',{decision,note,credential_id:b64u(a.rawId),
   authenticator_data:b64u(r.authenticatorData),client_data_json:b64u(r.clientDataJSON),
   signature:b64u(r.signature)});
  location.reload();
 }catch(e){busy(false);say(e.message||String(e),'bad');}}
['approved','declined'].forEach(d=>challenge(d,'').then(c=>{pre[d]=c;}).catch(e=>say(e.message,'bad')));
document.querySelectorAll('button[data-d]').forEach(b=>b.onclick=()=>{
 const d=b.dataset.d;
 if(d==='approved_with_changes'){document.getElementById('note').hidden=false;
  document.getElementById('review').hidden=false;document.getElementById('note').focus();return;}
 if(!pre[d]){say('Still loading. Tap again in a moment.','bad');return;}
 sign(d,pre[d],'');});
let changes=null;
document.getElementById('review').onclick=async()=>{
 busy(true);
 try{changes=await challenge('approved_with_changes',document.getElementById('note').value);
  document.getElementById('note').readOnly=true;document.getElementById('review').hidden=true;
  document.getElementById('send').hidden=false;say('Your change: '+changes.note);busy(false);
 }catch(e){busy(false);say(e.message||String(e),'bad');}};
document.getElementById('send').onclick=()=>sign('approved_with_changes',changes,changes.note);
""" % (_js(card_id), _js(A.shown_digest(card)))
    return _no_store(_page(card["title"], inner, script))


@bp.route("/approve/<card_id>/challenge", methods=["POST"])
def card_challenge(card_id):
    d = request.get_json(silent=True) or {}
    decision = d.get("decision")
    cx = _cx()
    try:
        card = A.get_card(cx, card_id)
        keys = A.passkeys(cx)
    finally:
        cx.close()
    if card is None:
        return jsonify({"ok": False, "error": "no such card"}), 404
    if card["status"] != "open":
        return jsonify({"ok": False, "error": "this card is already decided"}), 409
    if decision not in A.DECISIONS:
        return jsonify({"ok": False, "error": "unknown decision"}), 400
    if A.card_text_error(card):
        return jsonify({"ok": False, "error": "this card's text has hidden characters"}), 409
    if not keys:
        return jsonify({"ok": False, "error": "no passkey is set up yet"}), 409
    shown = d.get("shown")
    if not isinstance(shown, str) or not A.secrets.compare_digest(shown, A.shown_digest(card)):
        return jsonify({"ok": False,
                        "error": "This card changed after you opened it. Reload and read it again."}), 409
    note = A._clean_note(decision, d.get("note"))
    err = A.note_error(decision, note)
    if err:
        return jsonify({"ok": False, "error": err}), 400
    return jsonify({"ok": True, "rp_id": A.rp_id(), "note": note,
                    "challenge": A.b64u(A.challenge_for(card, decision, note)),
                    "credential_ids": [k["credential_id"] for k in keys]})


@bp.route("/approve/<card_id>/decide", methods=["POST"])
def card_decide(card_id):
    d = request.get_json(silent=True) or {}
    cx = _cx()
    try:
        A.decide(cx, card_id, decision=d.get("decision"), note=d.get("note"),
                 credential_id=d.get("credential_id"),
                 authenticator_data=d.get("authenticator_data"),
                 client_data_json=d.get("client_data_json"), signature=d.get("signature"))
    except LookupError:
        return jsonify({"ok": False, "error": "no such card"}), 404
    except A.VerifyError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    finally:
        cx.close()
    return jsonify({"ok": True})
