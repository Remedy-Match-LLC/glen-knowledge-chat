"""Square-bracketed text is a database note and never reaches a reader.

Glen, 2026-12-28: "anything in brackets is strictly removed from a document." FileMaker
ingredient names carry such notes ("Amygdalin, [Laetrile: drug name], B17") and wiki
footnote markers ("Roman coriander,[3][6] black onion seed[8]"). The export is
re-imported, so the source text comes back; these helpers clean it where it is read.

Ingredient names only. Markdown (learn_markdown, descriptions with links) uses brackets
as link syntax, so `strip_bracket_notes` must never run on it. Descriptions use
`strip_footnote_markers`, which leaves a bracket followed by "(" alone.
"""
import re

_BRACKETED = re.compile(r"\[[^\[\]]*\]")
# A run of bare numeric markers, "[1]" or "[1][4]". _is_footnote decides each one.
_FOOTNOTES = re.compile(r"[ \t]*(?:\[\d+(?:\s*,\s*\d+)*\])+")


def _tidy(text):
    t = re.sub(r"\s+", " ", text)
    t = re.sub(r"\s+([,.])", r"\1", t)          # no space before a comma or full stop
    t = re.sub(r",(?:\s*,)+", ",", t)          # no doubled commas
    return t.strip().strip(",").strip()


def strip_bracket_notes(name):
    """An ingredient name with every [ ... ] segment removed and its punctuation tidied.

    "Amygdalin, [Laetrile: drug name], B17" -> "Amygdalin, B17"."""
    if not isinstance(name, str) or "[" not in name:
        return name
    # Innermost first, until nothing changes: "Herb [internal [source] note]" -> "Herb".
    # An unmatched bracket is left, so a second pass changes nothing.
    raw, prev = name, None
    while prev != name:
        prev, name = name, _BRACKETED.sub(" ", name)
    out = _tidy(name)
    if out:
        return out
    # Nothing outside the brackets: a name is never emptied, so keep the inner text
    # without its brackets ("[HYGROSCOPIC]" -> "HYGROSCOPIC"). Punctuation alone stays.
    return _tidy(raw.replace("[", " ").replace("]", " ")) or raw


def strip_footnote_markers(text):
    """Prose with bare numeric footnote markers removed: "herb [1][4]. T" -> "herb. T".

    A bracket followed by "(" is a markdown link and is kept."""
    if not isinstance(text, str) or "[" not in text:
        return text
    return _FOOTNOTES.sub(lambda m: "" if _is_footnote(text, m) else m.group(0), text)


def _is_footnote(text, m):
    """A bare marker follows a word or punctuation on its own line, so a line-start
    reference definition ("[1]: url") is never one. It is not a reference link
    ("[details][1]"), a link ("[1](url)"), or inside a balanced (...) on its line, which
    covers a link destination ("(url[1])")."""
    start, end = m.start(), m.end()
    line_start = text.rfind("\n", 0, start) + 1
    before = text[line_start:start].rstrip(" \t")
    if not before or before.endswith("]"):
        return False
    if text[end:end + 1] == "(":
        return False
    # Inside parentheses only when a "(" on this line before it is closed after it on
    # this line. An unclosed "(" earlier in the prose does not hide later markers.
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    open_before = 0
    for ch in text[line_start:start]:
        if ch == "(":
            open_before += 1
        elif ch == ")" and open_before:
            open_before -= 1
    if not open_before:
        return True
    depth = open_before
    for ch in text[end:line_end]:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < open_before:
                return False
    return True
