/* Console "Add client" form, shared by Portal Links and People > Client.
   Glen, 7 Dec 2026: "We're going to build an add client button in our console", then
   "Is it in the console under people client? If not add one there."

   Usage: <div data-add-client></div> then load this script. Each such element gets the form.
   It posts to /api/console/clients/add: preview first, then add. The server makes the record
   and portal and sends the welcome once, never to a blocked address. */
(function () {
  var CSS = '.rm-addc{margin:0 0 18px;padding:12px 14px;border:1px solid rgba(127,140,135,.45);border-radius:10px}'
    + '.rm-addc h2{margin:0 0 4px;font-size:16px}'
    + '.rm-addc .rm-sub{opacity:.75;font-size:12px}'
    + '.rm-addc .rm-row{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 6px}'
    + '.rm-addc input,.rm-addc textarea{box-sizing:border-box;padding:8px 10px;border-radius:8px;'
    + 'border:1px solid rgba(127,140,135,.6);background:transparent;color:inherit;font:inherit}'
    + '.rm-addc input{min-width:220px;flex:1}'
    + '.rm-addc textarea{width:100%;min-height:70px}'
    + '.rm-addc button{padding:7px 12px;border-radius:8px;cursor:pointer}'
    + '.rm-addc button:disabled{opacity:.5;cursor:not-allowed}'
    + '.rm-addc pre{white-space:pre-wrap;padding:10px;border-radius:8px;font-size:13px;'
    + 'border:1px solid rgba(127,140,135,.35)}'
    + '.rm-addc .rm-ok{color:#2f8f5e}.rm-addc .rm-warn{color:#b8862b}.rm-addc .rm-err{color:#c0392b}'
    + ':root[data-theme="dark"] .rm-addc .rm-ok{color:#8fd39a}:root[data-theme="dark"] .rm-addc .rm-warn{color:#d4a843}'
    + ':root[data-theme="dark"] .rm-addc .rm-err{color:#ee8888}'
    + '.rm-addc .rm-out{margin-top:6px;font-size:13px}';

  function esc(s) { var d = document.createElement('div'); d.textContent = (s == null ? '' : s); return d.innerHTML; }
  function key() { try { return localStorage.getItem('console_key') || ''; } catch (e) { return ''; } }

  function mount(el) {
    if (el.getAttribute('data-add-client-mounted')) return;
    el.setAttribute('data-add-client-mounted', '1');
    el.className = (el.className ? el.className + ' ' : '') + 'rm-addc';
    el.innerHTML = '<h2>Add client</h2>'
      + '<div class="rm-sub">Makes their record and portal, then emails the portal welcome with the sign-in page. '
      + 'The welcome goes once per address and never to a blocked address.</div>'
      + '<div class="rm-row"><input data-f="name" type="text" placeholder="Full name">'
      + '<input data-f="email" type="text" placeholder="Email"></div>'
      + '<textarea data-f="note" maxlength="1000" placeholder="Optional welcome note, up to 1000 characters. '
      + 'It goes in the email under the greeting."></textarea>'
      + '<div class="rm-row"><button data-a="preview">Preview email</button>'
      + '<button data-a="send" disabled>Add client and send welcome</button></div>'
      + '<div class="rm-out"></div>';
    var f = function (n) { return el.querySelector('[data-f="' + n + '"]'); };
    var out = el.querySelector('.rm-out');
    var sendBtn = el.querySelector('[data-a="send"]');
    var previewed = '';

    function fields() {
      return { name: f('name').value.trim(), email: f('email').value.trim().toLowerCase(), note: f('note').value };
    }
    ['name', 'email', 'note'].forEach(function (n) {
      f(n).addEventListener('input', function () { sendBtn.disabled = true; previewed = ''; });
    });

    async function go(preview) {
      var v = fields();
      if (!preview && JSON.stringify(v) !== previewed) {
        out.innerHTML = '<span class="rm-warn">Preview the email first.</span>'; return;
      }
      out.innerHTML = '<span>' + (preview ? 'Building preview' : 'Adding') + '</span>';
      if (!preview) sendBtn.disabled = true;
      var r, j;
      try {
        r = await fetch('/api/console/clients/add', {
          method: 'POST', headers: { 'X-Console-Key': key(), 'Content-Type': 'application/json' },
          body: JSON.stringify({ name: v.name, email: v.email, note: v.note, preview: preview })
        });
        j = await r.json();
      } catch (e) {
        out.innerHTML = '<span class="rm-err">The request failed. Check the client before trying again.</span>';
        return;
      }
      if (r.status >= 400 && !j.welcome) {
        out.innerHTML = '<span class="rm-err">' + esc(j.error || 'error') + '</span>';
        if (!preview) sendBtn.disabled = false;
        return;
      }
      var facts = esc((j.person_existed ? 'Record already existed.' : 'New record.') + ' '
        + (j.portal_existed ? 'Portal already existed.' : 'New portal.')
        + (j.merged_from ? ' That address was merged into ' + j.email + '.' : ''));
      if (preview) {
        var will = j.suppressed ? '<span class="rm-warn">This address is blocked, so no welcome will be sent.</span>'
          : j.already_welcomed ? '<span class="rm-warn">A welcome already went to this person, so none will be sent.</span>'
          : '<span class="rm-ok">The welcome below will be sent.</span>';
        out.innerHTML = facts + '<br>' + will + '<pre><b>' + esc(j.subject) + '</b>\n\n' + esc(j.text) + '</pre>';
        previewed = JSON.stringify(v);
        sendBtn.disabled = false;
        return;
      }
      previewed = '';
      var added = '<span class="rm-ok">Added.</span> ';
      var msg = {
        'sent': '<span class="rm-ok">Added. Welcome sent (' + esc(j.sent_via || 'email') + ').</span>',
        'already-sent': added + '<span class="rm-warn">A welcome went earlier, so none was sent now.</span>',
        'skipped-suppressed': added + '<span class="rm-warn">The address is blocked, so no welcome was sent.</span>',
        'unknown': added + '<span class="rm-warn">The send reported a problem after it started, so the welcome may have gone out. Check with the client before sending anything else.</span>',
        'not-sent': added + '<span class="rm-err">The welcome did not send: ' + esc(j.error || j.sent_via || 'unknown') + '. Try again later.</span>',
        'not-sent-guard-held': added + '<span class="rm-err">The welcome did not send, and a retry will wrongly say it went. Tell Platform.</span>'
      };
      out.innerHTML = facts + '<br>' + (msg[j.welcome] || esc(j.welcome || ''));
      el.dispatchEvent(new CustomEvent('client-added', { bubbles: true, detail: { email: j.email, welcome: j.welcome } }));
    }
    el.querySelector('[data-a="preview"]').addEventListener('click', function () { go(true); });
    sendBtn.addEventListener('click', function () { go(false); });
  }

  function boot() {
    if (!document.getElementById('rm-addc-css')) {
      var st = document.createElement('style'); st.id = 'rm-addc-css'; st.textContent = CSS;
      document.head.appendChild(st);
    }
    Array.prototype.forEach.call(document.querySelectorAll('[data-add-client]'), mount);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
