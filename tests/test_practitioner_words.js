// tests/test_practitioner_words.js
// Run: node tests/test_practitioner_words.js
//
// Glen, 2026-12-01: "If the practitioner is licensed it can say patients. If they are a
// coach use clients." Runs the REAL static/js/practitioner-words.js against a tiny DOM.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'js', 'practitioner-words.js'), 'utf8');

function text(v) { return {nodeType: 3, nodeValue: v, nextSibling: null, parentNode: null}; }
function el(tag, kids, attrs) {
  const n = {nodeType: 1, tagName: tag, attrs: attrs || {}, firstChild: null, nextSibling: null,
    parentNode: null,
    hasAttribute(a) { return a in this.attrs; }, getAttribute(a) { return this.attrs[a]; },
    setAttribute(a, v) { this.attrs[a] = v; }};
  (kids || []).forEach((k, i, all) => {
    if (i === 0) n.firstChild = k; k.nextSibling = all[i + 1] || null; k.parentNode = n; });
  return n;
}

function page() {
  const n = {
    t1: text('Ship to your patient. Patients pay you. PATIENT list.'),
    t2: text('outpatient patiently'),
    opt: text('Patient'),
    area: text('patient notes typed'),
    data: text('Patient Zero Tea'),
  };
  n.inp = el('INPUT', [], {placeholder: 'Patient name'});
  n.ta = el('TEXTAREA', [n.area], {placeholder: 'Note for your patient'});
  n.scr = el('SCRIPT', [text('var patient = 1;')]);
  const body = el('BODY', [el('P', [n.t1]), el('P', [n.t2]), n.inp, n.ta, n.scr,
                           el('SELECT', [el('OPTION', [n.opt])]),
                           el('SPAN', [n.data], {'data-pw-off': ''})]);
  const ctx = {window: {}, document: {body}};
  vm.runInNewContext(src, ctx);
  n.PW = ctx.window.PW;
  return n;
}

// A coach sees "client" in our wording, case and plural kept.
let p = page();
p.PW.setRole('coach');
assert.strictEqual(p.t1.nodeValue, 'Ship to your client. Clients pay you. CLIENT list.');
assert.strictEqual(p.t2.nodeValue, 'outpatient patiently');              // whole words only
assert.strictEqual(p.inp.attrs.placeholder, 'Client name');
assert.strictEqual(p.ta.attrs.placeholder, 'Note for your client');      // a textarea's label
assert.strictEqual(p.area.nodeValue, 'patient notes typed');             // ...not its content
assert.strictEqual(p.opt.nodeValue, 'Patient');                          // option text = value
assert.strictEqual(p.data.nodeValue, 'Patient Zero Tea');                // data-pw-off
assert.strictEqual(p.scr.firstChild.nodeValue, 'var patient = 1;');
assert.strictEqual(p.PW.swap('the patient’s name'), 'the client’s name');

// Switching back to licensed restores every original.
p.PW.setRole('licensed');
assert.strictEqual(p.t1.nodeValue, 'Ship to your patient. Patients pay you. PATIENT list.');
assert.strictEqual(p.inp.attrs.placeholder, 'Patient name');
assert.strictEqual(p.ta.attrs.placeholder, 'Note for your patient');
assert.strictEqual(p.PW.swap('patients'), 'patients');

// A licensed practitioner, or an unknown role, keeps "patient".
for (const role of ['licensed', '', null, undefined]) {
  p = page();
  p.PW.setRole(role);
  assert.strictEqual(p.t1.nodeValue, 'Ship to your patient. Patients pay you. PATIENT list.');
}
// Role is read case-blind.
p = page(); p.PW.setRole('Coach');
assert.strictEqual(p.PW.swap('patient'), 'client');
console.log('ok test_practitioner_words');

// The observer path: our own swap must not overwrite the saved original, an attribute
// set later inside [data-pw-off] stays, and a later licensed role restores.
{
  let cb = null;
  const added = text('Patient added later');
  const host = el('DIV', []);
  const offEl = el('SPAN', [], {});
  const body = el('BODY', [host, el('DIV', [offEl], {'data-pw-off': ''})]);
  const ctx = {window: {MutationObserver: function (f) { cb = f; this.observe = () => {};
                                                         this.disconnect = () => {}; }},
               document: {body}};
  ctx.MutationObserver = ctx.window.MutationObserver;
  vm.runInNewContext(src, ctx);
  const PW = ctx.window.PW;
  PW.setRole('coach');
  host.firstChild = added; added.parentNode = host;
  cb([{type: 'childList', addedNodes: [added]}]);
  assert.strictEqual(added.nodeValue, 'Client added later');
  cb([{type: 'characterData', target: added}]);           // fired by our own write
  offEl.setAttribute('title', 'Patient Zero Tea');
  cb([{type: 'attributes', target: offEl, attributeName: 'title'}]);
  assert.strictEqual(offEl.attrs.title, 'Patient Zero Tea');
  PW.setRole('licensed');
  assert.strictEqual(added.nodeValue, 'Patient added later');
  console.log('ok observer path');
}
