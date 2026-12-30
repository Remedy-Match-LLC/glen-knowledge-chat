// tests/test_portal_scan_history_badges.js
// Run: node tests/test_portal_scan_history_badges.js (run by tests/test_portal_scan_history_badges.py)
//
// Card 1780: "Current" marks the newest reading and "Viewing" the one on screen, when
// the payload carries newest_scan_date. A payload WITHOUT that key (an older server,
// or the server flag off) must keep the pre-1780 marks: Current on current_scan_date
// (else the first date), no Viewing, no highlight. Runs the page's own builders,
// sliced from client-portal.html.
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'client-portal.html'), 'utf8');
function fn(name) {
  const at = src.indexOf('\nfunction ' + name + '(');
  assert.ok(at !== -1, 'function ' + name + '() not found');
  return src.slice(at, src.indexOf('\n}', at) + 2);
}
function constLine(marker, endMarker) {
  const i = src.indexOf(marker);
  assert.ok(i !== -1, marker + ' not found');
  return src.slice(i, src.indexOf(endMarker, i) + endMarker.length);
}
const code = [
  constLine('const esc = ', '\n'),
  constLine('const fmtDate = ', '\n};'),
  fn('histBadgesHtml'), fn('scanHistoryRowHtml'),
  fn('memberScanRowHtml'), fn('buildScanHistoryHtml'),
  'return buildScanHistoryHtml;'
].join('\n');
let search = '';
const build = new Function('location', code)({ get search() { return search; } });

// Marks per row, read from the rendered markup.
function marks(html) {
  const out = {};
  const re = /<button type="button" class="histrow([^"]*)"[^>]*data-scan="([^"]+)"([^>]*)>([\s\S]*?)<\/button>/g;
  let m;
  while ((m = re.exec(html))) {
    const attrs = m[0].slice(0, m[0].indexOf('>'));
    out[m[2]] = {
      current: m[4].indexOf('>Current<') !== -1,
      viewing: m[4].indexOf('>Viewing<') !== -1,
      highlighted: m[1].indexOf('is-viewing') !== -1,
      aria: attrs.indexOf('aria-current') !== -1,
    };
  }
  return out;
}
const only = (rows, d) => Object.keys(rows).filter(k => rows[k][d]);

// The pre-1780 markup, captured by running buildScanHistoryHtml from a3388b35 (origin/main
// before card 1780) on the same payloads. A legacy payload must render byte-identical.
const OLD = JSON.parse(fs.readFileSync(
  path.join(__dirname, 'fixtures', 'scan-history-a3388b35.json'), 'utf8'));

// 1. Legacy payload: Current follows current_scan_date, even when it is older and
//    another reading is on screen. No Viewing, no highlight, no aria-current.
const legacy = { scan_dates: ['2026-08-01', '2026-07-09', '2026-07-02'],
                 current_scan_date: '2026-07-02', scan_date: '2026-07-09' };
assert.strictEqual(build(legacy), OLD.legacy_pointer_older);
let rows = marks(build(legacy));
assert.deepStrictEqual(Object.keys(rows), legacy.scan_dates);
assert.deepStrictEqual(only(rows, 'current'), ['2026-07-02']);
assert.deepStrictEqual(only(rows, 'viewing'), []);
assert.deepStrictEqual(only(rows, 'highlighted'), []);
assert.deepStrictEqual(only(rows, 'aria'), []);
// The reading on screen changes nothing in a legacy payload.
assert.strictEqual(build(Object.assign({}, legacy, { scan_date: '2026-08-01' })), build(legacy));

// 2. Legacy payload with no pointer: Current on the first listed date, as before.
rows = marks(build({ scan_dates: ['2026-07-02', '2026-08-01'], scan_date: '2026-08-01' }));
assert.deepStrictEqual(only(rows, 'current'), ['2026-07-02']);
assert.deepStrictEqual(only(rows, 'viewing'), []);

// 3. Legacy household: each other member's Current is their own pointer, not their newest.
search = '';
const legacyHousehold = { scan_dates: ['2026-08-01'], current_scan_date: '2026-08-01',
  scan_date: '2026-08-01',
  household: [{ email: 'kid@example.invalid', label: 'Kid',
                scan_dates: ['2026-06-25', '2026-06-01'], current_scan_date: '2026-06-01' }] };
assert.strictEqual(build(legacyHousehold), OLD.legacy_household);
rows = marks(build(legacyHousehold));
assert.deepStrictEqual(only(rows, 'current').sort(), ['2026-06-01', '2026-08-01']);
assert.deepStrictEqual(only(rows, 'viewing'), []);

// 4. New payload: Current on newest_scan_date, Viewing and highlight on scan_date.
rows = marks(build({ scan_dates: ['2026-12-28', '2026-06-30'], current_scan_date: '2026-06-30',
                     newest_scan_date: '2026-12-28', scan_date: '2026-06-30' }));
assert.deepStrictEqual(only(rows, 'current'), ['2026-12-28']);
assert.deepStrictEqual(only(rows, 'viewing'), ['2026-06-30']);
assert.deepStrictEqual(only(rows, 'highlighted'), ['2026-06-30']);
assert.deepStrictEqual(only(rows, 'aria'), ['2026-06-30']);

// 5. New payload household: member K has a June report (pointer) and a newer December
//    reveal. Current goes on K's newest_scan_date, never on the June pointer.
const kRows = (k) => {
  const html = build({ scan_dates: ['2026-08-01'], newest_scan_date: '2026-08-01',
    scan_date: '2026-08-01', household: [k] });
  const out = {};
  const re = /data-viewmember-date="1"\s+data-member="[^"]+" data-scan="([^"]+)">([\s\S]*?)<\/button>/g;
  let m;
  while ((m = re.exec(html))) out[m[1]] = m[2].indexOf('>Current<') !== -1;
  return out;
};
assert.deepStrictEqual(kRows({ email: 'k@example.invalid', label: 'K',
  scan_dates: ['2026-12-28', '2026-06-30'], current_scan_date: '2026-06-30',
  newest_scan_date: '2026-12-28' }), { '2026-12-28': true, '2026-06-30': false });
// 6. Newest not in the member's list: no row is Current.
assert.deepStrictEqual(kRows({ email: 'k@example.invalid', label: 'K',
  scan_dates: ['2026-06-30'], current_scan_date: '2026-06-30',
  newest_scan_date: '2026-12-28' }), { '2026-06-30': false });

console.log('ok test_portal_scan_history_badges');
