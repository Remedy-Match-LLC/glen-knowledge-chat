"""Local-only Biofield Analysis viewer (runs on Glen's Mac).

Reads the FileMaker snapshot in chat_log.db (`fmp_snap_*` tables) and serves the
layer-ordered Causal Chain Report + remedy schedule in the browser. All patient
data stays on this machine — DO NOT deploy this to a server.

Setup / refresh:
  1. Open the New App "Remedy Match.fmp12" in FileMaker Pro 18 Advanced.
  2. Extract:  ~/.venvs/fmp-ingest/bin/python3 \
       "$HOME/AI-Training/02 Skills/fmp-applescript-extract.py" \
       --database 'Remedy Match.fmp12' --source newapp \
       --tables clients,client_biofield_test,client_active_main_stress,\
client_active_stress_affects,client_causal_chain,client_causal_chain_sec_affects,\
client_nosode,client_remedy,client_foods,products,products_phases,products_systems,products_items
  3. Load + serve:  python3 biofield_local_app.py --load

Then open http://127.0.0.1:8011
"""
import argparse
import datetime
import logging
import datetime as _dt_mod
import os
import sys
import re
import sqlite3
import time
from urllib.parse import quote, quote_plus, urlencode
import requests

from flask import Flask, Response, jsonify, redirect, request, send_from_directory

from dashboard import (biofield_fee, biofield_handoff, biofield_invoice, biofield_progress,
                       biofield_requests)
from dashboard import local_tool_pass as _ltp
from dashboard.biofield_report import causal_chain_report, list_tests
from dashboard.biofield_report_html import (
    render_author_html, render_e4l_panel, render_fee_panel, render_invoice_page,
    render_list_html, render_report_html, render_stress_panel, render_suggest_panel,
    render_layer_candidates_panel)
from dashboard.biofield_e4l import (
    _db_path as _e4l_db_path, fetch_live as _fetch_live,
    scan_context as _scan_context, search_clients as _search_clients)
from dashboard.biofield_narrative import (
    fmt_saved_hst, generate_narrative, generate_video_script, get_narrative,
    get_notes, get_notes_updated, get_video_script, save_narrative, save_notes,
    save_video_script)
from dashboard.biofield_authoring import (
    add_chain_row, authored_report, confirm_all, confirm_row, create_test,
    delete_chain_row, delete_test, get_no_charge, list_authored, merge_dosing,
    remedy_catalog, set_no_charge,
    remove_remedy_preserving_layer,
    remedy_dosing, resolve_remedy_name, resolve_stress_name, stress_suggestions,
    stress_vocab, update_chain_row, update_header, update_terrain,
    set_terrain_field, terrain_state, set_layer_balanced, apply_voice_fields,
    mark_handsfree)
from dashboard.biofield_dimensions import (
    DEPTH_KEY, dimension_values, seed_dimensions, tag as dim_tag)
from dashboard.biofield_interpret import interpret_transcript
from dashboard.biofield_report_present import render_present
from dashboard.biofield_report_pdf import report_pdf_bytes, save_report_pdf

AUDIO_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "biofield-audio")


def _layer_int(v):
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def _safe_int(v, default):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def openai_complete(system, user):
    """Default narrative LLM. Needs OPENAI_API_KEY in env (run via `doppler run`)."""
    import openai
    model = os.environ.get("BIOFIELD_NARRATIVE_MODEL", "gpt-4o")
    resp = openai.OpenAI().chat.completions.create(
        model=model,
        temperature=0.4,  # grounded, less flowery
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}])
    return resp.choices[0].message.content


def openai_json(system, user):
    """Deterministic JSON completion for the transcript interpreter (temp 0, JSON mode)."""
    import openai
    model = os.environ.get("BIOFIELD_NARRATIVE_MODEL", "gpt-4o")
    resp = openai.OpenAI().chat.completions.create(
        model=model, temperature=0, response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system},
                  {"role": "user", "content": user}])
    return resp.choices[0].message.content


def elevenlabs_tts(text):
    """Render text to mp3 bytes in Glen's cloned voice. Needs ELEVENLABS_API_KEY."""
    import requests
    voice = os.environ.get("ELEVENLABS_VOICE_ID", "jFxSqMckq2I4mET3C5QC")
    r = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
        headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"],
                 "Content-Type": "application/json", "Accept": "audio/mpeg"},
        json={"text": text, "model_id": "eleven_multilingual_v2",
              "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}},
        timeout=180)
    r.raise_for_status()
    return r.content


def deepgram_temp_key():
    """Mint a short-lived (1h) Deepgram key so the long-lived key never reaches the
    browser. Needs DEEPGRAM_API_KEY in env (run via `doppler run`)."""
    import requests
    h = {"Authorization": "Token " + os.environ["DEEPGRAM_API_KEY"]}
    pid = requests.get("https://api.deepgram.com/v1/projects", headers=h,
                       timeout=20).json()["projects"][0]["project_id"]
    r = requests.post(f"https://api.deepgram.com/v1/projects/{pid}/keys", headers=h, timeout=20,
                      json={"comment": "biofield-live-session", "scopes": ["usage:write"],
                            "time_to_live_in_seconds": 3600})
    r.raise_for_status()
    return r.json()["key"]


def deepgram_browser_token():
    """Token for the browser's Deepgram socket. Prefer a short-lived key; fall back to
    the env key if this key lacks key-management scope (fine: localhost-only tool, the
    token only ever reaches Glen's own browser)."""
    try:
        return deepgram_temp_key()
    except Exception:
        return os.environ["DEEPGRAM_API_KEY"]


def _default_fetch_animal_owner(email):
    """The first name of an animal client's owner: the first caregiver on the prod
    portal who shares with them. "" when there is none or prod cannot be reached."""
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip()
    if not email:
        return ""
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        url = f"{base}/api/console/biofield-portal?" + urllib.parse.urlencode({"email": email})
        req = urllib.request.Request(url, headers={"X-Console-Key": key})
        cgs = _json.load(urllib.request.urlopen(req, timeout=20)).get("caregivers") or []
    except Exception:
        return ""
    for cg in cgs:
        name = (cg.get("name") or "").strip()
        if name:
            return name
    return ""


def _history_may_be_arriving(cx, test_id, profile, now=None):
    """True when an authored test is under a minute old and its client's profile has
    no conditions yet. Glen, 2026-12-14 (card #1151): intake 78 opened 23 seconds
    before the client's history reached the console, so the Clinical Summary was empty
    and read as "no history". Never raises; any doubt returns False."""
    try:
        if (profile or {}).get("conditions"):
            return False
        tid = str(test_id or "")
        if not tid.startswith("a") or not tid[1:].isdigit():
            return False
        row = cx.execute("SELECT created_at FROM biofield_auth_tests WHERE id=?",
                         (int(tid[1:]),)).fetchone()
        if not row or not row[0]:
            return False
        created = _dt_mod.datetime.fromisoformat(str(row[0]).replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=_dt_mod.timezone.utc)
        now = now or _dt_mod.datetime.now(_dt_mod.timezone.utc)
        return 0 <= (now - created).total_seconds() < 60
    except Exception:  # noqa: BLE001
        return False


def _default_fetch_profile(email):
    """Pull the prod consolidated clinical profile (People + all portal forms)."""
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip()
    if not email:
        return {}
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        url = (f"{base}/api/console/clinical-profile/" + urllib.parse.quote(email, safe="")
               + "?key=" + urllib.parse.quote(key))
        req = urllib.request.Request(url, headers={"X-Console-Key": key})
        return _json.load(urllib.request.urlopen(req, timeout=20)).get("profile", {})
    except Exception:
        # None, not {}. A reachable console returns a profile carrying at least the
        # email, so {} used to mean BOTH "this client has nothing on file" and "prod
        # is restarting". The authoring page rendered an empty Clinical summary for
        # the second case and Glen read it as a client with no history (2026-09-16).
        return None


def _default_fetch_fmp_history(email):
    """The client's FileMaker order history from prod, which matches emails found later
    for rows that had none. A list (maybe empty) on success, None on any failure so the
    caller can fall back to the local copy and say so. The key goes in the header only."""
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip().lower()
    if not email:
        return []
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        _u = urllib.parse.urlsplit(base)
        if not (_u.scheme == "https" or (_u.scheme == "http" and _u.hostname == "127.0.0.1")):
            return None     # the key never travels in clear text
        url = base + "/api/console/fmp-orders?email=" + urllib.parse.quote(email)
        req = urllib.request.Request(url, headers={"X-Console-Key": key})

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            # A redirect would carry the key header to wherever it points (review round 2).
            def redirect_request(self, *a, **k):
                return None
        data = _json.load(urllib.request.build_opener(_NoRedirect).open(req, timeout=15))
        if not data.get("ok") or not isinstance(data.get("results"), list):
            return None
        return data["results"]
    except Exception:
        return None


def _default_fetch_recent_comms(email):
    """Best-effort: pull a client's windowed recent comms from the prod endpoint.
    Returns None on any failure (incl. missing CONSOLE_SECRET -> no network call), so
    "Mine recent comms" can say it could not reach them. {} used to mean both "could not
    reach" and "nothing there" (Glen, Josie Gagnon, 2026-10-16). Callers still `or {}`."""
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip()
    if not email:
        return {}
    # Restored 2026-09-30: cfdaf40d (27 Aug) inserted the photo fetcher here and cut this
    # body, so every real email returned None and "Mine recent comms" found nothing.
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        url = (f"{base}/api/people/recent-comms?key=" + urllib.parse.quote(key)
               + "&q=" + urllib.parse.quote(email))
        req = urllib.request.Request(url, headers={"X-Console-Key": key})
        return _json.load(urllib.request.urlopen(req, timeout=20)) or {}
    except Exception:
        return None


def _handoff_counts(content):
    """What the hand-off pushed, for its message: remedies and the layers they sit on.
    Counted from the pushed rows, so a remedy whose Analysis section is off is not
    counted. One row per remedy; rows sharing a Head are one layer, as the report
    groups them (Glen, 2026-12-21: "7 layers pushed" was 7 remedies on 6 layers)."""
    from dashboard.biofield_report_html import group_layers
    rows = [{"head": L.get("title") or ""} for L in (content or {}).get("layers") or []
            if (L.get("remedy") or "").strip()]
    return {"remedy_count": len(rows), "layer_count": len(group_layers(rows))}


def _default_fetch_client_photo(email, client_id=None):
    """Pull the portal's current client photo + nondestructive framing. With client_id,
    that person's own photo (client_identity_photos), never the email-keyed one."""
    import base64 as _b64
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip().lower()
    if not email:
        return None
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        # The key goes in the header only: a credential in a URL lands in server logs.
        url = base + "/api/console/client-photo?email=" + urllib.parse.quote(email)
        if client_id:
            url += "&client_id=" + urllib.parse.quote(str(client_id))
        req = urllib.request.Request(url, headers={"X-Console-Key": key})
        data = _json.load(urllib.request.urlopen(req, timeout=20))
        if not data.get("ok") or not data.get("image"):
            return None
        data["blob"] = _b64.b64decode(data.pop("image"))
        return data
    except Exception:
        return None


def _fetch_life_stress_curation(email):
    """Best-effort: pull a client's Life Stress curation from the prod console
    endpoint (built in Task 2). Returns the curation dict, or None on any failure
    (blank email, missing CONSOLE_SECRET, non-200, timeout, exception, or no
    curation on file) -- never blocks the report."""
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip().lower()
    if not email:
        return None
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        url = (f"{base}/api/console/life-stress-curation/" + urllib.parse.quote(email)
               + "?key=" + urllib.parse.quote(key))
        req = urllib.request.Request(url, headers={"X-Console-Key": key})
        data = _json.load(urllib.request.urlopen(req, timeout=20))
        return data.get("curation")
    except Exception:
        return None

def _fetch_intake_answers(email):
    """Best-effort: a client's intake answers from the prod console endpoint, for the
    Kloud program's fallback phase when no test gives one. The diet section it once
    also fed left the reports on 2026-10-21. None on any failure, so it never blocks the report. The key goes in
    a header only, never in the URL."""
    import json as _json
    import urllib.parse
    import urllib.request
    email = (email or "").strip().lower()
    if not email:
        return None
    try:
        key = os.environ["CONSOLE_SECRET"]
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        req = urllib.request.Request(
            f"{base}/api/console/intake/" + urllib.parse.quote(email),
            headers={"X-Console-Key": key})

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            # A redirect would carry the key header to wherever it points (review round 2).
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(_NoRedirect)
        data = _json.load(opener.open(req, timeout=5))
        from dashboard.diet_guidance import report_fallback_answers
        return report_fallback_answers(data)
    except Exception:
        return None


def _kloud_program(cx, test_id, rep=None, email=""):
    """(label, where the Phase came from) for the Kloud mat (Glen, 2026-10-18), or
    ("", "") with no Phase anywhere. The Intake form is fetched only as the last step."""
    from dashboard.kloud_program import program_label, resolve
    rep = rep or {}
    email = email or (rep.get("client") or {}).get("email") or ""

    def intake():
        if "intake_answers" in rep:
            return rep["intake_answers"]
        return _fetch_intake_answers(email)
    phase, source = resolve(cx, test_id, rep.get("phase"), intake, email,
                            rep.get("date") or "")
    return program_label(phase), source


def _kloud_program_if_ticked(cx, test_id, rep):
    """The program only when the plan has a Kloud line, so a plan without one never
    looks anything up (review round 1)."""
    from dashboard.biofield_plan_report import kloud_lines, plan
    if not kloud_lines(plan(cx, test_id)):
        return ""
    return _kloud_program(cx, test_id, rep)[0]


DEFAULT_DB = os.environ.get(
    "BIOFIELD_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_log.db"))

# --- Task 5: Practice Better intake paste / parse / review / import page.
# Static body + script for GET /intake-import. Kept as plain (non f-string) module
# constants so the JS's own {}/`` characters never collide with Python formatting;
# the one dynamic value (the INTAKE_FORM schema) is concatenated in as a JSON blob
# by the route, not interpolated into these strings.
_INTAKE_IMPORT_BODY = """
<p><a href="/">&larr; All tests</a></p>
<h1>Import a Practice Better intake</h1>
<p class=sub>Paste a client's Practice Better intake export below, parse it, review and
edit every field, then import it to the client's portal record.</p>

<style>
 .ii-row{display:flex;gap:16px;flex-wrap:wrap;margin:0 0 16px}
 .ii-col{flex:1 1 320px;min-width:280px}
 .ii-col>label{display:block;margin:0 0 6px;color:var(--muted);font-size:13px}
 #pb-text{min-height:260px;width:100%}
 #pb-email{width:100%}
 .intake-sec{margin:0 0 22px}
 .intake-sec h2{margin:0 0 10px;text-transform:none;letter-spacing:0;color:var(--fg);font-size:16px}
 .intake-field{margin:0 0 14px}
 .intake-field>label{display:block;font-weight:600;margin:0 0 5px;color:var(--fg);font-size:14px}
 .intake-help{color:var(--muted);font-size:12px;margin:2px 0 6px}
 .intake-input{width:100%;background:#0c0e12;color:var(--fg);border:1px solid var(--line);
   border-radius:8px;padding:8px 10px;font:inherit;box-sizing:border-box}
 textarea.intake-input{resize:vertical;min-height:70px}
 .intake-scale{display:flex;flex-direction:column;gap:4px}
 .intake-scale-opt{display:flex;align-items:flex-start;gap:8px;font-size:13px;margin:2px 0;font-weight:400}
 .intake-scale-opt input{margin-top:3px}
 .intake-table-wrap{border:1px solid var(--line);border-radius:8px;padding:10px;background:#13161c}
 .intake-row{display:flex;flex-wrap:wrap;gap:8px;align-items:flex-end;padding:8px 0;
   border-bottom:1px dashed var(--line)}
 .intake-row:last-of-type{border-bottom:0}
 .intake-col{flex:1 1 120px;min-width:100px}
 .intake-col>label{display:block;font-size:11px;color:var(--muted);margin:0 0 3px;font-weight:600}
 #parse-status,#import-status{margin-top:8px;font-size:13px}
 #parse-status.ok,#import-status.ok{color:var(--ok)}
 #parse-status.err,#import-status.err{color:#e0546a}
</style>

<div class=ii-row>
 <div class=ii-col>
  <label for=pb-text>Paste the Practice Better intake export</label>
  <textarea id=pb-text class=intake-input placeholder="Paste the full intake text here&hellip;"></textarea>
 </div>
 <div class=ii-col>
  <label for=pb-email>Client email</label>
  <input id=pb-email class=intake-input type=email placeholder="client@example.com">
  <div class=btnrow><button id=parse-btn class=btn type=button>Parse</button></div>
  <p id=parse-status class=food></p>
 </div>
</div>

<div id=intake-form-host></div>
<p id=import-status></p>
"""

_INTAKE_IMPORT_JS = """
function iiEl(tag, cls, text){
  const e = document.createElement(tag);
  if(cls) e.className = cls;
  if(text !== undefined && text !== null) e.textContent = text;
  return e;
}

async function iiPost(path, body){
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body)});
  const d = await r.json().catch(()=>({}));
  return {ok: r.ok, status: r.status, data: d};
}

let iiGetters = {};

async function iiParse(){
  const text = document.getElementById("pb-text").value.trim();
  const status = document.getElementById("parse-status");
  const host = document.getElementById("intake-form-host");
  status.className = "food";
  status.textContent = "";
  if(!text){
    status.className = "err";
    status.textContent = "Paste some intake text first.";
    return;
  }
  const btn = document.getElementById("parse-btn");
  btn.disabled = true;
  status.textContent = "Parsing\\u2026";
  try{
    const r = await iiPost("/intake-import/parse", {text: text});
    if(r.data && r.data.error){
      status.className = "err";
      status.textContent = "Parse failed: " + r.data.error;
      return;
    }
    const answers = (r.data && r.data.answers) || {};
    const emailInput = document.getElementById("pb-email");
    if(!emailInput.value.trim() && answers.email){
      emailInput.value = answers.email;
    }
    iiBuildForm(host, answers);
    status.className = "ok";
    status.textContent = "Parsed. Review and edit the fields below, then import.";
  }catch(e){
    status.className = "err";
    status.textContent = "Parse failed: " + e;
  }finally{
    btn.disabled = false;
  }
}

function iiBuildForm(host, answers){
  host.innerHTML = "";
  iiGetters = {};
  const getters = iiGetters;
  INTAKE_FORM.sections.forEach(function(sec){
    const fields = (sec.fields || []).filter(function(f){ return f.type !== "consent"; });
    if(!fields.length) return;
    const secWrap = iiEl("div", "intake-sec");
    secWrap.appendChild(iiEl("h2", null, sec.title || ""));
    fields.forEach(function(f){
      secWrap.appendChild(iiRenderField(f, answers[f.id], getters));
    });
    host.appendChild(secWrap);
  });
  const importBtn = iiEl("button", "btn", "Import to portal");
  importBtn.type = "button";
  importBtn.addEventListener("click", iiImport);
  host.appendChild(importBtn);
}

function iiCollectAnswers(){
  const out = {};
  Object.keys(iiGetters).forEach(function(fid){ out[fid] = iiGetters[fid](); });
  return out;
}

async function iiImport(){
  const status = document.getElementById("import-status");
  const email = document.getElementById("pb-email").value.trim();
  status.className = "food";
  status.textContent = "";
  if(!email){
    status.className = "err";
    status.textContent = "Client email is required to import.";
    return;
  }
  const answers = iiCollectAnswers();
  status.textContent = "Importing\\u2026";
  try{
    const r = await iiPost("/intake-import/submit", {email: email, answers: answers});
    if(r.ok && r.data && r.data.ok){
      status.className = "ok";
      status.textContent = "Imported to the portal record for " + email + ".";
    } else {
      status.className = "err";
      status.textContent = "Import failed: " + ((r.data && r.data.error) || ("status " + r.status));
    }
  }catch(e){
    status.className = "err";
    status.textContent = "Import failed: " + e;
  }
}

// Builds one field's element for any INTAKE_FORM field type (mirrors the portal
// intake card renderer in static/client-portal.html: renderIntakeField), wiring
// its getter into `getters`. Built entirely via createElement/textContent --
// never innerHTML -- since the values come from LLM-parsed pasted text.
function iiRenderField(f, val, getters){
  const ftype = f.type;
  const wrap = iiEl("div", "intake-field");
  wrap.appendChild(iiEl("label", null, f.label + (f.required ? " *" : "")));
  if(f.help) wrap.appendChild(iiEl("p", "intake-help", f.help));

  if(ftype === "table"){
    const tableWrap = iiEl("div", "intake-table-wrap");
    const rowsBox = iiEl("div");
    tableWrap.appendChild(rowsBox);
    const rows = [];
    const columns = f.columns || [];

    const addRow = function(rowVal){
      const row = iiEl("div", "intake-row");
      const colGetters = {};
      columns.forEach(function(col){
        const colWrap = iiEl("div", "intake-col");
        colWrap.appendChild(iiEl("label", null, col.label || ""));
        let input;
        if(col.type === "single_choice"){
          input = document.createElement("select");
          input.className = "intake-input";
          const blank = document.createElement("option");
          blank.value = ""; blank.textContent = "Select\\u2026";
          input.appendChild(blank);
          (col.options || []).forEach(function(opt){
            const o = document.createElement("option");
            o.value = opt; o.textContent = opt;
            input.appendChild(o);
          });
          input.value = (rowVal && rowVal[col.id]) || "";
          colGetters[col.id] = function(){ return input.value || ""; };
        } else if(col.type === "number"){
          input = document.createElement("input");
          input.type = "number";
          input.className = "intake-input";
          input.value = (rowVal && rowVal[col.id] != null) ? rowVal[col.id] : "";
          colGetters[col.id] = function(){ return input.value === "" ? null : Number(input.value); };
        } else {
          input = document.createElement("input");
          input.type = "text";
          input.className = "intake-input";
          input.value = (rowVal && rowVal[col.id]) || "";
          colGetters[col.id] = function(){ return input.value; };
        }
        colWrap.appendChild(input);
        row.appendChild(colWrap);
      });
      const rowEntry = {getters: colGetters};
      const removeBtn = iiEl("button", "btn ghost", "Remove");
      removeBtn.type = "button";
      removeBtn.style.cssText = "padding:6px 12px;font-size:.82rem;flex:0 0 auto;align-self:center";
      removeBtn.addEventListener("click", function(){
        const idx = rows.indexOf(rowEntry);
        if(idx > -1) rows.splice(idx, 1);
        row.remove();
      });
      row.appendChild(removeBtn);
      rows.push(rowEntry);
      rowsBox.appendChild(row);
    };

    const addBtn = iiEl("button", "btn ghost", "Add row");
    addBtn.type = "button";
    addBtn.style.cssText = "margin-top:8px;padding:7px 14px;font-size:.85rem";
    addBtn.addEventListener("click", function(){ addRow(null); });
    tableWrap.appendChild(addBtn);
    (Array.isArray(val) ? val : []).forEach(function(rv){ addRow(rv); });

    wrap.appendChild(tableWrap);
    getters[f.id] = function(){
      return rows.map(function(re){
        const obj = {};
        Object.keys(re.getters).forEach(function(cid){ obj[cid] = re.getters[cid](); });
        return obj;
      });
    };
    return wrap;
  }

  if(ftype === "scale"){
    const group = iiEl("div", "intake-scale");
    (f.options || []).forEach(function(opt){
      const optLabel = iiEl("label", "intake-scale-opt");
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "intake-scale-" + f.id;
      radio.value = String(opt.value);
      if(val === opt.value) radio.checked = true;
      optLabel.appendChild(radio);
      optLabel.appendChild(iiEl("span", null, opt.value + ": " + opt.label));
      group.appendChild(optLabel);
    });
    wrap.appendChild(group);
    getters[f.id] = function(){
      const checked = group.querySelector("input[type=radio]:checked");
      return checked ? Number(checked.value) : null;
    };
    return wrap;
  }

  if(ftype === "single_choice"){
    const select = document.createElement("select");
    select.className = "intake-input";
    const blank = document.createElement("option");
    blank.value = ""; blank.textContent = "Select\\u2026";
    select.appendChild(blank);
    (f.options || []).forEach(function(opt){
      const o = document.createElement("option");
      o.value = opt; o.textContent = opt;
      select.appendChild(o);
    });
    select.value = (typeof val === "string") ? val : "";
    wrap.appendChild(select);
    getters[f.id] = function(){ return select.value || ""; };
    return wrap;
  }

  if(ftype === "textarea"){
    const ta = document.createElement("textarea");
    ta.className = "intake-input";
    ta.rows = 3;
    ta.value = (typeof val === "string") ? val : "";
    wrap.appendChild(ta);
    getters[f.id] = function(){ return ta.value; };
    return wrap;
  }

  const input = document.createElement("input");
  input.className = "intake-input";
  let inputType = "text";
  if(ftype === "email" || ftype === "tel" || ftype === "date" || ftype === "number") inputType = ftype;
  input.type = inputType;
  if(ftype === "number"){
    input.value = (val != null) ? val : "";
    getters[f.id] = function(){ return input.value === "" ? null : Number(input.value); };
  } else {
    input.value = (typeof val === "string") ? val : "";
    getters[f.id] = function(){ return input.value; };
  }
  wrap.appendChild(input);
  return wrap;
}

document.getElementById("parse-btn").addEventListener("click", iiParse);
"""


def _redact_key_in_path(line: str) -> str:
    """Blank out `key=...` in a request line before it reaches a log.

    The redirect below takes the key out of the URL after the first request, but
    that FIRST request still carries it, and a log is forever. Redacting here
    means the secret never reaches the file at all."""
    return re.sub(r"(?i)([?&](?:key|pass)=)[^&\s]*", r"\1REDACTED", line)


def _url_without_key() -> str:
    """The current URL with `key` removed and every other parameter kept."""
    args = {k: v for k, v in request.args.items(True) if k != "key"}
    qs = urlencode(args)
    return request.path + (("?" + qs) if qs else "")


# ── The private link (Tailscale). Glen, 2026-11-19: "Give Rae's computer a private,
#    locked link to your Mac." The tool also listens on the Mac's Tailscale address,
#    never 0.0.0.0 and never the home network. A request that came in that way is
#    marked in its WSGI environ, and _tailnet_gate alone decides whether it gets in.
_TAILNET_ENVIRON = "rm.local_tool.tailnet"
_TAILNET_HOST_ENVIRON = "rm.local_tool.tailnet_host"

_TAILNET_STYLE = ("<style>body{font:16px/1.5 system-ui,sans-serif;margin:0;padding:48px 16px;"
                  "background:#faf8f4;color:#2b2b2b}main{max-width:34rem;margin:0 auto}"
                  "a{color:#2f6b4f}@media (prefers-color-scheme:dark){body{background:"
                  "#1c1d1f;color:#e8e6e1}a{color:#8fc9a8}}</style>")

_TAILNET_REFUSED = ("<!doctype html><html lang=en><head><meta charset=utf-8>"
                    "<meta name=viewport content='width=device-width,initial-scale=1'>"
                    "<meta name=referrer content=no-referrer><title>Open from the console"
                    "</title>" + _TAILNET_STYLE + "</head><body><main>"
                    "<h1>Open this from the console</h1><p>This link works once and only "
                    "for two minutes. Go back to the console and click the tab again.</p>"
                    "</main></body></html>")

_TAILNET_OPENING = ("<!doctype html><html lang=en><head><meta charset=utf-8>"
                    "<meta name=viewport content='width=device-width,initial-scale=1'>"
                    "<meta name=referrer content=no-referrer>"
                    "<meta http-equiv=refresh content='0;url={href}'><title>Opening</title>"
                    + _TAILNET_STYLE + "</head><body><main><p>Opening. "
                    "<a href='{href}'>Continue</a> if nothing happens.</p></main>"
                    "<script>location.replace({js})</script></body></html>")


class _TailnetMarker:
    """WSGI wrapper for the Tailscale listener: marks each request as remote."""

    def __init__(self, app, host):
        self.app, self.host = app, host

    def __call__(self, environ, start_response):
        environ[_TAILNET_ENVIRON] = True
        environ[_TAILNET_HOST_ENVIRON] = self.host
        return self.app(environ, start_response)


def _serve_tailnet(app, host, port, retry_s=30):
    """Listen on the Tailscale address in a daemon thread. Tailscale may come up after
    launchd starts this server, so a bind that fails is retried, not fatal."""
    import threading
    from werkzeug.serving import make_server

    def _loop():
        while True:
            try:
                srv = make_server(host, port, _TailnetMarker(app, host), threaded=True)
            except (OSError, SystemExit) as e:
                # werkzeug's make_server turns a bind failure into SystemExit,
                # which would end this thread for good (round-2 review).
                print(f"[tailnet] cannot listen on {host}:{port} yet ({e}); "
                      f"retrying in {retry_s}s", flush=True)
                time.sleep(retry_s)
                continue
            print(f"[tailnet] listening on http://{host}:{port}", flush=True)
            srv.serve_forever()
    threading.Thread(target=_loop, daemon=True).start()


HEARTBEAT = os.path.expanduser("~/AI-Training/00 System/biofield-local-server-heartbeat.json")


def _write_heartbeat(path: str = HEARTBEAT, port: int = 0) -> None:
    """Record that this server is alive. Best-effort, never raises.

    launchd keeps this job with KeepAlive, so it only exits when something kills
    it, and its last exit status stays non-zero forever. job-health then reported
    it red for days while it was serving perfectly. An exit code is the wrong
    question for a daemon; "is it still writing" is the right one."""
    try:
        import json as _json
        with open(path, "w") as f:
            _json.dump({"at": datetime.datetime.now().isoformat(),
                        "pid": os.getpid(), "port": port}, f)
    except Exception as e:  # noqa: BLE001 — monitoring must not kill the server
        print(f"[heartbeat] write failed: {e!r}", flush=True)


def _start_heartbeat(port: int, every_s: int = 300) -> None:
    """Touch the heartbeat now and every few minutes, on a daemon thread."""
    import threading

    def _loop():
        while True:
            _write_heartbeat(HEARTBEAT, port)
            time.sleep(every_s)
    _write_heartbeat(HEARTBEAT, port)
    threading.Thread(target=_loop, daemon=True).start()


def _install_log_redaction() -> None:
    """Stop werkzeug's access log writing the console key to disk."""
    class _Redact(logging.Filter):
        def filter(self, record):
            if isinstance(record.msg, str):
                record.msg = _redact_key_in_path(record.msg)
            if record.args:
                record.args = tuple(
                    _redact_key_in_path(a) if isinstance(a, str) else a
                    for a in record.args)
            return True
    logging.getLogger("werkzeug").addFilter(_Redact())


# The subject resolutions that name the intake's own E4L client.
_RESOLVED = ("id", "email+name", "email+first")

_SPECIES_UNKNOWN = ("This client's species is unknown, so Functional Formulations "
                    "were left off. Record person or animal, then add them again "
                    "(Glen, 2026-10-01: ask me first).")

_ANIMAL_ONLY = ("This client is an animal. The automated program suggests infoceuticals "
                "only for an animal, never a Functional Formulation (Glen, 2026-11-21).")


def create_app(db_path=DEFAULT_DB, complete=None, tts=None, deepgram_token=None,
               interpret_complete=None, scan_lookup=None, client_search=None,
               fetch_runner=None, fetch_profile=None, fetch_recent_comms=None,
               fetch_client_photo=None, fetch_animal_owner=None,
               e4l_db=None, fee_get=None, fee_set=None, fee_clear=None,
               invoice_fetch_catalog=None, invoice_create=None, invoice_link=None,
               invoice_paid_check=None, invoice_latest=None, client_orders=None,
               caregiver_billing=None,
               ingredients_db=None,
               portal_link_fetch=None, auto_publish=None, fetch_fmp_history=None,
               client_gmail=None, records_reader=None,
               progress_orders=None, invoice_publish=None, invoice_send=None,
               order_fetch=None):
    app = Flask(__name__)
    # The clinical-tags ledger lives in the SEPARATE local e4l.db (not the app's chat_log.db).
    e4l_db = e4l_db or _e4l_db_path()

    # The animal rule for every scan-based suggestion (Glen, 2026-09-18; Sasha
    # Takahashi, a cat, 2026-09-21). biofield_stress knows nothing of e4l.db or the
    # catalog, so it is told here how to recognise an animal's test and which
    # infoceutical covers each code. Species comes from e4l.db, the store _animal_for
    # already reads; chat_log.db on Glen's Mac has no client_species table.
    # Species follows the intake's OWN E4L client, not its email. Skylar Verches, a
    # dog, was started from her owner's email, so an email lookup read the owner as
    # Human and every surface offered FFs (Glen, 2026-11-06). One identity, one
    # species read, one predicate for every recommendation surface.
    def _intake_ident(cx, tid):
        """(email, name, e4l_client_id) stored on an authored intake."""
        try:
            row = cx.execute("SELECT email, name, e4l_client_id FROM biofield_auth_tests "
                             "WHERE id=?", (int(str(tid).lstrip("a") or 0),)).fetchone()
        except sqlite3.OperationalError:          # an old table with no e4l_client_id
            row = cx.execute("SELECT email, name, NULL FROM biofield_auth_tests "
                             "WHERE id=?", (int(str(tid).lstrip("a") or 0),)).fetchone()
        if not row:
            return "", "", ""
        return ((row[0] or "").strip(), (row[1] or "").strip(), str(row[2] or "").strip())

    # One resolution per request (2026-11-06 review). Every surface asks the same
    # question several times a request, and each ask opened e4l.db again.
    def _subject(cid, email, name):
        """resolve_intake_subject for these three, cached for this request."""
        from flask import g, has_request_context
        from dashboard.biofield_e4l import _person_key, resolve_intake_subject
        key = (str(cid or "").strip(), (email or "").strip().lower(), _person_key(name))
        cache = g.setdefault("_e4l_subjects", {}) if has_request_context() else None
        if cache is not None and key in cache:
            return cache[key]
        try:
            res = resolve_intake_subject(e4l_db, *key[:2], name)
        except Exception:
            # Fail closed: a named or id'd intake is unknown, never the email's.
            res = {"by": "unresolved" if (key[0] or key[2]) else "none", "client": None,
                   "scan_ids": None, "species": None, "ambiguous": False}
        if cache is not None:
            cache[key] = res
        return res

    def _forget_subjects():
        """Drop the request's cached resolutions after a write that changes one."""
        from flask import g, has_request_context
        if has_request_context():
            g.pop("_e4l_subjects", None)

    def _subject_of(rep):
        c = (rep or {}).get("client") or {}
        return _subject(c.get("e4l_client_id") or "", c.get("email") or "",
                        c.get("name") or "")

    def _intake_subject(cx, tid):
        email, name, cid = _intake_ident(cx, tid)
        return _subject(cid, email, name)

    def _intake_species(cx, tid):
        return _intake_subject(cx, tid)["species"]

    def _intake_is_animal(cx, tid):
        """THE animal predicate for a Biofield Intake. The automated program suggests
        infoceuticals only for an animal (Glen, 2026-11-21)."""
        from dashboard import client_species as _cspec
        return _cspec.is_animal(_intake_species(cx, tid))

    def _info_known(cx):
        """Every infoceutical product name: the repo catalog plus the FileMaker remedy
        list, so a whole name can be checked (is_infoceutical_remedy)."""
        from flask import g, has_request_context
        from dashboard.animal_infoceuticals import infoceutical_names
        if has_request_context() and g.get("_info_known") is not None:
            return g._info_known
        try:
            from dashboard.biofield_portal_publish import load_catalog
            catalog = load_catalog()
        except Exception:
            catalog = {}
        fmp = []
        try:
            from dashboard.biofield_authoring import _clean_product_name
            for (raw,) in cx.execute("SELECT product_name FROM fmp_snap_products "
                                     "WHERE lower(product_name) LIKE '%infoceutical%'"):
                fmp += [raw, _clean_product_name(raw)]
        except Exception:
            pass
        known = infoceutical_names(catalog, fmp)
        if has_request_context():
            g._info_known = known
        return known

    def _not_infoceuticals(cx, rems):
        from dashboard.animal_infoceuticals import is_infoceutical_remedy
        known = _info_known(cx)
        return [r for r in rems if not is_infoceutical_remedy(r, known)]

    def _ff_gate(cx, tid):
        """"animal" when the intake is an animal, "unknown" when it has an email but
        nobody knows its species (an unreadable e4l.db included), else None. Either
        gate keeps Functional Formulations off, as the + button does (2026-11-06
        review, round 3)."""
        if _intake_is_animal(cx, tid):
            return "animal"
        if not _intake_species(cx, tid):           # with or without an email
            return "unknown"
        return None

    def _animal_refused(cx, tid, rems, automated=False):
        """The remedies an AUTOMATED pick may not add now: anything not an infoceutical,
        for an animal or a species nobody knows. Empty for a person.

        Glen, 2026-11-21: "I can recommend anything if I want to for an animal and it
        shouldn't stop it from publishing the report. It's that the automated analysis
        only recommends infoceuticals." So a remedy he enters, applies or publishes by
        hand is never refused, and only automated=True applies the limit. This reverses
        the 2026-11-06 rule for hand entries and the publish."""
        if not automated:
            return []
        rems = [(r or "").strip() for r in (rems or []) if (r or "").strip()]
        if not rems or not _ff_gate(cx, tid):
            return []
        return _not_infoceuticals(cx, rems)

    def _ff_block(cx, tid, refused):
        """What a response says about remedies left off, and why."""
        unknown = _ff_gate(cx, tid) == "unknown"
        return {"animal_refused": list(refused), "species_unknown": unknown,
                "error": _SPECIES_UNKNOWN if unknown else _ANIMAL_ONLY}

    def _animal_infoceuticals_for(cx, tid):
        from dashboard.animal_infoceuticals import infoceutical_by_code
        from dashboard.biofield_portal_publish import load_catalog
        if not _intake_is_animal(cx, tid):
            return None
        # The FileMaker remedy list, as Import Reveal uses (Glen, 2026-10-01), so a suggestion
        # and an imported row name the same product. The web catalog only if FileMaker is absent.
        from dashboard.biofield_authoring import infoceutical_names_by_code, is_infoceutical_code
        names = infoceutical_names_by_code(cx)
        if names is None:                       # no FileMaker list at all
            names = infoceutical_by_code(load_catalog())
        return {c: n for c, n in names.items() if is_infoceutical_code(c)}

    from dashboard import biofield_stress as _stress_rules
    _stress_rules.set_animal_lookup(_animal_infoceuticals_for)

    # Glen, 2026-10-01: "if species is blank, ask me first". Before any path that proposes
    # remedies, a client with no species on record (no E4L species, no answer from Glen)
    # gets {"needs_species": true}; the page asks him and records it via /species.
    # Replaces the 2026-09-15 default of treating a blank as a person in the Intake.
    def _species_needed(cx, test_id):
        # No email is no exemption (2026-11-06 outside review): nobody knows the
        # species, so FFs wait. The page asks; the answer needs a client picked.
        if _intake_species(cx, test_id):
            return None
        return {"ok": False, "needs_species": True,
                "reason": "Species unknown: tell me if this client is a person or an animal."}

    complete = complete or openai_complete
    tts = tts or elevenlabs_tts
    deepgram_token = deepgram_token or deepgram_browser_token
    interpret_complete = interpret_complete or openai_json
    # E4L scan pull: as soon as the client (email) is known, surface their most recent
    # voice scan. Default reads ~/AI-Training/e4l.db read-only as of today's date;
    # injectable for tests. Never raises -> intake is never blocked.
    scan_lookup = scan_lookup or (
        lambda email, client_id=None: _scan_context(
            email, datetime.date.today().isoformat(), db_path=e4l_db, client_id=client_id))
    # Name picker + on-demand live fetch (the local mirror lags, so selecting a client
    # can pull their newest scan straight from the live E4L portal). Both injectable.
    client_search = client_search or (lambda q: _search_clients(q))
    fetch_runner = fetch_runner  # None -> fetch_live uses the real scraper+parser
    using_default_fetch_profile = fetch_profile is None
    fetch_profile = fetch_profile or _default_fetch_profile
    fetch_animal_owner = fetch_animal_owner or _default_fetch_animal_owner
    using_default_fetch_recent_comms = fetch_recent_comms is None
    fetch_recent_comms = fetch_recent_comms or _default_fetch_recent_comms
    using_default_fetch_client_photo = fetch_client_photo is None
    fetch_client_photo = fetch_client_photo or _default_fetch_client_photo
    # Tests never reach prod: under CI (or with no console key) the local copy is read
    # as before, with no "unavailable" note.
    if (fetch_fmp_history is None and not os.environ.get("CI")
            and not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("CONSOLE_SECRET")):
        fetch_fmp_history = _default_fetch_fmp_history
    # The client's own emails, read from the drglen mailbox (Glen, 2026-10-16). Never
    # under tests, and not without the local Gmail token.
    # "pytest" in sys.modules also covers app creation at collection (review round 2).
    if (client_gmail is None and not os.environ.get("CI")
            and not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules):
        from dashboard import biofield_gmail as _bg
        if os.path.exists(_bg.TOKEN):
            def client_gmail(_cx, email):
                # Its own connection: the header's open transaction must not wait on
                # Gmail, nor Gmail's writes on it (review round 3).
                gcx = sqlite3.connect(db_path, timeout=10)
                try:
                    return _bg.client_email_text(gcx, email, e4l_db)
                finally:
                    gcx.close()
    # Clinical records in the client's kept mail (Glen, 2026-10-16: "review first").
    if (records_reader is None and not os.environ.get("CI")
            and not os.environ.get("PYTEST_CURRENT_TEST") and "pytest" not in sys.modules):
        from dashboard import biofield_gmail as _bg2
        if os.path.exists(_bg2.TOKEN):
            def records_reader(cx, email):
                from dashboard.biofield_records import read_records
                return read_records(cx, email, _bg2.default_service(), interpret_complete)
    photo_refresh_at = {}

    def _refresh_client_photo(email, client_id=None):
        """Best-effort portal -> local sync, throttled across the paired image/framing
        reads. With client_id it syncs that person's own row, not the email's."""
        import time
        from dashboard import client_photos as _cph
        email = (email or "").strip().lower()
        if not email or (using_default_fetch_client_photo and os.environ.get("CI")):
            return False
        key = (email, str(client_id or ""))
        now = time.monotonic()
        if now - photo_refresh_at.get(key, 0) < 30:
            return False
        photo_refresh_at[key] = now
        try:
            if client_id:
                try:
                    rec = fetch_client_photo(email, client_id=client_id) or {}
                except TypeError:          # an injected fetcher without per-person support
                    return False
            else:
                rec = fetch_client_photo(email) or {}
            if not rec.get("blob"):
                return False
            with sqlite3.connect(db_path) as cx:
                if client_id:
                    mine = _cph.get_for_client(cx, client_id)
                    if mine and (mine.get("updated_at") or "") >= (rec.get("updated_at") or ""):
                        return False      # a newer local pick must not be undone (round 2)
                    written = _cph.put_for_client(cx, client_id, email, rec["blob"],
                                                  rec.get("content_type"),
                                                  source=rec.get("source") or "portal-self",
                                                  force=False)
                    if written:
                        _cph.set_framing_for_client(cx, client_id, rec.get("focus_x", 50),
                                                    rec.get("focus_y", 42), rec.get("zoom", 1))
                else:
                    written = _cph.put(cx, email, rec["blob"], rec.get("content_type"),
                                       source=rec.get("source") or "portal-self", force=False)
                    if written:
                        _cph.set_framing(cx, email, rec.get("focus_x", 50),
                                         rec.get("focus_y", 42), rec.get("zoom", 1))
            return bool(written)
        except Exception:
            return False

    def _operator_photo(email, name, cid=None):
        """The photo for this intake's person, or None.

        The intake's own E4L client wins (2026-11-06 review): when one is resolved, its
        own email is read with the intake's name, never the intake's email first. A pet
        started from its owner's email (Skylar Verches) shows the pet. A named intake
        whose email holds E4L clients but none of that name shows nothing, because the
        email's photo is then most likely the owner's. Email and name alone are read
        only when no E4L client is resolved and E4L has nothing to say."""
        subj = _subject(cid, email, name)
        if subj["by"] in _RESOLVED:
            # The resolved client's own email and name: a pet goes by its animal_name,
            # never the header's name, which may be the owner's (round 3).
            c = subj["client"] or {}
            return _operator_photo_on(c.get("email") or (email or "").strip().lower(),
                                      c.get("subject_name") or c.get("name") or "")
        if subj["by"] == "unresolved":
            return None, None
        return _operator_photo_on(email, name)

    def _operator_photo_on(email, name):
        """The photo Biofield Intake shows for this intake's person, or None.

        The person's own row when the email and name resolve to one FileMaker record.
        The email-keyed row only when that is the whole story: no FileMaker record on
        the email, or exactly one and the name is theirs. On an email several records
        share, or a name FileMaker does not have, nothing: the operator picks from the
        candidates instead (Glen, 2026-10-09)."""
        from dashboard import client_photos as _cph
        with sqlite3.connect(db_path) as cx:
            people = _cph.fmp_people_for_email(cx, email)
            pid = _cph.fmp_person_for(cx, email, name)
        if pid:
            _refresh_client_photo(email, pid)
            with sqlite3.connect(db_path) as cx:
                rec = _cph.get_for_client(cx, pid)
            if rec:
                return rec, pid
        if people is None or len(people) > 1 or (people and not pid):
            return None, pid
        _refresh_client_photo(email)
        with sqlite3.connect(db_path) as cx:
            return _cph.get(cx, email), pid

    def _test_person(cx, test_id):
        rep = (authored_report(cx, test_id) if str(test_id).startswith("a")
               else causal_chain_report(cx, test_id))
        c = rep.get("client") or {}
        return (c.get("email") or "").strip().lower(), (c.get("name") or "").strip()

    def _push_photo(email, client_id, blob, ctype, source):
        """Best-effort push of an operator photo to prod; per person when client_id."""
        base = os.environ.get("PORTAL_PUBLISH_BASE_URL", "")
        key = os.environ.get("CONSOLE_SECRET", "")
        if not base:
            return False
        try:
            import base64 as _b64, json as _json, urllib.request as _u
            payload = {"email": email, "content_type": ctype, "source": source,
                       "image": _b64.b64encode(blob).decode()}
            if client_id:
                payload["client_id"] = str(client_id)
            r = _u.Request(base.rstrip("/") + "/api/console/client-photo",
                           data=_json.dumps(payload).encode(), method="POST",
                           headers={"X-Console-Key": key, "Content-Type": "application/json"})
            return bool(_json.load(_u.urlopen(r, timeout=30)).get("ok"))
        except Exception as e:
            print(f"[client-photo] prod push failed: {e}", flush=True)
            return False
    fee_get = fee_get or biofield_fee.default_fee_get
    fee_set = fee_set or biofield_fee.default_fee_set
    fee_clear = fee_clear or biofield_fee.default_fee_clear
    invoice_fetch_catalog = invoice_fetch_catalog or biofield_invoice.default_fetch_catalog
    caregiver_billing = caregiver_billing or biofield_invoice.default_caregiver_billing
    invoice_create = invoice_create or biofield_invoice.default_create_order
    invoice_link = invoice_link or biofield_invoice.default_invoice_link
    invoice_paid_check = invoice_paid_check or biofield_invoice.default_biofield_paid
    invoice_latest = invoice_latest or biofield_invoice.default_latest_invoice
    client_orders = client_orders or biofield_invoice.default_client_orders
    # The authored-tests progress columns (Glen, 2026-10-23): one orders call per list,
    # and the two invoice actions its buttons run, each behind a confirm.
    progress_orders = progress_orders or biofield_progress.fetch_orders
    invoice_publish = invoice_publish or biofield_invoice.default_publish_invoice
    invoice_send = invoice_send or biofield_invoice.default_send_invoice
    order_fetch = order_fetch or biofield_progress.fetch_order
    def _default_portal_link_fetch(email, name):
        # Used only by "View Client Portal", which staff open. staff_open asks for a
        # one-time staff pass, so the portal shows the staff banner and asks before any
        # action (deploy-chat staff-guard spec, 2026-09-26).
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        key = os.environ.get("CONSOLE_SECRET", "")
        r = requests.post(base + "/admin/portal/get-or-create-link",
                          json={"email": email, "name": name, "staff_open": True},
                          headers={"X-Console-Key": key}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"portal lookup failed ({r.status_code})")
        return r.json().get("url") or ""
    portal_link_fetch = portal_link_fetch or _default_portal_link_fetch

    def _report_for(cx, test_id):
        return (authored_report(cx, test_id) if str(test_id).startswith("a")
                else causal_chain_report(cx, test_id))

    # rep["layers"] holds one ROW per remedy, and a layer can carry several remedies.
    # Counting the rows reported Peach Goddard's 4 layers as "7 layer(s)" (Glen,
    # 2026-09-22), and numbering new layers from that count left gaps. Count and
    # number LAYERS with these two, never with len(rep["layers"]).
    def _layer_count(rep):
        from dashboard.biofield_report_html import group_layers
        return len(group_layers(rep.get("layers") or []))

    def _last_layer_no(rep):
        """The highest stored layer number, so an appended layer follows it. A row's
        "layer" key in an authored report is its ROW position; the stored number is
        "stored_layer"."""
        nums = []
        for l in rep.get("layers") or []:
            v = l.get("stored_layer", l.get("layer"))
            try:
                nums.append(int(v))
            except (TypeError, ValueError):
                continue
        return max(nums, default=0)

    def _animal_for(rep):
        """{"name", "species", "owner"} when the report's client is an animal, else None.

        Species comes from the E4L species column in e4l.db. Anything unreadable, no
        row, or Human reads as a person, so a lookup failure leaves the human narrative
        exactly as it was. The owner is fetched only for an animal."""
        from dashboard import client_species as _cspec
        c = rep.get("client") or {}
        email = (c.get("email") or "").strip().lower()
        if not email:
            return None
        # The intake's own subject, as _intake_species reads it, not the email's.
        cname = c.get("name") or ""
        try:
            subj = _subject_of(rep)
        except Exception:
            return None
        species, rec = subj["species"], subj["client"] or {}
        if not _cspec.is_animal(species):
            return None
        name = (rec.get("animal_name") or "").strip() or ((cname or "").split() or [""])[0]
        species = (species or "").strip()
        try:
            own_email = rec.get("email") if subj["by"] in _RESOLVED else email
            owner = (fetch_animal_owner(own_email or email) or "").strip()
        except Exception:
            owner = ""
        return {"name": name, "species": species,
                "owner": (owner.split() or [""])[0]}

    # Every scan read in the intake goes through these. A pet and its owner can share an
    # email, and the email read both: Skylar Verches's intake showed Agnes's scans
    # (2026-11-06). The intake's own subject (resolve_intake_subject) picks the scans.
    # A named intake that matches nobody on its email reads none at all. The email alone
    # is read only when the intake has no name, or E4L does not hold the email.
    def _unresolved_scan():
        from dashboard.biofield_e4l import _none
        ctx = _none(14)
        ctx["unresolved"] = True
        ctx["message"] = ("No E4L client on this email has this intake's name, so no "
                          "scan was read. Pick the client in the header.")
        return ctx

    def _scan_keyed(rep):
        """(scan context, keyed) for this report's person. keyed is True when the scan
        was read for their own subject, not the email."""
        email = (((rep or {}).get("client") or {}).get("email") or "").strip()
        subj = _subject_of(rep)
        if subj["by"] == "unresolved":
            return _unresolved_scan(), True
        if subj["by"] in _RESOLVED:
            ids = tuple(subj.get("scan_ids") or (subj["client"]["client_id"],))
            arg = ids[0] if len(ids) == 1 else ids
            # Never the email for a resolved subject: it may be the owner's (round 3).
            try:
                return scan_lookup(email, client_id=arg), True
            except TypeError:            # a lookup that cannot key by client: no scan
                return _unresolved_scan(), True
        return scan_lookup(email), False

    def _scan_for(rep):
        """Scan context for this report's person: their own E4L client where known."""
        return _scan_keyed(rep)[0]

    def _reveal_scan(rep):
        """(keyed, scan_id) for a reveal synthesis. keyed means the scan was read for the
        intake's own subject: the synthesis must use that scan, never the email's
        newest, and no scan means none (scan_id None)."""
        ctx, keyed = _scan_keyed(rep)
        return (True, (ctx or {}).get("scan_id")) if keyed else (False, None)

    def _e4l(cx, test_id):
        """Scan context + rendered panel for a test's own E4L client."""
        rep = _report_for(cx, test_id)
        ctx = _scan_for(rep)
        return ctx, rep

    def _e4l_panel(test_id, ctx):
        """The scan panel, with the PRL section under Infoceuticals (Glen,
        2026-10-17). A PRL failure leaves the rest of the panel as it was."""
        prl = ""
        if (ctx or {}).get("found"):
            try:
                from dashboard import biofield_prl_section as _ps
                from dashboard.biofield_report_html import render_prl_section
                codes = _ps.scan_item_codes(e4l_db, ctx.get("scan_id"))
                with sqlite3.connect(db_path) as pcx:
                    prl = render_prl_section(_ps.view(pcx, test_id, codes))
            except Exception as _pe:
                print(f"[prl-section] {test_id}: skipped: {_pe!r}", flush=True)
        return render_e4l_panel(ctx, prl_html=prl)

    def _mine_profile(cx, test_id):
        """Mine the client's consolidated People-hub profile into tag stresses.
        Best-effort: returns {"added": n} on success, {"added": 0, "error": ...} on
        any failure. Never raises."""
        from dashboard.biofield_interpret import interpret_stresses
        from dashboard.biofield_profile import mine_profile_stresses
        from dashboard import biofield_stress as _st
        rep = _report_for(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        if not email:
            return {"added": 0, "error": "No client selected yet"}
        try:
            profile = fetch_profile(email)
            if profile is None:
                # A failed fetch, not an empty profile (2026-10-16).
                return {"added": 0, "error": "Could not reach the console for this "
                                             "client's profile. Nothing was mined."}
            labels = mine_profile_stresses(
                profile, lambda t: interpret_stresses(t, interpret_complete))
        except Exception as e:
            return {"added": 0, "error": str(e)[:200]}
        added = 0
        try:
            for label in labels:   # counted one by one: a later failure keeps the count
                if _st.add_stress(cx, test_id, label, source="tag"):
                    added += 1
        except Exception as e:
            return {"added": added, "error": str(e)[:200]}
        return {"added": added}

    def _mine_comms(cx, test_id):
        """Mine the client's recent communications into comm stresses. Best-effort."""
        from dashboard.biofield_interpret import interpret_stresses
        from dashboard.biofield_comms import comms_to_text
        from dashboard import biofield_stress as _st
        rep = _report_for(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        if not email:
            return {"added": 0, "error": "No client selected yet"}
        console_error = None
        try:
            ctx = fetch_recent_comms(email)
        except Exception as e:
            ctx, console_error = None, str(e)[:200]
        if not isinstance(ctx, dict):   # None, or a reply that is not a payload
            # A failed fetch, not an empty inbox (2026-10-16).
            ctx = None
            console_error = console_error or ("Could not reach the console for this "
                                              "client's recent comms.")
        # The client's own emails and attachments (Glen, 2026-10-16: "no review").
        mail = {}
        if client_gmail:
            try:
                mail = client_gmail(cx, email) or {}
            except Exception as e:
                mail = {"error": f"Gmail could not be read ({type(e).__name__})."}
        mail_text = mail.get("text") or ""
        notes = []
        if mail.get("held"):
            notes.append(f"Email was not read: E4L shows {mail['held']} people on this "
                         "address. Paste the right messages instead.")
        if mail.get("error"):
            notes.append(mail["error"])
        if ctx is None and not mail_text:
            return {"added": 0, "error": " ".join(
                [console_error.rstrip(".") + ". Nothing was mined."] + notes)}
        if ctx is None:
            notes.insert(0, console_error.rstrip(".") + ". Only email was mined.")
        try:
            text = "\n".join(t for t in ((comms_to_text(ctx) if ctx else ""), mail_text)
                             if t.strip())
            labels = interpret_stresses(text, interpret_complete) if text.strip() else []
        except Exception as e:
            return {"added": 0, "error": str(e)[:200]}
        added = 0
        try:
            for label in labels:   # counted one by one: a later failure keeps the count
                if _st.add_stress(cx, test_id, label, source="comm"):
                    added += 1
        except Exception as e:
            return {"added": added, "error": str(e)[:200]}
        missed = [s for s in ((ctx or {}).get("unavailable") or []) if isinstance(s, str)]
        if missed:
            notes.insert(0, "Some recent comms could not be read (" + ", ".join(missed) + ").")
        if notes:
            return {"added": added, "error": " ".join(notes)}
        return {"added": added}

    PASTE_MAX_CHARS = 50_000
    PASTE_LABEL_MAX = 80
    PASTE_FAILED = "Could not read the notes. Nothing more was added."

    def _mine_paste(cx, test_id, text):
        """Mine pasted notes (emails, phone notes) into 'paste' stresses. Brief
        2026-09-30 section 4: Rae consolidates a client's emails into one text for
        Glen to paste. Same mining and same "new" rule as _mine_comms: add_stress
        skips a label already on the test from any source.
        The pasted text is client data and is never stored, logged or echoed. Only
        the resulting stress labels are written, exactly as for comms. A label that
        looks like copied text (over 80 characters, or holding a line break) is
        skipped, so a model echoing the notes back cannot store them as a stress.
        Refuses when the test does not exist, or when its header has neither a client
        name nor an email."""
        from dashboard.biofield_interpret import interpret_stresses
        from dashboard import biofield_stress as _st
        from dashboard.biofield_authoring import init_auth_tables
        if not re.fullmatch(r"a[1-9][0-9]*", str(test_id)):
            return {"added": 0, "error": "That intake does not exist."}, 404
        init_auth_tables(cx)
        if not cx.execute("SELECT 1 FROM biofield_auth_tests WHERE id=?",
                          (_st._num(test_id),)).fetchone():
            return {"added": 0, "error": "That intake does not exist."}, 404
        # A name OR an email: phone-only clients are a named use of this box, and
        # nothing here uses the email.
        client = _report_for(cx, test_id).get("client") or {}
        if not ((client.get("name") or "").strip() or (client.get("email") or "").strip()):
            return {"added": 0, "error": "No client selected yet"}
        added = skipped = 0
        try:
            for label in interpret_stresses(text, interpret_complete):
                label = label if isinstance(label, str) else ""
                # "family history of " takes 18 characters of the cap (review round 1).
                cap = PASTE_LABEL_MAX + (18 if label.lower().startswith("family history of ")
                                         else 0)
                if len(label) > cap or "\n" in label or "\r" in label:
                    skipped += 1
                    continue
                if _st.add_stress(cx, test_id, label, source="paste"):
                    added += 1
        except Exception:
            # Never echo the exception: its text can carry the pasted notes.
            return {"added": added, "skipped": skipped, "error": PASTE_FAILED}
        try:
            clinical = _paste_clinical(cx, test_id, text)
        except Exception:
            # The stresses above are kept and reported (review round 3).
            clinical = {"offered": 0, "already": 0, "clinical_note": PASTE_CLINICAL_FAILED,
                        "keep_notes": True}
        return {"added": added, "skipped": skipped, **clinical}

    PASTE_CLINICAL_FAILED = "Conditions and medicines could not be read from the notes."
    PASTE_PROFILE_UNCHECKED = ("The client's profile could not be checked, so some "
                               "offered items may already be on it.")

    def _paste_clinical(cx, test_id, text):
        """Conditions and medicines in the notes, offered for Glen to accept (Glen,
        2026-11-04). They wait in the records box marked "From pasted notes". Only for
        a client email whose address E4L shows as one person, as records are. Items the
        intake already has are skipped: profile conditions, hand-added items, and every
        suggestion already accepted or dismissed. Returns offered, already and a note."""
        from dashboard import biofield_records as _br
        from dashboard.biofield_gmail import people_on_address
        from dashboard.biofield_clinical_proposals import decisions
        from dashboard.biofield_clinical_checklist import profile_labels
        email = _test_email(cx, test_id)
        if not email:
            return {"offered": 0, "already": 0, "clinical_note":
                    "Conditions and medicines need the client's email in the header."}
        try:
            held = people_on_address(e4l_db, email)
        except Exception:
            held = None
        if held is None or held > 1:
            return {"offered": 0, "already": 0, "clinical_note": "Conditions and medicines were not "
                    "offered: this address is shared, or E4L could not be checked."}
        known = [d["label"] for d in decisions(cx, test_id).values()]
        profile_note = ""
        if not (using_default_fetch_profile and os.environ.get("CI")):
            try:
                known += profile_labels(fetch_profile(email) or {}, cx)
            except Exception:
                # Glen still decides, but he is told the check was not made (round 2).
                profile_note = PASTE_PROFILE_UNCHECKED
        try:
            got = _br.store_pasted(cx, email, test_id, text, interpret_complete, known)
        except Exception:
            # Never echo the exception: its text can carry the pasted notes.
            # The box keeps the notes so they can be pasted again (review round 2).
            return {"offered": 0, "already": 0, "clinical_note": PASTE_CLINICAL_FAILED,
                    "keep_notes": True}
        if got.get("clinical_note"):
            got["keep_notes"] = True     # some parts were not read
        if profile_note:
            got["clinical_note"] = " ".join(x for x in (got.get("clinical_note"), profile_note) if x)
        return got

    def _seed_stresses(cx, test_id, *, force=False, layers=None):
        """Synthesize reveal layers + seed the stress coverage map for this test.
        The ONLY early return is the no-email guard — nothing to mine/seed without
        one.  Scan-seeding is conditional: runs only when a scan is found AND (force
        OR no scan stresses exist yet) — same idempotency as before.  If *layers* is
        supplied they are used directly, skipping the synthesis network call (pass
        from a route that already ran synthesize_reveal_layers).  Synthesis errors
        are swallowed so the intake flow is never blocked.
        Profile mining (source='tag') always runs after the scan block, but at most
        once per session: skipped when tag stresses already exist for this test.
        This means profile mining fires even when no E4L scan is present."""
        from dashboard import biofield_reveal_import as _ri
        from dashboard import biofield_stress as _st
        import datetime as _dt
        rep = _report_for(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        if not email:
            return  # only early return: nothing to mine/seed without an email
        _st.init_stress_tables(cx)
        ctx = _scan_for(rep)
        if ctx.get("found"):
            # Scan-seeding: skip if already seeded (unless force)
            if force or not cx.execute(
                    "SELECT 1 FROM biofield_auth_stress WHERE test_id=? AND source='scan' LIMIT 1",
                    (int(str(test_id).lstrip("a") or 0),)).fetchone():
                if layers is not None:
                    coverage = _ri.build_coverage(layers, cx)
                    _st.seed_from_scan(cx, test_id, ctx.get("findings") or [], coverage)
                else:
                    try:
                        keyed, sid = _reveal_scan(rep)
                        if keyed and not sid:
                            raise LookupError("no scan for this intake's own client")
                        res = _ri.synthesize_reveal_layers(email, scan_id=sid,
                                                           today=_dt.date.today().isoformat())
                    except Exception:
                        pass  # synthesis failure: skip scan seeding, fall through to profile mining
                    else:
                        coverage = _ri.build_coverage(res.get("layers") or [], cx)
                        _st.seed_from_scan(cx, test_id, ctx.get("findings") or [], coverage)
        # Always-on: mine profile stresses (best-effort, at most once per session).
        # Guard: skip when tag stresses already exist to avoid a redundant HTTP fetch
        # on every header-save.  The explicit /mine-profile route calls _mine_profile
        # directly (unguarded) for on-demand re-mining.
        if not cx.execute(
                "SELECT 1 FROM biofield_auth_stress WHERE test_id=? AND source='tag' LIMIT 1",
                (int(str(test_id).lstrip("a") or 0),)).fetchone():
            try:
                _mine_profile(cx, test_id)
            except Exception:
                pass
        if not cx.execute(
                "SELECT 1 FROM biofield_auth_stress WHERE test_id=? AND source='comm' LIMIT 1",
                (int(str(test_id).lstrip("a") or 0),)).fetchone():
            try:
                _mine_comms(cx, test_id)
            except Exception:
                pass

    with sqlite3.connect(db_path) as _cx:
        seed_dimensions(_cx)

    # Same console key as the rest of Glen's console (when CONSOLE_SECRET is set, e.g.
    # under `doppler run`). The launcher passes ?key=; we cookie it so same-origin
    # fetches stay authed. No CONSOLE_SECRET -> open (e.g. bare local dev / tests).
    _secret = os.environ.get("CONSOLE_SECRET", "")

    @app.after_request
    def _fold_repeated_remedies(resp):
        """After any successful write to an intake, fold each later layer that repeats
        a remedy from an earlier one, when every row involved is still a proposal.
        Glen, 2026-09-24. One hook, so all eleven chain writers are covered, and a new
        one is covered without remembering to call it."""
        tid = (request.view_args or {}).get("test_id")
        if (request.method != "POST" or not tid or resp.status_code != 200
                or not request.path.startswith("/author/")):
            return resp
        try:
            from dashboard.biofield_chain_fold import auto_fold
            with sqlite3.connect(db_path) as cx:
                for f in auto_fold(cx, tid):
                    print(f"[fold] {tid}: layer {f['layer']} into {f['into']} "
                          f"({', '.join(f['remedies'])})", flush=True)
        except Exception as e:
            print(f"[fold] {tid}: skipped: {e!r}", flush=True)
        return resp

    _pass_guard = _ltp.ReplayGuard()

    def _tailnet_scrub_master_key(resp):
        """No page sent over the private link may hold the master console key.

        The Match strip (_workflow_nav) puts ?key=<master> on its links so Glen's own
        pages land signed in, and Clinical Tags draws it seven times. Over the private
        link that would hand Rae's browser the master key, which #2300 promised never
        happens. Strip the key from links, then refuse anything that still holds it,
        in any form, so a new page that embeds it some other way is caught too."""
        if not _secret:
            return resp
        forms = {_secret, quote(_secret, safe=""), quote_plus(_secret)}

        def _strip(text):
            for f in forms:
                for amp in ("&amp;amp;", "&amp;", "&"):
                    text = text.replace("?key=" + f + amp, "?").replace(amp + "key=" + f, "")
                text = text.replace("?key=" + f, "")
            return text

        def _refuse():
            print(f"[tailnet] refused {request.method} {request.path}: "
                  "response holds the master key", flush=True)
            return Response(_TAILNET_REFUSED, status=500, mimetype="text/html")

        # Headers first: a redirect's Location, a cookie, anything (round 2).
        for name, value in list(resp.headers.items()):
            if any(f in value for f in forms):
                resp.headers[name] = _strip(value)
        if any(f in v for _, v in resp.headers.items() for f in forms):
            return _refuse()
        if not (resp.mimetype or "").startswith(("text/", "application/json",
                                                  "application/javascript")):
            return resp
        if resp.direct_passthrough:
            # A text file sent by send_file is read like any other body (round 2).
            resp.direct_passthrough = False
        body = resp.get_data(as_text=True)
        if not any(f in body for f in forms):
            return resp
        body = _strip(body)
        if any(f in body for f in forms):
            return _refuse()
        resp.set_data(body)
        return resp

    @app.after_request
    def _tailnet_nav_bar(resp):
        """Put the console's tab bar on each page Rae opens over the private link.

        Glen, 2026-11-20: "Once she connects to one, she also needs the navigation
        header to all the tabs." The bar's links point at the hosted console, whose own
        login cookie signs her in there; op-nav.js puts no key in them in this mode.
        Glen's own localhost pages are left as they were."""
        if not request.environ.get(_TAILNET_ENVIRON):
            return resp
        resp = _tailnet_scrub_master_key(resp)
        if (request.method != "GET" or request.args.get("pass") or resp.status_code != 200
                or resp.mimetype != "text/html" or resp.direct_passthrough):
            return resp
        body = resp.get_data(as_text=True)
        m = re.search(r"<body[^>]*>", body, re.I)
        if not m or "/static/op-nav.js" in body:
            return resp
        import html as _html
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        sub = "tags" if request.path.startswith("/clinical-tags") else "intake"
        tag = ('<script src="/static/op-nav.js" data-base="%s" data-active="clinical" '
               'data-sub="%s"></script>' % (_html.escape(base, quote=True), sub))
        resp.set_data(body[:m.end()] + tag + body[m.end():])
        return resp

    def _tailnet_gate():
        """The gate for a request that arrived over the private link (Rae's computer).

        Only a one-time pass from the hosted console, or the session cookie it buys,
        gets in. The master key is not accepted here, and with no pass secret set
        nothing is: an absent secret closes this gate rather than opening it."""
        def _refuse(status, why):
            print(f"[tailnet] refused {request.method} {request.path}: {why}", flush=True)
            return Response(_TAILNET_REFUSED, status=status, mimetype="text/html")
        # No byte ranges over the private link: two ranges could split the master key
        # across responses so the scrub never sees it whole (round 2).
        request.environ.pop("HTTP_RANGE", None)
        request.environ.pop("HTTP_IF_RANGE", None)
        bound = request.environ.get(_TAILNET_HOST_ENVIRON, "")
        host = (request.host or "").rsplit(":", 1)[0] if request.host else ""
        if not bound or host != bound:
            # A DNS-rebinding page would arrive with its own hostname here.
            return _refuse(421, "host")
        secret = _ltp.pass_secret()
        if not secret:
            return _refuse(401, "no pass secret")
        token = request.args.get("pass", "")
        if token:
            if request.method != "GET":
                return _refuse(405, "pass on " + request.method)
            tool = _ltp.tool_for_path(request.path)
            try:
                owner = _ltp.redeem_pass(token, tool, _pass_guard, secret=secret)
            except _ltp.PassError as e:
                return _refuse(401, str(e))
            # Answer with a page, not a redirect. The browser arrived here from the
            # hosted console, and a redirect would still count as that cross-site
            # navigation, so the SameSite=Strict cookie set here would not be sent
            # with it. A navigation this page starts is same-site.
            import html as _html
            import json as _json
            rest = [(k, v) for k, v in request.args.items(True) if k != "pass"]
            clean = request.path + (("?" + urlencode(rest)) if rest else "")
            page = (_TAILNET_OPENING
                    .replace("{href}", _html.escape(clean, quote=True))
                    .replace("{js}", _json.dumps(clean).replace("<", "\\u003c")))
            resp = Response(page, status=200, mimetype="text/html")
            resp.set_cookie(_ltp.SESSION_COOKIE, _ltp.mint_session(owner, secret=secret),
                            max_age=_ltp.SESSION_TTL_S, httponly=True, samesite="Strict")
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Referrer-Policy"] = "no-referrer"
            print(f"[tailnet] pass redeemed for {owner}", flush=True)
            return resp
        if _ltp.session_owner(request.cookies.get(_ltp.SESSION_COOKIE, ""), secret=secret):
            if request.path.startswith("/static/") and request.path.lower().endswith(
                    (".html", ".htm")):
                # The console's own pages belong on the hosted console. Served from
                # here they would run with local links and no sign-in (round 1).
                return _refuse(404, "console page")
            return None
        return _refuse(401, "no session")

    @app.before_request
    def _console_gate():
        if request.environ.get(_TAILNET_ENVIRON):
            return _tailnet_gate()
        if not _secret:
            return None
        url_key = request.args.get("key", "")
        # Only redirect a browser NAVIGATION. A 302 on a POST drops the body,
        # and scripts that GET /api/... ?key= do not follow redirects or carry
        # cookies, so redirecting those would break real callers to fix a
        # logging problem they do not have. CI caught this: three existing
        # tests pinned the old behaviour and I had not grepped for them.
        if (url_key == _secret and request.method == "GET"
                and not request.path.startswith("/api/")):
            # Cookie it, then send the browser to the same page WITHOUT the key.
            #
            # The cookie already existed; nothing ever took the key back out of
            # the URL. So Flask's dev server logged Glen's live CONSOLE_SECRET on
            # every navigation, and it was found in plaintext in
            # ~/Library/Logs/glen/com.glen.biofield-local-server.err on
            # 2026-09-08. It also sat in browser history and in any Referer.
            #
            # This fires once per session. Afterwards the cookie carries the auth
            # and the URL is clean, so there is no loop: the redirect target has
            # no `key` to match here.
            resp = redirect(_url_without_key())
            resp.set_cookie("rm_biofield_key", _secret, httponly=True, samesite="Lax")
            return resp
        key = (url_key or request.cookies.get("rm_biofield_key", "")
               or request.headers.get("X-Console-Key", ""))
        if key != _secret:
            return Response("Unauthorized — open this from the console 'Biofield Intake' link.",
                            status=401, mimetype="text/plain")
        return None

    @app.route("/")
    def index():
        q = request.args.get("q", "")
        with sqlite3.connect(db_path) as cx:
            authored = list_authored(cx)
            local = biofield_progress.local_steps(cx)
            links = biofield_progress.stored_links(cx)
            tests = list_tests(cx, q)
            # Biofield test requests (Glen, 2026-10-23): open "Requested" lines.
            requests_open = biofield_requests.list_open(cx)
            # Done requests sit under Finished on the person's card (Glen, 2026-11-20).
            requests_open += biofield_requests.list_done(cx)
        if authored:
            # ONE orders call for the whole list, never one per line.
            orders, orders_err = progress_orders(sorted(set(links.values())))
            progress = biofield_progress.build(authored, local, links, orders, orders_err)
            for t, p in zip(authored, progress):
                t["progress"] = p
        html = render_list_html(tests, q, authored, requests_open)
        # Reachable link to the Practice Better intake importer (Task 5). Injected here
        # rather than in dashboard/biofield_report_html.py so this task stays confined to
        # this file, per the task brief.
        html = html.replace(
            "<p><a href='/clinical-tags'>&rarr; Clinical Tags review queue</a></p>",
            "<p><a href='/clinical-tags'>&rarr; Clinical Tags review queue</a> &nbsp;&middot;&nbsp; "
            "<a href='/intake-import'>&rarr; Import a Practice Better intake</a></p>")
        return Response(html, mimetype="text/html")

    @app.route("/clinical-tags")
    def clinical_tags_queue():
        from dashboard import clinical_tags_console as _ctc
        with sqlite3.connect(e4l_db) as cx:
            return Response(_ctc.render_queue_html(_ctc.review_queue(cx)), mimetype="text/html")

    @app.route("/clinical-tags/<int:client_id>", methods=["GET", "POST"])
    def clinical_tags_client(client_id):
        from dashboard import clinical_tags_console as _ctc
        with sqlite3.connect(e4l_db) as cx:
            if request.method == "POST":
                tags = request.form.getlist("tags")
                action = request.form.get("action")
                if tags and action == "confirm":
                    _ctc.confirm(cx, client_id, tags)
                elif tags and action == "reject":
                    _ctc.reject(cx, client_id, tags)
                return redirect(f"/clinical-tags/{client_id}")
            return Response(_ctc.render_client_html(_ctc.client_tags(cx, client_id)),
                            mimetype="text/html")

    @app.route("/test/<test_id>")
    def report(test_id):
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            rep = (authored_report(cx, test_id) if str(test_id).startswith("a")
                   else causal_chain_report(cx, test_id))
            notes, narrative = get_notes(cx, test_id), get_narrative(cx, test_id)
            notes_updated = get_notes_updated(cx, test_id)
            vscript = get_video_script(cx, test_id)
            stresses = None
            try:
                chain_rows = [{"head": l.get("head"), "remedy": l.get("remedy")}
                              for l in (rep.get("layers") or [])]
                stresses = _st.list_stresses(cx, test_id, chain_rows)
            except Exception:
                stresses = None
        try:
            prev = _published_special(test_id)
        except Exception:
            prev = "unknown"   # the box says so; never block the page
        return Response(render_report_html(rep, notes, narrative, vscript, stresses=stresses,
                                           notes_updated=notes_updated, courtesy_cents=prev),
                        mimetype="text/html")

    @app.route("/client-photo/<path:email>")
    def client_photo(email):
        """Serve a client's photo (local store). Gated by the console cookie like the
        rest of the intake app. 404 when absent so <img onerror> hides cleanly."""
        rec, _pid = _operator_photo(email, request.args.get("name", ""),
                                    request.args.get("cid", ""))
        if not rec:
            return Response("", status=404)
        resp = Response(rec["blob"], mimetype=rec["content_type"])
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/client-photo-framing/<path:email>")
    def client_photo_framing(email):
        """Return the same nondestructive face focal point used by portal avatars."""
        rec, _pid = _operator_photo(email, request.args.get("name", ""),
                                    request.args.get("cid", ""))
        if not rec:
            return jsonify({"ok": False, "error": "not found"}), 404
        return jsonify({"ok": True, "focus_x": rec.get("focus_x", 50),
                        "focus_y": rec.get("focus_y", 42),
                        "zoom": rec.get("zoom", 1)})

    @app.route("/test/<test_id>/photo", methods=["POST"])
    def upload_client_photo(test_id):
        """Operator upload on the Biofield Intake page: save the photo to the local
        store keyed by the test's client email, then best-effort push it to prod so
        console/reveal thumbnails can show it too."""
        from dashboard import client_photos as _cph
        f = request.files.get("photo")
        blob = f.read() if f else b""
        if not blob:
            return jsonify({"ok": False, "error": "no image uploaded"}), 400
        ctype = (getattr(f, "mimetype", "") or "image/jpeg")
        with sqlite3.connect(db_path) as cx:
            email, name = _test_person(cx, test_id)
            if not email:
                return jsonify({"ok": False, "error": "this test has no client email"}), 400
            # The intake page sends what its header fields show. A photo is filed under
            # the SAVED email and name, so an unsaved edit refuses the upload rather than
            # saving the header, which can raise an invoice (review round 1, 2026-11-04).
            exp_e = request.form.get("expect_email")
            exp_n = request.form.get("expect_name")
            if exp_e is not None and (exp_e.strip().lower() != email
                                      or (exp_n or "").strip() != name):
                return jsonify({"ok": False, "unsaved_header": True, "error": (
                    "The email or name above is not saved yet. Press Save header, "
                    "then upload the photo.")}), 409
            people = _cph.fmp_people_for_email(cx, email)
            pid = _cph.fmp_person_for(cx, email, name)
            if people is None:
                return jsonify({"ok": False, "error": "FileMaker clients could not be read; try again"}), 503
            if pid:
                _cph.put_for_client(cx, pid, email, blob, ctype, source="fmp-intake-upload")
            elif people:
                return jsonify({"ok": False, "error": (
                    f"The intake name matches none of the {len(people)} FileMaker "
                    "client(s) on this email. Fix the intake name first.")}), 409
            else:
                _cph.put(cx, email, blob, ctype, source="fmp-intake-upload")
        prod_pushed = _push_photo(email, pid, blob, ctype, "fmp-intake-upload")
        return jsonify({"ok": True, "email": email, "prod_pushed": prod_pushed})

    @app.route("/client-photo-candidates/<path:email>")
    def client_photo_candidates(email):
        """On an email several FileMaker clients share, every photo on file for any of
        them, so the operator can pick this person's (Glen, 2026-10-09). Operator only:
        no client surface calls this."""
        import urllib.parse
        from dashboard import client_photos as _cph
        name = request.args.get("name", "")
        with sqlite3.connect(db_path) as cx:
            people = _cph.fmp_people_for_email(cx, email)
            pid = _cph.fmp_person_for(cx, email, name)
        if people is None:
            return jsonify({"ok": False, "error": "FileMaker clients could not be read"}), 503
        out = {"ok": True, "shared": len(people) > 1, "count": len(people),
               "person": pid, "candidates": []}
        if len(people) < 2:
            return jsonify(out)
        with sqlite3.connect(db_path) as cx:
            people = [(cid, full) for cid, full in people if not _cph.id_is_reused(cx, cid)]
        for cid, full in people:
            _refresh_client_photo(email, cid)
        _refresh_client_photo(email)
        q = urllib.parse.quote(email.strip().lower(), safe="")
        with sqlite3.connect(db_path) as cx:
            for cid, full in people:
                if _cph.get_for_client(cx, cid):
                    out["candidates"].append({"key": cid, "label": f"{full}'s photo",
                                              "url": f"/client-photo-candidate/{q}/{cid}"})
            if _cph.get(cx, email):
                out["candidates"].append({"key": "email", "label": "Household photo (not assigned)",
                                          "url": f"/client-photo-candidate/{q}/email"})
        return jsonify(out)

    @app.route("/client-photo-candidate/<path:email>/<key>")
    def client_photo_candidate(email, key):
        from dashboard import client_photos as _cph
        with sqlite3.connect(db_path) as cx:
            ids = {cid for cid, _ in (_cph.fmp_people_for_email(cx, email) or [])
                   if not _cph.id_is_reused(cx, cid)}
            if len(ids) < 2 and key != "email":
                return Response("", status=404)
            if key == "email" and len(_cph.fmp_people_for_email(cx, email) or []) < 2:
                return Response("", status=404)
            rec = (_cph.get(cx, email) if key == "email"
                   else _cph.get_for_client(cx, key) if key in ids else None)
        if not rec:
            return Response("", status=404)
        resp = Response(rec["blob"], mimetype=rec["content_type"])
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/test/<test_id>/photo-pick", methods=["POST"])
    def pick_client_photo(test_id):
        """Save a candidate photo as THIS intake's person's own photo, locally and on
        prod, keyed by their FileMaker id. Never writes the shared email row."""
        from dashboard import client_photos as _cph
        body = request.get_json(silent=True) or {}
        key = str(body.get("key") or "").strip()
        with sqlite3.connect(db_path) as cx:
            email, name = _test_person(cx, test_id)
            # The page names the person it showed the choice for. If the saved intake now
            # names someone else, the pick would land on the wrong person (round 2).
            if _cph._name_key(body.get("name") or "") != _cph._name_key(name):
                return jsonify({"ok": False, "error": (
                    "The intake name changed. Save the header, then pick again.")}), 409
            ids = {cid for cid, _ in (_cph.fmp_people_for_email(cx, email) or [])
                   if not _cph.id_is_reused(cx, cid)}
            pid = _cph.fmp_person_for(cx, email, name)
            if not pid:
                return jsonify({"ok": False, "error": (
                    "The intake name matches none of the FileMaker clients on this email "
                    "exactly. Fix the intake name first.")}), 409
            rec = (_cph.get(cx, email) if key == "email"
                   else _cph.get_for_client(cx, key) if key in ids else None)
            if not rec:
                return jsonify({"ok": False, "error": "that photo is not on file"}), 404
            _cph.put_for_client(cx, pid, email, rec["blob"], rec["content_type"],
                                source="console")
        prod_pushed = _push_photo(email, pid, rec["blob"], rec["content_type"], "console")
        return jsonify({"ok": True, "person": pid, "prod_pushed": prod_pushed})

    @app.route("/test/<test_id>/report")
    def report_present(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            narrative = get_narrative(cx, test_id)
        rep["life_stress_curation"] = _fetch_life_stress_curation(
            ((rep.get("client") or {}).get("email") or ""))
        html = render_present(rep, narrative, _primary_intro(), primary_on=_primary_on(test_id))
        return Response(_with_primary_added(test_id, rep, html), mimetype="text/html")

    @app.route("/test/<test_id>/report.pdf")
    def report_present_pdf(test_id):
        import os
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            narrative = get_narrative(cx, test_id)
        rep["life_stress_curation"] = _fetch_life_stress_curation(
            ((rep.get("client") or {}).get("email") or ""))
        # One read of the switches for the whole print, so the downloaded PDF and the
        # portal published with it can never disagree (review, 2026-10-19).
        on = _primary_on(test_id)
        # One PDF is one document: the Plan's once-only lines (symptom_changes, the
        # cautions lead and routes) print in the first block that carries them.
        once = set()
        with_plan = request.args.get("plan") == "1"
        html = _with_primary_added(test_id, rep, render_present(
            rep, narrative, _primary_intro(), primary_on=on), once, with_plan)
        reports_dir = os.environ.get("BIOFIELD_REPORTS_DIR",
                                     os.path.join(os.path.expanduser("~"), "biofield-reports"))
        date = (rep.get("date") or "").replace("/", "-") or "undated"
        out = os.path.join(reports_dir, f"report_{test_id}_{date}.pdf")
        # Glen, 2026-10-18: the Plan "can be selected to print at the same time as an
        # addition to the same pdf file".
        if request.args.get("plan") == "1":
            from dashboard.biofield_plan_report import append_to_report, build
            with sqlite3.connect(db_path) as cx:
                section, _ = build(cx, test_id, (rep.get("client") or {}).get("name") or "",
                                   rep.get("date") or "", _kloud_program_if_ticked(cx, test_id, rep),
                                   printed=once)
            html = append_to_report(html, section)
            out = os.path.join(reports_dir, f"report_{test_id}_{date}_with_plan.pdf")
        try:
            save_report_pdf(html, out)          # keep a local copy to print/ship
            data = open(out, "rb").read()
        except Exception as e:
            return Response(f"PDF generation failed: {e}", status=500)
        _auto_publish(test_id, primary_on=on)   # printing also puts it on the portal
        suffix = "-with-plan" if request.args.get("plan") == "1" else ""
        return Response(data, mimetype="application/pdf", headers={
            "Content-Disposition": f'inline; filename="biofield-{test_id}{suffix}.pdf"'})

    # --- The five reports and their section buttons (Glen, 2026-10-19) ---
    def _primary_on(test_id, authored=None):
        """The sections switched on in this test's Biofield Analysis. The printed
        report, the portal and the invoice all read them here (Glen, 2026-10-19)."""
        from dashboard import biofield_report_split as rsplit
        if authored:
            test_id = "a" + str(test_id).lstrip("a")
        with sqlite3.connect(db_path) as cx:
            return rsplit.settings(cx, test_id, authored)[rsplit.PRIMARY]

    def _primary_invoice(test_id, remedies):
        """(remedies to bill, layer remedies left off, sections on) for the invoice,
        from the Biofield Analysis's buttons. At the defaults it bills what it did."""
        from dashboard import biofield_report_split as rsplit
        # The invoice routes are /author routes, so the test is always authored:
        # "/author/48" is test a48, never FileMaker test 48 (review, 2026-10-19).
        key = rsplit.test_key(test_id, authored=True)
        on = _primary_on(key, authored=True)
        with sqlite3.connect(db_path) as cx:
            powders = []
            if rsplit.PURE_POWDERS in on:
                from dashboard.biofield_plan_report import plan
                powders = rsplit.pure_powder_names(plan(cx, key))
        billed = rsplit.invoice_remedies(remedies, on, powders)
        left_off = rsplit.left_off(remedies, on)
        return billed, left_off, on

    def _split_ctx(test_id, rep=None):
        """(report data, Glen-only note html) for the five reports."""
        from html import escape
        from dashboard import biofield_report_split as rsplit
        # Anything that leaves the scan's infoceuticals out of Remedy Sources is a
        # scan problem: Glen sees it here, and the PDF route refuses to print Remedy
        # Sources with it (review, 2026-10-19).
        scan_problem, note = [], []
        with sqlite3.connect(db_path) as cx:
            if rep is None:
                rep = _report_for(cx, test_id)
            client = rep.get("client") or {}
            email = (client.get("email") or "").strip()
            marks, order, names = None, [], None
            try:
                from dashboard.e4l_scan_marks import infoceutical_marks
                from dashboard.biofield_authoring import infoceutical_names_by_code
                sctx = _scan_for(rep) if email else {}
                if not email:
                    scan_problem.append("This client has no email, so no scan was looked up")
                elif not (sctx or {}).get("found"):
                    scan_problem.append("No scan was found for this client")
                else:
                    marks = infoceutical_marks(cx, e4l_db, sctx.get("scan_id"))
                    order = rsplit.recommended_order(e4l_db, sctx.get("scan_id"))
                    if marks is None:
                        scan_problem.append("The scan has no id to read")
                names = infoceutical_names_by_code(cx) or {}
            except Exception as exc:  # said to Glen, never silent
                scan_problem.append(f"The scan could not be read: {exc!r}"[:300])
            for key in ("recommended_error", "purple_error"):
                if (marks or {}).get(key):
                    scan_problem.append(f"Scan: {marks[key]}")
            # A FileMaker test's layers are its own; it never reads an authored chain.
            chain = None if rsplit.is_authored(test_id) else [
                (l.get("remedy") or "").strip() for l in rep.get("layers") or []
                if (l.get("remedy") or "").strip()]
            ctx = rsplit.load(cx, test_id, client.get("name") or "", rep.get("date") or "",
                              _kloud_program_if_ticked(cx, test_id, rep), marks, order, names,
                              chain=chain)
            on = rsplit.settings(cx, test_id)
        if scan_problem:
            note += [n + ". Remedy Sources leaves out the scan's infoceuticals, and will "
                     "not print with Infoceuticals switched on" for n in scan_problem]
        if ctx.get("unnamed_codes"):
            note.append("No name in the product list for " + ", ".join(ctx["unnamed_codes"])
                        + ". Remedy Sources leaves them out")
        ctx["scan_problem"] = scan_problem
        glen = "".join(f"<details class=plan-glen open><summary>{escape(n)}. Not printed."
                       "</summary></details>" for n in note)
        return ctx, on, glen

    def _primary_intro():
        """The Biofield Analysis's lead and personal passage; empty prints nothing."""
        from dashboard import biofield_report_split as rsplit
        try:
            with sqlite3.connect(db_path) as cx:
                return rsplit.primary_intro(cx)
        except Exception:
            return ()

    def _with_primary_added(test_id, rep, report_html, once=None, plan_follows=False):
        """The Biofield Analysis with any other section Glen switched on in it added
        after the narrative. With none on, the report is unchanged.

        `plan_follows`: the Plan is appended to the same PDF. The cautions lead and
        routes then go with the cautions: in this block only when it prints some,
        otherwise in the Plan (review round 3). symptom_changes stays at the top of
        this block, the first plan block of the document."""
        from dashboard import biofield_report_split as rsplit
        from dashboard.biofield_plan_report import append_to_report
        with sqlite3.connect(db_path) as cx:
            on = rsplit.settings(cx, test_id)[rsplit.PRIMARY]
        if not any(k not in rsplit.LAYER_SECTIONS for k in on):
            return report_html
        ctx, _, _ = _split_ctx(test_id, rep)
        lead_here = not plan_follows or bool(rsplit.added_cautions(ctx, on))
        added = rsplit.primary_added(ctx, on, once, lead_here)
        return append_to_report(report_html, added) if added else report_html

    @app.route("/test/<test_id>/reports")
    def split_reports(test_id):
        """Glen's page for the five reports: each one's section buttons, the print
        ticks and the Singly / Grouped switch."""
        from dashboard import biofield_report_split as rsplit
        ctx, on, glen = _split_ctx(test_id)
        picked, mode = rsplit.print_choice(request.args)
        return Response(rsplit.render_page(ctx, test_id, on, glen, picked, mode),
                        mimetype="text/html")

    @app.route("/test/<test_id>/report-sections", methods=["POST"])
    def split_report_sections(test_id):
        """Save one section button for this client (Glen: "yes, save per client")."""
        from dashboard import biofield_report_split as rsplit
        body = request.get_json(silent=True) or {}
        if not isinstance(body.get("on"), bool):
            return jsonify({"ok": False, "error": "on must be true or false"}), 400
        try:
            with sqlite3.connect(db_path) as cx:
                rsplit.set_section(cx, test_id, str(body.get("report") or ""),
                                   str(body.get("section") or ""), body["on"])
                on = rsplit.settings(cx, test_id)
        except ValueError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        return jsonify({"ok": True, "on": {r: sorted(v) for r, v in on.items()}})

    @app.route("/test/<test_id>/reports.pdf")
    def split_reports_pdf(test_id):
        """One PDF of the stand-alone reports named in r=. Grouped makes one file of
        them all in report order. Singly makes one file per report, so the page asks
        for each separately and this refuses more than one."""
        import os
        import urllib.parse as _up
        from dashboard import biofield_report_split as rsplit
        mode = request.args.get("mode") or "singly"
        if mode not in ("singly", "grouped"):
            return Response("mode must be singly or grouped", status=400)
        ctx, on, _ = _split_ctx(test_id)
        jobs = rsplit.print_jobs(request.args.getlist("r"), mode, ctx["client_name"])
        if len(jobs) != 1:
            return Response("Ask for one file: tick a report, and one report at a time "
                            "when printing singly.", status=400)
        name, reports = jobs[0]
        if ("remedy_sources" in reports and rsplit.cs.INFOCEUTICALS in on["remedy_sources"]
                and ctx.get("scan_problem")):
            return Response(
                "Remedy Sources was not made. " + ". ".join(ctx["scan_problem"])
                + ". Its Infoceuticals list comes from the scan. Fix the scan, or switch "
                "Infoceuticals off in Remedy Sources to print it without them.",
                status=409, mimetype="text/plain")
        html = rsplit.grouped_html(ctx, reports, on)
        reports_dir = os.environ.get("BIOFIELD_REPORTS_DIR",
                                     os.path.join(os.path.expanduser("~"), "biofield-reports"))
        date = (ctx["date"] or "").replace("/", "-") or "undated"
        folder = os.path.join(reports_dir, f"reports_{test_id}_{date}")
        os.makedirs(folder, exist_ok=True)
        out = os.path.join(folder, name)
        # Each request renders to a file of its own, then the finished file takes the
        # client's name. Two requests never share a path as a buffer (review,
        # 2026-10-19).
        import tempfile
        fd, work = tempfile.mkstemp(dir=folder, prefix=".rendering-", suffix=".pdf")
        os.close(fd)
        try:
            save_report_pdf(html, work)
            with open(work, "rb") as fh:
                data = fh.read()
            os.replace(work, out)
        except Exception as e:
            return Response(f"PDF generation failed: {e}", status=500)
        finally:
            if os.path.exists(work):
                os.remove(work)
        how = "attachment" if request.args.get("download") == "1" else "inline"
        ascii_name = name.encode("ascii", "replace").decode().replace("?", "_")
        return Response(data, mimetype="application/pdf", headers={
            "Content-Disposition": f'{how}; filename="{ascii_name}"; '
                                   f"filename*=UTF-8''{_up.quote(name)}"})

    def _plan_for(test_id):
        from dashboard.biofield_plan_report import build
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            program = _kloud_program_if_ticked(cx, test_id, rep)
            section, lacking = build(cx, test_id, (rep.get("client") or {}).get("name") or "",
                                     rep.get("date") or "", program)
        rep["_kloud_program"] = program
        return rep, section, lacking

    @app.route("/test/<test_id>/plan")
    def plan_report(test_id):
        """The Foods, Remedies and Healing Tools Plan on its own (Glen, 2026-10-18).
        A box for Glen, never printed, names the ticked items with no approved
        explanation yet."""
        from html import escape
        from dashboard.biofield_plan_report import kloud_lines, lost_ticks, plan, plan_page
        rep, section, lacking = _plan_for(test_id)
        with sqlite3.connect(db_path) as cx:
            lost = lost_ticks(cx, test_id)
            kloud_ticked = bool(kloud_lines(plan(cx, test_id)))
        note = ""
        if lacking:
            rows = "".join(f"<li>{escape(name)} ({escape(cond)})</li>"
                           for _, name, cond in lacking)
            note = (f"<details class=plan-glen><summary>{len(lacking)} ticked "
                    f"entr{'y has' if len(lacking) == 1 else 'ies have'} no approved "
                    "explanation, so each prints its line alone. Not printed.</summary>"
                    f"<ul>{rows}</ul></details>")
        if lost:
            # A tick that cannot print must not vanish without a word to Glen.
            rows = "".join(f"<li>{escape(name)} ({escape(cond)}): {escape(why)}</li>"
                           for _, cond, name, why in lost)
            note += (f"<details class=plan-glen open><summary>{len(lost)} ticked "
                     f"entr{'y is' if len(lost) == 1 else 'ies are'} left out of the "
                     "Plan. Not printed.</summary>"
                     f"<ul>{rows}</ul></details>")
        if kloud_ticked and not rep.get("_kloud_program"):
            note += ("<details class=plan-glen open><summary>The Kloud line names no program. "
                     "No Phase is saved on this Biofield or an earlier one, and no Intake "
                     "terrain answer was found. Not printed.</summary></details>")
        return Response(plan_page(f"<div class=plan>{note}</div>{section}" if note
                                  else section), mimetype="text/html")

    @app.route("/test/<test_id>/overview")
    def intervention_overview(test_id):
        """Glen's overview chart of ticked items against clinical patterns
        (2026-10-18). A working view: never printed, never on the portal."""
        from dashboard.biofield_overview import overview, render_page
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            data = overview(cx, test_id, rep.get("layers") or [])
        return Response(render_page(data, (rep.get("client") or {}).get("name") or "",
                                    rep.get("date") or ""), mimetype="text/html")

    @app.route("/test/<test_id>/plan.pdf")
    def plan_report_pdf(test_id):
        import os
        from dashboard.biofield_plan_report import plan_page
        rep, section, _ = _plan_for(test_id)
        html = plan_page(section)
        reports_dir = os.environ.get("BIOFIELD_REPORTS_DIR",
                                     os.path.join(os.path.expanduser("~"), "biofield-reports"))
        date = (rep.get("date") or "").replace("/", "-") or "undated"
        out = os.path.join(reports_dir, f"plan_{test_id}_{date}.pdf")
        try:
            save_report_pdf(html, out)
            data = open(out, "rb").read()
        except Exception as e:
            return Response(f"PDF generation failed: {e}", status=500)
        return Response(data, mimetype="application/pdf", headers={
            "Content-Disposition": f'inline; filename="plan-{test_id}.pdf"'})

    # --- Biofield test requests (Glen, 2026-10-23) ---
    # Each acts on the local DB only. Start test creates the authored test, links the
    # request to it and sends the browser to it. Yes and No answer a possible request.
    @app.route("/request/<int:rid>/start", methods=["POST"])
    def request_start(rid):
        with sqlite3.connect(db_path) as cx:
            tid, err = biofield_requests.start(cx, rid)
        if err:
            return {"ok": False, "error": err}, 409
        return {"ok": True, "test_id": tid, "url": f"/author/{tid}"}

    @app.route("/request/<int:rid>/yes", methods=["POST"])
    def request_yes(rid):
        with sqlite3.connect(db_path) as cx:
            ok, err = biofield_requests.approve(cx, rid)
        return ({"ok": True}, 200) if ok else ({"ok": False, "error": err}, 409)

    @app.route("/request/<int:rid>/no", methods=["POST"])
    def request_no(rid):
        with sqlite3.connect(db_path) as cx:
            ok, err = biofield_requests.decline(cx, rid)
        return ({"ok": True}, 200) if ok else ({"ok": False, "error": err}, 409)

    @app.route("/request/<int:rid>/done", methods=["POST"])
    def request_done(rid):
        with sqlite3.connect(db_path) as cx:
            ok, err = biofield_requests.mark_done(cx, rid)
        return ({"ok": True}, 200) if ok else ({"ok": False, "error": err}, 409)

    # --- Authoring (Increment 4a) ---
    @app.route("/author/new", methods=["POST"])
    def author_new():
        with sqlite3.connect(db_path) as cx:
            tid = create_test(cx, "", "", "")
        return redirect(f"/author/{tid}")

    def _with_hand_added(cx, test_id, profile):
        """The profile's conditions plus the items added by hand on this intake.

        A hand-added item lives only as an accepted decision, never in the profile.
        The page folded them in and the Clinical Summary buttons did not, so Alyssa
        Fukushima's hand-added Sleep Difficulty showed ticked and never reached
        "Clinical layers" (Glen, 2026-09-22). Every checklist build goes through here.
        """
        from dashboard.biofield_clinical_proposals import accepted_labels
        profile = profile or {}
        accepted = accepted_labels(cx, test_id)
        # A diagnosis Glen approved from the client's records joins as a row too.
        # Not for an address that is shared now, or cannot be checked (review round 2).
        try:
            from dashboard.biofield_records import approved_diagnoses
            from dashboard.biofield_gmail import people_on_address
            _email = _test_email(cx, test_id)
            _n = people_on_address(e4l_db, _email) if _email else None
            if _email and _n is not None and _n <= 1:
                accepted = accepted + approved_diagnoses(cx, _email)
        except Exception:
            pass
        if not accepted:
            return profile
        profile = dict(profile)
        current = profile.get("conditions") or []
        if isinstance(current, str):
            current = [x.strip() for x in current.replace(";", ",").split(",") if x.strip()]
        profile["conditions"] = list(current) + accepted
        return profile

    @app.route("/author/<test_id>")
    def author_edit(test_id):
        from dashboard.biofield_report_html import group_layers
        from dashboard.biofield_stress import list_stresses
        from dashboard.biofield_clinical_checklist import build as build_clinical_checklist
        from dashboard.biofield_clinical_proposals import (
            apply_order, apply_selection, dismissed_labels, item_key,
        )
        from dashboard.biofield_authoring import stress_suggestions
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            dv = dimension_values(cx, DEPTH_KEY)
            transcript = get_notes(cx, test_id)
            transcript_updated = get_notes_updated(cx, test_id)
            # Stresses each layer's remedies cover, keyed by card layer number so the
            # cards can show them inline (chain_rows grouped to match the head cards).
            groups = group_layers(rep.get("layers") or [])
            chain_rows = [{"layer": g["layer"], "head": g["head"], "remedy": r.get("remedy"),
                           "rid": r.get("rid")}
                          for g in groups for r in g["rows"]]
            sdata = list_stresses(cx, test_id, chain_rows)
            covered = {L["layer"]: L["stresses"] for L in sdata.get("by_layer") or []}
            # Ruling 8 (Glen, 14 November 2026): how many detected stresses no layer
            # covers yet. The stress panel's own grouping, shown as a count only.
            uncovered_count = len(sdata.get("unassigned") or [])
            narrative = get_narrative(cx, test_id)
            c_email = ((rep.get("client") or {}).get("email") or "").strip()
            # CI intentionally supplies a fake console secret.  Do not let the
            # default live-profile lookup turn author-page tests into repeated
            # external requests; injected test/profile providers still run.
            profile = (
                fetch_profile(c_email)
                if c_email and not (using_default_fetch_profile and os.environ.get("CI"))
                else {}
            )
            # None means the lookup FAILED, which is not an empty profile.
            profile_unavailable = bool(c_email) and profile is None
            history_arriving = (bool(c_email) and not profile_unavailable
                                and _history_may_be_arriving(cx, test_id, profile))
            profile = _with_hand_added(cx, test_id, profile)
            from dashboard.biofield_clinical_checklist import remedies_for
            from dashboard.biofield_clinical_checklist import stress_pattern
            def clinical_remedies(label):
                # History, the condition program's own list, and hand-added remedies,
                # minus anything forgotten. The picker counts the program list, so
                # leaving it out here is what showed "No common remedies recorded yet"
                # under a condition the dropdown had just offered as having several.
                # history_lookup lets a combined card carry the folded condition's
                # history too: it is fetched per label, so a fold used to lose it.
                return remedies_for(cx, label,
                                    historical=stress_suggestions(cx, label),
                                    history_lookup=lambda l: stress_suggestions(cx, l))
            clinical_checklist = build_clinical_checklist(
                profile, rep.get("layers") or [], sdata,
                remedy_lookup=clinical_remedies,
                stress_lookup=lambda label: stress_pattern(cx, label),
                cx=cx,
            )
            hidden = {item_key(label) for label in dismissed_labels(cx, test_id)}
            clinical_checklist = [item for item in clinical_checklist
                                  if item_key(item.get("label")) not in hidden]
            clinical_checklist = apply_order(cx, test_id, clinical_checklist)
            clinical_checklist = apply_selection(cx, test_id, clinical_checklist)
            # A condition whose pattern chain loops has no usable pattern: its card is
            # flagged like one with none (review round 3 N3).
            try:
                from dashboard.biofield_clinical_head_term import _key as _hk, pattern_cycles
                _cyc = pattern_cycles(cx, test_id)
                for _item in clinical_checklist:
                    if _hk(_item.get("label")) in _cyc:
                        _item["pattern_cycle"] = True
            except Exception as _ce:
                print(f"[pattern-cycle] {test_id}: skipped: {_ce!r}", flush=True)
            # Five rated sections under every row (Glen, 2026-10-17). The remedy list
            # becomes the first one; a failure here leaves the plain list showing.
            clinical_botanical = None
            try:
                from dashboard import biofield_clinical_sections as _cs
                clinical_botanical = _cs.botanical_setting(cx, test_id)
                # Which infoceuticals the client's latest scan recommends and which
                # are purple on it (Glen, 2026-10-17). No scan, no marks.
                scan_marks, _sctx = None, {}
                try:
                    from dashboard.e4l_scan_marks import infoceutical_marks
                    _sctx = _scan_for(rep) if c_email else {}
                    if (_sctx or {}).get("found"):
                        scan_marks = infoceutical_marks(cx, e4l_db, _sctx.get("scan_id"))
                except Exception as _me:
                    print(f"[scan-marks] {test_id}: skipped: {_me!r}", flush=True)
                    # Say so on the page rather than look like a client with no scan.
                    scan_marks = {"recommended": None, "purple": None,
                                  "recommended_error": repr(_me)[:200],
                                  "purple_error": repr(_me)[:200]}
                for _item in clinical_checklist:
                    _item["sections"] = _cs.sections_for(
                        cx, test_id, _item.get("label"),
                        remedies=_item.get("common_remedies") or [],
                        chosen_remedies=_cs.row_ticks(_item),
                        botanical=clinical_botanical, marks=scan_marks)
                # Purple infoceuticals tick themselves on a scan dated from 2026-10-18
                # (Glen). A failure leaves the page as the practitioner left it.
                # All rows commit together or none do.
                _auto = False
                try:
                    for _item in clinical_checklist:
                        _auto = bool(_cs.auto_tick_purple(
                            cx, test_id, _item.get("label"), _item["sections"],
                            _cs.row_ticks(_item),
                            (scan_marks or {}).get("scan_id"),
                            (_sctx or {}).get("scan_date") if scan_marks else "")) or _auto
                    cx.commit()
                except Exception as _ae:
                    cx.rollback()
                    _auto = False
                    print(f"[auto-tick] {test_id}: skipped: {_ae!r}", flush=True)
                if _auto:
                    clinical_checklist = apply_selection(cx, test_id, clinical_checklist)
                    for _item in clinical_checklist:
                        _item["sections"] = _cs.sections_for(
                            cx, test_id, _item.get("label"),
                            remedies=_item.get("common_remedies") or [],
                            chosen_remedies=_cs.row_ticks(_item),
                            botanical=clinical_botanical, marks=scan_marks)
                # The scan's Phase sets the Kloud program (Glen, 2026-10-18). Only a
                # page with a ticked Kloud item looks it up.
                _kl = [en for _item in clinical_checklist for sec in _item["sections"]
                       for en in sec.get("items") or []
                       if en.get("checked") and "kloud" in str(en.get("name") or "").lower()]
                if _kl:
                    try:
                        _prog, _src = _kloud_program(cx, test_id, rep, c_email)
                    except Exception as _ke:
                        print(f"[kloud] {test_id}: skipped: {_ke!r}", flush=True)
                        _prog, _src = "", ""
                    for en in _kl:
                        en["kloud_program"], en["kloud_source"] = _prog, _src
                # A row counts as checked when it is ticked or any remedy on it is.
                # The scan panel loads separately; it reads these labels to link a
                # PRL focus area to this client's own conditions.
                # A failed profile fetch renders without the client's history rows.
                # Saving that list would overwrite the last good labels the scan panel
                # reads (Steve Fox, 1 Dec, a reload during a prod restart).
                if not profile_unavailable:
                    from dashboard.biofield_prl_section import remember_rows
                    remember_rows(cx, test_id, [_i.get("label") for _i in clinical_checklist])
                _cs.flag_food_conflicts([
                    (_item.get("display_label") or _item.get("label"),
                     bool(_item.get("checked") or _item.get("selected_remedies")),
                     _item["sections"]) for _item in clinical_checklist])
            except Exception as _se:
                print(f"[clinical-sections] {test_id}: skipped: {_se!r}", flush=True)
            # Each item's grouped factors, kept as their own list (Glen, 2026-10-16:
            # "separate"), and the factors still free to add to one.
            clinical_free_factors = None
            try:
                from dashboard import biofield_clinical_groups as _cg
                _gfactors, _records_ok = _group_factors(cx, test_id)
                _fmap = _cg.item_factors(cx, test_id, _records_ok)
                for _item in clinical_checklist:
                    # Keyed on the row's canonical label, which approve() maps every
                    # typed name to, as every other row action does.
                    _item["factors"] = _fmap.get(item_key(_item.get("label"))) or []
                # A factor whose item is hidden from this checklist would show nowhere,
                # so it is offered again (review round 3).
                _shown = {item_key(_i.get("label")) for _i in clinical_checklist}
                clinical_free_factors = [
                    f["factor"] for f in
                    _cg.ungrouped(cx, test_id, _gfactors or [])] + [
                    f for k, fs in _fmap.items() if k not in _shown for f in fs]
            except Exception as _ge:
                print(f"[clinical-groups] {test_id}: skipped: {_ge!r}", flush=True)
        with sqlite3.connect(db_path) as cx:
            fstate = biofield_fee.build_fee_state(c_email, fee_get, get_no_charge(cx, test_id))
        # What this client has been dispensed before, ranked. Best-effort: a
        # reference panel must never be the reason the authoring page fails.
        dispensed_error = None
        try:
            from dashboard import biofield_dispensed as _disp
            from dashboard import fmp_orders as _fmpo
            # Most of a long-standing client's history predates this system:
            # Debra Herndon had 2 orders here and 8 in FileMaker. Matched on NAME
            # as well as email, because one household email can be five people.
            # Prod holds the full legacy history and the emails found for rows that had
            # none; the local copy held 424 invoices of about 15,700
            # (2026-10-16). The local copy is the fallback, and the panel says so.
            _hist = fetch_fmp_history(c_email) if fetch_fmp_history else None
            if _hist is None and fetch_fmp_history:
                print(f"[dispensed] {datetime.datetime.now().isoformat(timespec='seconds')} "
                      f"test {test_id}: prod FileMaker history unavailable; "
                      f"using the local copy", flush=True)
                dispensed_error = dispensed_error or "FileMaker history from prod unavailable"
            if _hist is None:
                _hist = []
                try:
                    with sqlite3.connect(db_path) as _fcx:
                        _hist = _fmpo.client_order_history(_fcx, email=c_email) or []
                except Exception as _fe:
                    print(f"[dispensed] fmp history skipped: {_fe!r}", flush=True)
            _older = _disp.fmp_orders_for(_hist, (rep.get("client") or {}).get("name"), c_email)
            # Call the INJECTED seam, not the concrete function: client_orders is a
            # create_app dependency and the author route's tests assert it is used.
            # The default implementation returns a list that also carries the reason it
            # may be empty, so a failed lookup can be told from an empty history without
            # changing the seam's contract.
            _client_orders = client_orders(c_email)
            dispensed_error = getattr(_client_orders, "error", None) or dispensed_error
            dispensed = _disp.frequency(list(_client_orders) + _older, c_email)
            if dispensed_error:
                # Which test, and when. The lookup's own line carries neither, so on
                # 2026-10-12 25 failures could be traced only to between 4 and 13 clients.
                print(f"[dispensed] {datetime.datetime.now().isoformat(timespec='seconds')} "
                      f"test {test_id}: store orders unavailable ({dispensed_error}); "
                      f"showing {len(_older)} FileMaker orders", flush=True)
            # The conditions each remedy is already used for, so the row can offer
            # them as one-click pairings.
            from dashboard.biofield_clinical_checklist import conditions_for_remedy
            with sqlite3.connect(db_path) as _ccx:
                for _row in dispensed:
                    _row["conditions"] = conditions_for_remedy(_ccx, _row["name"])
        except Exception as _de:
            print(f"[dispensed] skipped: {_de!r}", flush=True)
            dispensed = []
            dispensed_error = f"the dispensed panel failed to build ({type(_de).__name__})"
        # The folds the practitioner has declared, so the intake list can show two of
        # the client's answers as the one condition they were combined into. Read here
        # rather than in the renderer, which is a pure string builder with no database.
        # A failure leaves both maps empty, which renders exactly as before.
        _alias_map, _display_map = {}, {}
        try:
            from dashboard.biofield_clinical_checklist import (
                aliases as _al, display_labels as _dl)
            with sqlite3.connect(db_path) as _acx:
                _alias_map, _display_map = _al(_acx), _dl(_acx)
        except Exception as _ae:
            print(f"[clinical] alias map skipped: {_ae!r}", flush=True)
        with sqlite3.connect(db_path) as _ncx:
            _narr_warnings = _narrative_warnings(_ncx, test_id, narrative)
        try:
            from dashboard import history_links as _hlp
            _hl_html = _hlp.render_panel(e4l_db, (rep.get("client") or {}).get("e4l_client_id") or "",
                                         rep.get("date") or "")
        except Exception as _he:
            print(f"[history-links] panel skipped: {_he!r}", flush=True)
            _hl_html = ""
        # A namesake on another email is offered, never taken (2026-11-06 review).
        # Only for an intake no E4L client on its own email answers, so the full-name
        # scan stays off every normal page load.
        _suggest = None
        try:
            if _subject_of(rep)["by"] in ("unresolved", "none"):
                from dashboard.biofield_e4l import suggest_intake_client
                _c = rep.get("client") or {}
                _suggest = suggest_intake_client(e4l_db, _c.get("email") or "",
                                                 _c.get("name") or "")
        except Exception as _se:
            print(f"[e4l-suggest] {test_id}: skipped: {_se!r}", flush=True)
        _notified = ""
        try:
            from dashboard import biofield_test_notified as _btn
            with sqlite3.connect(db_path) as _tcx:
                _notified = _btn.notified_at(_tcx, test_id)
        except Exception as _ne:
            print(f"[notified] {test_id}: not read: {_ne!r}", flush=True)
        return Response(render_author_html(rep, dv, transcript, covered_by_layer=covered,
                                           uncovered_count=uncovered_count,
                                           narrative=narrative, fee_state=fstate,
                                           narrative_warnings=_narr_warnings,
                                           clinical_checklist=clinical_checklist,
                                           clinical_free_factors=clinical_free_factors,
                                           clinical_botanical=clinical_botanical,
                                           dispensed=dispensed,
                                           dispensed_error=dispensed_error,
                                           intake_priorities=(profile or {}).get(
                                               "intake_priorities") or [],
                                           profile_unavailable=profile_unavailable,
                                           history_arriving=history_arriving,
                                           alias_map=_alias_map, display_map=_display_map,
                                           history_links_html=_hl_html,
                                           e4l_suggestion=_suggest,
                                           client_notified=bool(_notified)),
                        mimetype="text/html")

    @app.route("/author/<test_id>/invoice-view")
    def author_invoice_view(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            c_email = ((rep.get("client") or {}).get("email") or "").strip()
        with sqlite3.connect(db_path) as cx:
            fstate = biofield_fee.build_fee_state(c_email, fee_get, get_no_charge(cx, test_id))
        return Response(render_invoice_page(rep, fstate), mimetype="text/html")

    @app.route("/author/<test_id>/view-portal")
    def author_view_portal(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        client = rep.get("client") or {}
        email = (client.get("email") or "").strip().lower()
        if not email:
            return Response("Save the client's email before opening their portal.", status=400)
        try:
            url = portal_link_fetch(email, (client.get("name") or "").strip())
        except Exception as e:
            return Response(f"Could not open client portal: {str(e)[:200]}", status=502)
        return redirect(url) if url else Response("Client portal link unavailable.", status=502)

    @app.route("/author/<test_id>/depth", methods=["POST"])
    def author_depth(test_id):
        d = request.get_json(silent=True) or {}
        side = d.get("side")
        if side not in ("stress", "remedy") or not d.get("rid"):
            return {"error": "bad params"}
        with sqlite3.connect(db_path) as cx:
            dim_tag(cx, "auth_" + side, d.get("rid"), DEPTH_KEY, d.get("rank"))
        return {"ok": True}

    @app.route("/author/<test_id>/header", methods=["POST"])
    def author_header(test_id):
        d = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            was_email, was_name, _was_cid = _intake_ident(cx, test_id)
            posted_cid = d.get("client_id")
            if posted_cid is None and (
                    (d.get("name") is not None
                     and (d.get("name") or "").strip() != was_name)
                    or (d.get("email") is not None
                        and (d.get("email") or "").strip().lower() != was_email.lower())):
                posted_cid = ""        # a different person: a stale id must not win
            update_header(cx, test_id, name=d.get("name"), email=d.get("email"),
                          date=d.get("date"), client_id=posted_cid)
            # Keep the E4L client the header now names, so the id wins from here on.
            # Only a sure match is stored: the stored id itself or the one person on the
            # email with this name. A namesake on another email waits for Glen's
            # Confirm (/e4l-client/confirm).
            email, name, cid = _intake_ident(cx, test_id)
            subj = _subject(cid, email, name)
            if subj["by"] in ("id", "email+name"):   # never a first-name match
                sure = str(subj["client"]["client_id"])
                if sure != cid:
                    update_header(cx, test_id, client_id=sure)
                    cid = sure
            ctx, _ = _e4l(cx, test_id)  # client now known -> pull recent E4L scan
            _seed_stresses(cx, test_id)  # synthesize + seed stress coverage if scan found
        invoice = {"ok": False, "reason": "no_email"}
        email = (d.get("email") or "").strip()
        if email:
            previous = invoice_latest(email) or {}
            if (previous.get("ok") and previous.get("status") not in
                    ("cancelled", "delivered", "done") and
                    previous.get("pay_status") != "paid"):
                invoice = {"ok": True, "order_id": previous.get("order_id"),
                           "reason": "existing"}
            else:
                paid = invoice_paid_check(email) or {}
                if paid.get("paid"):
                    invoice = {"ok": True, "order_id": paid.get("order_id"),
                               "reason": "prepaid"}
                else:
                    _fee = {"slug": biofield_invoice.BIOFIELD_SLUG, "qty": 1}
                    _htag = _household_share(test_id, email)["tag"]
                    if _htag:
                        _fee["note"] = _htag   # an animal's fee is marked as its own
                    invoice = invoice_create(
                        {"name": d.get("name") or "", "email": email},
                        [_fee],
                        invoice_note=biofield_invoice.DEFAULT_INVOICE_NOTE,
                        idempotency_key=(d.get("idempotency_key") or ""))
                    # Store whose fee draft this is, so a household raise later reads
                    # its lines as this intake's (2026-11-14 review, round 5).
                    try:
                        if invoice.get("ok") and invoice.get("order_id"):
                            _store_invoice_link(test_id, invoice, only_if_unlinked=True)
                            with sqlite3.connect(db_path) as _lcx:
                                if _htag:
                                    biofield_progress.remember_household_tag(
                                        _lcx, test_id, _htag)
                    except Exception as _le:
                        print(f"[progress] {test_id}: header link not stored: {_le!r}",
                              flush=True)
        return {"ok": True, "e4l": ctx, "html": _e4l_panel(test_id, ctx),
                "invoice": invoice, "client_id": cid}

    @app.route("/author/<test_id>/e4l-client/confirm", methods=["POST"])
    def author_e4l_client_confirm(test_id):
        """Glen confirms the namesake on another email is this intake's subject.

        A full-name match on another email is only offered (suggest_intake_client):
        it can be an unrelated person or animal. Confirming stores that client id on
        the intake, and from then on the id decides species, scans and photo. Refused
        when the offer no longer stands, so a stale page cannot store a stranger."""
        from dashboard.biofield_e4l import suggest_intake_client
        body = request.get_json(silent=True) or {}
        want = str(body.get("client_id") or "").strip()
        held = str(body.get("held") or "").strip()
        with sqlite3.connect(db_path) as cx:
            email, name, cid = _intake_ident(cx, test_id)
            sug = suggest_intake_client(e4l_db, email, name)
            if not want or not sug or str(sug["client_id"]) != want:
                return {"ok": False, "error": "That suggestion no longer applies. "
                                              "Reload the page."}, 409
            # Only when the intake still holds what the page held: another tab may
            # have picked a client since this page loaded (outside review).
            from dashboard.biofield_authoring import _now
            changed = cx.execute(
                "UPDATE biofield_auth_tests SET e4l_client_id=?, updated_at=? "
                "WHERE id=? AND COALESCE(e4l_client_id,'')=?",
                (want, _now(), int(str(test_id).lstrip("a") or 0), held)).rowcount
            cx.commit()
            if not changed:
                return {"ok": False, "error": "This page is out of date: the intake now "
                                              "holds another client. Reload the page."}, 409
        _forget_subjects()
        return {"ok": True, "client_id": want}

    @app.route("/author/<test_id>/fee", methods=["POST"])
    def author_fee(test_id):
        d = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        if not email:
            return {"ok": False, "error": "Add a client email in the header first."}, 400
        try:
            cents = biofield_fee.dollars_to_cents(d.get("dollars"))
        except (ValueError, TypeError):
            return {"ok": False, "error": "Enter a valid non-negative amount."}, 400
        fee_set(email, cents, (d.get("note") or "").strip())
        with sqlite3.connect(db_path) as cx:
            state = biofield_fee.build_fee_state(email, fee_get, get_no_charge(cx, test_id))
        return {"ok": True, "html": render_fee_panel(state)}

    @app.route("/author/<test_id>/terrain", methods=["POST"])
    def author_terrain(test_id):
        """One live-session terrain field set by hand: phase, location, or one of the
        four BSI numbers (bsi_a..bsi_d). An empty value clears it. Answers with the
        whole terrain state, so the page shows Regulation from the stored numbers.

        The hands-free recording sends handsfree=true (ruling 7: the value goes in for
        review), matched=false for a location not on the stress list, and field "bsi"
        with all four numbers at once, saved all or nothing. The BSI location is the
        field "bsi_location", like "location". A hand edit clears that field's review
        mark."""
        from dashboard.biofield_authoring import set_terrain_bsi
        d = request.get_json(silent=True) or {}
        hf = bool(d.get("handsfree"))
        with sqlite3.connect(db_path) as cx:
            try:
                if d.get("field") == "bsi":
                    set_terrain_bsi(cx, test_id, d.get("value"), handsfree=hf)
                else:
                    set_terrain_field(cx, test_id, d.get("field"), d.get("value"),
                                      handsfree=hf, matched=d.get("matched") is not False)
            except ValueError as e:
                return {"ok": False, "error": str(e)}, 400
            state = terrain_state(authored_report(cx, test_id))
        return {"ok": True, **state}

    @app.route("/author/<test_id>/terrain/confirm", methods=["POST"])
    def author_terrain_confirm(test_id):
        """Glen confirms the terrain values the hands-free recording wrote, as they
        stand: every review mark on the terrain panel clears."""
        from dashboard.biofield_authoring import TERRAIN_FIELDS, mark_terrain_review
        with sqlite3.connect(db_path) as cx:
            mark_terrain_review(cx, test_id, TERRAIN_FIELDS, None)
            state = terrain_state(authored_report(cx, test_id))
        return {"ok": True, **state}

    @app.route("/author/<test_id>/fee/no-charge", methods=["POST"])
    def author_fee_no_charge(test_id):
        on = bool((request.get_json(silent=True) or {}).get("on"))
        with sqlite3.connect(db_path) as cx:
            set_no_charge(cx, test_id, on)
        return {"ok": True, "no_charge": on}

    @app.route("/author/<test_id>/fee/clear", methods=["POST"])
    def author_fee_clear(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        if not email:
            return {"ok": False, "error": "Add a client email in the header first."}, 400
        fee_clear(email)
        with sqlite3.connect(db_path) as cx:
            state = biofield_fee.build_fee_state(email, fee_get, get_no_charge(cx, test_id))
        return {"ok": True, "html": render_fee_panel(state)}

    @app.route("/author/<test_id>/caregiver-billing", methods=["GET", "POST"])
    def author_caregiver_billing(test_id):
        """Bill with caregiver (Glen, 2026-09-19): who may pay for this client, who is
        remembered, and (POST {caregiver_email, on}) set it. Raising the invoice needs
        no change here: the server routes a remembered member's lines itself."""
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        if not email:
            return {"ok": True, "caregivers": [], "remembered": None}
        body = request.get_json(silent=True) or {}
        if request.method == "POST":
            res = caregiver_billing(email, body.get("caregiver_email") or "", bool(body.get("on")))
        else:
            res = caregiver_billing(email)
        if not res.get("ok"):
            return {"ok": False, "error": res.get("error") or "Could not reach the console."}, 502
        return {"ok": True, "caregivers": res.get("caregivers") or [],
                "remembered": res.get("remembered")}

    def _same_subject(cx, tid_a, tid_b):
        a, b = _intake_subject(cx, tid_a), _intake_subject(cx, tid_b)
        if a["client"] and b["client"]:
            return bool(set(a["scan_ids"] or (a["client"]["client_id"],))
                        & set(b["scan_ids"] or (b["client"]["client_id"],)))
        if a["client"] or b["client"]:
            return False
        # An owner and her pet can share a name; a person is never an animal
        # (2026-11-14 review, round 2c).
        if _intake_is_animal(cx, tid_a) != _intake_is_animal(cx, tid_b):
            return False
        from dashboard.biofield_e4l import _person_key
        return _person_key(_intake_ident(cx, tid_a)[1]) == _person_key(_intake_ident(cx, tid_b)[1])

    def _draft_clash(test_id, email, oid, allow_household=False, on_my_email=False):
        """Why this intake must not edit the open draft on its email, or "".

        Prod finds the open draft by email, and an owner and her pet share one. The
        draft is this subject's when it is stored for this test, or for another test of
        the same subject. Stored for someone else, or stored for nobody while another
        subject's intake shares the email, it is left alone (2026-11-06 review, round
        3). A second draft cannot be keyed per subject: the next raise would find the
        newest one by email and merge into it."""
        with sqlite3.connect(db_path) as cx:
            links = biofield_progress.stored_links(cx)
            sources = biofield_progress.link_sources(cx)
            # Every test stored for this order, never only the first: a pet and two
            # people on one email must not let the second person past the pet's link
            # (2026-11-14 review, round 1).
            holders = [t for t, o in links.items() if int(o) == int(oid)]
            # A household member billed with a caregiver shares the caregiver's
            # invoice. Its lines carry billed_for and the merge keeps them, so it
            # does not block the caregiver (14 Dec 2026). Only a caller tied to the
            # order is let past: one that holds it, or one on the order's own email
            # (on_my_email). Anyone else still meets the member as its holder
            # (round 1 and round 2, 14 Dec 2026).
            _me_holds = str(test_id) in holders
            if _me_holds or on_my_email:
                holders = [t for t in holders if t == str(test_id)
                           or not biofield_progress.caregiver_shared(
                               sources, test_id, t, _me_holds)]
            owner = next((t for t in holders if t != str(test_id)), None)
            if holders and all(t == str(test_id) for t in holders):
                return ""
            if owner:
                others = [t for t in holders if t != str(test_id)]
            else:
                others = [f"a{r[0]}" for r in cx.execute(
                    "SELECT id FROM biofield_auth_tests WHERE lower(trim(email))=? "
                    "AND id<>?", (email.strip().lower(),
                                  int(str(test_id).lstrip("a") or 0)))]
            for t in others:
                if not _same_subject(cx, t, test_id):
                    if (allow_household and _humans_on_email(cx, email) <= 1
                            and (_intake_is_animal(cx, t)
                                 or _intake_is_animal(cx, test_id))):
                        # A pet and its owner share one invoice (Glen 2026-11-14).
                        # Each raise replaces only its own tagged lines.
                        continue
                    who = _intake_ident(cx, t)[1] or "another client"
                    return (f"Not added: the open invoice draft on this email (order "
                            f"#{oid}) {'is' if owner else 'may be'} {who}'s, another "
                            "intake on this email. Adding this one would change their "
                            "invoice. Finish or cancel that draft first.")
        return ""

    def _humans_on_email(cx, email):
        """How many distinct people (not animals) have an intake on this email."""
        tests = [f"a{r[0]}" for r in cx.execute(
            "SELECT id FROM biofield_auth_tests WHERE lower(trim(email))=?",
            (email.strip().lower(),))]
        people = []
        for t in tests:
            if _intake_is_animal(cx, t):
                continue
            if not any(_same_subject(cx, t, p) for p in people):
                people.append(t)
        return len(people)

    def _email_has_household(test_id, email):
        """True when another subject's intake shares this email and an animal is
        among them. Wider than sharers: two people and a pet count too, so a
        hand-off never replaces a draft another intake may hold (round 2c)."""
        with sqlite3.connect(db_path) as cx:
            tid_n = int(str(test_id).lstrip("a") or 0)
            others = [f"a{r[0]}" for r in cx.execute(
                "SELECT id FROM biofield_auth_tests WHERE lower(trim(email))=? AND id<>?",
                (email.strip().lower(), tid_n))]
            diff = [t for t in others if not _same_subject(cx, t, test_id)]
            return bool(diff) and (_intake_is_animal(cx, test_id)
                                   or any(_intake_is_animal(cx, t) for t in diff))

    def _household_share(test_id, email, order_id=None, items=None):
        """How this intake's lines sit on a household invoice its email shares.

        Returns a dict:
          tag: "For <first name>" when this intake is an animal and another subject's
            intake shares its email, else "". Two pets with one first name get full
            names, and then the test id (2026-11-14 review, round 2).
          sharers: the other subjects' tests that may hold the same order.
          own_tags: tags this subject wrote before, so a rename keeps its old lines.
            "" is added when order_id is linked to this pet alone: its untagged lines
            are from before the owner had an intake.
          known_tags: every pet's tags on the email, old and current.
          animal_tags: the same set, used to gate pets' lines kept on the draft.
          pet_only: the pet tests when order_id is linked to pets alone. The owner
            is then refused while the draft holds untagged lines."""
        out = {"tag": "", "sharers": [], "own_tags": set(), "known_tags": set(),
               "pet_only": [], "linked": []}
        with sqlite3.connect(db_path) as cx:
            tid_n = int(str(test_id).lstrip("a") or 0)
            others = [f"a{r[0]}" for r in cx.execute(
                "SELECT id FROM biofield_auth_tests WHERE lower(trim(email))=? AND id<>?",
                (email.strip().lower(), tid_n))]
            me = str(test_id)
            me_animal = _intake_is_animal(cx, me)
            # Only one person and their pets share (2026-11-14 review, round 2): with
            # two people on the email, nobody can tell whose untagged lines are whose.
            out["sharers"] = ([t for t in others if not _same_subject(cx, t, me)
                               and (me_animal or _intake_is_animal(cx, t))]
                              if _humans_on_email(cx, email) <= 1 else [])
            animals = [t for t in [me] + others if _intake_is_animal(cx, t)]
            names = {t: ((_intake_ident(cx, t)[1] or "").split()) for t in animals}

            stored = biofield_progress.stored_household_tags(cx)

            def tag_of(t):
                # Capitalised, so prod's supply check reads it as a tag.
                words = [w[:1].upper() + w[1:] for w in (names.get(t) or [])] or [
                    "Your", "Pet"]
                rival_t = [o for o in animals if o != t and not _same_subject(cx, o, t)]
                rivals = [[w[:1].upper() + w[1:] for w in (names.get(o) or [])]
                          for o in rival_t]
                # A tag another pet wrote before stays that pet's, even after a rename.
                taken = set().union(*[stored[o] for o in stored
                                      if o != t and not _same_subject(cx, o, t)])
                first = "For " + words[0]
                full = "For " + " ".join(words)
                if first not in taken and not any(r[:1] == words[:1] for r in rivals):
                    return first
                if full not in taken and not any(r == words for r in rivals):
                    return full
                return full + " " + t.upper()

            for t in animals:
                out["known_tags"].add(tag_of(t))
                out["known_tags"] |= stored.get(t, set())
            # Every animal's lines are marked, shared or not (Glen 2026-11-14: "yes",
            # a pet's own remedies earn no membership months). Unmarked is a person.
            if me_animal:
                out["tag"] = tag_of(me)
                out["own_tags"] = set().union(*[stored.get(t, set()) for t in [me] + others
                                                if _same_subject(cx, t, me)])
            if order_id is not None and out["sharers"]:
                linked = [t for t, o in biofield_progress.stored_links(cx).items()
                          if int(o) == int(order_id)]
                out["linked"] = linked
                # A stored tag means the pet has raised onto a shared draft before,
                # and its lines since then are marked. Untagged lines are then the
                # owner's, from a header or an earlier raise (2026-11-14 review,
                # round 4). Without one, the pet raised alone and they are its own.
                # Read from the draft itself, never from the stored history alone: a
                # tag stored before a failed create marks nothing (round 7).
                _linked_tags = set().union(*[stored.get(t, set()) for t in linked])
                _marked = any(biofield_invoice.household_tag_of(i.get("note"),
                                                                _linked_tags)
                              for i in (items or []))
                if (linked and out["tag"] and not _marked
                        and all(_same_subject(cx, t, me) for t in linked)):
                    out["own_tags"].add("")
                elif (linked and not me_animal and not _marked
                      and all(_intake_is_animal(cx, t) for t in linked)):
                    # The draft is the pet's alone. Its untagged lines may be the
                    # pet's, or the owner's from a raise whose link was never stored
                    # (2026-11-14 review, round 2), so they are never re-tagged here.
                    out["pet_only"] = sorted(set(linked))
        out["animal_tags"] = set(out["known_tags"])
        return out

    def _store_invoice_link(test_id, created, sharers=(), only_if_unlinked=False):
        """Remember which order this test's invoice is. Returns (stored, why, note).

        Every path that opens an order for an intake stores it here. Prod may bill the
        lines to a caregiver's open order (bill with caregiver): then the link is
        stored as "caregiver" and shared with that order's holders, and note says
        whose invoice it is (14 Dec 2026). Otherwise only the given sharers and
        members stored as billed with a caregiver may hold the same order. Raises on
        a database error; callers treat the link as best-effort."""
        oid = created.get("order_id")
        if not oid:
            return False, "", ""
        with sqlite3.connect(db_path) as cx:
            links = biofield_progress.stored_links(cx)
            sources = biofield_progress.link_sources(cx)
        # Replacement chains, so an order another test reaches through a replaced
        # order is refused too. Unreadable: only the same number counts here, and
        # the list and the click guard still check chains.
        chains, cerr = order_fetch(sorted(set(links.values()) | {int(oid)}))
        if cerr:
            print(f"[progress] {test_id}: chains not read: {cerr}", flush=True)
        resolve = biofield_progress.resolver(chains)
        new = resolve(int(oid))
        carer = created.get("billed_to_caregiver") is True
        co = sorted(t for t, o in links.items() if t != str(test_id)
                    and (int(o) == int(oid) or resolve(int(o)) == new)
                    and (carer or sources.get(t) == "caregiver"))
        note = ""
        with sqlite3.connect(db_path) as cx:
            ok, why = biofield_progress.link_order(
                cx, test_id, oid, source="caregiver" if carer else "invoice",
                only_if_unlinked=only_if_unlinked, resolve=resolve,
                share_with=list(sharers or ()) + co)
            if ok and carer:
                # Named from the caregiver's own intake: a holder not itself billed
                # with a caregiver.
                own = [t for t in co if sources.get(t) != "caregiver"]
                who = next((n for n in (_intake_ident(cx, t)[1] for t in own) if n),
                           "") or "the caregiver"
                note = (f"On {who}'s invoice #{oid}"
                        + (f", shared with intake {', '.join(co)}" if co else "")
                        + ". This intake's lines are marked as its own.")
        return ok, ("" if ok else why), note

    def _invoice_refused_note(refused, species_unknown):
        if not refused:
            return ""
        if species_unknown:
            return ("Left off: this client's species is unknown, so only infoceuticals "
                    "were invoiced. Record person or animal, then click Add remedies to invoice again. Not "
                    "invoiced: " + ", ".join(refused) + ".")
        return ("Left off: an animal gets infoceuticals only, so these were not "
                "invoiced: " + ", ".join(refused) + ".")

    def _gate_invoice_lines(lines, catalog, previous_items, known, refused):
        """Lines an animal (or an unknown species) may be charged: the analysis, any
        service, and infoceuticals. A product line is named by the catalog, else by
        the draft's own item; one that cannot be named is left off. Each name left
        off is appended to `refused`."""
        from dashboard.animal_infoceuticals import is_infoceutical_remedy
        by_slug = {}
        for item in (catalog or []):
            if isinstance(item, dict) and item.get("slug"):
                by_slug[item["slug"]] = item
        prev_names = {(i.get("slug") or ""): (i.get("name") or "")
                      for i in previous_items or [] if isinstance(i, dict)}
        kept = []
        for line in lines or []:
            slug = (line.get("slug") or "").strip()
            item = by_slug.get(slug) or {}
            if slug == biofield_invoice.BIOFIELD_SLUG or item.get("service"):
                kept.append(line)
                continue
            name = (item.get("name") or prev_names.get(slug) or "").strip()
            if name and is_infoceutical_remedy(name, known):
                kept.append(line)
                continue
            label = name or slug
            if label and label not in refused:
                refused.append(label)
        return kept

    import threading as _raise_threading
    _raise_lock = _raise_threading.Lock()

    @app.route("/author/<test_id>/invoice", methods=["POST"])
    def author_invoice(test_id):
        # One raise at a time: an owner's and a pet's raise each read the shared draft,
        # merge, and write it whole, so two at once lost one of them (2026-11-14
        # review, round 2). Edit Invoice in prod is not covered by this lock.
        with _raise_lock:
            return _author_invoice_locked(test_id)

    def _author_invoice_locked(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        client = rep.get("client") or {}
        email = (client.get("email") or "").strip()
        if not email:
            return {"ok": False, "error": "Add a client email in the header first."}, 400
        # Per-remedy quantity = the line's Bottles field, default 1 (Glen 2026-09-25).
        remedies = []
        for l in (rep.get("layers") or []):
            nm = (l.get("remedy") or "").strip()
            if not nm:
                continue
            remedies.append({"name": nm, "qty": biofield_invoice.line_bottles(l)})
        # An animal is invoiced infoceuticals only (Glen, 2026-11-06). An FF already on
        # its chain is left off the draft and named in the reply, never charged. An
        # unknown species blocks FFs too, as the + button does: an unreadable e4l.db or
        # a pet whose species nobody recorded must not be charged an FF.
        with sqlite3.connect(db_path) as cx:
            species_unknown = bool(_species_needed(cx, test_id))
            gate = species_unknown or _intake_is_animal(cx, test_id)
            animal_refused = (_not_infoceuticals(cx, [r["name"] for r in remedies])
                              if gate else [])
            _known_info = _info_known(cx) if gate else set()
        remedies = [r for r in remedies if r["name"] not in animal_refused]
        # The invoice follows the Biofield Analysis's section buttons (Glen, 2026-10-19).
        remedies, left_off, _ = _primary_invoice(test_id, remedies)
        from html import escape as _esc
        from dashboard import biofield_report_split as _rsplit
        catalog = invoice_fetch_catalog()
        # Never re-charge a Biofield Analysis the client already paid for: drop the fee
        # line when a paid analysis order exists, invoicing remedies only. If that leaves
        # nothing (no remedies, like a pre-paid analysis-only intake), skip the raise.
        paid = invoice_paid_check(email) or {}
        with sqlite3.connect(db_path) as cx:
            no_charge = get_no_charge(cx, test_id)
        # No line means no biofield-analysis order, which is what withholds the care
        # window, the 30-day month and member pricing -- all three follow the line.
        include_fee = not paid.get("paid") and not no_charge
        # Rule C (Glen, 2026-10-23): a 1 / 2 / 3 month supply, chosen beside the
        # invoice buttons. Each remedy's bottles multiply by it; the analysis never
        # does. Always applied to the report's own counts, so it cannot compound.
        _body = request.get_json(silent=True) or {}
        supply_posted = "supply_months" in _body
        supply_months = biofield_invoice.normalize_supply_months(_body.get("supply_months"))
        built = biofield_invoice.build_invoice_lines(client, remedies, catalog,
                                                     include_fee=include_fee,
                                                     supply_months=supply_months)
        if not built["lines"]:
            note = ("No charge for this analysis and no remedies to invoice, so no "
                    "invoice was created." if no_charge else
                    f"Biofield Analysis already paid (order #{paid.get('order_id')}) — "
                    "no remedies to invoice, so no new invoice was created.")
            return {"ok": True, "already_paid": not no_charge, "no_charge": no_charge,
                    "order_id": None if no_charge else paid.get("order_id"),
                    "added": 0, "skipped": built["skipped"],
                    "warning": _esc(" ".join(x for x in (
                        _rsplit.left_off_warning(left_off),
                        _invoice_refused_note(animal_refused, species_unknown)) if x)),
                    "note": note,
                    "print_url": "", "orders_url": "", "external_ref": "", "total_dollars": "",
                    "left_off": left_off, "animal_refused": animal_refused,
                    "species_unknown": species_unknown}
        # A repeated raise refreshes Biofield-sourced remedies from the schedule,
        # while keeping lines added manually in Edit Invoice on the current draft.
        previous = invoice_latest(email) or {}
        update_order_id = (
            previous.get("order_id")
            if (previous.get("ok")
                and previous.get("status") not in ("cancelled", "delivered", "done")
                and previous.get("pay_status") != "paid")
            else None
        )
        share = _household_share(test_id, email, update_order_id,
                                 previous.get("items") or [])
        tag, sharers = share["tag"], share["sharers"]
        if tag:
            for _ln in built["lines"]:
                _ln["note"] = biofield_invoice.household_note(tag[4:], _ln.get("note") or "")
        if gate:
            # This intake's own lines first, before any merge (2026-11-06 review).
            built["lines"] = _gate_invoice_lines(built["lines"], catalog,
                                                 previous.get("items") or [],
                                                 _known_info, animal_refused)
        joining = False
        if update_order_id:
            # update_order_id is the newest order on this intake's own email.
            clash = _draft_clash(test_id, email, update_order_id, allow_household=True,
                                 on_my_email=True)
            if clash:
                return {"ok": False, "error": clash, "draft_order_id": update_order_id}, 409
            if sharers and share["pet_only"] and any(
                    (it.get("slug") == biofield_invoice.BIOFIELD_SLUG
                     or (it.get("source") or "").strip().lower() == "biofield")
                    and not biofield_invoice.household_tag_of(it.get("note"),
                                                              share["known_tags"])
                    for it in previous.get("items") or []):
                with sqlite3.connect(db_path) as cx:
                    _pn = _intake_ident(cx, share["pet_only"][0])[1] or "the pet"
                return {"ok": False, "draft_order_id": update_order_id, "error": (
                    f"Not added: the open invoice draft on this email (order "
                    f"#{update_order_id}) is {_pn}'s, and its lines are not yet marked "
                    f"as {_pn}'s. Open {_pn}'s intake and click Add remedies to invoice first, then this one.")}, 409
            if sharers and tag and not share["linked"]:
                # No test is stored for this draft. Its untagged lines are read as the
                # owner's, so a pet whose remedies are already there untagged would
                # be charged twice (2026-11-14 review, round 3).
                _new = {(ln.get("slug") or "") for ln in built["lines"]
                        if ln.get("slug") != biofield_invoice.BIOFIELD_SLUG}
                _dup = sorted({it.get("slug") for it in previous.get("items") or []
                               if (it.get("source") or "").strip().lower() == "biofield"
                               and not biofield_invoice.household_tag_of(
                                   it.get("note"), share["known_tags"])
                               and it.get("slug") in _new})
                if _dup:
                    return {"ok": False, "draft_order_id": update_order_id, "error": (
                        f"Not added: the open invoice draft on this email (order "
                        f"#{update_order_id}) already has {', '.join(_dup)} with no "
                        "name on it, and no intake is stored for it. Open the order and "
                        "check whose lines they are, or cancel it, then click Add remedies to invoice again.")}, 409
            if sharers:
                # A shared household invoice: replace only this intake's lines and keep
                # the other subject's lines, fee and hand-added lines as they are.
                built["lines"] = biofield_invoice.merge_household_lines(
                    built["lines"], previous.get("items") or [], tag,
                    own_tags=share["own_tags"], known_tags=share["known_tags"],
                    own_email=email)
                joining = bool(tag)
                # A pet's lines kept on the draft, hand-added ones too, are gated
                # like its raised ones (2026-11-14 review, round 2).
                _pets = [ln for ln in built["lines"] if biofield_invoice.household_tag_of(
                    ln.get("note"), share["animal_tags"])
                    and not biofield_invoice.is_other_members_line(ln, email)]
                if _pets:
                    if not gate:
                        with sqlite3.connect(db_path) as cx:
                            _known_info = _info_known(cx)
                    _ok = _gate_invoice_lines(_pets, catalog, previous.get("items") or [],
                                              _known_info, animal_refused)
                    _drop = [id(ln) for ln in _pets if not any(ln is k for k in _ok)]
                    built["lines"] = [ln for ln in built["lines"] if id(ln) not in _drop]
            else:
                built["lines"] = biofield_invoice.merge_manual_invoice_lines(
                    built["lines"], previous.get("items") or [], own_email=email)
                if gate:
                    # The merge keeps lines already on the open draft, and one of those
                    # can be an FF from before (2026-11-06 review). Filter them too.
                    # Another member's lines are hers, never this animal's (round 3).
                    _theirs = [ln for ln in built["lines"]
                               if biofield_invoice.is_other_members_line(ln, email)]
                    built["lines"] = _gate_invoice_lines(
                        [ln for ln in built["lines"]
                         if not biofield_invoice.is_other_members_line(ln, email)],
                        catalog, previous.get("items") or [],
                        _known_info, animal_refused) + _theirs
        note = biofield_invoice.build_invoice_note(rep.get("phase"), rep.get("location"))
        create_kwargs = {"invoice_note": note,
                         "idempotency_key": ((request.get_json(silent=True) or {})
                                             .get("idempotency_key") or "")}
        if update_order_id:
            create_kwargs["update_order_id"] = update_order_id
        if joining:
            # The owner's invoice: their note and their month count stay as they are.
            create_kwargs["invoice_note"] = biofield_invoice.KEEP_NOTE
        elif supply_posted:
            create_kwargs["supply_months"] = supply_months
        if tag:
            # Stored before prod is written: a tag on the invoice that this app does
            # not know would read as the owner's (2026-11-14 review, round 2c).
            with sqlite3.connect(db_path) as cx:
                biofield_progress.remember_household_tag(cx, test_id, tag)
        created = invoice_create(
            {"name": client.get("name"), "email": email}, built["lines"], **create_kwargs)
        if not created.get("ok"):
            return {"ok": False, "error": created.get("error") or "Order creation failed."}, 502
        # Remember which order this test's invoice is, so the list never has to guess
        # it by email (Glen, 2026-10-23). Best-effort: the invoice already exists.
        # Refused when another test holds the order (a household raise that updated the
        # same open order); the page says so.
        link_refused, carer_note = "", ""
        try:
            _ok, link_refused, carer_note = _store_invoice_link(test_id, created,
                                                                sharers=sharers)
        except Exception as _le:
            print(f"[progress] {test_id}: order link not stored: {_le!r}", flush=True)
        link = invoice_link(created.get("order_id"))
        total = created.get("total_cents")
        accepted = created.get("accepted_slugs") or []
        added_count = len(accepted) if accepted else len(built["lines"])
        warning = ""
        if no_charge:
            warning = ("No charge for this analysis — this invoice is for remedies only, "
                       "and it earns no membership or member pricing.")
        elif not include_fee:
            warning = (f"Biofield Analysis already paid (order #{paid.get('order_id')}) — "
                       "this invoice is for remedies only.")
        elif accepted and biofield_invoice.BIOFIELD_SLUG not in accepted:
            warning = "The Biofield Analysis line was not accepted by the console; open the order in Orders to check."
        elif accepted and len(accepted) < len(built["lines"]):
            warning = f"{len(built['lines']) - len(accepted)} line(s) were not accepted by the console."
        # What the Biofield Analysis's buttons left off, shown beside the result. The
        # page puts warning into innerHTML, so the names are escaped.
        off = _rsplit.left_off_warning(left_off, fee_only=include_fee and not remedies)
        if off:
            warning = (warning + " " if warning else "") + _esc(off)
        if carer_note:
            warning = (warning + " " if warning else "") + _esc(carer_note)
        if link_refused:
            warning = ((warning + " " if warning else "") + _esc(
                f"Not stored against this test: {link_refused}. Its line in the list "
                "shows this invoice as approximate."))
        if animal_refused:
            warning = ((warning + " " if warning else "") + _esc(
                _invoice_refused_note(animal_refused, species_unknown)))
        return {"ok": True, "already_paid": bool(paid.get("paid")), "no_charge": no_charge,
                "animal_refused": animal_refused, "species_unknown": species_unknown,
                "print_url": link.get("print_url") if link.get("ok") else "",
                "order_id": created.get("order_id"),
                "orders_url": biofield_invoice.default_orders_link(created.get("order_id")),
                "edit_url": biofield_invoice.default_edit_order_link(created.get("order_id")),
                "external_ref": created.get("external_ref"),
                "added": added_count,
                "skipped": built["skipped"],
                "not_ready": built.get("not_ready") or [],
                "warning": warning,
                "left_off": left_off,
                "supply_months": supply_months,
                "total_dollars": biofield_fee.cents_to_dollars(total) if total is not None else ""}

    def _this_tests_invoice(test_id, email):
        """(order_id, error) for View invoice and Edit invoice.

        The order stored for this test wins, followed to whatever replaced it: a
        household member's lines sit on the caregiver's order, under another email.
        Without one, the newest Biofield order on the intake's email. A cancelled
        unpaid order is never the answer: its link opens nothing (Hershey Connour's
        View invoice opened #191, 14 Dec 2026)."""
        with sqlite3.connect(db_path) as cx:
            linked = biofield_progress.linked_order(cx, test_id)
        if linked:
            orders, ferr = order_fetch([int(linked)])
            cur = None if ferr else biofield_progress.follow(int(linked), orders)
            if cur is None:
                # Unreadable: no guess by email, and no link that may be dead
                # (round 2, 14 Dec 2026). Say so instead.
                return None, (f"Could not check order #{int(linked)}, stored for this "
                              f"intake ({ferr or 'prod did not return it'}). Try again.")
            if not biofield_progress.is_dead(cur):
                return int(cur["id"]), None
        if not email:
            return None, "Add a client email first."
        latest = invoice_latest(email) or {}
        oid = latest.get("order_id")
        if not latest.get("ok") or not oid:
            return None, latest.get("error") or "No invoice found."
        if biofield_progress.is_dead(latest):
            return None, (f"No open invoice for this intake. The latest on its email, "
                          f"order #{oid}, is cancelled.")
        return oid, None

    @app.route("/author/<test_id>/invoice/status")
    def author_invoice_status(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        oid, _err = _this_tests_invoice(test_id, email)
        if not oid:
            return {"ok": True, "exists": False}
        return {"ok": True, "exists": True, "order_id": oid,
                "edit_url": biofield_invoice.default_edit_order_link(oid)}

    @app.route("/author/<test_id>/invoice/view")
    def author_invoice_view_latest(test_id):
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
        email = ((rep.get("client") or {}).get("email") or "").strip()
        oid, err = _this_tests_invoice(test_id, email)
        if not oid:
            return {"ok": False, "error": err}, (
                502 if err.startswith("Could not check") else 400 if not email else 404)
        link = invoice_link(oid) or {}
        if not link.get("ok") or not link.get("print_url"):
            return {"ok": False, "error": link.get("error") or "Invoice link unavailable."}, 502
        _auto_publish(test_id)   # printing an invoice also puts the report on the portal
        return {"ok": True, "order_id": oid, "print_url": link["print_url"],
                "edit_url": biofield_invoice.default_edit_order_link(oid)}

    @app.route("/author/<test_id>/invoice/publish", methods=["POST"])
    def author_invoice_publish(test_id):
        oid = (request.get_json(silent=True) or {}).get("order_id")
        if not oid:
            return {"ok": False, "error": "no order_id"}, 400
        # Prod finds the latest order by email, and an owner and her pet share one.
        # Another subject's order is never published from this intake (outside review).
        with sqlite3.connect(db_path) as cx:
            _pub_email = _intake_ident(cx, test_id)[0]
        # The order is on this intake's own email when it is that email's newest.
        _mine = bool(_pub_email) and str(
            (invoice_latest(_pub_email) or {}).get("order_id") or "") == str(oid)
        clash = (_draft_clash(test_id, _pub_email, oid, on_my_email=_mine)
                 if _pub_email else "")
        _pub_sh = (_household_share(test_id, _pub_email) if _pub_email
                   else {"tag": "", "sharers": [], "known_tags": set()})
        if not clash and _pub_sh["tag"] and _pub_sh.get("sharers"):
            # A pet stored as the order's only holder still publishes only an order
            # carrying its own lines (2026-11-14 review, round 2).
            clash = ("Not added: this order carries none of this pet's lines. "
                     "Adding this one would change another client's invoice.")
        if clash and not _draft_clash(test_id, _pub_email, oid, allow_household=True,
                                      on_my_email=_mine):
            # A shared household invoice is published from either intake (2026-11-14
            # review, round 1), but only once it carries this pet's lines, or for the
            # owner a pet's. An owner's own order is still never published by the pet.
            _sh = _household_share(test_id, _pub_email)
            _lt = invoice_latest(_pub_email) or {}
            _want = {_sh["tag"]} if _sh["tag"] else _sh["known_tags"]
            if (_lt.get("ok") and str(_lt.get("order_id")) == str(oid) and _want
                    and any(biofield_invoice.household_tag_of(i.get("note"), _want)
                            for i in (_lt.get("items") or []))):
                clash = ""
        if clash:
            return {"ok": False, "error": clash.replace("Not added", "Not published")
                    .replace("Adding", "Publishing")}, 409
        # The pay card must not carry an FF for an animal or an unknown species
        # (2026-11-06 review, round 3). The order's own lines are checked.
        # On a shared invoice only the pets' marked lines are gated, from either
        # intake: the owner may be charged FFs (2026-11-14 review, round 4).
        _pub_pets = (_pub_sh.get("known_tags") or set()) if _pub_sh.get("sharers") else set()
        with sqlite3.connect(db_path) as cx:
            if _ff_gate(cx, test_id) or _pub_pets:
                email = _intake_ident(cx, test_id)[0]
                latest = invoice_latest(email) or {}
                if not latest.get("ok") or str(latest.get("order_id")) != str(oid):
                    out = _ff_block(cx, test_id, [])
                    out["error"] = (f"Not published: order #{oid} is not this client's "
                                    "latest invoice, so its lines could not be checked "
                                    "for Functional Formulations. " + out["error"])
                    return {"ok": False, **out}, 409
                refused = []
                _all = not _pub_pets or _ff_gate(cx, test_id) == "unknown"
                _check = [i for i in (latest.get("items") or [])
                          if _all or biofield_invoice.household_tag_of(
                              i.get("note"), _pub_pets)]
                _gate_invoice_lines(_check, invoice_fetch_catalog(),
                                    latest.get("items") or [], _info_known(cx), refused)
                if refused:
                    out = _ff_block(cx, test_id, refused)
                    out["error"] = ("Not published: order #" + str(oid) + " holds "
                                    + ", ".join(refused) + ". " + out["error"])
                    return {"ok": False, **out}, 409
        return invoice_publish(oid)

    _RESEND_WINDOW = datetime.timedelta(minutes=15)
    # Two quick clicks must not send twice, even before prod stamps invoice_sent_at:
    # one lock per order around the send, and when this app last sent each order.
    import threading as _threading
    app.progress_send_state = {"guard": _threading.Lock(), "locks": {}, "sent": {}}

    def _send_lock(oid):
        st = app.progress_send_state
        with st["guard"]:
            return st["locks"].setdefault(int(oid), _threading.Lock())

    def _is_recent(sent):
        """True when `sent` is within the resend window. Unreadable counts as recent:
        ask rather than risk a second send."""
        try:
            at = datetime.datetime.fromisoformat(str(sent).replace("Z", "+00:00"))
        except ValueError:
            return True
        if at.tzinfo is None:
            at = at.replace(tzinfo=datetime.timezone.utc)
        return datetime.datetime.now(datetime.timezone.utc) - at < _RESEND_WINDOW

    def _progress_action_order(test_id, kind):
        """The order a list button may act on, or an error response.

        Acts only on a confirmed click, on the order STORED for this test (an order
        matched by email may be the wrong invoice), never on one stored for two tests,
        and only when prod's order, re-read now, still has the total and addressee the
        confirm showed. A replaced stored order is followed to its replacement, and the
        stored link moves to it."""
        body = request.get_json(silent=True) or {}
        if body.get("confirm") is not True:
            return None, ({"ok": False, "error": "Not done: this needs a confirm first."}, 400)
        try:
            oid = int(body.get("order_id"))
            amount = int(body.get("amount_cents"))
        except (TypeError, ValueError):
            return None, ({"ok": False, "error": "no order_id or amount_cents"}, 400)
        recipient = str(body.get("recipient") or "").strip().lower()
        if not recipient:
            return None, ({"ok": False, "error": "no recipient"}, 400)
        with sqlite3.connect(db_path) as cx:
            links = biofield_progress.stored_links(cx)
        linked = links.get(str(test_id))
        if linked is None:
            return None, ({"ok": False, "error": f"No invoice is stored for this test. Open "
                           f"order #{oid} to act on it."}, 409)
        # One re-read: every stored order, so another test that reaches the same
        # invoice through a replaced order is seen too.
        orders, ferr = order_fetch(sorted({int(o) for o in links.values()}))
        if ferr:
            return None, ({"ok": False, "error": f"Not done: could not re-read the order "
                           f"({ferr})."}, 502)
        cur = biofield_progress.follow(linked, orders)
        if not cur:
            return None, ({"ok": False, "error": f"Not done: prod did not return order "
                           f"#{linked}."}, 409)
        cur_id = int(cur["id"])
        resolve = biofield_progress.resolver(orders)
        # A pet and its owner hold one shared invoice, so either row acts on it
        # (2026-11-14 review, round 1). Anyone else holding it still blocks.
        with sqlite3.connect(db_path) as cx:
            _em = _intake_ident(cx, test_id)[0] or ""
            _sources = biofield_progress.link_sources(cx)
        _shared = set(_household_share(test_id, _em)["sharers"]) if _em else set()
        # A member billed with a caregiver shares the caregiver's invoice too.
        others = sorted(t for t, o in links.items()
                        if t != str(test_id) and t not in _shared
                        and (int(o) in (int(linked), cur_id) or resolve(o) == cur_id)
                        and not biofield_progress.caregiver_shared(
                            _sources, test_id, t, True))
        if others:
            return None, ({"ok": False, "error": f"Not done: order #{cur_id} is also stored "
                           f"for {', '.join(others)}. Open the order to act on it."}, 409)
        if cur_id != oid:
            return None, ({"ok": False, "error": f"Order #{oid} is not the invoice stored for "
                           "this test. Reload the list."}, 409)
        if (cur.get("status") or "") == "cancelled":
            return None, ({"ok": False, "error": f"Not done: order #{cur_id} is cancelled."}, 409)
        now_total = int(cur.get("total_cents") or 0)
        now_to = biofield_progress.send_to(cur)
        if now_total != amount or now_to != recipient:
            return None, ({"ok": False, "changed": True,
                           "error": f"Not done: order #{cur_id} changed since this page "
                                    f"loaded (now ${now_total / 100:,.2f} to {now_to}). "
                                    "Reload the list."}, 409)
        if kind == "email" and body.get("resend") is not True:
            sent = str(cur.get("invoice_sent_at") or "").strip()
            if sent:
                if _is_recent(sent):
                    return None, ({"ok": False, "recent": True, "sent_at": sent,
                                   "error": f"Invoice #{cur_id} was emailed at {sent}."}, 409)
        if cur_id != int(linked):
            with sqlite3.connect(db_path) as cx:
                _cg = _sources.get(str(test_id)) == "caregiver"
                ok, why = biofield_progress.link_order(
                    cx, test_id, cur_id, source="caregiver" if _cg else "replaced",
                    resolve=resolve,
                    share_with=sorted(_shared) + sorted(
                        t for t in links if t != str(test_id)
                        and biofield_progress.caregiver_shared(_sources, test_id, t, True)))
            if not ok:
                return None, ({"ok": False, "error": f"Not done: {why}."}, 409)
        return cur_id, None

    @app.route("/author/<test_id>/progress/invoice-publish", methods=["POST"])
    def progress_invoice_publish(test_id):
        oid, err = _progress_action_order(test_id, "publish")
        if err:
            return err
        return invoice_publish(oid)

    @app.route("/author/<test_id>/progress/invoice-email", methods=["POST"])
    def progress_invoice_email(test_id):
        body = request.get_json(silent=True) or {}
        try:
            posted = int(body.get("order_id"))
        except (TypeError, ValueError):
            return _progress_action_order(test_id, "email")[1]
        lock = _send_lock(posted)
        if not lock.acquire(blocking=False):
            return {"ok": False, "in_progress": True,
                    "error": f"A send of invoice #{posted} is already running."}, 409
        try:
            oid, err = _progress_action_order(test_id, "email")
            if err:
                return err
            stamp = app.progress_send_state["sent"].get(oid)
            if stamp and body.get("resend") is not True and _is_recent(stamp):
                return {"ok": False, "recent": True, "sent_at": stamp,
                        "error": f"Invoice #{oid} was emailed from here at {stamp}."}, 409
            res = invoice_send(oid)
            if isinstance(res, dict) and (res.get("ok") or res.get("unknown")):
                app.progress_send_state["sent"][oid] = (
                    datetime.datetime.now(datetime.timezone.utc).isoformat())
            return res
        finally:
            lock.release()

    @app.route("/progress/order/<int:oid>")
    def progress_open_order(oid):
        """Open an order on prod's Orders board. A redirect, so the console key never
        sits in the list page's HTML."""
        url = biofield_invoice.default_orders_link(oid)
        if not url:
            return Response("No console key configured on this machine.", status=503,
                            mimetype="text/plain")
        return redirect(url)

    @app.route("/author/<test_id>/handoff", methods=["POST"])
    def author_handoff(test_id):
        """Hand off to Rae: build a portal-seed from THIS authored chain (correct
        flat format) and push it to prod as an ai_draft for Rae to publish."""
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            client = rep.get("client") or {}
            email = (client.get("email") or "").strip()
            if not email:
                return {"ok": False, "error": "Add a client email in the header first."}, 400
            catalog = invoice_fetch_catalog()
            # The portal gets what the invoice bills: the Biofield Analysis's
            # section buttons (Glen, 2026-10-19).
            hand_on = _primary_on(test_id, authored=True)
            content = biofield_handoff.build_portal_seed(
                cx, test_id, lambda nm: biofield_invoice.resolve_line_slug(nm, catalog),
                name=client.get("name"),
                terrain_restore_ok=biofield_invoice.terrain_restore_sellable(catalog),
                name_of=lambda sl: next((c.get("name") for c in catalog or []
                                         if c.get("slug") == sl), None),
                ready=lambda sl: not biofield_invoice.is_not_ready(sl, catalog),
                primary_on=hand_on)
            # The scan date keys the portal's per-scan report AND marks this hand-off's
            # report CURRENT, so the manual Biofield wins over a stale reveal. Fall back
            # to today when the test carries no date.
            trow = cx.execute("SELECT date_test FROM biofield_auth_tests WHERE id=?",
                              (int(str(test_id).lstrip("a") or 0),)).fetchone()
            scan_date = ((trow[0] if trow else "") or "").strip() or datetime.date.today().isoformat()
        if not content["layers"]:
            return {"ok": False, "error": "No authored layers to hand off yet."}, 400
        r = biofield_invoice.default_handoff_push(email, client.get("name") or "", content,
                                                  scan_date=scan_date)
        if not r.get("ok"):
            return {"ok": False, "error": r.get("error") or "Handoff failed."}, 502
        # Also RAISE the invoice (proposed order from the authored remedies + fee) so
        # Rae reviews + publishes both. Best-effort: a failed invoice never fails the
        # handoff (the analysis is already pushed). Rae still publishes the portal.
        invoice = {"ok": False}
        try:
            remedies = biofield_handoff.report_remedies_for_invoice(
                db_path, rep, biofield_invoice.bottles_needed)
            # The invoice follows the Biofield Analysis's section buttons (Glen, 2026-10-19).
            from dashboard import biofield_report_split as _rsplit
            n_layer = len(remedies)
            remedies, _left_off, primary_on = _primary_invoice(test_id, remedies)
            # The kept layer remedies come first; anything after them is a Pure Powder.
            powders_added = remedies[n_layer - len(_left_off):]
            # Skip re-charging a paid Biofield Analysis: drop the fee line when already
            # paid (invoice remedies only), and skip the raise entirely if that empties
            # the invoice (pre-paid analysis with no remedies, e.g. Steve Fox).
            paid = invoice_paid_check(email) or {}
            with sqlite3.connect(db_path) as cx:
                no_charge = get_no_charge(cx, test_id)
            include_fee = not paid.get("paid") and not no_charge
            built = biofield_invoice.build_invoice_lines(client, remedies, catalog, include_fee=include_fee)
            # build_portal_seed has already resolved the authored remedies against
            # this exact catalog. Use those canonical slugs as the invoice source of
            # truth instead of resolving the display names a second time. The old
            # double-resolution path could silently drop every remedy and still
            # create a successful $300 service-only invoice.
            # One remedy on several layers keeps its LARGEST count, as the Intake
            # invoice does.
            qty_by_name = {}
            for r in remedies:
                key = (r.get("name") or "").strip().lower()
                if not key:
                    continue
                qty_by_name[key] = max(qty_by_name.get(key, 1), max(1, int(r.get("qty") or 1)))
            resolved_remedies = []
            for item in content.get("reorder_items") or []:
                slug = (item.get("slug") or "").strip()
                if not slug or biofield_invoice.is_not_ready(slug, catalog):
                    continue
                # A folded Terrain Restore line holds several remedies: its count is
                # the largest of theirs.
                names = biofield_invoice.held_names(item)
                if not any(_rsplit.layer_remedy_on(n, primary_on) for n in names):
                    continue
                line = {
                    "slug": slug,
                    "qty": max(qty_by_name.get((n or "").strip().lower(), 1) for n in names),
                    "source": "biofield",
                }
                if item.get("note"):
                    line["note"] = item["note"]
                resolved_remedies.append(line)
            # Pure Powders on in the Biofield Analysis: one bottle each (Glen, 2026-10-19).
            for r in powders_added:
                slug = biofield_invoice.resolve_line_slug(r.get("name") or "", catalog)
                if (not slug or slug in biofield_invoice.RECOMMEND_ONLY_SLUGS
                        or biofield_invoice.is_not_ready(slug, catalog)
                        or any(l["slug"] == slug for l in resolved_remedies)):
                    continue
                resolved_remedies.append({"slug": slug, "qty": 1, "source": "biofield"})
            if resolved_remedies:
                built["lines"] = ([{"slug": biofield_invoice.BIOFIELD_SLUG, "qty": 1}]
                                  if include_fee else []) + resolved_remedies
                built["skipped"] = []
            elif remedies and include_fee and not built.get("not_ready"):
                invoice = {
                    "ok": False,
                    "error": ("The Biofield products could not be matched to the catalog; "
                              "no service-only invoice was created."),
                    "skipped": built.get("skipped") or [],
                }
                invoice["warning"] = _rsplit.left_off_warning(_left_off)
                invoice["left_off"] = _left_off
                return {"ok": True, "layers": len(content["layers"]),
                        "remedies": len(content["reorder_items"]), "email": email,
                        "invoice": invoice, **_handoff_counts(content)}
            if not built["lines"]:
                invoice = {"ok": False, "already_paid": not no_charge, "no_charge": no_charge,
                           "order_id": None if no_charge else paid.get("order_id"),
                           "note": ("No charge for this analysis; no invoice created."
                                    if no_charge else
                                    f"Biofield Analysis already paid (order #{paid.get('order_id')}); "
                                    "no new invoice created.")}
            elif _email_has_household(test_id, email):
                # replace_open would cancel a draft a pet and its owner share, with the
                # other's lines on it (2026-11-14 review, round 1).
                invoice = {"ok": False,
                           "error": ("Not added: another intake on this email may share "
                                     "its open invoice. Use Add remedies to invoice, which edits "
                                     "only this intake's lines.")}
            else:
                # An animal's lines are marked as its own, as on a raise.
                _htag = _household_share(test_id, email)["tag"]
                if _htag:
                    # Stored first, as on a raise: a rename must not orphan these.
                    with sqlite3.connect(db_path) as _tcx:
                        biofield_progress.remember_household_tag(_tcx, test_id, _htag)
                    for _ln in built["lines"]:
                        _ln["note"] = biofield_invoice.household_note(
                            _htag[4:], _ln.get("note") or "")
                # replace_open: a re-hand-off cancels prior open drafts, so no pileup.
                note = biofield_invoice.build_invoice_note(rep.get("phase"), rep.get("location"))
                created = invoice_create({"name": client.get("name"), "email": email},
                                         built["lines"], replace_open=True, invoice_note=note,
                                         idempotency_key=((request.get_json(silent=True) or {})
                                                          .get("idempotency_key") or ""))
                if created.get("ok"):
                    # Store whose draft this is, so a later household raise knows
                    # (2026-11-14 review, round 3). Best-effort, as in the raise.
                    try:
                        if created.get("order_id"):
                            _store_invoice_link(test_id, created)
                    except Exception as _le:
                        print(f"[progress] {test_id}: hand-off link not stored: {_le!r}",
                              flush=True)
                    total = created.get("total_cents")
                    invoice = {"ok": True, "order_id": created.get("order_id"),
                               "external_ref": created.get("external_ref"),
                               "already_paid": bool(paid.get("paid")),
                               "no_charge": no_charge,
                               "lines": len(built["lines"]),
                               "skipped": built.get("skipped") or [],
                               "not_ready": built.get("not_ready") or [],
                               "replaced": len(created.get("cancelled") or []),
                               "total_dollars": biofield_fee.cents_to_dollars(total) if total is not None else ""}
                else:
                    invoice = {"ok": False, "error": created.get("error") or "invoice not created"}
            # What the Biofield Analysis's buttons left off (review, 2026-10-19). The
            # hand-off page shows it as text.
            fee_only = bool(built["lines"]) and include_fee and not resolved_remedies
            invoice["warning"] = _rsplit.left_off_warning(_left_off, fee_only=fee_only)
            invoice["left_off"] = _left_off
        except Exception as e:
            invoice = {"ok": False, "error": "adding to the invoice failed"}
        return {"ok": True, "layers": len(content["layers"]),
                "remedies": len(content["reorder_items"]), "email": email, "invoice": invoice,
                **_handoff_counts(content)}

    @app.route("/author/<test_id>/e4l")
    def author_e4l(test_id):
        with sqlite3.connect(db_path) as cx:
            ctx, _ = _e4l(cx, test_id)
        return {"e4l": ctx, "html": _e4l_panel(test_id, ctx)}

    @app.route("/api/e4l/clients")
    def api_e4l_clients():
        return {"clients": client_search(request.args.get("q", ""))}

    @app.route("/author/<test_id>/e4l/refresh", methods=["POST"])
    def author_e4l_refresh(test_id):
        """Pull this client's newest scan from the LIVE E4L portal, then re-read the
        panel. Synchronous (localhost + threaded server -> no gateway timeout); the
        browser shows a spinner while it runs (~15-20s for the Playwright login)."""
        body = request.get_json(silent=True) or {}
        client_id = body.get("client_id")
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
        client = rep.get("client") or {}
        email = client.get("email") or ""
        if client_id is None and not email:
            return {"ok": False, "error": "no client selected yet",
                    "newer": False, "e4l": scan_lookup(""),
                    "html": render_e4l_panel(scan_lookup(""))}
        before = _scan_for(rep)
        res = _fetch_live(client_id=client_id, name=client.get("name"), runner=fetch_runner)
        _forget_subjects()             # the fetch can add the subject's own E4L record
        after = _scan_for(rep)
        newer = bool(after.get("found") and (
            not before.get("found")
            or (after.get("scan_date") or "") > (before.get("scan_date") or "")))
        # One line per refresh, so "it needed two clicks" can be read back later.
        print(f"[e4l-refresh] {datetime.datetime.now().isoformat(timespec='seconds')} "
              f"test {test_id}: ok={bool(res.get('ok'))} newer={newer} "
              f"new_scans={res.get('new_scans', '?')} "
              f"download_errors={res.get('download_errors', '?')} "
              f"latest={after.get('scan_date') or '-'}"
              + (f" error={str(res.get('error'))[:120]!r}" if res.get("error") else ""),
              flush=True)
        return {"ok": bool(res.get("ok")), "error": res.get("error"),
                "newer": newer, "download_errors": res.get("download_errors", 0),
                "e4l": after, "html": _e4l_panel(test_id, after)}

    @app.route("/author/<test_id>/species", methods=["POST"])
    def author_species_answer(test_id):
        """Record Glen's answer to "person or animal?" for a client with no species."""
        from dashboard.biofield_e4l import record_species_answer
        species = ((request.get_json(silent=True) or {}).get("species") or "").strip()
        if not species:
            return {"ok": False, "error": "species required"}, 400
        with sqlite3.connect(db_path) as cx:
            row = cx.execute("SELECT email FROM biofield_auth_tests WHERE id=?",
                             (int(str(test_id).lstrip("a") or 0),)).fetchone()
        email = ((row[0] if row else "") or "").strip()
        if not email:
            return {"ok": False, "error": "No client selected yet"}, 400
        # Per subject (2026-11-06): an answer for a pet must not answer for its owner on
        # the same email. By the E4L client when resolved, else by email plus name.
        with sqlite3.connect(db_path) as cx:
            _email, name, _cid = _intake_ident(cx, test_id)
            subj = _intake_subject(cx, test_id)
        if subj["by"] in _RESOLVED:
            stored = record_species_answer(e4l_db, email, species,
                                           client_id=subj["client"]["client_id"])
        else:
            stored = record_species_answer(e4l_db, email, species, name=name)
        _forget_subjects()
        if not stored:
            return {"ok": False, "error": "The answer was not recorded: e4l.db has no "
                                          "client table here. Nothing was changed."}, 500
        return {"ok": True, "species": stored}

    @app.route("/author/<test_id>/e4l/import-reveal", methods=["POST"])
    def author_import_reveal(test_id):
        """Import the client's E4L reveal layers + remedies as needs-review
        causal-chain rows. A scan older than the freshness window is refused unless
        allow_stale is passed -- refusing outright left the practitioner with no way
        forward from the page. Appends only after an explicit force when the session
        already has rows. Synthesis runs in-process (PHI stays local)."""
        import datetime as _dt
        from dashboard import biofield_reveal_import as _ri
        _body = request.get_json(silent=True) or {}
        force = bool(_body.get("force"))
        # Two INDEPENDENT gates: allow_stale consents to an old scan, force consents to
        # appending onto a session that already has layers. Neither implies the other.
        allow_stale = bool(_body.get("allow_stale"))
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            email = ((rep.get("client") or {}).get("email") or "").strip()
            if not email:
                return {"ok": False, "reason": "No client selected yet"}
            ask = _species_needed(cx, test_id)
            if ask:
                return ask
            # An animal's causal chain recommends the E4L infoceuticals (function names),
            # not our Functional Formulations. Glen, 2026-09-18. is_animal is species !=
            # human. Unknown species never reaches here: _species_needed asked Glen first.
            #
            # Species comes from e4l.db. This used to read client_species in
            # chat_log.db, which does not exist on Glen's Mac: the lookup threw, was
            # caught, and every animal imported as a person (Sasha, 2026-09-21).
            _is_animal = _intake_is_animal(cx, test_id)
            from dashboard import biofield_reveal_preview as _rp
            token = str(_body.get("token") or "")
            stored = _rp.load(cx, test_id, token) if force and token else None
            if force and token and not stored:
                return {"ok": False, "reason": "The preview has expired. "
                                              "Click Import Reveal again."}
            if stored and stored["email"] != email.lower():
                return {"ok": False, "reason": "The client changed since the preview. "
                                              "Click Import Reveal again."}
            if stored:
                res = stored["res"]   # the layers Glen previewed, not a new model run
            else:
                try:
                    # An animal's remedy is the FileMaker remedy-list name for its code
                    # (Glen, 2026-10-01), the list the picker and the dosing read.
                    from dashboard.biofield_authoring import infoceutical_names_by_code
                    keyed, sid = _reveal_scan(rep)
                    res = ({"found": False} if keyed and not sid else
                           _ri.synthesize_reveal_layers(
                        email, scan_id=sid, today=_dt.date.today().isoformat(),
                        is_animal=_is_animal,
                        infoceutical_names=infoceutical_names_by_code(cx) if _is_animal
                        else None))
                except Exception as e:
                    return {"ok": False, "reason": f"Reveal synthesis failed: {e}"}
            if not res.get("found"):
                return {"ok": False, "reason": "No E4L scan on file"}
            stale = not res.get("fresh")
            if stale and not allow_stale:
                # Not a dead end any more: `stale` lets the page offer to go ahead,
                # rather than refusing with no way forward.
                return {"ok": False, "stale": True, "days_ago": res.get("days_ago"),
                        "reason": f"Latest scan is {res.get('days_ago')} days old "
                                  "— refresh to import, or import it anyway"}
            existing = _layer_count(rep)
            layers, skipped = res.get("layers") or [], []
            # A stored preview is checked even if the chain was emptied since, so its
            # skips are never dropped silently.
            if existing or stored:
                # Glen, 2026-10-18: add only the reveal layers no Clinical layer covers.
                # The synthesis is a model call and differs run to run, so the layers
                # Glen previews are stored and the import uses exactly those.
                split = _rp.split(cx, test_id, rep, layers, res.get("scan_id"), e4l_db)
                chain = _rp.chain_digest(rep.get("layers"))
                if not stored:
                    token = _rp.save(cx, test_id, res, split, email, chain)
                    return {"ok": False, "needs_confirm": True, "existing": existing,
                            "token": token, "preview": _rp.describe(split)}
                if chain != stored["chain"] or _rp.describe(split) != stored["preview"]:
                    return {"ok": False, "reason": "The chain changed since the preview. "
                                                  "Click Import Reveal again."}
                anyway = {str(k) for k in _body.get("add_anyway") or []}
                skipped = [s for s in split["skip"] if str(s["layer"]["_key"]) not in anyway]
                keep = {s["layer"]["_key"] for s in skipped}
                # Renumbered 1..k, so a skipped layer leaves no gap after the existing ones.
                layers = [dict(L, n=i) for i, L in
                          enumerate((L for k, L in enumerate(layers) if k not in keep), 1)]
                # Only one Import click may use a preview.
                if not _rp.consume(cx, test_id, token):
                    return {"ok": False, "reason": "That preview was already imported."}
            imported = _ri.import_layers_to_test(cx, test_id, layers,
                                                 after_layer=_last_layer_no(rep))
            # Pass already-synthesized layers so the pipeline runs only once per import.
            # All of them, skipped too: seeding rebuilds the coverage map from these, and
            # a skipped layer's scan codes are still the scan's.
            _seed_stresses(cx, test_id, force=True, layers=res.get("layers") or [])
        # Reported back so an old scan behind a chain is never a silent fact.
        return {"ok": True, "imported": imported, "stale_override": bool(stale),
                "days_ago": res.get("days_ago") if stale else None,
                "skipped": [{"title": s["layer"].get("title") or "", "rule": s["rule"],
                             "why": s["why"]} for s in skipped],
                "no_remedy_layers": sum(1 for L in layers if L.get("no_remedy"))}

    @app.route("/author/<test_id>/stresses")
    def author_stresses(test_id):
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            chain_rows = _chain_rows_for(rep)
            data = _st.list_stresses(cx, test_id, chain_rows)
        return {"data": data, "html": render_stress_panel(data)}

    @app.route("/author/<test_id>/stresses/sort", methods=["POST"])
    def author_sort_stresses(test_id):
        """Sort this intake's unsorted Mind stresses into Symptoms, Labs and Conditions.
        The page calls it once when the list says some are unsorted."""
        from dashboard import biofield_stress as _st
        from dashboard import stress_kinds as _sk
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            data = _st.list_stresses(cx, test_id, _chain_rows_for(rep))
            items = {i["id"]: i for i in data["active"] + data["balanced"]}
            labels = _sk.unsorted_labels(cx, list(items.values()))
            if not labels:
                return {"ok": True, "sorted": 0}
            try:
                n = _sk.classify(cx, labels, interpret_complete)
            except Exception as e:
                cx.rollback()
                return {"ok": False, "error": f"Could not sort ({type(e).__name__})."}
        return {"ok": True, "sorted": n}

    def _do_stress_assign(test_id, stress_ids):
        """LLM-assign unassigned stress(es) each to their best-fit layer, then
        cover_stress. stress_ids=None -> all unassigned. Returns the refreshed panel."""
        import json
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            chain_rows = _chain_rows_for(rep)
            data = _st.list_stresses(cx, test_id, chain_rows)
            unassigned = data.get("unassigned") or []
            if stress_ids is None:
                targets = unassigned
            else:
                want = {int(x) for x in stress_ids}
                targets = [s for s in unassigned if int(s.get("id")) in want]
            if not targets:
                return {"ok": True, "assigned": 0, "html": render_stress_panel(data)}
            layer_opts = data.get("by_layer") or []
            valid = [L["layer"] for L in layer_opts if L.get("layer") is not None]
            prompt = _st.build_assign_prompt(targets, layer_opts)
            try:
                raw = interpret_complete(prompt["system"], prompt["user"])
                resp = json.loads(raw) if isinstance(raw, str) else (raw or {})
                picks = _st.parse_assignments(resp, valid)
            except Exception as e:
                return {"ok": False, "error": f"Auto-assign failed: {e}"[:200]}, 502
            assigned = 0
            for s in targets:
                ln = picks.get(int(s.get("id")))
                if ln is None:
                    continue
                rids = _st.layer_rids(chain_rows, ln)
                if rids and _st.cover_stress(cx, test_id, int(s.get("id")), rids):
                    assigned += 1
            data = _st.list_stresses(cx, test_id, chain_rows)
        return {"ok": True, "assigned": assigned, "html": render_stress_panel(data)}

    @app.route("/author/<test_id>/stress/<int:sid>/assign", methods=["POST"])
    def author_stress_assign(test_id, sid):
        return _do_stress_assign(test_id, [sid])

    @app.route("/author/<test_id>/stresses/assign-all", methods=["POST"])
    def author_stresses_assign_all(test_id):
        return _do_stress_assign(test_id, None)

    def _chain_rows_for(rep):
        """One entry per remedy row, carrying the row's STORED layer number.

        An authored report's row "layer" is the row's POSITION (1..rows), not its
        layer: Peach Goddard's 7 remedies in 4 layers read as layers 1..7. Stress
        grouping, assignment and layer candidates all need the stored number, so that
        rows sharing a layer group together and a number sent back from the panel
        resolves to the same rows (layer_chain_rids reads the stored column)."""
        return [{"layer": l.get("stored_layer", l.get("layer")), "head": l.get("head"),
                 "remedy": l.get("remedy"), "rid": l.get("rid")}
                for l in (rep.get("layers") or [])]

    def _suggest_payload(data, layer_candidates=None):
        html = render_suggest_panel(data)
        if layer_candidates:
            html += render_layer_candidates_panel(layer_candidates)
        return {"ok": True, "picks": data["picks"], "uncovered": data["uncovered"],
                "source": data["source"], "pattern_key": data["pattern_key"],
                "has_pattern": data["has_pattern"], "html": html,
                "layer_candidates": layer_candidates or []}

    def _append_layers(cx, test_id, rems, refused_out=None):
        """Append each remedy as a new causal-chain layer at the bottom (existing
        layers untouched). The head is a SINGLE functional term — the root
        'Driver'-level stressor among those the remedy covers (falling back to the
        first covered stressor) — while the tail (most_affected) keeps the full list
        of covered stressors. The covered stresses still associate/balance under the
        layer via the coverage path. The remedy name is resolved to its canonical
        catalog name (the set/coverage map stores a lowercased synthesis name like
        'heart health') and dosing is auto-filled from the FF, mirroring scan-imported
        layers. Returns count."""
        from dashboard import biofield_stress as _st
        rems = [(r or "").strip() for r in (rems or []) if (r or "").strip()]
        refused = _animal_refused(cx, test_id, rems)
        rems = [r for r in rems if r not in refused]
        if refused_out is not None:
            refused_out.extend(r for r in refused if r not in refused_out)
        if not rems:
            return 0
        tnum = int(str(test_id).lstrip("a") or 0)
        rep = _report_for(cx, test_id)
        data = _st.resolve_remedy_set(cx, test_id, _chain_rows_for(rep))
        cover_by = {p["remedy"]: (p.get("covers") or []) for p in data["picks"]}
        nxt = int(cx.execute("SELECT COALESCE(MAX(layer),0) FROM biofield_auth_chain "
                             "WHERE test_id=?", (tnum,)).fetchone()[0] or 0)
        from dashboard import biofield_clinical_head_term as _ht
        from dashboard.biofield_authoring import init_auth_tables
        conds = _ht.conditions(cx, test_id)
        # One batch, committed once: both init calls commit, so they run first.
        init_auth_tables(cx)
        _st.init_stress_tables(cx)
        added = 0
        try:
            added = _append_batch(cx, test_id, rems, cover_by, nxt, conds, refused_out)
            cx.commit()
        except BaseException:
            cx.rollback()
            raise
        return added

    def _append_batch(cx, test_id, rems, cover_by, nxt, conds, refused_out=None):
        from dashboard import biofield_clinical_head_term as _ht
        added = 0
        for r in rems:
            name = resolve_remedy_name(cx, r)     # 'heart health' -> 'Heart Health'
            # The guard runs on the name that is stored: resolution can turn an
            # infoceutical-sounding text into an FF (2026-11-06 review).
            if _animal_refused(cx, test_id, [name]):
                if refused_out is not None and name not in refused_out:
                    refused_out.append(name)
                continue
            nxt += 1
            covers = cover_by.get(r, [])
            # Root driver as Head, every covered stressor in the Tail. A Clinical
            # Summary condition with a stored pattern is named by that pattern, and its
            # full wording goes to the layer's Balances (Glen, 2026-10-20).
            head, tail, wording = _ht.layer_fields(covers, conds)
            d = remedy_dosing(cx, name)           # auto-fill dosage/frequency/timing from the FF
            rid = add_chain_row(cx, test_id, nxt, head, tail, name,
                                d.get("dosage", ""), d.get("frequency", ""), d.get("timing", ""),
                                confirmed=1, origin="live", commit=False)
            _ht.link_wording(cx, test_id, wording, [rid])
            added += 1
        return added

    def _layer_fallback_map():
        """{item_code: [formulation names, priority order]} from the e4l.db formulation
        map, injected into layer_candidates so a blank layer still offers candidates.
        Empty on any error (feature degrades to coverage-only, never breaks)."""
        fb = {}
        try:
            with sqlite3.connect(e4l_db) as ecx:
                for code, name in ecx.execute(
                        "SELECT m.item_code, f.name FROM e4l_formulation_map m "
                        "JOIN formulations f ON f.id=m.formulation_id "
                        "WHERE m.item_code IS NOT NULL "
                        "ORDER BY m.priority ASC, m.id ASC").fetchall():
                    if code and name:
                        fb.setdefault(code, []).append(name)
        except Exception as e:
            print(f"[layer-fallback] {e!r}", flush=True)
        return fb

    def _layer_tiers():
        """First and second order tiers from the e4l.db formulation map, for tagging
        the layer candidates: {"by_code": {code: {name_lower: (tier, [conds])}},
        "by_pattern": {...}}. Empty on any error or before the tier columns exist."""
        import json as _json
        out = {"by_code": {}, "by_pattern": {}}
        try:
            with sqlite3.connect(e4l_db) as ecx:
                rows = ecx.execute(
                    "SELECT m.item_code, m.finding_pattern, f.name, m.order_tier, "
                    "m.qualifying_conditions FROM e4l_formulation_map m "
                    "JOIN formulations f ON f.id=m.formulation_id "
                    "ORDER BY m.priority ASC, m.id ASC").fetchall()
        except Exception as e:
            print(f"[layer-tiers] {e!r}", flush=True)
            return out
        for code, pat, name, tier, conds in rows:
            try:
                cl = _json.loads(conds or "[]")
                cl = [str(x) for x in cl if str(x or "").strip()] if isinstance(cl, list) else []
            except Exception:
                cl = []
            key, bucket = (code, "by_code") if code else (pat, "by_pattern")
            if key and name:
                out[bucket].setdefault(key, {}).setdefault(
                    name.strip().lower(), (tier, cl))
        return out

    @app.route("/author/<test_id>/suggest-remedies")
    def author_suggest_remedies(test_id):
        from dashboard import biofield_stress as _st
        force = request.args.get("force") == "computed"
        only_saved = request.args.get("only_persisted") == "1"
        with sqlite3.connect(db_path) as cx:
            # Init-time restore: the consolidation set renders only if one was
            # preserved, but the per-layer alternatives always show (they need only a
            # chain), so the panel is visible on page load without a saved set.
            if only_saved and _st.get_saved_remedy_set(cx, test_id) is None:
                rep0 = _report_for(cx, test_id)
                lc0 = _st.layer_candidates(cx, test_id, _chain_rows_for(rep0),
                                           fallback_by_code=_layer_fallback_map(),
                                           tiers=_layer_tiers())
                return {"ok": True, "html": render_layer_candidates_panel(lc0), "picks": [],
                        "uncovered": [], "source": None, "pattern_key": "",
                        "has_pattern": False, "layer_candidates": lc0}
            rep = _report_for(cx, test_id)
            chain = _chain_rows_for(rep)
            data = _st.resolve_remedy_set(cx, test_id, chain, force_computed=force)
            lc = _st.layer_candidates(cx, test_id, chain, fallback_by_code=_layer_fallback_map(),
                                      tiers=_layer_tiers())
        return _suggest_payload(data, lc)

    @app.route("/author/<test_id>/layer/<int:n>/select", methods=["POST"])
    def author_layer_select(test_id, n):
        """Swap layer <n>'s remedy to the picked candidate: update the layer's chain
        row (canonical name + auto-filled dosing, mirroring _append_layers), or add a
        row if the layer had none (a blank layer). Then persist the resulting CHAIN as
        the saved remedy set so the pick feeds the learning loop, and return the
        refreshed panel + candidates."""
        from dashboard import biofield_stress as _st
        from dashboard.biofield_authoring import update_chain_row, add_chain_row
        body = request.get_json(silent=True) or {}
        remedy = (body.get("remedy") or "").strip()
        if not remedy:
            return {"ok": False, "error": "remedy required"}, 400
        tnum = int(str(test_id).lstrip("a") or 0)
        with sqlite3.connect(db_path) as cx:
            ask = _species_needed(cx, test_id)
            if ask:
                return ask
            if _animal_refused(cx, test_id, [remedy]):
                return {"ok": False, **_ff_block(cx, test_id, [remedy])}
            name = resolve_remedy_name(cx, remedy)         # 'heart health' -> 'Heart Health'
            if _animal_refused(cx, test_id, [name]):       # the name that is stored
                return {"ok": False, **_ff_block(cx, test_id, [name])}
            d = remedy_dosing(cx, name)                    # auto-fill from the FF
            rows = cx.execute("SELECT id FROM biofield_auth_chain WHERE test_id=? AND layer=? "
                              "ORDER BY id", (tnum, n)).fetchall()
            if rows:
                update_chain_row(cx, rows[0][0], remedy=name, dosage=d.get("dosage", ""),
                                 frequency=d.get("frequency", ""), timing=d.get("timing", ""))
            else:
                add_chain_row(cx, test_id, n, (body.get("head") or ""), "", name,
                              d.get("dosage", ""), d.get("frequency", ""), d.get("timing", ""),
                              confirmed=1, origin="live")
            rep = _report_for(cx, test_id)
            chain = _chain_rows_for(rep)
            chain_rems = [(r.get("remedy") or "").strip() for r in chain if (r.get("remedy") or "").strip()]
            _st.save_remedy_set(cx, test_id, chain_rems)   # learn Glen's actual chain
            data = _st.resolve_remedy_set(cx, test_id, chain)
            lc = _st.layer_candidates(cx, test_id, chain, fallback_by_code=_layer_fallback_map(),
                                      tiers=_layer_tiers())
        return _suggest_payload(data, lc)

    @app.route("/author/<test_id>/remedy-set/suggest", methods=["POST"])
    def author_remedy_set_suggest(test_id):
        # Resolve + PERSIST, so the suggested list survives the reloads a live
        # biofield recording triggers.
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            data = _st.resolve_remedy_set(cx, test_id, _chain_rows_for(rep))
            _st.save_remedy_set(cx, test_id, data["remedies"])
            data = _st.resolve_remedy_set(cx, test_id, _chain_rows_for(rep))
        return _suggest_payload(data)

    @app.route("/author/<test_id>/remedy-set/add-one", methods=["POST"])
    def author_remedy_set_add_one(test_id):
        rem = (request.get_json(silent=True) or {}).get("remedy") or ""
        with sqlite3.connect(db_path) as cx:
            ask = _species_needed(cx, test_id)
            if ask:
                return ask
            if _animal_refused(cx, test_id, [rem]):
                return {"ok": False, **_ff_block(cx, test_id, [rem])}
            refused = []
            added = _append_layers(cx, test_id, [rem], refused)
        if refused:
            return {"ok": False, "added": added, **_ff_block(cx, test_id, refused)}
        return {"ok": True, "added": added}

    @app.route("/author/<test_id>/remedy-set", methods=["POST"])
    def author_remedy_set_save(test_id):
        from dashboard import biofield_stress as _st
        rems = (request.get_json(silent=True) or {}).get("remedies") or []
        with sqlite3.connect(db_path) as cx:
            _st.save_remedy_set(cx, test_id, rems)
            rep = _report_for(cx, test_id)
            data = _st.resolve_remedy_set(cx, test_id, _chain_rows_for(rep))
        return _suggest_payload(data)

    @app.route("/author/<test_id>/remedy-set/recompute", methods=["POST"])
    def author_remedy_set_recompute(test_id):
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            _st.clear_remedy_set(cx, test_id)
            rep = _report_for(cx, test_id)
            data = _st.resolve_remedy_set(cx, test_id, _chain_rows_for(rep), force_computed=True)
            _st.save_remedy_set(cx, test_id, data["remedies"])  # preserve the recompute
            data = _st.resolve_remedy_set(cx, test_id, _chain_rows_for(rep))
        return _suggest_payload(data)

    @app.route("/author/<test_id>/remedy-set/save-pattern", methods=["POST"])
    def author_remedy_set_save_pattern(test_id):
        from dashboard import biofield_stress as _st
        rems = (request.get_json(silent=True) or {}).get("remedies") or []
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            res = _st.save_pattern_set(cx, test_id, _chain_rows_for(rep), rems)
        return res

    @app.route("/author/<test_id>/remedy-set/apply-to-chain", methods=["POST"])
    def author_remedy_set_apply(test_id):
        rems = (request.get_json(silent=True) or {}).get("remedies") or []
        with sqlite3.connect(db_path) as cx:
            ask = _species_needed(cx, test_id)
            if ask:
                return ask
            refused = []
            added = _append_layers(cx, test_id, rems, refused)
        return {"ok": True, "added": added, "animal_refused": refused}

    @app.route("/author/<test_id>/stress/<int:sid>/balance", methods=["POST"])
    def author_stress_balance(test_id, sid):
        from dashboard import biofield_stress as _st
        value = bool((request.get_json(silent=True) or {}).get("value"))
        with sqlite3.connect(db_path) as cx:
            _st.set_manual_balanced(cx, test_id, sid, value)
        return {"ok": True}

    @app.route("/author/<test_id>/stress/<int:sid>/delete", methods=["POST"])
    def author_stress_delete(test_id, sid):
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            deleted = _st.delete_stress(cx, test_id, sid)
        if not deleted:
            return {"ok": False, "error": "Tag not found."}, 404
        return {"ok": True}

    def _gate_row_fields(cx, test_id, d):
        """A hand-typed row keeps every remedy now (Glen, 2026-11-21), so this returns
        an empty list. Kept as the hook for the hand-entry check."""
        rem = (d.get("remedy") or "").strip()
        if not rem:
            return []
        refused = _animal_refused(cx, test_id, [rem])
        if refused:
            for k in ("remedy", "dosage", "frequency", "timing"):
                if k in d:
                    d[k] = ""
        return refused

    @app.route("/author/<test_id>/row", methods=["POST"])
    def author_row_add(test_id):
        d = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            refused = _gate_row_fields(cx, test_id, d)
            gated = _ff_block(cx, test_id, refused) if refused else {}
            layer = _layer_int(d.get("layer"))
            confirmed, origin = 1, "live"
            anchor, anchor_balanced = None, False
            # {field: matched} for the fields a short recording filled (ruling 7).
            voice = d.get("voice") if isinstance(d.get("voice"), dict) else {}
            anchor_rid = d.get("anchor_rid")
            if anchor_rid not in (None, ""):
                try:
                    anchor_id = int(anchor_rid)
                except (TypeError, ValueError):
                    anchor_id = None
                anchor = (cx.execute(
                    "SELECT layer, confirmed, origin, remedy FROM biofield_auth_chain "
                    "WHERE id=? AND test_id=?", (anchor_id, int(str(test_id).lstrip("a")))
                ).fetchone() if anchor_id is not None else None)
                if anchor:
                    from dashboard.biofield_authoring import init_auth_tables
                    init_auth_tables(cx)      # layer_balanced on an older table
                    layer, confirmed, origin = anchor[0], anchor[1], anchor[2]
                    _ab, _au = cx.execute(
                        "SELECT COALESCE(layer_balanced,0), unmatched_fields "
                        "FROM biofield_auth_chain WHERE id=?", (anchor_id,)).fetchone()
                    anchor_balanced = bool(_ab)
                    # The new row copies the card's Head and Tail, so it copies their
                    # unmatched marks too. What was just spoken wins.
                    import json as _json
                    try:
                        _inh = [f for f in _json.loads(_au or "[]")
                                if f in ("head", "most_affected")]
                    except (TypeError, ValueError):
                        _inh = []
                    voice = {**{f: False for f in _inh}, **voice}
                    if not (anchor[3] or "").strip():
                        update_chain_row(
                            cx, anchor_id, head=d.get("head", ""),
                            most_affected=d.get("most_affected", ""),
                            remedy=d.get("remedy", ""), dosage=d.get("dosage", ""),
                            frequency=d.get("frequency", ""), timing=d.get("timing", ""),
                        )
                        apply_voice_fields(cx, test_id, anchor_id, voice)
                        if d.get("handsfree"):
                            mark_handsfree(cx, test_id, anchor_id)   # ruling 7
                        return {"ok": True, "rid": anchor_id, "filled_anchor": True,
                                **gated}
            rid = add_chain_row(cx, test_id, layer, d.get("head", ""),
                                d.get("most_affected", ""), d.get("remedy", ""),
                                d.get("dosage", ""), d.get("frequency", ""), d.get("timing", ""),
                                confirmed=confirmed, origin=origin)
            # A remedy added to a card ticked Balanced joins it ticked, so every row of
            # the card carries the card's mark, as head and tail do.
            if anchor and anchor_balanced:
                set_layer_balanced(cx, test_id, [rid], True)
            # A short recording: a matched field confirms only itself, an unmatched one
            # holds the row for review (ruling 7). Typed rows send no voice.
            apply_voice_fields(cx, test_id, rid, voice)
            # The hands-free recording: unconfirmed even when matched (ruling 7).
            if d.get("handsfree"):
                mark_handsfree(cx, test_id, rid)
        return {"ok": True, "rid": rid, **gated}

    @app.route("/author/<test_id>/row/<int:rid>", methods=["POST"])
    def author_row_save(test_id, rid):
        d = request.get_json(silent=True) or {}
        if d.get("reset_schedule_from_dosing"):
            # A manual drag stores schedule_slot(s), which intentionally override
            # calculated placement. Saving revised dosing means the dose/frequency/
            # timing is authoritative again, so discard that older override and let
            # authored_report rebuild the schedule from the new instructions.
            d["schedule_slot"] = ""
        if isinstance(d.get("schedule_slots"), list):
            import json as _json
            d["schedule_slot"] = _json.dumps(d["schedule_slots"])
        gated = {}
        if (d.get("remedy") or "").strip():
            with sqlite3.connect(db_path) as cx:
                refused = _animal_refused(cx, test_id, [d["remedy"]])
            if refused:
                # A hand edit is never refused now (Glen, 2026-11-21), so this
                # branch does not run. It would keep the rest of the edit.
                for k in ("remedy", "dosage", "frequency", "timing"):
                    d.pop(k, None)
                gated = _ff_block(cx, test_id, refused)
        fields = {}
        for k in ("layer", "head", "most_affected", "remedy", "dosage",
                  "frequency", "timing", "schedule_slot"):
            if k in d:
                fields[k] = _layer_int(d[k]) if k == "layer" else d[k]
        if "bottles" in d:
            # Blank stores NULL, which bills 1 (Glen 2026-09-25). Anything else must be
            # a whole number of bottles, 1 to 24; a typo is refused, not billed.
            raw = str(d["bottles"] if d["bottles"] is not None else "").strip()
            if raw == "":
                fields["bottles"] = None
            else:
                if not (raw.isascii() and raw.isdigit()) or not (1 <= int(raw) <= 24):
                    return {"ok": False,
                            "error": "Bottles must be a whole number from 1 to 24, or blank for 1."}, 400
                fields["bottles"] = int(raw)
        if "layer" in fields:
            new_layer = fields.pop("layer")
            from dashboard.biofield_authoring import reorder_chain
            with sqlite3.connect(db_path) as cx:
                if fields:
                    update_chain_row(cx, rid, **fields)
                reorder_chain(cx, test_id, rid, new_layer)
            return {"ok": True, **gated}
        with sqlite3.connect(db_path) as cx:
            update_chain_row(cx, rid, **fields)
            # A short voice recording into Head or Tail (ruling 7): per field.
            if isinstance(d.get("voice"), dict):
                apply_voice_fields(cx, test_id, rid, d["voice"])
            if d.get("handsfree"):
                mark_handsfree(cx, test_id, rid)          # ruling 7
        return {"ok": True, **gated}

    @app.route("/author/<test_id>/match", methods=["POST"])
    def author_match(test_id):
        """One short recording's phrase matched to one field (live session part 2a).
        {kind: head|tail|remedy, text} -> match_term's answer. Writes nothing: the
        page fills the field, then saves through the row routes."""
        from dashboard.biofield_layer_match import match_term
        d = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            try:
                m = match_term(cx, d.get("kind"), d.get("text"), test_id=test_id)
            except ValueError as e:
                return {"ok": False, "error": str(e)}, 400
        return {"ok": True, **m}

    @app.route("/author/<test_id>/handsfree-segment", methods=["POST"])
    def author_handsfree_segment(test_id):
        """One finalized utterance of the hands-free recording (live session part 2b).
        {text, pending, after_remedy, after_bsi} -> {events, pending, after_remedy,
        after_bsi (only while set)}, each Head,
        Tail or Remedy event carrying match_term's answer. Writes nothing: the page
        applies the events in order through the row routes with handsfree set."""
        from dashboard.biofield_layer_match import handsfree_events
        d = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            out = handsfree_events(cx, d.get("text"), d.get("pending"),
                                   d.get("after_remedy"), test_id=test_id,
                                   after_bsi=d.get("after_bsi"))
        return {"ok": True, **out}

    @app.route("/author/<test_id>/layer-balanced", methods=["POST"])
    def author_layer_balanced(test_id):
        """The Balanced box on one layer card: {rids, balanced}. Layer only (ruling 3):
        no stress's balanced state changes."""
        d = request.get_json(silent=True) or {}
        rids = d.get("rids") if isinstance(d.get("rids"), list) else []
        with sqlite3.connect(db_path) as cx:
            n = set_layer_balanced(cx, test_id, rids, bool(d.get("balanced")))
            # "balanced" said in the hands-free recording sends the layer to review
            # like any other hands-free write (ruling 7).
            if d.get("handsfree"):
                for r in rids:
                    try:
                        mark_handsfree(cx, test_id, int(r))
                    except (TypeError, ValueError):
                        continue
        return {"ok": True, "updated": n, "balanced": bool(d.get("balanced"))}

    @app.route("/author/<test_id>/row/<int:rid>/delete", methods=["POST"])
    def author_row_delete(test_id, rid):
        remove_layer = bool((request.get_json(silent=True) or {}).get("remove_layer"))
        body = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            if remove_layer:
                from dashboard import biofield_stress as _st
                _st.init_stress_tables(cx)
                tnum = int(str(test_id).lstrip("a"))
                layer_rids = []
                for value in body.get("layer_rids") or []:
                    try:
                        layer_rids.append(int(value))
                    except (TypeError, ValueError):
                        continue
                if rid not in layer_rids:
                    layer_rids.append(rid)
                placeholders = ",".join("?" for _ in layer_rids)
                valid = [r[0] for r in cx.execute(
                    f"SELECT id FROM biofield_auth_chain WHERE test_id=? AND id IN ({placeholders})",
                    [tnum, *layer_rids],
                ).fetchall()]
                if rid in valid:
                    marks = ",".join("?" for _ in valid)
                    removed_remedies = [r[0] for r in cx.execute(
                        f"SELECT DISTINCT LOWER(TRIM(remedy)) FROM biofield_auth_chain "
                        f"WHERE test_id=? AND id IN ({marks}) AND TRIM(COALESCE(remedy,''))<>''",
                        [tnum, *valid],
                    ).fetchall()]
                    # Balances move to any row left on the card; with none left they
                    # are dropped, so the stress shows as unbalanced, never as balanced
                    # by a row that is gone.
                    _st.move_links_off(cx, tnum, valid)
                    cx.execute(f"DELETE FROM biofield_auth_chain WHERE test_id=? AND id IN ({marks})",
                               [tnum, *valid])
                    # Coverage added by dragging a stress onto this layer must not
                    # survive after the layer's remedy is gone. Preserve it when the
                    # same remedy still exists on another layer in this analysis.
                    for remedy in removed_remedies:
                        remains = cx.execute(
                            "SELECT 1 FROM biofield_auth_chain WHERE test_id=? "
                            "AND LOWER(TRIM(remedy))=? LIMIT 1", (tnum, remedy),
                        ).fetchone()
                        if not remains:
                            cx.execute("DELETE FROM biofield_auth_remedy_coverage "
                                       "WHERE test_id=? AND remedy=?", (tnum, remedy))
                    cx.commit()
                found = rid in valid
            else:
                found = remove_remedy_preserving_layer(cx, test_id, rid)
        return ({"ok": True} if found else ({"ok": False, "error": "row not found"}, 404))

    @app.route("/author/<test_id>/reorder-layers", methods=["POST"])
    def author_reorder_layers(test_id):
        order = (request.get_json(silent=True) or {}).get("order") or []
        from dashboard.biofield_authoring import set_layer_order
        with sqlite3.connect(db_path) as cx:
            set_layer_order(cx, test_id, order)
        return {"ok": True}

    @app.route("/author/<test_id>/stress/<int:sid>/rename", methods=["POST"])
    def author_stress_rename(test_id, sid):
        """Correct the wording of a stress. Glen, 2026-09-16.

        A scan-derived stress is not renameable here: it comes from the E4L scan and
        editing it would put the intake at odds with the scan it was built from."""
        from dashboard import biofield_stress as _st
        label = str((request.get_json(silent=True) or {}).get("label") or "").strip()
        if not label:
            return {"ok": False, "error": "Enter a term."}, 400
        with sqlite3.connect(db_path) as cx:
            _st.init_stress_tables(cx)
            row = cx.execute("SELECT source FROM biofield_auth_stress WHERE id=? AND test_id=?",
                             (sid, _st._num(test_id))).fetchone()
            if not row:
                return {"ok": False, "error": "That stress is not on this intake."}, 404
            if (row[0] or "") == "scan":
                return {"ok": False,
                        "error": "A scan stress cannot be renamed — it comes from the scan."}, 400
            if not _st.rename_stress(cx, test_id, sid, label):
                return {"ok": False,
                        "error": f"Could not rename it. {label!r} may already be on this intake."}, 409
        return {"ok": True, "label": label}

    @app.route("/author/<test_id>/stress/<int:sid>/cover", methods=["POST"])
    def author_stress_cover(test_id, sid):
        rids = (request.get_json(silent=True) or {}).get("rids") or []
        from dashboard.biofield_stress import cover_stress
        with sqlite3.connect(db_path) as cx:
            code = cover_stress(cx, test_id, sid, rids)
        return {"ok": code is not None, "code": code}

    @app.route("/author/<test_id>/layer/<int:source>/consolidate-balances", methods=["POST"])
    def author_layer_consolidate_balances(test_id, source):
        from dashboard.biofield_stress import consolidate_layer_balances
        body = request.get_json(silent=True) or {}
        target = body.get("target_layer")
        # The card's own row ids (data-rids). A card groups rows by Head, so it can
        # span two stored layer numbers; the number alone left a row behind (a50,
        # 2026-10-20).
        # An empty list means "no ids sent". Anything else that is not a list of
        # integers is refused by the resolver, never read as a number.
        source_rids, target_rids = body.get("source_rids"), body.get("target_rids")
        source_rids = None if source_rids == [] else source_rids
        target_rids = None if target_rids == [] else target_rids
        try:
            with sqlite3.connect(db_path) as cx:
                moved = consolidate_layer_balances(cx, test_id, source, target,
                                                   source_rids=source_rids,
                                                   target_rids=target_rids)
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        return {"ok": True, "moved": moved, "source_layer": source,
                "target_layer": int(target)}

    @app.route("/author/<test_id>/stress/add", methods=["POST"])
    def author_stress_add(test_id):
        from dashboard import biofield_stress as _st
        from dashboard.biofield_authoring import resolve_stress_name
        d = request.get_json(silent=True) or {}
        raw = (d.get("label") or "").strip()
        if not raw:
            return {"ok": False, "error": "empty label"}, 400
        layer = d.get("layer")
        # A card sends its own row ids and its stored layer number. They must be
        # exactly the CURRENT card, as on consolidate, so a stale tab is refused
        # rather than adding a stress to part of a card, or to rows it never showed.
        card_rids = d.get("rids")
        card_rids = None if card_rids == [] else card_rids
        with sqlite3.connect(db_path) as cx:
            if card_rids is not None:
                try:
                    card_rids = _st.card_rids_for_rows(cx, test_id, layer, card_rids)
                except ValueError as e:
                    return {"ok": False, "error": str(e)}, 400
            label = resolve_stress_name(cx, raw)
            if not _st.vocab_has(cx, label):
                _st.add_custom_vocab(cx, label)
            _st.add_stress(cx, test_id, label, source="manual", balance="required")
            sid = _st.stress_id_for(cx, test_id, label)
            balanced_layer = None
            if sid is not None and (layer is not None or card_rids):
                rids = card_rids or _st.layer_chain_rids(cx, test_id, layer)
                if rids:
                    _st.cover_stress(cx, test_id, sid, rids)
                    # "also balances" said in the hands-free recording: the layer
                    # goes to review like any other hands-free write (ruling 7).
                    if d.get("handsfree"):
                        for r in rids:
                            mark_handsfree(cx, test_id, int(r))
                else:
                    _st.set_manual_balanced(cx, test_id, sid, True)
                try:
                    balanced_layer = int(layer)
                except (TypeError, ValueError):
                    balanced_layer = None
        return {"ok": sid is not None, "sid": sid, "label": label, "layer": balanced_layer}

    @app.route("/api/catalog")
    def api_catalog():
        with sqlite3.connect(db_path) as cx:
            return {"catalog": remedy_catalog(cx, request.args.get("q", ""),
                                              _safe_int(request.args.get("limit"), 20))}

    # --- Formulation-map curation (code -> ranked remedies, in e4l.db) -------------
    @app.route("/formulation-map")
    def formulation_map_page():
        from dashboard import formulation_map as _fm
        from dashboard.formulation_map_html import render_formulation_map_page
        from dashboard.biofield_report_html import _workflow_nav
        with sqlite3.connect(e4l_db) as cx:
            _fm.init_tables(cx)
            cx.row_factory = sqlite3.Row
            items = cx.execute("SELECT code, name FROM e4l_items WHERE code IS NOT NULL "
                               "ORDER BY category, sort_order").fetchall()
            codes = [(r["code"], r["name"], _fm.mappings_for(cx, r["code"])) for r in items]
        try:
            with sqlite3.connect(db_path) as cxp:
                # Whole catalog for the datalist — a low cap silently hides every
                # product past the alphabetical cutoff (see loadLists in biofield_report_html).
                names = remedy_catalog(cxp, "", 5000)
        except Exception:
            names = []
        def _nm(n):
            return (n.get("name") if isinstance(n, dict) else n) or ""
        opts = "".join(f"<option value=\"{_nm(n).replace(chr(34), '&quot;')}\">" for n in names)
        datalist = f"<datalist id=fmcatalog>{opts}</datalist>"
        return render_formulation_map_page(codes, nav=_workflow_nav("map"),
                                           catalog_datalist=datalist)

    @app.route("/api/formulation-map/propose")
    def formulation_map_propose_route():
        from dashboard import formulation_map as _fm, formulation_map_propose as _fp
        code = request.args.get("code", "")
        with sqlite3.connect(e4l_db) as cx:
            _fm.init_tables(cx)
            have = [m["name"] for m in _fm.mappings_for(cx, code)]
        return {"ok": True, "proposals": _fp.propose_for_code(code, exclude=have)}

    @app.route("/api/formulation-map/add", methods=["POST"])
    def formulation_map_add():
        from dashboard import formulation_map as _fm
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(e4l_db) as cx:
            _fm.init_tables(cx)
            return {"ok": True, "mappings": _fm.add_mapping(cx, b.get("code"), b.get("remedy"))}

    @app.route("/api/formulation-map/remove", methods=["POST"])
    def formulation_map_remove():
        from dashboard import formulation_map as _fm
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(e4l_db) as cx:
            _fm.init_tables(cx)
            return {"ok": True, "mappings": _fm.remove_mapping(cx, b.get("code"),
                                                               b.get("formulation_id"))}

    @app.route("/api/formulation-map/reorder", methods=["POST"])
    def formulation_map_reorder():
        from dashboard import formulation_map as _fm
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(e4l_db) as cx:
            _fm.init_tables(cx)
            return {"ok": True, "mappings": _fm.reorder(cx, b.get("code"), b.get("order") or [])}

    # --- Canonical pathway review (atom -> canonical, in the vault ingredients.db) --
    # Separate db from both chat_log.db and e4l.db: the ingredient corpus lives in
    # ~/AI-Training/ingredients.db, which this local tool reads directly.
    def _ingredients_db():
        from dashboard import pathway_review as _pr
        return ingredients_db or _pr._db_path()

    @app.route("/pathway-review")
    def pathway_review_page():
        from dashboard import pathway_review as _pr
        from dashboard.pathway_review_html import render_pathway_review_page
        from dashboard.biofield_report_html import _workflow_nav
        with sqlite3.connect(_ingredients_db()) as cx:
            _pr.init_tables(cx)
            rows = _pr.queue(cx, limit=40)
            return render_pathway_review_page(
                rows, _pr.canonicals(cx), _pr.stats(cx),
                directions=_pr.direction_queue(cx, limit=25),
                conflicts=_pr.direction_conflicts(cx, limit=30),
                nav=_workflow_nav("pathway"))

    @app.route("/api/pathway-review/queue")
    def pathway_review_queue():
        from dashboard import pathway_review as _pr
        from dashboard.pathway_review_html import render_atom_card
        offset = _safe_int(request.args.get("offset"), 0)
        with sqlite3.connect(_ingredients_db()) as cx:
            _pr.init_tables(cx)
            rows = _pr.queue(cx, limit=40, offset=offset)
            canon = _pr.canonicals(cx)
        return {"ok": True, "count": len(rows),
                "html": "".join(render_atom_card(r, canon) for r in rows)}

    @app.route("/api/pathway-review/decide", methods=["POST"])
    def pathway_review_decide():
        from dashboard import pathway_review as _pr
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(_ingredients_db()) as cx:
            _pr.init_tables(cx)
            got = _pr.decide(cx, b.get("atom_key"), b.get("decision"),
                             b.get("canonical_id"), b.get("rationale"))
        return ({"ok": True, "decided": got} if got
                else ({"ok": False, "error": "bad atom_key or decision"}, 400))

    @app.route("/api/pathway-review/undo", methods=["POST"])
    def pathway_review_undo():
        from dashboard import pathway_review as _pr
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(_ingredients_db()) as cx:
            _pr.init_tables(cx)
            return {"ok": True, "decided": _pr.undo(cx, b.get("atom_key"))}

    @app.route("/api/pathway-review/canonical", methods=["POST"])
    def pathway_review_new_canonical():
        from dashboard import pathway_review as _pr
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(_ingredients_db()) as cx:
            _pr.init_tables(cx)
            got = _pr.create_canonical(cx, b.get("label"), b.get("family"), b.get("notes"))
        return ({"ok": True, "canonical": got} if got
                else ({"ok": False, "error": "label required"}, 400))

    @app.route("/api/pathway-review/direction", methods=["POST"])
    def pathway_review_direction():
        from dashboard import pathway_review as _pr
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(_ingredients_db()) as cx:
            _pr.init_tables(cx)
            got = _pr.set_direction(cx, b.get("effect_key"), b.get("direction"))
        return ({"ok": True, "set": got} if got
                else ({"ok": False, "error": "bad direction"}, 400))

    # --- Condition -> canonical pathway review (same vault ingredients.db) --------
    # Mirror of the pathway-review block above, one axis over: there the reviewer maps
    # an ingredient atom to a pathway, here he adjudicates whether a CONDITION
    # implicates one and in which direction.
    @app.route("/condition-pathway-review")
    def condition_pathway_review_page():
        from dashboard import condition_pathway_review as _cr
        from dashboard.condition_pathway_review_html import render_condition_review_page
        from dashboard.biofield_report_html import _workflow_nav
        with sqlite3.connect(_ingredients_db()) as cx:
            _cr.init_tables(cx)
            return render_condition_review_page(
                _cr.queue(cx, limit=40), _cr.stats(cx),
                nav=_workflow_nav("condition"))

    @app.route("/api/condition-review/queue")
    def condition_review_queue():
        from dashboard import condition_pathway_review as _cr
        from dashboard.condition_pathway_review_html import render_edge_card
        # queue() takes NO offset -- the set it reads from shrinks with every
        # decision, so re-reading from the start IS the paging (see queue()'s
        # docstring). Do not add an offset param here even if a caller passes one.
        with sqlite3.connect(_ingredients_db()) as cx:
            _cr.init_tables(cx)
            rows = _cr.queue(cx, limit=40)
        return {"ok": True, "count": len(rows),
                "html": "".join(render_edge_card(r) for r in rows)}

    @app.route("/api/condition-review/decide", methods=["POST"])
    def condition_review_decide():
        from dashboard import condition_pathway_review as _cr
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(_ingredients_db()) as cx:
            _cr.init_tables(cx)
            got = _cr.decide(cx, b.get("edge_id"), b.get("decision"),
                             b.get("desired_direction"), b.get("tier"),
                             b.get("rationale"), b.get("reject_reason"))
        if got["ok"]:
            return {"ok": True, "edge_id": got["edge_id"]}
        if got["error"] == "conflict":
            # 409 Conflict, not 400: the request was well-formed but the edge is no
            # longer in the state the client assumed -- another tab already ruled
            # on it. The UI has to tell Glen "reload", not "bad input", and the two
            # cases need different status codes to do that without string-matching
            # the error body.
            return ({"ok": False, "error": "conflict",
                     "decision": got.get("decision")}, 409)
        # Every other error() value (invalid-decision, invalid-direction,
        # invalid-tier, invalid-reject-reason, unknown-edge) is a malformed or
        # stale request the client could have avoided -- ordinary 400.
        return ({"ok": False, "error": got["error"]}, 400)

    @app.route("/api/condition-review/needs-canonical", methods=["POST"])
    def condition_review_needs_canonical():
        """Records that a condition needs an absent pathway. Never creates one: the
        vocabulary is closed to this work."""
        from dashboard import condition_pathway_review as _cr
        b = request.get_json(silent=True) or {}
        with sqlite3.connect(_ingredients_db()) as cx:
            _cr.init_tables(cx)
            row = cx.execute("SELECT condition_key FROM condition_pathway WHERE id=?",
                             (b.get("edge_id"),)).fetchone()
            key = row[0] if row else b.get("condition_key")
            got = _cr.needs_canonical(cx, key, b.get("label"), b.get("rationale"))
        return ({"ok": True, "recorded": got} if got
                else ({"ok": False, "error": "condition_key and label required"}, 400))

    @app.route("/api/dosing")
    def api_dosing():
        with sqlite3.connect(db_path) as cx:
            return remedy_dosing(cx, request.args.get("name", ""))

    def _sectioned_vocab(cx, tid, limit):
        """The Location drop-down's sections (Glen, 15 Nov 2026). MIND is every Clinical
        Summary row's stress pattern, in the page's order. BODY is every bar purple on
        the intake's own scan, with `psyche` the ones on its psyche pages (the causal
        chain's stresses join BODY in sectioned_vocab). A section that cannot be read comes back empty, with the
        reason under "errors", so the drop-down never passes a failure off as "none"."""
        from dashboard.biofield_layer_match import sectioned_vocab
        errors, mind, body, psyche, scan_names = {}, [], [], [], {}
        rep = None
        try:
            rep = _report_for(cx, tid)
        except Exception as e:
            errors["mind"] = errors["body"] = f"the test could not be read: {e!r}"[:200]
        if rep is not None and not (using_default_fetch_profile and os.environ.get("CI")):
            try:
                mind = [(i.get("stress_pattern") or "").strip()
                        for i in _clinical_items(cx, tid, rep)]
            except Exception as e:
                errors["mind"] = f"the Clinical Summary could not be read: {e!r}"[:200]
        if rep is not None:
            try:
                from dashboard import e4l_scan_marks as _sm
                ctx = _scan_for(rep) or {}
                if ctx.get("found"):
                    marks = _sm.infoceutical_marks(cx, e4l_db, ctx.get("scan_id")) or {}
                    purple = marks.get("purple")
                    if purple is None:
                        errors["body"] = (marks.get("purple_error")
                                          or "the scan's colours could not be read")
                    else:
                        # This test's own scan stresses name a code e4l_items lacks.
                        try:
                            from dashboard.biofield_stress import _num
                            scan_names = {str(c).upper(): l for c, l in cx.execute(
                                "SELECT code,label FROM biofield_auth_stress "
                                "WHERE test_id=? AND source='scan'", (_num(tid),)) if c and l}
                        except sqlite3.Error:
                            scan_names = {}
                        names = dict(scan_names)
                        names.update(_sm.e4l_code_names(e4l_db, purple))
                        body = _sm.purple_finding_names(purple, names)
                        # A section that cannot be read is Body stresses, not an error.
                        where = _sm.bar_sections(cx, ctx.get("scan_id"))
                        psyche = _sm.purple_finding_names(
                            [p for p in purple if _sm.is_psyche(where.get(p))], names)
            except Exception as e:
                errors["body"] = f"the scan could not be read: {e!r}"[:200]
        # Names for every infoceutical code in any list, so "ED1" shows as "ED1: Source".
        from dashboard.biofield_layer_match import (
            chain_stress_labels, client_first_vocab, infoceutical_codes, layer_heads,
            on_layer_labels, spirit_stress_labels)
        from dashboard.e4l_scan_marks import e4l_code_names
        codes = infoceutical_codes(list(mind) + list(body) + spirit_stress_labels(cx, tid)
                                   + chain_stress_labels(cx, tid) + layer_heads(cx, tid)
                                   + on_layer_labels(cx, tid)
                                   + client_first_vocab(cx, tid, "", limit)[0])
        code_names = dict(scan_names)
        code_names.update(e4l_code_names(e4l_db, codes))
        out = sectioned_vocab(cx, tid, mind=mind, body=body, limit=limit,
                              code_names=code_names, psyche=psyche)
        out["errors"] = errors
        return out

    @app.route("/api/vocab")
    def api_vocab():
        tid = request.args.get("test_id", "")
        with sqlite3.connect(db_path) as cx:
            if tid and request.args.get("sections"):
                return _sectioned_vocab(cx, tid, _safe_int(request.args.get("limit"), 5000))
            if tid:
                # Ruling 6, "client first": this test's detected stresses, then the
                # full vocabulary. Without test_id the answer is exactly as before.
                from dashboard.biofield_layer_match import client_first_vocab
                vocab, client = client_first_vocab(
                    cx, tid, request.args.get("q", ""),
                    _safe_int(request.args.get("limit"), 20))
                return {"vocab": vocab, "client": client}
            return {"vocab": stress_vocab(cx, request.args.get("q", ""),
                                          _safe_int(request.args.get("limit"), 20))}

    @app.route("/api/suggest")
    def api_suggest():
        with sqlite3.connect(db_path) as cx:
            return {"suggestions": stress_suggestions(cx, request.args.get("stress", ""))}

    @app.route("/api/deepgram-token")
    def api_deepgram_token():
        try:
            key = deepgram_token()
        except Exception as e:  # no key / network / Deepgram error
            return {"error": str(e)[:200]}
        # The long-lived key is a fallback for Glen's own browser on this Mac. A
        # browser on the private link gets only a short-lived key.
        if (request.environ.get(_TAILNET_ENVIRON)
                and key == (os.environ.get("DEEPGRAM_API_KEY") or None)):
            return {"error": "no short-lived Deepgram key available"}
        # Bias the ASR toward Glen's coined remedy / formulation / clinical terms.
        # Best-effort: a catalog-lookup failure must never block recording.
        keyterms = ""
        try:
            from dashboard.biofield_catalog_terms import build_keyterms, keyterm_query
            with sqlite3.connect(db_path) as cx:
                keyterms = keyterm_query(build_keyterms(cx))
        except Exception:
            keyterms = ""
        return {"key": key, "keyterms": keyterms}

    @app.route("/author/<test_id>/session", methods=["POST"])
    def author_session(test_id):
        txt = ((request.get_json(silent=True) or {}).get("transcript") or "").strip()
        if not txt:
            return {"ok": True, "skipped": "empty"}
        with sqlite3.connect(db_path) as cx:
            ts = save_notes(cx, test_id, txt)  # box holds the full transcript -> replace
        return {"ok": True, "saved_label": fmt_saved_hst(ts)}

    @app.route("/author/<test_id>/mine-profile", methods=["POST"])
    def author_mine_profile(test_id):
        with sqlite3.connect(db_path) as cx:
            return _mine_profile(cx, test_id)

    @app.route("/author/<test_id>/mine-comms", methods=["POST"])
    def author_mine_comms(test_id):
        with sqlite3.connect(db_path) as cx:
            return _mine_comms(cx, test_id)

    @app.route("/author/<test_id>/mine-paste", methods=["POST"])
    def author_mine_paste(test_id):
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return {"added": 0, "error": "Send the notes as {\"text\": ...}."}, 400
        text = body.get("text")
        text = text if isinstance(text, str) else ""
        if not text.strip():
            return {"added": 0, "error": "Paste some notes first."}, 400
        if len(text) > PASTE_MAX_CHARS:
            return {"added": 0,
                    "error": f"That is {len(text):,} characters. The limit is "
                             f"{PASTE_MAX_CHARS:,}. Paste it in parts."}, 400
        with sqlite3.connect(db_path) as cx:
            return _mine_paste(cx, test_id, text)

    @app.route("/author/<test_id>/clinical-proposals")
    def author_clinical_proposals(test_id):
        """Suggest, but never auto-assert, clinical items found in communications."""
        from dashboard.biofield_comms import comms_to_text
        from dashboard.biofield_interpret import interpret_stresses
        from dashboard.biofield_clinical_checklist import profile_labels
        from dashboard.biofield_clinical_proposals import decisions, proposals
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            email = ((rep.get("client") or {}).get("email") or "").strip()
            prior = decisions(cx, test_id)
        if not email:
            return {"ok": True, "items": []}
        if using_default_fetch_recent_comms and os.environ.get("CI"):
            return {"ok": True, "items": []}
        context = fetch_recent_comms(email) or {}
        labels = []
        for feedback in context.get("recent_feedback") or []:
            labels.extend(feedback.get("conditions") or [])
        text = comms_to_text(context)
        if text.strip():
            try:
                labels.extend(interpret_stresses(text, interpret_complete))
            except Exception:
                pass
        profile = fetch_profile(email) or {}
        return {"ok": True, "items": proposals(
            context, labels, profile_labels(profile), prior)}

    @app.route("/author/<test_id>/clinical-proposals", methods=["POST"])
    def author_decide_clinical_proposal(test_id):
        from dashboard.biofield_clinical_proposals import decide
        body = request.get_json(silent=True) or {}
        status = body.get("status")
        if status not in ("accepted", "dismissed"):
            return {"ok": False, "error": "Invalid decision"}, 400
        with sqlite3.connect(db_path) as cx:
            ok = decide(cx, test_id, body.get("label"), status, body.get("evidence"))
        return {"ok": ok}

    def _test_email(cx, test_id):
        if not re.fullmatch(r"a[1-9][0-9]*", str(test_id)):
            return ""
        row = cx.execute("SELECT email FROM biofield_auth_tests WHERE id=?",
                         (int(str(test_id)[1:]),)).fetchone()
        from dashboard.biofield_gmail import clean_email
        return clean_email(row[0] if row else "")

    @app.route("/author/<test_id>/records")
    def author_records(test_id):
        """Findings from the client's records: pending for review, and approved."""
        from dashboard import biofield_records as _br
        from dashboard.biofield_gmail import people_on_address
        with sqlite3.connect(db_path) as cx:
            email = _test_email(cx, test_id)
            if not email:
                return {"ok": False, "error": "No client selected yet"}
            held = people_on_address(e4l_db, email)
            if held is None or held > 1:
                # Findings stored before the address was shared are not shown on it.
                return {"ok": True, "held": True, "pending": [], "approved": [],
                        "failed": [], "notes": [], "unread": 0,
                        "reader": bool(records_reader)}
            out = _br.findings(cx, email)
            out.update(ok=True, unread=len(_br.unread(cx, email)), held=False,
                       reader=bool(records_reader))
            return out

    @app.route("/author/<test_id>/records/read", methods=["POST"])
    def author_records_read(test_id):
        """Read the unread records into pending findings. Nothing is approved here."""
        from dashboard.biofield_gmail import people_on_address
        if not records_reader:
            return {"ok": False, "error": "Records cannot be read here (no Gmail token)."}
        with sqlite3.connect(db_path) as cx:
            email = _test_email(cx, test_id)
            if not email:
                return {"ok": False, "error": "No client selected yet"}
            held = people_on_address(e4l_db, email)
            if held is None or held > 1:
                return {"ok": False, "error": "Records were not read: this address is "
                                              "shared, or E4L could not be checked."}
            try:
                return {"ok": True, **records_reader(cx, email)}
            except Exception as e:
                return {"ok": False, "error": f"Records could not be read ({type(e).__name__})."}

    @app.route("/author/<test_id>/records/retry", methods=["POST"])
    def author_records_retry(test_id):
        from dashboard import biofield_records as _br
        with sqlite3.connect(db_path) as cx:
            email = _test_email(cx, test_id)
            if not email:
                return {"ok": False, "error": "No client selected yet"}, 400
            return {"ok": True, "reset": _br.retry_failed(cx, email)}

    @app.route("/author/<test_id>/records/<int:finding_id>", methods=["POST"])
    def author_records_decide(test_id, finding_id):
        """Glen approves (optionally rewording) or rejects one finding."""
        from dashboard import biofield_records as _br
        from dashboard.biofield_gmail import people_on_address
        body = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            email = _test_email(cx, test_id)
            if not email:
                return {"ok": False, "error": "No client selected yet"}, 400
            held = people_on_address(e4l_db, email)
            if held is None or held > 1:
                return {"ok": False, "error": "This address is shared."}, 400
            ok = _br.decide(cx, email, finding_id, body.get("decision"), body.get("text"))
        return ({"ok": True}, 200) if ok else ({"ok": False, "error": "Not changed"}, 400)

    def _group_factors(cx, test_id):
        """(factors, records_ok) for this intake, or (None, False) when it does not
        exist. Pending record findings join only for an address that is not shared,
        and records_ok says whether stored record factors may be shown."""
        from dashboard import biofield_clinical_groups as _cg
        from dashboard import biofield_records as _br
        from dashboard.biofield_gmail import people_on_address
        from dashboard.biofield_authoring import init_auth_tables
        if not re.fullmatch(r"a[1-9][0-9]*", str(test_id)):
            return None, False
        init_auth_tables(cx)
        if not cx.execute("SELECT 1 FROM biofield_auth_tests WHERE id=?",
                          (int(str(test_id)[1:]),)).fetchone():
            return None, False
        records = None
        email = _test_email(cx, test_id)
        if email:
            try:
                held = people_on_address(e4l_db, email)
                if held is not None and held <= 1:
                    records = _br.findings(cx, email)["pending"]
            except Exception:
                records = None
        return _cg.factors_for(cx, test_id, records), records is not None

    @app.route("/author/<test_id>/clinical-groups")
    def author_clinical_groups(test_id):
        """Open proposals and the factors not yet in any group."""
        from dashboard import biofield_clinical_groups as _cg
        with sqlite3.connect(db_path) as cx:
            factors, records_ok = _group_factors(cx, test_id)
            if factors is None:
                return {"ok": False, "error": "That intake does not exist."}, 404
            return {"ok": True,
                    "proposed": [g for g in _cg.groups(cx, test_id, records_ok)
                                 if g["status"] == "proposed" and g["factors"]],
                    "ungrouped": _cg.ungrouped(cx, test_id, factors)
                    + _cg.on_hidden_items(cx, test_id, records_ok)}

    @app.route("/author/<test_id>/clinical-groups/propose", methods=["POST"])
    def author_propose_clinical_groups(test_id):
        """Ask the model to group the ungrouped factors. Nothing is approved here."""
        from dashboard import biofield_clinical_groups as _cg
        with sqlite3.connect(db_path) as cx:
            factors, _ = _group_factors(cx, test_id)
            if factors is None:
                return {"ok": False, "error": "That intake does not exist."}, 404
            try:
                out = _cg.propose(cx, test_id, factors, interpret_complete)
            except Exception as e:
                cx.rollback()
                return {"ok": False,
                        "error": f"Groupings could not be proposed ({type(e).__name__})."}
        return {"ok": True, **out}

    @app.route("/author/<test_id>/clinical-groups/approve", methods=["POST"])
    def author_approve_clinical_group(test_id):
        """Approve a proposal as edited, or add factors to a named item."""
        from dashboard import biofield_clinical_groups as _cg
        body = request.get_json(silent=True) or {}
        wanted = body.get("factors") if isinstance(body.get("factors"), list) else []
        gid = body.get("group_id")
        if gid is not None and (isinstance(gid, bool) or not isinstance(gid, int)
                                or not 0 < gid < 2 ** 63):
            return {"ok": False, "error": "Unknown group"}, 400
        with sqlite3.connect(db_path) as cx:
            factors, _ = _group_factors(cx, test_id)
            if factors is None:
                return {"ok": False, "error": "That intake does not exist."}, 404
            email = _test_email(cx, test_id)
            done = _cg.approve(cx, test_id, factors, body.get("name"),
                               [str(w) for w in wanted], group_id=gid,
                               typed_ok=body.get("typed") is True,
                               blocked=_cg.record_keys(cx, email) if email else ())
        if done is None:
            return {"ok": False, "error": "Give the item a name and at least one factor "
                                          "from this intake."}, 400
        return {"ok": True, "group_id": done}

    @app.route("/author/<test_id>/clinical-groups/<int:group_id>/dismiss", methods=["POST"])
    def author_dismiss_clinical_group(test_id, group_id):
        from dashboard import biofield_clinical_groups as _cg
        with sqlite3.connect(db_path) as cx:
            ok = _cg.dismiss(cx, test_id, group_id)
        return ({"ok": True}, 200) if ok else ({"ok": False, "error": "Not changed"}, 400)

    @app.route("/author/<test_id>/clinical-groups/place-row", methods=["POST"])
    def author_place_clinical_row(test_id):
        """Move a row under other rows as a detail, for this client only (Glen,
        2026-10-19). Writes no alias, so every other client keeps the row."""
        from dashboard import biofield_clinical_groups as _cg
        body = request.get_json(silent=True) or {}
        topics = body.get("topics")
        if not isinstance(topics, list) or not all(isinstance(t, str) for t in topics):
            return {"ok": False, "error": "topics must be a list of row names"}, 400
        try:
            with sqlite3.connect(db_path) as cx:
                names = _cg.place_row(cx, test_id, str(body.get("row") or ""), topics)
        except _cg.Refused as exc:
            return {"ok": False, "error": str(exc)}, 409
        return {"ok": True, "topics": names}

    @app.route("/author/<test_id>/clinical-groups/remove-factor", methods=["POST"])
    def author_remove_group_factor(test_id):
        from dashboard import biofield_clinical_groups as _cg
        body = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            ok = _cg.remove_factor(cx, test_id, body.get("name"), body.get("factor"))
        return ({"ok": True}, 200) if ok else ({"ok": False, "error": "Not changed"}, 400)

    @app.route("/author/<test_id>/clinical-items", methods=["POST"])
    def author_edit_clinical_items(test_id):
        """Local checklist override: add an item or hide it for this Biofield test."""
        from dashboard.biofield_clinical_proposals import decide
        body = request.get_json(silent=True) or {}
        action = body.get("action")
        label = str(body.get("label") or "").strip()
        if action not in ("add", "remove") or not label:
            return {"ok": False, "error": "Item name is required"}, 400
        with sqlite3.connect(db_path) as cx:
            ok = decide(cx, test_id, label,
                        "accepted" if action == "add" else "dismissed",
                        "Manually added to clinical checklist" if action == "add"
                        else "Hidden from this Biofield test")
        return {"ok": ok}

    @app.route("/author/<test_id>/clinical-items/to-stresses", methods=["POST"])
    def author_clinical_to_stresses(test_id):
        """Add each CHECKED clinical item's stress pattern to the stresses list, so
        the clinical and energetic findings are balanced as one set. Glen, 2026-09-16.

        The checklist is rebuilt here rather than taken from the browser: the ticks
        and the patterns both live in the per-test override store, and trusting the
        page would let a stale tab add a tick that is no longer saved.
        """
        from dashboard.biofield_clinical_checklist import (
            build as build_clinical_checklist, clinical_patterns_as_stresses,
            stress_pattern,
        )
        from dashboard.biofield_clinical_proposals import (
            apply_order, apply_selection, dismissed_labels, item_key,
        )
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            c_email = ((rep.get("client") or {}).get("email") or "").strip()
            profile = fetch_profile(c_email) if c_email else {}
            profile = _with_hand_added(cx, test_id, profile)
            items = build_clinical_checklist(
                profile, rep.get("layers") or [], None,
                stress_lookup=lambda label: stress_pattern(cx, label), cx=cx)
            hidden = {item_key(l) for l in dismissed_labels(cx, test_id)}
            items = [i for i in items if item_key(i.get("label")) not in hidden]
            items = apply_selection(cx, test_id, apply_order(cx, test_id, items))
            added = clinical_patterns_as_stresses(cx, test_id, items)
            checked = sum(1 for i in items if i.get("checked"))
            no_pattern = [i.get("label") for i in items
                          if i.get("checked") and not (i.get("stress_pattern") or "").strip()]
        return {"ok": True, "added": added, "checked": checked,
                "no_pattern": no_pattern}

    def _clinical_items(cx, test_id, rep):
        """The Clinical Summary checklist as the page builds it: hand-added rows in,
        dismissed rows out, saved order and ticks applied. Rebuilt on the server
        rather than taken from the browser, so a stale tab cannot add a tick that is
        no longer saved."""
        from dashboard.biofield_clinical_checklist import (
            build as build_clinical_checklist, stress_pattern)
        from dashboard.biofield_clinical_proposals import (
            apply_order, apply_selection, dismissed_labels, item_key)
        c_email = ((rep.get("client") or {}).get("email") or "").strip()
        profile = fetch_profile(c_email) if c_email else {}
        profile = _with_hand_added(cx, test_id, profile)
        items = build_clinical_checklist(
            profile, rep.get("layers") or [], None,
            stress_lookup=lambda label: stress_pattern(cx, label), cx=cx)
        hidden = {item_key(l) for l in dismissed_labels(cx, test_id)}
        items = [i for i in items if item_key(i.get("label")) not in hidden]
        return apply_selection(cx, test_id, apply_order(cx, test_id, items))

    @app.route("/author/<test_id>/clinical-items/layers/update", methods=["POST"])
    def author_clinical_layers_update(test_id):
        """Update Clinical layers. Glen, 2026-10-18: "I don't see how to update the
        current layers from the clinical section." See biofield_clinical_layer_sync.

        Previews by default. Writes only on {"apply": true, "digest", "chosen"}, and
        only when the plan still has the digest the preview showed (409 otherwise)."""
        from dashboard import biofield_clinical_layer_sync as sync
        from dashboard.biofield_authoring import _now
        body = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            items = _clinical_items(cx, test_id, rep)
            if body.get("apply") is not True:
                return {"ok": True, "proposed": True,
                        **sync.plan(cx, test_id, items, resolve_remedy_name)}
            chosen = [str(c) for c in body.get("chosen") or []]
            try:
                refused = []

                def _refuse(name, _cx=cx):
                    bad = _animal_refused(_cx, test_id, [name])
                    refused.extend(x for x in bad if x not in refused)
                    return bool(bad)
                done = sync.apply(cx, test_id, items, str(body.get("digest") or ""), chosen,
                                  resolve_remedy_name, remedy_dosing, _now(),
                                  refuse=_refuse)
            except sync.Stale as exc:
                return {"ok": False, "stale": True, "error": str(exc)}, 409
        if refused:
            done = {**done, **_ff_block(cx, test_id, refused)}
        return {"ok": True, "applied": True, **done}

    @app.route("/author/<test_id>/fold-duplicate", methods=["POST"])
    def author_fold_duplicate(test_id):
        """Glen approves a fold the page proposed, for a repeat on a confirmed layer.
        Glen, 2026-09-24. See dashboard/biofield_chain_fold.py."""
        from dashboard.biofield_chain_fold import fold_layer
        body = request.get_json(silent=True) or {}
        try:
            layer = int(body.get("layer"))
            rids = [int(r) for r in body.get("rids") or []]
        except (TypeError, ValueError):
            return {"ok": False, "error": "A layer and its rows are required"}, 400
        with sqlite3.connect(db_path) as cx:
            done = fold_layer(cx, test_id, layer, rids)
        if not done:
            return {"ok": False, "error": "The chain changed since the page loaded. "
                                          "Reload and try again."}, 409
        return {"ok": True, "folded": done["layer"], "into": done["into"]}

    @app.route("/author/<test_id>/clinical-items/combine", methods=["POST"])
    def author_clinical_items_combine(test_id):
        """Declare two conditions to be one. Glen, 2026-09-16.

        Stored as an alias, so nothing recorded against either name is rewritten and
        the fold can be undone by deleting one row."""
        from dashboard.biofield_clinical_checklist import (
            alias_condition, set_display_label)
        body = request.get_json(silent=True) or {}
        absorbed = str(body.get("absorbed") or "").strip()
        survivor = str(body.get("survivor") or "").strip()
        # Glen, 2026-09-16, confirmed the name applies across clients. Optional: an empty
        # one leaves the survivor's own name, which is what happened before this existed.
        display = str(body.get("display") or "").strip()
        if not absorbed or not survivor:
            return {"ok": False, "error": "Pick the row to fold into this one."}, 400
        with sqlite3.connect(db_path) as cx:
            if not alias_condition(cx, absorbed, survivor):
                return {"ok": False,
                        "error": "A condition cannot be combined with itself."}, 400
            # Named AFTER the fold succeeds. Naming a combination that was refused would
            # rename a condition nobody combined.
            if display:
                set_display_label(cx, survivor, display)
        return {"ok": True, "absorbed": absorbed, "survivor": survivor,
                "display": display or survivor}

    def _e4l_name(code):
        """The E4L item's own tissue name for a code. A scan stress is labelled by its
        full name, and the tissue map keys on the short one."""
        if not code:
            return ""
        try:
            import os as _os, sqlite3 as _s3
            e = _s3.connect("file:" + _os.path.expanduser("~/AI-Training/e4l.db")
                            + "?mode=ro", uri=True)
            row = e.execute("SELECT name FROM e4l_items WHERE code=?", (code,)).fetchone()
            e.close()
            return (row[0] or "") if row else ""
        except Exception:
            return ""

    def _organ_map():
        try:
            import importlib.util as _il, os as _os
            sp = _il.spec_from_file_location(
                "clinical_tagger",
                _os.path.expanduser("~/AI-Training/02 Skills/clinical_tagger.py"))
            m = _il.module_from_spec(sp); sp.loader.exec_module(m)
            return m.ORGAN_SYSTEM_MAP
        except Exception:
            return {}

    def _system_for(name):
        om = _organ_map()
        n = (name or "").strip().lower()
        if om.get(n):
            return om[n]
        for part in n.split(" - "):
            if om.get(part.strip()):
                return om[part.strip()]
        return None

    @app.route("/author/<test_id>/balance-all", methods=["POST"])
    def author_balance_all(test_id):
        """Propose layers balancing the scan findings AND the clinical stresses
        together, grouped by what each tissue does. Glen, 2026-09-16.

        PROPOSES by default; writes only on {"apply": true}. The causal chain is the
        intake's core clinical artifact, so a grouping stays a suggestion until he has
        read it.
        """
        from dashboard import biofield_stress as _st
        from dashboard.layer_grouping import group_findings
        # phases_for lives in finding_phase, not terrain_phase: the finding map moved
        # there on 2026-09-17 when terrain_phase was restored. This line named the old
        # module and raised ImportError on every call, so Balance All never once ran.
        from dashboard.finding_phase import phases_for
        from dashboard.tissue_function import functions_for

        body = request.get_json(silent=True) or {}
        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            chain = _chain_rows_for(rep)
            data = _st.list_stresses(cx, test_id, chain)
            existing = _layer_count(rep)
            findings, seen = [], set()
            for bucket in ("active", "unassigned"):
                for st in data.get(bucket) or []:
                    if st.get("balance") != "required":
                        continue
                    label = (st.get("label") or "").strip()
                    code = (st.get("code") or "").strip()
                    key = code or label
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    tissue = _e4l_name(code) or label
                    findings.append({
                        "code": key, "name": label or tissue,
                        "source": st.get("source"),
                        "system": _system_for(tissue),
                        "functions": functions_for(tissue),
                        "phases": phases_for(code),
                    })
            layers = group_findings(findings)

        if not body.get("apply"):
            return {"ok": True, "proposed": True, "existing_layers": existing,
                    "stresses": len(findings),
                    "layers": [{"why": L["why"],
                                "members": [{"code": m["code"], "name": m["name"],
                                             "source": m.get("source")}
                                            for m in L["members"]]}
                               for L in layers]}
        if existing and not body.get("force"):
            return {"ok": False, "needs_confirm": True, "existing": existing,
                    "error": f"This intake already has {existing} layer(s)."}
        from dashboard.biofield_authoring import add_chain_row, init_auth_tables
        from dashboard import biofield_clinical_head_term as _ht
        made = 0
        with sqlite3.connect(db_path) as cx:
            conds = _ht.conditions(cx, test_id)
            # One batch, committed once at the end; both init calls commit, so first.
            init_auth_tables(cx)
            _st.init_stress_tables(cx)
            try:
                n = _last_layer_no(rep)
                for L in layers:
                    n += 1
                    names = [m["name"] for m in L["members"]]
                    head = names[0]
                    tail = ", ".join(names[1:]) or head
                    # A member that is one of this client's conditions with a stored
                    # pattern shows as that pattern, in Head AND Tail; its full wording
                    # goes to the Balances.
                    wording = [x for x in names if _ht._key(x) in conds]
                    if wording:
                        terms = []
                        for x in names:
                            x = (conds.get(_ht._key(x)) or (None, x))[1]
                            if x not in terms:
                                terms.append(x)
                        head = terms[0]
                        tail = ", ".join(terms)
                    rid = add_chain_row(cx, test_id, n, head, tail, "",
                                        confirmed=0, origin="balance-all", commit=False)
                    _ht.link_wording(cx, test_id, wording, [rid])
                    made += 1
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
        return {"ok": True, "applied": True, "layers_added": made}

    @app.route("/author/<test_id>/clinical-catalog")
    def author_clinical_catalog(test_id):
        from dashboard.biofield_clinical_checklist import catalog_items
        with sqlite3.connect(db_path) as cx:
            items = catalog_items(cx, request.args.get("q", ""), 200)
        return {"ok": True, "items": items}

    @app.route("/author/<test_id>/clinical-items/remedies", methods=["POST"])
    def author_clinical_item_remedies(test_id):
        from dashboard.biofield_clinical_checklist import forget_remedy, remember_remedies
        body = request.get_json(silent=True) or {}
        label = str(body.get("label") or "").strip()
        remedy = str(body.get("remedy") or "").strip()
        action = body.get("action")
        if not label or not remedy or action not in ("add", "delete"):
            return {"ok": False, "error": "Item, remedy, and valid action are required"}, 400
        with sqlite3.connect(db_path) as cx:
            changed = (remember_remedies(cx, label, [remedy]) if action == "add"
                       else forget_remedy(cx, label, remedy))
        return {"ok": True, "changed": bool(changed)}

    @app.route("/author/<test_id>/clinical-items/attach", methods=["POST"])
    def author_attach_clinical_remedy(test_id):
        """Tick a remedy under a condition for this client, adding the condition
        to their list first when it is not already there. One call: the browser
        doing this in three would drop a tick when two land close together."""
        from dashboard.biofield_clinical_checklist import attach_remedy
        body = request.get_json(silent=True) or {}
        try:
            with sqlite3.connect(db_path) as cx:
                out = attach_remedy(cx, test_id, body.get("label"), body.get("remedy"))
        except ValueError as e:
            return {"ok": False, "error": str(e)}, 400
        return {"ok": True, **out}

    @app.route("/author/<test_id>/clinical-items/active")
    def author_active_clinical_items(test_id):
        """The conditions already on this client's list, for the remedy picker."""
        from dashboard.biofield_clinical_proposals import ensure_schema
        with sqlite3.connect(db_path) as cx:
            ensure_schema(cx)
            rows = cx.execute(
                "SELECT label FROM biofield_clinical_proposals "
                "WHERE test_id=? AND status='accepted' ORDER BY label",
                (str(test_id),)).fetchall()
        return {"ok": True, "labels": [r[0] for r in rows if (r[0] or "").strip()]}

    @app.route("/author/<test_id>/clinical-items/order", methods=["POST"])
    def author_order_clinical_items(test_id):
        from dashboard.biofield_clinical_proposals import save_order
        labels = (request.get_json(silent=True) or {}).get("labels")
        if not isinstance(labels, list):
            return {"ok": False, "error": "Ordered labels are required"}, 400
        with sqlite3.connect(db_path) as cx:
            count = save_order(cx, test_id, labels)
        return {"ok": True, "count": count}

    @app.route("/author/<test_id>/clinical-items/selection", methods=["POST"])
    def author_select_clinical_remedies(test_id):
        from dashboard.biofield_clinical_proposals import save_selection
        body = request.get_json(silent=True) or {}
        label = str(body.get("label") or "").strip()
        remedies = body.get("remedies")
        if not label or not isinstance(remedies, list):
            return {"ok": False, "error": "Item label and a remedies list are required"}, 400
        from dashboard.biofield_clinical_proposals import _key, selections
        from dashboard.biofield_clinical_sections import remedies_changed, still_greyed
        with sqlite3.connect(db_path) as cx:
            before = selections(cx, test_id).get(_key(label), [])
            # A greyed remedy is saved only once unhidden, whatever the page sends.
            if still_greyed(cx, test_id, label, remedies, before):
                return {"ok": False, "error": "A hidden remedy must be unhidden first"}, 409
            count = save_selection(cx, test_id, label, remedies)
            remedies_changed(cx, test_id, label, before, remedies)
        return {"ok": True, "count": count}

    @app.route("/author/<test_id>/clinical-sections/unhide", methods=["POST"])
    def author_clinical_section_unhide(test_id):
        """Unhide one greyed botanical for this client, or hide it again (Glen,
        2026-10-18: "per client and reversible")."""
        from dashboard.biofield_clinical_sections import set_unhidden
        body = request.get_json(silent=True) or {}
        on = body.get("on")
        if not isinstance(on, bool):
            return {"ok": False, "error": "on is required"}, 400
        try:
            with sqlite3.connect(db_path) as cx:
                set_unhidden(cx, test_id, str(body.get("label") or "").strip(),
                             str(body.get("section") or "").strip(),
                             str(body.get("name") or "").strip(), on)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}, 400
        return {"ok": True}

    @app.route("/author/<test_id>/clinical-sections/watch", methods=["POST"])
    def author_clinical_section_watch(test_id):
        """The second tick column on Infoceuticals (Glen, 2026-10-18): recommend it
        whenever it shows purple, for every client in this condition."""
        from dashboard.biofield_clinical_sections import set_watched
        body = request.get_json(silent=True) or {}
        on = body.get("on")
        if not isinstance(on, bool):
            return {"ok": False, "error": "on is required"}, 400
        try:
            with sqlite3.connect(db_path) as cx:
                set_watched(cx, str(body.get("label") or "").strip(),
                            str(body.get("name") or "").strip(), on, test_id=test_id)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}, 400
        return {"ok": True}

    @app.route("/author/<test_id>/clinical-sections/all", methods=["POST"])
    def author_clinical_section_all(test_id):
        """A section's All box (Glen, 2026-10-17). `names` are the items shown in that
        section; for Functional Formulations `remedies` is the row's current ticks."""
        from dashboard.biofield_clinical_proposals import save_selection
        from dashboard.biofield_clinical_sections import (REMEDY_SECTIONS, checked_names,
                                                          clear_auto_marks, select_all)
        body = request.get_json(silent=True) or {}
        label = str(body.get("label") or "").strip()
        section = str(body.get("section") or "").strip()
        on, names = body.get("on"), body.get("names")
        remedies = body.get("remedies") or []
        if not isinstance(on, bool) or not isinstance(names, list) \
                or not isinstance(remedies, list):
            return {"ok": False, "error": "on, names and remedies are required"}, 400
        try:
            with sqlite3.connect(db_path) as cx:
                chosen = select_all(cx, test_id, label, section, on, names, remedies)
                if section in REMEDY_SECTIONS:
                    save_selection(cx, test_id, label, chosen)
                    clear_auto_marks(cx, test_id, label, remedies, chosen)
                else:
                    chosen = checked_names(cx, test_id, label, section, names)
                cx.commit()
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}, 400
        # The page sets its ticks from `checked` rather than reloading (Glen,
        # 2026-10-18: a reload jumped the page to another scroll position).
        return {"ok": True, "checked": chosen}

    @app.route("/author/<test_id>/clinical-sections/pick", methods=["POST"])
    def author_clinical_section_pick(test_id):
        """One tick, rating or dose on a section item, for this client only."""
        from dashboard.biofield_clinical_sections import pick_greyed, save_pick
        body = request.get_json(silent=True) or {}
        label = str(body.get("label") or "").strip()
        section = str(body.get("section") or "").strip()
        name = str(body.get("name") or "").strip()
        checked = body.get("checked")
        if checked is not None and not isinstance(checked, bool):
            return {"ok": False, "error": "checked must be true or false"}, 400
        try:
            with sqlite3.connect(db_path) as cx:
                if checked and pick_greyed(cx, test_id, label, section, name):
                    return {"ok": False, "error": "A hidden item must be unhidden first"}, 409
                save_pick(cx, test_id, label, section, name, checked=checked,
                          rating=body.get("rating"), dose=body.get("dose"))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}, 400
        return {"ok": True}

    @app.route("/author/<test_id>/clinical-sections/approve", methods=["POST"])
    def author_clinical_section_approve(test_id):
        """Glen approves an item into the shared catalog: every client sees it."""
        from dashboard.biofield_clinical_sections import approve_item
        body = request.get_json(silent=True) or {}
        label = str(body.get("label") or "").strip()
        section = str(body.get("section") or "").strip()
        name = str(body.get("name") or "").strip()
        with sqlite3.connect(db_path) as cx:
            ok = approve_item(cx, label, section, name)
        if not ok:
            return {"ok": False, "error": "No such item in the catalog"}, 404
        return {"ok": True}

    @app.route("/author/<test_id>/clinical-sections/botanical", methods=["POST"])
    def author_clinical_section_botanical(test_id):
        from dashboard.biofield_clinical_sections import save_botanical_setting
        body = request.get_json(silent=True) or {}
        avoid = body.get("avoid")
        if avoid is not None and not isinstance(avoid, bool):
            return {"ok": False, "error": "avoid must be true or false"}, 400
        with sqlite3.connect(db_path) as cx:
            save_botanical_setting(cx, test_id, avoid=avoid,
                                   exceptions=body.get("exceptions"))
        return {"ok": True}

    @app.route("/author/<test_id>/prl", methods=["POST"])
    def author_prl(test_id):
        """One PRL checkbox, rating or empty-group choice, for this client only."""
        from dashboard.biofield_prl_section import act
        body = request.get_json(silent=True) or {}
        try:
            fa = int(body.get("focus_area_id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "focus_area_id is required"}, 400
        try:
            with sqlite3.connect(db_path) as cx:
                act(cx, test_id, fa, str(body.get("action") or ""),
                    name=body.get("name"), value=body.get("value"))
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}, 400
        return {"ok": True}

    @app.route("/author/<test_id>/prl/approve", methods=["POST"])
    def author_prl_approve(test_id):
        from dashboard.biofield_prl_section import approve_rating
        body = request.get_json(silent=True) or {}
        try:
            fa = int(body.get("focus_area_id"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "focus_area_id is required"}, 400
        with sqlite3.connect(db_path) as cx:
            ok = approve_rating(cx, fa, body.get("name"))
        if not ok:
            return {"ok": False, "error": "No rating for that product"}, 404
        return {"ok": True}

    @app.route("/author/<test_id>/clinical-items/stress", methods=["POST"])
    def author_clinical_item_stress(test_id):
        from dashboard.biofield_clinical_checklist import remember_stress_pattern
        from dashboard.biofield_clinical_proposals import save_pattern
        body = request.get_json(silent=True) or {}
        label = str(body.get("label") or "").strip()
        pattern = str(body.get("pattern") or "").strip()
        if not label:
            return {"ok": False, "error": "An item label is required"}, 400
        with sqlite3.connect(db_path) as cx:
            save_pattern(cx, test_id, label, pattern)
            # Silently for a condition with no standing term; on request to replace one.
            remembered = remember_stress_pattern(cx, label, pattern,
                                                 replace=bool(body.get("replace")))
        return {"ok": True, "remembered": bool(remembered)}

    @app.route("/author/<test_id>/clinical-items/balance", methods=["POST"])
    def author_balance_clinical_item(test_id):
        from dashboard.biofield_clinical_checklist import balance_item
        body = request.get_json(silent=True) or {}
        remedies = body.get("remedies") or []
        if not isinstance(remedies, list):
            return {"ok": False, "error": "Remedies must be a list"}, 400
        refused = []
        try:
            with sqlite3.connect(db_path) as cx:
                # A hand balance is never refused (Glen, 2026-11-21), so this check
                # always passes; only an automated pick keeps the animal limit.
                for r in list(remedies):
                    bad = (_animal_refused(cx, test_id, [str(r or "")]) or
                           _animal_refused(cx, test_id,
                                           [resolve_remedy_name(cx, str(r or "").strip())]))
                    if bad:
                        refused.extend(x for x in bad if x not in refused)
                        remedies.remove(r)
                result = balance_item(
                    cx, test_id, body.get("label"), body.get("layer"), remedies,
                    resolve_name=resolve_remedy_name, dosing=remedy_dosing,
                    pattern=body.get("pattern") or "",
                )
        except (TypeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}, 400
        if refused:
            result = {**result, **_ff_block(cx, test_id, refused)}
        return {"ok": True, **result}

    @app.route("/author/<test_id>/capture-stresses", methods=["POST"])
    def author_capture_stresses(test_id):
        from dashboard.biofield_interpret import interpret_stresses
        from dashboard import biofield_stress as _st
        with sqlite3.connect(db_path) as cx:
            transcript = get_notes(cx, test_id)
            if not transcript.strip():
                return {"added": 0, "error": "no transcript yet -- record a session first"}
            try:
                labels = interpret_stresses(transcript, interpret_complete)
            except Exception as e:
                return {"added": 0, "error": str(e)[:200]}
            added = sum(1 for label in labels if _st.add_voice_stress(cx, test_id, label))
        return {"added": added}

    def _interpreted_layers(cx, test_id):
        """The transcript's layers, resolved and dosed, WITHOUT writing them.

        Split out of the Interpret route on 2026-09-17 so the Full and Minimum
        program buttons can hold the transcript's own layers in a proposal and write
        them on the same confirm as the rest. Returns (layers, result) or raises.
        """
        transcript = get_notes(cx, test_id)
        if not transcript.strip():
            raise LookupError("no transcript yet -- record a session first")
        glossary = ""
        try:
            from dashboard.biofield_catalog_terms import (
                build_terms, glossary_text, GLOSSARY_CAP)
            glossary = glossary_text(build_terms(cx, cap=GLOSSARY_CAP))
        except Exception:
            glossary = ""
        result = interpret_transcript(transcript, interpret_complete, glossary)
        out = []
        for l in result.get("layers", []):
            remedy = resolve_remedy_name(cx, l["remedy"])  # auto-correct + title-case ASR mangles
            head = resolve_stress_name(cx, l["head"])      # capitalize/match stress names too
            most_affected = resolve_stress_name(cx, l["most_affected"])
            dosage, frequency, timing = l.get("dosage", ""), l.get("frequency", ""), l.get("timing", "")
            if not (dosage and frequency and timing):  # ANY blank -> catalog fills THAT field
                d = merge_dosing(dosage, frequency, timing, remedy_dosing(cx, remedy))
                dosage, frequency, timing = d["dosage"], d["frequency"], d["timing"]
            out.append({"layer": l.get("layer"), "head": head,
                        "most_affected": most_affected, "remedy": remedy,
                        "dosage": dosage, "frequency": frequency, "timing": timing})
        return out, result

    def _gate_layers(cx, test_id, layers):
        """Transcript layers are what Glen spoke, so nothing is left off them (Glen,
        2026-11-21). Kept as a hook for the hand-entry check, which is now empty."""
        refused = _animal_refused(cx, test_id, [l.get("remedy") for l in layers])
        for l in layers:
            if (l.get("remedy") or "").strip() in refused:
                l.update({"remedy": "", "dosage": "", "frequency": "", "timing": ""})
        return refused

    @app.route("/author/<test_id>/interpret", methods=["POST"])
    def author_interpret(test_id):
        with sqlite3.connect(db_path) as cx:
            try:
                layers, result = _interpreted_layers(cx, test_id)
            except LookupError as e:
                return {"added": 0, "error": str(e)}
            except Exception as e:
                return {"error": str(e)[:200]}
            # The transcript numbers its layers from 1. Writing those numbers as they
            # stood filed Linda Maher's live-session layer as layer 1, among her 8
            # clinical and scan layers (Glen, 2026-10-12). Continue after the last
            # stored layer, as the scan import and the program buttons already do.
            after = _last_layer_no(_report_for(cx, test_id))
            added = 0
            refused = _gate_layers(cx, test_id, layers)
            for l in layers:
                n = l["layer"]
                add_chain_row(cx, test_id, (int(n) + after) if n is not None else None,
                              l["head"], l["most_affected"],
                              l["remedy"], l["dosage"], l["frequency"], l["timing"],
                              confirmed=0)  # voice -> unconfirmed
                added += 1
            # Persist the scan's terrain reading (BSI 'phase P' + spoken location) on
            # the test. Per-field, so a re-interpret with no phase spoken won't wipe it.
            update_terrain(cx, test_id, phase=result.get("phase"),
                           location=result.get("location"), bsi=result.get("bsi"),
                           bsi_location=result.get("bsi_location"))
        out = {"added": added, "header": result.get("header", ""),
               "phase": result.get("phase"), "location": result.get("location", ""),
               "bsi": result.get("bsi")}
        if refused:
            out.update(_ff_block(cx, test_id, refused))
        return out

    @app.route("/author/<test_id>/program", methods=["POST"])
    def author_program(test_id):
        """One balancing program from all three stress sources, in Glen's order.

        Glen, 2026-09-17: *"Priority sequence: 1. Spirit (transcript based layers,
        stresses, and remedies) 2. Mind (history-based symptoms and conditions) - if
        not already addressed by relevant remedies from step 1. 3. Body (scan
        patterns) - if not already addressed by relevant remedies from 1 & 2."*

        Two buttons, also his: `mode=full` suppresses a later stress only when a
        placed remedy covers that exact stress, so the program is bigger.
        `mode=minimum` also suppresses it when any of its functions is addressed, so
        the program is smaller.

        PROPOSES by default; writes only on {"apply": true}, the rule #1717 set.
        """
        from dashboard import biofield_stress as _st
        from dashboard.biofield_program import (build_program, token_of, FULL, MINIMUM,
                                                STAGES)
        from dashboard.tissue_function import functions_for

        body = request.get_json(silent=True) or {}
        mode = (body.get("mode") or FULL).strip().lower()
        if mode not in (FULL, MINIMUM):
            return {"ok": False, "error": "mode must be 'full' or 'minimum'"}, 400
        # Glen, 2026-10-24: "a button next to each section: spirit, mind, and body to
        # select to include or leave out the section ... The default can be include,
        # unless the body section is not fresh." A section left out adds nothing and
        # suppresses nothing. A missing key means include, so older callers are unchanged.
        asked = body.get("include") if isinstance(body.get("include"), dict) else {}
        include = {name: asked.get(name) is not False for name, _src in STAGES}
        left_out = tuple(src for name, srcs in STAGES if not include[name] for src in srcs)

        with sqlite3.connect(db_path) as cx:
            rep = authored_report(cx, test_id)
            chain = _chain_rows_for(rep)
            existing = _layer_count(rep)
            data = _st.list_stresses(cx, test_id, chain)
            stresses, seen = [], set()
            for bucket in ("active", "unassigned"):
                for st in data.get(bucket) or []:
                    key = (st.get("source"), st.get("code") or st.get("label"))
                    if key in seen or st.get("source") in left_out:
                        continue
                    seen.add(key)
                    stresses.append(st)

            # The shared source, not a private copy of the table: it carries the animal
            # rule, so Full and Minimum propose infoceuticals for an animal's scan.
            coverage = _st.scan_coverage(cx, test_id)
            # Body left out: its scan codes must reach no stage. A Mind remedy took them
            # in through covers_of, and an old scan's ED8 became that layer's head (Glen,
            # 2026-10-24, Judith Ann Tom: "I unchecked body. Fix the programming that
            # made that error."). Only the scan codes go: the same table also holds the
            # normalised labels cover_stress writes for Spirit and Mind stresses.
            if not include["body"]:
                scan_codes = {c for (c,) in cx.execute(
                    "SELECT DISTINCT code FROM biofield_auth_stress "
                    "WHERE test_id=? AND source='scan'",
                    (int(str(test_id).lstrip("a") or 0),))}
                coverage = {r: toks - scan_codes for r, toks in coverage.items()
                            if toks - scan_codes}

            # token -> label, so a suppression can be reported in his words and a
            # token can be looked up as a tissue for the function test.
            label_of = {token_of(st): (st.get("label") or "") for st in stresses}

            def _functions_of(token):
                # Same path as Balance All: the E4L item's own name is the tissue,
                # falling back to the spoken or mined label.
                tissue = _e4l_name(token) or label_of.get(token) or token
                return functions_for(tissue)

            # Spirit: the transcript's own layers, computed but NOT written.
            spirit_meta, interpreted = {}, []
            try:
                if include["spirit"]:
                    interpreted, spirit_meta = _interpreted_layers(cx, test_id)
            except LookupError:
                interpreted = []       # no transcript: the program starts at Mind
            except Exception as e:
                return {"ok": False, "error": str(e)[:200]}, 400

            if not include["spirit"]:
                # Left out, often because he already added the transcript's layers. The
                # chain's own remedies still count as placed, so Mind and Body do not
                # repeat them; the transcript's layers are not written again.
                interpreted = [{"head": r.get("head") or "", "most_affected": r.get("head") or "",
                                "remedy": r.get("remedy") or ""} for r in chain]
            seed = []
            for l in interpreted:
                toks = {token_of({"label": l["head"], "source": "voice"}),
                        token_of({"label": l["most_affected"], "source": "voice"})}
                toks |= coverage.get((l["remedy"] or "").strip().lower(), set())
                seed.append({"remedy": l["remedy"],
                             "covers": sorted(t for t in toks if t)})

            # MIND comes from the Clinical Summary, not the stress list. Glen,
            # 2026-09-18: "Mind stage is the checked Clinical summary factors and their
            # checked remedies." Note the KEY: the selection table uses the raw test_id
            # ('a37') while the stress table uses the number ('37'). They disagree, and
            # stripping the 'a' here would silently return nothing.
            try:
                from dashboard import biofield_clinical_proposals as _cp
                mind_items = _cp.selected_items(cx, test_id)
            except Exception as _me:
                print(f"[program] clinical selections skipped: {_me!r}", flush=True)
                mind_items = []
            if not include["mind"]:
                mind_items = []
            if not include["spirit"]:
                interpreted = []

            prog = build_program(
                stresses=stresses, spirit_layers=seed,
                cover=lambda toks: _st.cover_tokens(toks, coverage),
                functions_of=_functions_of, mode=mode, mind_items=mind_items,
                covers_of=lambda r: coverage.get((r or '').strip().lower(), set()))

            if not body.get("apply"):
                # Body starts left out when the client's latest scan is not fresh, by
                # the scan panel's own 14-day rule. Unknown reads as fresh, so a lookup
                # failure never hides a section.
                try:
                    _email = ((rep.get("client") or {}).get("email") or "").strip()
                    scan = _scan_for(rep) or {}
                    body_fresh = bool(scan.get("fresh")) if _email else True
                    scan_note = scan.get("message") or ""
                except Exception:
                    body_fresh, scan_note = True, ""
                return {"ok": True, "proposed": True, "mode": mode,
                        "include": include, "body_fresh": body_fresh,
                        "scan_note": scan_note,
                        "existing_layers": existing,
                        # The layers already in the causal chain, shown under Spirit
                        # (Glen 2026-10-03: two layers he had entered from the
                        # transcript read "Spirit: nothing here"). Display only.
                        "existing": [{"layer": r.get("layer"), "head": r.get("head") or "",
                                      "remedy": r.get("remedy") or ""} for r in chain],
                        "transcript_layers": len(interpreted),
                        "remedies": prog["remedies"],
                        "stages": [{"stage": st["stage"],
                                    "picks": [{"remedy": p["remedy"],
                                               "covers": [label_of.get(c, c)
                                                          for c in p.get("covers") or []]}
                                              for p in st["picks"]],
                                    "suppressed": st["suppressed"],
                                    "uncovered": st.get("uncovered") or []}
                                   for st in prog["stages"]]}

            if existing and not body.get("force"):
                return {"ok": False, "needs_confirm": True, "existing": existing,
                        "error": f"This intake already has {existing} layer(s)."}

            from dashboard import biofield_clinical_head_term as _ht
            from dashboard.biofield_authoring import init_auth_tables
            conds = _ht.conditions(cx, test_id)
            # One batch, committed once at the end: a failure part way leaves no half
            # chain to retry against. Both init calls commit, so they run first.
            init_auth_tables(cx)
            _st.init_stress_tables(cx)
            n, made = _last_layer_no(rep), 0
            # Transcript layers are what Glen spoke, so they keep every remedy. An
            # automated FF pick is skipped for an animal (Glen, 2026-11-21).
            refused = _gate_layers(cx, test_id, interpreted)
            try:
                # The transcript's layers land exactly as the Interpret button writes
                # them: unconfirmed, because he may still edit what he spoke.
                for l in interpreted:
                    n += 1
                    add_chain_row(cx, test_id, n, l["head"], l["most_affected"],
                                  l["remedy"], l["dosage"], l["frequency"], l["timing"],
                                  confirmed=0, origin="program", commit=False)
                    made += 1
                # Each stage's picks follow, mirroring _append_layers: the head is the
                # root driver among the covered stresses, the tail keeps them all. A
                # Mind pick names its Clinical Summary condition; with a stored
                # pattern, that pattern is the Head and Tail and the condition's full
                # wording goes to the layer's Balances (Glen, 2026-10-20).
                for st in prog["stages"]:
                    for p in st["picks"]:
                        pick = resolve_remedy_name(cx, p["remedy"])
                        # A program pick is automated, so it keeps the animal limit
                        # (Glen, 2026-11-21).
                        bad = (_animal_refused(cx, test_id, [p["remedy"]], automated=True)
                               or _animal_refused(cx, test_id, [pick], automated=True))
                        if bad:
                            refused.extend(x for x in bad if x not in refused)
                            continue
                        n += 1
                        lead = (p.get("label") or "").strip()
                        ctok = token_of({"label": lead, "source": "tag"}) if lead else ""
                        named = bool(lead) and _ht._key(lead) in conds
                        covers = [lead if (named and c == ctok) else label_of.get(c, c)
                                  for c in p.get("covers") or []]
                        head, tail, wording = _ht.layer_fields(
                            covers, conds, lead=lead if named else None)
                        name = resolve_remedy_name(cx, p["remedy"])
                        d = remedy_dosing(cx, name)
                        rid = add_chain_row(cx, test_id, n, head, tail, name,
                                            d.get("dosage", ""), d.get("frequency", ""),
                                            d.get("timing", ""), confirmed=1,
                                            origin="program", commit=False)
                        _ht.link_wording(cx, test_id, wording, [rid])
                        made += 1
                cx.commit()
            except BaseException:
                cx.rollback()
                raise
            # Terrain is its own write, after the chain: update_terrain commits.
            if spirit_meta:
                update_terrain(cx, test_id, phase=spirit_meta.get("phase"),
                               location=spirit_meta.get("location"),
                               bsi=spirit_meta.get("bsi"),
                               bsi_location=spirit_meta.get("bsi_location"))
        out = {"ok": True, "applied": True, "mode": mode, "layers_added": made}
        if refused:
            out.update(_ff_block(cx, test_id, refused))
        return out

    @app.route("/author/<test_id>/delete", methods=["POST"])
    def author_delete(test_id):
        with sqlite3.connect(db_path) as cx:
            delete_test(cx, test_id)
        return {"ok": True}

    @app.route("/author/<test_id>/confirm-all", methods=["POST"])
    def author_confirm_all(test_id):
        with sqlite3.connect(db_path) as cx:
            confirm_all(cx, test_id)
        return {"ok": True}

    @app.route("/author/<test_id>/row/<int:rid>/confirm", methods=["POST"])
    def author_row_confirm(test_id, rid):
        with sqlite3.connect(db_path) as cx:
            confirm_row(cx, rid)
        return {"ok": True}

    @app.route("/test/<test_id>/notes", methods=["POST"])
    def notes_save(test_id):
        with sqlite3.connect(db_path) as cx:
            ts = save_notes(cx, test_id, (request.get_json(silent=True) or {}).get("notes", ""))
        return {"ok": True, "saved_label": fmt_saved_hst(ts)}

    @app.route("/test/<test_id>/narrative", methods=["POST"])
    def narrative_save(test_id):
        text = (request.get_json(silent=True) or {}).get("narrative", "")
        with sqlite3.connect(db_path) as cx:
            save_narrative(cx, test_id, text)
            warnings = _narrative_warnings(cx, test_id, text)
        return {"ok": True, "warnings": warnings}

    def _narrative_warnings(cx, test_id, text):
        """What is still wrong in this narrative: products off the chain, nutrients on the
        wrong remedy (clinical, 2026-09-25). Re-run on every save and page load, so a
        warning clears once Glen fixes the sentence by hand. Never raises."""
        if not (text or "").strip():
            return []
        try:
            from dashboard.biofield_narrative import narrative_problems
            return narrative_problems(text, _report_for(cx, test_id))
        except Exception as e:
            print(f"[narrative-check] {test_id}: {e!r}", flush=True)
            return []

    @app.route("/test/<test_id>/generate", methods=["POST"])
    def narrative_generate(test_id):
        notes = (request.get_json(silent=True) or {}).get("notes", "")
        with sqlite3.connect(db_path) as cx:
            ts = save_notes(cx, test_id, notes)
            ctx, rep = _e4l(cx, test_id)  # authored or FMP report + recent E4L scan
            prof = {}
            try:
                prof = fetch_profile(((rep.get("client") or {}).get("email") or "").strip()) or {}
            except Exception:
                prof = {}
            warnings = []
            try:
                text = generate_narrative(rep, notes, complete, scan=ctx, profile=prof,
                                          animal=_animal_for(rep), problems_out=warnings)
            except Exception as e:  # no API key / network / model error
                return {"error": str(e)[:200]}
            save_narrative(cx, test_id, text)
        return {"narrative": text, "saved_label": fmt_saved_hst(ts), "warnings": warnings}

    @app.route("/test/<test_id>/video-generate", methods=["POST"])
    def video_generate(test_id):
        notes = (request.get_json(silent=True) or {}).get("notes", "")
        on = _primary_on(test_id)      # read before the connection, as report.pdf does
        with sqlite3.connect(db_path) as cx:
            ctx, rep = _e4l(cx, test_id)
            # The spoken walkthrough names only the remedies the report and invoice
            # carry: a section switched off never reaches it (Glen, 2026-10-19, "yes").
            from dashboard import biofield_report_split as rsplit
            rep = rsplit.primary_report(rep, on)
            warnings = []
            try:
                script = generate_video_script(rep, notes, complete, scan=ctx,
                                               problems_out=warnings)
            except Exception as e:
                return {"error": str(e)[:200]}
            save_video_script(cx, test_id, script)
        return {"script": script, "warnings": warnings}

    @app.route("/test/<test_id>/video-script", methods=["POST"])
    def video_script_save(test_id):
        with sqlite3.connect(db_path) as cx:
            save_video_script(cx, test_id, (request.get_json(silent=True) or {}).get("script", ""))
        return {"ok": True}

    @app.route("/test/<test_id>/audio", methods=["POST"])
    def make_audio(test_id):
        with sqlite3.connect(db_path) as cx:
            script = get_video_script(cx, test_id)
        if not (script or "").strip():
            return {"error": "no script yet -- generate or write one first"}
        try:
            audio = tts(script)
        except Exception as e:
            return {"error": str(e)[:200]}
        os.makedirs(AUDIO_DIR, exist_ok=True)
        fname = f"test_{test_id}.mp3"
        with open(os.path.join(AUDIO_DIR, fname), "wb") as f:
            f.write(audio)
        # Auto-attach: if this client's report is already published, refresh their
        # portal so the new audio appears without a manual re-publish (best-effort,
        # send=False so no re-email; reuses the original special price).
        attached = False
        sp = _published_special(test_id)
        if sp is not None:
            try:
                res = _do_publish(test_id, int(sp or 0), send=False)
                attached = not res.get("unresolved")
            except Exception as e:
                print(f"[audio] portal auto-attach failed: {e}", flush=True)
        return {"url": f"/audio/{fname}", "bytes": len(audio), "portal_attached": attached}

    @app.route("/audio/<path:fname>")
    def serve_audio(fname):
        return send_from_directory(AUDIO_DIR, fname, mimetype="audio/mpeg")

    def _pub_init(cx):
        cx.execute("CREATE TABLE IF NOT EXISTS biofield_portal_published("
                   "test_id TEXT PRIMARY KEY, special_price_cents INTEGER, updated_at TEXT)")

    def _mark_published(test_id, special):
        with sqlite3.connect(db_path) as cx:
            _pub_init(cx)
            cx.execute("INSERT INTO biofield_portal_published(test_id,special_price_cents,updated_at) "
                       "VALUES(?,?,?) ON CONFLICT(test_id) DO UPDATE SET "
                       "special_price_cents=excluded.special_price_cents, updated_at=excluded.updated_at",
                       (test_id, int(special or 0), datetime.datetime.utcnow().isoformat()))
            cx.commit()

    def _published_special(test_id):
        with sqlite3.connect(db_path) as cx:
            _pub_init(cx)
            r = cx.execute("SELECT special_price_cents FROM biofield_portal_published "
                           "WHERE test_id=?", (test_id,)).fetchone()
        return r[0] if r else None

    def _own_init(cx):
        cx.execute("CREATE TABLE IF NOT EXISTS biofield_own_remedies("
                   "test_id TEXT NOT NULL, remedy TEXT NOT NULL, confirmed_at TEXT, "
                   "PRIMARY KEY(test_id, remedy))")

    def _own_remedies(test_id):
        """Remedies Glen confirmed for this report as the client's own. The store does
        not sell them, so they show on the portal with no buy button (Glen,
        2026-10-13, Linda Maher's Passion Flower Capsule)."""
        with sqlite3.connect(db_path) as cx:
            _own_init(cx)
            return {r[0] for r in cx.execute(
                "SELECT remedy FROM biofield_own_remedies WHERE test_id=?", (test_id,))}

    def _remember_own(test_id, names):
        if not names:
            return
        now = datetime.datetime.utcnow().isoformat()
        with sqlite3.connect(db_path) as cx:
            _own_init(cx)
            cx.executemany("INSERT OR IGNORE INTO biofield_own_remedies VALUES(?,?,?)",
                           [(test_id, n, now) for n in names])
            cx.commit()

    def _do_publish(test_id, special, send, send_if_new=False, own_remedies=(),
                    primary_on=None):
        """Build + upload PDF/audio assets + upsert the portal for a test. Returns the
        upsert response dict (or {"unresolved": [...]}); raises on hard errors.

        A remedy the store does not sell blocks the publish, because it is usually a
        misspelling. Glen may confirm it as the client's own remedy (own_remedies,
        remembered per report). It then shows on its layer with no buy button and
        no cart line."""
        # Only an authored report can be published. A bare "48" built Steve
        # Herzfeld's FMP report as the PDF and Linda Maher's authored a48 as the
        # portal content, because authored_report strips the "a" (2026-10-13).
        if not re.fullmatch(r"a+\d+", str(test_id)):
            raise ValueError(f"only an authored report (a<number>) can be published, not {test_id!r}")
        # No species gate on the publish. Glen, 2026-11-21: "When I've made a report
        # and I say publish it to portal, that should be published to the portal."
        from dashboard import biofield_portal_publish as _bpp
        # The portal and its PDF follow the Biofield Analysis's section buttons, as
        # the invoice does (Glen, 2026-10-19).
        on = primary_on if primary_on is not None else _primary_on(test_id, authored=True)
        with sqlite3.connect(db_path) as cx:
            pre = _bpp.build_portal_content(cx, test_id, special_price_cents=special,
                                            primary_on=on)
        confirmed = _own_remedies(test_id) | {str(n).strip() for n in (own_remedies or ())}
        missing = [u for u in pre["unresolved"] if u not in confirmed]
        if missing:
            return {"unresolved": missing}
        # Remember before the remote publish: a failed local write after it would
        # report a failure for a publish that already emailed the client.
        _remember_own(test_id, pre["unresolved"])
        with sqlite3.connect(db_path) as cx:
            rep = _report_for(cx, test_id)
            narrative = get_narrative(cx, test_id)
        base = os.environ.get("PORTAL_PUBLISH_BASE_URL", "")
        key = os.environ.get("CONSOLE_SECRET", "")
        if not base:
            raise RuntimeError("PORTAL_PUBLISH_BASE_URL not set")
        rep["life_stress_curation"] = _fetch_life_stress_curation(
            ((rep.get("client") or {}).get("email") or ""))
        pdf_bytes = report_pdf_bytes(render_present(rep, narrative, _primary_intro(),
                                                    primary_on=on))
        pdf_url = _bpp.upload_asset(pdf_bytes, _bpp._asset_name("pdf"), base_url=base, console_key=key)
        audio_url = None
        audio_path = os.path.join(AUDIO_DIR, f"test_{test_id}.mp3")
        if os.path.exists(audio_path):
            with open(audio_path, "rb") as af:
                audio_url = _bpp.upload_asset(af.read(), _bpp._asset_name("mp3"),
                                              base_url=base, console_key=key)
        with sqlite3.connect(db_path) as cx:
            payload = _bpp.build_portal_content(cx, test_id, special_price_cents=special,
                                                audio_url=audio_url, report_pdf_url=pdf_url,
                                                primary_on=on)
        # The report can change while the PDF renders. Check what actually goes out.
        late = [u for u in payload["unresolved"] if u not in confirmed]
        if late:
            return {"unresolved": late}
        res = _bpp.publish_to_portal(payload, base_url=base, console_key=key, send=send,
                                     send_if_new=send_if_new)
        if isinstance(res, dict):
            res = {**res, "own_remedies": list(payload["unresolved"])}
            # The client now has their report, so the Intake page's sections start
            # closed again for this test (Glen, 2026-10-22). Best-effort: the email has
            # already gone, so a failed record must not report a failed publish.
            if res.get("emailed"):
                try:
                    from dashboard import biofield_test_notified as _btn
                    with sqlite3.connect(db_path) as cx:
                        _btn.mark(cx, test_id)
                except Exception as _ne:
                    print(f"[notified] {test_id}: not recorded: {_ne!r}", flush=True)
        return res

    def _auto_publish(test_id, primary_on=None):
        """Put this test's report on the client portal because it was just printed or
        emailed. Best-effort: an output must never fail because the portal did.

        send_if_new (not send) means at most ONE "your healing home is ready" email,
        and only for a portal that did not exist before -- printing a report for a
        longstanding client never mails them as though they were new.
        """
        # The remembered special price is a nicety; its table may not exist yet. A
        # failure here must not silently skip the publish, which is the point.
        special = None
        try:
            with sqlite3.connect(db_path) as cx:
                special = cx.execute(
                    "SELECT special_price_cents FROM biofield_portal_published WHERE test_id=?",
                    (str(test_id),)).fetchone()
        except Exception:
            special = None
        try:
            extra = {"primary_on": primary_on} if primary_on is not None else {}
            res = (auto_publish or _do_publish)(
                test_id, int((special or [0])[0] or 0), send=False, send_if_new=True, **extra)
            if isinstance(res, dict) and res.get("unresolved"):
                print(f"[auto-publish] {test_id}: unresolved {res['unresolved']}", flush=True)
            return res
        except Exception as e:
            print(f"[auto-publish] {test_id} skipped: {e!r}", flush=True)
            return None

    @app.route("/test/<test_id>/publish-portal", methods=["POST"])
    def publish_portal(test_id):
        body = request.get_json(silent=True) or {}
        try:
            special = int(body.get("special_price_cents") or 0)
        except (TypeError, ValueError):
            return {"ok": False, "error": "special_price_cents must be an integer"}, 400
        own = body.get("own_remedies") or []
        if not isinstance(own, list) or not all(isinstance(n, str) for n in own):
            return {"ok": False, "error": "own_remedies must be a list of names"}, 400
        if not re.fullmatch(r"a+\d+", test_id):
            return {"ok": False, "error": "Only an authored report can be published."}, 400
        try:
            res = _do_publish(test_id, special, send=True, own_remedies=own)
        except Exception as e:
            return {"ok": False, "error": str(e)[:300]}, 502
        if res.get("unresolved"):
            return {"ok": False, "unresolved": res["unresolved"]}, 409
        _mark_published(test_id, special)   # remember for auto-attach on later audio
        return {"ok": True, "url": res.get("url", ""),
                "updated": bool(res.get("updated")), "note": res.get("note", ""),
                "emailed": bool(res.get("emailed")), "unresolved": [],
                "own_remedies": res.get("own_remedies") or []}

    # --- Task 5: Practice Better intake paste / parse / review / import ---
    @app.route("/intake-import/parse", methods=["POST"])
    def intake_import_parse():
        from dashboard import intake as _intake, intake_parse as _ip
        body = request.get_json(force=True) or {}
        text = (body.get("text") or "").strip()
        if not text:
            return jsonify({"answers": {}, "error": "empty"})
        answers = _ip.parse(_intake.INTAKE_FORM, text, openai_json)
        return jsonify({"answers": answers})

    @app.route("/intake-import/submit", methods=["POST"])
    def intake_import_submit():
        import urllib.request, urllib.parse, json as _json
        body = request.get_json(force=True) or {}
        key = os.environ.get("CONSOLE_SECRET", "")
        base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
        out = {"email": body.get("email"), "answers": body.get("answers")}
        if "source" in body:
            out["source"] = body.get("source")
        data = _json.dumps(out).encode()
        req = urllib.request.Request(f"{base}/api/console/intake-import",
                                     data=data, method="POST",
                                     headers={"X-Console-Key": key, "Content-Type": "application/json"})
        import urllib.error
        try:
            resp = _json.load(urllib.request.urlopen(req, timeout=30))
            return jsonify(resp)
        except urllib.error.HTTPError as e:
            # The server's own answer, such as a 409 for a client's own submission,
            # reaches the page with its status rather than as a gateway fault.
            try:
                answer = _json.loads(e.read() or b"{}")
            except ValueError:
                answer = {}
            answer.setdefault("ok", False)
            answer.setdefault("error", f"HTTP {e.code}")
            return jsonify(answer), e.code
        except Exception as e:
            return jsonify({"ok": False, "error": str(e)}), 502

    @app.route("/intake-import")
    def intake_import_page():
        from dashboard import intake as _intake
        from dashboard.biofield_report_html import _page
        import json as _json
        form_json = _json.dumps(_intake.INTAKE_FORM).replace("</", "<\\/")
        return Response(_page("Import a Practice Better intake",
                              _INTAKE_IMPORT_BODY + "<script>\nconst INTAKE_FORM = "
                              + form_json + ";\n" + _INTAKE_IMPORT_JS + "\n</script>"),
                        mimetype="text/html")

    return app


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Local Biofield Analysis viewer")
    ap.add_argument("--load", action="store_true",
                    help="(re)load the snapshot from --export-dir before serving")
    ap.add_argument("--export-dir", default="/tmp/fmp-export/newapp")
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--tailnet-host", default="",
                    help="also listen on this Tailscale address (100.64.0.0/10 only)")
    args = ap.parse_args()
    tailnet_host = _ltp.check_tailnet_host(args.tailnet_host) if args.tailnet_host else ""
    if args.load:
        from dashboard.biofield_fmp_snapshot import snapshot_csv_dir
        counts = snapshot_csv_dir(args.export_dir, DEFAULT_DB)
        print("loaded snapshot:", {k: counts[k] for k in sorted(counts)})
    print(f"Biofield Analysis viewer -> http://127.0.0.1:{args.port}  (local only; Ctrl-C to stop)")
    _install_log_redaction()
    _start_heartbeat(args.port)
    app = create_app()
    if tailnet_host and not _ltp.pass_secret():
        # The gate would refuse every request anyway. Not listening is the plainer fact.
        print(f"[tailnet] {_ltp.SECRET_ENV} is unset or short: not listening on "
              f"{tailnet_host}", flush=True)
    elif tailnet_host:
        _serve_tailnet(app, tailnet_host, args.port)
    app.run(host="127.0.0.1", port=args.port, debug=False, threaded=True)
