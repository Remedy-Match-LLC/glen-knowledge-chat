// tests/test_console_orders_approve_button.js
// Run: node tests/test_console_orders_approve_button.js
//
// Rae, 2026-12-31: she clicked Approve on an invoice and nothing on screen changed, though
// the approval saved. The button now shows "Approving..." while the request runs, then
// "Approved" with who and when, or the server's error with the button back to "Approve".
// Runs the page's own functions against a fake button and a fake fetch.
const assert = require("assert");
const fs = require("fs");
const path = require("path");
const page = fs.readFileSync(path.join(__dirname, "..", "static", "console-orders.html"), "utf8");

function fn(name) {
  const i = page.indexOf(name);
  assert.notStrictEqual(i, -1, name + " not found");
  let depth = 0, j = page.indexOf("{", i);
  for (;; j++) { if (page[j] === "{") depth++; else if (page[j] === "}" && --depth === 0) break; }
  return page.slice(i, j + 1);
}
const src = ["function esc(", "function isButtonApproval(", "function approverName(",
  "function approvedWhen(", "function approvedHtml(", "function approveBtn(",
  "function liveApprSlot(", "async function approveInvoice("].map(fn).join("\n");

// The page's own message for an unknown outcome.
const unsure = (page.match(/var APPROVE_UNSURE = '[^']*';/) || [])[0];
assert.ok(unsure && unsure.includes("may or may not have saved"), "APPROVE_UNSURE not found");

function build(fetchImpl, document) {
  const env = { loads: 0, alerts: [] };
  const make = new Function("fetch", "load", "alert", "hdr", "document",
    src + "\nvar APPROVING = {};\nvar APPROVE_ERR = {};\n" + unsure
    + "\nreturn {approveBtn, approveInvoice, approvedWhen, isButtonApproval};");
  Object.assign(env, make(fetchImpl, () => { env.loads++; }, (m) => env.alerts.push(m),
    () => ({}), document));
  return env;
}

function fakeSlot(connected = true, fp = "abc123", state = "waiting") {
  const err = { textContent: "" };
  const btn = { disabled: false, textContent: "Approve", isConnected: connected };
  const attrs = { "data-fp": fp, "data-state": state };
  const slot = { innerHTML: "", isConnected: connected, attrs,
    getAttribute: (k) => (k in attrs ? attrs[k] : null), setAttribute: (k, v) => { attrs[k] = v; },
    querySelector: (s) => (s === ".appr-err" ? err : s === "button" ? btn : null) };
  btn.parentNode = slot;
  return { slot, btn, err };
}

const AT = "2027-01-01T02:04:00+00:00";   // 31 Dec 4:04 pm in Hawaii
const approved = { ok: true, needs_rae_approval: true, rae_approved: true, rae_approved_at: AT,
  rae_approved_by: "rae", rae_approved_via: "console-button", rae_fingerprint: "abc123" };

(async () => {
  const { approveBtn, approvedWhen, isButtonApproval } = build(null);
  assert.strictEqual(approvedWhen(AT), "31 Dec 4:04 pm HST");
  // Between 00:00 and 10:00 UTC the HST date is the day before the UTC date. Order 406
  // was approved at 2026-12-31T02:04:25 UTC, which is 30 Dec in Hawaii.
  assert.strictEqual(approvedWhen("2026-12-31T02:04:25+00:00"), "30 Dec 4:04 pm HST");
  assert.strictEqual(approvedWhen("2026-12-31T09:59:00Z"), "30 Dec 11:59 pm HST");
  assert.strictEqual(approvedWhen("2026-12-31T10:00:00Z"), "31 Dec 12:00 am HST");

  // Page load: waiting shows the button; approved by the button shows the approval.
  const waiting = approveBtn({ id: 7, needs_rae_approval: true, rae_approved: false,
    rae_fingerprint: "abc123" });
  assert.ok(/>Approve<\/button>/.test(waiting) && waiting.includes("Waiting for Rae"), waiting);
  assert.ok(waiting.includes("approveInvoice(7,'abc123',this)"), waiting);
  assert.ok(waiting.includes('data-fp="abc123" data-state="waiting"'), waiting);
  const done = approveBtn({ id: 7, ...approved });
  assert.ok(done.includes("<button disabled>Approved</button>"), done);
  assert.ok(done.includes("Approved by Rae, 31 Dec 4:04 pm HST"), done);
  assert.ok(!/>Approve<\/button>/.test(done), done);
  // A before-rule stamp names nobody and is not shown as a button approval.
  assert.strictEqual(isButtonApproval({ ...approved, rae_approved_via: "before-rule",
    rae_approved_by: null }), false);

  // Success: disabled while in flight, then "Approved by Rae, <when>".
  let release;
  let calls = 0;
  const ok = build(() => { calls++; return new Promise((r) => { release = r; }); });
  const a = fakeSlot();
  const p = ok.approveInvoice(7, "abc123", a.btn);
  assert.strictEqual(a.btn.disabled, true, "not disabled in flight");
  assert.ok(a.btn.textContent.startsWith("Approving"), a.btn.textContent);
  const p2 = ok.approveInvoice(7, "abc123", a.btn); // a second click while in flight
  assert.strictEqual(calls, 1, "a second click in flight sent a second request");
  release({ json: async () => approved });
  await p; await p2;
  assert.ok(a.slot.innerHTML.includes("<button disabled>Approved</button>"), a.slot.innerHTML);
  assert.ok(a.slot.innerHTML.includes("Approved by Rae, 31 Dec 4:04 pm HST"), a.slot.innerHTML);
  assert.strictEqual(ok.loads, 1);

  // Failure: the server's error shows and the button reads "Approve" again.
  const bad = build(async () => ({ json: async () => ({ ok: false,
    error: "This invoice changed after you opened it. Reload and check it again." }) }));
  const b = fakeSlot();
  await bad.approveInvoice(8, "def", b.btn);
  assert.strictEqual(b.btn.disabled, false);
  assert.strictEqual(b.btn.textContent, "Approve");
  assert.strictEqual(b.err.textContent,
    "This invoice changed after you opened it. Reload and check it again.");
  assert.strictEqual(b.slot.innerHTML, "", "a failure drew the approved state");
  // A board reload that lands after the error redraws it, not an empty span.
  const again = bad.approveBtn({ id: 8, needs_rae_approval: true, rae_approved: false,
    rae_fingerprint: "def" });
  assert.ok(again.includes("This invoice changed after you opened it."), again);

  // A network failure is an error too, never a silent nothing.
  const down = build(async () => { throw new Error("offline"); });
  const c = fakeSlot();
  await down.approveInvoice(9, "f", c.btn);
  assert.strictEqual(c.btn.textContent, "Approve");
  // The POST may have committed before the connection dropped: never claim it did not.
  assert.ok(c.err.textContent.includes("may or may not have saved"), c.err.textContent);

  // The body cannot be read after a 200: the approval may have committed.
  const cut = build(async () => ({ json: async () => { throw new Error("reset"); } }));
  const d = fakeSlot();
  await cut.approveInvoice(10, "f", d.btn);
  assert.ok(d.err.textContent.includes("may or may not have saved"), d.err.textContent);

  // A board reload replaced the card while the request ran: the failure reaches the
  // card on screen now, not the detached one.
  const old = fakeSlot(false), now = fakeSlot();
  const moved = build(async () => ({ json: async () => ({ ok: false, error: "boom" }) }),
    { getElementById: (x) => (x === "appr-11" ? now.slot : null) });
  await moved.approveInvoice(11, "f", old.btn);
  assert.strictEqual(now.err.textContent, "boom");
  assert.strictEqual(now.btn.textContent, "Approve");
  // No card on screen at all: the error still reaches Rae, as an alert.
  const gone = fakeSlot(false);
  const lost = build(async () => ({ json: async () => ({ ok: false, error: "boom" }) }),
    { getElementById: () => null });
  await lost.approveInvoice(12, "f", gone.btn);
  assert.deepStrictEqual(lost.alerts, ["boom"]);
  // Success after a reload redrew the card (say an ask-again put it back to waiting, same
  // content): the old answer is not drawn over it. The reload settles the board.
  const old2 = fakeSlot(false), now2 = fakeSlot();
  now2.btn.disabled = true; now2.btn.textContent = "Approving\u2026";
  const ok2 = build(async () => ({ json: async () => approved }),
    { getElementById: (x) => (x === "appr-13" ? now2.slot : null) });
  await ok2.approveInvoice(13, "abc123", old2.btn);
  assert.strictEqual(now2.slot.innerHTML, "", "a late success drawn over a newer card");
  assert.strictEqual(now2.btn.disabled, false);
  assert.strictEqual(ok2.loads, 1);
  // The clicked card still on screen: found by id, it shows the approval.
  const same = fakeSlot();
  const ok4 = build(async () => ({ json: async () => approved }),
    { getElementById: (x) => (x === "appr-18" ? same.slot : null) });
  await ok4.approveInvoice(18, "abc123", same.btn);
  assert.ok(same.slot.innerHTML.includes("Approved by Rae, 31 Dec 4:04 pm HST"), same.slot.innerHTML);

  // The card was edited and redrawn while the request ran: an approval of the old
  // content is not drawn on the new content.
  const old3 = fakeSlot(false), edited = fakeSlot(true, "ffff00");
  edited.btn.disabled = true; edited.btn.textContent = "Approving\u2026";   // drawn mid-request
  const ok3 = build(async () => ({ json: async () => approved }),
    { getElementById: (x) => (x === "appr-14" ? edited.slot : null) });
  await ok3.approveInvoice(14, "abc123", old3.btn);
  assert.strictEqual(edited.slot.innerHTML, "", "an approval drawn on content it was not for");
  assert.strictEqual(edited.btn.disabled, false, "the edited card's button left disabled");
  assert.strictEqual(edited.btn.textContent, "Approve");
  assert.strictEqual(ok3.loads, 1, "no reload to show the truth");

  // The approval saved, a reload drew it, then the lost response arrives as an error:
  // the approved card is left as it is, with no alert.
  const old4 = fakeSlot(false), shown = fakeSlot(true, "abc123", "approved");
  shown.btn.disabled = true; shown.btn.textContent = "Approved";
  const late = build(async () => { throw new Error("reset"); },
    { getElementById: (x) => (x === "appr-15" ? shown.slot : null) });
  await late.approveInvoice(15, "abc123", old4.btn);
  assert.strictEqual(shown.btn.textContent, "Approved");
  assert.strictEqual(shown.btn.disabled, true);
  assert.deepStrictEqual(late.alerts, []);

  // A late success does not replace an approval the card already shows (say Glen's).
  const old5 = fakeSlot(false), glens = fakeSlot(true, "abc123", "approved");
  glens.slot.innerHTML = "Approved by Glen";
  const late2 = build(async () => ({ json: async () => approved }),
    { getElementById: (x) => (x === "appr-16" ? glens.slot : null) });
  await late2.approveInvoice(16, "abc123", old5.btn);
  assert.strictEqual(glens.slot.innerHTML, "Approved by Glen");

  // A reload while a request runs draws the button as in flight, not a dead "Approve".
  let hold;
  const slow = build(() => new Promise((r) => { hold = r; }));
  const e = fakeSlot();
  const pe = slow.approveInvoice(17, "abc123", e.btn);
  const redrawn = slow.approveBtn({ id: 17, needs_rae_approval: true, rae_approved: false,
    rae_fingerprint: "abc123" });
  assert.ok(redrawn.includes(
    "<button onclick=\"approveInvoice(17,'abc123',this)\" disabled>Approving"), redrawn);
  hold({ json: async () => approved });
  await pe;
  assert.ok(/>Approve<\/button>/.test(slow.approveBtn({ id: 17, needs_rae_approval: true,
    rae_approved: false, rae_fingerprint: "abc123" })), "still in flight after the answer");

  console.log("test_console_orders_approve_button: ok");
})().catch((e) => { console.error(e); process.exit(1); });
