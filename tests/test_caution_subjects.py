"""Card #1842 (Glen, approved 2026-12-30): what a product's caution is about, read from its
own words, previewed on the product page's Caution row and pointed to after a chat answer."""
import json
import pathlib
import re
import shutil
import subprocess

import pytest

from dashboard import caution_subjects as cs

ROOT = pathlib.Path(__file__).resolve().parent.parent
P = json.loads((ROOT / "data/products.json").read_text())["products"]


# ── the map: one test per term ────────────────────────────────────────────────
TERMS = [(label, term) for label, terms in cs.SUBJECTS for term in terms]


def test_the_map_is_the_approved_one():
    assert [(l, "|".join(t)) for l, t in cs.SUBJECTS] == [
        ("pregnancy or breastfeeding", "pregnan|breastfeed|nursing"),
        ("blood thinners", "warfarin|blood thinn|anticoag|antiplatelet|bleed"),
        ("surgery", "surgery"),
        ("medications", "medication|drug"),
        ("children", "child|infant"),
        ("blood sugar or diabetes", "diabet|blood sugar|insulin"),
        ("liver or kidney", "liver|kidney"),
        ("blood pressure", "blood pressure|hypotens|hypertens"),
        ("thyroid", "thyroid"),
        ("allergies", "allerg"),
        ("antidepressants", "antidepress|SSRI|MAOI"),
        ("cyanide", "cyanide"),
        ("seizures", "seizure|epilep"),
    ]


@pytest.mark.parametrize("label,term", TERMS, ids=[t for _, t in TERMS])
def test_each_term_finds_its_subject_in_any_case(label, term):
    for word in (term, term.upper(), term.lower(), term.capitalize()):
        assert cs.subjects(f"Do not use with {word}xyz products.") == [label], word


def test_a_caution_with_no_subject_gets_nothing():
    text = P["phytolacca-americana-oil-roll-on"]["warning"]
    assert text.strip() == "For external use only."
    assert cs.subjects(text) == [] and cs.preview(text) == "" and cs.pointer("Phytolacca", text) == ""


def test_the_phytolacca_roll_on_is_the_only_caution_with_no_subject():
    assert [s for s, p in P.items() if (p.get("warning") or "").strip()
            and not cs.subjects(p["warning"])] == ["phytolacca-americana-oil-roll-on"]


# ── order: first appearance, never a rank; every subject, no cap ─────────────
def test_order_is_first_appearance():
    text = "Stop before surgery. Not for children. Do not use if pregnant. Ask about surgery again."
    assert cs.subjects(text) == ["surgery", "children", "pregnancy or breastfeeding"]
    assert cs.subjects("Not if pregnant. Stop before surgery.") == ["pregnancy or breastfeeding", "surgery"]


@pytest.mark.parametrize("text,label", [("Do not use with blood\nthinners.", "blood thinners"),
                                        ("Watch your blood\n  sugar.", "blood sugar or diabetes"),
                                        ("Check blood \npressure.", "blood pressure")])
def test_a_wrapped_line_is_still_one_sentence(text, label):
    assert cs.subjects(text) == [label]


def test_a_blank_line_ends_a_sentence():
    assert cs.sentences("Not for children\n\nStop before surgery") == ["Not for children", "Stop before surgery"]


def test_within_one_sentence_the_earlier_word_comes_first():
    assert cs.subjects("Avoid with insulin or warfarin.") == ["blood sugar or diabetes", "blood thinners"]


def test_every_subject_is_listed_with_no_cap():
    text = ". ".join(t for _, terms in reversed(cs.SUBJECTS) for t in terms[:1]) + "."
    got = cs.subjects(text)
    assert got == [l for l, _ in reversed(cs.SUBJECTS)] and len(got) == 13
    assert "more" not in cs.pointer("X", text)


def test_nerve_pulse():
    w = P["nerve-pulse"]["warning"]
    assert cs.subjects(w) == ["antidepressants", "blood thinners", "pregnancy or breastfeeding", "seizures",
                              "blood sugar or diabetes", "surgery", "children"]
    assert cs.preview(w) == ("Antidepressants, blood thinners, pregnancy or breastfeeding, seizures, "
                             "blood sugar or diabetes, surgery, children")
    assert cs.pointer("Nerve Pulse", w) == (
        "Nerve Pulse has a caution about:\n• Antidepressants\n• Blood thinners\n"
        "• Pregnancy or breastfeeding\n• Seizures\n• Blood sugar or diabetes\n"
        "• Surgery\n• Children\nRead it in full on the product page before use.")


# ── the chat renderers keep one bullet per line ──────────────────────────────
POINTER = cs.pointer("Nerve Pulse", P["nerve-pulse"]["warning"])
BULLETS = [ln for ln in POINTER.split("\n") if ln.startswith("•")]


@pytest.mark.parametrize("page,rule", [
    ("static/begin-buy.html", r"\.cg-msg\.bot\{[^}]*\}"),                 # the concierge bubble
    ("static/begin.html", r"\.hero-msg\.assistant \{[^}]*\}"),             # /begin/match/chat hero
    ("static/practitioner-client.html", r"\.sc-msg\.bot\{[^}]*\}"),       # /api/client/<code>/chat
    ("static/invoice.html", r"#chatlog \.a \{[^}]*\}"),                  # /api/invoice/<token>/chat
])
def test_a_plain_text_bubble_keeps_its_line_breaks(page, rule):
    """These set the reply as textContent, where a line break shows only under pre-line."""
    css = re.search(rule, (ROOT / page).read_text())
    assert css and re.search(r"white-space:\s*pre-(?:line|wrap)", css.group(0)), page


def test_the_concierge_bubble_is_set_as_text():
    src = (ROOT / "static/begin-buy.html").read_text()
    assert "d.textContent = text;" in src and "bubble.textContent = assistant;" in src


@pytest.mark.parametrize("page,fn", [
    ("static/index.html", "renderMarkdown"),      # /chat
    ("static/embed.html", "md"),                  # /chat, embedded
    ("static/begin-match.html", "md"),            # /begin/match/chat
])
def test_a_markdown_renderer_puts_each_bullet_on_its_own_line(page, fn):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    src = (ROOT / page).read_text()
    m = re.search(r"function " + fn + r"\s*\(text\)\s*\{", src)
    assert m, page
    depth, i = 0, m.end() - 1
    while True:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
        if depth == 0:
            break
    js = src[m.start():i] + f"\nprocess.stdout.write({fn}({json.dumps('Answer.' + chr(10) * 2 + POINTER)}));"
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    html = out.stdout
    for a, b in zip(BULLETS, BULLETS[1:]):
        assert f"{a}<br>{b}" in html, html


@pytest.mark.parametrize("page,rule", [
    ("static/client-portal.html", r"\.chat-bubble\{[^}]*\}"),
    ("static/client-portal.html", r"\.mentor-bubble\{[^}]*\}"),
    ("static/member-scan-analysis.html", r"\.msg\{[^}]*\}"),
])
def test_the_portal_and_scan_chat_bubbles_already_keep_line_breaks(page, rule):
    css = re.search(rule, (ROOT / page).read_text())
    assert css and "white-space:pre-wrap" in css.group(0), page
