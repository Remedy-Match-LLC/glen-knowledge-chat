#!/usr/bin/env python3
"""Card #1791: compare the stored children's paragraph with the live titration page.

Fetches https://clinicalpraxis.com/titration, takes the section under the heading
"Young Children and Nursing Infants" and compares it, sentence by sentence, with
data/titration_children_paragraph.json. It first runs the chat's own loader on the stored
file and checks its block and sha256. On drift it prints which sentences were added,
removed or changed, and exits 1. It only alerts. It never edits the data file and never
turns anything off: the chat keeps the approved text until a person updates it.

    python3 scripts/check_titration_paragraph.py            # live page
    python3 scripts/check_titration_paragraph.py --html F   # a saved copy of the page
"""
from __future__ import annotations

import argparse
import difflib
import json
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "titration_children_paragraph.json"
URL = "https://clinicalpraxis.com/titration"
_BLOCK = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "div", "section", "br"}
_HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}


class _Blocks(HTMLParser):
    """Each block element's text, with whether it was a heading."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self._buf, self._skip, self._head = [], [], 0, False

    def _flush(self):
        text = " ".join("".join(self._buf).split())
        if text:
            self.blocks.append((text, self._head))
        self._buf, self._head = [], False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self._skip += 1
        elif tag in _BLOCK:
            self._flush()
            self._head = tag in _HEADING

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK:
            self._flush()

    def handle_data(self, data):
        if not self._skip:
            self._buf.append(data)

    def close(self):
        super().close()
        self._flush()


def section(html: str, heading: str) -> list:
    """The lines under the heading, up to the next heading. None when the heading is gone.
    The page has no heading after this section, so it also stops at the closing blessing."""
    p = _Blocks()
    p.feed(html)
    p.close()
    at = next((i for i, (t, h) in enumerate(p.blocks) if h and t == heading), None)
    if at is None:
        return None
    out = []
    for text, is_head in p.blocks[at + 1:]:
        if is_head or text.startswith("Our prayers are with you"):
            break
        out.append(text)
    return out


def compare(stored: list, live: list) -> list:
    """Plain lines naming each sentence added, removed or changed. Empty when equal."""
    notes = []
    sm = difflib.SequenceMatcher(a=stored, b=live, autojunk=False)
    for op, a0, a1, b0, b1 in sm.get_opcodes():
        if op == "equal":
            continue
        if op == "replace" and a1 - a0 == b1 - b0:
            for old, new in zip(stored[a0:a1], live[b0:b1]):
                notes.append(f"CHANGED: {old!r}\n     now: {new!r}")
            continue
        for old in stored[a0:a1]:
            notes.append(f"REMOVED: {old!r}")
        for new in live[b0:b1]:
            notes.append(f"ADDED:   {new!r}")
    return notes


def fetch(url: str) -> str:
    req = urllib.request.Request(f"{url}?cb={int(time.time())}",
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; content-check)",
                                          "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def runtime_problems(data_path) -> list:
    """Card #1791, round 2: what the chat's own loader makes of the stored file. It must
    load, and its block and sha256 must be the heading and sentences, as stored."""
    import hashlib
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "titration_paragraph", ROOT / "dashboard" / "titration_paragraph.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rec = mod.load(data_path)
    if rec is None:
        return ["the chat's loader returns nothing: the file is missing, unreadable or fails its sha256"]
    out = []
    block = "\n".join([rec["heading"], *rec["sentences"]])
    if rec["block"] != block:
        out.append("the stored block is not the heading and sentences")
    if hashlib.sha256(block.encode("utf-8")).hexdigest() != rec["sha256"]:
        out.append("the stored sha256 does not match the block")
    if not mod.answer_block(data_path).startswith(block):
        out.append("the chat's answer block does not start with the stored block")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--html", help="read a saved copy of the page instead of fetching it")
    ap.add_argument("--data", default=str(DATA))
    args = ap.parse_args(argv)
    problems = runtime_problems(args.data)
    if problems:
        print("ALERT: the stored children's paragraph fails the chat's own loader.")
        for p in problems:
            print("  " + p)
        return 1
    rec = json.loads(Path(args.data).read_text(encoding="utf-8"))
    html = Path(args.html).read_text(encoding="utf-8") if args.html else fetch(URL)
    live = section(html, rec["heading"])
    if live is None:
        print(f"ALERT: the heading {rec['heading']!r} is no longer on {URL}.")
        return 1
    notes = compare(list(rec["sentences"]), live)
    if not notes:
        print(f"OK: the {len(live)} sentences match {URL}.")
        return 0
    print(f"ALERT: the children's paragraph on {URL} differs from the stored copy.")
    print("The chat still shows the stored, approved text. Nothing was changed or turned off.")
    for n in notes:
        print("  " + n)
    return 1


if __name__ == "__main__":
    sys.exit(main())
