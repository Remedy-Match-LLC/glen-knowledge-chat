"""HTML rendering for the local Biofield Analysis viewer (Glen's Mac only).

Pure string builders so they're unit-testable without Flask. ALL dynamic values
(remedy names, timing, client names) come from FileMaker free-text fields and are
HTML-escaped.
"""
import json
import os
import re
from html import escape as _e
from urllib.parse import quote as _q

from dashboard.biofield_narrative import fmt_saved_hst

# Where the deployed console lives (for the "Back to Console" link in the header bar).
CONSOLE_BASE = os.environ.get("CONSOLE_BASE_URL", "https://illtowell.com").rstrip("/")

_STYLE = """
<style>
 :root{--bg:#0f1115;--card:#171a21;--line:#2a2f3a;--fg:#e8ebf0;--muted:#9aa3b2;--accent:#d4a843;--ok:#3fb968}
 *{box-sizing:border-box} body{margin:0;background:var(--bg);color:var(--fg);
   font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif}
 .opbar{position:sticky;top:0;z-index:9999;display:flex;align-items:center;background:#0a0a0f;
   border-bottom:1px solid #2a2a35;padding:0 14px;height:40px;font:13px -apple-system,Segoe UI,sans-serif;
   box-shadow:0 1px 0 rgba(0,0,0,.4),0 4px 12px rgba(0,0,0,.25)}
 .opbrand{color:#9a9384;letter-spacing:.18em;text-transform:uppercase;font-size:10px;font-weight:600;
   margin-right:14px;font-family:ui-monospace,Menlo,Consolas,monospace}
 .opbrand b{color:#e6b800;font-weight:700}
 .opsub{color:#d4a843;letter-spacing:.14em;text-transform:uppercase;font-size:10px;font-weight:700}
 .zerobuy{opacity:.55}
 .opclient{margin-left:10px;padding-left:10px;border-left:1px solid #2a2a33;color:#e6edf3;font-size:12px;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:42vw}
 .opavatar{width:22px;height:22px;border-radius:50%;object-fit:cover;margin-left:8px;vertical-align:middle;border:1px solid #2a2a33;background:#22252d}
 .opspacer{flex:1}
 .opbar a.optab{display:inline-flex;align-items:center;height:100%;padding:0 13px;color:#9aa0b4;
   text-decoration:none;border-bottom:2px solid transparent}
 .opbar a.optab:hover{color:#e6edf3;background:rgba(255,255,255,.03)}
 .wfnav{display:flex;gap:4px;margin:0 0 14px;padding:4px;background:var(--card);
   border:1px solid var(--line);border-radius:10px}
 .wfnav a{padding:6px 14px;border-radius:7px;color:var(--muted);font-size:13px;font-weight:600;
   text-decoration:none}
 .wfnav a:hover{background:rgba(255,255,255,.05);color:var(--fg);text-decoration:none}
 .wfnav a.active{background:var(--accent);color:#0c0e12}
 .wfaction{margin:0 0 16px}
 .wfaction a.btn{text-decoration:none;display:inline-block}
 .wrap{max-width:1040px;margin:0 auto;padding:22px}
 a{color:var(--accent);text-decoration:none} a:hover{text-decoration:underline}
 h1{font-size:21px;margin:0 0 2px} h2{font-size:15px;color:var(--muted);margin:22px 0 8px;
   text-transform:uppercase;letter-spacing:.04em}
 .sub{color:var(--muted);margin:0 0 16px}
 table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);
   border-radius:10px;overflow:hidden}
 th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top;font-size:14px}
 th{color:var(--muted);font-weight:600;background:#13161c}
 tr:last-child td{border-bottom:0}
 .lyr{color:var(--accent);font-weight:700;white-space:nowrap}
 .slot{font-weight:600;color:var(--accent);white-space:nowrap;width:130px}
 .sched-drop{min-height:44px;white-space:normal}
 .sched-drop.over{background:rgba(212,168,67,.12);box-shadow:inset 0 0 0 1px var(--accent)}
 .sched-remedy{display:inline-flex;align-items:center;gap:5px;margin:2px 5px 2px 0;
   padding:5px 9px;background:#0c0e12;border:1px solid var(--line);border-radius:7px}
 .sched-remedy[draggable=true]{cursor:grab}
 .sched-remedy.drag{opacity:.45}
 .food{color:var(--muted);font-size:12px}
 .warn{color:#e0823a;font-size:12px}
 input[type=search]{background:#0c0e12;color:var(--fg);border:1px solid var(--line);
   border-radius:8px;padding:8px 10px;width:280px;font:inherit}
 .pill{display:inline-block;background:#0c0e12;border:1px solid var(--line);border-radius:999px;
   padding:1px 8px;font-size:12px;color:var(--muted)}
 textarea{width:100%;background:#0c0e12;color:var(--fg);border:1px solid var(--line);
   border-radius:8px;padding:9px;font:inherit;margin:4px 0 6px}
 label{display:block;margin-top:8px;color:var(--muted);font-size:13px}
 .btn{background:var(--accent);color:#0c0e12;border:0;border-radius:8px;padding:7px 13px;
   font:inherit;font-weight:600;cursor:pointer}
 .btnrow{margin:6px 0 14px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
 .imp-preview{margin:8px 0;padding:8px 10px;border:1px solid var(--line);border-radius:8px;font-size:13px}
 .imp-head{font-weight:600}.imp-sub{margin-top:6px;font-weight:600;color:var(--muted)}
 .imp-preview label.imp-row{display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center;margin:2px 0;color:inherit}
 .imp-preview label.imp-row input{width:auto;margin:0}
 .imp-why{color:var(--muted);font-size:12px}.imp-bar{display:flex;gap:8px;margin-top:8px}
 .chip{background:#0c0e12;border:1px solid var(--line);color:var(--accent);border-radius:999px;
   padding:2px 9px;font:inherit;font-size:12px;cursor:pointer}
 .ghost{background:#13161c;color:var(--fg);border:1px solid var(--line)}
 td input{width:100%;background:#0c0e12;color:var(--fg);border:1px solid var(--line);
   border-radius:6px;padding:5px;font:inherit;font-size:13px}
 td input.lyr{width:46px;text-align:center}
 td{white-space:nowrap}
 td.wrapcell{white-space:normal}
 .cellwrap{position:relative;display:block}
 .cellwrap input{padding-right:20px}
 .xpand{position:absolute;right:2px;top:2px;background:#0c0e12;border:1px solid var(--line);
   color:var(--accent);border-radius:4px;font-size:11px;line-height:1;padding:2px 4px;cursor:pointer}
 .full{display:none;margin-top:3px;padding:5px 7px;background:#0c0e12;border:1px solid var(--line);
   border-radius:6px;font-size:13px;white-space:pre-wrap;word-break:break-word;color:var(--fg)}
 tr.unconf td{box-shadow:inset 4px 0 0 var(--accent);background:#1a160d}
 .dcol{display:none}
 #chaintbl.showdepth .dcol{display:inline-flex;align-items:center;gap:4px}
 #chaintbl.showdepth .dcol select{max-width:150px}
 .lcard{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 12px;margin:0 0 10px}
 .lcard.drag{opacity:.45}
 .lcard.over{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
 .lhdr{display:flex;align-items:flex-start;gap:10px}
 .grip{cursor:grab;color:var(--muted);font-size:18px;line-height:1.4;user-select:none}
 .lnum{color:var(--accent);font-weight:700;background:#0c0e12;border:1px solid var(--line);
   border-radius:6px;padding:4px 10px;min-width:32px;text-align:center}
 .htfields{flex:1;display:grid;grid-template-columns:auto 1fr;gap:5px 8px;align-items:center}
 .htfields>label{margin:0;color:var(--muted);font-size:12px}
 .htfields input{width:100%;background:#0c0e12;color:var(--fg);border:1px solid var(--line);
   border-radius:6px;padding:6px 8px;font:inherit;font-size:14px}
 .rline{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:5px 0;padding:5px 6px;border-radius:6px}
 .rline.unconf{box-shadow:inset 3px 0 0 var(--accent);background:#1a160d}
 .loclist{position:fixed;z-index:9600;max-height:320px;max-width:520px;overflow:auto;
  background:var(--card);border:1px solid var(--line);border-radius:6px;padding:2px 0;
  box-shadow:0 4px 14px rgba(0,0,0,.35)}
 .loclist[hidden]{display:none}
 .lochead{padding:4px 10px 2px;font-size:11px;font-weight:700;letter-spacing:.08em;color:var(--accent)}
 .locgap{height:10px}
 .locnone{padding:2px 10px 4px;font-size:12px;color:var(--muted);font-style:italic}
 .locopt{padding:4px 10px;cursor:pointer}
 .locopt:hover,.locopt.locact{background:rgba(255,255,255,.08)}
 .locsub{padding:4px 10px 2px 16px;font-size:12px;font-weight:600;color:var(--muted)}
 .locopt.locdone{color:var(--muted);opacity:.65}
 input.unmatched,.htfields input.unmatched,.rline input.unmatched{border-color:#e0a030;
   background:#2a1f08;text-decoration:underline wavy #e0a030}
 #terrainSegs .tunconf{box-shadow:0 0 0 2px var(--accent);background:#1a160d}
 .mic{background:none;border:1px solid var(--line);border-radius:6px;color:var(--muted);
   cursor:pointer;padding:3px 6px;font-size:13px;line-height:1}
 .mic.on,#hfBtn.on,#recBtn.on{border-color:#e05050;color:#e05050}
 .htfields .fieldmic{display:flex;gap:4px;align-items:center}
 .lbal{display:inline-flex;gap:5px;align-items:center;margin:0}
 .lcard.lbalanced{border-color:#3a7a4a}
 .rline input{background:#0c0e12;color:var(--fg);border:1px solid var(--line);border-radius:6px;
   padding:5px 7px;font:inherit;font-size:13px}
 .rline .rem{flex:1;min-width:200px}
 .rline .dz{width:88px}
 .lfoot{display:flex;justify-content:space-between;align-items:center;margin-top:6px;gap:8px;flex-wrap:wrap}
 .chainlayout{display:flex;gap:12px;align-items:flex-start}
 .rail{flex:0 0 148px;position:sticky;top:52px;display:flex;flex-direction:column;gap:6px;
   max-height:82vh;overflow:auto;padding-right:2px}
 #chaintbl.chain{flex:1;min-width:0}
 .railitem{display:flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--line);
   border-radius:8px;padding:6px 8px;cursor:grab;font-size:12px}
 .railitem:hover{border-color:var(--accent)}
 .railitem.drag{opacity:.45}
 .railitem.over{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
 .rnum{color:var(--accent);font-weight:700;min-width:16px;text-align:center}
 .rhead{color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
 .covered{margin:5px 0 2px;line-height:1.9}
 .cchip{display:inline-block;background:#0c0e12;border:1px solid var(--line);border-radius:999px;
   padding:1px 8px;margin:0 3px 3px 0;font-size:12px;color:var(--muted)}
 li.sdrag{cursor:grab}
 li.sdrag:hover{color:var(--accent)}
 li.mrrow{display:flex;align-items:center;gap:8px;margin:4px 0;padding:3px 4px;border-radius:6px}
 li.mrrow.drag{opacity:.45}
 li.mrrow.over{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
 .mrhandle{cursor:grab;color:var(--muted);font-size:15px;line-height:1;user-select:none}
 .mrname{flex:0 0 240px;max-width:52%;background:#0c0e12;color:var(--fg);border:1px solid var(--line);
   border-radius:6px;padding:5px 7px;font:inherit;font-size:13px}
 .mrname:focus{border-color:var(--accent);outline:none}
 .btn.saved,.ghost.saved{background:var(--ok);color:#0c0e12;border-color:var(--ok)}
 @keyframes savedpulse{0%{box-shadow:0 0 0 2px var(--ok)}100%{box-shadow:0 0 0 2px transparent}}
 .savedflash{animation:savedpulse 1s ease-out}
 @media(max-width:720px){.chainlayout{flex-direction:column}.rail{flex-direction:row;flex-wrap:wrap;
   position:static;max-height:none;flex-basis:auto}}
</style>
"""

_NARR_JS = """
<script>
function stat(t){document.getElementById('stat').textContent=t}
async function post(p,b){const r=await fetch(p,{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});return r.json()}
function showSaved(label){const el=document.getElementById('notesSaved');
 if(el&&label)el.textContent='Last saved: '+label}
async function saveNotes(){const r=await post('/test/__TID__/notes',
 {notes:document.getElementById('notes').value});showSaved(r.saved_label);stat('Notes saved.')}
async function generate(){stat('Generating\\u2026');
 const r=await post('/test/__TID__/generate',{notes:document.getElementById('notes').value});
 document.getElementById('narr').value=r.narrative||('['+(r.error||'error')+']');
 showSaved(r.saved_label);
 stat(r.error?('Error: '+r.error):((r.warnings&&r.warnings.length)?
  ('Check before sending: '+r.warnings.join(' ')):'Generated \\u2014 review, edit, then Save.'))}
async function saveNarr(){await post('/test/__TID__/narrative',
 {narrative:document.getElementById('narr').value});stat('Narrative saved.')}
async function vgen(){stat('Generating script\\u2026');
 const r=await post('/test/__TID__/video-generate',{notes:document.getElementById('notes').value});
 document.getElementById('vscript').value=r.script||('['+(r.error||'error')+']');
 stat(r.error?('Error: '+r.error):((r.warnings&&r.warnings.length)?
  ('Check before sending: '+r.warnings.join(' ')):'Script generated \\u2014 edit, then Save or Make audio.'))}
async function vsave(){await post('/test/__TID__/video-script',
 {script:document.getElementById('vscript').value});stat('Script saved.')}
async function vaudio(){stat('Rendering audio in your voice\\u2026 (~10-30s)');await vsave();
 const r=await post('/test/__TID__/audio',{});
 if(r.error){stat('Error: '+r.error);return}
 document.getElementById('audiobox').innerHTML=
  '<audio controls src=\\''+r.url+'\\'></audio> &nbsp; <a href=\\''+r.url+'\\' download>Download mp3</a>';
 stat('Audio ready.')}
</script>"""


def _bar(client_name="", client_email=""):
    """The sticky top bar. Glen, 2026-09-16: show the client beside the page name
    "so it is always visible as I scroll". The bar is already sticky, so naming the
    client here is what keeps it on screen through a long authoring page.

    Later the same day: "show a small version of the client's image to the right of
    their name (when available)". The photo comes from the deployed console's
    /client-photo/<email>, which is console-gated and 404s when there is none, so
    onerror removes the element and the bar closes up. "When available" is therefore
    handled by the server, not by asking here first: this page is built as a string
    with no network of its own.
    """
    who = (client_name or "").strip()
    who_html = f"<span class=opclient>{_e(who)}</span>" if who else ""
    mail = (client_email or "").strip().lower()
    # No name means no avatar: a floating portrait with nothing to label it is worse
    # than none, and the bar already reads as a page header rather than a client one.
    if who and mail:
        who_html += (f"<img class=opavatar alt='' loading=lazy "
                     f"src='/client-photo/{_q(mail, safe='')}?name={_q(who, safe='')}' "
                     f"onerror='this.remove()'>")
    return ("<nav class=opbar><span class=opbrand>GLEN <b>&middot;</b> OPS</span>"
            "<span class=opsub>Biofield Intake</span>" + who_html + "<span class=opspacer></span>"
            "<a class=optab href='/'>All tests</a>"
            f"<a class=optab id=opconsole href='{CONSOLE_BASE}/console'>&larr; Console</a></nav>")


# "← Console" returns to the console page the launcher was opened from. The launcher
# passes it as ?back=<path>; it is kept for the tab and only ever a /console path on
# CONSOLE_BASE, so the button cannot be pointed at another site.
_BACK_JS = ("<script>(function(){var a=document.getElementById('opconsole');if(!a)return;"
            "var ok=function(p){return typeof p==='string'&&/^\\/console(\\/|\\?|$)/.test(p)"
            "&&p.indexOf('//')<0&&p.indexOf('\\\\')<0;};var p='';"
            "try{var q=new URLSearchParams(location.search).get('back');"
            "if(ok(q))sessionStorage.setItem('opConsoleBack',q);"
            "p=sessionStorage.getItem('opConsoleBack')||'';}catch(e){}"
            "if(ok(p))a.href=" + json.dumps(CONSOLE_BASE) + "+p;})();</script>")


# The client's records: findings to review, then the approved ones with their source.
# Filled by the page itself, so the summary renders even when Gmail is slow.
_RECORDS_HTML = ("<style>.records{margin-top:14px;padding:10px 12px;border:1px dashed var(--line);"
    "border-radius:9px}.records h4{margin:0 0 6px;font-size:13px}.records .rf{display:grid;"
    "grid-template-columns:minmax(0,1fr) auto;gap:4px 10px;padding:6px 0;border-top:1px solid var(--line)}"
    ".records .rf:first-of-type{border-top:0}.records .src{font-size:11px;color:var(--muted)}"
    ".records .kind{font-size:11px;font-weight:700;color:var(--muted);margin-right:6px}"
    ".records .rf input{width:100%;margin:3px 0 0;padding:5px}.records .acts{display:flex;gap:5px;align-items:start}"
    ".records .btn{font-size:11px;padding:3px 8px}</style>"
    "<div id=recordFindings class=records><div class=food>Checking the client's records…</div></div>"
    "<script>(function(){"
    "var m=location.pathname.match(/^\\/author\\/(a[0-9]+)/);if(!m)return;var base='/author/'+m[1]+'/records';"
    "var box=document.getElementById('recordFindings');var reading=false;"
    # Escapes quotes too: the wording sits inside value="..." (review round 2).
    "function esc(s){return (s==null?'':String(s)).replace(/&/g,'&amp;').replace(/</g,'&lt;')"
    ".replace(/>/g,'&gt;').replace(/\"/g,'&quot;').replace(/'/g,'&#39;')}"
    # Glen, 2026-11-04: a finding from pasted notes says so, with the day it was pasted.
    "function src(f){if(f.pasted)return 'From pasted notes &middot; added '+esc(f.added);"
    "return esc(f.filename)+(f.page?', page '+f.page:'')+' &middot; email '+esc(f.email_date)"
    "+(f.subject?' &ldquo;'+esc(f.subject)+'&rdquo;':'')+(f.date?' &middot; dated '+esc(f.date):'')}"
    "function render(j,note){if(!j.ok){box.innerHTML='<div class=food>'+esc(j.error||'Records unavailable')+'</div>';return}"
    "var h='';if(j.held)h+='<div class=food>Records were not read: E4L shows more than one person on this address.</div>';"
    "var p='';if(j.pending.length){var np=j.pending.filter(function(f){return f.pasted}).length;"
    "p+='<div class=proposal-head><b>Proposed from '+(np===j.pending.length?'pasted notes':np?'records and pasted notes':'records')+'</b>'"
    "+'<span>Check each against the record. Edit the wording before you add it.</span></div>';"
    "j.pending.forEach(function(f){p+='<div class=\"proposal-row rf\" data-id='+f.id+'><div><span class=kind>'+esc(f.kind_label)+'</span>'"
    "+'<input value=\"'+esc(f.text)+'\" aria-label=\"Finding wording\"><div class=proposal-evidence>'+src(f)+'</div></div>'"
    "+'<div class=proposal-actions><button class=btn data-d=approve>Add</button><button class=\"btn ghost\" data-d=reject>Not relevant</button></div></div>'})}"
    "var pbox=document.getElementById('recordProposals');if(pbox){pbox.innerHTML=p}else{h+=p}"
    "if(j.approved.length){h+='<h4>From records</h4>';j.approved.forEach(function(f){h+='<div class=rf><div><span class=kind>'"
    "+esc(f.kind_label)+'</span>'+esc(f.text)+'<div class=src>'+src(f)+'</div></div>'"
    "+'<div class=acts><button class=\"btn ghost\" data-d=withdraw data-id='+f.id+'>Withdraw</button></div></div>'})}"
    "if(j.unread)h+='<div class=food>'+(reading?'Reading '+j.unread+' record(s)… OCR can take a minute.':j.unread+' record(s) not read yet.')+'</div>';"
    "if(j.failed&&j.failed.length)h+='<div class=food>Could not be read: '+j.failed.map(esc).join(', ')"
    "+' <button class=\"btn ghost\" data-retry=1>Retry</button></div>';"
    "if(j.notes&&j.notes.length)h+='<div class=food>'+j.notes.map(esc).join('<br>')+'</div>';"
    "if(note)h+='<div class=food>'+esc(note)+'</div>';"
    "if(!h)h='<div class=food>'+(j.read_count?j.read_count+' record(s) read; no findings in them.':'No clinical records in this client&rsquo;s email.')+'</div>';box.innerHTML=h}"
    "async function load(note){try{var j=await (await fetch(base,{cache:'no-store'})).json();render(j,note);return j}"
    "catch(e){render({ok:false,error:'Records unavailable'});return null}}"
    "async function readAll(){var j=await load();var rounds=0;"
    "while(j&&j.ok&&j.unread&&j.reader&&!j.held&&rounds<5){reading=true;render(j);rounds++;"
    "var r=await call(base+'/read');reading=false;"
    "var n=!r.ok?r.error:r.busy?'Already being read in another tab.':r.not_fetched?r.not_fetched+' record(s) could not be fetched from Gmail; they are tried again next time.':'';"
    "j=await load(n);if(!r.ok||!r.read)break}}"
    "async function call(url,body){try{return await (await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},"
    "body:JSON.stringify(body||{})})).json()}catch(e){return {ok:false,error:'The server did not answer. Nothing was changed.'}}}"
    "async function onClick(ev){"
    "if(ev.target.closest('button[data-retry]')){await call(base+'/retry');readAll();return}"
    "var b=ev.target.closest('button[data-d]');if(!b)return;"
    "var row=b.closest('.rf'),d=b.dataset.d,id=b.dataset.id||row.dataset.id,inp=row.querySelector('input');b.disabled=true;"
    "var r=await call(base+'/'+id,{decision:d,text:inp?inp.value:''});b.disabled=false;"
    "if(r.ok&&d!=='reject'&&/Diagnosis/.test(row.textContent)){location.reload();return}load(r.ok?'':r.error)}"
    "box.addEventListener('click',onClick);var pb=document.getElementById('recordProposals');if(pb)pb.addEventListener('click',onClick);"
    "if(typeof window!=='undefined')window.refreshRecords=load;readAll()})();</script>")

def _page(title, body, client_name="", client_email=""):
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{_e(title)}</title>{_STYLE}</head>"
            f"<body>{_bar(client_name, client_email)}{_BACK_JS}<div class=wrap>{body}</div></body></html>")


# The Match pillar's four steps (mirrors prod static/op-nav.js — kept in sync by hand since
# these local :8011 pages deliberately don't load the prod nav bundle).
_WF_TABS = (
    ("biofield", "Biofield", "biofield-portal"),
    ("reveals", "Reveals", "biofield-reveals"),
    ("intake", "Intake", "biofield-intake"),
    ("tags", "Tags", "clinical-tags"),
)


def _workflow_nav(active, client_email=""):
    """Match sub-tab strip (Biofield / Reveals / Intake / Tags) shared by both local pages
    (`/author/<id>` and `/clinical-tags`), so neither dead-ends at Console -> Overview.
    Each tab links to the deployed console page, carrying the console key so the link lands
    authed; `active` (one of the ids in _WF_TABS) highlights the current page.

    When `client_email` is given (Intake page only), also renders a "Mark consult-ready"
    button that deep-links to Biofield with the client pre-selected -- the prod
    console-biofield-portal.html page already reads `?email=` on load and pre-fills it.
    Blank CONSOLE_SECRET renders links without `?key=` rather than crashing; blank
    client_email simply omits the button.
    """
    base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
    secret = os.environ.get("CONSOLE_SECRET", "")
    key_qs = f"?key={_q(secret)}" if secret else ""
    tabs = "".join(
        f"<a class=\"{'active' if tid == active else ''}\" "
        f"href=\"{_e(base + '/console/' + page + key_qs)}\">{label}</a>"
        for tid, label, page in _WF_TABS
    )
    # The formulation-map curator is a LOCAL :8011 page (not a prod console page), so it
    # links relatively — reachable from both this strip and the Reveals area.
    tabs += (f"<a class=\"{'active' if active == 'map' else ''}\" "
             f"href=\"/formulation-map{key_qs}\">Map</a>")
    # Same story for the canonical-pathway review queue: a LOCAL :8011 page,
    # because the ingredient corpus it edits lives in the vault, not on prod.
    tabs += (f"<a class=\"{'active' if active == 'pathway' else ''}\" "
             f"href=\"/pathway-review{key_qs}\">Pathways</a>")
    # And its sibling one axis over: condition -> canonical pathway, same LOCAL
    # :8011 page, same vault ingredients.db.
    tabs += (f"<a class=\"{'active' if active == 'condition' else ''}\" "
             f"href=\"/condition-pathway-review{key_qs}\">Conditions</a>")
    strip = f"<nav class=wfnav>{tabs}</nav>"
    client_email = (client_email or "").strip()
    if not client_email:
        return strip
    href = f"{base}/console/biofield-portal?email={_q(client_email)}"
    if secret:
        href += f"&key={_q(secret)}"
    action = f"<div class=wfaction><a class=btn href=\"{_e(href)}\">Mark consult-ready &rarr;</a></div>"
    return strip + action


def _client_tabs(active, tid, email=""):
    """Per-client sub-nav connecting THIS client's local pages (Edit / Report /
    Invoice / Portal) so you never dead-end back at the test list. `active` is one
    of edit|report|invoice|portal. Portal opens the operator biofield-portal view
    for the client, key-carried like the other local->prod links."""
    tid_s = _e(str(tid or ""))
    base = os.environ.get("PUBLIC_BASE_URL", "https://illtowell.com").rstrip("/")
    secret = os.environ.get("CONSOLE_SECRET", "")
    email = (email or "").strip()
    portal = "/author/" + tid_s + "/view-portal"
    editor = base + "/console/biofield-portal"
    q = ([("email=" + _q(email))] if email else []) + ([("key=" + _q(secret))] if secret else [])
    if q:
        editor += "?" + "&".join(q)
    items = (("edit", "Edit", "/author/" + tid_s),
             ("report", "Report", "/test/" + tid_s),
             ("invoice", "Invoice", "/author/" + tid_s + "/invoice-view"),
             ("portal", "View Client Portal", portal),
             ("portal-edit", "Edit Portal", editor))
    tabs = "".join(
        f"<a class=\"{'active' if k == active else ''}\" href=\"{_e(url)}\">{lbl}</a>"
        for k, lbl, url in items)
    return f"<nav class=wfnav>{tabs}</nav>"


def _invoice_options_ref(fee_state):
    """Secondary reference card on the Invoice page: the client-facing options &
    pricing trio (analysis price data-sourced from fee_state — courtesy if set),
    so the operator sees what the client sees. Decision #3 (light yes, secondary)."""
    from dashboard.biofield_fee import cents_to_dollars
    courtesy = fee_state.get("courtesy_cents")
    analysis = cents_to_dollars((courtesy if courtesy is not None else fee_state.get("standard_cents")) or 0)
    value = cents_to_dollars(fee_state.get("value_cents") or 0)
    tag = " (this client's courtesy)" if courtesy is not None else ""
    return (
        "<div class=card style='margin-top:14px;opacity:.92'>"
        "<h2 style='font-size:15px'>Client options &amp; pricing <span class=food>(what the client sees)</span></h2>"
        "<p class=food>1. Biofield Analysis &amp; remedies — included with their scan; remedies from about $70 (30-day supply).</p>"
        "<p class=food>2. Personal Causal Biofield Analysis with Dr. Glen — <b>$" + analysis + "</b> (a $" + value + " value)" + tag + ". Reply to arrange.</p>"
        "<p class=food>3. No subscription.</p></div>")


def render_invoice_page(report, fee_state):
    """Standalone Invoice page (its own client tab): the fee/invoice panel with
    create/view/edit/print, under the per-client tab strip, plus a secondary
    client-options reference card."""
    c = report.get("client") or {}
    name = _e(c.get("name") or "(unknown)")
    tid = _e(str(report.get("test_id") or ""))
    handoff = (
        "<div class=card style='margin-top:14px'>"
        "<h2 style='font-size:15px'>Add Recommended Products</h2>"
        "<p class=food>One click saves the authored analysis to "
        "the client's portal as a draft (correctly formatted, never stale reveal content), "
        "and the invoice is built from these remedies plus the Biofield Analysis fee as a "
        "proposed order. Either practitioner can review and publish both from the console &mdash; nothing is "
        "charged or emailed yet.</p>"
        "<button class=btn id=handoffbtn onclick=handoffToRae()>Add Recommended Products &rarr;</button>"
        " <span id=handoffstat class=food></span></div>"
        "<script>"
        "function orderToken(kind){if(!window.__ORDER_TOKEN_BASE){"
        "try{window.__ORDER_TOKEN_BASE=crypto.randomUUID()}"
        "catch(e){window.__ORDER_TOKEN_BASE='a-'+Date.now()+'-'+Math.random().toString(36).slice(2)}}"
        "return window.__ORDER_TOKEN_BASE+':'+kind}"
        "function handoffToRae(){var b=document.getElementById('handoffbtn');"
        "var s=document.getElementById('handoffstat');b.disabled=true;s.textContent=' staging...';"
        "fetch(location.pathname.replace(/\\/$/,'').replace(/\\/invoice-view$/,'')+'/handoff',"
        "{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({idempotency_key:orderToken('handoff')})})"
        ".then(r=>r.json()).then(function(j){b.disabled=false;"
        "if(j.ok){b.textContent='Products added \\u2713';var iv=j.invoice||{};"
        "var nr=j.remedy_count,nl=j.layer_count;"
        "var m=' '+nr+(nr===1?' remedy':' remedies')+' pushed on '+nl+(nl===1?' layer':' layers');"
        "if(iv.ok){m+=' \\u2014 invoice created (order #'+iv.order_id+(iv.total_dollars?', $'+iv.total_dollars:'')+')';"
        "if(iv.already_paid){m+=' (remedies only \\u2014 analysis already paid)';}"
        "if((iv.skipped||[]).length){m+=' \\u2014 '+iv.skipped.length+' remedy(ies) not on catalog, add manually';}}"
        "else if(iv.already_paid){m+=' \\u2014 no invoice created (Biofield Analysis already paid, order #'+iv.order_id+')';}"
        "else{m+=' \\u2014 analysis only ('+(iv.error||'no invoice')+')';}"
        "m+='. The invoice and portal draft are ready to review.';"
        # What the Biofield Analysis's section buttons left off the invoice (2026-10-19).
        "if(iv.warning){m+=' '+iv.warning;}s.textContent=m;}"
        "else{s.textContent=' '+(j.error||'Handoff failed.');}})"
        ".catch(function(){b.disabled=false;s.textContent=' Could not reach the app.';});}</script>")
    body = (_client_tabs("invoice", report.get("test_id") or "", c.get("email") or "")
            + f"<p><a href='/'>&larr; All tests</a> &nbsp;&middot;&nbsp; "
            f"<a href='/author/{tid}'>&larr; Edit</a></p>"
            + f"<h1>Invoice &mdash; {name}</h1>"
            + render_fee_panel(fee_state)
            + handoff
            + _invoice_options_ref(fee_state))
    return _page(f"Invoice — {c.get('name') or ''}", body)


# Glen, 2026-10-09: when several FileMaker clients share one email, show their photos
# here to choose from, never on a client surface. The pick is saved for this person.
_PHOTO_PICK_JS = """<script>
async function loadPhotoPicks(tid, email, name, boxId, imgId){
  var box=document.getElementById(boxId); if(!box) return; box.textContent='';
  if(!email) return;
  var j; try{ j=await (await fetch('/client-photo-candidates/'+encodeURIComponent(email)
    +'?name='+encodeURIComponent(name||''))).json(); }catch(e){ return; }
  if(!j||!j.shared) return;
  var head=document.createElement('div'); head.className='food';
  head.textContent = j.count+' FileMaker clients share this email. ' + (!j.person
    ? 'The intake name matches none of them exactly, so no photo shows. Fix the name to pick one.'
    : (j.candidates.length ? 'Pick this client\u2019s photo:' : 'No photo is on file for any of them.'));
  box.appendChild(head);
  if(!j.person) return;
  j.candidates.forEach(function(c){
    var w=document.createElement('div'); w.style.cssText='display:inline-block;margin:6px 8px 0 0;text-align:center;vertical-align:top';
    var im=document.createElement('img'); im.src=c.url; im.alt='';
    im.style.cssText='width:72px;height:72px;object-fit:cover;border-radius:8px;display:block;margin:0 auto 4px';
    var b=document.createElement('button'); b.className='btn ghost'; b.textContent='Use '+c.label;
    b.onclick=async function(){
      b.disabled=true;
      var r; try{ r=await (await fetch('/test/'+tid+'/photo-pick',{method:'POST',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({key:c.key,name:name||''})})).json(); }
      catch(e){ r={ok:false,error:String(e)}; }
      b.disabled=false;
      if(!r.ok){ head.textContent='Error: '+(r.error||'failed'); return; }
      var img=document.getElementById(imgId);
      if(img){ img.src='/client-photo/'+encodeURIComponent(email)+'?name='+encodeURIComponent(name||'')
        +'&t='+Date.now(); img.style.display='block'; }
      head.textContent = r.prod_pushed ? 'Saved for this client.' : 'Saved locally (prod push pending).';
    };
    w.appendChild(im); w.appendChild(b); box.appendChild(w);
  });
}
</script>"""


# Glen, 2026-11-04 (primary tab, while adding Marvin Fox's photo): "Put that button on the
# intake page as well." The same upload as the Report tab's photobox, shown only when the
# test has a client email, as there. The upload route files the photo under the test's
# SAVED email and name, so the page sends what its fields show and the route refuses an
# unsaved edit. It never saves the header itself: that save can raise an invoice.
_AUTHOR_PHOTO_JS = """<script>
var _authorPhotoBusy=false;
async function uploadAuthorPhoto(tid){
  var f=document.getElementById('authorphotofile');
  var stat=document.getElementById('authorphotostat');
  // Capture the file and the fields at entry, so a second pick cannot change what this
  // upload sends (review round 2).
  var file=f&&f.files&&f.files[0]; if(f)f.value='';
  if(!file)return;
  if(_authorPhotoBusy){stat.textContent='An upload is already running.';return}
  var email=(((document.getElementById('h_email')||{}).value)||'').trim();
  var name=(((document.getElementById('h_name')||{}).value)||'').trim();
  if(!email){stat.textContent='Add the client\u2019s email first.';return}
  _authorPhotoBusy=true; stat.textContent='Uploading\u2026';
  try{
    var fd=new FormData(); fd.append('photo', file);
    fd.append('expect_email', email); fd.append('expect_name', name);
    var j; try{ j=await (await fetch('/test/'+tid+'/photo',{method:'POST',body:fd})).json(); }
    catch(e){
      // The route may have saved it before the answer was lost (review round 2).
      stat.textContent='No answer from the server, so the photo may or may not have saved. '
        +'Reload the page and check the photo before uploading again.';
      return;
    }
    if(!j||!j.ok){ stat.textContent='Error: '+((j&&j.error)||'failed'); return; }
    var saved = j.prod_pushed ? 'Saved' : 'Saved locally (prod push pending)';
    var nowE=(((document.getElementById('h_email')||{}).value)||'').trim();
    var nowN=(((document.getElementById('h_name')||{}).value)||'').trim();
    if(nowE.toLowerCase()!==email.toLowerCase()||nowN!==name){
      // The header changed during the upload: say whose photo it was, and show only the
      // photo of the client now in the header (review round 2).
      stat.textContent=saved+' for '+(name||email)+'. The header now shows someone else.';
    } else {
      stat.textContent=saved+'.';
      var img=document.getElementById('authorclientphoto');
      if(img){ img.src='/client-photo/'+encodeURIComponent(j.email||email)+'?name='
        +encodeURIComponent(name)+'&t='+Date.now(); img.style.display='block'; }
    }
    // The upload is done. A display refresh that fails must not read as a failed upload.
    if(window.refreshHeaderPhoto){ try{ await window.refreshHeaderPhoto(); }catch(e){} }
  } finally { _authorPhotoBusy=false; }
}
</script>"""


def _author_photo_upload(tid, photo_email):
    """The intake page's Upload photo button. Empty when the test has no client email."""
    if not (photo_email or "").strip():
        return ""
    return ("<div class=btnrow style='margin:6px 0 4px'>"
            "<label class=btn style='cursor:pointer;display:inline-block'>Upload photo"
            "<input id=authorphotofile type=file accept='image/*' style='display:none' "
            f"onchange=\"uploadAuthorPhoto('{tid}')\"></label>"
            "<span id=authorphotostat class=food></span></div>" + _AUTHOR_PHOTO_JS)


_PHOTO_JS = """<script>
async function uploadPhoto(tid, eq, nq){
  var f=document.getElementById('photofile');
  if(!f||!f.files||!f.files[0])return;
  var stat=document.getElementById('photostat'); stat.textContent='Uploading\\u2026';
  var fd=new FormData(); fd.append('photo', f.files[0]);
  try{
    var r=await fetch('/test/'+tid+'/photo',{method:'POST',body:fd});
    var j=await r.json();
    if(j.ok){
      var img=document.getElementById('clientphoto');
      img.src='/client-photo/'+eq+'?name='+nq+'&t='+Date.now(); img.style.display='block';
      stat.textContent = j.prod_pushed ? 'Saved.' : 'Saved locally (prod push pending).';
    } else { stat.textContent='Error: '+(j.error||'failed'); }
  }catch(e){ stat.textContent='Error: '+e; }
}
</script>"""


def _plan_print_choice(tid):
    """Glen, 2026-10-19: the Plan splits into four stand-alone reports, Diet, Healing
    Tools, Ingredients and Remedy Sources. Their section buttons, print ticks and the
    Singly / Grouped switch are on the Reports page."""
    return (f" &nbsp;·&nbsp; <a href='/test/{tid}/reports' target='_blank'>Reports</a>"
            f" &nbsp;·&nbsp; <a href='/test/{tid}/overview' target='_blank'>Overview</a>")


def render_report_html(report, notes="", narrative="", video_script="", stresses=None,
                       notes_updated="", courtesy_cents=None):
    c = report.get("client") or {}
    name = _e(c.get("name") or "(unknown)")
    email = _e(c.get("email") or "")
    date = _e(report.get("date") or "")
    head = (_client_tabs("report", report.get("test_id") or "", c.get("email") or "")
            + f"<p><a href='/'>&larr; All tests</a></p>"
            f"<h1>{name}</h1>"
            f"<p class=sub>{email} &nbsp;&middot;&nbsp; {date} "
            f"&nbsp;&middot;&nbsp; test {_e(report.get('test_id') or '')}</p>")
    import urllib.parse as _up
    _email_raw = (c.get("email") or "").strip()
    if _email_raw:
        _eq = _up.quote(_email_raw, safe="")
        _nq = _up.quote((c.get("name") or "").strip(), safe="")
        _tidp = _e(report.get("test_id") or "")
        head += (
            "<div class=photobox style='display:flex;gap:14px;align-items:flex-start;margin:4px 0 16px'>"
            "<img id=clientphoto alt='' "
            "style='width:180px;height:180px;object-fit:cover;border-radius:10px;"
            "border:1px solid var(--line);background:#0c0e12;display:block' "
            f"src='/client-photo/{_eq}?name={_nq}' onerror=\"this.style.display='none'\">"
            "<div><label class=btn style='cursor:pointer;display:inline-block'>Upload photo"
            f"<input id=photofile type=file accept='image/*' style='display:none' "
            f"onchange=\"uploadPhoto('{_tidp}','{_eq}','{_nq}')\"></label>"
            "<div id=photostat class=food style='margin-top:6px'></div>"
            "<div id=photopicks></div></div></div>"
            + _PHOTO_JS + _PHOTO_PICK_JS
            + f"<script>loadPhotoPicks('{_tidp}',decodeURIComponent('{_eq}'),"
              f"decodeURIComponent('{_nq}'),'photopicks','clientphoto')</script>")
    tid_link = _e(report.get("test_id") or "")
    head += (f'<p class=sub><a href="/test/{tid_link}/report" target="_blank">Open clean report</a>'
             f' &nbsp;·&nbsp; <a class=print-report href="/test/{tid_link}/report.pdf" target="_blank">Print/Download PDF</a>'
             + _plan_print_choice(tid_link) + '</p>'
             # Glen, 2026-10-22: the same publish at the top too. It runs the bottom
             # button's function, prompt and checks; only its status line is its own.
             + "<div class=btnrow id=publish><button class=btn onclick=\"publishPortal('portal-url-top')\">"
               "Publish to portal</button><span id=portal-url-top></span></div>")

    # Causal chain table (grouped by layer, matching the editor's cards)
    chain = ("<h2>Causal Chain Report</h2>"
             + render_chain_table(report.get("layers") or [], with_depth_badge=True))

    # Schedule grid. Authored reports carry source row ids, making the slots
    # editable; imported FileMaker reports remain read-only.
    sched = report.get("schedule") or {}
    entries = sched.get("entries") or []
    placed = [e for e in entries if not e.get("as_directed")]
    editable = any(e.get("source_rids") for e in entries)

    def remedy_chip(e, occurrence=0):
        rids = ",".join(str(r) for r in (e.get("source_rids") or []))
        drag = (f' draggable="true" data-rids="{_e(rids)}" data-occ="{occurrence}" '
                'ondragstart="schedDragStart(event)" ondragend="schedDragEnd(event)"'
                if rids else "")
        return (f'<span class="sched-remedy"{drag}>{_e(e.get("name") or "")} '
                f'<span class=food>({_e(e.get("per_slot") or e.get("dosage") or "")}'
                + (f", {_e(e.get('food'))}" if e.get("food") else "")
                + ")</span></span>")

    srows = ""
    for slot in sched.get("slots") or []:
        here = [e for e in placed if slot in (e.get("slots") or [])]
        if not here and not editable:
            continue
        cells = "".join(remedy_chip(e, (e.get("slots") or []).index(slot)) for e in here)
        drop = (f' class="sched-drop" data-slot="{_e(slot)}" '
                'ondragover="schedDragOver(event)" ondragleave="schedDragLeave(event)" '
                'ondrop="schedDrop(event)"' if editable else "")
        srows += f"<tr><td class=slot>{_e(slot)}</td><td{drop}>{cells}</td></tr>"
    asdir = [e for e in entries if e.get("as_directed")]
    if asdir:
        from dashboard.biofield_schedule import AS_GUIDED, guided_dose
        srows += (f"<tr><td class=slot>{AS_GUIDED}</td><td>"
                  + "".join(remedy_chip(dict(e, per_slot=guided_dose(e), food=""), 0)
                            for e in asdir) + "</td></tr>")
    schedule = ("<h2>Remedy Schedule</h2>"
                + ("<p class=sub>Drag a remedy to a different time slot. Changes save automatically.</p>"
                   if editable else "")
                + "<table><tr><th>When</th><th>Take</th></tr>" + srows + "</table>"
                + ("<div id=schedStat class=food></div>" if editable else "")
                + ("""<script>
var schedDragged=null;
function schedDragStart(e){schedDragged=e.currentTarget;e.currentTarget.classList.add('drag');
 e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',e.currentTarget.dataset.rids||'')}
function schedDragEnd(e){e.currentTarget.classList.remove('drag');
 document.querySelectorAll('.sched-drop.over').forEach(function(x){x.classList.remove('over')})}
function schedDragOver(e){e.preventDefault();e.currentTarget.classList.add('over');
 e.dataTransfer.dropEffect='move'}
function schedDragLeave(e){e.currentTarget.classList.remove('over')}
async function schedDrop(e){e.preventDefault();var zone=e.currentTarget;zone.classList.remove('over');
 if(!schedDragged)return;var rids=(schedDragged.dataset.rids||'').split(',').filter(Boolean);
 var stat=document.getElementById('schedStat');stat.textContent='Saving schedule…';
 var peers=Array.from(document.querySelectorAll('.sched-remedy')).filter(function(x){
  return x.dataset.rids===schedDragged.dataset.rids});
 var slots=peers.sort(function(a,b){return Number(a.dataset.occ)-Number(b.dataset.occ)}).map(function(x){
  return x===schedDragged?zone.dataset.slot:x.closest('.sched-drop').dataset.slot});
 try{for(var i=0;i<rids.length;i++){var r=await fetch('/author/__TID__/row/'+rids[i],{
  method:'POST',headers:{'Content-Type':'application/json'},
  body:JSON.stringify({schedule_slots:slots})});if(!r.ok)throw new Error('save failed')}
  zone.appendChild(schedDragged);stat.textContent='Schedule saved.'}
 catch(err){stat.textContent='Could not save schedule. Reload and try again.'}}
</script>""".replace("__TID__", _e(report.get("test_id") or "")) if editable else ""))

    # Narrative + verbal notes (Increment 2)
    tid = _e(report.get("test_id") or "")
    narr = (
        "<h2>Narrative</h2>"
        "<p class=sub>Add your verbal notes, then generate the warm narrative "
        "(a draft for your review).</p>"
        "<label for=notes>Verbal notes</label>"
        f"<textarea id=notes rows=4>{_e(notes)}</textarea>"
        f"<div id=notesSaved class=food>{('Last saved: ' + _e(fmt_saved_hst(notes_updated))) if notes_updated else ''}</div>"
        "<div class=btnrow>"
        "<button class=btn onclick=saveNotes()>Save notes</button>"
        "<button class=btn onclick=generate()>Generate narrative</button>"
        "<span id=stat class=food></span></div>"
        "<label for=narr>Narrative (editable draft)</label>"
        f"<textarea id=narr rows=16>{_e(narrative)}</textarea>"
        "<div class=btnrow><button class=btn onclick=saveNarr()>Save narrative</button></div>"
        + _NARR_JS.replace("__TID__", tid))

    # Walkthrough video — short spoken script + ElevenLabs audio (Increment 3)
    vid = (
        "<h2>Walkthrough video (your voice)</h2>"
        "<p class=sub>Generate a short spoken script, then render it as audio in your "
        "ElevenLabs voice.</p>"
        "<div class=btnrow>"
        "<button class=btn onclick=vgen()>Generate script</button>"
        "<button class=btn onclick=vsave()>Save script</button>"
        "<button class=btn onclick=vaudio()>Make audio</button></div>"
        f"<textarea id=vscript rows=6>{_e(video_script)}</textarea>"
        "<div id=audiobox class=btnrow></div>")

    # Portal publish — send to illtowell.com client portal
    portal_pub = (
        "<h2>Publish to portal</h2>"
        "<div class=btnrow>"
        "<button class=btn onclick=publishPortal()>Publish to portal</button>"
        "<span id=portal-url></span></div>"
        # Blank publishes at store prices (Glen, 2026-10-09: "It should publish to portal
        # when I leave the special pricing blank"). The box once asked for cents and
        # stopped silently on a blank or unreadable entry, so a report never published.
        # The whole entry is checked before anything is stripped: "1,50" and "5$0" once
        # read as $150 and $50 (review round 2). Commas only as thousands separators.
        # lastPrice follows each successful publish, so a second click on the same page
        # opens with the price just used (review, 2026-10-09).
        "<script>\nvar lastPrice='__PREV__';\n"
        "function courtesyCents(raw){\n"
        "  var t=String(raw).trim();\n"
        "  if(t==='')return 0;\n"
        "  if(!/^\\$?\\s*(\\d{1,3}(,\\d{3})+|\\d+)(\\.\\d{1,2})?$/.test(t))return null;\n"
        "  return Math.round(parseFloat(t.replace(/[$,\\s]/g,''))*100);\n"
        "}\n"
        "async function publishPortal(sid){\n"
        "  var el=document.getElementById(sid||'portal-url');\n"
        # The box opens with the price this report was last published at, so a blank
        # entry is a choice to clear it, never an accident (review round 1).
        "  var raw=prompt('__WARN__Courtesy price per bottle, in dollars (for example 50). "
        "Leave blank for store prices.',lastPrice);\n"
        "  if(raw===null){el.textContent='Publish cancelled.';return;}\n"
        "  var cents=courtesyCents(raw);\n"
        "  if(cents===null){el.textContent='Could not read \"'+raw+'\" as a price. "
        "Type dollars, like 50 or 50.00, or leave it blank. Nothing was published.';return;}\n"
        "  if(cents===0&&String(raw).trim()!==''){el.textContent='A $0 price is not supported here. "
        "Leave the box blank for store prices. Nothing was published.';return;}\n"
        "  if(cents>50000){el.textContent='$'+(cents/100).toFixed(2)+' per bottle looks like cents. "
        "Type dollars, like 50. Nothing was published.';return;}\n"
        "  var own=[];\n"
        # A remedy the store does not sell refuses the publish, since it is usually a
        # misspelling. Glen may confirm it as the client's own remedy, once per report:
        # it then shows on its layer with no buy button (Glen, 2026-10-13).
        "  for(var attempt=0;attempt<2;attempt++){\n"
        "  el.textContent='Publishing...';\n"
        "  var d;\n"
        "  try{var r=await fetch('/test/__TID__/publish-portal',{method:'POST',"
        "headers:{'Content-Type':'application/json'},body:JSON.stringify({special_price_cents:cents,own_remedies:own})});\n"
        "  d=await r.json();}catch(e){el.textContent='The result is unknown ('+e+'). "
        "Reload this page and check the client portal before publishing again.';return;}\n"
        "  if(d.unresolved&&d.unresolved.length&&attempt===0&&confirm("
        "'No product on sale in the store matches: '+d.unresolved.join(', ')+'.\\n\\n"
        "If one is misspelled or a retired product, press Cancel and fix it. "
        "Press OK if these are the client\\'s own remedies. "
        "They will show on the report with no buy button.')){own=d.unresolved;continue;}\n"
        "  break;}\n"
        "  if(d.ok){lastPrice=String(raw).trim();var ownNote=(d.own_remedies&&d.own_remedies.length)?' Shown with no buy button: '+d.own_remedies.join(', ')+'.':'';"
        "if(d.url){el.innerHTML='<a href=\"'+d.url+'\" target=\"_blank\">'+d.url+'</a> (copy into her email)';if(ownNote)el.appendChild(document.createTextNode(ownNote));}else{el.textContent=(d.note||'Portal updated — previously shared link still works.')+ownNote;}}\n"
        "  else if(d.unresolved){el.textContent='Not published. No product on sale in the store matches: '+d.unresolved.join(', ')+'. Fix the name, or publish again and confirm it as the client\\'s own remedy.';}\n"
        "  else{el.textContent='Error: '+(d.error||'publish failed');}\n"
        "}\n</script>"
    ).replace("__TID__", tid).replace(
        "__PREV__", f"{int(courtesy_cents) / 100:.2f}"
        if isinstance(courtesy_cents, int) and courtesy_cents > 0 else ""
    ).replace(
        # The last price could not be read: say so, so a blank is never taken for "none".
        "__WARN__", "The last published price could not be read. "
        if courtesy_cents == "unknown" else "")

    stresses_section = ""
    if stresses is not None:
        bal = stresses.get("balanced") or []
        if bal:
            items = "".join(
                f"<li>{_code_html(s)}{_e(s.get('label') or '')} "
                f"<span class=food>&mdash; {_e(s.get('balanced_by') or '')}</span></li>"
                for s in bal)
            stresses_section = ("<h2>Stresses balanced</h2>"
                                f"<ul style='margin:4px 0;padding-left:20px'>{items}</ul>")
    return _page(f"{name} — Biofield Analysis", head + chain + schedule + narr + vid + portal_pub + stresses_section)


_AUTHOR_JS = """
<script>
function val(id){var e=document.getElementById(id);return e?e.value:''}
function set(id,v){var e=document.getElementById(id);if(e)e.value=v}
function astat(t){document.getElementById('astat').textContent=t}
function opt(v){return '<option value="'+String(v).replace(/"/g,'&quot;')+'">'}
async function post0(p,b){const r=await fetch(p,{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});return r.json()}
// Glen, 2026-10-01: "if species is blank, ask me first". A route that would propose
// remedies answers needs_species when nobody knows the species; ask once, record the
// answer, then send the same request again.
async function askSpecies(){
 var sp;
 if(confirm('Species is blank for this client.\\n\\nOK = a person.\\nCancel = an animal.'))sp='Human';
 else{sp=prompt('Which animal? For example Dog, Cat or Horse.','Dog');
  if(!sp||!sp.trim())return false}
 var r=await post0('/author/__TID__/species',{species:sp.trim()});
 if(!(r&&r.ok)){alert((r&&r.error)||'The answer was not recorded.');return false}
 return true}
async function post(p,b){var j=await post0(p,b);
 if(j&&j.needs_species){if(!(await askSpecies()))return j;j=await post0(p,b)}
 return j}
function orderToken(kind){
 if(!window.__ORDER_TOKEN_BASE){
  try{window.__ORDER_TOKEN_BASE=crypto.randomUUID()}
  catch(e){window.__ORDER_TOKEN_BASE='a-'+Date.now()+'-'+Math.random().toString(36).slice(2)}
 }
 return window.__ORDER_TOKEN_BASE+':'+kind}
function rowVals(p){return {layer:val(p+'_layer'),head:val(p+'_head'),most_affected:val(p+'_most'),
 remedy:val(p+'_remedy'),dosage:val(p+'_dosage'),frequency:val(p+'_frequency'),timing:val(p+'_timing')}}
function setE4L(j){if(j&&j.html!==undefined)document.getElementById('e4lpanel').innerHTML=j.html}
async function prlAct(el,action,value){
 var area=el.closest('.prl-area');if(!area)return;
 if(action==='rating'){var v=(value||'').trim().toUpperCase();
  if(!/^[1-9X]{3}$/.test(v)){el.classList.add('bad');el.title='Three of 1-9 or X, such as X74';return}
  value=v}
 var j=await post('/author/__TID__/prl',{focus_area_id:area.dataset.fa,action:action,
  name:el.dataset.name||null,value:value===undefined?null:value});
 if(!(j&&j.ok)){el.title=(j&&j.error)||'Could not save'}
 // Redraw: a tick can change the group box, the All box and the empty flag.
 loadE4L()}
async function prlApprove(btn){
 var area=btn.closest('.prl-area');if(!area)return;btn.disabled=true;
 var j=await post('/author/__TID__/prl/approve',{focus_area_id:area.dataset.fa,name:btn.dataset.name});
 if(!(j&&j.ok))btn.disabled=false;loadE4L()}
async function loadE4L(){try{setE4L(await (await fetch('/author/__TID__/e4l')).json())}catch(e){}}
// Previously dispensed: a reference list, so it loads lazily and stays closed
// until asked for. Conditions come from the same curated catalogue the clinical
// checklist uses, and attaching writes through the same endpoint.
var DISP_LOADED=false;
async function toggleDispensed(){
 var b=document.getElementById('dispbody'),t=document.getElementById('dispbtn');
 if(!b)return;
 var open=b.style.display==='none';
 b.style.display=open?'':'none';
 if(t)t.textContent=(open?'Hide':'Show')+' previously dispensed';
 if(open&&!DISP_LOADED){DISP_LOADED=true;
  try{var dl=document.getElementById('dispconds');
   if(dl){var cs=((await (await fetch('/author/__TID__/clinical-catalog')).json()).items)||[];
    dl.innerHTML=cs.map(function(c){return '<option value="'+_esc(c.label)+'">'}).join('')}
  }catch(e){}}
}
function _dispRow(el){return el.closest('.disprow')}
function _dispRemedy(el){var r=_dispRow(el);var b=r&&r.querySelector('.linkish');
 return b?(b.textContent||'').trim():''}
function _dispSay(el,text){var m=_dispRow(el);m=m&&m.querySelector('[data-msg]');
 if(m)m.textContent=text}
// Attach a remedy to a condition on THIS client's list. One call: the server
// reads, appends and saves the ticked list, because doing that from here in
// three calls drops a tick whenever two land close together.
async function attachRemedyTo(el, cond){
 var remedy=_dispRemedy(el);
 if(!cond||!remedy)return;
 _dispSay(el,'saving\\u2026');
 try{var j=await post('/author/__TID__/clinical-items/attach',{label:cond,remedy:remedy});
  if(!j||!j.ok){_dispSay(el,(j&&j.error)||'failed');return}
  _dispSay(el, j.already_ticked ? ('already on '+cond)
            : (j.added_condition ? ('\u2713 added '+cond) : ('\u2713 '+cond)));
  if(typeof loadChecklist==='function')loadChecklist();
 }catch(e){_dispSay(el,'failed')}
}
// A condition chip: add the remedy under it, adding the condition to the
// client's list first when it is not already there.
function attachPair(el){attachRemedyTo(el, el.dataset.cond||'')}
// The remedy name: choose from the conditions already on this client's list,
// or type another.
async function pickCondition(el){
 var labels=[];
 try{labels=((await (await fetch('/author/__TID__/clinical-items/active')).json()).labels)||[]}
 catch(e){}
 var msg=labels.length
   ? ('Add "'+_dispRemedy(el)+'" to which condition?\\n\\n'+labels.map(function(l,i){return (i+1)+'. '+l}).join('\\n')
      +'\\n\\nType a number, or any other condition name:')
   : ('Add "'+_dispRemedy(el)+'" to which condition?\\n\\n(Nothing on this client\\u2019s list yet, so type a name.)');
 var answer=prompt(msg,'');
 if(answer===null)return;
 answer=answer.trim();
 if(!answer)return;
 var n=parseInt(answer,10);
 if(String(n)===answer&&n>=1&&n<=labels.length)answer=labels[n-1];
 attachRemedyTo(el, answer);
}
function setStress(j){if(j&&j.html!==undefined)document.getElementById('stresspanel').innerHTML=j.html}
async function loadStress(){try{var j=await (await fetch('/author/__TID__/stresses')).json();setStress(j);
 // Sort new Mind stresses into Symptoms, Labs and Conditions, once per page load.
 // Asked again only when the unsorted count changes, as after new stresses are mined.
 if(j&&j.data&&j.data.unsorted>0&&window.__stressUnsorted!==j.data.unsorted){
  window.__stressUnsorted=j.data.unsorted;
  // A failed sort may still have kept earlier batches, so the list is refreshed then too.
  var r=await post('/author/__TID__/stresses/sort',{});if(r&&(!r.ok||r.sorted>0))loadStress()}}catch(e){}}
async function balanceStress(sid,val){await post('/author/__TID__/stress/'+sid+'/balance',{value:val});loadStress()}
async function balanceToLayer(sid,sel){var rids=(sel.value||'').split(',').filter(Boolean);
 if(!rids.length){astat('Select a layer first.');return}
 await post('/author/__TID__/stress/'+sid+'/cover',{rids:rids});location.reload()}
async function consolidateBalances(source,sourceLabel,sel){var target=Number(sel.value||0);
 if(!target){astat('Choose the destination layer first.');return}
 var card=sel.closest('.lcard'),opt=sel.options[sel.selectedIndex];
 var rids=function(s){return (s||'').split(',').filter(Boolean).map(Number)};
 var targetLabel=(sel.options[sel.selectedIndex].text||target).replace(/^Layer\\s+/,'');
 if(!confirm('Move all balanced stresses from layer '+sourceLabel+' to layer '+targetLabel+'?'))return;
 astat('Consolidating balanced stresses…');
 var j=await post('/author/__TID__/layer/'+source+'/consolidate-balances',{target_layer:target,
  source_rids:rids(card&&card.dataset.rids),target_rids:rids(opt&&opt.getAttribute('data-rids'))});
 if(j&&j.ok)location.reload();else astat((j&&j.error)||'Consolidation failed.')}
async function renameStress(sid,label){
 var next=prompt('Correct this stress term:',label);
 if(next===null)return; next=next.trim();
 if(!next||next===label)return;
 const j=await post('/author/__TID__/stress/'+sid+'/rename',{label:next});
 if(j.ok){loadStress()}else{alert(j.error||'Could not rename it.')}}
async function deleteStress(sid,label){if(!confirm('Delete tag "'+label+'" from this intake?'))return;
 const j=await post('/author/__TID__/stress/'+sid+'/delete',{});
 astat(j&&j.ok?'Tag deleted.':((j&&j.error)||'Delete failed.'));if(j&&j.ok)loadStress()}
async function addStress(label,layer,rids){label=(label||'').trim();if(!label)return;
 astat('Adding stress…');
 const body=(layer==null?{label:label}:{label:label,layer:layer});
 if(rids&&rids.length)body.rids=rids;
 const j=await post('/author/__TID__/stress/add',body);
 astat(j&&j.ok?'Stress added.':((j&&j.error)||'Add failed.'));loadStress()}
async function addLayerStress(input,layer){var label=(input.value||'').trim();if(!label)return;
 input.disabled=true;
 // The card's own rows and stored layer: its number on the page is a display position.
 var card=input.closest('.lcard'),rids=card?(card.dataset.rids||'').split(',').filter(Boolean).map(Number):[];
 var stored=card&&card.querySelector('input[id$="_layer"]');stored=stored?Number(stored.value)||layer:layer;
 try{await addStress(label,stored,rids);location.reload()}finally{input.disabled=false}}
async function assignStress(sid){astat('Assigning…');const j=await post('/author/__TID__/stress/'+sid+'/assign',{});astat(j&&j.ok?('Assigned to its layer.'):((j&&j.error)||'Assign failed.'));setStress(j)}
async function assignAllStresses(){astat('Assigning all…');const j=await post('/author/__TID__/stresses/assign-all',{});astat(j&&j.ok?('Assigned '+(j.assigned||0)+' stress(es).'):((j&&j.error)||'Assign failed.'));setStress(j)}
async function saveHeader(){const j=await post('/author/__TID__/header',
 {name:val('h_name'),email:val('h_email'),date:val('h_date'),client_id:val('h_client_id'),
  idempotency_key:orderToken('header')});
 if(j&&j.client_id!==undefined)set('h_client_id',j.client_id==null?'':j.client_id);
 astat('Header saved.');setE4L(j)}
// A name or email typed by hand is another person until it is picked or matched, so
// the id the page held for the previous one is dropped (the header then re-matches).
function dropClientId(){E4L_CLIENT_ID=null;set('h_client_id','')}
async function confirmE4LClient(cid){
 var j=await post('/author/__TID__/e4l-client/confirm',{client_id:cid,held:val('h_client_id')});
 if(j&&j.ok){set('h_client_id',j.client_id);location.reload()}
 else{alert((j&&j.error)||'Could not confirm.')}}
async function refreshHeaderPhoto(){
 var img=document.getElementById('authorclientphoto'),email=val('h_email').trim(),
     pname=val('h_name').trim();
 if(window.loadPhotoPicks)loadPhotoPicks('__TID__',email,pname,'authorphotopicks','authorclientphoto');
 if(!img)return;
 if(!email){img.removeAttribute('src');img.style.display='none';return}
 try{
  var j=await (await fetch('/client-photo-framing/'+encodeURIComponent(email)
   +'?name='+encodeURIComponent(pname)+'&cid='+encodeURIComponent(val('h_client_id')))).json();
  if(j.ok)img.style.objectPosition=j.focus_x+'% '+j.focus_y+'%';
 }catch(e){img.style.objectPosition='50% 42%'}
 img.style.display='none';img.src='/client-photo/'+encodeURIComponent(email)
   +'?name='+encodeURIComponent(pname)+'&cid='+encodeURIComponent(val('h_client_id'))+'&t='+Date.now();
}
// --- E4L client picker: name autocomplete -> email (dropdown if duplicates) -> date
var E4L_CLIENT_ID=null;
function _esc(s){var e=document.createElement('div');e.textContent=(s==null?'':s);return e.innerHTML}
function _today(){return new Date().toISOString().slice(0,10)}
function hideDD(){var d=document.getElementById('h_dd');if(d){d.style.display='none';d.innerHTML='';d._clients=null;d._emails=null}}
async function nameSearch(){
 var q=val('h_name'),d=document.getElementById('h_dd');
 if(!q||q.length<2){hideDD();return}
 try{var cs=((await (await fetch('/api/e4l/clients?q='+encodeURIComponent(q))).json()).clients)||[];
  if(!cs.length){hideDD();return}
  d.innerHTML=cs.map(function(c,i){
   var n=c.emails?c.emails.length:0;
   var sub=n>1?(' <span class=food>('+n+' emails)</span>'):(n==1?(' <span class=food>'+_esc(c.emails[0].email)+'</span>'):'');
   return '<div class=ddi data-i="'+i+'">'+_esc(c.name)+sub+'</div>'}).join('');
  d._clients=cs;d.style.display='block'}catch(e){hideDD()}
}
function showEmailPicker(emails){
 var d=document.getElementById('h_dd');
 d.innerHTML='<div class=food style="padding:5px 10px">Two clients share this name &mdash; pick the email:</div>'+
  emails.map(function(e,i){return '<div class=ddi data-ei="'+i+'">'+_esc(e.email)+
   (e.last_scan_date?(' <span class=food>(last scan '+_esc(e.last_scan_date)+')</span>'):'')+'</div>'}).join('');
 d._emails=emails;d.style.display='block';
}
function pickName(c){
 set('h_name',c.name);
 if(!val('h_date'))set('h_date',_today());
 if(!c.emails||c.emails.length<=1){var em=(c.emails&&c.emails[0])||{};set('h_email',em.email||'');
  E4L_CLIENT_ID=em.client_id!=null?em.client_id:null;hideDD();afterClientSelected()}
 else{showEmailPicker(c.emails)}
}
function hideEDD(){var d=document.getElementById('h_edd');if(d){d.style.display='none';d.innerHTML='';d._rows=null}}
// The Email box is the one you reach for when E4L is where you found the client
// (their E4L address is often not the one on their people record). It used to
// carry no handler at all: typing an address stored text and filled nothing.
async function emailSearch(){
 var q=val('h_email').trim(),d=document.getElementById('h_edd');
 if(!d)return;
 if(q.length<3){hideEDD();return}
 try{var cs=((await (await fetch('/api/e4l/clients?q='+encodeURIComponent(q))).json()).clients)||[];
  // The endpoint groups by NAME, so a name hit drags in that client's OTHER
  // addresses. Keep only addresses that actually match, or an email search would
  // offer back the very address the practitioner was trying to avoid.
  var ql=q.toLowerCase(),rows=[];
  cs.forEach(function(c){(c.emails||[]).forEach(function(e){
   if((e.email||'').toLowerCase().indexOf(ql)>=0){
    rows.push({name:c.name,email:e.email,client_id:e.client_id,last_scan_date:e.last_scan_date})}})});
  if(!rows.length){hideEDD();return}
  d.innerHTML=rows.map(function(r,i){
   return '<div class=ddi data-ri="'+i+'">'+_esc(r.email)+' <span class=food>'+_esc(r.name)+
    (r.last_scan_date?(' &middot; last scan '+_esc(r.last_scan_date)):'')+'</span></div>'}).join('');
  d._rows=rows;d.style.display='block'}catch(e){hideEDD()}
}
function pickEmailRow(r){
 set('h_email',r.email);set('h_name',r.name);
 if(!val('h_date'))set('h_date',_today());
 E4L_CLIENT_ID=r.client_id!=null?r.client_id:null;hideEDD();afterClientSelected()}
function pickEmail(e){set('h_email',e.email);E4L_CLIENT_ID=e.client_id!=null?e.client_id:null;hideDD();afterClientSelected()}
async function afterClientSelected(){set('h_client_id',E4L_CLIENT_ID==null?'':E4L_CLIENT_ID);await saveHeader();refreshHeaderPhoto();checkE4L()}
document.addEventListener('click',function(ev){
 var d=document.getElementById('h_dd');if(!d)return;
 var it=ev.target.closest?ev.target.closest('.ddi'):null;
 if(it&&d.contains(it)){
  if(it.dataset.ei!==undefined&&d._emails){pickEmail(d._emails[+it.dataset.ei])}
  else if(it.dataset.i!==undefined&&d._clients){pickName(d._clients[+it.dataset.i])}
 }else if(!(ev.target.id==='h_name')){hideDD()}
 var ed=document.getElementById('h_edd');
 if(ed){var eit=ev.target.closest?ev.target.closest('.ddi'):null;
  if(eit&&ed.contains(eit)&&eit.dataset.ri!==undefined&&ed._rows){pickEmailRow(ed._rows[+eit.dataset.ri])}
  else if(!(ev.target.id==='h_email')&&!(eit&&ed.contains(eit))){hideEDD()}}
});
async function checkE4L(){
 var s=document.getElementById('e4lchk');if(s)s.textContent='Checking E4L for a newer scan\\u2026';
 try{var cid=val('h_client_id');
  var j=await post('/author/__TID__/e4l/refresh',{client_id:cid?Number(cid):(E4L_CLIENT_ID!=null?E4L_CLIENT_ID:null)});
  setE4L(j);var s2=document.getElementById('e4lchk');
  if(s2)s2.textContent=j.ok?(j.newer?'\\u2191 Newer scan pulled.':(j.download_errors?'E4L listed a scan but the download failed; try again in a minute.':'No newer scan yet. E4L may still be processing; try again in a minute.')):('E4L check failed: '+((j.error||'error')+'').slice(0,120));
 }catch(e){var s3=document.getElementById('e4lchk');if(s3)s3.textContent='E4L check failed.'}
}
async function addRow(){var b=rowVals('new');if(!b.head&&!b.remedy){astat('Enter a stress and a remedy.');return}
 await post('/author/__TID__/row',b);reloadKeepingView()}
async function saveRow(rid){await post('/author/__TID__/row/'+rid,rowVals('r'+rid));astat('Row saved.')}
async function delRow(rid,removeLayer){
 var question=removeLayer?'Remove this entire layer?':'Remove this remedy? The layer will remain.';
 if(!confirm(question))return;
 var line=document.querySelector('.rline[data-rid="'+rid+'"]'),card=line&&line.closest('.lcard');
 rememberView(card);
 var layerRids=card?(card.dataset.rids||'').split(',').filter(Boolean):[String(rid)];
 await post('/author/__TID__/row/'+rid+'/delete',
  {remove_layer:!!removeLayer,layer_rids:layerRids});reloadKeepingView()}
// Fill dose/freq/timing from the catalog. Default: only fill EMPTY fields, so
// correcting a remedy's name never overwrites a dose already captured from the
// transcript. force=true (the explicit "dose" button) refreshes all fields.
async function fillDose(p,force){var n=val(p+'_remedy');if(!n)return;
 const r=await (await fetch('/api/dosing?name='+encodeURIComponent(n))).json();
 function put(k,v){if(!v)return;var el=document.getElementById(p+'_'+k);if(!el)return;
  if(force||!(el.value||'').trim())el.value=v}
 put('dosage',r.dosage);put('frequency',r.frequency);put('timing',r.timing);
 astat(force?'Dosing filled from catalog.':'Dosing filled into empty fields.');
 var el=document.getElementById(p+'_remedy');var line=el&&el.closest?el.closest('.rline'):null;
 if(line)markDirty(line.querySelector('.savebtn'))}
async function suggest(p){var s=val(p+'_head');var box=document.getElementById(p+'_sug');box.textContent='';
 if(!s){astat('Enter a stress first.');return}
 const r=await (await fetch('/api/suggest?stress='+encodeURIComponent(s))).json();var arr=r.suggestions||[];
 if(!arr.length){box.textContent='no history for that stress';return}
 box.appendChild(document.createTextNode('Used before: '));
 arr.forEach(function(x){var b=document.createElement('button');b.type='button';b.className='chip';
  b.textContent=x.remedy+' ('+x.count+')';b.onclick=function(){set(p+'_remedy',x.remedy);fillDose(p)};
  box.appendChild(b);box.appendChild(document.createTextNode(' '))})}
async function saveDepth(el){await post('/author/__TID__/depth',
 {rid:el.dataset.rid,side:el.dataset.side,rank:el.value});astat('Depth saved.')}
function xpand(btn){var w=btn.parentNode,i=w.querySelector('input,textarea'),f=w.querySelector('.full');
 if(f.style.display==='block'){f.style.display='none'}else{f.textContent=i.value;f.style.display='block'}}
function _setDepth(on){var t=document.getElementById('chaintbl'),b=document.getElementById('depthbtn');
 if(!t)return;t.classList.toggle('showdepth',on);if(b)b.textContent=on?'Hide depth':'Show depth'}
function toggleDepth(){var on=!document.getElementById('chaintbl').classList.contains('showdepth');
 _setDepth(on);try{localStorage.setItem('bf_depth',on?'1':'0')}catch(e){}}
function restoreDepth(){var on=false;try{on=localStorage.getItem('bf_depth')==='1'}catch(e){}_setDepth(on)}
// --- card-based causal chain: per-remedy + per-layer save, drag-to-reorder ---
function suggestFor(btn,rp){var card=btn.closest('.lcard');var s=card?val(card.dataset.gid+'_head'):'';
 var box=document.getElementById(rp+'_sug');if(box)box.textContent='';
 if(!s){astat('Enter a stress (Head) first.');return}
 fetch('/api/suggest?stress='+encodeURIComponent(s)).then(function(r){return r.json()}).then(function(r){
  var arr=(r.suggestions)||[];if(!arr.length){if(box)box.textContent='no history for that stress';return}
  box.appendChild(document.createTextNode('Used before: '));
  arr.forEach(function(x){var b=document.createElement('button');b.type='button';b.className='chip';
   b.textContent=x.remedy+' ('+x.count+')';b.onclick=function(){set(rp+'_remedy',x.remedy);fillDose(rp)};
   box.appendChild(b);box.appendChild(document.createTextNode(' '))})})}
// Save buttons stay GREEN 'Saved ✓' after a save and flip to gold 'Update' the
// moment their line/layer is edited again.
// Clinical, 2026-09-25: what the narrative check still finds after one automatic retry.
// Rebuilt from each generate and save response, so it clears once the text is fixed.
function showNarrWarn(list){var box=document.getElementById('narrWarn');if(!box)return;
 box.textContent='';list=list||[];box.hidden=!list.length;if(!list.length)return;
 var h=document.createElement('b');h.textContent='Check before sending:';box.appendChild(h);
 var ul=document.createElement('ul');list.forEach(function(t){var li=document.createElement('li');
  li.textContent=t;ul.appendChild(li)});box.appendChild(ul)}
async function genNarr(){var s=document.getElementById('narrStat');s.textContent='Generating… (~10-20s)';
 try{var j=await post('/test/__TID__/generate',{notes:val('sessText')});
  if(j.error){s.textContent='Error: '+j.error;return}
  document.getElementById('narrEd').value=j.narrative||'';setSaved(document.getElementById('narrSaveBtn'));
  showNarrWarn(j.warnings);
  s.textContent='Generated & saved — review and edit if needed.'}
 catch(e){s.textContent='Error: '+e}}
async function saveNarrEd(btn){var j=await post('/test/__TID__/narrative',{narrative:val('narrEd')});
 setSaved(btn||document.getElementById('narrSaveBtn'));showNarrWarn(j&&j.warnings);
 document.getElementById('narrStat').textContent='Narrative saved.'}
function setSaved(btn){if(!btn)return;btn.classList.add('saved');btn.textContent='Saved ✓'}
function markDirty(btn){if(btn&&btn.classList.contains('saved')){
 btn.classList.remove('saved');btn.textContent=btn.dataset.dirty||'Update'}}
function pulse(el){if(!el)return;el.classList.remove('savedflash');void el.offsetWidth;el.classList.add('savedflash')}
function dirtyRow(inp){var r=inp.closest('.rline');if(r)markDirty(r.querySelector('.savebtn'))}
function dirtyLayer(inp){var c=inp.closest('.lcard');if(c)markDirty(c.querySelector('.lfoot .savebtn'))}
async function saveRemedy(rid,btn){var card=btn.closest('.lcard');var gid=card.dataset.gid;
 var head=val(gid+'_head'),most=val(gid+'_most');btn.disabled=true;
 try{await post('/author/__TID__/row/'+rid,{head:head,most_affected:most,
  remedy:val('r'+rid+'_remedy'),dosage:val('r'+rid+'_dosage'),
  frequency:val('r'+rid+'_frequency'),timing:val('r'+rid+'_timing'),
  bottles:val('r'+rid+'_billqty'),
  reset_schedule_from_dosing:true});
 var rids=(card.dataset.rids||'').split(',').filter(Boolean);
 for(var i=0;i<rids.length;i++){if(rids[i]!==String(rid)){
   await post('/author/__TID__/row/'+rids[i],{head:head,most_affected:most})}}
 setSaved(btn);pulse(btn.closest('.rline'));
 setSaved(card.querySelector('.lfoot .savebtn'));astat('Remedy saved. Updating report and schedule…');
 rememberView(card);location.reload()}
 finally{btn.disabled=false}}
async function saveLayer(gid,btn,voice){var card=document.querySelector('[data-gid="'+gid+'"]');if(!card)return;
 var head=val(gid+'_head'),most=val(gid+'_most');if(btn)btn.disabled=true;
 try{var rids=(card.dataset.rids||'').split(',').filter(Boolean);
 // voice is {field: matched} from a short recording (ruling 7); typed saves send none.
 var body={head:head,most_affected:most};if(voice&&typeof voice==='object')body.voice=voice;
 for(var i=0;i<rids.length;i++)await post('/author/__TID__/row/'+rids[i],body);
 setSaved(btn);pulse(card);astat('Layer saved.')}
 finally{if(btn)btn.disabled=false}}
async function savePendingEditor(){
 await post('/author/__TID__/header',{name:val('h_name'),email:val('h_email'),date:val('h_date'),
  idempotency_key:orderToken('header')});
 var cards=[].slice.call(document.querySelectorAll('.lcard[data-rids]'));
 for(var ci=0;ci<cards.length;ci++){var card=cards[ci],gid=card.dataset.gid;
  var rids=(card.dataset.rids||'').split(',').filter(Boolean);
  for(var ri=0;ri<rids.length;ri++){var rid=rids[ri],p='r'+rid;
   await post('/author/__TID__/row/'+rid,{head:val(gid+'_head'),most_affected:val(gid+'_most'),
    remedy:val(p+'_remedy'),dosage:val(p+'_dosage'),frequency:val(p+'_frequency'),timing:val(p+'_timing'),
    bottles:val(p+'_billqty')})}}
}
async function addRemedy(gid){var rem=val(gid+'_nr_remedy');if(!rem){astat('Enter a remedy.');return}
 var layer=val(gid+'_layer');if(!layer){var nums=[].slice.call(document.querySelectorAll('.lcard[data-rids] input[id$="_layer"]'))
  .map(function(e){return Number(e.value)||0});layer=(nums.length?Math.max.apply(null,nums):0)+1}
 var card=document.querySelector('.lcard[data-gid="'+gid+'"]');rememberView(card);
 var anchorRid=card&&((card.dataset.rids||'').split(',').filter(Boolean)[0]||'');
 astat('Saving pending edits…');await savePendingEditor();
 await post('/author/__TID__/row',{layer:layer,anchor_rid:anchorRid,head:val(gid+'_head'),most_affected:val(gid+'_most'),
  remedy:rem,dosage:val(gid+'_nr_dosage'),frequency:val(gid+'_nr_frequency'),timing:val(gid+'_nr_timing'),
  voice:voiceFlags(gid)});
 reloadKeepingView()}
var _viewKey='biofield-view-__TID__';
function reloadKeepingView(){rememberScroll();location.reload()}
function rememberView(card){
 var anchor=card&&card.querySelector('.rline[data-rid]');
 var state={rid:anchor?anchor.dataset.rid:'',top:card?card.getBoundingClientRect().top:null,y:window.scrollY};
 try{sessionStorage.setItem(_viewKey,JSON.stringify(state));history.scrollRestoration='manual'}catch(e){}}
function rememberScroll(){
 try{var raw=sessionStorage.getItem(_viewKey),state=raw?JSON.parse(raw):{};
  state.y=window.scrollY;sessionStorage.setItem(_viewKey,JSON.stringify(state));
  history.scrollRestoration='manual'}catch(e){}}
window.addEventListener('beforeunload',rememberScroll);
function restoreView(){
 var raw=null;try{history.scrollRestoration='manual';raw=sessionStorage.getItem(_viewKey);
  sessionStorage.removeItem(_viewKey)}catch(e){}
 if(!raw)return;
 var state;try{state=JSON.parse(raw)}catch(e){return}
 function place(){var anchor=state.rid&&document.querySelector('.rline[data-rid="'+state.rid+'"]');
  var card=anchor&&anchor.closest('.lcard');
  if(card&&state.top!=null)window.scrollBy(0,card.getBoundingClientRect().top-state.top);
 else if(state.y!=null)window.scrollTo(0,state.y)}
 requestAnimationFrame(function(){place();setTimeout(place,80);setTimeout(place,300)})}
// Generic drag-reorder: works for both the full cards (#chaintbl) and the left
// layer rail (#layerrail). Only reorders within one container; the trailing
// "new layer" card and anything marked data-nodrop are inert.
var _drag=null;
function dragStart(e){_drag=e.currentTarget;e.currentTarget.classList.add('drag');
 if(e.dataTransfer){e.dataTransfer.effectAllowed='move';try{e.dataTransfer.setData('text','x')}catch(_){}}}
function dragEnd(e){e.currentTarget.classList.remove('drag');
 document.querySelectorAll('.over').forEach(function(c){c.classList.remove('over')})}
function dragOver(e){e.preventDefault();var t=e.currentTarget;
 if(_dragStress){if(t.classList.contains('lcard')&&!t.dataset.nodrop)t.classList.add('over');return}
 if(_drag&&t!==_drag&&!t.dataset.nodrop&&_drag.parentNode===t.parentNode)t.classList.add('over')}
function dragLeave(e){e.currentTarget.classList.remove('over')}
function drop(e){e.preventDefault();var t=e.currentTarget;t.classList.remove('over');
 if(_dragStress){var sid=_dragStress;_dragStress=null;
  if(t.classList.contains('lcard')&&!t.dataset.nodrop&&t.dataset.rids!==undefined)coverStress(sid,t);return}
 if(!_drag||t===_drag||t.dataset.nodrop||_drag.parentNode!==t.parentNode){return}
 var box=t.parentNode,items=[].slice.call(box.children);
 var di=items.indexOf(_drag),ti=items.indexOf(t);
 box.insertBefore(_drag,di<ti?t.nextSibling:t);persistOrder(box)}
var _dragStress=null;
function stressDragStart(e,sid){_dragStress=sid;
 if(e.dataTransfer){e.dataTransfer.effectAllowed='copy';try{e.dataTransfer.setData('text','s')}catch(_){}}}
function stressDragEnd(e){_dragStress=null;
 document.querySelectorAll('.lcard.over').forEach(function(c){c.classList.remove('over')})}
async function coverStress(sid,card){var rids=(card.dataset.rids||'').split(',').filter(Boolean);
 await post('/author/__TID__/stress/'+sid+'/cover',{rids:rids});location.reload()}
async function persistOrder(box){
 var order=[].slice.call(box.children).filter(function(c){return c.dataset.rids!==undefined&&c.dataset.gid!=='gnew'})
  .map(function(c){return (c.dataset.rids||'').split(',').filter(Boolean)});
 await post('/author/__TID__/reorder-layers',{order:order});location.reload()}
function focusCard(gid){var c=document.querySelector('.lcard[data-gid="'+gid+'"]');if(!c)return;
 c.scrollIntoView({behavior:'smooth',block:'center'});c.classList.add('over');
 setTimeout(function(){c.classList.remove('over')},900)}
function rstat(t){var e=document.getElementById('rstat');if(e)e.textContent=t}
var _sessSaveTimer=null,_sessSaving=null;
function scheduleSessionSave(){
 clearTimeout(_sessSaveTimer);
 var ss=document.getElementById('sessSaved');if(ss)ss.textContent='Unsaved changes…';
 _sessSaveTimer=setTimeout(function(){_sessSaveTimer=null;saveSessionNow(false)},600)}
async function saveSessionNow(showStatus){
 clearTimeout(_sessSaveTimer);_sessSaveTimer=null;
 var box=document.getElementById('sessText');if(!box)return {ok:true};
 var txt=box.value;if(!txt.trim())return {ok:true,skipped:'empty'};
 if(_sessSaving)await _sessSaving;
 _sessSaving=post('/author/__TID__/session',{transcript:txt});
 var sv;try{sv=await _sessSaving}finally{_sessSaving=null}
 var ss=document.getElementById('sessSaved');
 if(ss&&sv&&sv.saved_label)ss.textContent='Autosaved: '+sv.saved_label;
 if(showStatus)rstat('Saved to Capture Stresses.');
 return sv||{ok:false}}
// Leaving the page (adding a remedy reloads it) must not lose words still waiting for
// the autosave. keepalive lets the request finish after the page has gone.
function flushSessionOnLeave(){if(!_sessSaveTimer)return;clearTimeout(_sessSaveTimer);_sessSaveTimer=null;
 var box=document.getElementById('sessText'),txt=box?box.value:'';if(!txt.trim())return;
 try{fetch('/author/__TID__/session',{method:'POST',keepalive:true,
  headers:{'Content-Type':'application/json'},body:JSON.stringify({transcript:txt})})}catch(e){}}
// The full session transcript (Glen, 14 November 2026): "full session transcript
// should run in any case as a fallback record of what happened". The first recording
// of any kind starts it: Record, a short field recording, or hands-free. It is its own
// stream, with its own microphone stream, recorder and Deepgram socket, so a field or
// hands-free stream failing never stops it, and it failing never stops them. Only
// Stop & save, or leaving the page, stops it. A reload with it on starts it again.
// No double text: while it is live, keepTranscript leaves a short or hands-free
// recording's words to it (recCovers). Those words are held for REC_HOLD_MS, and an
// unplanned end puts them back. While it is still connecting, or after it failed,
// keepTranscript keeps the words as before: a duplicate is better than a loss.
// tests/test_full_session_record_js.py runs this block under node.
// fullRecord:begin
var _mr,_dg,_sess='',_rec=null,_recHeld=[];
var REC_HOLD_MS=15000,REC_DRAIN_MS=2000,REC_FLUSH_MS=100,REC_RESUME_MS=10000;
var _recKey='biofield-rec-__TID__';
function recOn(){return !!_rec&&!_rec.stopped}
function recLive(){return recOn()&&_rec.live}
function recNote(t){var e=document.getElementById('recNote');if(e)e.textContent=t}
function recBtn(on){var b=document.getElementById('recBtn');if(!b)return;
 if(on){b.classList.add('on');b.textContent='\\u25cf Recording'}
 else{b.classList.remove('on');b.textContent='\\u25cf Record'}}
// Re-reads the box each time, so words Glen typed into it are kept.
function sessAppend(text){var box=document.getElementById('sessText');if(!box)return;
 _sess=box.value||'';_sess+=(_sess&&!/\\n$/.test(_sess)?' ':'')+text;box.value=_sess;scheduleSessionSave()}
// True: the full stream is live and hears these words itself, so they are only held.
function recCovers(text){if(!recLive())return false;var now=Date.now();
 _recHeld=_recHeld.filter(function(h){return now-h.t<REC_HOLD_MS});
 _recHeld.push({t:now,text:text});return true}
// A short recording or hands-free starting starts the full one, unless it is on.
function recAuto(){if(recOn())return null;return recStart(true)}
async function recStart(auto){
 if(recOn()){if(!auto)rstat(_rec.live?'The full transcript is already recording.':'The full transcript is starting\\u2026');return _rec}
 var me={stopped:false,live:false,ended:false,draining:false};
 _rec=me;_recHeld=[];recBtn(true);recNote('');
 rstat('Full transcript: getting token...');
 var t;try{t=await (await fetch('/api/deepgram-token')).json()}catch(e){return recFail(me,'token fetch failed: '+e)}
 if(_rec!==me)return me;
 if(!t.key)return recFail(me,'no Deepgram key '+(t.error||''));
 try{me.stream=await navigator.mediaDevices.getUserMedia({audio:true})}
 catch(e){return recFail(me,'microphone blocked or denied: '+e.name)}
 if(_rec!==me){recEnd(me);return me}
 var mime=dgMime();if(!mime)return recFail(me,'no supported audio recording format in this browser. Use Chrome');
 rstat('Mic OK ('+mime+'). Connecting to Deepgram...');
 try{me.ws=_dg=new WebSocket(dgUrl(t),['token',t.key])}
 catch(e){return recFail(me,'could not connect: '+e)}
 me.ws.onopen=function(){if(_rec!==me)return;
  try{me.mr=_mr=new MediaRecorder(me.stream,{mimeType:mime})}catch(e){recLost(me,'recorder error: '+e);return}
  me.mr.ondataavailable=function(e){if(e.data.size>0&&me.ws.readyState===1)me.ws.send(e.data)};
  me.mr.start(250);me.t0=Date.now();me.live=true;
  rstat('Recording the full transcript \\u2014 speak naturally. (codes: wear a lav/AirPods)')};
 me.ws.onmessage=function(m){if(me.ended)return;var d;try{d=JSON.parse(m.data)}catch(e){return}
  if(d.type&&d.type!=='Results')return;
  // Emary's spoken question is never Glen's words (askMuted, in the handsFree block).
  if(typeof askMuted==='function'&&askMuted(d,me.t0))return;
  var a=d.channel&&d.channel.alternatives&&d.channel.alternatives[0];if(!a)return;
  var it=document.getElementById('interim');
  if(d.is_final&&a.transcript){sessAppend(a.transcript);if(it)it.textContent=''}
  else if(a.transcript&&it)it.textContent=a.transcript};
 me.ws.onerror=function(){if(!me.draining&&_rec===me)recLost(me,'connection error')};
 me.ws.onclose=function(e){if(me.draining){if(me.drained)me.drained();return}
  if(_rec===me)recLost(me,'the connection closed'+(e&&e.code?' (code '+e.code+')':''))};
 return me}
// It did not start. A short or hands-free recording goes on without it.
function recFail(me,why){recEnd(me);if(_rec!==me)return me;_rec=null;recBtn(false);
 var msg='The full transcript is not running: '+why+'.';rstat(msg);recNote(msg);return me}
// An unplanned end. Words a short or hands-free recording left to it in the last
// REC_HOLD_MS go back into the transcript, as it may not have sent them.
function recLost(me,why){var now=Date.now(),held=_rec===me?_recHeld:[];
 recEnd(me);if(_rec!==me)return;_rec=null;_recHeld=[];recBtn(false);
 held.forEach(function(h){if(now-h.t<REC_HOLD_MS)sessAppend(h.text)});
 var msg='The full transcript stopped: '+why+'. Short and hands-free recordings still keep '+
  'their words. Press Record to start it again.';rstat(msg);recNote(msg)}
function recEnd(me){if(!me||me.ended)return;me.ended=true;me.stopped=true;me.live=false;
 try{if(me.mr&&me.mr.state!=='inactive')me.mr.stop()}catch(e){}
 try{if(me.stream)me.stream.getTracks().forEach(function(t){t.stop()})}catch(e){}
 try{if(me.ws&&me.ws.readyState===1){me.ws.send(JSON.stringify({type:'CloseStream'}));me.ws.close()}}catch(e){}}
// Stop & save: the stream closes gracefully (CloseStream, then up to REC_DRAIN_MS for
// the last final results), then the transcript is saved.
async function recStop(){var me=_rec;_rec=null;_recHeld=[];recBtn(false);recNote('');
 if(me&&!me.ended){me.stopped=true;me.live=false;me.draining=true;
  try{if(me.mr&&me.mr.state!=='inactive')me.mr.stop()}catch(e){}
  if(me.ws&&me.ws.readyState===1){
   await new Promise(function(r){setTimeout(r,REC_FLUSH_MS)});    // the recorder's last chunk
   await new Promise(function(r){me.drained=r;setTimeout(r,REC_DRAIN_MS);
    try{me.ws.send(JSON.stringify({type:'CloseStream'}))}catch(e){r()}})}
  me.draining=false;recEnd(me)}
 rstat('Saving\\u2026');
 await saveSessionNow(true)}
// Leaving the page with it on notes the time. A page loaded within REC_RESUME_MS of
// that was a reload, so it starts again. Later than that, it was a new visit.
function recLeave(){if(!recOn())return;try{sessionStorage.setItem(_recKey,String(Date.now()))}catch(e){}}
function recResume(){var t=0;try{t=Number(sessionStorage.getItem(_recKey))||0;sessionStorage.removeItem(_recKey)}catch(e){}
 if(t&&Date.now()-t<REC_RESUME_MS)return recStart(true);return null}
// fullRecord:end
if(typeof window!=='undefined'&&window.addEventListener){
 window.addEventListener('pagehide',function(){recLeave();flushSessionOnLeave()});
 window.addEventListener('load',function(){recResume()})}
// Live session part 2a (plan 2026-11-07, Glen's rulings of 14 November): a short
// recording per field. Tap the mic beside Head, Tail or a new remedy, speak, and the
// first final result fills that one field. The words also join the full transcript.
// tests/test_layer_short_recording_js.py runs this block under node.
// recField:begin
function dgUrl(t){return 'wss://api.deepgram.com/v1/listen?model=nova-3&smart_format=true'+
 '&punctuate=true&interim_results=true'+(t.keyterms||'')}
// A short recording ends at the end of the UTTERANCE, never at the end of a segment:
// is_final closes a segment, so "Rose Essence ... two drops twice a day" arrives as
// several. speech_final (endpointing) or UtteranceEnd says the speaker stopped.
function dgShortUrl(t){return dgUrl(t)+'&endpointing=300&utterance_end_ms=1000&vad_events=true'}
var FIELD_CAP_MS=15000;
function dgMime(){var mime='';['audio/webm;codecs=opus','audio/webm','audio/ogg;codecs=opus','audio/mp4'].forEach(
 function(m){if(!mime&&window.MediaRecorder&&MediaRecorder.isTypeSupported(m))mime=m});return mime}
// _fieldTok[id] is the token of the one recording allowed to write that field. A new
// recording on the field, or Glen typing into it, replaces it, so a stopped,
// superseded or late recording writes nothing. _edited[id] is when Glen last typed.
var _rf=null,_vSeq=0,_fieldTok={},_edited={};
function fstat(t){var e=document.getElementById('astat');if(e)e.textContent=t}
var _fieldNames={head:'Head',tail:'Tail',remedy:'Remedy'};
var _voiceField={head:'head',most:'most_affected',nr_remedy:'remedy'};
function voiceFieldOf(id){return _voiceField[id.slice(id.indexOf('_')+1)]}
// A field filled by voice carries data-voice: 1 matched a known name, 0 did not.
// An unmatched one keeps the words and the unmatched class (ruling 4) until Glen
// types or picks from the drop-down, which clears both (clearVoice).
function fillVoice(el,v,matched){if(!el)return;el.value=v||'';el.dataset.voice=matched?'1':'0';
 if(matched){el.classList.remove('unmatched');el.title=v||''}
 else{el.classList.add('unmatched');el.title='Not matched. Pick the right name from the list.'}}
function clearVoice(el){if(!el)return;if(el.dataset)delete el.dataset.voice;el.classList.remove('unmatched')}
// Typing into, or picking from the list for, a field: one listener for the page, so
// the fields keep their own oninput handlers untouched.
function handEdit(e){var t=e&&e.target;if(!t)return;
 if(t.id){_edited[t.id]=++_vSeq;_fieldTok[t.id]=0}
 if(t.dataset&&t.dataset.voice!==undefined)clearVoice(t)}
if(typeof document!=='undefined'&&document.addEventListener)document.addEventListener('input',handEdit,true);
// {field: matched} for what a voice-filled add carries (ruling 7); undefined when
// nothing was spoken. An existing card's Head and Tail were saved when spoken, so
// only its remedy counts there.
function voiceFlags(gid){
 var ids=gid==='gnew'?[gid+'_head',gid+'_most',gid+'_nr_remedy']:[gid+'_nr_remedy'],out={},any=false;
 ids.forEach(function(i){var e=document.getElementById(i);
  if(e&&e.dataset&&e.dataset.voice!==undefined){any=true;out[voiceFieldOf(i)]=e.dataset.voice==='1'}});
 return any?out:undefined}
function stopField(){var r=_rf;_rf=null;if(!r)return;r.stopped=true;
 try{clearTimeout(r.timer)}catch(e){}
 try{if(r.mr&&r.mr.state!=='inactive')r.mr.stop()}catch(e){}
 try{if(r.stream)r.stream.getTracks().forEach(function(t){t.stop()})}catch(e){}
 try{if(r.ws&&r.ws.readyState===1){r.ws.send(JSON.stringify({type:'CloseStream'}));r.ws.close()}}catch(e){}
 var b=document.querySelector('[data-mic="'+r.id+'"]');if(b)b.classList.remove('on')}
function current(me){return !me.stopped&&_fieldTok[me.id]===me.tok}
// The full transcript keeps every short recording too. While the full-session stream
// is live it hears the same words itself, so they are not added twice (recCovers).
function keepTranscript(text){if(recCovers(text))return;
 var box=document.getElementById('sessText');if(!box)return;
 _sess=box.value||'';_sess+=(_sess&&!/\\n$/.test(_sess)?' ':'')+text;box.value=_sess;scheduleSessionSave()}
// The utterance is over (speech_final, UtteranceEnd, the socket closing, or the cap):
// join its final segments and fill the field.
function finishField(me){if(me.done||!current(me))return;me.done=true;
 if(_rf===me)stopField();
 var text=me.parts.join(' ').trim();
 if(!text){fstat('Nothing heard.');return}
 me.heard=fieldHeard(me,text)}
async function recField(id,kind){
 if(_rf){var was=_rf.id;stopField();if(was===id){_fieldTok[id]=0;fstat('Stopped.');return null}}
 var el=document.getElementById(id);if(!el)return null;
 var me={id:id,kind:kind,done:false,stopped:false,heard:null,parts:[],tok:++_vSeq};
 _fieldTok[id]=me.tok;_rf=me;
 recAuto();     // the full session transcript runs beside it
 var b=document.querySelector('[data-mic="'+id+'"]');if(b)b.classList.add('on');
 fstat('Listening for '+(_fieldNames[kind]||kind)+'…');
 var t;try{t=await (await fetch('/api/deepgram-token')).json()}
 catch(e){if(_rf===me)stopField();fstat('Token fetch failed: '+e);return me}
 if(_rf!==me)return me;
 if(!t.key){stopField();fstat('No Deepgram key: '+(t.error||''));return me}
 try{me.stream=await navigator.mediaDevices.getUserMedia({audio:true})}
 catch(e){if(_rf===me)stopField();fstat('Microphone blocked: '+e.name);return me}
 if(_rf!==me){me.stream.getTracks().forEach(function(x){x.stop()});return me}
 var mime=dgMime();if(!mime){stopField();fstat('No supported audio format in this browser. Use Chrome.');return me}
 try{me.ws=new WebSocket(dgShortUrl(t),['token',t.key])}
 catch(e){stopField();fstat('Could not connect: '+e);return me}
 me.timer=setTimeout(function(){finishField(me)},FIELD_CAP_MS);
 me.ws.onopen=function(){if(_rf!==me)return;
  try{me.mr=new MediaRecorder(me.stream,{mimeType:mime})}catch(e){stopField();fstat('Recorder error: '+e);return}
  me.mr.ondataavailable=function(e){if(e.data.size>0&&me.ws.readyState===1)me.ws.send(e.data)};
  me.mr.start(250)};
 me.ws.onmessage=function(m){if(me.done||!current(me))return;var d;try{d=JSON.parse(m.data)}catch(e){return}
  if(d.type==='UtteranceEnd'){if(me.parts.length)finishField(me);return}
  if(d.type&&d.type!=='Results')return;
  var a=d.channel&&d.channel.alternatives&&d.channel.alternatives[0];if(!a)return;
  var tx=(a.transcript||'').trim();
  if(d.is_final&&tx)me.parts.push(tx);
  if(d.is_final&&d.speech_final&&me.parts.length){finishField(me);return}
  var shown=me.parts.concat((!d.is_final&&tx)?[tx]:[]).join(' ');
  if(shown)fstat('Heard: '+shown)};
 me.ws.onerror=function(){if(_rf===me){stopField();fstat('Recording error.')}};
 me.ws.onclose=function(){if(_rf===me){if(me.parts.length)finishField(me);
  else{stopField();fstat('Nothing heard.')}}};
 return me}
async function fieldHeard(me,text){keepTranscript(text);
 var j;try{j=await post('/author/__TID__/match',{kind:me.kind,text:text})}catch(e){j=null}
 // A late answer for a field Glen has since typed into, or recorded again, is dropped.
 if(_fieldTok[me.id]!==me.tok)return null;
 if(!(j&&j.ok)){fillVoice(document.getElementById(me.id),text,false);
  fstat('Not matched: '+text);return j}
 return applyMatch(me,j)}
async function applyMatch(me,j){var id=me.id,kind=me.kind,gid=id.split('_')[0],el=document.getElementById(id);
 if(j.balanced){var cb=document.getElementById(gid+'_balanced');
  if(!cb){fstat('Add a remedy to start this layer before marking it balanced.');return j}
  cb.checked=true;await setLayerBalanced(gid,true);return j}
 if(kind==='remedy'){fillVoice(el,j.value,j.matched);
  // Every remedy match starts from THAT remedy's catalogue dosing, never the previous
  // product's; a spoken dose is already laid over it in j.dosing (ruling 9).
  var ds=j.dosing||{};
  ['dosage','frequency','timing'].forEach(function(k){var e=document.getElementById(gid+'_nr_'+k);
   if(e)e.value=ds[k]||''});
  fstat(j.matched?('Remedy: '+j.value):('Not matched: '+j.value+'. Added for review.'));
  if(j.value)await addRemedy(gid);
  return j}
 // "head and tail" fills both, except a field Glen typed into or recorded again since.
 var targets=(j.also_tail?[gid+'_head',gid+'_most']:[id]).filter(function(t){
  return t===id||((_edited[t]||0)<me.tok&&(_fieldTok[t]||0)<=me.tok)});
 var voice={};
 targets.forEach(function(t){fillVoice(document.getElementById(t),j.value,j.matched);
  voice[voiceFieldOf(t)]=!!j.matched});
 fstat((j.matched?'':'Not matched: ')+j.value+(targets.length>1?' (Head and Tail)':''));
 // Each filled field carries its own match: a matched Head confirms only the Head.
 if(gid!=='gnew')await saveLayer(gid,null,voice);
 return j}
// Ruling 2 and 3: the Balanced box marks the layer only. Once ticked, the next layer's
// Head takes the focus.
async function setLayerBalanced(gid,on){var card=document.querySelector('.lcard[data-gid="'+gid+'"]');
 if(!card)return null;var cb=document.getElementById(gid+'_balanced');
 var rids=(card.dataset.rids||'').split(',').filter(Boolean);
 var j;try{j=await post('/author/__TID__/layer-balanced',{rids:rids,balanced:!!on})}catch(e){j=null}
 if(!(j&&j.ok)){if(cb)cb.checked=!on;fstat('Not saved: Balanced');return j}
 if(on)card.classList.add('lbalanced');else card.classList.remove('lbalanced');
 fstat(on?'Layer balanced.':'Balanced cleared.');
 if(on){var n=document.getElementById('gnew_head');
  if(n){try{n.scrollIntoView({behavior:'smooth',block:'center'})}catch(e){}n.focus()}}
 return j}
// recField:end
// Live session part 2b (Glen, 14 November 2026, "yes" to the cue words): hands-free.
// One Deepgram stream runs until the toggle is turned off. Each finished utterance
// joins the full transcript, then the server splits it on the cue words ("head",
// "tail", "remedy", "head and tail", "balanced", "next layer", and "terrain",
// "location" and "BSI" for the terrain panel, "also balances" for a stress the
// layer covers; the exact rule is in
// dashboard/biofield_layer_match.py) and matches each field. The page applies the
// events in order, one at a time, through the same row routes a short recording uses,
// with handsfree set, so every row goes in unconfirmed (ruling 7). Turned off, it
// writes nothing more: a late answer or a queued utterance is dropped.
// tests/test_layer_handsfree_js.py runs this block under node.
// handsFree:begin
function dgHandsFreeUrl(t){return dgUrl(t)+'&endpointing=500&utterance_end_ms=1500&vad_events=true'}
var _hf=null,_hfSeq=0;
function hfLive(me){return !!me&&_hf===me&&!me.stopped}
function hfStat(t){var e=document.getElementById('hfStat');if(e)e.textContent=t}
function hfLog(t){var e=document.getElementById('hfLog');if(!e)return;
 e.textContent=(t+(e.textContent?'\\n'+e.textContent:'')).split('\\n').slice(0,8).join('\\n')}
var _hfNames={head:'Head',tail:'Tail',remedy:'Remedy',head_tail:'Head and Tail',
 terrain:'Terrain',location:'Location',bsi:'BSI',also_balances:'Also balances'};
function hfWhere(me){var tg=me.target,l='Layer '+tg.n+(tg.rids.length?'':' (new)');
 return l+': '+(me.pending?'the next words go to '+_hfNames[me.pending]+'.':
  'say head, tail or remedy.')}
function hfShow(me){if(hfLive(me))hfStat('Hands-free on. '+hfWhere(me))}
function hfCards(){return [].slice.call(document.querySelectorAll('.lcard[data-rids]'))}
function hfNewTarget(me){me.maxLayer+=1;me.cards+=1;
 return {gid:'',rids:[],head:'',most:'',layer:String(me.maxLayer),n:me.cards,lastRid:''}}
// The current layer is the last card on the page, unless it is ticked Balanced or
// there is none: then the next words start a new layer.
function hfStartTarget(me){var cards=hfCards();me.cards=cards.length;
 me.maxLayer=cards.map(function(c){var g=c.dataset.gid,e=document.getElementById(g+'_layer');
  return Number(e&&e.value)||0}).reduce(function(a,b){return Math.max(a,b)},0);
 var last=cards[cards.length-1];if(last){var g=last.dataset.gid,cb=document.getElementById(g+'_balanced');
  if(!(cb&&cb.checked)){var rids=(last.dataset.rids||'').split(',').filter(Boolean);
   return {gid:g,rids:rids,head:val(g+'_head'),most:val(g+'_most'),
    layer:val(g+'_layer'),n:cards.length,lastRid:rids[rids.length-1]||''}}}
 return hfNewTarget(me)}
// After an unplanned end the page reloads before hands-free can start again: the
// cards on the page no longer show what was written, so a restart would aim at a
// stale layer and could reuse a layer number.
var _hfStale=false,HF_DRAIN_MS=2000,HF_FLUSH_MS=100;
async function handsFree(){
 if(_hf){await hfStop();return null}
 if(_hfStale){hfStat('Reloading the page first.');return null}
 if(_rf)stopField();
 var me={tok:++_hfSeq,stopped:false,draining:false,parts:[],chain:Promise.resolve(),pending:null,
  afterRemedy:false,afterBsi:null,wrote:0,target:null,asks:[],ask:null,answering:null,heardAt:0};
 _hf=me;me.target=hfStartTarget(me);
 recAuto();     // the full session transcript runs beside it, never instead
 var b=document.getElementById('hfBtn');if(b){b.classList.add('on');b.textContent='Hands-free: on'}
 hfStat('Starting hands-free…');
 var t;try{t=await (await fetch('/api/deepgram-token')).json()}
 catch(e){hfEnd(me);hfStat('Token fetch failed: '+e);return me}
 if(!hfLive(me))return me;
 if(!t.key){hfEnd(me);hfStat('No Deepgram key: '+(t.error||''));return me}
 try{me.stream=await navigator.mediaDevices.getUserMedia({audio:true})}
 catch(e){hfEnd(me);hfStat('Microphone blocked: '+e.name);return me}
 if(!hfLive(me)){me.stream.getTracks().forEach(function(x){x.stop()});return me}
 var mime=dgMime();if(!mime){hfEnd(me);hfStat('No supported audio format in this browser. Use Chrome.');return me}
 try{me.ws=new WebSocket(dgHandsFreeUrl(t),['token',t.key])}
 catch(e){hfEnd(me);hfStat('Could not connect: '+e);return me}
 me.ws.onopen=function(){if(!hfLive(me))return;
  try{me.mr=new MediaRecorder(me.stream,{mimeType:mime})}catch(e){hfFail(me,'Recorder error: '+e+'.');return}
  me.mr.ondataavailable=function(e){if(e.data.size>0&&me.ws.readyState===1)me.ws.send(e.data)};
  me.mr.start(250);me.t0=Date.now();hfShow(me)};
 // While stopping (draining), final results still arrive and join the transcript.
 me.ws.onmessage=function(m){if(!(hfLive(me)||me.draining))return;var d;try{d=JSON.parse(m.data)}catch(e){return}
  if(d.type==='UtteranceEnd'){hfUtterance(me);return}
  // Emary's own question, heard back through the microphone, is dropped (askMuted).
  if(askMuted(d,me.t0))return;
  if(d.type==='SpeechStarted'){me.heardAt=Date.now();return}
  if(d.type&&d.type!=='Results')return;
  var a=d.channel&&d.channel.alternatives&&d.channel.alternatives[0];if(!a)return;
  var tx=(a.transcript||'').trim();if(tx)me.heardAt=Date.now();
  if(d.is_final&&tx)me.parts.push(tx);
  if(d.is_final&&d.speech_final)hfUtterance(me)};
 me.ws.onerror=function(){if(me.draining){if(me.drained)me.drained();return}
  if(hfLive(me))hfFail(me,'Recording error.')};
 me.ws.onclose=function(){if(me.draining){if(me.drained)me.drained();return}
  if(hfLive(me))hfFail(me,'The connection closed.')};
 return me}
// One utterance is over: keep it in the full transcript, then queue it. All writes
// run through me.chain, one after another, in the order spoken. While stopping, the
// words go to the transcript only. Straight after Emary asked a question, the
// utterance is read as its answer (askTake, hfAnswer).
function hfUtterance(me){if(!me.parts.length||!(hfLive(me)||me.draining))return;
 var text=me.parts.join(' ').trim();me.parts=[];if(!text)return;
 keepTranscript(text);
 if(!hfLive(me))return;
 var q=askTake(me);
 me.chain=me.chain.then(function(){return q?hfAnswer(me,q,text):hfProcess(me,text)}).catch(function(e){
  if(hfLive(me))hfStat('Not saved: '+e)});
 return me.chain}
async function hfProcess(me,text){if(!hfLive(me))return;
 // after_bsi (rule 14): a "location" said next is the BSI's. Sent only while set.
 var q={text:text,pending:me.pending,after_remedy:me.afterRemedy};
 if(me.afterBsi)q.after_bsi=me.afterBsi;
 var j=await post('/author/__TID__/handsfree-segment',q);
 if(!hfLive(me)||!(j&&j.ok))return;
 me.pending=j.pending||null;me.afterRemedy=!!j.after_remedy;me.afterBsi=j.after_bsi||null;
 var evs=j.events||[];
 for(var i=0;i<evs.length;i++){if(!hfLive(me))return;await hfApply(me,evs[i])}
 hfShow(me)}
// tg0: the layer an answer belongs to, the one the question was asked about. Returns
// true when the event was saved.
async function hfApply(me,ev,tg0){var tg=tg0||me.target,r;
 if(ev.terrain)return await hfTerrain(me,ev);
 if(ev.also_balances)return await hfAlsoBalances(me,ev,tg);
 if(ev.next_layer){me.target=hfNewTarget(me);hfLog('Layer '+me.target.n+' started.');return}
 if(ev.balanced){if(!tg.rids.length){hfLog('Nothing to mark balanced yet on layer '+tg.n+'.');return}
  if(!hfLive(me))return;
  // handsfree: a layer balanced by voice goes to review too (ruling 7).
  r=await post('/author/__TID__/layer-balanced',{rids:tg.rids,balanced:true,handsfree:true});
  if(r&&r.ok){me.wrote++;hfLog('Layer '+tg.n+' balanced.')}
  else hfLog('Layer '+tg.n+' balanced: not saved.');
  return}
 if(ev.field==='dose'){var dz=[ev.dose,ev.frequency].filter(Boolean).join(', ');
  // A remedy that was not added leaves no lastRid, so its dose is dropped, never put
  // on the remedy before it.
  if(!tg.lastRid){hfLog('Dose not saved: '+dz+'. No remedy was added for it.');
   hfAsk(me,{kind:'remedy',pending:'remedy',text:'Which remedy is that dose for?',
    dose:ev.dose||'',frequency:ev.frequency||'',target:tg});return}
  var body={handsfree:true};
  if(ev.dose)body.dosage=ev.dose;if(ev.frequency)body.frequency=ev.frequency;
  if(!hfLive(me))return;
  r=await post('/author/__TID__/row/'+tg.lastRid,body);
  if(r&&r.ok){me.wrote++;hfLog('Layer '+tg.n+' dose: '+dz);return true}
  hfLog('Dose not saved: '+dz+'.');
  return}
 var m=ev.match||{},v=m.value||'',ok=!!m.matched;if(!v)return;
 var mark=ok?'':' (not matched)';
 if(ev.field==='remedy'){var ds=m.dosing||{};
  if(!hfLive(me))return;
  r=await post('/author/__TID__/row',{layer:tg.layer,anchor_rid:tg.rids[0]||'',head:tg.head,
   most_affected:tg.most,remedy:v,dosage:ds.dosage||'',frequency:ds.frequency||'',
   timing:ds.timing||'',voice:{remedy:ok},handsfree:true});
  if(r&&r.ok&&r.rid){var rid=String(r.rid);if(tg.rids.indexOf(rid)<0)tg.rids.push(rid);
   tg.lastRid=rid;me.wrote++;hfLog('Layer '+tg.n+' remedy: '+v+mark);return true}
  tg.lastRid='';hfLog('Not added: '+v+((r&&r.error)?'. '+r.error:''));
  return}
 // Head, Tail, or both for "head and tail". The cached card and the page change
 // only once every row saved.
 var voice={},nh=tg.head,nm=tg.most;
 if(ev.field==='head'||ev.both){nh=v;voice.head=ok}
 if(ev.field==='tail'||ev.both){nm=v;voice.most_affected=ok}
 var label=ev.both?'Head and Tail':(ev.field==='head'?'Head':'Tail'),failed=false;
 if(tg.rids.length){
  for(var i=0;i<tg.rids.length;i++){if(!hfLive(me))return;
   r=await post('/author/__TID__/row/'+tg.rids[i],
    {head:nh,most_affected:nm,voice:voice,handsfree:true});
   if(r&&r.ok)me.wrote++;else failed=true}
 }else{
  // A new layer has no row yet: its Head or Tail starts one, and the first remedy
  // fills that row (the add route's anchor path).
  if(!hfLive(me))return;
  r=await post('/author/__TID__/row',{layer:tg.layer,head:nh,most_affected:nm,
   remedy:'',voice:voice,handsfree:true});
  if(r&&r.ok&&r.rid){me.wrote++;tg.rids.push(String(r.rid))}else failed=true}
 if(failed){hfLog('Layer '+tg.n+' '+label+' not saved: '+v+'.');return}
 tg.head=nh;tg.most=nm;
 if(tg.gid){if(ev.field==='head'||ev.both)fillVoice(document.getElementById(tg.gid+'_head'),v,ok);
  if(ev.field==='tail'||ev.both)fillVoice(document.getElementById(tg.gid+'_most'),v,ok)}
 hfLog('Layer '+tg.n+' '+label+': '+v+mark);return true}
// "terrain", "location" or "BSI": the terrain panel, through its own save chain
// (tSave), with handsfree set so the value waits for review (ruling 7). The layer
// target is not touched, so these work anywhere in the session.
var _hfTNames={phase:'Terrain',location:'Location',bsi:'BSI',bsi_location:'BSI location'};
async function hfTerrain(me,ev){var k=ev.terrain,body,shown;
 // Rule 14: a location said with or straight after a BSI is the BSI location.
 if(k==='location'&&ev.of==='bsi'){k='bsi_location';
  if(!ev.bsi_ok){var why3='BSI location not saved: '+ev.text+'. The BSI before it was not understood.';
   hfLog(why3);tStat(why3);return}
  if(ev.conflict)hfLog('BSI location said twice: kept '+ev.text+', not '+ev.conflict+'.')}
 if(k==='bsi'){
  if(!ev.value){var why='BSI not understood: '+ev.text+(ev.error?' ('+ev.error+')':'')+'. Nothing saved.';
   hfLog(why);tStat(why);hfAsk(me,askBsi(ev));return false}
  body={field:'bsi',value:ev.value};
  shown=ev.value[0]+' x '+ev.value[1]+' to '+ev.value[2]+' x '+ev.value[3]}
 else if(k==='phase'){
  if(!ev.value){var why2='Terrain phase not understood: '+ev.text+'. Nothing saved.';
   hfLog(why2);tStat(why2);
   hfAsk(me,{kind:'phase',pending:'terrain',text:'Which terrain phase, 1 to 5?'});return false}
  body={field:'phase',value:String(ev.value)};shown=ev.value+(ev.name?'. '+ev.name:'')}
 else{var m=ev.match||{},v=m.value||ev.text||'';if(!v)return;
  body={field:k,value:v,matched:!!m.matched};shown=v+(m.matched?'':' (not matched)')}
 body.handsfree=true;
 if(!hfLive(me))return;
 var j=await tSave(body);
 if(j&&j.ok){me.wrote++;
  hfLog(_hfTNames[k]+': '+shown+((k==='bsi'&&j.warnings&&j.warnings.length)?' ('+j.warnings.join('; ')+')':''));
  return true}
 hfLog(_hfTNames[k]+' not saved: '+shown+((j&&j.error)?' ('+j.error+')':'')+'.')}
// "also balances X": X joins the current layer's balanced stresses, through the same
// route as the card's Add stress box. Only a matched name is added, since that route
// would put an unknown name on the stress list. The layer's rows go to review
// (handsfree, ruling 7). With no row on the layer yet there is nothing to add it to.
async function hfAlsoBalances(me,ev,tg0){var tg=tg0||me.target,m=ev.match||{},v=m.value||ev.text||'';
 if(!v)return;
 if(!m.matched){hfLog('Also balances not matched: '+ev.text+'. Not added.');
  hfAsk(me,{kind:'also',pending:'also_balances',text:'Which stress does this layer also balance?',
   target:tg});return false}
 if(!tg.rids.length){hfLog('No layer yet for: '+v+'. Not added.');return}
 if(!hfLive(me))return;
 var r=await post('/author/__TID__/stress/add',{label:v,layer:Number(tg.layer)||tg.layer,
  rids:tg.rids.map(Number),handsfree:true});
 if(r&&r.ok){me.wrote++;hfLog('Layer '+tg.n+' also balances: '+v);return true}
 hfLog('Layer '+tg.n+' also balances '+v+': not added'+((r&&r.error)?'. '+r.error:'')+'.')}
function hfEnd(me){if(!me)return;askCancel(me);me.stopped=true;me.draining=false;if(_hf===me)_hf=null;
 try{if(me.mr&&me.mr.state!=='inactive')me.mr.stop()}catch(e){}
 try{if(me.stream)me.stream.getTracks().forEach(function(t){t.stop()})}catch(e){}
 try{if(me.ws&&me.ws.readyState===1){me.ws.send(JSON.stringify({type:'CloseStream'}));me.ws.close()}}catch(e){}
 var b=document.getElementById('hfBtn');if(b){b.classList.remove('on');b.textContent='Hands-free'}}
// Words still buffered or in flight go to the transcript before the end.
function hfFlush(me){if(!me.parts.length)return;var text=me.parts.join(' ').trim();me.parts=[];
 if(text)keepTranscript(text)}
// An unplanned end: keep the words, stop, then reload so the page shows what was saved.
async function hfFail(me,why){if(!hfLive(me))return;hfFlush(me);hfEnd(me);_hfStale=true;
 hfStat(why+' Reloading the page to show what was saved.');
 try{await me.chain}catch(e){}
 await saveSessionNow(false);
 reloadKeepingView()}
// Off: nothing more is applied. The stream closes gracefully: CloseStream, then up to
// HF_DRAIN_MS for the last final results, which join the transcript. Then save the
// transcript, and reload to show the rows when anything was written.
async function hfStop(){var me=_hf;if(!me)return;askCancel(me);_hf=null;me.draining=true;
 var b=document.getElementById('hfBtn');if(b){b.classList.remove('on');b.textContent='Hands-free'}
 hfStat('Hands-free off. Keeping the last words…');
 try{if(me.mr&&me.mr.state!=='inactive')me.mr.stop()}catch(e){}
 if(me.ws&&me.ws.readyState===1){
  await new Promise(function(r){setTimeout(r,HF_FLUSH_MS)});    // the recorder's last chunk
  await new Promise(function(r){me.drained=r;setTimeout(r,HF_DRAIN_MS);
   try{me.ws.send(JSON.stringify({type:'CloseStream'}))}catch(e){r()}})}
 hfFlush(me);hfEnd(me);hfStat('Hands-free off.');
 try{await me.chain}catch(e){}
 await saveSessionNow(false);
 if(me.wrote)reloadKeepingView()}
// Questions back (Glen, 15 November 2026: "Can Emary ask questions if something is
// said that is unclear?", then "spoken"). Only for a failure a short answer can fix: a
// BSI with the wrong count or a number out of range, a terrain phase not understood,
// "also balances" with no stress matched, a dose with no remedy. An unmatched name is
// never asked about: it keeps its words, highlighted (ruling 4).
// - One question at a time, queued, spoken only after ASK_PAUSE_MS with nothing heard.
//   The browser's own voice (speechSynthesis), never /chat/tts, which is Glen's voice.
//   With no speechSynthesis the question shows on screen only.
// - Emary is never transcribed. While she speaks and for ASK_GUARD_MS after, every
//   result is dropped, here and in the full transcript (askMuted). A late result whose
//   audio falls in that time is dropped too, by its start and duration, since Deepgram
//   answers a moment after the audio. Without headphones the microphone hears her.
//   The transcript gets one line instead: [Emary asked: ...].
// - The next utterance is the answer, through the same save path, for review. An
//   answer that starts with a cue word is a new cue, and the question is dropped. Still
//   unclear: asked once more, then given up, the words kept in the transcript.
// - "Questions: off" (remembered in this browser) logs only, as before. Stopping
//   hands-free cancels any question queued or speaking.
// tests/test_handsfree_questions_js.py runs this under node.
var ASK_PAUSE_MS=1500,ASK_GUARD_MS=500,ASK_WAIT_MS=20000,ASK_SPEAK_MAX_MS=12000;
var ASK_STORE='biofield-hf-questions',_askOn=null,_askWins=[];
function askOn(){if(_askOn!==null)return _askOn;
 try{return localStorage.getItem(ASK_STORE)!=='0'}catch(e){return true}}
function askBtnShow(){var b=document.getElementById('hfAskBtn');if(!b)return;var on=askOn();
 b.textContent='Questions: '+(on?'on':'off');try{b.setAttribute('aria-pressed',on?'true':'false')}catch(e){}}
function askToggle(){_askOn=!askOn();try{localStorage.setItem(ASK_STORE,_askOn?'1':'0')}catch(e){}
 askBtnShow();if(!_askOn&&_hf)askCancel(_hf);
 hfStat(_askOn?'Questions on: Emary asks when a number or phase is unclear.':
  'Questions off: unclear words are logged only.')}
function askShow(t){var e=document.getElementById('hfAsk');if(e)e.textContent=t?'Emary asks: '+t:''}
function askSynth(){try{return (window.speechSynthesis&&typeof SpeechSynthesisUtterance!=='undefined')?
 window.speechSynthesis:null}catch(e){return null}}
// An English voice of the browser's own, a local one first.
function askVoice(ss){var vs=[];try{vs=ss.getVoices()||[]}catch(e){}
 var en=vs.filter(function(v){return /^en/i.test(v.lang||'')});
 return en.filter(function(v){return v.localService&&/^en[-_]US/i.test(v.lang)})[0]||
  en.filter(function(v){return v.localService})[0]||en[0]||null}
// True: this result is Emary's own voice. now in a window, or its audio (start and
// duration, seconds from t0) overlapping one.
function askMuted(d,t0){var now=Date.now(),s=null,e=null;
 if(d&&t0&&typeof d.start==='number'&&typeof d.duration==='number'){s=t0+d.start*1000;e=s+d.duration*1000}
 for(var i=0;i<_askWins.length;i++){var w=_askWins[i];
  if(now>=w.from&&now<w.to)return true;
  if(s!==null&&s<w.to&&e>w.from)return true}
 return false}
// The transcript line. A line of its own: the next words start a new line.
function askNote(t){var box=document.getElementById('sessText');if(!box)return;
 _sess=box.value||'';_sess+=(_sess&&!/\\n$/.test(_sess)?'\\n':'')+'[Emary asked: '+t+']\\n';
 box.value=_sess;scheduleSessionSave()}
function askList(ns){return ns.length<2?String(ns[0]):ns.slice(0,-1).join(', ')+' and '+ns[ns.length-1]}
var _askLast={1:'What is the fourth BSI number?',2:'What are the last two BSI numbers?',
 3:'What are the last three BSI numbers?'};
// The question for a BSI not understood, from the numbers heard (bsi_heard).
function askBsi(ev){var h=(ev.heard||[]).slice(),er=ev.error||'',q={kind:'bsi',pending:'bsi',
  heard:h,loc:ev.heard_location||''};
 var c=/^heard (\\d+) number/.exec(er);
 if(c&&h.length>=1&&h.length<=3&&Number(c[1])===h.length){q.mode='missing';
  q.text='I heard '+askList(h)+'. '+_askLast[4-h.length];return q}
 var bad=-1;for(var i=0;i<h.length;i++)if(!(h[i]>=1&&h[i]<=21)){bad=i;break}
 if(/is outside 1 to 21$/.test(er)&&h.length===4&&bad>=0){q.mode='range';q.idx=bad;
  q.text='I heard '+h[bad]+'. BSI numbers go from 1 to 21. What was it?';return q}
 q.mode='again';q.text='I did not catch the BSI. Please say all four numbers.';return q}
// The four numbers once the answer's numbers are put in, or null.
function askMergeBsi(q,got){var h=q.heard.slice();
 if(q.mode==='missing'){if(got.length!==4-h.length)return null;return h.concat(got)}
 if(q.mode==='range'){if(got.length!==1)return null;h[q.idx]=got[0];return h}
 return got.length===4?got.slice():null}
// A question is raised. While an answer is being applied, the same kind of question
// is that answer still unclear: asked once more, then given up.
function hfAsk(me,q){if(!hfLive(me)||!askOn()||!q)return;
 var a=me.answering;q.tries=1;
 if(a&&a.kind===q.kind){a.followed=true;q.tries=a.tries+1}
 if(q.tries>2){hfLog('No clear answer to: '+a.text+' Kept the words in the transcript.');return}
 if(q.tries>1)me.asks.unshift(q);else me.asks.push(q);
 askNext(me)}
// The same question again, or given up.
function askAgain(me,q){me.answering=q;hfAsk(me,Object.assign({},q,{followed:false}));me.answering=null}
// Speak the next question once Glen has paused, never over him.
function askNext(me){if(!hfLive(me)||me.ask||!me.asks.length||me.askTimer)return;
 var wait=ASK_PAUSE_MS-(Date.now()-(me.heardAt||0));
 if(wait>0){me.askTimer=setTimeout(function(){me.askTimer=null;askNext(me)},Math.max(wait,20));return}
 if(me.parts.length)hfUtterance(me);      // words heard before the pause are not the answer
 askSpeak(me,me.asks.shift())}
function askSpeak(me,q){me.ask=q;q.ready=false;
 askShow(q.text);hfLog('Emary asked: '+q.text);askNote(q.text);
 var ss=askSynth(),u=null;
 if(ss){try{u=new SpeechSynthesisUtterance(q.text)}catch(e){u=null}}
 if(!u){hfStat('Questions show on screen only: this browser cannot speak.');askReady(me,q);return}
 u.lang='en-US';u.rate=1;var v=askVoice(ss);if(v){u.voice=v;u.lang=v.lang}
 var w={from:Date.now(),to:Infinity};_askWins.push(w);if(_askWins.length>20)_askWins.shift();
 me.askU=u;q.win=w;
 var done=function(){if(q.spoke)return;q.spoke=true;clearTimeout(q.cap);w.to=Date.now()+ASK_GUARD_MS;
  if(me.askU===u)me.askU=null;
  if(me.ask===q)q.readyTimer=setTimeout(function(){if(me.ask===q)askReady(me,q)},ASK_GUARD_MS)};
 u.onend=done;u.onerror=done;q.cap=setTimeout(done,ASK_SPEAK_MAX_MS);   // onend can go missing
 try{ss.speak(u)}catch(e){done()}}
function askReady(me,q){q.ready=true;q.readyAt=Date.now()}
// The question this utterance answers, if one is waiting. One not answered within
// ASK_WAIT_MS is dropped, so later talk is not taken for its answer.
function askTake(me){var q=me.ask;if(!q||!q.ready)return null;me.ask=null;askShow('');
 if(Date.now()-q.readyAt>ASK_WAIT_MS){hfLog('No answer to: '+q.text);askNext(me);return null}
 return q}
function askCancel(me){if(!me)return;try{clearTimeout(me.askTimer)}catch(e){}me.askTimer=null;
 var q=me.ask;me.asks=[];me.ask=null;askShow('');
 if(q){try{clearTimeout(q.cap);clearTimeout(q.readyTimer)}catch(e){}q.spoke=true;
  if(q.win&&q.win.to===Infinity)q.win.to=Date.now()+ASK_GUARD_MS}
 if(me.askU){me.askU=null;var ss=askSynth();try{if(ss)ss.cancel()}catch(e){}}}
function askFits(q,e){return q.kind==='bsi'?e.terrain==='bsi':q.kind==='phase'?e.terrain==='phase':
 q.kind==='also'?!!e.also_balances:e.field==='remedy'}
async function askApplyAll(me,evs){for(var i=0;i<evs.length;i++){if(!hfLive(me))return;await hfApply(me,evs[i])}}
// The utterance after a question. A cue word first: a new cue, the question dropped.
async function hfAnswer(me,q,text){if(!hfLive(me))return;
 var seg='/author/__TID__/handsfree-segment';
 var j=await post(seg,{text:text,pending:q.pending,after_remedy:false});
 if(!hfLive(me))return;
 if(!(j&&j.ok)){hfLog('Answer not read: '+text+'.');askNext(me);return}
 var evs=j.events||[],e0=evs[0];
 if(e0?!askFits(q,e0):(j.pending&&j.pending!==q.pending)){
  hfLog('New cue, so the question was dropped: '+q.text);
  me.pending=j.pending||null;me.afterRemedy=!!j.after_remedy;me.afterBsi=j.after_bsi||null;
  await askApplyAll(me,evs);hfShow(me);askNext(me);return}
 if(!e0){hfLog('Answer not clear: '+text+'.');askAgain(me,q);hfShow(me);askNext(me);return}
 me.pending=j.pending||null;me.afterRemedy=!!j.after_remedy;me.afterBsi=j.after_bsi||null;
 var ok=false,rest=evs.slice(1);me.answering=q;
 try{
  if(q.kind==='bsi'&&!e0.value){var nums=askMergeBsi(q,e0.heard||[]);
   if(!nums){hfLog('Answer not clear: '+text+'.');askAgain(me,q)}
   else{var bt='BSI '+nums[0]+' by '+nums[1]+(q.loc?' '+q.loc:'')+' to '+nums[2]+' by '+nums[3];
    var j2=await post(seg,{text:bt,pending:null,after_remedy:false});
    if(!hfLive(me))return;
    var e2=(j2&&j2.ok&&j2.events)||[];if(j2&&j2.ok)me.afterBsi=j2.after_bsi||null;
    for(var i=0;i<e2.length;i++){if(!hfLive(me))return;var r2=await hfApply(me,e2[i]);if(i===0)ok=!!r2}}}
  else if(q.kind==='remedy'){
   if(!(e0.match&&e0.match.value)){hfLog('Answer not clear: '+text+'.');askAgain(me,q)}
   else if(await hfApply(me,e0,q.target)){ok=true;
    if(q.dose||q.frequency)await hfApply(me,{field:'dose',dose:q.dose,frequency:q.frequency},q.target)}}
  else ok=!!(await hfApply(me,e0,q.target))
 }finally{me.answering=null}
 if(ok)hfLog('Answered: '+text);
 await askApplyAll(me,rest);
 hfShow(me);askNext(me)}
// handsFree:end
if(typeof window!=='undefined'&&window.addEventListener)
 window.addEventListener('load',function(){askBtnShow()});
async function interpret(){rstat('Interpreting transcript into chain rows\\u2026');
 await saveSessionNow(false);
 var r=await post('/author/__TID__/interpret',{});
 if(r.error){rstat('Interpret: '+r.error);return}
 rstat('Filled '+r.added+' row(s) \\u2014 highlighted for review; reloading\\u2026');
 setTimeout(function(){location.reload()},800)}
// Live session segments 1 to 3 (plan 2026-11-07). regulationLevel mirrors
// dashboard.terrain_phase.regulation_level; tests/test_bsi_regulation.py runs both.
// regulationLevel:begin
function bsiNum(v){var s=String(v==null?'':v).trim();if(!/^[0-9]+$/.test(s))return null;
 var n=parseInt(s,10);return (n>=1&&n<=21)?n:null}
function regulationLevel(a,b,c,d){a=bsiNum(a);b=bsiNum(b);c=bsiNum(c);d=bsiNum(d);
 if(a===null||b===null||c===null||d===null)return null;
 var names={1:'Blocked',2:'Negative',3:'Mixed',4:'Positive',5:'Optimum'},l;
 if(c===1&&d===1)l=5;
 else if(c===a&&d===b)l=1;
 else if((c>a&&d<b)||(c<a&&d>b))l=3;
 else if(c>=a&&d>=b)l=2;
 else if(c<=a&&d<=b)l=4;
 else return null;
 return [l,names[l]]}
// regulationLevel:end
// terrainSave:begin
// Every terrain save goes through ONE promise chain, so the server applies them in the
// order typed. The page shows what the server STORED (the response), never the inputs:
// window._tStored is that state, and Regulation is always computed from it.
var _tChain=Promise.resolve(),_tPending={};
var _tLabels={phase:'Terrain phase',location:'Terrain location',bsi_a:'BSI A',bsi_b:'BSI B',
 bsi_c:'BSI C',bsi_d:'BSI D',bsi:'BSI',bsi_location:'BSI location'};
var _tIds={phase:'t_phase',location:'t_location',bsi_a:'bsi_a',bsi_b:'bsi_b',bsi_c:'bsi_c',bsi_d:'bsi_d',
 bsi_location:'bsi_location'};
function tStored(){return window._tStored||{phase:null,location:'',bsi:[null,null,null,null],
 bsi_location:'',review:{}}}
// A value the hands-free recording wrote waits for review (ruling 7): highlighted,
// and an unmatched location keeps the unmatched mark too (ruling 4). The marks are
// stored, so they survive the reload; a hand edit or Confirm clears them.
function renderReview(rv){rv=rv||{};var any=false;
 Object.keys(_tIds).forEach(function(f){var el=document.getElementById(_tIds[f]);if(!el)return;
  if(rv[f]){any=true;el.classList.add('tunconf');el.title='From the hands-free recording. Check it, then edit or Confirm.'}
  else{el.classList.remove('tunconf')}
  if(f==='location'||f==='bsi_location'){if(rv[f]==='unmatched')el.classList.add('unmatched');else el.classList.remove('unmatched')}});
 var b=document.getElementById('tConfirm');if(b)b.style.display=any?'':'none'}
function tStat(t){var e=document.getElementById('tstat');if(e)e.textContent=t}
function renderRegulation(bsi){
 bsi=bsi||[null,null,null,null];
 var r=regulationLevel(bsi[0],bsi[1],bsi[2],bsi[3]);
 var out=document.getElementById('t_regulation');
 if(out)out.textContent=r?('Level '+r[0]+' · '+r[1]):'Enter all four numbers';
 var w=[],na=bsiNum(bsi[0]),nb=bsiNum(bsi[1]),nc=bsiNum(bsi[2]),nd=bsiNum(bsi[3]);
 if(na!==null&&nb!==null&&nb>na)w.push('B is greater than A');
 if(nc!==null&&nd!==null&&nd>nc)w.push('D is greater than C');
 var we=document.getElementById('t_warn');if(we)we.textContent=w.join('; ')}
function renderTerrain(st){
 window._tStored={phase:st.phase==null?null:st.phase,location:st.location||'',
  bsi:(st.bsi||[null,null,null,null]).slice(0,4),bsi_location:st.bsi_location||'',review:st.review||{}};
 var S=window._tStored,map={phase:['t_phase',S.phase],location:['t_location',S.location],
  bsi_a:['bsi_a',S.bsi[0]],bsi_b:['bsi_b',S.bsi[1]],bsi_location:['bsi_location',S.bsi_location],
  bsi_c:['bsi_c',S.bsi[2]],bsi_d:['bsi_d',S.bsi[3]]};
 Object.keys(map).forEach(function(f){var el=document.getElementById(map[f][0]);if(!el)return;
  // Leave an input alone while Glen is in it, or while a newer change to it is queued.
  if(document.activeElement===el||(_tPending[f]||0)>0)return;
  el.value=map[f][1]==null?'':String(map[f][1]);el.classList.remove('bad')});
 renderRegulation(S.bsi);if(st.review)renderReview(S.review)}
function saveTerrain(field,el){
 var v=el.value;_tPending[field]=(_tPending[field]||0)+1;tStat('Saving…');
 var run=function(){
  return Promise.resolve().then(function(){return post('/author/__TID__/terrain',{field:field,value:v})})
   .catch(function(){return {ok:false}})
   .then(function(j){_tPending[field]--;
    if(j&&j.ok){renderTerrain(j);tStat('Saved.')}
    else{el.classList.add('bad');
     tStat('Not saved: '+(_tLabels[field]||field)+((j&&j.error)?' ('+j.error+')':''));
     renderRegulation(tStored().bsi)}})};
 _tChain=_tChain.then(run,run);return _tChain}
// The hands-free recording's terrain save: the same route and the same chain, so it
// lands in order with anything typed. body carries handsfree, and field 'bsi' sends
// all four numbers at once. Answers with the server's reply.
function tSave(body){
 var run=function(){
  return Promise.resolve().then(function(){return post('/author/__TID__/terrain',body)})
   .catch(function(){return {ok:false}})
   .then(function(j){if(j&&j.ok){renderTerrain(j);tStat('Saved from the hands-free recording. Check it.')}
    else tStat('Not saved: '+(_tLabels[body.field]||body.field)+((j&&j.error)?' ('+j.error+')':''));
    return j})};
 var p=_tChain.then(run,run);_tChain=p.then(function(){},function(){});return p}
// Confirm: Glen accepts the hands-free terrain values as they stand.
function tConfirm(){
 var run=function(){
  return Promise.resolve().then(function(){return post('/author/__TID__/terrain/confirm',{})})
   .catch(function(){return {ok:false}})
   .then(function(j){if(j&&j.ok){renderTerrain(j);tStat('Confirmed.')}else tStat('Not confirmed.');return j})};
 var p=_tChain.then(run,run);_tChain=p.then(function(){},function(){});return p}
// terrainSave:end
async function delTest(){if(!confirm('Delete this entire test? This cannot be undone.'))return;
 await post('/author/__TID__/delete',{});location.href='/'}
async function confirmAll(){await post('/author/__TID__/confirm-all',{});location.reload()}
async function confirmRow(rid){await post('/author/__TID__/row/'+rid+'/confirm',{});location.reload()}
// Glen, 2026-10-01: the button shows it is working, beside it, until it finishes.
function impStat(t){var e=document.getElementById('impStat');if(e)e.textContent=t;else astat(t)}
function impBusy(on){var b=document.getElementById('impBtn');if(b)b.disabled=on;window.__impBusy=on}
async function importReveal(){
if(window.__impBusy)return;
impBusy(true);impStat('Importing\u2026');
try{await importReveal0()}catch(e){impStat('Import failed.')}
finally{impBusy(false)}
}
function impEl(tag,text,cls){var e=document.createElement(tag);if(text)e.textContent=text;
 if(cls)e.className=cls;return e}
// Resolves to {anyway:[layer key]} on Import, or null on Cancel. Built with textContent,
// so a layer title can never become markup.
function impPreview(j){return new Promise(function(done){
 var p=j.preview||{add:[],skip:[]},box=impEl('div','','imp-preview');
 var old=document.getElementById('impPreview');if(old)old.remove();box.id='impPreview';
 box.appendChild(impEl('div','This session has '+j.existing+' layer(s). '+p.add.length
  +' reveal layer(s) will be added, '+p.skip.length+' skipped as covered.','imp-head'));
 if(p.recommended_unread)box.appendChild(impEl('div','The recommended infoceuticals on the scan '
  +'could not be read, so that rule skipped nothing.','food'));
 if(p.catalog_unread)box.appendChild(impEl('div','The condition catalog could not be read, '
  +'so a heading was matched against this client\u2019s layers only.','food'));
 if(p.add.length){box.appendChild(impEl('div','Added','imp-sub'));
  p.add.forEach(function(L){box.appendChild(impEl('div',L.title+(L.remedy?' \u00b7 '+L.remedy:''),'imp-row'))})}
 var boxes=[];
 if(p.skip.length){box.appendChild(impEl('div','Skipped','imp-sub'));
  p.skip.forEach(function(L){var row=impEl('label','','imp-row');var c=impEl('input');
   c.type='checkbox';c.value=String(L.key);boxes.push(c);row.appendChild(c);
   row.appendChild(document.createTextNode(' '+L.title+(L.remedy?' \u00b7 '+L.remedy:'')));
   row.appendChild(impEl('span',L.rule+': '+L.why,'imp-why'));
   row.appendChild(impEl('span','add anyway','imp-why'));box.appendChild(row)})}
 var go=impEl('button','Import','btn'),no=impEl('button','Cancel','btn ghost');
 go.type=no.type='button';
 go.onclick=function(){box.remove();done({anyway:boxes.filter(function(c){return c.checked})
  .map(function(c){return c.value})})};
 no.onclick=function(){box.remove();done(null)};
 var bar=impEl('div','','imp-bar');bar.appendChild(go);bar.appendChild(no);box.appendChild(bar);
 var at=document.getElementById('impStat')||document.getElementById('impBtn');
 at.parentNode.insertBefore(box,at.nextSibling);impStat('Review the reveal layers below.')})}
async function importReveal0(){
  var body={};
  var j=await post('/author/__TID__/e4l/import-reveal',body);
  // An old scan is a judgement call, not a dead end: offer to import it anyway.
  if(j && j.stale){
    if(!confirm('The latest E4L scan is '+j.days_ago+' days old. Import it anyway?\\n\\n'
                +'A fresh scan takes about ten seconds — count out loud, one to ten.')){ impStat('Cancelled.'); return; }
    body.allow_stale=true;
    j=await post('/author/__TID__/e4l/import-reveal',body);
  }
  if(j && j.needs_confirm){
    // Glen, 2026-10-18: only the reveal layers no Clinical layer covers are added.
    // The preview names each skipped layer and why, with a box to add it anyway.
    var pick=await impPreview(j);
    if(!pick){ impStat('Cancelled.'); return; }
    body.force=true;body.token=j.token;body.add_anyway=pick.anyway;
    j=await post('/author/__TID__/e4l/import-reveal',body);
  }
  if(j && j.ok){
    var msg=j.stale_override?('Imported a '+j.days_ago+'-day-old scan.'):'Imported.';
    // An animal layer whose codes carry no remedy-list infoceutical imports blank
    // (Rejuvenators, MR, nutrition, environment). Say so before the page reloads.
    if(j.no_remedy_layers){
      impStat(msg+' '+j.no_remedy_layers+' layer(s) have no infoceutical on the remedy list, so their remedy is blank.');
      setTimeout(function(){location.reload()},4000);
    }else{ impStat(msg+' Reloading\u2026'); location.reload(); }
  }
  else { impStat((j&&j.reason)||'Import failed.'); }
}
// A <datalist> filters client-side over the options already loaded; it never re-queries
// on input. So these fetches must return the WHOLE list — a low cap silently drops every
// term past it (a remedy/stress alphabetically beyond the cutoff just never appears).
// Keep the limit well above the catalog (1190) and vocab (511) sizes.
async function loadLists(){
 // test_id puts this client's detected stresses first (ruling 6, "client first").
 try{const v=await (await fetch('/api/vocab?limit=5000&test_id=__TID__')).json();
  // The stress inputs' drop-down (locCombo). The full list shows at once; the
  // sections follow, as they read the profile and the scan.
  // In the server's natural order (numbers by value) until the sections arrive.
  if(!LOC_SECTIONS.all.length){LOC_SECTIONS.all=(v.vocab||[]).slice().sort(
   new Intl.Collator(undefined,{numeric:true,sensitivity:'base'}).compare);locRefresh()}}catch(e){}
 locLoad();
 try{const c=await (await fetch('/api/catalog?limit=5000')).json();
  document.getElementById('catalog').innerHTML=(c.catalog||[]).map(function(x){return opt(x.name||'')}).join('')}catch(e){}
}
// locCombo:begin
// Glen, 15 Nov 2026: the Location drop-down in three sections, "SPIRIT ... stresses
// added in the live session, then a space, then MIND ... the Clinical stress patterns,
// then another space, then BODY ... the purple findings from the E4L scan, then
// another space before the full list". Glen then ruled "all": every stress input on
// the page. A <datalist> cannot show headings or gaps, so this is a small drop-down of
// its own. Any input with data-loccombo gets one, also inputs added later. Typing
// filters every section; a heading stays only while its section has a match. Arrow
// keys and Enter pick, a click picks, Escape closes. Headings, gaps and "none yet" are
// never picked. A pick fires the input's change, so it saves as typing does, and text
// not on the list still saves. The input itself is not moved or wrapped: the list hangs
// off <body>, so mic buttons, expand buttons and drag targets beside it are untouched.
// Glen, 15 Nov 2026: BODY has mixed-case subheads (Causal chain, Infoceuticals, Body
// stresses, Psyche: the server's body_groups), the full list is headed ALL STRESSES,
// and a stress already on a layer (on_layer) is greyed in every section, still pickable.
var LOC_SECTIONS={spirit:[],spirit_heads:[],mind:[],body:[],body_groups:[],on_layer:[],all:[],
 errors:{}};
var LOC_HEADS=[['spirit','SPIRIT'],['mind','MIND'],['body','BODY']];
var LOC_COMBOS=[];
// Case, spaces and punctuation ignored, as stress_key on the server: typing "ed1 so"
// finds "ED1: Source", and a stored "ED1 Source" is the same item.
function locNorm(s){return String(s==null?'':s).toLowerCase().replace(/[^0-9a-z]+/g,' ').trim()}
function locEsc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;')
 .replace(/>/g,'&gt;').replace(/"/g,'&quot;')}
function locUniq(list){var seen={},out=[];(list||[]).forEach(function(x){var k=locNorm(x);
 if(k&&!seen[k]){seen[k]=1;out.push(String(x).trim())}});return out}
// The rows to draw, in order: {kind:'head'|'sub'|'opt'|'none'|'gap', text, sec}, and
// done:true on an option already on a layer.
function locRows(secs,q){secs=secs||{};var k=locNorm(q),rows=[],err=secs.errors||{},done={};
 (secs.on_layer||[]).forEach(function(x){var n=locNorm(x);if(n)done[n]=1});
 function hit(x){return !k||locNorm(x).indexOf(k)>=0}
 function opt(x,sec){var r={kind:'opt',text:x,sec:sec};if(done[locNorm(x)])r.done=true;return r}
 LOC_HEADS.forEach(function(h){
  // A subhead stays only while its group has a match, as a heading does.
  var bg=h[0]==='body'?(secs.body_groups||[]):[];
  var groups=bg.length?bg.map(function(g){return [g[0],locUniq(g[1]).filter(hit)]})
   :[['',locUniq(secs[h[0]]).filter(hit)]];
  var n=0;groups.forEach(function(g){n+=g[1].length});
  if(k&&!n)return;
  rows.push({kind:'head',text:h[1],sec:h[0]});
  if(!n)rows.push({kind:'none',sec:h[0],
   text:err[h[0]]?'could not be read':'none yet'});
  groups.forEach(function(g){if(!g[1].length)return;
   if(g[0])rows.push({kind:'sub',text:g[0],sec:h[0]});
   g[1].forEach(function(x){rows.push(opt(x,h[0]))})});
  rows.push({kind:'gap',sec:h[0]})});
 var all=locUniq(secs.all).filter(hit);
 if(all.length)rows.push({kind:'head',text:'ALL STRESSES',sec:'all'});
 all.forEach(function(x){rows.push(opt(x,'all'))});
 if(k&&!rows.length)rows.push({kind:'none',text:'no match',sec:''});
 return rows}
// A pick is typing plus leaving the field: input handlers (dirtyLayer, clinicalStressTyped)
// and change handlers (saveTerrain, saveClinicalStress) run as they would by hand.
function locFire(inp){['input','change'].forEach(function(t){
 try{inp.dispatchEvent(new Event(t,{bubbles:true}))}
 catch(e){var f=inp['on'+t];if(typeof f==='function')f.call(inp)}})}
function locCombo(inp,o){o=o||{};
 var lb=document.createElement('div'),id=(inp.id||'loc')+'_lb';
 lb.id=id;lb.className='loclist';lb.setAttribute('role','listbox');lb.hidden=true;
 (document.body||document.documentElement).appendChild(lb);
 if(inp.hasAttribute&&inp.hasAttribute('list'))inp.removeAttribute('list');
 inp.setAttribute('role','combobox');inp.setAttribute('aria-autocomplete','list');
 inp.setAttribute('aria-expanded','false');inp.setAttribute('aria-controls',id);
 inp.setAttribute('autocomplete','off');
 var c={inp:inp,lb:lb,rows:[],active:-1,open:false,picking:false};
 function opts(){var out=[];c.rows.forEach(function(r,i){if(r.kind==='opt')out.push(i)});return out}
 c.render=function(){c.rows=locRows(LOC_SECTIONS,inp.value);
  if(c.active>=c.rows.length||(c.active>=0&&c.rows[c.active].kind!=='opt'))c.active=-1;
  lb.innerHTML=c.rows.map(function(r,i){
   if(r.kind==='head')return '<div class=lochead role=presentation>'+locEsc(r.text)+'</div>';
   if(r.kind==='sub')return '<div class=locsub role=presentation>'+locEsc(r.text)+'</div>';
   if(r.kind==='gap')return '<div class=locgap role=presentation aria-hidden=true></div>';
   if(r.kind==='none')return '<div class=locnone role=presentation>'+locEsc(r.text)+'</div>';
   return '<div class="locopt'+(i===c.active?' locact':'')+(r.done?' locdone':'')+
    '" role=option id='+id+'_o'+i+' data-i='+i+(r.done?' title="Already on a layer"':'')+
    ' aria-selected='+(i===c.active?'true':'false')+'>'+locEsc(r.text)+'</div>'}).join('');
  if(c.active>=0)inp.setAttribute('aria-activedescendant',id+'_o'+c.active);
  else inp.removeAttribute('aria-activedescendant')};
 c.place=function(){if(!inp.getBoundingClientRect)return;var r=inp.getBoundingClientRect();
  lb.style.left=Math.round(r.left)+'px';lb.style.top=Math.round(r.bottom+2)+'px';
  lb.style.minWidth=Math.round(Math.max(r.width,220))+'px'};
 c.show=function(){if(!inp.isConnected&&inp.isConnected!==undefined){c.hide();return}
  c.open=true;lb.hidden=false;inp.setAttribute('aria-expanded','true');c.place();c.render()};
 c.hide=function(){c.open=false;lb.hidden=true;c.active=-1;inp.setAttribute('aria-expanded','false');
  inp.removeAttribute('aria-activedescendant')};
 c.pick=function(i){var r=c.rows[i];if(!r||r.kind!=='opt')return;
  inp.value=r.text;c.hide();c.picking=true;try{locFire(inp)}finally{c.picking=false}};
 c.move=function(d){var os=opts();if(!os.length)return;var at=os.indexOf(c.active);
  at=at<0?(d>0?0:os.length-1):Math.max(0,Math.min(os.length-1,at+d));c.active=os[at];c.render()};
 inp.addEventListener('focus',function(){c.show()});
 inp.addEventListener('input',function(){if(c.picking)return;c.active=-1;c.show()});
 inp.addEventListener('blur',function(){setTimeout(function(){c.hide()},150)});
 // Capture phase: it runs before the input's own onkeydown, so Enter on a highlighted
 // item picks it, and only Enter with nothing highlighted reaches that handler (add).
 inp.addEventListener('keydown',function(e){
  if(e.key==='ArrowDown'||e.key==='ArrowUp'){e.preventDefault();if(!c.open)c.show();
   c.move(e.key==='ArrowDown'?1:-1);return}
  if(e.key==='Escape'){if(c.open){e.preventDefault();c.hide()}return}
  if(e.key==='Enter'){if(c.open&&c.active>=0){e.preventDefault();
    if(e.stopImmediatePropagation)e.stopImmediatePropagation();c.pick(c.active);return}
   c.hide();if(o.onEnter){e.preventDefault();o.onEnter(inp)}}},true);
 // mousedown, not click: it lands before the input's blur closes the list.
 lb.addEventListener('mousedown',function(e){var t=e.target;
  t=t&&t.closest?t.closest('[data-i]'):t;if(!t||!t.dataset||t.dataset.i==null)return;
  e.preventDefault();c.pick(Number(t.dataset.i))});
 LOC_COMBOS.push(c);return c}
function locInit(){[].slice.call(document.querySelectorAll('input[data-loccombo]')).forEach(function(inp){
 if(inp.dataset.locReady)return;inp.dataset.locReady='1';
 locCombo(inp,inp.id==='spiritAdd'?{onEnter:function(){spiritAddNow()}}:{})})}
function locRefresh(){LOC_COMBOS.forEach(function(c){if(c.open)c.render()})}
// Layer cards, groups and the stress panel are drawn after load: give theirs one too.
function locWatch(){if(typeof MutationObserver==='undefined'||!document.body)return;
 var due=false;new MutationObserver(function(){if(due)return;due=true;
  setTimeout(function(){due=false;locInit()},0)}).observe(document.body,{childList:true,subtree:true});
 window.addEventListener('scroll',function(){LOC_COMBOS.forEach(function(c){if(c.open)c.place()})},true);
 window.addEventListener('resize',function(){LOC_COMBOS.forEach(function(c){if(c.open)c.place()})})}
async function locLoad(){
 try{var j=await (await fetch('/api/vocab?limit=5000&sections=1&test_id=__TID__')).json();
  if(j&&j.all){LOC_SECTIONS={spirit:j.spirit||[],spirit_heads:j.spirit_heads||[],
   mind:j.mind||[],body:j.body||[],
   body_groups:j.body_groups||[],on_layer:j.on_layer||[],all:j.all||[],
   errors:j.errors||{}};locRefresh()}}catch(e){}
 return LOC_SECTIONS}
// Glen, 15 Nov 2026: "Add a section to add stresses to the SPIRIT stress list". The
// same route as the stress panel's own Add (source 'manual', a SPIRIT source).
function spiritStat(t){var e=document.getElementById('spiritStat');if(e)e.textContent=t}
async function spiritAddNow(){var inp=document.getElementById('spiritAdd');if(!inp)return;
 var v=(inp.value||'').trim();
 if(!v){spiritStat('Type or pick a stress first. Nothing added.');return}
 // A layer head shown in SPIRIT is not a stored stress yet, so it can still be added.
 var head={};(LOC_SECTIONS.spirit_heads||[]).forEach(function(x){head[locNorm(x)]=1});
 var had={};(LOC_SECTIONS.spirit||[]).forEach(function(x){if(!head[locNorm(x)])had[locNorm(x)]=1});
 if(had[locNorm(v)]){spiritStat('Already in SPIRIT: '+v+'. Nothing added.');return}
 spiritStat('Adding…');
 var j=null;try{j=await post('/author/__TID__/stress/add',{label:v})}catch(e){j=null}
 if(!(j&&j.ok)){spiritStat('Not added: '+((j&&j.error)||'the server did not answer'));return}
 var name=j.label||v;
 if(had[locNorm(name)]){spiritStat('Already in SPIRIT: '+name+'. Nothing added.');return}
 await locLoad();
 var heads={};(LOC_SECTIONS.spirit_heads||[]).forEach(function(x){heads[locNorm(x)]=1});
 var now=!heads[locNorm(name)]&&(LOC_SECTIONS.spirit||[]).some(function(x){return locNorm(x)===locNorm(name)});
 if(now){inp.value='';spiritStat('Added to SPIRIT: '+name)}
 else spiritStat('Already a stress on this test outside SPIRIT: '+name+'. Nothing added.');
 if(typeof loadStress==='function')try{loadStress()}catch(e){}}
// locCombo:end
locInit();locWatch();
function setPhase(p){window._phase=p;
 document.getElementById('phaseCap').className=(p==1?'btn':'btn ghost');
 document.getElementById('phaseBal').className=(p==2?'btn':'btn ghost');
 document.getElementById('phaseAct').textContent=(p==1?'Capture stresses → list':'Interpret → fill fields')}
async function phaseRun(){if((window._phase||1)==1){captureStresses()}else{interpret()}}
async function captureStresses(){rstat('Capturing stresses from transcript…');
 await saveSessionNow(false);
 var j=await post('/author/__TID__/capture-stresses',{});
 if(j.error){rstat('Capture: '+j.error);return}
 rstat('Added '+j.added+' stress(es).');loadStress()}
function mstat(t){var e=document.getElementById('minestat');if(e)e.textContent=t}
async function mineProfile(){mstat('Mining the profile for stresses…');
 try{var j=await post('/author/__TID__/mine-profile',{})}
 catch(e){mstat('Mine profile failed: the server returned an error ('+e.message+').');return}
 if(j.error){mstat('Mine profile: '+j.error+(j.added>0?' Added '+j.added+' before that.':''));if(j.added>0)loadStress();return}
 mstat(j.added?'Added '+j.added+' stress(es) from the profile.':'No new stresses found in the profile.');loadStress()}
async function mineComms(){mstat('Mining recent comms for stresses…');
 try{var j=await post('/author/__TID__/mine-comms',{})}
 catch(e){mstat('Mine comms failed: the server returned an error ('+e.message+').');return}
 if(j.error){mstat('Mine comms: '+j.error+(j.added>0?' Added '+j.added+' before that.':''));if(j.added>0)loadStress();return}
 mstat(j.added?'Added '+j.added+' stress(es) from recent comms.':'No new stresses found in recent comms.');loadStress()}
function pstat(t){var e=document.getElementById('pastestat');if(e)e.textContent=t}
async function minePaste(btn){var box=document.getElementById('pasteNotes'),text=box?box.value:'';
 if(!text.trim()){pstat('Paste some notes first.');return}
 pstat('Finding stresses in the pasted notes…');if(btn)btn.disabled=true;
 try{var j;try{j=await post('/author/__TID__/mine-paste',{text:text})}
  catch(e){pstat('Pasted notes failed: the server returned an error ('+e.message+').');return}
  var sk=j.skipped?' Skipped '+j.skipped+' that looked like copied text.':'';
  if(j.added>0)loadStress();
  if(j.error){pstat('Pasted notes: '+j.error+(j.added>0?' Added '+j.added+' before that.':'')+sk);return}
  // Conditions and medicines wait in the records box for Add or Not relevant.
  var cl=j.offered?' Offered '+j.offered+' condition(s) or medicine(s) for review under the Clinical Summary.':'';
  if(j.already)cl+=' Already listed: '+j.already+'.';
  if(j.clinical_note)cl+=' '+j.clinical_note;
  if(j.offered){try{window.refreshRecords&&window.refreshRecords()}catch(e){}}
  if(box.value===text&&!j.keep_notes)box.value='';
  pstat((j.added?'Added '+j.added+' stress(es) from the pasted notes.':'No new stresses found in the pasted notes.')+sk+cl)}
 finally{if(btn)btn.disabled=false}}
async function loadClinicalProposals(){
 var box=document.getElementById('clinicalProposals');if(!box)return;
 try{var j=await (await fetch('/author/__TID__/clinical-proposals')).json(),items=j.items||[];
  if(!items.length){box.innerHTML='';return}
  box.innerHTML='<div class=proposal-head><b>Proposed from communications</b>'+
   '<span>Confirm each describes the client, or is marked as family history.</span></div>'+
   items.map(function(x,i){return '<div class=proposal-row><div><b>'+_esc(x.label)+'</b>'+
    '<div class=proposal-evidence>'+_esc(x.evidence)+(x.when?' · '+_esc(x.when):'')+'</div></div>'+
    '<div class=proposal-actions><button class=btn data-i="'+i+'" data-status=accepted>Add</button>'+
    '<button class="btn ghost" data-i="'+i+'" data-status=dismissed>Not relevant</button></div></div>'}).join('');
  box.querySelectorAll('button[data-i]').forEach(function(btn){btn.onclick=async function(){
   var x=items[Number(btn.dataset.i)];btn.disabled=true;
   var r=await post('/author/__TID__/clinical-proposals',{label:x.label,evidence:x.evidence,status:btn.dataset.status});
   if(r.ok&&btn.dataset.status==='accepted'){location.reload()}else if(r.ok){btn.closest('.proposal-row').remove()}
   else{btn.disabled=false}}})
 }catch(e){box.innerHTML=''}}
async function pullIntakePriorities(){
 var rows=[].slice.call(document.querySelectorAll('.intake-list li:not(.here)'));
 if(!rows.length)return;
 var names=rows.map(function(li){
  var n=li.cloneNode(true),note=n.querySelector('.intake-note');
  if(note)note.remove();return (n.textContent||'').trim()}).filter(Boolean);
 var btn=document.querySelector('.intake-head .btn');
 if(btn){btn.disabled=true;btn.textContent='Adding '+names.length+'…'}
 // Sequential, so the accepted order IS the intake's form order. The checklist
 // appends accepted labels in the order they were accepted.
 for(var i=0;i<names.length;i++){
  var j=await post('/author/__TID__/clinical-items',{action:'add',label:names[i]});
  if(!j.ok){if(btn){btn.disabled=false;btn.textContent='Pull '+names.length+' from intake'}
   alert(j.error||('Could not add "'+names[i]+'"'));return}}
 location.reload()}
async function combineIntakeItems(btn){
 var li=btn.closest('li'),pick=li.querySelector('.intake-combine-pick');
 var survivor=btn.dataset.survivor, absorbed=(pick&&pick.value||'').trim();
 if(!absorbed){alert('Pick the intake item to fold into this one.');return}
 // Glen, 2026-10-22: a combine is for this client unless "for every client" is ticked.
 // The intake list has no per-client combine: pull both in and use the row's own.
 var every=li.querySelector('.combine-all-box');
 if(!(every&&every.checked)){alert('This combine changes every client, so tick "for every client" first. '
   +'For this client only, pull both into the Clinical Summary, then combine the rows there.');return}
 if(!confirm('For every client: combine "'+absorbed+'" into "'+survivor+'"? They become one condition '
   +'on every client, and pull in as a single row. This can be undone.'))return;
 var shown=prompt('Name for the combined condition. This name is used for every client.',
                  survivor+' + '+absorbed);
 if(shown===null)shown='';
 btn.disabled=true;
 var j=await post('/author/__TID__/clinical-items/combine',
                  {absorbed:absorbed,survivor:survivor,display:shown});
 if(j.ok)location.reload();else{btn.disabled=false;alert(j.error||'Could not combine.')}}
// `into` (Glen, 2026-10-18): this row folds into the picked one, which survives.
async function combineClinicalItems(btn,into){
 var row=btn.closest('.clinical-item'),pick=btn.parentNode.querySelector('select');
 var picked=(pick&&pick.value||'').trim();
 var survivor=into?picked:row.dataset.label, absorbed=into?row.dataset.label:picked;
 if(!picked){alert(into?'Pick the row to fold this one into.':'Pick the row to fold into this one.');return}
 // Glen, 2026-10-22: this client only unless "for every client" is ticked. For one
 // client the absorbed row goes under the survivor as a detail; no alias is written.
 var every=btn.parentNode.querySelector('.combine-all-box');
 if(!(every&&every.checked)){
  if(!confirm('For this client only: put "'+absorbed+'" under "'+survivor+'" as a detail? '
    +'No other client changes. Taking it back out returns the row.'))return;
  btn.disabled=true;
  var d=await post('/author/__TID__/clinical-groups/place-row',{row:absorbed,topics:[survivor]});
  if(d.ok)location.reload();else{btn.disabled=false;alert(d.error||'Not combined.')}
  return}
 if(!confirm('For every client: combine "'+absorbed+'" into "'+survivor+'"? They become one condition '
   +'on every client, and "'+absorbed+'" stops appearing on its own. Its remembered '
   +'remedies move across. This can be undone.'))return;
 // Glen, 2026-09-16: suggest a name he can edit. Cancel leaves the survivor's own name,
 // which is what happened before this existed. The name is shown, never stored as the
 // label: everything recorded against either condition keys off the canonical one.
 var suggested=survivor+' + '+absorbed;
 var shown=prompt('Name for the combined condition. This name is used for every client.',
                  suggested);
 if(shown===null)shown='';
 btn.disabled=true;
 var j=await post('/author/__TID__/clinical-items/combine',
                  {absorbed:absorbed,survivor:survivor,display:shown});
 if(j.ok)location.reload();else{btn.disabled=false;alert(j.error||'Could not combine.')}}
async function clinicalToStresses(){
 var s=document.getElementById('clin2stat');s.textContent=' adding…';
 var j=await post('/author/__TID__/clinical-items/to-stresses',{});
 if(!j.ok){s.textContent=j.error||'Could not add them.';return}
 var bits=[];
 bits.push(j.added.length+' added from '+j.checked+' checked');
 if(j.no_pattern&&j.no_pattern.length)bits.push(j.no_pattern.length+' have no stress pattern yet: '+j.no_pattern.join(', '));
 s.textContent=' '+bits.join(' · ');
 loadStress()}
async function balanceAll(){
 var s=document.getElementById('balstat'),out=document.getElementById('balresult');
 s.textContent=' grouping…';out.innerHTML='';
 var j=await post('/author/__TID__/balance-all',{});
 if(!j.ok){s.textContent=j.error||'Could not group them.';return}
 s.textContent=' '+j.layers.length+' layers from '+j.stresses+' stresses';
 var h='';
 j.layers.forEach(function(L,i){
  h+='<div style="margin-top:6px"><b>Layer '+(i+1)+'</b> &mdash; '+_esc(L.why)+'<br>';
  h+=L.members.map(function(m){return '&nbsp;&nbsp;'+_esc(m.name)+
     (m.source&&m.source!=='scan'?' <span class=pill>'+_esc(({paste:'Pasted notes'})[m.source]||m.source)+'</span>':'')}).join('<br>');
  h+='</div>'});
 if(j.existing_layers)h+='<div style="margin-top:8px">This intake already has '+
   j.existing_layers+' layer(s); these would be added after them.</div>';
 h+='<div class=btnrow style="margin-top:8px">'+
    '<button class="btn" onclick="balanceAllApply('+(j.existing_layers||0)+')">'+
    'Add these '+j.layers.length+' layers</button></div>';
 out.innerHTML=h}
async function balanceAllApply(existing){
 if(!confirm('Add these layers to the causal chain? Nothing is balanced yet — you '
   +'still pick remedies afterwards.'))return;
 var j=await post('/author/__TID__/balance-all',{apply:true,force:true});
 if(j.ok){location.reload()}else{alert(j.error||'Could not add them.')}}
// Glen, 2026-10-24: include or leave out Spirit, Mind and Body before adding. All
// start included, except Body when the client's latest scan is not fresh.
var _progInc=null;
async function program(mode,inc){
 var s=document.getElementById('progstat'),out=document.getElementById('progresult');
 s.textContent=' building…';out.innerHTML='';
 var j=await post('/author/__TID__/program',inc?{mode:mode,include:inc}:{mode:mode});
 if(!j.ok){s.textContent=j.error||'Could not build it.';return}
 if(!inc&&j.body_fresh===false)return program(mode,{spirit:true,mind:true,body:false});
 _progInc=j.include||{spirit:true,mind:true,body:true};
 var n=j.remedies.length;
 s.textContent=' '+mode+': '+n+' remed'+(n===1?'y':'ies')+
   (j.transcript_layers?', '+j.transcript_layers+' from the transcript':'');
 var h='';
 j.stages.forEach(function(st){
  var on=_progInc[st.stage]!==false;
  h+='<div style="margin-top:6px"><label class=prog-inc><input type=checkbox data-stage="'+
     _esc(st.stage)+'" data-mode="'+_esc(mode)+'"'+(on?' checked':'')+
     ' onchange="programToggle(this)"> <b>'+_esc(st.stage)+'</b></label>'+
     (st.stage==='body'&&j.body_fresh===false?' <span class=food>'+_esc(j.scan_note||'No fresh scan')+'</span>':'')+'<br>';
  if(!on){h+='&nbsp;&nbsp;<span class=food>left out</span><br></div>';return}
  // Spirit leads with the layers already in the causal chain (Glen 2026-10-03).
  var ex=(st.stage==='spirit')?(j.existing||[]):[];
  ex.forEach(function(e){
   h+='&nbsp;&nbsp;Layer '+_esc(String(e.layer==null?'':e.layer))+': '+_esc(e.head)+
      (e.remedy?' &rarr; '+_esc(e.remedy):'')+' <span class=pill>already in the chain</span><br>'});
  if(!ex.length&&!st.picks.length&&!st.suppressed.length)h+='&nbsp;&nbsp;nothing here<br>';
  st.picks.forEach(function(p){
   h+='&nbsp;&nbsp;'+_esc(p.remedy)+' <span class=pill>'+
      _esc((p.covers||[]).join(', '))+'</span><br>'});
  st.suppressed.forEach(function(d){
   h+='&nbsp;&nbsp;<span class=food>'+_esc(d.label)+' &mdash; already addressed by '+
      _esc(d.by)+' ('+_esc(d.on)+')</span><br>'});
  h+='</div>'});
 if(j.existing_layers)h+='<div style="margin-top:8px">This intake already has '+
   j.existing_layers+' layer(s); these would be added after them.</div>';
 h+='<div class=btnrow style="margin-top:8px"><button class="btn" data-mode="'+
    _esc(mode)+'" onclick="programApply(this.dataset.mode)">Add this '+_esc(mode)+
    ' program</button></div>';
 out.innerHTML=h}
function programToggle(box){var inc={};
 document.querySelectorAll('#progresult input[data-stage]').forEach(function(b){inc[b.dataset.stage]=b.checked});
 program(box.dataset.mode,inc)}
async function programApply(mode){
 if(!confirm('Add this '+mode+' program to the causal chain?'))return;
 var j=await post('/author/__TID__/program',{mode:mode,apply:true,force:true,
   include:_progInc||{spirit:true,mind:true,body:true}});
 if(j.ok){location.reload()}else{alert(j.error||'Could not add it.')}}
var _cluDigest='';
async function clinicalLayersUpdate(){
 var st=document.getElementById('clustat'),out=document.getElementById('cluresult');
 st.textContent=' comparing…';out.innerHTML='';
 var j=await post('/author/__TID__/clinical-items/layers/update',{});
 if(!j.ok){st.textContent=j.error||'Could not compare them.';return}
 _cluDigest=j.digest;
 st.textContent=' '+j.changes.length+' change(s) proposed';
 var h='',verb={add:'Add',remove:'Remove',new:'New layer'};
 j.changes.forEach(function(c){
  var what=c.kind=='new'?_esc(c.layer)+': '+(c.remedies.length?_esc(c.remedies.join(', ')):'no remedy ticked yet')
   :_esc(c.remedy)+(c.kind=='add'?' to ':' from ')+_esc(c.layer)+(c.confirmed_layer?' (confirmed layer)':'');
  h+='<label style="display:block;margin-top:4px"><input type=checkbox class=clu-pick value="'+
   _esc(c.id)+'"'+(c.preticked?' checked':'')+'> '+verb[c.kind]+': '+what+'</label>'});
 (j.elsewhere||[]).forEach(function(e){h+='<div style="margin-top:4px">'+_esc(e.remedy)+
  ' is ticked for '+_esc(e['for'])+' but is already on '+_esc(e.layer)+', so not added again.</div>'});
 (j.stale||[]).forEach(function(s){h+='<div style="margin-top:4px">'+_esc(s.layer)+
  ': its rows are no longer ticked. Left as it is.</div>'});
 if(j.no_pattern&&j.no_pattern.length)h+='<div style="margin-top:8px">'+j.no_pattern.length+
  ' ticked with no stress pattern and no topic, so skipped: '+_esc(j.no_pattern.join(', '))+'</div>';
 if(j.changes.length)h+='<div class=btnrow style="margin-top:8px"><button class=btn '+
  'onclick="clinicalLayersUpdateApply()">Apply the ticked changes</button></div>';
 else h+='<div style="margin-top:6px">The Clinical layers already match the Clinical Summary.</div>';
 out.innerHTML=h}
async function clinicalLayersUpdateApply(){
 var chosen=[].map.call(document.querySelectorAll('.clu-pick:checked'),function(b){return b.value});
 if(!chosen.length){alert('Nothing is ticked.');return}
 var j=await post('/author/__TID__/clinical-items/layers/update',{apply:true,digest:_cluDigest,chosen:chosen});
 if(j.ok){location.reload()}else{alert(j.error||'Could not apply them.')}}
async function addClinicalItem(){
 var input=document.getElementById('clinicalNew'),label=(input&&input.value||'').trim();
 if(!label)return;
 var j=await post('/author/__TID__/clinical-items',{action:'add',label:label});
 if(j.ok)location.reload()}
async function addClinicalRemedy(btn){
 var row=btn.closest('.clinical-item'),input=row.querySelector('.clinical-custom-remedy');
 var remedy=(input.value||'').trim();if(!remedy)return;
 var j=await post('/author/__TID__/clinical-items/remedies',{action:'add',label:row.dataset.label,remedy:remedy});
 if(j.ok)location.reload();else alert(j.error||'Could not add remedy')}
async function deleteClinicalRemedy(btn){
 var row=btn.closest('.clinical-item'),remedy=btn.dataset.remedy;
 if(!confirm('Delete "'+remedy+'" from the remembered remedies for '+row.dataset.label+'?'))return;
 var j=await post('/author/__TID__/clinical-items/remedies',{action:'delete',label:row.dataset.label,remedy:remedy});
 if(j.ok)location.reload();else alert(j.error||'Could not delete remedy')}
async function loadClinicalCatalog(){
 var list=document.getElementById('clinicalCatalog');if(!list)return;
 try{var j=await (await fetch('/author/__TID__/clinical-catalog')).json();
  list.innerHTML=(j.items||[]).map(function(x){return '<option value="'+_esc(x.label)+'">'+x.remedy_count+' remedies</option>'}).join('')
 }catch(e){}
}
async function removeClinicalItem(btn){
 var row=btn.closest('.clinical-item'),label=row&&row.dataset.label;if(!label)return;
 if(!confirm('Remove "'+label+'" from this Biofield checklist?'))return;
 var j=await post('/author/__TID__/clinical-items',{action:'remove',label:label});
 if(j.ok)location.reload()}
function toggleClinicalItem(box){
 var row=box.closest('.clinical-item');if(!row)return;
 if(row.classList.contains('done')&&!box.checked){
  box.checked=true;
  alert('This issue is already assigned to a layer. Edit it in the causal chain to remove that assignment.');
  return;
 }
 row.classList.toggle('selected',box.checked);
 if(box.checked){var select=row.querySelector('.clinical-layer');if(select)select.focus();return}
 // Glen, 2026-10-16: "I can't manually uncheck the category either." Unticking the row
 // unticks its remedies and saves that; the saved ticks re-ticked it on every reload.
 [].slice.call(row.querySelectorAll('.clinical-remedy-choice:checked'))
  .forEach(function(x){x.checked=false});
 selectClinicalRemedy(box)
}
async function selectClinicalRemedy(box){
 var row=box.closest('.clinical-item');if(!row)return;
 var ung=!!(box.checked&&box.dataset.greyed);
 if(!await clinicalUngrey(box))return;
 var remedies=[].slice.call(row.querySelectorAll('.clinical-remedy-choice:checked'))
  .map(function(x){return x.value});
 var check=row.querySelector('.clinical-check');
 if(check&&!row.classList.contains('done')){check.checked=remedies.length>0}
 row.classList.toggle('selected',!row.classList.contains('done')&&remedies.length>0);
 var stat=document.getElementById('clinicalOrderStat');
 // Unticking an item by hand unticks the section's All box (the server does the same).
 if(!box.checked)clinicalAllOff(box);
 if(stat)stat.textContent='Saving remedies\u2026';
 var j=await post('/author/__TID__/clinical-items/selection',
  {label:row.dataset.label,remedies:remedies});
 if(!(j&&j.ok)&&ung)await clinicalRegrey(box);
 if(stat)stat.textContent=(j&&j.ok)?'Remedies saved':'Could not save remedy selection'}
async function approveClinicalSectionItem(btn){
 var row=btn.closest('.clinical-item');if(!row)return;btn.disabled=true;
 var j=await post('/author/__TID__/clinical-sections/approve',
  {label:row.dataset.label,section:btn.dataset.section,name:btn.dataset.name});
 if(j&&j.ok){location.reload();return}
 btn.disabled=false;var stat=document.getElementById('clinicalOrderStat');
 if(stat)stat.textContent=(j&&j.error)||'Could not approve'}
function clinicalAllOff(el){
 var sec=el.closest('.clinical-section');
 if(sec){var all=sec.querySelector('.clinical-section-allbox');if(all)all.checked=false;return}
 // The row's own tick sits outside the sections; unticking it clears every remedy,
 // so both remedy sections' All boxes go off.
 [].slice.call((el.closest('.clinical-item')||document).querySelectorAll(
  '.clinical-section[data-section=functional_formulations] .clinical-section-allbox,'+
  '.clinical-section[data-section=infoceuticals] .clinical-section-allbox'))
  .forEach(function(x){x.checked=false})}
async function clinicalSectionAll(box){
 var row=box.closest('.clinical-item'),sec=box.closest('.clinical-section');if(!row||!sec)return;
 var key=sec.dataset.section,ff=key==='functional_formulations'||key==='infoceuticals';
 // Only the items on the page: a botanical the client's switch hides is not ticked.
 // A greyed botanical is never ticked by All; its own tick unhides it.
 var names=[].slice.call(sec.querySelectorAll(ff?'.clinical-remedy-choice:not([data-greyed]):not(:disabled)':'.clinical-section-choice:not([data-greyed]):not(:disabled)'))
  .map(function(x){return ff?x.value:x.dataset.name});
 var remedies=ff?[].slice.call(row.querySelectorAll('.clinical-remedy-choice:checked'))
  .map(function(x){return x.value}):[];
 var stat=document.getElementById('clinicalOrderStat');
 if(stat)stat.textContent='Saving…';box.disabled=true;
 var j=null;
 try{j=await post('/author/__TID__/clinical-sections/all',
  {label:row.dataset.label,section:key,on:box.checked,names:names,remedies:remedies})}
 catch(e){j=null}
 box.disabled=false;
 if(!(j&&j.ok&&Array.isArray(j.checked))){box.checked=!box.checked;
  if(stat)stat.textContent=(j&&j.error)||'Could not save';return}
 // Set the ticks in place: a reload lost Glen's scroll position.
 var on={};j.checked.forEach(function(n){on[n]=true});
 if(ff){[].slice.call(row.querySelectorAll('.clinical-remedy-choice'))
   .forEach(function(x){x.checked=!!on[x.value]});
  var check=row.querySelector('.clinical-check');
  if(check&&!row.classList.contains('done'))check.checked=j.checked.length>0;
  row.classList.toggle('selected',!row.classList.contains('done')&&j.checked.length>0)}
 else{[].slice.call(sec.querySelectorAll('.clinical-section-choice'))
   .forEach(function(x){x.checked=!!on[x.dataset.name]})}
 if(stat)stat.textContent='Saved'}
async function clinicalWatch(box){
 var row=box.closest('.clinical-item');if(!row)return;
 var stat=document.getElementById('clinicalOrderStat');box.disabled=true;
 var j=null;
 try{j=await post('/author/__TID__/clinical-sections/watch',
  {label:row.dataset.label,name:box.dataset.name,on:box.checked})}
 catch(e){j=null}
 box.disabled=false;
 if(!(j&&j.ok)){box.checked=!box.checked;if(stat)stat.textContent=(j&&j.error)||'Could not save';return}
 if(stat)stat.textContent=box.checked?'Watched for purple, every client':'No longer watched'}
// Ticking a greyed item unhides it for this client first, then the tick saves as
// usual. True when the tick may go ahead. In place, so the page keeps its scroll.
async function clinicalUngrey(box){
 if(!box.checked||!box.dataset.greyed)return true;
 var row=box.closest('.clinical-item'),item=box.closest('.clinical-section-item');
 var sec=box.closest('.clinical-section');if(!row||!item||!sec)return false;
 var stat=document.getElementById('clinicalOrderStat');
 var name=box.dataset.name||box.value,j=null;
 try{j=await post('/author/__TID__/clinical-sections/unhide',
  {label:row.dataset.label,section:sec.dataset.section,name:name,on:true})}
 catch(e){j=null}
 if(!(j&&j.ok)){box.checked=false;if(stat)stat.textContent=(j&&j.error)||'Could not unhide';
  return false}
 delete box.dataset.greyed;box.removeAttribute('title');item.classList.remove('greyed');
 return true}
// The save after an unhide failed: hide it again, so an unhide never outlives the
// tick it was made for.
async function clinicalRegrey(box){
 var row=box.closest('.clinical-item'),item=box.closest('.clinical-section-item');
 var sec=box.closest('.clinical-section');box.checked=false;if(!row||!item||!sec)return;
 try{await post('/author/__TID__/clinical-sections/unhide',
  {label:row.dataset.label,section:sec.dataset.section,name:box.dataset.name||box.value,on:false})}
 catch(e){}
 box.dataset.greyed='1';item.classList.add('greyed')}
async function saveClinicalBotanical(){
 var stat=document.getElementById('clinicalOrderStat');
 if(stat)stat.textContent='Saving…';
 var j=await post('/author/__TID__/clinical-sections/botanical',
  {avoid:document.getElementById('clinicalAvoidBotanicals').checked,
   exceptions:document.getElementById('clinicalBotanicalExceptions').value});
 if(j&&j.ok){location.reload();return}
 if(stat)stat.textContent=(j&&j.error)||'Could not save'}
async function saveClinicalSectionItem(el,field){
 var row=el.closest('.clinical-item');if(!row)return;
 var ung=!!(field==='checked'&&el.checked&&el.dataset.greyed);
 if(field==='checked'&&!await clinicalUngrey(el))return;
 var body={label:row.dataset.label,section:el.dataset.section,name:el.dataset.name};
 if(field==='checked'){body.checked=el.checked;if(!el.checked)clinicalAllOff(el)}
 else if(field==='dose')body.dose=el.value;
 else{var v=(el.value||'').trim().toUpperCase();
  if(!/^[1-9X]{3}$/.test(v)){el.classList.add('bad');
   el.title='Three of 1-9 or X, such as X74';return}
  el.classList.remove('bad');body.rating=v}
 var stat=document.getElementById('clinicalOrderStat');
 if(stat)stat.textContent='Saving…';
 var j=await post('/author/__TID__/clinical-sections/pick',body);
 if(!(j&&j.ok)&&ung)await clinicalRegrey(el);
 if(stat)stat.textContent=(j&&j.ok)?'Saved':((j&&j.error)||'Could not save');
 // A new rating moves the item, so the section is redrawn in its new order.
 if(j&&j.ok&&field==='rating')location.reload()}
function clinicalStressTyped(input){
 var btn=input.closest('.clinical-item').querySelector('.clinical-stress-save');if(!btn)return;
 var now=(input.value||'').trim().toLowerCase(),was=(input.dataset.remembered||'').trim().toLowerCase();
 btn.hidden=!(now&&was&&now!==was)}
async function foldLayer(layer,rids,btn){
 btn.disabled=true;
 var j=await post('/author/__TID__/fold-duplicate',{layer:layer,rids:rids});
 if(j&&j.ok){location.reload();return}
 btn.disabled=false;alert((j&&j.error)||'Could not fold the layer')}
async function saveClinicalStress(input){
 var row=input.closest('.clinical-item');if(!row)return;
 var stat=document.getElementById('clinicalOrderStat');
 var j=await post('/author/__TID__/clinical-items/stress',
  {label:row.dataset.label,pattern:(input.value||'').trim()});
 if(j&&j.ok&&j.remembered){input.dataset.remembered=(input.value||'').trim();clinicalStressTyped(input)}
 if(stat)stat.textContent=(j&&j.ok)?'Stress pattern saved':'Could not save the stress pattern'}
async function rememberClinicalStress(btn){
 var row=btn.closest('.clinical-item'),input=row.querySelector('.clinical-stress');
 var pattern=(input.value||'').trim();if(!pattern)return;
 btn.disabled=true;
 var j=await post('/author/__TID__/clinical-items/stress',
  {label:row.dataset.label,pattern:pattern,replace:true});
 btn.disabled=false;
 if(j&&j.ok){input.dataset.remembered=pattern;clinicalStressTyped(input)}
 else alert((j&&j.error)||'Could not remember the stress pattern')}
async function balanceClinicalItem(btn){
 var row=btn.closest('.clinical-item'),label=row.dataset.label;
 var layer=Number(row.querySelector('.clinical-layer').value||0);
 var remedies=[].slice.call(row.querySelectorAll('.clinical-remedy-choice:checked'))
  .map(function(x){return x.value});
 var custom=(row.querySelector('.clinical-custom-remedy').value||'').trim();if(custom)remedies.push(custom);
 if(!layer){alert('Choose an existing layer or New layer first.');return}
 btn.disabled=true;btn.textContent='Balancing…';
 var stress=row.querySelector('.clinical-stress');
 var j=await post('/author/__TID__/clinical-items/balance',{label:label,layer:layer,
  remedies:remedies,pattern:stress?(stress.value||'').trim():''});
 if(j.ok)location.reload();else{btn.disabled=false;btn.textContent='Add to layer';alert(j.error||'Could not add item to layer')}}
function initClinicalDrag(){
 var grid=document.querySelector('.clinical-grid');if(!grid)return;var moving=null;
 grid.querySelectorAll('.clinical-item').forEach(function(row){
  row.draggable=true;
  row.addEventListener('dragstart',function(e){moving=row;row.classList.add('dragging');
   row.setAttribute('aria-grabbed','true');e.dataTransfer.effectAllowed='move'});
  row.addEventListener('dragend',function(){row.classList.remove('dragging');
   row.setAttribute('aria-grabbed','false');moving=null});
 });
 grid.addEventListener('dragover',function(e){e.preventDefault();if(!moving)return;
  var target=e.target.closest('.clinical-item');if(!target||target===moving)return;
  var r=target.getBoundingClientRect(),after=(e.clientY>r.top+r.height/2)||
   (Math.abs(e.clientY-(r.top+r.height/2))<r.height/3&&e.clientX>r.left+r.width/2);
  grid.insertBefore(moving,after?target.nextSibling:target)});
 grid.addEventListener('drop',async function(e){e.preventDefault();if(!moving)return;
  var labels=[].slice.call(grid.querySelectorAll('.clinical-item')).map(function(x){return x.dataset.label});
  var stat=document.getElementById('clinicalOrderStat');stat.textContent='Saving order…';
  var j=await post('/author/__TID__/clinical-items/order',{labels:labels});
  stat.textContent=j.ok?'Order saved':'Could not save order'});
}
// Clicking "Suggest" resolves AND persists the set per test, so it survives the
// page reloads a live biofield recording triggers.
async function suggestRemedies(){
 try{mrSetPanel(await post('/author/__TID__/remedy-set/suggest',{}))}
 catch(e){document.getElementById('suggestpanel').innerHTML=''}}
// On page load, silently restore a previously-suggested list (if one is saved for
// this test) so it stays put across a live recording.
async function suggestPreserved(){
 try{var j=await (await fetch('/author/__TID__/suggest-remedies?only_persisted=1')).json();
  if(j&&j.html)document.getElementById('suggestpanel').innerHTML=j.html}catch(e){}}
// --- Minimal-remedy set: editable + searchable + drag-reorder + persist ---
function mrNames(){return [].slice.call(document.querySelectorAll('#mrlist .mrname'))
 .map(function(i){return (i.value||'').trim()}).filter(Boolean)}
function mrSetPanel(j){if(j&&j.animal_refused&&j.animal_refused.length&&j.error)alert(j.error);if(j&&j.html!==undefined)document.getElementById('suggestpanel').innerHTML=j.html}
async function layerPick(b){mrSetPanel(await post('/author/__TID__/layer/'+b.getAttribute('data-n')+'/select',{remedy:b.getAttribute('data-remedy')}))}
async function mrSave(){mrSetPanel(await post('/author/__TID__/remedy-set',{remedies:mrNames()}))}
async function mrEdit(inp){await mrSave()}
var _mrDrag=null;
function mrDragStart(e){_mrDrag=e.currentTarget;e.currentTarget.classList.add('drag');
 if(e.dataTransfer){e.dataTransfer.effectAllowed='move';try{e.dataTransfer.setData('text','x')}catch(_){}}}
function mrDragEnd(e){e.currentTarget.classList.remove('drag');
 document.querySelectorAll('#mrlist .over').forEach(function(c){c.classList.remove('over')})}
function mrDragOver(e){e.preventDefault();var t=e.currentTarget;
 if(_mrDrag&&t!==_mrDrag&&_mrDrag.parentNode===t.parentNode)t.classList.add('over')}
function mrDragLeave(e){e.currentTarget.classList.remove('over')}
function mrDrop(e){e.preventDefault();var t=e.currentTarget;t.classList.remove('over');
 if(!_mrDrag||t===_mrDrag||_mrDrag.parentNode!==t.parentNode)return;
 var box=t.parentNode,items=[].slice.call(box.children);
 var di=items.indexOf(_mrDrag),ti=items.indexOf(t);
 box.insertBefore(_mrDrag,di<ti?t.nextSibling:t);mrSave()}
async function mrRecompute(){mrSetPanel(await post('/author/__TID__/remedy-set/recompute',{}))}
async function mrSavePattern(btn){var o=btn.textContent;btn.disabled=true;
 try{var j=await post('/author/__TID__/remedy-set/save-pattern',{remedies:mrNames()});
  btn.textContent=(j&&j.ok)?('Saved pattern \\u2713 ('+j.count+')'):('Failed: '+((j&&j.reason)||'error'))}
 catch(e){btn.textContent='Failed'}
 finally{btn.disabled=false;setTimeout(function(){btn.textContent=o},2600)}}
async function mrApplyChain(btn){btn.disabled=true;var o=btn.textContent;btn.textContent='Adding\\u2026';
 try{var j=await post('/author/__TID__/remedy-set/apply-to-chain',{remedies:mrNames()});
  if(j&&j.ok){location.reload()}else{btn.textContent='Failed';btn.disabled=false;
   setTimeout(function(){btn.textContent=o},2000)}}
 catch(e){btn.textContent='Failed';btn.disabled=false}}
// Append a single suggested remedy as a new layer at the bottom of the chain now.
async function mrAddOne(btn){var row=btn.closest('.mrrow');var inp=row?row.querySelector('.mrname'):null;
 var rem=inp?(inp.value||'').trim():'';if(!rem){return}
 btn.disabled=true;var o=btn.textContent;btn.textContent='\\u2026';
 try{var j=await post('/author/__TID__/remedy-set/add-one',{remedy:rem});
  if(j&&j.ok){location.reload()}else{btn.textContent=o;btn.disabled=false;if(j&&j.error)alert(j.error)}}
 catch(e){btn.textContent=o;btn.disabled=false}}
loadLists();
loadE4L();
loadStress();
suggestPreserved();
setPhase(1);
restoreDepth();
restoreView();
</script>"""


def _row_inputs(p, l):
    layer = "" if l.get("layer") is None else _e(str(l.get("layer")))
    g = lambda k: _e(l.get(k) or "")
    def _wrap(inp):
        # wide, wrapping cell + a ⤢ button that reveals the full value (long stress /
        # remedy names clip inside the input; hover title + click-to-expand show all).
        return (f"<td class=wrapcell><span class=cellwrap>{inp}"
                f"<button type=button class=xpand onclick=\"xpand(this)\" "
                f"title=\"Show full text\">&#8690;</button><div class=full></div></span></td>")
    head = f'<input id="{p}_head" data-loccombo value="{g("head")}" title="{g("head")}">'
    most = f'<input id="{p}_most" data-loccombo value="{g("most_affected")}" title="{g("most_affected")}">'
    remedy = (f'<input id="{p}_remedy" list="catalog" value="{g("remedy")}" '
              f'title="{g("remedy")}" onchange="fillDose(\'{p}\')">')
    return (
        f'<td><input id="{p}_layer" class="lyr" value="{layer}"></td>'
        + _wrap(head) + _wrap(most) + _wrap(remedy)
        + f'<td><input id="{p}_dosage" value="{g("dosage")}"></td>'
        + f'<td><input id="{p}_frequency" value="{g("frequency")}"></td>'
        + f'<td><input id="{p}_timing" value="{g("timing")}"></td>')


_PRL_CHOICES = (
    ("bare", "List it bare"),
    ("foods", "Add dietary suggestions"),
    ("nutrients", "Add nutrients"),
    ("omit", "Leave it out"),
)


def _prl_preview(entry, choice):
    if choice == "foods":
        bits = [f"Emphasize: {_e(i['name'])} <span class=food>({_e(i['condition'])})</span>"
                for i in entry["foods"]["emphasize"]]
        bits += [f"Avoid: {_e(i['name'])} <span class=food>({_e(i['condition'])})</span>"
                 for i in entry["foods"]["avoid"]]
    else:
        bits = [f"{_e(i['name'])}" + (f", {_e(i['dose'])}" if i.get("dose") else "")
                + f" <span class=food>({_e(i['condition'])})</span>" for i in entry["nutrients"]]
    return "".join(f"<li>{b}</li>" for b in bits)


def render_prl_section(view):
    """PRL products by the scan's focus areas (Glen, 2026-10-17). Each area has a
    group box, an All box and one box per product; ratings sort each area."""
    view = view or {}
    areas = view.get("areas") or []
    title = "<div class=food style='font-weight:600'>PRL supplements</div>"
    if not areas:
        return (f"<div class=prl-section style='margin-top:8px'>{title}"
                "<div class=food>This scan hits none of the PRL focus areas.</div></div>")
    out = []
    for a in areas:
        fa = _e(str(a["focus_area_id"]))
        items = ""
        for i in a["items"]:
            name = _e(i["name"])
            why = " · ".join(x for x in (i.get("reason"), i.get("source")) if x)
            flags = ""
            if i.get("lowers_bp"):
                flags += "<span class=clinical-section-flag>lowers BP</span>"
            if i.get("botanical"):
                flags += "<span class=clinical-section-flag>botanical</span>"
            if i.get("rated") and not i.get("reviewed"):
                flags += ("<span class='clinical-section-flag unreviewed'>not reviewed</span>"
                          f"<button type=button class='btn ghost prl-approve' data-name=\"{name}\" "
                          "onclick=prlApprove(this)>Approve</button>")
            ff = i.get("ff")
            ff_html = (f"<span class=food>FF: {_e(ff['name'])} ({_e(ff['relation'])})</span>"
                       if ff else "")
            link = (f"<a href=\"{_e(i['url'])}\" target=_blank rel=noopener>{name}</a>"
                    if i.get("url") else name)
            note = f"<span class=clinical-section-note>{_e(i['note'])}</span>" if i.get("note") else ""
            # Greyed: the client's avoid-botanicals switch hides it. Its tick unhides it.
            cls = "prl-item greyed" if i.get("hidden") else "prl-item"
            items += (f"<div class='{cls}' title=\"{_e(why)}\">"
                      f"<input class=prl-rating value=\"{_e(i.get('rating') or '')}\" maxlength=3 "
                      f"size=3 placeholder='---' data-name=\"{name}\" "
                      "title='Overall, research, uniqueness. 10 is X.' "
                      f"aria-label=\"Rating for {name}\" onchange=\"prlAct(this,'rating',this.value)\">"
                      f"<label><input type=checkbox class=prl-choice data-name=\"{name}\""
                      f"{' checked' if i.get('checked') else ''} "
                      "onchange=\"prlAct(this,this.checked?'item_on':'item_off')\"> "
                      f"{link}</label>{ff_html}{flags}{note}</div>")
        if a.get("botanical_hidden"):
            n = a["botanical_hidden"]
            items += (f"<div class=food>{n} botanical product{'s' if n != 1 else ''} "
                      "greyed for this client. All skips "
                      f"{'them' if n != 1 else 'it'}; a tick unhides and selects one.</div>")
        flag = ""
        if a.get("empty"):
            linked = a.get("linked") or []
            choice = a.get("empty_choice") or ""
            radios = ""
            for key, label in _PRL_CHOICES:
                needs = key in ("foods", "nutrients")
                has = bool(a["foods"]["emphasize"] or a["foods"]["avoid"]) if key == "foods" \
                    else bool(a["nutrients"]) if key == "nutrients" else True
                off = needs and not has
                radios += (f"<label><input type=radio name=prlempty{fa} value={key}"
                           f"{' checked' if choice == key else ''}{' disabled' if off else ''} "
                           f"onchange=\"prlAct(this,'empty_choice','{key}')\"> {label}</label>")
            if not linked:
                why = ("This focus area matches none of her Clinical Summary conditions, "
                       "so there are no foods or nutrients to add.")
            elif not (a["foods"]["emphasize"] or a["foods"]["avoid"] or a["nutrients"]):
                why = (f"Matched {_e(', '.join(linked))}, but nothing is listed there yet.")
            else:
                why = f"Suggestions come from {_e(', '.join(linked))}."
            preview = ""
            if choice in ("foods", "nutrients"):
                preview = f"<ul class=prl-preview>{_prl_preview(a, choice)}</ul>"
            flag = ("<div class=prl-empty><b>Ticked with no product.</b> "
                    "Confirm how it shows in her report.<div class=prl-choices>"
                    f"{radios}</div><div class=food>{why}</div>{preview}</div>")
        out.append(
            f"<div class=prl-area data-fa=\"{fa}\"><div class=prl-head>"
            f"<label><input type=checkbox class=prl-group{' checked' if a.get('checked') else ''} "
            "onchange=\"prlAct(this,this.checked?'group_on':'group_off')\"> "
            f"<b>{_e(a['name'])}</b></label>"
            f"<label class=prl-all><input type=checkbox class=prl-allbox"
            f"{' checked' if a.get('all_on') else ''} "
            "onchange=\"prlAct(this,this.checked?'all_on':'all_off')\"> All</label>"
            f"<span class=food>{_e(str(a.get('hits')))} scan item{'s' if a.get('hits') != 1 else ''}"
            f"</span></div>{items}{flag}</div>")
    style = ("<style>.prl-area{margin:6px 0;padding:6px 8px;border:1px solid var(--line);border-radius:7px}"
             ".prl-head,.prl-item,.prl-choices{display:flex;flex-wrap:wrap;gap:4px 10px;align-items:center}"
             ".prl-item{margin:2px 0 2px 18px;font-size:12px}.prl-item.greyed>*{opacity:.45}"
             ".prl-item.greyed>label:hover{opacity:.8}.prl-item input,.prl-head input,.prl-choices input{width:auto;margin:0 3px 0 0}"
             ".prl-item input.prl-rating{width:3.6em;padding:1px 4px;font-size:11px;font-family:monospace;text-align:center;"
             "color:var(--text);background:var(--card);border:1px solid var(--line);border-radius:4px}"
             ".prl-item input.prl-rating.bad{outline:2px solid #c0392b}"
             ".prl-empty{margin:4px 0 2px 18px;padding:6px 8px;border:1px solid #a56a25;border-radius:7px;"
             "background:rgba(196,125,39,.12);font-size:12px}.prl-preview{margin:4px 0 0;padding-left:18px}"
             ".clinical-section-flag{border:1px solid var(--muted);border-radius:8px;padding:0 5px;font-size:10px}"
             ".clinical-section-flag.unreviewed{border-color:#a56a25;color:#d9a05b}"
             ".prl-approve{font-size:10px;padding:1px 6px}.clinical-section-note{font-style:italic}</style>")
    return (f"{style}<div class=prl-section style='margin-top:8px'>{title}"
            f"<div class=food>Checked products go in her report with the PRL sign-up link "
            f"{_e(view.get('prl_link') or '')}.</div>{''.join(out)}</div>")


def render_e4l_panel(ctx, prl_html=""):
    """Reference panel for the most recent E4L voice scan (fresh / stale / none).
    Always shows the scan's age + ranked findings when one exists; read-only —
    Glen's spoken testing still fills the causal chain. All scan free-text escaped."""
    ctx = ctx or {}
    status = ctx.get("status") or "none"
    color = {"fresh": "var(--ok)", "stale": "var(--accent)"}.get(status, "var(--muted)")
    icon = {"fresh": "&#9679;", "stale": "&#9888;&#65039;"}.get(status, "&#9675;")
    head = (f"<div style='display:flex;align-items:center;gap:8px;font-weight:600;color:{color}'>"
            f"<span>{icon}</span><span>{_e(ctx.get('message') or '')}</span></div>")
    date = _e(ctx.get("scan_date") or "")
    sub = (f"<div class=food style='margin-top:2px'>scan {date}</div>"
           if ctx.get("found") and date else "")
    def _list(findings):
        items = ""
        for f in findings or []:
            rank = _e(str(f.get("rank"))) if f.get("rank") is not None else ""
            desc = _e(f.get("description") or "")
            items += (f"<li><b>{_e(f.get('code') or '')}</b> {_e(f.get('name') or '')}"
                      + (f" &mdash; <span class=food>{desc}</span>" if desc else "")
                      + (f" <span class=pill>#{rank}</span>" if rank else "") + "</li>")
        return f"<ol style='margin:4px 0 0;padding-left:20px'>{items}</ol>" if items else ""

    def _section(label, sub, findings):
        if not findings:
            return ""
        return (f"<div style='margin-top:8px'><div class=food style='font-weight:600'>"
                f"{label}{(' &mdash; ' + sub) if sub else ''}</div>{_list(findings)}</div>")

    # Two lists: infoceuticals Glen balances vs. ER/MR "stresses" (info only). Fall
    # back to splitting `findings` by group for any caller that didn't pre-split.
    info = ctx.get("infoceuticals")
    stress = ctx.get("stresses")
    if info is None and stress is None:
        allf = ctx.get("findings") or []
        info = [f for f in allf if f.get("group") != "stress"]
        stress = [f for f in allf if f.get("group") == "stress"]
    body = (_section("Infoceuticals", "", info)
            + (prl_html or "")
            + _section("Stresses", "information only, no balancing vial", stress))
    note = ("<div class=food style='margin-top:6px'>Reference only &mdash; your spoken "
            "testing fills the chain.</div>") if ctx.get("found") else ""
    days = ctx.get("days_ago")
    if ctx.get("found") and days is not None and days < 7:
        imp = ("<button class='btn' id=impBtn onclick=importReveal()>Import Reveal &rarr; Causal Chain</button>"
               " <span id=impStat class=food></span>")
    elif ctx.get("found"):
        imp = (f"<button class='btn' disabled title='Refresh to a scan under 7 days old'>"
               f"Import Reveal &rarr; Causal Chain</button>"
               f"<span class=food>scan is {_e(str(days))} days old</span>")
    else:
        imp = ""
    check = ("<div class=btnrow style='margin-top:8px'>"
             "<button class='btn ghost' onclick=checkE4L()>Check E4L now</button>"
             f"{imp}"
             "<span id=e4lchk class=food></span></div>")
    return (f"<div class=card style='border-left:3px solid {color}'>"
            "<div class=food style='text-transform:uppercase;font-size:11px;letter-spacing:.08em'>"
            f"Recent E4L voice scan</div>{head}{sub}{body}{note}{check}</div>")


def _depth_select(rid, side, current, depth_values):
    opts = "<option value=''>&mdash;</option>"
    for v in depth_values or []:
        sel = " selected" if (current is not None and int(current) == v["rank"]) else ""
        opts += f"<option value='{v['rank']}'{sel}>{_e(v['value'])}</option>"
    return (f"<select data-rid=\"{_e(str(rid))}\" data-side=\"{side}\" onchange=\"saveDepth(this)\" "
            f"style='font-size:12px;max-width:170px'>{opts}</select>")


def group_layers(layers):
    """Group ordered chain rows into layer cards. Rows sharing a non-empty head are
    one layer (a layer can carry several remedies); empty-head rows stand alone.
    Groups keep first-appearance order and get a 1-based display number."""
    groups, by_head = [], {}
    for l in layers or []:
        head = (l.get("head") or "").strip()
        key = head.lower() if head else None
        g = by_head.get(key) if key is not None else None
        if g is None:
            g = {"head": head, "most_affected": (l.get("most_affected") or "").strip(),
                 "stored_layer": l.get("stored_layer", l.get("layer")),
                 "zone": l.get("zone") or "top", "rows": []}
            groups.append(g)
            if key is not None:
                by_head[key] = g
        elif not g["most_affected"] and (l.get("most_affected") or "").strip():
            g["most_affected"] = (l.get("most_affected") or "").strip()
        g["rows"].append(l)
    for i, g in enumerate(groups, 1):
        g["layer"] = i
        # The card's Balanced box (Glen, 14 November 2026): ticked when every row is.
        g["balanced"] = bool(g["rows"]) and all(r.get("layer_balanced") for r in g["rows"])
    return groups


def render_chain_table(layers, with_depth_badge=False):
    """Read-only Causal Chain table, grouped by layer to match the editor's cards:
    each layer's number/Head/Tail span (rowspan) its remedy rows. Shared by the
    internal viewer and the clean report/PDF."""
    rows = ""
    for g in group_layers(layers):
        n = len(g["rows"]) or 1
        for i, l in enumerate(g["rows"]):
            badge = ""
            if with_depth_badge and l.get("depth_status") == "shallow":
                badge = (f"<br><span class=warn>&#9888; may not reach "
                         f"{_e(l.get('depth_need') or 'this depth')}</span>")
            lead = ""
            if i == 0:
                lead = (f"<td class=lyr rowspan={n}>{_e(str(g['layer']))}</td>"
                        f"<td rowspan={n}>{_e(g['head'])}</td>"
                        f"<td rowspan={n}>{_e(g['most_affected'])}</td>")
            rows += ("<tr>" + lead +
                     f"<td>{_e(l.get('remedy') or '')}{badge}</td>"
                     f"<td>{_e(l.get('dosage') or '')}</td>"
                     f"<td>{_e(l.get('frequency') or '')}</td>"
                     f"<td>{_e(l.get('timing') or '')}</td></tr>")
    return ("<table><tr><th>Layer</th><th>Head</th><th>Tail</th><th>Remedy</th>"
            "<th>Dosage</th><th>Frequency</th><th>Timing</th></tr>" + rows + "</table>")


def _xwrap(inp):
    """An input plus the ⤢ expand affordance (reveals long values)."""
    return (f"<span class=cellwrap>{inp}<button type=button class=xpand onclick=\"xpand(this)\" "
            "title='Show full text'>&#8690;</button><div class=full></div></span>")


def _bottles_chip(remedy, bottles_by_remedy):
    """"11 bottles" beside a remedy, or "0 bottles" for one never bought.

    Glen, 2026-09-16, wanted the number where the decision is made, not only in the
    Previously-dispensed panel he has to open — and explicitly wanted a ZERO on a
    product never purchased before, rather than a blank. A blank is ambiguous: it
    reads as "no history looked up" as easily as "never had it"."""
    name = (remedy or "").strip().lower()
    if not name:
        return ""      # no remedy chosen yet, so there is nothing to count
    n = (bottles_by_remedy or {}).get(name) or 0
    cls = "chip" if n else "chip zerobuy"
    return (f"<span class='{cls}' title='Bottles this client has bought before'>"
            f"{n} bottle{'' if n == 1 else 's'}</span>")


def _invoice_qty_input(p, l):
    """Bottles to bill for this line (Glen 2026-09-25). Blank bills 1. Only on a
    line with a remedy: an empty line has nothing to invoice."""
    return (f"<label class=food title='Bottles to put on the invoice. Blank bills 1. "
            f"The chip to the right counts bottles this client bought before.'>invoice qty "
            f"<input id=\"{p}_billqty\" class=bq type=number min=1 max=24 step=1 "
            f"value=\"{_e(str(l.get('bottles') or ''))}\" placeholder=1 "
            f"style='width:3.2em' oninput=\"dirtyRow(this)\"></label>")


def _remedy_line(l, depth_values, only_remedy=False, bottles_by_remedy=None):
    rid = _e(str(l.get("rid") or ""))
    p = "r" + rid
    g = lambda k: _e(l.get(k) or "")
    unconf = " unconf" if l.get("confirmed") == 0 else ""
    confirm_btn = (f"<button class=chip onclick=\"confirmRow('{rid}')\">&#10003; confirm</button> "
                   if l.get("confirmed") == 0 else "")
    depth = ("<span class=dcol><span class=food>depth</span> "
             + _depth_select(l.get("rid"), "stress", l.get("stress_depth"), depth_values)
             + _depth_select(l.get("rid"), "remedy", l.get("remedy_depth"), depth_values) + "</span>")
    remedy = (l.get("remedy") or "").strip()
    remove_buttons = (f"<button class='btn ghost' onclick=\"delRow('{rid}',false)\">Remove remedy</button>"
                      if remedy else "")
    if only_remedy:
        remove_buttons += (f"<button class='btn ghost danger' "
                           f"onclick=\"delRow('{rid}',true)\">Remove layer</button>")
    return (f"<div class='rline{unconf}' data-rid=\"{rid}\">"
            f"<input id=\"{p}_remedy\" class=rem list=catalog value=\"{g('remedy')}\" "
            f"title=\"{g('remedy')}\" oninput=\"dirtyRow(this)\" onchange=\"fillDose('{p}')\">"
            f"<input id=\"{p}_dosage\" class=dz value=\"{g('dosage')}\" placeholder=dose oninput=\"dirtyRow(this)\">"
            f"<input id=\"{p}_frequency\" class=dz value=\"{g('frequency')}\" placeholder=freq oninput=\"dirtyRow(this)\">"
            f"<input id=\"{p}_timing\" class=dz value=\"{g('timing')}\" placeholder=timing oninput=\"dirtyRow(this)\">"
            + (_invoice_qty_input(p, l) if remedy else "")
            + depth +
            f"<button class=chip onclick=\"fillDose('{p}',true)\">dose</button>"
            f"<button class=chip onclick=\"suggestFor(this,'{p}')\">uses</button>"
            f"{_bottles_chip(remedy, bottles_by_remedy)}"
            f"{confirm_btn}"
            f"<button class='btn savebtn saved' data-dirty=Update onclick=\"saveRemedy('{rid}',this)\">Saved &#10003;</button>"
            + remove_buttons +
            f"<span id=\"{p}_sug\" class=food style='flex-basis:100%'></span></div>")


def _mic_button(input_id, kind, label):
    """The small mic beside one field: a short recording fills that field alone
    (live session part 2a, ruling 1)."""
    return (f"<button type=button class=mic data-mic=\"{input_id}\" title=\"{label}\" "
            f"aria-label=\"{label}\" onclick=\"recField('{input_id}','{kind}')\">&#127908;</button>")


def _new_remedy_line(gid, add_label):
    return (f"<div class=rline data-new=1>"
            f"<input id={gid}_nr_remedy class=rem list=catalog placeholder='add a remedy…' "
            f"onchange=\"fillDose('{gid}_nr')\">"
            + _mic_button(f"{gid}_nr_remedy", "remedy", "Speak a remedy") +
            f"<input id={gid}_nr_dosage class=dz placeholder=dose>"
            f"<input id={gid}_nr_frequency class=dz placeholder=freq>"
            f"<input id={gid}_nr_timing class=dz placeholder=timing>"
            f"<button class=btn onclick=\"addRemedy('{gid}')\">{add_label}</button></div>")


def _render_layer_rail(groups):
    """Compact left-hand column of numbered layer chips, drag-reorderable, that
    mirrors the cards. Clicking a chip scrolls its card into view."""
    items = ""
    for gi, g in enumerate(groups):
        gid = "g" + str(gi)
        rids = ",".join(str(r.get("rid")) for r in g["rows"] if r.get("rid") is not None)
        head = _e((g["head"] or "").strip() or "(no head)")
        items += (f"<div class=railitem draggable=true data-gid={gid} data-rids=\"{rids}\" "
                  "ondragstart=dragStart(event) ondragend=dragEnd(event) ondragover=dragOver(event) "
                  "ondragleave=dragLeave(event) ondrop=drop(event) "
                  f"onclick=\"focusCard('{gid}')\" title=\"{head}\">"
                  f"<span class=rnum>{g['layer']}</span><span class=rhead>{head}</span></div>")
    return f"<div id=layerrail class=rail>{items}</div>"


def _covered_html(stresses, layer=None):
    """Inline 'balances:' chips of the stresses a layer's remedies cover."""
    stresses = stresses or []
    chips = " ".join(f"<span class=cchip>{_e(s.get('code') or '')} {_e(s.get('label') or '')}</span>"
                     for s in stresses)
    shown = chips or "<span class=food>&mdash; drag an unbalanced stress here</span>"
    add = ""
    if layer is not None:
        add = (f"<div class=stress-inline><input class=stress-add data-loccombo "
               f"placeholder='add balanced stress to layer {int(layer)}…' "
               f"onkeydown=\"if(event.key==='Enter'){{event.preventDefault();"
               f"addLayerStress(this,{int(layer)})}}\">"
               f"<button class='btn ghost' onclick=\"addLayerStress(this.previousElementSibling,"
               f"{int(layer)})\">Add stress</button></div>")
    return f"<div class=covered><span class=food>balances:</span> {shown}{add}</div>"


MOVE_LABEL_MAX = 40


def _move_target_label(group):
    """"Layer 3: Liver and gallbladder" for the Move balances list. A long heading is
    cut at a word with an ellipsis; a layer with no heading shows its number alone."""
    head = " ".join(str(group.get("head") or "").split())
    label = f"Layer {group['layer']}"
    if not head:
        return label
    if len(head) > MOVE_LABEL_MAX:
        head = head[:MOVE_LABEL_MAX].rsplit(" ", 1)[0].rstrip(" ,;:-") + "…"
    return f"{label}: {head}"


def _card_rids(group):
    """"5,6": a card's chain-row ids, as its data-rids attribute carries them."""
    return ",".join(str(r.get("rid")) for r in group["rows"] if r.get("rid") is not None)


def _no_pattern_heads(items):
    try:
        from dashboard.biofield_clinical_head_term import no_pattern_heads
        return no_pattern_heads(items)
    except Exception:
        return set()


def _no_pattern_flag(head, tail, no_pattern_heads):
    """A card whose Head or any Tail item is a Clinical Summary condition's full
    wording, because the condition has no stored pattern yet (Glen, 2026-10-20;
    review round 2: a Tail item counts too)."""
    if not no_pattern_heads:
        return ""
    from dashboard.biofield_clinical_checklist import _norm
    from dashboard.biofield_clinical_head_term import NO_PATTERN_FLAG
    from dashboard.biofield_stress import split_field
    items = [head] + split_field(tail, no_pattern_heads.values())
    if not any(_norm(i) in no_pattern_heads for i in items if (i or "").strip()):
        return ""
    return f"<div class='warn no-pattern-flag'>{_e(NO_PATTERN_FLAG)}</div>"


def _render_chain_cards(report, depth_values, covered_by_layer=None,
                        bottles_by_remedy=None, no_pattern_heads=None):
    covered_by_layer = covered_by_layer or {}
    cards = ""
    groups = group_layers(report.get("layers") or [])
    for gi, g in enumerate(groups):
        gid = "g" + str(gi)
        rids = ",".join(str(r.get("rid")) for r in g["rows"] if r.get("rid") is not None)
        he, me, n = _e(g["head"]), _e(g["most_affected"]), g["layer"]
        stored_layer = _e(str(g.get("stored_layer") or n))
        remedy_rows = [r for r in g["rows"] if (r.get("remedy") or "").strip()]
        only_remedy = len(remedy_rows) <= 1
        lines = "".join(_remedy_line(r, depth_values, only_remedy=only_remedy,
                                     bottles_by_remedy=bottles_by_remedy)
                        for r in g["rows"])
        head_in = ("<span class=fieldmic>" + _xwrap(
            f'<input id={gid}_head data-loccombo value="{he}" title="{he}" '
            'oninput="dirtyLayer(this)">')
            + _mic_button(f"{gid}_head", "head", "Speak the Head") + "</span>")
        tail_in = ("<span class=fieldmic>" + _xwrap(
            f'<input id={gid}_most data-loccombo value="{me}" title="{me}" '
            'oninput="dirtyLayer(this)">')
            + _mic_button(f"{gid}_most", "tail", "Speak the Tail") + "</span>")
        bal = " checked" if g.get("balanced") else ""
        card_cls = "'lcard lbalanced'" if g.get("balanced") else "lcard"
        balanced_box = (f"<label class=lbal><input type=checkbox id={gid}_balanced{bal} "
                        f"onchange=\"setLayerBalanced('{gid}',this.checked)\"> Balanced</label>")
        source_layer = int(g.get("stored_layer") or n)
        # Glen, 2026-10-19: "show the name of the layer in addition to the number."
        # data-rids carries the destination card's rows: a card can span several
        # stored layer numbers, so the number alone does not name all of it.
        targets = "".join(
            f"<option data-rids='{_e(_card_rids(other))}' "
            f"value='{int(other.get('stored_layer') or other['layer'])}'>"
            f"{_e(_move_target_label(other))}</option>"
            for other in groups if other["layer"] != n)
        consolidate = (
            f"<span class=consolidate><select id={gid}_consolidate>"
            f"<option value=''>Move balances to…</option>{targets}</select> "
            f"<button class='btn ghost' onclick=\"consolidateBalances({source_layer},{n},document.getElementById('{gid}_consolidate'))\">"
            "Consolidate balances</button></span>" if targets else "")
        cards += (
            f"<div class={card_cls} draggable=true "
            f"data-gid={gid} data-rids=\"{rids}\" "
            "ondragstart=dragStart(event) ondragend=dragEnd(event) ondragover=dragOver(event) "
            "ondragleave=dragLeave(event) ondrop=drop(event)>"
            "<div class=lhdr><span class=grip title='Drag to reorder'>&#10303;</span>"
            f"<span class=lnum>{n}</span><div class=htfields>"
            f"<label>Head</label>{head_in}"
            f"<label>Tail</label>{tail_in}"
            f"</div><input type=hidden id={gid}_layer value=\"{stored_layer}\"></div>"
            + _no_pattern_flag(g["head"], g["most_affected"], no_pattern_heads)
            + lines + _covered_html(covered_by_layer.get(n), n) + _new_remedy_line(gid, "Add remedy") +
            f"<div class=lfoot><span class=food>Layer {n}</span>{balanced_box}{consolidate}"
            f"<button class='btn ghost savebtn saved' data-dirty='Update layer' "
            f"onclick=\"saveLayer('{gid}',this)\">Saved &#10003;</button></div></div>")
    # trailing card to start a brand-new layer
    cards += (
        "<div class=lcard data-gid=gnew data-nodrop=1><div class=lhdr><span class=lnum>+</span>"
        "<div class=htfields>"
        "<label>Head</label><span class=fieldmic><input id=gnew_head data-loccombo "
        "placeholder='new layer stress (head)'>"
        + _mic_button("gnew_head", "head", "Speak the Head") + "</span>"
        "<label>Tail</label><span class=fieldmic><input id=gnew_most data-loccombo "
        "placeholder='most affected (tail)'>"
        + _mic_button("gnew_most", "tail", "Speak the Tail") + "</span>"
        "</div><input type=hidden id=gnew_layer value=''></div>"
        + _new_remedy_line("gnew", "Add layer") + "</div>")
    return cards


def _fee_js():
    """The Fee panel's script. Shared by every exit from render_fee_panel so
    toggleNoCharge is defined even when courtesy pricing is unavailable."""
    return (
        "<script>"
        "function orderToken(kind){if(!window.__ORDER_TOKEN_BASE){"
        "try{window.__ORDER_TOKEN_BASE=crypto.randomUUID()}"
        "catch(e){window.__ORDER_TOKEN_BASE='a-'+Date.now()+'-'+Math.random().toString(36).slice(2)}}"
        "return window.__ORDER_TOKEN_BASE+':'+kind}"
        "function preFee(v){document.getElementById('fee_amt').value=v;}"
        # author base: works on /author/<id> AND the /author/<id>/invoice-view page
        "function _abase(){return location.pathname.replace(/\\/$/,'').replace(/\\/invoice-view$/,'');}"
        "function feeSwap(u){var b=document.getElementById('fee_amt');"
        "var body=u.indexOf('clear')>-1?{}:{dollars:b.value,note:document.getElementById('fee_note').value};"
        "fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})"
        ".then(r=>r.json()).then(j=>{if(j.html){document.getElementById('feepanel').outerHTML=j.html;}"
        "else{document.getElementById('feestat').textContent=j.error||'error';}});}"
        "function toggleNoCharge(box){var on=box.checked;"
        "fetch(_abase()+'/fee/no-charge',{method:'POST',"
        "headers:{'Content-Type':'application/json'},body:JSON.stringify({on:on})})"
        ".then(r=>r.json()).then(j=>{document.getElementById('feestat').textContent="
        "j.ok?(j.no_charge?'No charge for this analysis':'Analysis will be charged')"
        ":(j.error||'error');if(!j.ok){box.checked=!on;}})"
        ".catch(function(){box.checked=!on;"
        "document.getElementById('feestat').textContent='Could not save';});}"
        "function setFee(){feeSwap(_abase()+'/fee');}"
        "function clearFee(){feeSwap(_abase()+'/fee/clear');}"
        "function viewInvoice(){var btn=document.getElementById('viewinvbtn');"
        "var s=document.getElementById('invstat');var w=window.open('about:blank','_blank');"
        "btn.disabled=true;s.textContent=' finding invoice...';"
        "fetch(_abase()+'/invoice/view').then(r=>r.json()).then(function(j){"
        "btn.disabled=false;s.textContent='';if(j.ok&&j.print_url){w.location=j.print_url;}"
        "else{if(w)w.close();s.textContent=j.error||'No invoice found.';}})"
        ".catch(function(){btn.disabled=false;if(w)w.close();s.textContent='Could not find invoice.';});}"
        "function setInvoiceEditMode(j){var b=document.getElementById('invoicebtn');"
        "if(!b||!j||!j.edit_url)return;b.textContent='Edit invoice \\u2192';b.dataset.editUrl=j.edit_url;}"
        "function detectInvoice(){fetch(_abase()+'/invoice/status').then(r=>r.json()).then(function(j){"
        "if(j.ok&&j.exists)setInvoiceEditMode(j);}).catch(function(){});}"
        "function invoiceAction(){var b=document.getElementById('invoicebtn');"
        "if(b.dataset.editUrl){window.open(b.dataset.editUrl,'_blank');return;}createInvoice();}"
        "function publishInvoice(oid,btn){var t=btn.textContent;btn.disabled=true;btn.textContent='publishing...';"
        "fetch(_abase()+'/invoice/publish',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({order_id:oid})})"
        ".then(r=>r.json()).then(function(j){if(j.ok){btn.textContent='Published to portal \\u2713';}"
        "else{btn.disabled=false;btn.textContent=t;alert(j.error||'Publish failed.');}})"
        ".catch(function(){btn.disabled=false;btn.textContent=t;alert('Could not reach the app.');});}"
        "function supplyMonths(){var e=document.getElementById('supplymonths');"
        "var n=e?parseInt(e.value,10):1;return (n===2||n===3)?n:1;}"
        "function createInvoice(){var btn=document.getElementById('invoicebtn');"
        "var s=document.getElementById('invstat');"
        "var out=document.getElementById('invresult');btn.disabled=true;s.textContent=' working...';out.textContent='';"
        "fetch(_abase()+'/invoice',{method:'POST',"
        "headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({idempotency_key:orderToken('invoice'),supply_months:supplyMonths()})})"
        ".then(r=>r.json()).then(j=>{s.textContent='';btn.disabled=false;"
        "if(!j.ok){out.textContent=j.error||'Could not create the invoice.';return;}"
        "var parts=[];"
        "if(j.print_url){parts.push('<a href=\"'+j.print_url+'\" target=_blank>Open invoice (view / print / PDF)</a>');}"
        "if(j.orders_url){parts.push('<a href=\"'+j.orders_url+'\" target=_blank>Edit in Orders</a>');}"
        "else if(j.order_id){parts.push('Order #'+j.order_id+' (edit on the Orders board)');}"
        "else if(j.external_ref){parts.push('Order '+j.external_ref+' created (open it in Orders).');}"
        "parts.push('Added '+j.added+' line(s)'+(j.total_dollars?', total $'+j.total_dollars:''));"
        "if(j.skipped&&j.skipped.length){parts.push('Not added (add manually in Orders): '+j.skipped.join(', '));}"
        "if(j.warning){parts.push(j.warning);}"
        "out.innerHTML=parts.join(' &middot; ');setInvoiceEditMode(j);"
        "if(j.order_id){var pb=document.createElement('button');pb.className='btn';pb.textContent='Publish invoice to portal';"
        "pb.onclick=function(){publishInvoice(j.order_id,pb);};out.appendChild(document.createElement('br'));out.appendChild(pb);}})"
        ".catch(function(){btn.disabled=false;s.textContent='';out.textContent='Could not reach the app to create the invoice.';});}"
        "function loadCarer(){var row=document.getElementById('carerrow');if(!row)return;"
        "fetch(_abase()+'/caregiver-billing').then(r=>r.json()).then(function(j){"
        "var cs=(j&&j.caregivers)||[];if(!j.ok||!cs.length){row.style.display='none';return;}"
        "row.innerHTML='';cs.forEach(function(c){var l=document.createElement('label');"
        "l.style.marginRight='14px';var b=document.createElement('input');b.type='checkbox';"
        "b.checked=(j.remembered===c);b.onchange=function(){setCarer(c,b.checked);};"
        "l.appendChild(b);l.appendChild(document.createTextNode(' Bill with '+c+\"'s invoice\"));"
        "row.appendChild(l);});var n=document.createElement('span');n.id='carerstat';n.className='food';"
        "row.appendChild(n);row.style.display='';}).catch(function(){row.style.display='none';});}"
        "function setCarer(c,on){var s=document.getElementById('carerstat');if(s)s.textContent=' saving...';"
        "fetch(_abase()+'/caregiver-billing',{method:'POST',headers:{'Content-Type':'application/json'},"
        "body:JSON.stringify({caregiver_email:c,on:on})}).then(r=>r.json()).then(function(j){"
        "if(!j.ok){alert(j.error||'Could not save.');}loadCarer();"
        "var s2=document.getElementById('carerstat');if(s2&&j.ok)s2.textContent=on?"
        "' remembered: invoices go onto '+c+\"'s order\":' this client is billed on their own';})"
        ".catch(function(){alert('Could not reach the app.');loadCarer();});}"
        "detectInvoice();loadCarer();"
        "</script>")



def render_fee_panel(state):
    """The Fee card on the authoring page: value + standard + this client's fee,
    with set/clear controls. Renders from a build_fee_state() dict."""
    from dashboard.biofield_fee import cents_to_dollars
    val = cents_to_dollars(state["value_cents"])
    std = cents_to_dollars(state["standard_cents"])
    head = (f"<div class=card id=feepanel><h2>Fee</h2>"
            f"<p class=sub>Value ${val} &middot; standard charge ${std}. "
            "Set a courtesy below; it applies automatically when you create the invoice in console. "
            "This panel does not invoice.</p>")
    # Distinct from a $0 courtesy: a $0 line still earns the included month, because
    # the benefits follow the LINE, not the amount. This omits the line. Courtesy
    # pricing needs the console; this does not, so it renders on every exit below.
    no_charge_html = (
        "<div class=btnrow style='margin-top:8px'><label style='font-weight:600'>"
        f"<input type=checkbox id=fee_no_charge{' checked' if state.get('no_charge') else ''} "
        "onchange=toggleNoCharge(this)> No charge for this analysis</label>"
        "<span class=food>Leaves it off the invoice entirely, so it earns no membership "
        "or member pricing.</span></div>")
    if not state["has_email"]:
        return (head + "<div class=food>Add a client email in the header to set a fee.</div>"
                + no_charge_html + _fee_js() + "</div>")
    if not state["available"]:
        return (head + "<div class=food>Pricing unavailable (couldn't reach console).</div>"
                + no_charge_html + _fee_js() + "</div>")
    cc = state["courtesy_cents"]
    if cc is None:
        cur = f"<div class=food>This client: <b>Standard: ${std}</b></div>"
        clear = ""
    else:
        note = f" &middot; {_e(state['note'])}" if state["note"] else ""
        cur = f"<div class=food>This client: <b>Courtesy: ${cents_to_dollars(cc)}</b>{note}</div>"
        clear = ("<button class='btn ghost' onclick=clearFee()>Clear &rarr; back to standard</button>")
    # Prefill the amount + note fields with the currently-set courtesy so the panel
    # visibly confirms the saved value after "Set courtesy" (empty fields read as unsaved).
    amt_val = cents_to_dollars(cc) if cc is not None else ""
    note_val = _e(state["note"]) if cc is not None and state["note"] else ""
    controls = (
        "<div class=btnrow style='margin-top:8px'>"
        f"<label>Courtesy $</label><input id=fee_amt value=\"{amt_val}\" style='width:100px' inputmode=decimal>"
        f"<label>Note</label><input id=fee_note value=\"{note_val}\" style='width:200px'>"
        "<button class=btn onclick=setFee()>Set courtesy</button>" + clear + "</div>"
        "<div class=btnrow style='margin-top:4px'>"
        "<button class='btn ghost' onclick='preFee(697)'>$697 courtesy</button>"
        "<button class='btn ghost' onclick='preFee(100)'>$100 special</button>"
        "<button class='btn ghost' onclick='preFee(0)'>$0 comp</button>"
        "<span id=feestat class=food></span></div>"
        + no_charge_html +
        "<div class=btnrow style='margin-top:10px'>"
        # Rule C (Glen, 2026-10-23): "supply length of 1, 2, or 3 months would be a
        # selection where we click 'Add remedies to invoice'". Bottles multiply by it,
        # and the membership grant at payment follows it.
        "<label for=supplymonths>Supply</label>"
        "<select id=supplymonths><option value=1 selected>1 month</option>"
        "<option value=2>2 months</option><option value=3>3 months</option></select>"
        "<button class=btn id=invoicebtn onclick=invoiceAction()>Create invoice &rarr;</button>"
        # Glen, 2026-09-16. The raise already refreshes the remedies onto an OPEN order
        # in place, keeping its number, its link and any line added by hand. But once an
        # invoice existed, detectInvoice relabelled the only button "Edit invoice" and
        # sent it to the console, so there was no way left to push the remedies from here.
        "<button class='btn ghost' id=addremedybtn onclick=createInvoice()>"
        "Add remedies to invoice &rarr;</button>"
        "<button class='btn ghost' id=viewinvbtn onclick=viewInvoice()>View invoice &rarr;</button>"
        "<span id=invstat class=food></span></div>"
        # Bill with caregiver (Glen, 2026-09-19): filled in by loadCarer() only when a
        # caregiver may pay for this client. Ticking it is remembered for future invoices.
        "<div class=btnrow id=carerrow style='margin-top:6px;display:none'></div>"
        "<div id=invresult class=food style='margin-top:6px'></div>")
    return head + cur + controls + _fee_js() + "</div>"


def _summary_bottles_chip(name, bottles_by_remedy, unavailable=False):
    """"3 bottles" beside a remedy in the Clinical Summary, when it was bought before.

    Glen, 2026-09-18: "the numbers also need to show in the clinical summary for
    remedies that have been previously used."

    A ZERO IS SHOWN, not a blank. Glen, 2026-09-18: "Need zeroes in Clinical summary on
    remedies never purchased."

    I first hid the chip on a zero, reading "for remedies that have been previously used"
    as scoping WHICH remedies get a number. It scoped which ones have a number worth
    reading. The rule is the same one he gave for the chain card on 2026-09-16 and it was
    right both times: a blank reads as "no history looked up" as easily as "never had it",
    and on a candidate list that ambiguity is worse, not better, because there are more
    rows to misread.

    When the history could not be READ at all, say so. Absent that, an unbought remedy and
    an unreachable server look identical, which is the exact bug the dispensed panel had.
    """
    if unavailable:
        return (" <span class=clinical-bottles-unknown title='Order history could not be "
                "read, so this is not a count of zero'>history unavailable</span>")
    n = (bottles_by_remedy or {}).get((name or "").strip().lower()) or 0
    cls = "clinical-bottles" if n else "clinical-bottles zerobuy"
    return (f" <span class='{cls}' title='Bottles this client has bought before'>"
            f"{n} bottle{'' if n == 1 else 's'}</span>")


def _clinical_sections_html(sections, remedy_choice):
    """The five sections of one Clinical Summary row. Each item shows its rating as
    three digits (10 as X) that Glen can retype for this client; nutrients carry an
    editable dose; Fullscript items link to the store front door only."""
    from dashboard.biofield_clinical_sections import (
        DOSED_SECTIONS, FULLSCRIPT, HEALING_TOOLS, INFOCEUTICALS, REMEDY_SECTIONS,
        fullscript_store_url)
    out = []
    for section in sections:
        key, title = section.get("key"), section.get("title") or ""
        bits = []
        for entry in section.get("items") or []:
            name = entry.get("name") or ""
            rating = entry.get("rating") or ""
            why = " · ".join(x for x in (entry.get("reason"), entry.get("source")) if x)
            rating_box = (f"<input class=clinical-section-rating value=\"{_e(rating)}\" "
                          "maxlength=3 size=3 placeholder='---' "
                          f"data-section=\"{_e(key)}\" data-name=\"{_e(name)}\" "
                          "title='Overall, research, uniqueness. 10 is X.' "
                          f"aria-label=\"Rating for {_e(name)}\" "
                          "onchange=saveClinicalSectionItem(this,'rating')>")
            flags = ""
            if entry.get("lowers_bp"):
                flags += "<span class=clinical-section-flag>lowers BP</span>"
            if entry.get("botanical"):
                flags += "<span class=clinical-section-flag>botanical</span>"
            if entry.get("route"):
                # An essential oil's route, for Glen only; the client reads it in the dose.
                flags += (f"<span class=clinical-section-flag title=\"{_e(entry.get('route_reason'))}\">"
                          f"{_e(entry['route'])}</span>")
            for other in entry.get("conflicts") or []:
                flags += (f"<span class='clinical-section-flag conflict'>"
                          f"conflicts with {_e(other)}</span>")
            if not entry.get("reviewed", True):
                flags += ("<span class='clinical-section-flag unreviewed'>not reviewed</span>"
                          f"<button type=button class='btn ghost clinical-section-approve' "
                          f"data-section=\"{_e(key)}\" data-name=\"{_e(name)}\" "
                          "title='Add to the shared catalog for every client' "
                          "onclick=approveClinicalSectionItem(this)>Approve</button>")
            # Glen, 2026-10-17: "Indicate which infoceuticals are among the 5
            # recommended, and also which are purple."
            if entry.get("recommended"):
                flags += ("<span class='clinical-section-flag recommended' title='Among "
                          "the 5 infoceuticals this scan recommends'>recommended</span>")
            # Glen, 2026-10-18: "Just show an icon with the color." One per scan bar:
            # the infoceutical's own, or each field a nutrient names.
            if entry.get("colours") is not None:
                bars = [(entry.get("code") or "", entry["colours"])] if entry["colours"] else []
            else:
                bars = entry.get("scan_colours") or []
            for field, found in bars:
                for colour in found:
                    shown_colour = "grey (empty)" if colour == "grey" else colour
                    flags += (f"<span class='scan-dot {_e(colour)}' role=img "
                              f"title=\"{_e(field)}: {_e(shown_colour)} on this scan\" "
                              f"aria-label=\"{_e(field)}: {_e(shown_colour)} on this scan\">"
                              "</span>")
            if entry.get("auto_ticked"):
                flags += ("<span class='clinical-section-flag auto-tick' title='Ticked "
                          "automatically because it is purple on this scan. Untick it "
                          "and it stays unticked.'>auto: purple</span>")
            if entry.get("watch_hit"):
                flags += ("<span class='clinical-section-flag watch-hit' title='Watched: "
                          "recommend whenever it shows purple on a scan'>"
                          "watched, purple: recommend</span>")
            if "recommended" in entry and entry.get("code") == "":
                # No E4L code in the name, so the scan cannot answer for it.
                flags += ("<span class='clinical-section-flag' title='No E4L code in "
                          "this name, so the scan cannot say'>scan marks unknown</span>")
            note = (f"<span class=clinical-section-note>{_e(entry['note'])}</span>"
                    if entry.get("note") else "")
            # Glen, 2026-10-18: a botanical the switch hides shows greyed out. Ticking it
            # unhides it for this client and selects it in one step, as on PRL ("yes,
            # make Clinical Summary match PRL"). All never ticks a greyed item.
            greyed = bool(entry.get("hidden"))
            item_cls = "clinical-section-item greyed" if greyed else "clinical-section-item"
            disabled = (f" data-greyed=1 title=\"Hidden: this client avoids botanicals. "
                        f"Tick to unhide and select.\"" if greyed else "")
            if key in REMEDY_SECTIONS:
                choice = remedy_choice(name)
                if greyed:
                    choice = choice.replace("type=checkbox value=",
                                            f"type=checkbox{disabled} value=", 1)
                if key == INFOCEUTICALS:
                    # Glen, 2026-10-18: a second column of boxes. The first selects it
                    # for this Biofield; the second recommends it, for every client in
                    # this condition, whenever it shows purple on a scan.
                    watch = (f"<input class=clinical-watch type=checkbox "
                             f"data-name=\"{_e(name)}\"{' checked' if entry.get('watched') else ''} "
                             "title='Recommend whenever it shows purple on a scan, for "
                             "every client in this condition' "
                             f"aria-label=\"Watch {_e(name)} for purple\" "
                             "onchange=clinicalWatch(this)>")
                    choice = choice.replace(" onchange=selectClinicalRemedy(this)>",
                                            f" onchange=selectClinicalRemedy(this)>{watch}", 1)
                bits.append(f"<div class='{item_cls}' title=\"{_e(why)}\">"
                            f"{rating_box}{choice}{flags}{note}</div>")
                continue
            shown = _e(name)
            if key == FULLSCRIPT:
                brand = f" <span class=clinical-section-brand>{_e(entry.get('brand'))}</span>" \
                    if entry.get("brand") else ""
                shown = (f"<a href=\"{_e(fullscript_store_url())}\" target=_blank "
                         f"rel=noopener>{_e(name)}</a>{brand}")
            dose = ""
            if key in DOSED_SECTIONS:
                dose = (f"<input class=clinical-section-dose value=\"{_e(entry.get('dose') or '')}\" "
                        f"data-section=\"{_e(key)}\" data-name=\"{_e(name)}\" "
                        f"placeholder='{'Usage' if key == HEALING_TOOLS else 'Dose'}' "
                        f"aria-label=\"{'Usage' if key == HEALING_TOOLS else 'Dose'} of {_e(name)}\" "
                        "onchange=saveClinicalSectionItem(this,'dose')>")
            if "kloud_program" in entry:
                # The scan's Phase sets the program (Glen, 2026-10-18); Glen sees where from.
                dose += (f" <span class=clinical-section-program>{_e(entry['kloud_program'])}"
                         f" <span class=clinical-section-program-src>from "
                         f"{_e(entry.get('kloud_source'))}</span></span>"
                         if entry["kloud_program"] else
                         " <span class=clinical-section-program>No Kloud program: no Phase on "
                         "this or an earlier Biofield, or on the Intake form</span>")
            bits.append(
                f"<div class='{item_cls}' title=\"{_e(why)}\">{rating_box}"
                f"<label><input class=clinical-section-choice type=checkbox "
                f"data-section=\"{_e(key)}\" data-name=\"{_e(name)}\""
                f"{' checked' if entry.get('checked') else ''}{disabled} "
                f"onchange=saveClinicalSectionItem(this,'checked')> {shown}</label>"
                f"{dose}{flags}{note}</div>")
        empty = ("No common remedies recorded yet" if key in REMEDY_SECTIONS
                 else "Nothing listed yet")
        body = "".join(bits) or f"<span class=clinical-open>{empty}</span>"
        if bits:
            # Not reading a mark must not look like "not recommended" or "not purple".
            for what, why in section.get("marks_errors") or []:
                body += (f"<span class=clinical-open title=\"{_e(why)}\">{_e(what)}</span>")
        # One box ticks every item shown in the section (Glen, 2026-10-17). Unticking it
        # unticks only what it ticked; items ticked by hand stay.
        all_box = ""
        if bits:
            all_box = (f"<label class=clinical-section-all><input type=checkbox "
                       f"class=clinical-section-allbox data-section=\"{_e(key)}\""
                       f"{' checked' if section.get('all_on') else ''} "
                       "onchange=clinicalSectionAll(this)> All</label>")
        legend = ""
        if key == INFOCEUTICALS and bits:
            hits = section.get("watch_hits") or 0
            legend = ("<div class=clinical-watch-legend>First box: this Biofield. "
                      "Second box: recommend whenever purple, for every client."
                      + (f" <b>{hits} watched {'shows' if hits == 1 else 'show'} purple "
                         "on this scan.</b>" if hits else "") + "</div>")
        out.append(f"<div class=clinical-section data-section=\"{_e(key)}\">"
                   f"<div class=clinical-section-head><div class=clinical-section-title>"
                   f"{_e(title)}</div>{all_box}</div>{legend}{body}</div>")
    return "".join(out)


def _botanical_switch_html(setting):
    """Per client (Glen, 2026-10-17): hide botanical items, except named ones."""
    setting = setting or {}
    return ("<div class=clinical-botanical><label><input type=checkbox "
            f"id=clinicalAvoidBotanicals{' checked' if setting.get('avoid') else ''} "
            "onchange=saveClinicalBotanical()> Avoids botanicals</label>"
            "<label>Except <input id=clinicalBotanicalExceptions "
            f"value=\"{_e(setting.get('exceptions') or '')}\" placeholder='ginger, milk thistle' "
            "onchange=saveClinicalBotanical()></label></div>")


def render_clinical_checklist(items, layers=None, intake_priorities=None,
                             profile_unavailable=False, history_arriving=False,
                             alias_map=None,
                             display_map=None, bottles_by_remedy=None,
                             bottles_unavailable=False, free_factors=None,
                             botanical=None):
    """Scannable editable checklist; completion follows the current remedy program."""
    # The grey default in each row's pattern field, from the one function Update
    # Clinical layers and "Add to layer" also name a condition by. Imported here, as
    # below, because biofield_clinical_checklist pulls in the profile modules.
    from dashboard.biofield_clinical_checklist import default_pattern as _default_pattern
    items = items or []
    layer_groups = group_layers(layers or [])
    layer_options = []
    for group in layer_groups:
        display_number = group.get("layer")
        stored_number = group.get("stored_layer", display_number)
        if not display_number or not stored_number:
            continue
        title = (group.get("head") or "").strip()
        label = f"Layer {display_number}" + (f": {title}" if title else "")
        layer_options.append((int(stored_number), label))
    next_stored_layer = max([number for number, _ in layer_options] or [0]) + 1
    next_display_layer = len(layer_options) + 1
    checked = sum(1 for item in items if item.get("checked"))
    rows = ""
    for item in items:
        # "Done" means a remedy on the causal chain covers it. A saved tick sets
        # `checked` too (apply_selection), and reading that as done drew a ticked row as
        # layer-covered, so unticking every remedy could not untick the row (Glen,
        # 2026-10-16). Ticks alone make the row selected, which unticks freely.
        done = bool(item.get("checked")) and bool((item.get("covered_by") or "").strip())
        # A saved tick set wins over the derived coverage, so the practitioner's own
        # ticks survive the location.reload() every other action on this page fires.
        if item.get("selection_saved"):
            chosen = {str(name).strip().lower()
                      for name in item.get("selected_remedies") or [] if str(name).strip()}
        else:
            chosen = {(item.get("covered_by") or "").strip().lower()} - {""}
        cls = "clinical-item done" if done else (
            "clinical-item selected" if chosen else "clinical-item")
        # The offer to replace the standing term has to survive the reload too, so it is
        # decided here rather than only by the oninput handler.
        typed_pattern = (item.get("stress_pattern") or "").strip()
        remembered_pattern = (item.get("remembered_pattern") or "").strip()
        stress_hidden = "" if (typed_pattern and remembered_pattern and
                               typed_pattern.lower() != remembered_pattern.lower()) else " hidden"
        # Glen, 2026-09-16: fold two rows that are really one condition. The row you
        # are on survives; the one picked here is absorbed into it. Glen, 2026-10-18:
        # the second picker goes the other way, folding this row into the one picked.
        others = "".join(
            f"<option value=\"{_e(o.get('label') or '')}\">{_e(o.get('label') or '')}</option>"
            for o in items if (o.get("label") or "") != (item.get("label") or ""))
        combine_html = (
            "<span class=clinical-combine><select class=clinical-combine-pick "
            "aria-label='Condition to fold into this one'>"
            f"<option value=''>Combine another row&hellip;</option>{others}</select>"
            "<button type=button class='btn ghost' onclick=combineClinicalItems(this)>"
            "Combine into this</button>"
            "<label class=combine-all title='Off: this client only. On: every client.'><input type=checkbox class=combine-all-box> for every client</label></span>"
            "<span class=clinical-combine><select class='clinical-combine-pick clinical-combine-into' "
            "aria-label='Condition to fold this one into'>"
            f"<option value=''>Combine this into another row&hellip;</option>{others}</select>"
            "<button type=button class='btn ghost' onclick=combineClinicalItems(this,true)>"
            "Combine into that</button>"
            "<label class=combine-all title='Off: this client only. On: every client.'><input type=checkbox class=combine-all-box> for every client</label></span>") if others else ""
        remedy = (f"<span class=clinical-remedy>Layer {_e(str(item.get('layer') or '?'))} · {_e(item.get('covered_by') or '')}</span>"
                  if done else "<span class=clinical-open>Needs remedy coverage</span>")
        label = item.get("label") or ""
        # The factors grouped into this item, kept as their own list (Glen, 2026-10-16:
        # "separate"). The item's own name is what the grouping store keys on.
        item_name = label
        factor_bits = "".join(
            f"<span class=clinical-factor>{_e(f)}<button type=button class=clinical-factor-x "
            f"data-item=\"{_e(item_name)}\" data-factor=\"{_e(f)}\" "
            f"onclick=removeGroupFactor(this) title='Take this factor out of the item' "
            f"aria-label=\"Remove {_e(f)}\">&times;</button></span>"
            for f in item.get("factors") or [])
        # Search the intake's free factors, or type a new one (Glen, 2026-10-16).
        add_factor = (f"<span class=clinical-factor-new><input class=clinical-factor-add "
                      f"list=groupFactorOptions data-item=\"{_e(item_name)}\" "
                      "placeholder='Add a factor&hellip;' autocomplete=off "
                      "aria-label='Search or type a factor to add to this item' "
                      "onkeydown=\"if(event.key==='Enter'){event.preventDefault();"
                      "addGroupFactor(this)}\"><button type=button class='btn ghost' "
                      "onclick=addGroupFactor(this.previousElementSibling)>+ Factor</button></span>")
        # Glen, 2026-10-19 (Action 1): put this row under one or more others as a
        # detail, for this client only. Combine stays for names that mean the same.
        topic_boxes = "".join(
            f"<label><input type=checkbox class=clinical-detail-topic "
            f"value=\"{_e(o.get('label') or '')}\"> {_e(o.get('label') or '')}</label>"
            for o in items if (o.get("label") or "") != label)
        detail_html = (
            f"<details class=clinical-detail-move data-row=\"{_e(label)}\">"
            "<summary>Make this a detail under another row&hellip; (this client only)</summary>"
            f"<div class=clinical-detail-topics>{topic_boxes}</div>"
            "<input class=clinical-detail-new placeholder='or a new topic&hellip;' "
            "aria-label='A new topic to put this row under' autocomplete=off>"
            "<button type=button class='btn ghost' onclick=placeClinicalRow(this)>"
            "Move, for this client only</button></details>")
        factors_html = (f"<div class=clinical-factors>Factors: {factor_bits}{add_factor}</div>"
                        f"{detail_html}")
        def remedy_choice(name, extra=""):
            return (f"<label><input class=clinical-remedy-choice type=checkbox value=\"{_e(name)}\""
                    f"{' checked' if name.strip().lower() in chosen else ''}"
                    f" onchange=selectClinicalRemedy(this)> {_e(name)}"
                    f"{_summary_bottles_chip(name, bottles_by_remedy, bottles_unavailable)} "
                    f"{extra}"
                    f"<button type=button class=clinical-remedy-delete data-remedy=\"{_e(name)}\" "
                    f"onclick=deleteClinicalRemedy(this) title='Delete remembered remedy'>&times;</button></label>")
        if item.get("sections"):
            # Five titled sections (Glen, 2026-10-17). The first is the remedy list
            # above under a new title, sorted by rating; its ticks still save as the
            # row's remedies, so the chain and the program read them unchanged.
            common = _clinical_sections_html(item["sections"], remedy_choice)
        else:
            common = "".join(
                remedy_choice(name) for name in item.get("common_remedies") or []
            ) or "<span class=clinical-open>No common remedies recorded yet</span>"
        selected_layer = item.get("layer")
        options = "<option value=''>Choose layer…</option>" + "".join(
            f"<option value='{number}'{' selected' if str(selected_layer or '') == str(number) else ''}>"
            f"{_e(option_label)}</option>"
            for number, option_label in layer_options
        )
        options += (f"<option value='{next_stored_layer}'"
                    f"{' selected' if str(selected_layer or '') == str(next_stored_layer) else ''}>"
                    f"New layer {next_display_layer}</option>")
        rows += (f"<div class='{cls}' data-label=\"{_e(label)}\" aria-grabbed=false>"
                 "<span class=clinical-grip title='Drag to reorder' aria-hidden=true>&#8942;&#8942;</span>"
                 f"<input class=clinical-check type=checkbox aria-label=\"Select {_e(label)}\""
                 f"{' checked' if done or chosen else ''} onchange=toggleClinicalItem(this)>"
                 # The name the practitioner gave a combination, when there is one.
                 # data-label above stays CANONICAL: every action on this row keys off
                 # it, so showing a different name must not change what is stored.
                 f"<span class=clinical-label>{_e(item.get('display_label') or label)}</span>{remedy}"
                 f"{factors_html}"
                 f"<div class=clinical-balance><div class=clinical-common>{common}</div>"
                 f"<div class=clinical-stress-row><label class=clinical-stress-label>Stress pattern (head &amp; tail)"
                 f"{'<span class=clinical-stress-hint>suggested</span>' if item.get('pattern_is_suggested') else ''}"
                 f"<input class=clinical-stress data-loccombo value=\"{_e(item.get('stress_pattern') or '')}\" "
                 f"data-remembered=\"{_e(item.get('remembered_pattern') or '')}\" "
                 f"placeholder=\"Defaults to '{_e(_default_pattern(label))}'\" oninput=clinicalStressTyped(this) "
                 "onchange=saveClinicalStress(this)></label>"
                 f"<button type=button class='btn ghost clinical-stress-save'{stress_hidden} "
                 "onclick=rememberClinicalStress(this)>Replace remembered term</button>"
                 f"{combine_html}</div>"
                 f"<div class=clinical-remedy-add><input class=clinical-custom-remedy list=catalog placeholder='Add remedy…'>"
                 f"<button type=button class='btn ghost' onclick=addClinicalRemedy(this)>+ Remedy</button></div>"
                 f"<label class=clinical-layer-label>Assign to layer"
                 f"<select class=clinical-layer aria-label='Layer for {_e(label)}'>{options}</select></label>"
                 "<button class='btn ghost' onclick=balanceClinicalItem(this)>Add to layer</button></div>"
                 "<button class=clinical-remove onclick=removeClinicalItem(this) "
                 "title='Remove from this checklist' aria-label='Remove item'>&times;</button></div>")
    # Glen, 2026-09-16: pull the client's own stated priorities in. The intake asks
    # for them "in order of importance", so FORM ORDER is the ranking and nothing here
    # sorts on the 1-10 rating. Clients use that scale inconsistently: one gave three
    # concerns a 10, another used 1 for the concern she came about.
    # Same normaliser the checklist itself matches labels with, so "Eyes" from the
    # checklist and "eyes" from intake are one item. Imported here, not at module
    # level, because biofield_clinical_checklist pulls in the profile modules.
    from dashboard.biofield_clinical_checklist import _norm as _norm_label
    existing = {_norm_label(i.get("label")) for i in items}
    # Glen, 2026-09-16: "Still no function to combine two stress patterns in Clinical
    # Summary", clarified as this list rather than the head-and-tail field. Two of the
    # client's own answers can be one condition, and pulling both in made two rows that
    # then had to be combined by hand.
    #
    # Folded through the SAME alias store the checklist rows use, so a fold declared
    # here is the same standing judgement, not a second parallel one. Glen confirmed it
    # applies across clients.
    from dashboard.biofield_clinical_checklist import resolve_alias as _resolve
    aliases = alias_map or {}
    shown_names = display_map or {}
    folded_into = {}          # survivor key -> [the answers folded into it]
    ordered = []              # survivor key, in the order the client ranked them
    by_key = {}
    for row in intake_priorities or []:
        concern = str(row.get("concern") or "").strip()
        if not concern:
            continue
        survivor = _resolve(concern, aliases) if aliases else concern
        key = _norm_label(survivor)
        if key not in by_key:
            by_key[key] = {"label": survivor, "rows": []}
            ordered.append(key)
        by_key[key]["rows"].append(row)
        if _norm_label(concern) != key:
            folded_into.setdefault(key, []).append(concern)

    chips, fresh = [], 0
    for key in ordered:
        group = by_key[key]
        # The chosen name for a combination, when there is one, else the survivor's.
        concern = shown_names.get(key) or group["label"]
        row = group["rows"][0]
        here = key in existing
        fresh += 0 if here else 1
        bits = []
        if row.get("rating") is not None:
            bits.append(f"rated {row['rating']}")
        onset = row.get("years_since_onset")
        if onset is not None:
            # The column asks for a duration, but clients answer with either. Sharon
            # Connour put 2020 and 2012; Steve Fox put 3 and 15. Anything that looks
            # like a calendar year reads as a date, so it never says "2020 years".
            bits.append(f"since {onset}" if onset >= 1900 else f"{onset} years")
        if here:
            bits.append("already listed")
        merged = folded_into.get(key) or []
        if merged:
            # Name what was folded in. A line that silently swallowed one of the
            # client's own answers would be worse than two lines.
            bits.append("with " + ", ".join(sorted(merged)))
        note = f" <span class=intake-note>({' · '.join(bits)})</span>" if bits else ""
        others = "".join(
            f"<option value=\"{_e(by_key[k]['label'])}\">{_e(shown_names.get(k) or by_key[k]['label'])}</option>"
            for k in ordered if k != key)
        combine = (
            "<span class=intake-combine>"
            "<select class=intake-combine-pick aria-label='Intake item to fold into this one'>"
            f"<option value=''>Combine another&hellip;</option>{others}</select>"
            f"<button type=button class='btn ghost' data-survivor=\"{_e(group['label'])}\" "
            "onclick=combineIntakeItems(this)>Combine into this</button>"
            "<label class=combine-all title='Off: this client only. On: every client.'><input type=checkbox class=combine-all-box> for every client</label></span>"
        ) if len(ordered) > 1 else ""
        chips.append(f"<li{' class=here' if here else ''}>{_e(concern)}{note}{combine}</li>")
    if chips:
        label = f"Pull {fresh} from intake" if fresh else "All already listed"
        intake_strip = (
            "<div class=intake-priorities><div class=intake-head>"
            "<span class=intake-title>Top Health Goals, as the client ranked them</span>"
            f"<button type=button class='btn ghost' onclick=pullIntakePriorities() "
            f"{'disabled' if not fresh else ''}>{label}</button></div>"
            f"<ol class=intake-list>{''.join(chips)}</ol></div>")
    else:
        intake_strip = ""

    # Glen, 2026-09-16. The profile is fetched from prod on every page load, and any
    # failure returns an empty one, so a redeploy rendered this panel with no rows.
    # An empty clinical summary reads as "this client has no history", which is the
    # wrong thing to tell a practitioner. Say what actually happened instead.
    if profile_unavailable:
        # 1 Dec: the small line went unseen, and an empty list read as a wrong delete.
        warn_html = ("<div class='clinical-warn clinical-warn-big'><b>Client history "
                     "did not load</b> (couldn't reach console). This list may be "
                     "incomplete, so do not read it as a complete history. Nothing "
                     "was deleted. Reload in a moment.</div>")
    elif history_arriving:
        # Glen, 2026-12-14 (card #1151): intake 78 opened 23 seconds before the
        # client's history reached the console, and the empty list read as no history.
        warn_html = ("<div class='clinical-warn clinical-warn-big'><b>Client history "
                     "may still be arriving.</b> This intake is under a minute old and "
                     "no conditions have reached the console yet. Reload in a moment."
                     "</div>")
    else:
        warn_html = ""

    return ("<style>.clinical-summary{margin:18px 0 14px;padding:14px 16px;border:1px solid var(--line);"
            "border-left:4px solid var(--accent);border-radius:10px;background:var(--card)}"
            ".clinical-head{display:flex;justify-content:space-between;gap:12px;align-items:baseline;margin-bottom:10px}"
            ".clinical-title{font-size:18px;font-weight:700}.clinical-count{font-size:12px;color:var(--muted)}"
            ".clinical-grid{display:grid;grid-template-columns:1fr;gap:9px}"
            ".clinical-item{position:relative;display:grid;grid-template-columns:12px 22px minmax(0,1fr);gap:0 8px;align-items:center;"
            "padding:9px 10px;border:1px solid var(--line);border-radius:8px;background:rgba(255,255,255,.025)}"
            ".clinical-item.done,.clinical-item.selected{border-color:rgba(88,190,135,.45);background:rgba(88,190,135,.08)}"
            ".clinical-grip{grid-row:1/4;color:var(--muted);font-size:12px;letter-spacing:-3px;cursor:grab}"
            ".clinical-item.dragging{opacity:.45;border-color:var(--accent)}"
            ".clinical-bottles{display:inline-block;padding:1px 6px;margin-left:2px;border-radius:9px;"
            "background:rgba(88,190,135,.16);color:var(--fg);font-size:11px;white-space:nowrap}"
            ".clinical-bottles.zerobuy{background:rgba(255,255,255,.05);color:var(--muted)}"
            ".clinical-bottles-unknown{display:inline-block;padding:1px 6px;margin-left:2px;"
            "border-radius:9px;background:rgba(255,255,255,.06);color:var(--muted);font-size:11px}"
            ".clinical-item[draggable=true]{cursor:grab}.clinical-item[draggable=true]:active{cursor:grabbing}"
            ".clinical-check{grid-row:1/3;width:18px;height:18px;margin:0;accent-color:var(--ok);cursor:pointer}"
            ".intake-combine{display:inline-flex;gap:5px;margin-left:8px;vertical-align:middle}"
            ".intake-combine select{font-size:11px;padding:1px 3px;max-width:190px}"
            ".combine-all{font-size:11px;color:var(--muted);white-space:nowrap}"
            ".intake-combine .btn{font-size:11px;padding:2px 7px}"
            # Glen, 2026-10-16: the factor list overlapped the controls. It had no column,
            # so the grid put it in the 22px tick-box column and it ran over the rows below.
            ".clinical-factors{grid-column:3;display:flex;flex-wrap:wrap;align-items:center;"
            "gap:4px 6px;margin-top:6px;font-size:12px;color:var(--muted)}"
            ".clinical-factor{display:inline-flex;align-items:center;gap:2px;padding:1px 4px 1px 8px;"
            "border:1px solid var(--line);border-radius:10px;color:var(--text)}"
            ".clinical-factor-x{border:0;background:transparent;color:var(--muted);font-size:14px;"
            "line-height:1;padding:0 2px;cursor:pointer}.clinical-factor-x:hover{color:#ef8d8d}"
            ".clinical-factor-new{display:inline-flex;gap:4px;align-items:center}"
            ".clinical-detail-move{grid-column:3;font-size:12px;color:var(--muted)}"
            ".clinical-detail-move summary{cursor:pointer}"
            ".clinical-detail-topics{display:flex;flex-wrap:wrap;gap:2px 12px;margin:4px 0}"
            ".clinical-detail-new{width:220px;max-width:100%;margin:0 6px 0 0;padding:3px 6px;"
            "font-size:12px}"
            ".clinical-factor-add{width:220px;max-width:100%;min-width:0;margin:0;padding:3px 6px;"
            "font-size:12px}.clinical-factor-new .btn{font-size:11px;padding:3px 8px}"
            ".clinical-label{font-weight:650;line-height:1.25}.clinical-remedy,.clinical-open{font-size:11px;margin-top:2px}"
            ".clinical-remedy{color:var(--ok)}.clinical-open{color:var(--muted)}"
            ".clinical-balance{grid-column:3;display:grid;grid-template-columns:minmax(160px,1fr) minmax(260px,1.25fr) auto;gap:8px;margin-top:9px;align-items:end}"
            ".clinical-common{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:5px 12px;font-size:11px;color:var(--muted)}"
            ".clinical-common label{white-space:nowrap}.clinical-common input{width:auto;margin:0 3px 0 0}"
            ".clinical-section{flex-basis:100%;margin:4px 0 2px}"
            ".clinical-section-title{font-weight:600;color:var(--text,inherit);margin:2px 0}"
            ".clinical-section-head{display:flex;gap:10px;align-items:center}"
            ".clinical-section-all{font-size:11px;color:var(--muted)}"
            ".clinical-section-flag.recommended{border-color:#3f8fc9;color:#6fb3e6}"
            ".clinical-section-item.greyed>*{opacity:.45}"
            ".clinical-common input.clinical-watch{accent-color:#9581b4;outline:1px solid #9581b4;margin-right:5px}"
            ".clinical-watch-legend{font-size:11px;color:var(--muted);margin:0 0 3px}"
            ".clinical-section-flag.watch-hit{border-color:#9581b4;color:#b9a6d6}"
            ".scan-dot{display:inline-block;width:11px;height:11px;border-radius:50%;"
            "margin-left:5px;vertical-align:middle;border:1px solid rgba(0,0,0,.35)}"
            ".scan-dot.purple{background:#9581b4}.scan-dot.green{background:#75b772}"
            ".scan-dot.yellow{background:#f2f21a}.scan-dot.orange{background:#ffbf3f}"
            ".scan-dot.grey{background:#dee0e2}"
            ".clinical-section-item{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin:1px 0}"
            ".clinical-common .clinical-section-item input.clinical-section-rating,"
            ".clinical-common .clinical-section-item input.clinical-section-dose{padding:1px 4px;margin:0;"
            "font-size:11px;color:var(--text);background:var(--card);border:1px solid var(--line);border-radius:4px}"
            ".clinical-common .clinical-section-item input.clinical-section-rating{width:3.6em;font-family:monospace;text-align:center}"
            ".clinical-section-item>label{flex:0 1 auto}"
            ".clinical-common .clinical-section-note{white-space:normal;flex:1 1 220px;min-width:0}"
            ".clinical-section-item input.clinical-section-rating.bad{outline:2px solid #c0392b}"
            ".clinical-common .clinical-section-item input.clinical-section-dose{width:18em;max-width:100%}"
            ".clinical-common .clinical-section-program{font-weight:600;margin-left:6px}"
            ".clinical-common .clinical-section-program-src{font-weight:400;color:#6b7780}"
            ".clinical-section-flag{border:1px solid var(--muted);border-radius:8px;padding:0 5px;font-size:10px}"
            ".clinical-section-note{font-style:italic}"
            ".clinical-section-flag.conflict{border-color:#c0392b;color:#e07a6f}"
            ".clinical-section-flag.unreviewed{border-color:#a56a25;color:#d9a05b}"
            ".clinical-balance .btn.clinical-section-approve{font-size:10px;padding:1px 6px}"
            ".clinical-botanical{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center;margin:0 0 8px;font-size:12px}"
            ".clinical-botanical input{width:auto;margin:0 4px 0 0}.clinical-botanical #clinicalBotanicalExceptions{width:16em}"
            # Glen, 2026-09-18: "Combine another row..." covered most of the stress field. The
            # picker sized itself to its longest condition label and squeezed the field
            # to 69px. The row now wraps, the field keeps 260px, the picker is capped.
            ".clinical-stress-row{grid-column:1/-1;display:flex;flex-wrap:wrap;gap:7px;align-items:end}"
            ".clinical-combine{display:flex;gap:5px;align-items:end;flex:0 1 auto;max-width:100%}"
            ".clinical-combine-pick{max-width:240px;text-overflow:ellipsis}"
            ".clinical-stress-row .btn{white-space:nowrap}"
            ".clinical-stress-hint{margin-left:6px;padding:1px 6px;border:1px solid #a56a25;"
            "border-radius:8px;font-weight:600;text-transform:none;color:#d9a05b;"
            "background:rgba(196,125,39,.12)}"
            ".clinical-stress-label{flex:1 1 260px;min-width:260px;font-size:11px;font-weight:700;color:var(--muted)}"
            ".clinical-stress-label input{display:block;width:100%;margin-top:3px;padding:9px;"
            "color:var(--text);background:var(--card);border:1px solid var(--line)}"
            ".clinical-remedy-delete{border:0;background:transparent;color:var(--muted);font-size:16px;cursor:pointer;padding:0 2px}"
            ".clinical-remedy-delete:hover{color:#ef8d8d}.clinical-remedy-add{display:flex;gap:5px}.clinical-remedy-add .btn{white-space:nowrap}"
            ".clinical-balance input,.clinical-balance select{margin:0;min-width:0;padding:9px}.clinical-layer-label{font-size:11px;font-weight:700;color:var(--muted)}"
            ".clinical-layer-label select{display:block;width:100%;margin-top:3px;color:var(--text);background:var(--card);border:1px solid var(--accent)}"
            ".clinical-balance .btn{padding:9px 12px}"
            ".clinical-remove{position:absolute;right:7px;top:5px;border:0;background:transparent;color:var(--muted);"
            "font-size:18px;line-height:1;cursor:pointer}.clinical-remove:hover{color:#ef8d8d}"
            ".clinical-warn{margin:0 0 10px;padding:9px 11px;border:1px solid #a56a25;"
            "border-radius:8px;background:rgba(196,125,39,.12);color:#d9a05b;font-size:12px;"
            "line-height:1.45}"
            ".clinical-warn-big{font-size:15px;padding:12px 14px;border-width:2px}"
            ".intake-priorities{margin-top:12px;padding:10px 12px;border:1px dashed var(--line);border-radius:9px}"
            ".intake-head{display:flex;justify-content:space-between;gap:10px;align-items:center}"
            ".intake-title{font-size:12px;font-weight:700;color:var(--muted)}"
            ".intake-list{margin:8px 0 0;padding-left:20px;font-size:12px;line-height:1.5}"
            ".intake-list li.here{color:var(--muted)}.intake-note{color:var(--muted);font-size:11px}"
            ".clinical-add{display:flex;gap:7px;margin-top:10px}.clinical-add input{margin:0;max-width:360px}"
            "@media(max-width:760px){.clinical-grid{grid-template-columns:1fr}.clinical-balance{grid-template-columns:1fr}.clinical-balance .btn{grid-column:1/-1}}</style>"
            "<section class=clinical-summary><div class=clinical-head>"
            "<div><div class=clinical-title>Clinical summary</div>"
            "<div class=food>Significant symptoms and conditions from intake</div></div>"
            f"<div class=clinical-count>{checked} of {len(items)} covered"
            "<span id=clinicalOrderStat style='margin-left:8px'></span></div></div>"
            f"{warn_html}"
            f"{_botanical_switch_html(botanical) if any(i.get('sections') for i in items) else ''}"
            f"<div class=clinical-grid>{rows}</div>"
            # One list for every row's factor search box.
            + "<datalist id=groupFactorOptions>"
            + "".join(f"<option value=\"{_e(f)}\"></option>" for f in free_factors or [])
            + "</datalist>"
            f"{intake_strip}"
            "<div class=clinical-add><input id=clinicalNew list=clinicalCatalog autocomplete=off placeholder='Search or add symptom or condition…' "
            "onkeydown=\"if(event.key==='Enter'){event.preventDefault();addClinicalItem()}\">"
            "<datalist id=clinicalCatalog></datalist>"
            "<button class='btn ghost' onclick=addClinicalItem()>+ Add item</button></div>"
            # Glen, 2026-10-16: findings read from the client's own records, "review
            # first". Nothing joins the summary until he approves it.
            + _RECORDS_HTML +
            # Glen, 2026-09-16: the checked items' stress patterns join the Stresses
            # list, so clinical and energetic findings are balanced as one set rather
            # than in two places that never meet.
            "<div class=btnrow style='margin-top:10px'>"
            "<button class=btn onclick=clinicalToStresses()>"
            "Add checked patterns &rarr; Stresses</button>"
            "<span id=clin2stat class=food></span></div>"
            # Glen, 2026-10-18: bring the existing layers up to date with the
            # Clinical Summary, rather than append them again. Previews first. On
            # 2026-10-19 it replaced "Clinical layers -> propose" (Glen: "yes"),
            # which only appended, so a second run duplicated every layer. Like that
            # button it reads the Clinical Summary alone, never a scan finding.
            "<div class=btnrow style='margin-top:10px'>"
            "<button class=btn onclick=clinicalLayersUpdate()>Update Clinical layers</button>"
            "<span id=clustat class=food></span></div>"
            "<div id=cluresult class=food style='margin-top:6px'></div>"
            # Glen, 2026-09-16: one sequence balancing the clinical and the scan
            # factors together, grouped by what each tissue does rather than where it
            # sits. It PROPOSES; nothing is written until he reads it and confirms.
            "<div class=btnrow style='margin-top:10px'>"
            "<button class=btn onclick=balanceAll()>Balance All &rarr; propose layers</button>"
            "<span id=balstat class=food></span></div>"
            "<div id=balresult class=food style='margin-top:6px'></div>"
            # Glen, 2026-09-17: all three stress sources as one program, in his
            # priority order -- Spirit, then Mind, then Body, each adding only what
            # the earlier remedies have not addressed. Full suppresses on the exact
            # stress; Minimum also suppresses on a shared function, so it is smaller.
            "<div class=btnrow style='margin-top:10px'>"
            "<button class=btn onclick=\"program('full')\">Full program</button>"
            "<button class='btn ghost' onclick=\"program('minimum')\">Minimum program</button>"
            "<span id=progstat class=food></span></div>"
            "<div id=progresult class=food style='margin-top:6px'></div></section>")



# Proposed groupings of the client's factors, each one a Clinical Summary item. Glen,
# 2026-10-16: "Propose those groupings and names for approval or editing." Built with
# DOM calls, never innerHTML, so a factor's wording is only ever text.
_GROUPS_HTML = """<div id=groupProposals></div><script>(function(){
var m=location.pathname.match(/^\\/author\\/(a[0-9]+)/);if(!m)return;
var base='/author/'+m[1]+'/clinical-groups',box=document.getElementById('groupProposals');
function el(tag,cls,text){var e=document.createElement(tag);if(cls)e.className=cls;
 if(text!=null)e.textContent=text;return e}
async function send(path,body){var r=await fetch(base+path,{method:'POST',
 headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});
 try{return await r.json()}catch(e){return {ok:false,error:'The server returned an error.'}}}
function card(g,pool,onApprove,onDismiss){
 var row=el('div','proposal-row group-row'),left=el('div'),acts=el('div','proposal-actions');
 var name=el('input');name.value=g.name||'';name.placeholder='Name for this Clinical Summary item';
 name.setAttribute('aria-label','Item name');left.appendChild(name);
 if(g.why)left.appendChild(el('div','proposal-evidence',g.why));
 var list=el('div','group-factors');left.appendChild(list);
 function addBox(f,on){var lab=el('label','group-factor'),cb=el('input');cb.type='checkbox';
  cb.checked=on;cb._factor=f;lab.appendChild(cb);lab.appendChild(document.createTextNode(' '+f));
  list.appendChild(lab)}
 (g.factors||[]).forEach(function(f){addBox(f.factor,true)});
 // Search the free factors, or type a new one (Glen, 2026-10-16).
 var adder=el('span','group-adder'),pick=el('input'),plus=el('button','btn ghost','+ Factor');
 pick.setAttribute('list','groupCardOptions');pick.placeholder='Add a factor…';
 pick.setAttribute('autocomplete','off');pick.setAttribute('aria-label','Search or type a factor');
 function take(){var v=(pick.value||'').trim();if(v){addBox(v,true);pick.value=''}}
 pick.onkeydown=function(e){if(e.key==='Enter'){e.preventDefault();take()}};
 plus.type='button';plus.onclick=take;adder.appendChild(pick);adder.appendChild(plus);
 left.appendChild(adder);
 var ok=el('button','btn',g.id?'Approve':'Add item');var no=g.id?el('button','btn ghost','Dismiss'):null;
 ok.onclick=async function(){var picked=[].slice.call(list.querySelectorAll('input'))
   .filter(function(c){return c.checked}).map(function(c){return c._factor});
  ok.disabled=true;var j=await onApprove(name.value.trim(),picked);
  if(!j.ok){ok.disabled=false;alert(j.error||'Not approved.')}};
 acts.appendChild(ok);
 if(no){no.onclick=async function(){no.disabled=true;var j=await onDismiss();
  if(!j.ok){no.disabled=false;alert(j.error||'Not dismissed.')}};acts.appendChild(no)}
 row.appendChild(left);row.appendChild(acts);return row}
async function load(){
 var j;try{j=await (await fetch(base)).json()}catch(e){box.textContent='';return}
 if(!j.ok){box.textContent='';return}
 box.textContent='';var head=el('div','proposal-head');head.appendChild(el('b',null,'Proposed groupings'));
 var free=(j.ungrouped||[]).map(function(f){return f.factor});
 var proposed=j.proposed||[];
 head.appendChild(el('span',null,free.length+' factor'+(free.length==1?'':'s')+
  ' not in any group. Each approved group becomes one Clinical Summary item.'));
 var go=el('button','btn ghost',proposed.length?'Propose again':'Propose groupings');
 var stat=el('span');head.appendChild(go);head.appendChild(stat);box.appendChild(head);
 go.onclick=async function(){go.disabled=true;stat.textContent=' Asking…';
  var r=await send('/propose');go.disabled=false;
  if(!r.ok){stat.textContent=' '+(r.error||'Could not propose.');return}
  load()};
 // Any open proposal's factor can be moved into another group, as can a free one.
 var inOpen=[];proposed.forEach(function(g){g.factors.forEach(function(f){inOpen.push(f.factor)})});
 var pool=free.concat(inOpen);
 var opts=document.getElementById('groupCardOptions');
 if(!opts){opts=el('datalist');opts.id='groupCardOptions';document.body.appendChild(opts)}
 opts.textContent='';pool.forEach(function(f){var o=el('option');o.value=f;opts.appendChild(o)});
 proposed.forEach(function(g){box.appendChild(card(g,pool,
  async function(name,picked){var r=await send('/approve',{group_id:g.id,name:name,factors:picked,typed:true});
   if(r.ok)location.reload();return r},
  async function(){var r=await send('/'+g.id+'/dismiss');if(r.ok)load();return r}))});
 {box.appendChild(card({name:'',factors:[]},pool,
  async function(name,picked){var r=await send('/approve',{name:name,factors:picked,typed:true});
   if(r.ok)location.reload();return r},null))}
}
// The Clinical Summary rows render after this box, so their controls read their own
// data attributes when used.
window.removeGroupFactor=async function(btn){btn.disabled=true;var r=await send('/remove-factor',
 {name:btn.getAttribute('data-item'),factor:btn.getAttribute('data-factor')});
 if(r.ok)location.reload();else{btn.disabled=false;alert(r.error||'Not removed.')}};
window.placeClinicalRow=async function(btn){
 var box=btn.closest('.clinical-detail-move');var row=box.getAttribute('data-row');
 var topics=[].slice.call(box.querySelectorAll('.clinical-detail-topic:checked'))
  .map(function(c){return c.value});
 var typed=(box.querySelector('.clinical-detail-new').value||'').trim();
 if(typed)topics.push(typed);
 if(!topics.length){alert('Pick a row, or type a new topic.');return}
 if(!confirm('Put "'+row+'" under '+topics.map(function(t){return '"'+t+'"'}).join(' and ')
   +' as a detail, for this client only? No other client changes. Taking it back out '
   +'returns the row.'))return;
 btn.disabled=true;
 var r=await send('/place-row',{row:row,topics:topics});
 if(r.ok)location.reload();else{btn.disabled=false;alert(r.error||'Not moved.')}};
window.addGroupFactor=async function(inp){var v=(inp.value||'').trim();if(!v)return;
 inp.disabled=true;
 var r=await send('/approve',{name:inp.getAttribute('data-item'),factors:[v],typed:true});
 if(r.ok)location.reload();else{inp.disabled=false;alert(r.error||'Not added.')}};
load()})()</script>"""

def render_clinical_proposals():
    return ("<style>.clinical-proposals{margin:18px 0 8px}.proposal-head{display:flex;gap:10px;"
            "align-items:baseline;padding:10px 12px;border:1px solid #a56a25;border-radius:9px 9px 0 0;"
            "background:rgba(196,125,39,.11)}.proposal-head span{font-size:12px;color:var(--muted)}"
            ".proposal-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;align-items:center;"
            "padding:10px 12px;border:1px solid var(--line);border-top:0;background:var(--card)}"
            ".proposal-row:last-child{border-radius:0 0 9px 9px}.proposal-evidence{max-width:760px;margin-top:3px;"
            "font-size:11px;line-height:1.35;color:var(--muted)}.proposal-actions{display:flex;gap:6px}"
            "@media(max-width:700px){.proposal-head{display:block}.proposal-row{grid-template-columns:1fr}}"
            ".proposal-row input{width:100%;margin:4px 0 0;padding:5px}"
            ".group-factors{display:flex;flex-wrap:wrap;gap:4px 14px;margin:6px 0;font-size:12px}"
            ".proposal-row .group-factor input{width:auto;margin:0;padding:0}"
            ".group-row select{max-width:100%;text-overflow:ellipsis}"
            ".group-row .proposal-actions{align-self:start}"

            # One review place (Glen, 2026-10-16: "one box"): communications and records.
            "</style><section class=clinical-proposals aria-live=polite>"
            "<div id=clinicalProposals></div><div id=recordProposals></div>"
            + _GROUPS_HTML + "</section>")


def _render_fold_notice(groups):
    """Each later layer repeating a remedy from an earlier one, with a Fold button.
    Glen, 2026-09-24: a repeat on a confirmed layer is proposed for his approval. An
    all-proposal repeat folds on its own after the next write, so it shows here only
    until then."""
    from dashboard.biofield_chain_fold import duplicate_folds
    items = []
    for f in duplicate_folds(groups):
        names = ", ".join(_e(r) for r in f.get("remedies") or [])
        what = (f"Its tail joins layer {f['into']}&rsquo;s tail and layer {f['layer']} goes."
                if f["whole"] else
                f"Only that row goes. Layer {f['layer']} keeps its other remedies.")
        rids = ",".join(str(int(r)) for r in f["rids"])
        # A remedy listed more than once on one layer (2026-10-22): the extra rows go.
        twice = ", ".join(_e(r) for r in f.get("same_card") or [])
        same = f["into"] == f["layer"]
        parts = []
        if names:
            # Each repeat names the layer it came from, which may not be `into`.
            by = {}
            for rem, src in f.get("sources") or [(r, f["into"]) for r in f["remedies"]]:
                by.setdefault(src, []).append(_e(rem))
            frm = "; ".join(f"{', '.join(v)} from layer {k}" for k, v in sorted(by.items()))
            parts.append(f"Layer {f['layer']} repeats {frm}. {what}")
        if twice:
            parts.append(f"Layer {f['layer']} lists {twice} more than once. The extra rows go.")
        lead = " ".join(parts)
        items.append(
            f"<li>{lead} "
            f"<button type=button class='btn ghost' "
            f"onclick=\"foldLayer({int(f['layer'])},[{rids}],this)\">"
            f"{'Remove the repeat' if same else 'Fold into layer ' + str(f['into'])}</button></li>")
    if not items:
        return ""
    return ("<div class=clinical-warn id=foldnotice><b>Repeated remedies.</b> "
            "A remedy belongs on its earliest layer.<ul>" + "".join(items) + "</ul></div>")


def _narrative_warning_box(warnings):
    """The narrative check's findings, above the text Glen edits. Always rendered, hidden
    when empty, so the page script can fill it after a generate or save."""
    items = "".join(f"<li>{_e(w)}</li>" for w in (warnings or []))
    body = f"<b>Check before sending:</b><ul>{items}</ul>" if items else ""
    return (f"<div id=narrWarn class=narr-warn{'' if items else ' hidden'} "
            f"style='border:1px solid #c9a227;background:#fff8e1;color:#5a4500;"
            f"padding:8px 12px;margin:8px 0;border-radius:6px'>{body}</div>")


# Every section of the Biofield Intake page gets a Show/Hide button, like Previously
# dispensed. Glen, 2026-10-22: "Start with sections closed. leave open when opened
# during the session only, or when returning to that page until the report and invoice
# is done and client notified." So every section starts closed. One he opens stays open
# for that test, across visits, in localStorage. Once the client has been emailed their
# report (biofield_test_notified), the test's saved opens are cleared and an open lasts
# only for the browser session. Several panels are filled in after load and re-rendered
# later, so a MutationObserver re-applies the buttons and state whenever the page
# changes. Closing only hides a section's body: nothing is removed, so the page's own
# scripts still find every element.
#
# Glen, 2026-10-22: "Look for the planned addition of a navigation bar at the top of
# Biofield Intake, and finish the implementation. Also add a small bar at the top and
# bottom of each section to click for open/close." A bar pinned under the top bar lists
# every section, with Open all and Close all. A slim bar above each section shows or
# hides it, with a one-line count while closed, and one below it hides it again. Every
# open, close and jump keeps the page from jumping under the reader.
_FOLD_JS = """<style>
.fold-hidden{display:none !important}
#intakeNav{position:sticky;top:40px;z-index:9000;display:flex;gap:6px;align-items:center;
 overflow-x:auto;white-space:nowrap;background:var(--bg);border-bottom:1px solid var(--line);
 padding:6px 0;margin:0 0 10px}
#intakeNav button{font:inherit;font-size:12px;padding:3px 10px;flex:0 0 auto}
#intakeNav button.nav-open{border-color:var(--accent);color:var(--accent)}
#intakeNav .nav-sep{flex:0 0 1px;align-self:stretch;background:var(--line);margin:0 4px}
.fold-bar{display:flex;align-items:center;gap:8px;width:100%;box-sizing:border-box;margin:6px 0 4px;
 padding:3px 10px;border:1px solid var(--line);border-radius:6px;background:transparent;
 color:var(--muted);font:inherit;font-size:12px;line-height:1.4;text-align:left;cursor:pointer}
.fold-bar:hover{color:var(--fg);border-color:var(--accent)}
.fold-bar .fold-sum{margin-left:auto}
.fold-top{scroll-margin-top:calc(52px + var(--intake-nav-h,0px))}
.fold-head{position:relative;cursor:pointer;border:1px solid var(--line);border-radius:6px;
 padding:4px 10px 4px 26px !important}
.fold-head:hover{border-color:var(--accent)}
.fold-head .fold-act{position:absolute;left:9px;top:50%;transform:translateY(-50%);
 color:var(--muted);font-size:12px;font-weight:normal}
.fold-head .fold-sum{color:var(--muted);font-size:12px;font-weight:normal;margin-left:10px}
.fold-head .fold-sum:empty{display:none}
.rail{top:calc(52px + var(--intake-nav-h,0px)) !important}
.dd{z-index:9500 !important}
</style><script>(function(){
var wrap=document.querySelector('.wrap');if(!wrap)return;
var TID='__FOLDTID__',DONE=__FOLDDONE__,PREFIX='intakeOpen:'+TID+':';
function box(){try{return DONE?window.sessionStorage:window.localStorage}catch(e){return null}}
// Notified: the opens kept for this test's return visits are over.
if(DONE){try{for(var i=localStorage.length-1;i>=0;i--){var lk=localStorage.key(i);
 if(lk&&lk.indexOf(PREFIX)===0)localStorage.removeItem(lk)}}catch(e){}}
function store(k,open){try{var b=box();if(!b)return;if(open)b.setItem(PREFIX+k,'1');else b.removeItem(PREFIX+k)}catch(e){}}
function openIn(k){try{var b=box();return !!b&&b.getItem(PREFIX+k)==='1'}catch(e){return false}}
function setText(el,t){if(el.textContent!==t)el.textContent=t}
function ours(el){return !!(el.classList&&(el.classList.contains('fold-bar')||el.id==='intakeNav'))}
function skip(el){return el.tagName==='SCRIPT'||el.tagName==='STYLE'||el.tagName==='DATALIST'||ours(el)}
// The heading's own words, without its buttons or counts.
function label(h){var c=h.cloneNode(true);
 c.querySelectorAll('button,input,select,textarea,.food,.clinical-count,.pill,.fold-bar,.fold-bit').forEach(function(x){x.remove()});
 return (c.textContent||'').replace(/\\s+/g,' ').trim()}
// A key without digits, so a section keeps its state when a count in its heading changes.
function keyOf(h){return label(h).replace(/[0-9]+/g,'').replace(/\\s+/g,' ').trim().toLowerCase().slice(0,60)}
// {h: heading, body: [elements]} for every section, in page order. Previously
// dispensed keeps its own control, so it is listed for the bar only (disp).
function sections(){var out=[];
 function card(c){if(c.querySelector('#dispbtn')){out.push({h:c,body:[],disp:true});return}
  var kids=[].slice.call(c.children).filter(function(k){return !skip(k)});
  if(kids.length>1)out.push({h:kids[0],body:kids.slice(1)})}
 [].slice.call(wrap.children).forEach(function(el){
  if(skip(el))return;
  if(el.classList.contains('card'))card(el);
  else if(el.id==='e4lpanel'||el.id==='stresspanel'||el.id==='suggestpanel')
   [].slice.call(el.children).forEach(function(c){if(c.classList.contains('card'))card(c)});
  else if(el.matches('section.clinical-summary')){var h=el.querySelector(':scope > .clinical-head');
   if(h)out.push({h:h,body:[].slice.call(el.children).filter(function(k){return k!==h&&!skip(k)})})}
  else if(el.tagName==='H2'){var body=[],n=el.nextElementSibling;
   while(n&&n.tagName!=='H2'&&!n.matches('section,.card')){if(!skip(n))body.push(n);n=n.nextElementSibling}
   if(body.length)out.push({h:el,body:body})}
 });
 out.forEach(function(s){if(!s.h.dataset.foldKey)s.h.dataset.foldKey=s.disp?'previously dispensed':keyOf(s.h);
  s.k=s.h.dataset.foldKey;s.label=s.disp?'Previously dispensed':label(s.h)});
 return out.filter(function(s){return s.k})}
// One line for a closed section: its own count, else its ticks (a single box is a
// setting, not a list), else its words.
function summary(s){var cc=s.h.querySelector('.clinical-count');
 if(cc&&cc.textContent.trim())return cc.textContent.replace(/\\s+/g,' ').trim();
 var boxes=[],ta=null;
 s.body.forEach(function(b){boxes=boxes.concat([].slice.call(b.querySelectorAll('input[type=checkbox]')));
  if(!ta)ta=b.matches('textarea')?b:b.querySelector('textarea')});
 if(boxes.length>1)return boxes.filter(function(x){return x.checked}).length+' of '+boxes.length+' ticked';
 if(ta){var w=(ta.value||'').trim();return w?w.split(/\\s+/).length+' words':'empty'}
 return ''}
function bar(cls,k,onClick){var b=document.createElement('button');b.type='button';
 b.className='fold-bar '+cls;b.dataset.foldFor=k;
 b.innerHTML='<span class=fold-act></span><span class=fold-sum></span>';
 b.addEventListener('click',function(e){e.preventDefault();e.stopPropagation();onClick(b)});return b}
// Glen, 2026-10-22: the section's title sits inside its top bar. The heading itself
// becomes the bar; a click on one of its own controls still does only that control.
function headBar(h,k){h.classList.add('fold-top','fold-head');h.dataset.foldFor=k;
 if(!h.dataset.foldWired){h.dataset.foldWired='1';h.tabIndex=0;h.setAttribute('role','button');
  var act=document.createElement('span'),sum=document.createElement('span');
  act.className='fold-bit fold-act';sum.className='fold-bit fold-sum';
  h.insertBefore(act,h.firstChild);h.appendChild(sum);
  function toggle(){var key=h.dataset.foldFor;steady(h,function(){set(key,!openIn(key))})}
  h.addEventListener('click',function(e){
   var c=e.target.closest('button,a,input,select,textarea,label,summary,[contenteditable]');
   if(c&&c!==h&&h.contains(c))return;toggle()});
  h.addEventListener('keydown',function(e){if(e.target===h&&(e.key==='Enter'||e.key===' ')){e.preventDefault();toggle()}})}
 var act=h.querySelector(':scope > .fold-act'),sum=h.querySelector(':scope > .fold-sum');
 if(!act||!sum)return null;
 return {act:act,sum:sum}}
function find(cls,k){return [].filter.call(wrap.querySelectorAll('.'+cls),function(x){return x.dataset.foldFor===k})}
function navBottom(){var n=document.getElementById('intakeNav');return n?n.getBoundingClientRect().bottom:0}
// Keep `el` where it is on screen across a change, so nothing jumps (#2045, #2048).
function steady(el,change){var y=el&&el.isConnected?el.getBoundingClientRect().top:null;change();
 if(y!==null&&el.isConnected){var d=el.getBoundingClientRect().top-y;if(d)window.scrollBy(0,d)}}
function set(k,open){store(k,open);apply()}
function goTo(s){var top=find('fold-top',s.k)[0]||s.h;
 if(s.disp){var db=document.getElementById('dispbody');if(db&&db.style.display==='none'&&window.toggleDispensed)window.toggleDispensed()}
 else set(s.k,true);
 top=find('fold-top',s.k)[0]||s.h;top.scrollIntoView({block:'start'});
 // A target with no scroll margin of its own (Previously dispensed) lands under the bars.
 var gap=top.getBoundingClientRect().top-navBottom()-8;if(gap<0)window.scrollBy(0,gap)}
function firstVisibleTop(){var nb=navBottom();
 return [].filter.call(wrap.querySelectorAll('.fold-top'),function(t){return t.getBoundingClientRect().top>=nb})[0]}
function isOpen(s){if(!s.disp)return openIn(s.k);var db=document.getElementById('dispbody');
 return !!(db&&db.style.display!=='none')}
// Glen, 2026-10-24: a bar item opens a closed section and scrolls to it. On an open
// section it only closes it, and the reader's place on the page stays still.
function navClick(s){if(!isOpen(s)){goTo(s);return}
 steady(firstVisibleTop(),function(){if(s.disp){if(window.toggleDispensed)window.toggleDispensed();apply()}
  else set(s.k,false)})}
function all(open,list){steady(firstVisibleTop(),function(){
 list.forEach(function(s){if(!s.disp)store(s.k,open)});apply()})}
function renderNav(list){var nav=document.getElementById('intakeNav');
 if(!nav){nav=document.createElement('nav');nav.id='intakeNav';nav.setAttribute('aria-label','Sections');
  var at=wrap.querySelector(':scope > .authorheadgrid');
  wrap.insertBefore(nav,at?at.nextSibling:wrap.firstChild)}
 var sig=list.map(function(s){return s.k}).join('|');
 if(nav.dataset.sig!==sig){nav.dataset.sig=sig;nav.innerHTML='';
  list.forEach(function(s){var b=document.createElement('button');b.type='button';b.className='btn ghost';
   b.dataset.foldFor=s.k;b.title=s.label;b.textContent=s.label.length>28?s.label.slice(0,27)+'…':s.label;
   b.addEventListener('click',function(){var cur=sections().filter(function(x){return x.k===s.k})[0];if(cur)navClick(cur)});
   nav.appendChild(b)});
  var sep=document.createElement('span');sep.className='nav-sep';nav.appendChild(sep);
  [['Open all',true],['Close all',false]].forEach(function(p){var b=document.createElement('button');
   b.type='button';b.className='btn ghost';b.textContent=p[0];
   b.addEventListener('click',function(){all(p[1],sections())});nav.appendChild(b)})}
 list.forEach(function(s){var b=[].filter.call(nav.children,function(x){return x.dataset.foldFor===s.k})[0];
  var open=isOpen(s);
  if(b&&b.classList.contains('nav-open')!==open)b.classList.toggle('nav-open',open)});
 var hpx=nav.offsetHeight+'px';
 if(document.documentElement.style.getPropertyValue('--intake-nav-h')!==hpx)
  document.documentElement.style.setProperty('--intake-nav-h',hpx)}
var obs=null;
function apply(){try{var list=sections();
 list.forEach(function(s){if(s.disp)return;var k=s.k,open=openIn(k);
  var top=s.h,bits=headBar(top,k);if(!bits)return;
  var last=s.body[s.body.length-1],bot=last.nextElementSibling;
  if(!(bot&&bot.classList.contains('fold-bottom')&&bot.dataset.foldFor===k)){
   find('fold-bottom',k).forEach(function(x){x.remove()});
   bot=bar('fold-bottom',k,function(){set(k,false);
    var t=find('fold-top',k)[0];if(t&&t.getBoundingClientRect().top<navBottom())t.scrollIntoView({block:'start'})});
   last.parentNode.insertBefore(bot,last.nextSibling)}
  s.body.forEach(function(x){if(x.classList.contains('fold-hidden')===open)x.classList.toggle('fold-hidden',!open)});
  if(bot.classList.contains('fold-hidden')===open)bot.classList.toggle('fold-hidden',!open);
  setText(bits.act,open?'▾':'▸');setText(bits.sum,open||s.h.querySelector('.clinical-count')?'':summary(s));
  setText(bot.firstChild,'▴ Hide '+s.label);
  var a=open?'true':'false';if(top.getAttribute('aria-expanded')!==a)top.setAttribute('aria-expanded',a)});
 renderNav(list)}finally{if(obs)obs.takeRecords()}}
apply();
var queued=false;
function later(){if(queued)return;queued=true;setTimeout(function(){queued=false;apply()},0)}
obs=new MutationObserver(later);
obs.observe(wrap,{childList:true,subtree:true});
// A tick changes a closed section's count without changing the page's structure.
wrap.addEventListener('change',later,true);
})();</script>"""


def _e4l_suggestion_html(sug):
    """The question for a namesake on another email (2026-11-06 review): "Is this
    <name>, <species>, on another email? Confirm". Nothing until Glen confirms."""
    if not sug or not sug.get("client_id"):
        return ""
    who = _e(sug.get("subject_name") or sug.get("name") or "this client")
    species = _e(sug.get("species") or "species unknown")
    cid = _e(str(sug.get("client_id")))
    return ("<div id=e4lsuggest class=food style='margin-top:8px'>"
            f"Is this {who}, {species}, on another email? "
            f"<button class='btn ghost' onclick=\"confirmE4LClient('{cid}')\">Confirm</button>"
            f" <span class=food>({_e(sug.get('email') or '')})</span></div>")



def _terrain_segments_html(report):
    """Live session segments 1 to 3 (plan 2026-11-07): Terrain, Biological Score Index,
    Regulation. Every field saves on change through /author/<tid>/terrain. Regulation is
    read-only and recomputed live by regulationLevel() in the page JS, which mirrors
    dashboard.terrain_phase.regulation_level. Since 15 Nov 2026 it ends the BSI row, and
    the Add SPIRIT stress box sits below it."""
    from dashboard.terrain_phase import (PHASE_CLINICAL_NAMES, PHASE_NAMES, bsi_num,
                                         bsi_warnings, phase_num, regulation_display)
    p = phase_num(report.get("phase"))
    # Ruling 7: values from the hands-free recording wait for review (renderReview).
    review = dict(report.get("terrain_review") or {})

    def mark(field):
        cls = []
        if review.get(field):
            cls.append("tunconf")
        if review.get(field) == "unmatched":
            cls.append("unmatched")
        return f" class='{' '.join(cls)}'" if cls else ""
    opts = "<option value=''></option>" + "".join(
        # Glen, 14 Nov 2026: "one dot, energize, dot, terrain revived": number, the
        # phase's clinical name, then the consumer name. Display only; the value is n.
        f"<option value='{n}'{' selected' if n == p else ''}>"
        f"{n}. {_e(PHASE_CLINICAL_NAMES[n])}. {_e(name)}</option>"
        for n, name in sorted(PHASE_NAMES.items()))
    bsi = list(report.get("bsi") or [None] * 4)[:4]
    bsi += [None] * (4 - len(bsi))
    bsi = [bsi_num(v) for v in bsi]

    def box(i, letter):
        v = "" if bsi[i] is None else str(bsi[i])
        return (f"<input id=bsi_{letter} type=number min=1 max=21 step=1 inputmode=numeric "
                f"aria-label='BSI {letter.upper()}' value='{v}' style='width:56px'{mark('bsi_' + letter)} "
                f"onchange=\"saveTerrain('bsi_{letter}',this)\">")
    warn = "; ".join(bsi_warnings(*bsi))
    return (
        "<div id=terrainSegs class=card style='margin-bottom:8px'>"
        "<div class=btnrow style='align-items:center'>"
        "<label for=t_phase style='min-width:150px'>Terrain</label>"
        f"<select id=t_phase aria-label='Terrain phase'{mark('phase')} onchange=\"saveTerrain('phase',this)\">{opts}</select>"
        # Glen, 14 Nov 2026 (Bridge): locations use "the same list of stresses", "all
        # possible stresses on our list". The vocab drop-down the layer cards use;
        # typing a location not on it still saves.
        "<input id=t_location data-loccombo placeholder='Location' aria-label='Terrain location' "
        f"value=\"{_e(report.get('location') or '')}\" style='width:240px'{mark('location')} "
        "onchange=\"saveTerrain('location',this)\">"
        "<button id=tConfirm type=button class='btn ghost' onclick=tConfirm() "
        "title='Accept the values the hands-free recording wrote' "
        f"style='{'' if review else 'display:none'}'>Confirm</button>"
        "</div>"
        "<div class=btnrow style='align-items:center'>"
        "<label style='min-width:150px'>Biological Score Index</label>"
        + box(0, "a") + " <span>x</span> " + box(1, "b") + " "
        # Glen, 15 Nov 2026: "A x B [location] to C x D". Its own field, separate from
        # the terrain location above; the same stress-list drop-down.
        "<input id=bsi_location data-loccombo placeholder='Location' aria-label='BSI location' "
        f"value=\"{_e(report.get('bsi_location') or '')}\" style='width:180px'{mark('bsi_location')} "
        "onchange=\"saveTerrain('bsi_location',this)\">"
        " <span>to</span> "
        + box(2, "c") + " <span>x</span> " + box(3, "d") +
        # Glen, 15 Nov 2026: "Regulation can go at the end of the BSI line."
        "<span id=t_regulation_label style='margin-left:14px'>Regulation:</span> "
        f"<span id=t_regulation>{_e(regulation_display(*bsi))}</span>"
        "</div>"
        # Glen, 15 Nov 2026: "Add a section to add stresses to the SPIRIT stress list
        # after Regulation." The stress panel's own Add route (spiritAddNow).
        "<div id=spiritAddRow class=btnrow style='align-items:center'>"
        "<label for=spiritAdd style='min-width:150px'>Add SPIRIT stress</label>"
        "<input id=spiritAdd data-loccombo placeholder='Pick or type a stress' "
        "aria-label='Add a SPIRIT stress' style='width:240px'>"
        "<button type=button class='btn ghost' onclick=spiritAddNow()>Add</button>"
        "<span id=spiritStat class=food role=status></span>"
        "</div>"
        f"<div id=t_warn class=food>{_e(warn)}</div>"
        "<span id=tstat class=food></span>"
        # The stored state the page renders Regulation from (see renderTerrain).
        "<script>window._tStored=" + json.dumps(
            {"phase": p, "location": report.get("location") or "", "bsi": bsi,
             "bsi_location": report.get("bsi_location") or "", "review": review}
        ).replace("<", "\\u003c") + "</script>"
        "</div>")

def _uncovered_count_html(n):
    """Ruling 8 (Glen, 14 November 2026): how many detected stresses no layer covers
    yet. A count only. Glen decides when the session is done, so it never blocks."""
    if n is None:
        return ""
    n = int(n)
    noun = "stress" if n == 1 else "stresses"
    return (f"<p id=uncoveredCount class=food data-n={n}>{n} detected {noun} "
            "not covered by any layer yet</p>")


def render_author_html(report, depth_values=None, transcript="", covered_by_layer=None,
                       narrative="", fee_state=None, transcript_updated="",
                       clinical_checklist=None, dispensed=None, dispensed_error=None,
                       intake_priorities=None,
                       profile_unavailable=False, history_arriving=False,
                       alias_map=None, display_map=None,
                       narrative_warnings=None, history_links_html="",
                       clinical_free_factors=None, clinical_botanical=None,
                       client_notified=False, e4l_suggestion=None,
                       uncovered_count=None):
    tid = _e(report.get("test_id") or "")
    c = report.get("client") or {}
    import urllib.parse as _up
    photo_email = (c.get("email") or "").strip()
    photo_name = (c.get("name") or "").strip()
    photo_src = (f"/client-photo/{_up.quote(photo_email, safe='')}"
                 f"?name={_up.quote(photo_name, safe='')}"
                 f"&cid={_up.quote(str(c.get('e4l_client_id') or ''), safe='')}"
                 if photo_email else "")
    head = (_workflow_nav("intake", c.get("email") or "")
            + _client_tabs("edit", tid, c.get("email") or "")
            + f"<p><a href='/'>&larr; All tests</a> &nbsp;&middot;&nbsp; "
            f"<a href='/test/{tid}'>View report &rarr;</a> &nbsp;&middot;&nbsp; "
            f"<a class=print-report href='/test/{tid}/report.pdf' target='_blank'>&#128424; Print report (PDF) &rarr;</a>"
            + _plan_print_choice(_e(tid)) + "</p>")
    hdr = (
        "<style>.dd{position:absolute;top:100%;left:0;display:none;background:var(--card);"
        "border:1px solid var(--line);border-radius:6px;margin-top:2px;min-width:320px;"
        "max-width:520px;max-height:280px;overflow:auto;z-index:50}"
        ".ddi{padding:6px 10px;cursor:pointer;border-bottom:1px solid var(--line)}"
        ".ddi:hover{background:rgba(255,255,255,.06)}"
        ".authorheadgrid{display:grid;grid-template-columns:minmax(0,1fr) 240px;gap:18px;align-items:stretch}"
        ".authorheadphoto{width:240px;height:100%;min-height:300px;object-fit:cover;border-radius:10px;"
        "object-position:50% 42%;border:1px solid var(--line);background:#0c0e12}"
        "@media(max-width:720px){.authorheadgrid{grid-template-columns:1fr}.authorheadphoto{width:100%;height:240px;min-height:0}}"
        "</style>"
        "<div class=card>"
        f"<input type=hidden id=h_client_id value=\"{_e(c.get('e4l_client_id') or '')}\">"
        "<label>Client name</label>"
        "<span style='position:relative;display:inline-block'>"
        f"<input id=h_name autocomplete=off oninput=\"dropClientId();nameSearch()\" value=\"{_e(c.get('name') or '')}\" style='width:280px'>"
        "<div id=h_dd class=dd></div></span>"
        "<label>Email</label>"
        "<span style='position:relative;display:inline-block'>"
        f"<input id=h_email autocomplete=off oninput=\"dropClientId();emailSearch()\" "
        f"value=\"{_e(c.get('email') or '')}\" style='width:280px'>"
        "<div id=h_edd class=dd></div></span>"
        f"<label>Date</label><input id=h_date value=\"{_e(report.get('date') or '')}\" style='width:160px'>"
        "<div class=btnrow><button class=btn onclick=saveHeader()>Save header</button>"
        "<span id=astat class=food></span></div>"
        + _e4l_suggestion_html(e4l_suggestion) + "</div>")
    editor_header = (
        "<div class=authorheadgrid><div>"
        "<h1 style='margin:0'>Edit Biofield Test</h1>"
        "<div class=btnrow><button class=btn onclick=confirmAll()>&#10003; Confirm all rows</button>"
        "<button class='btn ghost' onclick=delTest()>Delete test</button></div>"
        + hdr + "</div>"
        "<img id=authorclientphoto class=authorheadphoto alt='Selected client headshot' "
        f"style='display:{'block' if photo_src else 'none'}' src='{_e(photo_src)}' "
        "onload=\"this.style.display='block'\" onerror=\"this.style.display='none'\">"
        "</div>" + _author_photo_upload(tid, photo_email)
        + "<div id=authorphotopicks></div>" + _PHOTO_PICK_JS
        + f"<script>loadPhotoPicks('{tid}',decodeURIComponent('{_up.quote(photo_email, safe='')}'),"
          f"decodeURIComponent('{_up.quote(photo_name, safe='')}'),'authorphotopicks',"
          "'authorclientphoto')</script>")
    groups = group_layers(report.get("layers") or [])
    chain = ("<h2>Causal chain "
             "<button class='btn ghost' id=depthbtn onclick=toggleDepth() "
             "style='font-size:12px;padding:3px 9px;vertical-align:middle'>Show depth</button></h2>"
             "<p class=sub>Each layer is a card &mdash; the layer number with its Head and Tail on top, "
             "then one line per remedy (dose / frequency / timing auto-fill from the catalog). "
             "Reorder layers by dragging in the numbered rail on the left (or drag a card by its "
             "&#10303; handle); &lsquo;add a remedy&rsquo; adds another remedy to a layer, and the "
             "last card starts a new layer.</p>"
             + _render_fold_notice(groups) + _uncovered_count_html(uncovered_count) +
             "<div class=chainlayout>" + _render_layer_rail(groups) +
             "<div id=chaintbl class=chain>"
             + _render_chain_cards(report, depth_values, covered_by_layer,
                                   _bottles_by_remedy(dispensed),
                                   no_pattern_heads=_no_pattern_heads(clinical_checklist))
             + "</div>"
             "</div>"
             "<datalist id=catalog></datalist>")
    session = (
        "<h2>Live session (voice)</h2>"
        "<p class=sub>Record yourself narrating the test in your own voice &mdash; the live "
        "transcript saves to this test's notes and feeds the narrative. Wear a lav/AirPods for "
        "the codes.</p>"
        # Glen, 15 Nov 2026: "Include everything from Terrain to the Live transcript in
        # the live session section". One wrapper, not a .card, so the fold treats the
        # heading and all of this as one section.
        "<div id=liveSession>"
        + _terrain_segments_html(report) +
        "<div class=btnrow style='margin-bottom:6px'>"
        # Steps, not phases (Glen 2026-09-21). "Phase" collides with the 5 Phases of
        # Healing, and "Rejuvenate" is Phase 2 of the TERRAIN map, nothing to do with this
        # second step. Step 2 runs interpret(), which phaseAct below already labels
        # "Interpret", so the button uses that word. The ids and setPhase() are internal.
        "<button id=phaseCap class=btn onclick='setPhase(1)'>Step 1 &middot; Capture stresses</button>"
        "<button id=phaseBal class='btn ghost' onclick='setPhase(2)'>Step 2 &middot; Interpret</button>"
        "</div>"
        "<div class=btnrow>"
        "<button id=recBtn class=btn onclick=recStart()>&#9679; Record</button>"
        "<button class='btn ghost' onclick=recStop()>&#9632; Stop &amp; save</button>"
        # Part 2b: one recording split by spoken cue words, for when nobody is at the
        # computer. Every row it writes goes in unconfirmed for review (ruling 7).
        "<button id=hfBtn type=button class='btn ghost' title='Hands-free: say head, "
        "tail, remedy, balanced, also balances, next layer, terrain, location or BSI' "
        "onclick=handsFree()>Hands-free</button>"
        # Glen, 15 November 2026: Emary asks aloud when a number or phase is unclear.
        # The page sets the label from this browser's choice on load (askBtnShow).
        "<button id=hfAskBtn type=button class='btn ghost' aria-pressed=true "
        "title='Emary asks aloud when a BSI, terrain phase, also balances or dose is "
        "unclear. Off: logged only.' onclick=askToggle()>Questions: on</button>"
        "<button id=phaseAct class=btn onclick=phaseRun()>Capture stresses &rarr; list</button>"
        "<span id=rstat class=food></span></div>"
        "<div id=recNote class=food></div><div id=hfStat class=food></div><div id=hfAsk class=food aria-live=polite style='font-weight:600'></div><div id=hfLog class=food style='white-space:pre-line'></div>"
        "<div class=food><em id=interim></em></div>"
        f"<textarea id=sessText rows=6 oninput='scheduleSessionSave()' "
        f"placeholder='Live transcript appears here as you speak..."
        f"'>{_e(transcript)}</textarea>"
        f"<div id=sessSaved class=food>{('Last saved: ' + _e(fmt_saved_hst(transcript_updated))) if transcript_updated else ''}</div>"
        "</div>")
    narrative_section = (
        "<span id=narrative></span><h2>Narrative</h2>"
        "<p class=sub>Generate a plain-language narrative from the transcript above and the "
        "causal chain &mdash; then review, edit, and Save. It appears on the client report and PDF.</p>"
        "<div class=btnrow>"
        "<button class=btn onclick=genNarr()>Generate narrative</button>"
        "<button id=narrSaveBtn class='btn ghost savebtn' data-dirty=Update "
        "onclick=saveNarrEd(this)>Save narrative</button>"
        "<span id=narrStat class=food></span></div>"
        f"{_narrative_warning_box(narrative_warnings)}"
        f"<textarea id=narrEd rows=14 oninput=\"markDirty(document.getElementById('narrSaveBtn'))\" "
        f"placeholder='Click Generate narrative to draft one from the transcript + chain…'>"
        f"{_e(narrative)}</textarea>")
    fee_html = render_fee_panel(fee_state) if fee_state else ""
    # Reference panel, collapsed. None means the caller did not look it up;
    # an empty list means this client genuinely has no order history.
    dispensed_html = ("" if dispensed is None else
                      render_dispensed_panel(dispensed, error=dispensed_error))
    return _page("Edit Biofield Test",
                 head + editor_header + fee_html + "<div id=e4lpanel></div>"
                 + dispensed_html
                 + "<div class=btnrow style='margin:6px 0'>"
                 "<button class='btn ghost' onclick=mineProfile()>Mine profile &rarr; stresses</button>"
                 "<button class='btn ghost' onclick=mineComms()>Mine recent comms &rarr; stresses</button>"
                 # Glen, 2026-09-21: both buttons "show no effect". Their result went to
                 # #rstat in the Live session block, a different section of the page.
                 "<span id=minestat class=food></span>"
                 "</div>"
                 # Brief 2026-09-30 section 4: Rae consolidates a client's emails,
                 # and anything outside the comms window or by phone, into one text.
                 # The text is mined into stresses and never stored.
                 "<div style='margin:6px 0'>"
                 "<label for=pasteNotes class=food>Paste notes (emails, phone notes)</label>"
                 "<textarea id=pasteNotes rows=5 maxlength=50000 autocomplete=off></textarea>"
                 "<div class=btnrow style='margin:4px 0'>"
                 "<button class='btn ghost' onclick=minePaste(this)>Find stresses in pasted notes</button>"
                 "<span id=pastestat class=food></span>"
                 "</div></div>"
                 "<div id=stresspanel></div>"
                 "<div class=btnrow style='margin:6px 0'>"
                 "<button class='btn ghost' onclick=suggestRemedies()>Suggest minimal remedies</button>"
                 "</div>"
                 "<div id=suggestpanel></div>" + render_clinical_proposals()
                 + render_clinical_checklist(clinical_checklist, report.get("layers") or [],
                                            intake_priorities=intake_priorities,
                                            profile_unavailable=profile_unavailable,
                                            history_arriving=history_arriving,
                                            alias_map=alias_map, display_map=display_map,
                                            bottles_by_remedy=_bottles_by_remedy(dispensed),
                                            bottles_unavailable=bool(dispensed_error),
                                            free_factors=clinical_free_factors,
                                            botanical=clinical_botanical)
                 + history_links_html
                 # Glen, 15 Nov 2026: the live session section goes "above the causal chain".
                 + session + chain + narrative_section
                 + _AUTHOR_JS.replace("__TID__", tid)
                 + _FOLD_JS.replace("__FOLDTID__", re.sub(r"[^A-Za-z0-9_-]", "", tid))
                           .replace("__FOLDDONE__", "true" if client_notified else "false")
                 + "<script>loadClinicalProposals();loadClinicalCatalog();initClinicalDrag()</script>",
                 client_name=(c.get("name") or ""), client_email=(c.get("email") or ""))


def _money(cents):
    return f"${int(cents or 0) / 100:,.2f}"


def _step_done(ts=""):
    from dashboard.biofield_progress import short_date
    d = short_date(ts)
    return ("<td class=stepdone>&#10003;" + (f" <span class=food>{_e(d)}</span>" if d else "")
            + "</td>")


def _step_open(href, label, title):
    """An open step that only OPENS the place where it is done. Never acts."""
    return (f'<td><a class=step href="{_e(href)}" title="{_e(title)}">{_e(label)}</a></td>')


def _step_act(url, oid, label, question, amount_cents, recipient):
    """An open step that acts on production. It asks first (stepAct), and the POST
    carries the total and addressee that were confirmed: the server re-reads the
    order and refuses if either changed, and refuses any call without confirm:true."""
    return (f'<td><button type=button class=step data-url="{_e(url)}" data-order="{int(oid)}" '
            f'data-amount="{int(amount_cents or 0)}" data-recipient="{_e(recipient or "")}" '
            f'data-confirm="{_e(question)}" onclick="stepAct(this)">{_e(label)}</button></td>')


def _step_none(text="&ndash;", title=""):
    t = f' title="{_e(title)}"' if title else ""
    return f"<td class=food{t}>{text}</td>"


_APPROX = ("Matched by email: no invoice is stored for this test, so this may be another "
           "of the client's orders. Its buttons open the order instead of acting.")
_SHARED = ("This order is stored for another test too (a household), so it may not be this "
           "test's invoice alone. Its buttons open the order instead of acting.")


def _progress_cells(t):
    """The seven step cells for one authored test (Glen, 2026-10-23)."""
    p = t.get("progress") or {}
    tid = str(t.get("test_id") or "")
    qt = _q(tid, safe="")
    who = t.get("name") or "this client"
    cells = (_step_done(p["report_done"]) if p.get("report_done") else
             _step_open(f"/author/{qt}#narrative", "Write", "Generate and save the narrative"))
    cells += (_step_done(p["report_uploaded"]) if p.get("report_uploaded") else
              _step_open(f"/test/{qt}#publish", "Publish", "Opens Publish to Portal, to review first"))
    cells += (_step_done(p["report_emailed"]) if p.get("report_emailed") else
              _step_open(f"/test/{qt}#publish", "Email",
                         "Opens Publish to Portal, which sends the report email"))
    oid = p.get("order_id")
    order_url = f"/progress/order/{int(oid)}" if oid else ""
    if not oid:
        if p.get("orders_error"):
            why = "Orders unavailable: " + p["orders_error"]
            return cells + "".join(_step_none("?", why) for _ in range(4))
        if p.get("no_charge"):
            return cells + _step_none("No charge") + "".join(_step_none("n/a") for _ in range(3))
        return (cells + _step_open(f"/author/{qt}#feepanel", "Create", "Opens invoice creation")
                + "".join(_step_none() for _ in range(3)))
    if p.get("missing"):
        why = (p.get("orders_error") or "prod did not return it")
        return (cells + _step_none(f"#{int(oid)} ?", f"Stored order #{int(oid)}: {why}")
                + "".join(_step_none("?", why) for _ in range(3)))
    approx = p.get("basis") in ("email", "shared")
    amount = ("&asymp; " if approx else "") + _e(_money(p.get("amount_cents")))
    why = _SHARED if p.get("basis") == "shared" else _APPROX
    title = why if approx else f"Order #{int(oid)}"
    if p.get("cancelled"):
        cells += (f'<td><a class=step href="{_e(order_url)}" title="{_e(title)}">'
                  f"#{int(oid)} cancelled</a></td>")
        return cells + "".join(_step_none() for _ in range(3))
    cells += (f'<td{" class=approx" if approx else ""}><a href="{_e(order_url)}" '
              f'title="{_e(title)}">{amount}</a></td>')
    money = _money(p.get("amount_cents"))
    to = p.get("send_to") or ""
    client = p.get("recipient_email") or ""
    also = f" The client on the order is {client}." if client and client != to else ""
    paid = p.get("paid")
    if p.get("invoice_uploaded"):
        cells += _step_done()
    elif approx:
        cells += _step_open(order_url, "Open order", why)
    else:
        cells += _step_act(f"/author/{qt}/progress/invoice-publish", oid, "Publish",
                           f"Publish invoice #{int(oid)} for {money} to the portal of {to} "
                           f"({who})?{also} This changes production.",
                           p.get("amount_cents"), to)
    if p.get("invoice_emailed"):
        cells += _step_done(p["invoice_emailed"])
    elif paid == "full":
        cells += _step_none("n/a", "Paid, so no invoice email is needed")
    elif paid == "refunded":
        cells += _step_none("n/a", "Refunded, so no invoice email is sent from here")
    elif approx:
        cells += _step_open(order_url, "Open order", why)
    else:
        cells += _step_act(f"/author/{qt}/progress/invoice-email", oid, "Email",
                           f"Email invoice #{int(oid)} for {money} to {to} ({who})?{also} "
                           "This sends a real email, and any caregiver set to get copies "
                           "is emailed too. Sending also puts the invoice on the client's "
                           "portal.", p.get("amount_cents"), to)
    if paid == "full":
        cells += _step_done(p.get("paid_at"))
    elif paid == "part":
        cells += _step_open(order_url, f"{_money(p.get('paid_cents'))} paid",
                            "Part paid. Opens the order, where a payment can be recorded")
    elif paid == "refunded":
        cells += _step_open(order_url, "Refunded", "Payments were refunded. Opens the order")
    elif paid == "claimed":
        cells += _step_open(order_url, "Claimed", "The client says they paid. Opens the order")
    else:
        cells += _step_open(order_url, "Record", "Opens the order, where a payment can be recorded")
    return cells


_STEP_JS = (
    "<script>\n"
    "async function stepPost(btn,resend){\n"
    "  var body={order_id:Number(btn.dataset.order),amount_cents:Number(btn.dataset.amount),"
    "recipient:btn.dataset.recipient,confirm:true};\n"
    "  if(resend)body.resend=true;\n"
    "  var r=await fetch(btn.dataset.url,{method:'POST',headers:{'Content-Type':'application/json'},"
    "body:JSON.stringify(body)});return await r.json();\n"
    "}\n"
    "function stepUnknown(btn){btn.disabled=true;"
    "btn.textContent='result unknown, reload before retrying';}\n"
    "async function stepAct(btn){\n"
    "  if(!confirm(btn.dataset.confirm))return;\n"
    "  var t=btn.textContent;btn.disabled=true;btn.textContent='working...';\n"
    "  var j=null;\n"
    "  try{j=await stepPost(btn,false);\n"
    # A send within the last 15 minutes needs a second, explicit yes.
    "    if(j&&j.recent){if(!confirm('This invoice was already emailed at '+j.sent_at+"
    "'. Send it again to '+btn.dataset.recipient+'?')){btn.disabled=false;btn.textContent=t;return;}\n"
    "      j=await stepPost(btn,true);}\n"
    "  }catch(e){stepUnknown(btn);return;}\n"
    "  if(j&&j.ok){btn.parentNode.className='stepdone';btn.parentNode.innerHTML='&#10003; just now';return;}\n"
    "  if(j&&j.unknown){stepUnknown(btn);return;}\n"
    "  btn.disabled=false;btn.textContent=t;alert((j&&j.error)||'It did not go through.');\n"
    "}\n</script>")

_STEP_CSS = ("<style>.progress td{white-space:nowrap}.progress .stepdone{color:#7fd18b}"
             ".progress tr.finished td{opacity:.45}"
             ".progress .step{font-size:12px;padding:2px 8px;border-radius:6px;cursor:pointer;"
             "border:1px solid var(--line);background:transparent;color:var(--accent);"
             "text-decoration:none;display:inline-block}"
             ".progress .approx a{font-style:italic}</style>")


_REQ_SOURCE = {"email": "email", "portal": "portal chat", "ghl": "GoHighLevel",
               "order": "paid order"}


def _request_row(r):
    """One "Requested" line (Glen, 2026-10-23). Its first open step starts the test; a
    possible request asks Glen for Yes or No first. The other step cells are empty."""
    from dashboard.biofield_progress import short_date
    rid = int(r["id"])
    email = r.get("email") or ""
    payer = r.get("payer_email") or ""
    quote = r.get("quote") or ""
    src = _REQ_SOURCE.get(r.get("source"), r.get("source") or "")
    pill = {"pending_yes": "Possible", "done": "Done"}.get(r.get("status"), "Requested")
    who = (f"<span class=pill>{pill}</span> {_e(r.get('name') or email or '(unnamed)')}"
           + (f"<div class=food>{_e(email)}</div>" if email else "")
           + (f"<div class=food>Asked by {_e(payer)}</div>" if payer and payer != email else "")
           + (f"<div class=food>{_e(quote[:90])}{'&hellip;' if len(quote) > 90 else ''}</div>"
              if quote and r.get("source") == "order" else "")
           + (f"<div class=food title=\"{_e(quote)}\">&ldquo;{_e(quote[:90])}"
              f"{'&hellip;' if len(quote) > 90 else ''}&rdquo;</div>"
              if quote and r.get("source") != "order" else ""))
    when = (f"{_e(short_date(r.get('requested_at')) or str(r.get('requested_at') or '')[:10])}"
            f"<div class=food>by {_e(src)}</div>")
    if r.get("status") == "done":
        # Handled elsewhere (Glen, 2026-11-20): no buttons, it is finished.
        return (f"<tr id=req-{rid} class=finished><td>{who}</td><td>{when}</td>"
                "<td class=food>Done without a test here</td>"
                + "".join(_step_none() for _ in range(6)) + "</tr>")
    if r.get("status") == "pending_yes":
        # Start test first (Glen, 2026-12-04: "the first button"), then Yes, No, Done.
        act = (f"<td><button type=button class=step data-url=\"/request/{rid}/start\" "
               f"onclick=\"reqAct(this)\">Start test</button> "
               f"<button type=button class=step data-url=\"/request/{rid}/yes\" "
               f"onclick=\"reqAct(this)\">Yes</button> "
               f"<button type=button class=step data-url=\"/request/{rid}/no\" "
               f"onclick=\"reqAct(this)\">No</button> "
               f"<button type=button class=step data-url=\"/request/{rid}/done\" "
               f"title=\"Handled elsewhere: moves to Finished\" "
               f"onclick=\"reqAct(this)\">Done</button></td>")
    else:
        act = (f"<td><button type=button class=step data-url=\"/request/{rid}/start\" "
               f"onclick=\"reqAct(this)\">Start test</button></td>")
    return (f"<tr id=req-{rid} class=requested><td>{who}</td><td>{when}</td>{act}"
            + "".join(_step_none() for _ in range(6)) + "</tr>")


_REQ_JS = (
    "<script>\n"
    "async function reqAct(btn){\n"
    "  var t=btn.textContent;btn.disabled=true;btn.textContent='working...';\n"
    "  var j=null;\n"
    "  try{var r=await fetch(btn.dataset.url,{method:'POST',"
    "headers:{'Content-Type':'application/json'},body:'{}'});j=await r.json();}\n"
    "  catch(e){btn.textContent='result unknown, reload the list';return;}\n"
    "  if(j&&j.ok&&j.url){location.href=j.url;return;}\n"
    "  if(j&&j.ok){location.reload();return;}\n"
    "  btn.disabled=false;btn.textContent=t;alert((j&&j.error)||'It did not go through.');\n"
    "}\n</script>")


_GROUPS = (("requested", "Requested"), ("possible", "Possible"),
           ("started", "Started, not finished"), ("finished", "Finished"))
# Inside a card the plan's order: Possible first (Glen, 2026-11-20; round 2).
_CARD_GROUPS = (_GROUPS[1], _GROUPS[0], _GROUPS[2], _GROUPS[3])


def _person_key(email, name):
    """Cards are grouped by email, ignoring case and spaces (Glen, 2026-11-20)."""
    e = "".join((email or "").split()).lower()
    return e or "name:" + " ".join((name or "").lower().split())


def _authored_row(t):
    atid = _e(str(t.get("test_id") or ""))
    p = t.get("progress") or {}
    email = t.get("email") or ""
    return (f"<tr{' class=finished' if p.get('all_done') else ''}>"
            f"<td><a href='/author/{atid}'>{_e(t.get('name') or '(unnamed)')}</a> "
            f"<a class=food href='/test/{atid}'>(report)</a>"
            + (f"<div class=food>{_e(email)}</div>" if email else "") + "</td>"
            f"<td>{_e(t.get('date') or '')}</td>"
            + _progress_cells(t) + "</tr>")


_TABLE_HEAD = ("<table class=progress><tr><th rowspan=2>Client</th><th rowspan=2>Date</th>"
               "<th colspan=3>Report</th><th colspan=4>Invoice</th></tr>"
               "<tr><th>Done</th><th>Uploaded</th><th>Emailed</th>"
               "<th>Amount</th><th>Uploaded</th><th>Emailed</th><th>Paid</th></tr>")

_CARD_CSS = ("<style>.intake-tools{display:flex;gap:10px;align-items:center;flex-wrap:wrap;"
             "margin:12px 0}.intake-tools input{flex:1;min-width:200px}"
             ".pcard{border:1px solid var(--line);border-radius:10px;padding:10px 12px;"
             "margin:10px 0}.pcard>summary{cursor:pointer;list-style:none}"
             ".pcard h3{display:inline;margin:0;font-size:16px}"
             ".pcard tr.grp td{font-weight:600;padding-top:8px;opacity:1}"
             "[data-view=status] #intake-cards,[data-view=cards] #intake-status{display:none}"
             "</style>")

_CARD_JS = (
    "<script>\n"
    "(function(){\n"
    "  var root=document.getElementById('intake');if(!root)return;\n"
    "  var btn=document.getElementById('intake-view');\n"
    # One set of rows, moved between the two views, so no button exists twice.
    "  var rows=Array.prototype.slice.call(root.querySelectorAll('tr[data-ord]'));\n"
    "  rows.sort(function(a,b){return a.dataset.ord-b.dataset.ord;});\n"
    "  function place(v){rows.forEach(function(r){var to=document.getElementById("
    "v==='status'?'st-'+r.dataset.group:r.dataset.home);if(to)to.appendChild(r);});\n"
    "    root.querySelectorAll('#intake-status tbody').forEach(function(tb){"
    "tb.style.display=tb.querySelector('tr[data-ord]')?'':'none';});}\n"
    "  function set(v){root.setAttribute('data-view',v);place(v);btn.textContent=v==='cards'?"
    "'Show by status':'Show by person';try{localStorage.setItem('intake_view',v);}catch(e){}filter();}\n"
    "  var box=document.getElementById('intake-search');\n"
    "  function filter(){var q=box.value.trim().toLowerCase();"
    "var sel=root.getAttribute('data-view')==='cards'?'.pcard':'#intake-status tr[data-ord]';\n"
    "    root.querySelectorAll('.pcard,tr[data-ord]').forEach(function(el){el.style.display='';});\n"
    "    root.querySelectorAll(sel).forEach(function(el){"
    "el.style.display=(!q||el.getAttribute('data-search').indexOf(q)>=0)?'':'none';"
    "if(q&&el.tagName==='DETAILS')el.open=true;});\n"
    "    document.querySelectorAll('.fmrow').forEach(function(el){"
    "el.style.display=(!q||el.getAttribute('data-search').indexOf(q)>=0)?'':'none';});}\n"
    "  box.addEventListener('input',filter);\n"
    "  btn.addEventListener('click',function(){set(root.getAttribute('data-view')==='cards'?'status':'cards');});\n"
    "  var v='cards';try{if(localStorage.getItem('intake_view')==='status')v='status';}catch(e){}\n"
    "  set(v);\n"
    "})();\n</script>")


def _search_attr(*parts):
    return " data-search=\"" + _e(" ".join(p for p in parts if p).lower()) + "\""


def _intake_items(authored, requests):
    """Every item once: (key, name, email, group, row html), in list order."""
    items = []
    for r in requests or []:
        g = {"pending_yes": "possible", "done": "finished"}.get(r.get("status"), "requested")
        items.append((_person_key(r.get("email"), r.get("name")), r.get("name") or "",
                      r.get("email") or "", g, _request_row(r)))
    for t in authored or []:
        g = "finished" if (t.get("progress") or {}).get("all_done") else "started"
        items.append((_person_key(t.get("email"), t.get("name")), t.get("name") or "",
                      t.get("email") or "", g, _authored_row(t)))
    return items


def _person_cards(items):
    """One card per person (Glen, 2026-11-20). Cards that need Glen come first, then
    open tests, newest first; people with only finished tests come last, folded."""
    people = {}
    for idx, (key, name, email, g, row) in enumerate(items):
        p = people.setdefault(key, {"name": "", "names": [], "emails": [],
                                    "rows": {k: [] for k, _ in _GROUPS},
                                    "order": {k: [] for k, _ in _GROUPS}, "first": len(people)})
        p["order"][g].append(idx)
        p["name"] = p["name"] or name
        # Every name the person appears under is searchable (round 2).
        if name and name not in p["names"]:
            p["names"].append(name)
        if email and email not in p["emails"]:
            p["emails"].append(email)
        p["rows"][g].append((g, row))
    # One name under two emails: link the cards, never merge them.
    by_name = {}
    for key, p in people.items():
        for nm in {" ".join(x.lower().split()) for x in p["names"]}:
            if nm:
                by_name.setdefault(nm, []).append(key)
    ids = {key: f"pc-{i}" for i, key in enumerate(people)}
    # Tag each row with where it lives in the cards and its place in the list.
    ordn = 0
    for key, p in people.items():
        for g in p["rows"]:
            tagged = []
            for _g, row in p["rows"][g]:
                end = row.index(">")      # the row's own attributes stay first
                tagged.append(row[:end] + f" data-ord={p['order'][_g].pop(0)} "
                              f"data-group={g} data-home={ids[key]}-{g}"
                              + _search_attr(*p["names"], *p["emails"]) + row[end:])
            p["rows"][g] = tagged

    def rank(item):
        key, p = item
        r = p["rows"]
        tier = 0 if (r["requested"] or r["possible"]) else (1 if r["started"] else 2)
        return (tier, p["first"])

    cards = []
    for key, p in sorted(people.items(), key=rank):
        r = p["rows"]
        n_items = sum(len(v) for v in r.values())
        only_done = not (r["requested"] or r["possible"] or r["started"])
        others = sorted({k for nm in p["names"]
                         for k in by_name.get(" ".join(nm.lower().split()), []) if k != key},
                        key=lambda k: people[k]["first"])
        also = "".join(
            f"<div class=food>Also under another email: <a href='#{ids[k]}'>"
            f"{_e(', '.join(people[k]['emails']) or people[k]['name'])}</a></div>" for k in others)
        body = "".join(
            f"<tbody id={ids[key]}-{g}><tr class=grp><td colspan=9>{label}</td></tr>"
            + "".join(r[g]) + "</tbody>"
            for g, label in _CARD_GROUPS if r[g])
        cards.append(
            f"<details class=pcard id={ids[key]}{'' if only_done else ' open'}"
            + _search_attr(*p["names"], *p["emails"]) + ">"
            f"<summary><h3>{_e(p['name'] or (p['emails'] or ['(unnamed)'])[0])}</h3> "
            f"<span class=food>{_e(', '.join(p['emails']))} &middot; "
            f"{n_items} item{'' if n_items == 1 else 's'}</span></summary>"
            + also + _TABLE_HEAD + body + "</table></details>")
    return "".join(cards)


def _status_table():
    """The status view (Glen, 2026-11-20): Requested, Possible, Started, Finished. It
    starts empty; the page moves each card's rows here, so no button exists twice."""
    return (_TABLE_HEAD + "".join(f"<tbody id=st-{g}><tr class=grp><td colspan=9>{label}"
                                  "</td></tr></tbody>" for g, label in _GROUPS) + "</table>")


def render_list_html(tests, q="", authored=None, requests=None):
    authored = authored or []
    items = _intake_items(authored, requests)
    errs = {(t.get("progress") or {}).get("orders_error") for t in authored} - {None, ""}
    note = "".join(f"<p class=food>Invoice columns unavailable: {_e(e)}.</p>" for e in sorted(errs))
    if items:
        asection = (
            "<h2>Your authored tests</h2>" + note
            + "<div id=intake data-view=cards>"
            "<div class=intake-tools><input type=search id=intake-search "
            "placeholder='Find a person by name or email' autocomplete=off>"
            "<button type=button class=btn id=intake-view>Show by status</button></div>"
            "<div id=intake-cards>" + _person_cards(items) + "</div>"
            "<div id=intake-status>" + _status_table() + "</div></div>"
            + _STEP_CSS + _CARD_CSS + _STEP_JS + (_REQ_JS if requests else "") + _CARD_JS)
    else:
        asection = ("<h2>Your authored tests</h2>" + note + _TABLE_HEAD
                    + "<tr><td colspan=9 class=food>None yet — click New test.</td></tr></table>")
        if tests:
            # Round 2: the FileMaker rows stay searchable with no new items.
            asection += ("<div id=intake data-view=cards><div class=intake-tools>"
                         "<input type=search id=intake-search placeholder='Find a person by "
                         "name or email' autocomplete=off><button type=button class=btn "
                         "id=intake-view hidden>Show by status</button></div></div>"
                         + _CARD_CSS + _CARD_JS)
    rows = ""
    for t in tests or []:
        rows += (
            "<tr class=fmrow" + _search_attr(t.get("name"), t.get("email")) + ">"
            f"<td><a href='/test/{_e(str(t.get('test_id') or ''))}'>{_e(t.get('name') or '(unknown)')}</a></td>"
            f"<td>{_e(t.get('email') or '')}</td>"
            f"<td>{_e(t.get('date') or '')}</td>"
            f"<td><span class=pill>{_e(str(t.get('layer_count') or 0))}</span></td>"
            "</tr>")
    body = (
        "<h1>Biofield Analysis</h1>"
        "<p class=sub>Causal Chain Reports — local, from your FileMaker data and your own authored tests.</p>"
        "<p><a href='/clinical-tags'>&rarr; Clinical Tags review queue</a></p>"
        "<form method=post action='/author/new'><button class=btn type=submit>+ New test</button></form>"
        + asection +
        "<form method=get><input type=search name=q placeholder='Search FileMaker tests' "
        f"value='{_e(q or '')}'></form>"
        "<h2>FileMaker tests</h2>"
        "<table><tr><th>Client</th><th>Email</th><th>Date</th><th>Remedies</th></tr>"
        f"{rows}</table>")
    return _page("Biofield Analysis", body)


def _bottles_by_remedy(dispensed):
    """{lowercased remedy name: bottles} from the dispensed rows already computed
    for this client. Keyed on the name because a layer card holds a name, not a
    slug, and the same name is what the dispensed panel shows."""
    out = {}
    for row in dispensed or []:
        name = str((row or {}).get("name") or "").strip().lower()
        n = (row or {}).get("bottles")
        if name and n:
            out[name] = n
    return out


def _bottles_label(row):
    """"5 bottles", or an em dash for a row cached before the field existed."""
    n = row.get("bottles")
    if n is None:
        return "&mdash;"
    return f"{n} bottle{'' if n == 1 else 's'}"


def render_dispensed_panel(rows, open_=False, error=None):
    """What this client has been dispensed before, most often first.

    Collapsed by default: it is a reference, not the work. The raw count sits
    beside every percentage because "100%" off two orders and off forty are very
    different claims, and a bare percentage hides which one you are looking at.

    Each row carries a condition box so a familiar remedy can be attached to a
    symptom without leaving the page; it writes through the same store the
    clinical checklist reads.
    """
    rows = rows or []
    n = rows[0]["orders_considered"] if rows else 0
    head = ("<button class='btn ghost' onclick=toggleDispensed() id=dispbtn>"
            + ("Hide" if open_ else "Show") + " previously dispensed</button>")
    # Store orders that could not be read, above FileMaker rows that could. The error
    # used to replace the rows: a timed-out store lookup hid all 8 of Linda Maher's
    # FileMaker invoices (2026-10-12).
    partial = ""
    if error and rows:
        partial = ("<div class=food style='margin-top:8px'>"
                   "<b>Store orders unavailable:</b> " + _e(str(error)) +
                   ". The list below is from FileMaker only.</div>")
    if error and not rows:
        # An empty panel used to say "no order history" whether the client had none or
        # the lookup had failed. Those are opposite facts and it stated the reassuring
        # one. Say which it is, and say what to do about it.
        body = ("<div class=food style='margin-top:8px'>"
                "<b>History unavailable.</b> " + _e(str(error)) +
                "<br><span style='opacity:.75'>This is not a client with no purchases. "
                "The panel could not read the order history at all.</span></div>")
    elif not rows:
        body = ("<div class=food style='margin-top:8px'>No order history for this client yet.</div>")
    else:
        items = ""
        for r in rows:
            nm = _e(r["name"])
            chips = "".join(
                # The condition rides in a data attribute, not inlined into a JS
                # string: a name with an apostrophe (Meniere's) would break the
                # handler, and escaping for HTML and for JS are different jobs.
                f"<button class=chip data-cond=\"{_e(cond)}\" onclick=attachPair(this)>"
                f"{_e(cond)}</button>"
                for cond in (r.get("conditions") or []))
            if not chips:
                chips = "<span class=food>&mdash;</span>"
            items += (
                "<div class=disprow style='display:flex;align-items:center;gap:8px;padding:4px 0'>"
                f"<span class=pill style='min-width:52px;text-align:right'>{r['pct']}%</span>"
                f"<span class=food style='min-width:64px'>{r['count']} of {r['orders_considered']}</span>"
                # Glen, 2026-09-16: orders containing it is not the same question as
                # how much they actually took home.
                f"<span class=pill style='min-width:74px;text-align:right' "
                f"title='Bottles bought across these orders'>{_bottles_label(r)}</span>"
                f"<button class='linkish' style='flex:1;text-align:left' "
                f"onclick=\"pickCondition(this)\" title='Add this remedy to a condition'>{nm}</button>"
                f"<span style='flex:1.2;display:flex;flex-wrap:wrap;gap:4px'>{chips}</span>"
                "<span class=food data-msg></span></div>")
        body = (partial + f"<div class=food style='margin:6px 0'>Across this client's last {n} "
                f"order{'' if n == 1 else 's'}.</div>"
                + items)
    style = "" if open_ else "display:none"
    return ("<div class=card>"
            "<div class=food style='text-transform:uppercase;font-size:11px;letter-spacing:.08em'>"
            "Previously dispensed</div>"
            f"{head}<div id=dispbody style='{style}'>{body}</div></div>")


def render_suggest_panel(data):
    """Editable minimal-remedy set: each remedy is a searchable input (catalog
    datalist), rows drag-reorder, edits + order auto-save per test. Buttons:
    recompute from scan, save as a reusable stress-pattern template, and append
    the whole sequence as new causal-chain layers."""
    data = data or {}
    picks = data.get("picks") or []
    unc = data.get("uncovered") or []
    if not picks and not unc:
        return "<div class=card><div class=food>No active required stresses to consolidate.</div></div>"
    source = data.get("source") or "computed"
    badge = {"saved": "saved", "pattern": "from saved pattern",
             "computed": "computed"}.get(source, source)
    rows = ""
    for p in picks:
        rem = _e(p.get("remedy") or "")
        covers = p.get("covers") or []
        cov = ((f"<span class=food>covers {_e(', '.join(covers))} "
                f"<span class=pill>{len(covers)}</span></span>") if covers else
               "<span class=food>covers nothing listed</span>")
        rows += (
            "<li class=mrrow draggable=true ondragstart='mrDragStart(event)' "
            "ondragover='mrDragOver(event)' ondragleave='mrDragLeave(event)' "
            "ondrop='mrDrop(event)' ondragend='mrDragEnd(event)'>"
            "<span class=mrhandle title='Drag to reorder'>&#9776;</span>"
            f"<input class=mrname list=catalog value=\"{rem}\" onchange='mrEdit(this)' "
            "title='Click and type to search remedies'>"
            "<button type=button class='btn ghost mraddone' style='font-size:11px' "
            "onclick='mrAddOne(this)' "
            "title='Append this remedy as a new layer at the bottom of the chain now'>"
            "+ layer</button>"
            f"{cov}</li>")
    unc_html = (f"<div class=food style='margin-top:6px'>No listed remedy for: "
                f"{_e(', '.join(unc))}</div>" if unc else "")
    btns = ("<div style='margin-top:8px;display:flex;gap:6px;flex-wrap:wrap'>"
            "<button class='btn ghost' style='font-size:11px' onclick='mrRecompute()'>"
            "Recompute from scan</button>"
            "<button class='btn ghost' style='font-size:11px' onclick='mrSavePattern(this)'>"
            "Save for this stress pattern</button>"
            "<button class='btn' style='font-size:11px' onclick='mrApplyChain(this)'>"
            "Add to causal chain</button></div>")
    head = ("<div class=food style='text-transform:uppercase;font-size:11px;letter-spacing:.08em'>"
            f"Minimal remedy set <span class=pill>{_e(badge)}</span></div>")
    return (f"<div class=card>{head}"
            f"<ol id=mrlist style='margin:6px 0 0;padding-left:20px'>{rows}</ol>"
            f"{unc_html}{btns}</div>")


def render_layer_candidates_panel(layer_candidates):
    """Per-layer ranked pick-list: each layer shows its current default remedy plus a
    collapsed 'alternatives' list (coverage-first, learned picks flagged). Picking one
    calls layerPick(this) -> POST .../layer/<n>/select. Pure HTML; '' when no layers."""
    lcs = layer_candidates or []
    if not lcs:
        return ""
    blocks = ""
    for L in lcs:
        n = str(L.get("n"))
        head = _e(L.get("head") or "")
        default = _e(", ".join(L.get("default") or []) or "—")
        cands = L.get("candidates") or []
        btns = ""
        for c in cands:
            rem = c.get("remedy") or ""
            tags = []
            if c.get("is_default"):
                tags.append("current")
            if c.get("used_before"):
                tags.append("★ used before")
            if c.get("source") == "functional":
                tags.append("functional")
            elif c.get("coverage"):
                tags.append(f"covers {c['coverage']}")
            if c.get("second_order"):
                tags.append("second order: " + ", ".join(c["second_order"]))
            tag = (f" <span class=food>({_e(', '.join(tags))})</span>") if tags else ""
            cls = "btn ghost lcpick" + (" lccur" if c.get("is_default") else "")
            btns += (f"<button type=button class='{cls}' data-n=\"{_e(n)}\" "
                     f"data-remedy=\"{_e(rem)}\" onclick='layerPick(this)' "
                     "style='font-size:11px;margin:2px 4px 2px 0'>"
                     f"{_e(rem)}{tag}</button>")
        blocks += (f"<div class=lclayer style='margin:6px 0'>"
                   f"<div class=food style='font-size:11px'>Layer {_e(n)}"
                   f"{(' &middot; ' + head) if head else ''} &middot; default: {default}</div>"
                   f"<details><summary class=food style='font-size:11px;cursor:pointer'>"
                   f"alternatives ({len(cands)}) &#9662;</summary>"
                   f"<div style='margin-top:4px'>{btns or '<span class=food>none</span>'}</div>"
                   "</details></div>")
    return ("<div class=card><div class=food style='text-transform:uppercase;font-size:11px;"
            f"letter-spacing:.04em'>Layer alternatives</div>{blocks}</div>")


# Glen, 2026-10-16: "The list needs to be categorized: 1. Body Energetics (e4l
# findings) 2. Mind Observations (symptoms, conditions), and 3. Spirit (Biofield
# findings: Terrain phase)". Which source is which is his 2026-09-18 ruling, kept in
# biofield_program, so this list and the program can never disagree.
STRESS_GROUPS = (("body", "Body Energetics", "E4L findings"),
                 ("mind", "Mind Observations", "symptoms, conditions"),
                 ("spirit", "Spirit", "Biofield findings"))


def _code_html(s):
    """The stress's code in bold, only where it says something the label does not.
    A mined stress's code is its own label normalised, so it read "anemia anemia"
    (Glen, 2026-10-16). Only an E4L scan code is a separate fact."""
    from dashboard.biofield_stress import _norm
    code = (s.get("code") or "").strip()
    if not code or s.get("source") not in (None, "", "scan") or _norm(code) == _norm(s.get("label")):
        return ""
    return f"<b>{_e(code)}</b> "


def stress_group(source):
    from dashboard.biofield_program import BODY_SOURCES, SPIRIT_SOURCES
    source = (source or "").strip()
    if source in BODY_SOURCES:
        return "body"
    # 'chain' rows came off the causal chain the Biofield test built.
    if source in SPIRIT_SOURCES or source == "chain":
        return "spirit"
    return "mind"      # the Clinical summary, tags, comms, pasted notes, records


def render_stress_panel(data):
    data = data or {}
    layer_options = "<option value=''>Select layer…</option>"
    for layer in data.get("by_layer") or []:
        rids = ",".join(str(r) for r in layer.get("rids") or [])
        label = f"#{int(layer.get('layer') or 0)} — {(layer.get('head') or '(no head)').strip()}"
        layer_options += f"<option value='{_e(rids)}'>{_e(label)}</option>"
    def _row(s, active, drag=False):
        sid = int(s.get("id") or 0)
        tag = _e(s.get("balance") or "")
        by = _e(s.get("balanced_by") or "")
        bytxt = f" <span class=food>&middot; {by}</span>" if (not active and by) else ""
        if drag:
            select_id = f"stress-layer-{sid}"
            btn = (f"<select id='{select_id}' style='font-size:11px'>{layer_options}</select> "
                   f"<button class='btn ghost' style='font-size:11px' "
                   f"onclick=\"balanceToLayer({sid},document.getElementById('{select_id}'))\">"
                   "Balance</button>")
        else:
            btn = (f"<button class='btn ghost' style='font-size:11px' "
                   f"onclick=\"balanceStress({sid},{'true' if active else 'false'})\">"
                   f"{'Balance' if active else 'Reactivate'}</button>")
        # Unassigned stresses: an Assign button auto-picks the best-fit layer (LLM).
        assign_btn = (f" <button class='btn ghost' style='font-size:11px' "
                      f"onclick=\"assignStress({sid})\">Assign</button>" if drag else "")
        # Glen, 2026-09-16: "I need to be able to edit and/or delete stresses added
        # from transcript." Those carry source='voice' (interpret_stresses ->
        # add_voice_stress), and only 'tag' offered a control, so the ones he wanted
        # to correct had none. Every hand-and-machine source is editable now.
        # 'scan' stays alone: it comes from the E4L scan itself, and editing one would
        # put the intake at odds with the scan it was built from.
        delete_btn = ""
        if s.get("source") != "scan":
            label_js = str(s.get("label") or "").replace("\\", "\\\\").replace("'", "\\'")
            delete_btn = (f" <button class='btn ghost' style='font-size:11px' "
                          f"onclick=\"renameStress({sid},'{_e(label_js)}')\" "
                          "title='Correct the wording of this stress'>Edit</button>"
                          f" <button class='btn ghost' style='font-size:11px;color:var(--err)' "
                          f"onclick=\"deleteStress({sid},'{_e(label_js)}')\" "
                          "title='Delete this stress from the intake'>Delete</button>")
        # …and are still draggable onto a layer card as a manual override.
        drag_attr = (f" class=sdrag draggable=true ondragstart=\"stressDragStart(event,{sid})\" "
                     "ondragend=stressDragEnd(event) title='Drag onto a layer to cover it'"
                     if drag else "")
        return (f"<li{drag_attr}>{_code_html(s)}{_e(s.get('label') or '')} "
                f"<span class=pill>{tag}</span>{bytxt} {btn}{assign_btn}{delete_btn}</li>")
    if "by_layer" in data:
        # Per-layer grouping: every AI-created stress under each causal-chain layer
        # (covered-by-remedy or head match), a stress may appear under several layers.
        def _list(stresses, drag=False):
            groups = {}
            for s in stresses or []:
                groups.setdefault(stress_group(s.get("source")), []).append(s)
            out = ""
            for key, title, what in STRESS_GROUPS:
                members = groups.get(key, [])
                if not members:
                    continue
                out += (f"<li class=stress-group data-group={key} style='list-style:none;"
                        "margin:6px 0 2px -18px;font-size:11px;font-weight:700;"
                        f"color:var(--muted)'>{title} <span style='font-weight:400'>"
                        f"&middot; {what}</span></li>")
                if key != "mind":
                    out += "".join(_row(s, not s.get("balanced"), drag) for s in members)
                    continue
                # Glen, 2026-10-16: "categorize within Mind: Symptoms, Labs, Conditions".
                # Unsorted, or not sorted yet, goes under Symptoms (his ruling).
                from dashboard.stress_kinds import SUBGROUPS
                for kind, name in SUBGROUPS:
                    rows = "".join(_row(s, not s.get("balanced"), drag) for s in members
                                   if (s.get("kind") or "symptom") == kind)
                    if rows:
                        out += (f"<li class=stress-subgroup data-kind={kind} "
                                "style='list-style:none;margin:3px 0 1px -8px;font-size:11px;"
                                f"font-style:italic;color:var(--muted)'>{name}</li>{rows}")
            return out
        parts = []
        for L in data.get("by_layer") or []:
            sub = " &middot; ".join(x for x in [_e(L.get("head") or ""),
                                                _e(L.get("remedy") or "")] if x)
            items = _list(L.get("stresses"))
            body = (f"<ul style='margin:4px 0;padding-left:18px'>{items}</ul>" if items
                    else "<div class=food style='margin:2px 0 6px'>No stresses on this layer.</div>")
            add_in = (f"<input class=stress-add data-loccombo placeholder='add balanced stress…' "
                      f"onkeydown=\"if(event.key==='Enter'){{addStress(this.value,{int(L.get('layer'))});this.value=''}}\" "
                      f"style='width:100%;margin:2px 0 8px;font-size:12px'>")
            parts.append(f"<div class=food style='font-weight:600;margin-top:6px'>"
                         f"Layer {_e(str(L.get('layer')))}"
                         + (f" <span style='font-weight:400'>&mdash; {sub}</span>" if sub else "")
                         + "</div>" + body + add_in)
        un = _list(data.get("unassigned"), drag=True)
        if un:
            parts.append("<div class=food style='font-weight:600;margin-top:6px'>"
                         "Unassigned "
                         "<button class='btn ghost' style='font-size:11px' "
                         "onclick='assignAllStresses()'>Assign all</button>"
                         " <span style='font-weight:400'>&mdash; or drag one onto a layer</span></div>"
                         f"<ul style='margin:4px 0;padding-left:18px'>{un}</ul>")
        parts.append("<div class=food style='font-weight:600;margin-top:8px'>Add active stress</div>"
                     "<input class=stress-add data-loccombo placeholder='add active stress…' "
                     "onkeydown=\"if(event.key==='Enter'){addStress(this.value,null);this.value=''}\" "
                     "style='width:100%;margin:2px 0 6px;font-size:12px'>")
        inner = "".join(parts) or "<div class=food style='margin-top:6px'>No stresses yet.</div>"
        return ("<div class=card><div class=food style='text-transform:uppercase;font-size:11px;"
                "letter-spacing:.08em'>Stresses by layer</div>" + inner + "</div>")
    act = "".join(_row(s, True) for s in data.get("active") or [])
    bal = "".join(_row(s, False) for s in data.get("balanced") or [])
    act_html = (f"<div class=food style='font-weight:600;margin-top:6px'>Active &mdash; to balance</div>"
                f"<ul style='margin:4px 0;padding-left:18px'>{act}</ul>") if act else (
                "<div class=food style='margin-top:6px'>No active stresses.</div>")
    bal_html = (f"<div class=food style='font-weight:600;margin-top:6px'>Balanced</div>"
                f"<ul style='margin:4px 0;padding-left:18px'>{bal}</ul>") if bal else ""
    return ("<div class=card><div class=food style='text-transform:uppercase;font-size:11px;"
            "letter-spacing:.08em'>Stress balancing</div>" + act_html + bal_html + "</div>")
