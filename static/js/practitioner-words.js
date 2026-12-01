/* Glen, 2026-12-01: "If the practitioner is licensed it can say patients. If they are
   a coach use clients." The pages are written with "patient"; for a coach this swaps
   the word in our own wording, keeping case and plural. PW.setRole(role) once the
   portal_role is known; PW.swap(text) for a message built in script.

   Never touched: script, style, noscript, the contents of a textarea, <option> text
   (it can be the submitted value), anything inside [data-pw-off] (put it on product
   names, client names and other data). Labels on a textarea are still swapped. A later
   setRole to a non-coach restores every original. */
(function () {
  var role = "";
  var SKIP_KIDS = {SCRIPT: 1, STYLE: 1, NOSCRIPT: 1, TEXTAREA: 1, OPTION: 1};
  var ATTRS = ["placeholder", "title", "aria-label"];
  // Weak, so text and elements the page removes are not kept alive.
  var textOrig = new WeakMap();  // text node -> original value
  var attrOrig = new WeakMap();  // element -> {attr: original}

  function swap(t) {
    if (role !== "coach" || !t) return t;
    return String(t).replace(/\b(P|p)atient(s?)\b/g, function (_, p, s) {
      return (p === "P" ? "C" : "c") + "lient" + s;
    }).replace(/\bPATIENT(S?)\b/g, "CLIENT$1");
  }

  function off(node) {
    // True when node sits inside an element whose text we must not change.
    for (var n = node.nodeType === 1 ? node : node.parentNode; n && n.nodeType === 1;
         n = n.parentNode) {
      if (n !== node && SKIP_KIDS[n.tagName]) return true;
      if (n.hasAttribute && n.hasAttribute("data-pw-off")) return true;
    }
    return false;
  }

  function doText(t) {
    if (off(t)) return;
    if (!textOrig.has(t)) textOrig.set(t, t.nodeValue);
    var want = role === "coach" ? swap(textOrig.get(t)) : textOrig.get(t);
    if (t.nodeValue !== want) t.nodeValue = want;
  }

  function doAttrs(el) {
    if (off(el)) return;         // checks the element and its ancestors
    ATTRS.forEach(function (a) {
      if (!el.hasAttribute || !el.hasAttribute(a)) return;
      var o = attrOrig.get(el) || {};
      if (!(a in o)) { o[a] = el.getAttribute(a); attrOrig.set(el, o); }
      var want = role === "coach" ? swap(o[a]) : o[a];
      if (el.getAttribute(a) !== want) el.setAttribute(a, want);
    });
  }

  function walk(node) {
    if (node.nodeType === 3) { doText(node); return; }
    if (node.nodeType !== 1 || off(node)) return;
    doAttrs(node);
    if (SKIP_KIDS[node.tagName]) return;
    for (var c = node.firstChild; c; c = c.nextSibling) walk(c);
  }

  var observer = null;
  function onMutations(muts) {
    muts.forEach(function (m) {
      if (m.type === "characterData") {
        var t = m.target;
        // Our own swap fires this too: leave the saved original alone then.
        if (textOrig.has(t) && t.nodeValue === swap(textOrig.get(t))) return;
        textOrig.delete(t);                  // the page wrote new text: that is the original
        doText(t);
      } else if (m.type === "attributes") {
        var o = attrOrig.get(m.target);
        var now = m.target.getAttribute(m.attributeName);
        if (o && now !== swap(o[m.attributeName])) delete o[m.attributeName];
        doAttrs(m.target);
      } else {
        m.addedNodes.forEach(walk);
      }
    });
  }

  window.PW = {
    swap: swap,
    setRole: function (r) {
      role = String(r || "").toLowerCase();
      if (!document.body) return;
      if (observer) observer.disconnect();
      walk(document.body);         // swaps for a coach, restores originals otherwise
      if (role === "coach" && window.MutationObserver) {
        observer = observer || new MutationObserver(onMutations);
        observer.observe(document.body, {childList: true, subtree: true, characterData: true,
                                         attributes: true, attributeFilter: ATTRS});
      }
    }
  };
})();
