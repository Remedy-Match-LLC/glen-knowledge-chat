/* Glen, 2026-12-01: "If the practitioner is licensed it can say patients. If they are
   a coach use clients." The pages are written with "patient"; for a coach this swaps
   the visible word, keeping its case and plural. Call PW.setRole(role) once the
   practitioner's portal_role is known; PW.word("patient") gives the word for a
   message built in script. */
(function () {
  var role = "";
  function swap(t) {
    if (role !== "coach" || !t) return t;
    return t.replace(/\b(P|p)atient(s?)\b/g, function (_, p, s) {
      return (p === "P" ? "C" : "c") + "lient" + s;
    }).replace(/\bPATIENT(S?)\b/g, "CLIENT$1");
  }
  var SKIP = {SCRIPT: 1, STYLE: 1, TEXTAREA: 1, NOSCRIPT: 1};
  function walk(node) {
    if (node.nodeType === 3) {
      var v = swap(node.nodeValue);
      if (v !== node.nodeValue) node.nodeValue = v;
      return;
    }
    if (node.nodeType !== 1 || SKIP[node.tagName]) return;
    ["placeholder", "title", "aria-label"].forEach(function (a) {
      if (node.hasAttribute && node.hasAttribute(a)) {
        var v = swap(node.getAttribute(a));
        if (v !== node.getAttribute(a)) node.setAttribute(a, v);
      }
    });
    for (var c = node.firstChild; c; c = c.nextSibling) walk(c);
  }
  var observer = null;
  window.PW = {
    swap: swap,
    word: function (w) { return swap(w); },
    setRole: function (r) {
      role = String(r || "").toLowerCase();
      if (role !== "coach" || !document.body) return;
      walk(document.body);
      if (!observer && window.MutationObserver) {
        observer = new MutationObserver(function (muts) {
          muts.forEach(function (m) {
            if (m.type === "characterData") { walk(m.target); return; }
            m.addedNodes.forEach(walk);
          });
        });
        observer.observe(document.body, {childList: true, subtree: true, characterData: true});
      }
    }
  };
})();
