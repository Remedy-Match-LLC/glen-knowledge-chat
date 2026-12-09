// tests/test_portal_chat_links.js
// Run: node tests/test_portal_chat_links.js
//
// Agnes Verches, 2026-11-12: the portal chat told her "truly.vip/help" for her
// invoices. It was not clickable, because chat bubbles were drawn with textContent.
// This runs the REAL setChatText from static/client-portal.html against a tiny DOM.
const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const page = fs.readFileSync(path.join(__dirname, '..', 'static', 'client-portal.html'), 'utf8');
const start = page.indexOf('var CHAT_LINK_RE');
const end = page.indexOf('window.setChatText = setChatText;');
assert.ok(start !== -1 && end > start, 'setChatText region not found');

function Node(tag, text) { return { tag: tag, text: text || '', attrs: {}, children: [] }; }
const document = {
  createTextNode(t) { return Node('#text', t); },
  createElement(tag) {
    const n = Node(tag);
    Object.defineProperty(n, 'textContent', { set(v) { this.text = v; }, get() { return this.text; } });
    Object.defineProperty(n, 'href', { set(v) { this.attrs.href = v; }, get() { return this.attrs.href; } });
    return n;
  }
};
const ctx = { document: document };
vm.createContext(ctx);
vm.runInContext(page.slice(start, end) + '\nthis.setChatText = setChatText;', ctx);

function el() {
  const e = Node('div');
  e.appendChild = function (c) { this.children.push(c); };
  e.removeChild = function (c) { this.children.splice(this.children.indexOf(c), 1); };
  Object.defineProperty(e, 'firstChild', { get() { return this.children[0] || null; } });
  return e;
}
function render(text) { const e = el(); ctx.setChatText(e, text); return e; }
function links(e) { return e.children.filter(c => c.tag === 'a').map(c => [c.attrs.href, c.text]); }
function plain(e) { return e.children.map(c => c.text).join(''); }

// 1. A full link is clickable, and a trailing full stop stays outside it.
let e = render('Open https://myhealingoasis.com/portal/me#orders.');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/portal/me#orders',
                                   'https://myhealingoasis.com/portal/me#orders']]);
assert.strictEqual(plain(e), 'Open https://myhealingoasis.com/portal/me#orders.');

// 2. The exact failure: a bare address on our own domain gets https://.
e = render('Start at truly.vip/E4L.');
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'truly.vip/E4L']]);
assert.strictEqual(plain(e), 'Start at truly.vip/E4L.');
e = render('See myhealingoasis.com/portal/me#orders, then pay.');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/portal/me#orders',
                                   'myhealingoasis.com/portal/me#orders']]);

// 3. Someone else's bare domain stays plain text.
e = render('Try example.com/help today');
assert.deepStrictEqual(links(e), []);
assert.strictEqual(plain(e), 'Try example.com/help today');

// 4. An email address on our domain is not turned into a link.
e = render('Write to support@myhealingoasis.com for help.');
assert.deepStrictEqual(links(e), []);
assert.strictEqual(plain(e), 'Write to support@myhealingoasis.com for help.');

// 5. Markup in the reply stays text: nothing is parsed as HTML, and only http(s) links.
e = render('<img src=x onerror=alert(1)> javascript:alert(1)');
assert.deepStrictEqual(links(e), []);
assert.strictEqual(plain(e), '<img src=x onerror=alert(1)> javascript:alert(1)');

// 6. Re-rendering (each streamed token) replaces the old content.
e = el(); ctx.setChatText(e, 'one truly.vip/E4L'); ctx.setChatText(e, 'two');
assert.strictEqual(plain(e), 'two');

// 7. Two links in one reply, text between them kept.
e = render('Scan: https://Truly.VIP/E4L or orders: myhealingoasis.com/portal/me#orders');
assert.strictEqual(links(e).length, 2);
assert.strictEqual(plain(e), 'Scan: https://Truly.VIP/E4L or orders: myhealingoasis.com/portal/me#orders');

// 8. Another host that starts with our domain is not ours, and is not linked.
e = render('Go to truly.vip.example.com/help now');
assert.deepStrictEqual(links(e), []);
assert.strictEqual(plain(e), 'Go to truly.vip.example.com/help now');
e = render('Or truly.vipers.com today');
assert.deepStrictEqual(links(e), []);

// 9. A bare address keeps its fragment or query.
e = render('Open myhealingoasis.com#orders now');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com#orders', 'myhealingoasis.com#orders']]);

// 10. A bracket the link opened stays in it; prose brackets stay out.
e = render('See https://example.com/info_(billing) please');
assert.deepStrictEqual(links(e), [['https://example.com/info_(billing)', 'https://example.com/info_(billing)']]);
e = render('(see https://truly.vip/E4L).');
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'https://truly.vip/E4L']]);
assert.strictEqual(plain(e), '(see https://truly.vip/E4L).');

// 12. Formatting around a link is not part of it (the model often bolds a link).
e = render('**https://myhealingoasis.com/portal/me#orders**');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/portal/me#orders',
                                   'https://myhealingoasis.com/portal/me#orders']]);
// Since 2026-12-08 the stars around it are dropped too (section 14).
assert.strictEqual(plain(e), 'https://myhealingoasis.com/portal/me#orders');
e = render('Use `truly.vip/E4L` or \u201chttps://truly.vip/Intro\u201d\u3002');
assert.deepStrictEqual(links(e).map(l => l[0]), ['https://truly.vip/E4L', 'https://truly.vip/Intro']);

// 12b. A markdown link shows its label, linked to its address.
e = render('Open [your invoices](https://myhealingoasis.com/portal/me#orders) now');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/portal/me#orders', 'your invoices']]);
assert.strictEqual(plain(e), 'Open your invoices now');
e = render('[https://truly.vip/E4L](https://truly.vip/E4L).');
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'https://truly.vip/E4L']]);
assert.strictEqual(plain(e), 'https://truly.vip/E4L.');
e = render('[Foo](https://en.wikipedia.org/wiki/Foo_(bar))');
assert.deepStrictEqual(links(e), [['https://en.wikipedia.org/wiki/Foo_(bar)', 'Foo']]);
e = render('[x](javascript:alert(1))');
assert.deepStrictEqual(links(e), []);
// 12c. Italic marks, an ellipsis and a CJK comma are not part of a link.
e = render('_https://truly.vip/E4L_ and https://truly.vip/Intro\u2026');
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'https://truly.vip/E4L'],
                                  ['https://truly.vip/Intro', 'https://truly.vip/Intro']]);
e = render('_https://example.org/info_');
assert.deepStrictEqual(links(e), [['https://example.org/info', 'https://example.org/info']]);
// An underscore that belongs to the address is kept.
e = render('Use https://truly.vip/Ab_ today');
assert.deepStrictEqual(links(e), [['https://truly.vip/Ab_', 'https://truly.vip/Ab_']]);
// 12d. A label that looks like our address cannot hide another destination.
e = render('[https://myhealingoasis.com/portal/me#orders](https://example.net/pay)');
assert.deepStrictEqual(links(e), [['https://example.net/pay', 'https://example.net/pay']]);
e = render('[myhealingoasis.com/portal/me#orders](https://myhealingoasis.com/portal/me#orders)');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/portal/me#orders', 'myhealingoasis.com/portal/me#orders']]);

// 12e. Path case matters; host case does not. Email addresses are never linked.
e = render('[https://truly.vip/AbC](https://truly.vip/abc)');
assert.deepStrictEqual(links(e), [['https://truly.vip/abc', 'https://truly.vip/abc']]);
e = render('[https://Truly.VIP/E4L](https://truly.vip/E4L)');
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'https://Truly.VIP/E4L']]);
e = render('Mail truly.vip@example.org or billing+truly.vip@example.org');
assert.deepStrictEqual(links(e), []);
assert.strictEqual(plain(e), 'Mail truly.vip@example.org or billing+truly.vip@example.org');

// 13. The floating mentor panel draws its finished reply with the same renderer.
const mentor = fs.readFileSync(path.join(__dirname, '..', 'static', 'portal-mentor.js'), 'utf8');
assert.ok(/window\.setChatText\(answerBubble,answer\)/.test(mentor), 'mentor panel reply not linked');
assert.ok(/role!=="user"&&typeof window\.setChatText==="function"\)\{try\{window\.setChatText\(b,text\)/.test(mentor),
          'mentor panel history not linked');

// 11. Streaming draws plain text; links are drawn once the reply is done, before the
// voice controls attach. Restored history is linked; a user bubble is not.
assert.ok(/The stars come off while it streams[^\n]*\n\s*assistantBubble\.textContent = assistantText\.replace\(\/\\\*\\\*\/g, ""\);/.test(page),
          'stream should draw plain text without the stars');
const done = page.indexOf('else if(evt.done)');
assert.ok(done !== -1, 'done branch not found');
const doneSrc = page.slice(done, page.indexOf('appendChatDoorLink(routedDoor', done));
const linkAt = doneSrc.indexOf('setChatText(assistantBubble, assistantText)');
assert.ok(linkAt !== -1, 'done branch does not draw links');
assert.ok(linkAt < doneSrc.indexOf('PortalVoice.onReply'), 'links must be drawn before voice controls attach');
assert.ok(/if\(cls === "user"\) body\.textContent = entry\.content \|\| "";\s*else setChatText\(body/.test(page),
          'history bubbles not linked');

// 14. Teaching, 2026-11-20: remedy names showed as **Name**. A pair is bold, no star shows.
function strongs(e) { return e.children.filter(c => c.tag === 'strong').map(c => c.text); }
e = render('Take **Brain Cleanse** and **Focus**, 15 drops twice a day.');
assert.deepStrictEqual(strongs(e), ['Brain Cleanse', 'Focus']);
assert.strictEqual(plain(e), 'Take Brain Cleanse and Focus, 15 drops twice a day.');
// A link inside a bold run: the link still works and no star is left anywhere.
e = render('Order **Terrain Restore at https://myhealingoasis.com/store** today.');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/store', 'https://myhealingoasis.com/store']]);
assert.ok(!plain(e).includes('*'), 'a star was left: ' + plain(e));
// A markdown link with a bold label shows the label without stars.
e = render('See [**Brain Cleanse**](https://myhealingoasis.com/brain) now.');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/brain', 'Brain Cleanse']]);
// One star (a footnote or a multiplier) is left alone, and nothing is bold.
e = render('2 * 3 drops, see note*');
assert.deepStrictEqual(strongs(e), []);
assert.strictEqual(plain(e), '2 * 3 drops, see note*');
// Bold text is text: markup inside it is never parsed.
e = render('**<img src=x onerror=alert(1)>**');
assert.deepStrictEqual(strongs(e), ['<img src=x onerror=alert(1)>']);
assert.ok(!e.children.some(c => c.tag === 'img'));
// A pair across lines is not bold; the stray stars are dropped.
e = render('**Brain\nCleanse**');
assert.deepStrictEqual(strongs(e), []);
assert.strictEqual(plain(e), 'Brain\nCleanse');
// Round 1: a one-character run, and a link inside a bold run, keep the bold on the right words.
e = render('Use **2** drops of **Brain Cleanse**.');
assert.deepStrictEqual(strongs(e), ['2', 'Brain Cleanse']);
assert.strictEqual(plain(e), 'Use 2 drops of Brain Cleanse.');
e = render('**Use truly.vip/E4L** then **Focus**');
assert.deepStrictEqual(strongs(e), ['Use ', 'Focus']);
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'truly.vip/E4L']]);
assert.strictEqual(plain(e), 'Use truly.vip/E4L then Focus');
// Round 2: an address-looking label is checked after its stars come off.
for (const [t, href] of [['[**https://myhealingoasis.com/portal/me#orders**](https://truly.vip/E4L)', 'https://truly.vip/E4L'],
                         ['[**myhealingoasis.com/x**](https://evil.example/x)', 'https://evil.example/x'],
                         ['[**www.truly.vip**](https://evil.example)', 'https://evil.example']]) {
  e = render(t);
  assert.deepStrictEqual(links(e), [[href, href]], t);
}
e = render('[**myhealingoasis.com/x**](https://myhealingoasis.com/x)');
assert.deepStrictEqual(links(e), [['https://myhealingoasis.com/x', 'myhealingoasis.com/x']]);
// The mentor card streams without stars too, and its fallbacks drop them.
assert.ok(mentor.includes('answerBubble.textContent=answer.replace(/\\*\\*/g,"");'), 'mentor stream shows stars');
assert.ok(mentor.includes('catch(linkErr){answerBubble.textContent=answer.replace('), 'mentor fallback shows stars');
assert.ok(page.includes('catch(linkErr){ assistantBubble.textContent = assistantText.replace('), 'portal fallback shows stars');
assert.ok(mentor.includes('catch(linkErr){b.textContent=text.replace('), 'mentor history fallback shows stars');
// Round 3: bold before a markdown link is drawn bold, with no stars left.
e = render('**Brain** see [x](https://truly.vip/E4L)');
assert.deepStrictEqual(strongs(e), ['Brain']);
assert.ok(!plain(e).includes('*'), plain(e));
assert.deepStrictEqual(links(e), [['https://truly.vip/E4L', 'x']]);
console.log('OK');
