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

function text(v) { return {nodeType: 3, nodeValue: v, nextSibling: null}; }
function el(tag, kids, attrs) {
  const n = {nodeType: 1, tagName: tag, attrs: attrs || {}, firstChild: null, nextSibling: null,
    hasAttribute(a) { return a in this.attrs; }, getAttribute(a) { return this.attrs[a]; },
    setAttribute(a, v) { this.attrs[a] = v; }};
  (kids || []).forEach((k, i, all) => { if (i === 0) n.firstChild = k; k.nextSibling = all[i + 1] || null; });
  return n;
}

function page(role) {
  const t1 = text('Ship to your patient. Patients pay you. PATIENT list.');
  const t2 = text('outpatient patiently');                       // not whole words
  const inp = el('INPUT', [], {placeholder: 'Patient name'});
  const scr = el('SCRIPT', [text('var patient = 1;')]);
  const body = el('BODY', [el('P', [t1]), el('P', [t2]), inp, scr]);
  const ctx = {window: {}, document: {body}};
  vm.runInNewContext(src, ctx);
  ctx.window.PW.setRole(role);
  return {t1, t2, inp, scr, PW: ctx.window.PW};
}

// A coach sees "client", case and plural kept.
let p = page('coach');
assert.strictEqual(p.t1.nodeValue, 'Ship to your client. Clients pay you. CLIENT list.');
assert.strictEqual(p.t2.nodeValue, 'outpatient patiently');
assert.strictEqual(p.inp.attrs.placeholder, 'Client name');
assert.strictEqual(p.scr.firstChild.nodeValue, 'var patient = 1;');   // code untouched
assert.strictEqual(p.PW.swap('the patient’s name'), 'the client’s name');

// A licensed practitioner, or an unknown role, keeps "patient".
for (const role of ['licensed', '', null, undefined]) {
  p = page(role);
  assert.strictEqual(p.t1.nodeValue, 'Ship to your patient. Patients pay you. PATIENT list.');
  assert.strictEqual(p.PW.swap('patients'), 'patients');
}
// Role is read case-blind.
assert.strictEqual(page('Coach').PW.swap('patient'), 'client');
console.log('ok test_practitioner_words');
