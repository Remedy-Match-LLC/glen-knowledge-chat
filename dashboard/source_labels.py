"""What a visitor may read as the name of a source.

A knowledge note with no title was labelled with its raw origin, and the chat printed it:
"Sources: email-clinical-qa, apple-notes (speaking archive)", "Bridge card drafts 47 & 32"
(knowledge tab, 2026-12-15). The label now is the note's own title, or plain words for the
part of the knowledge base it came from. The raw origin is never shown.

A title is never shown for the parts that hold client records: it can be a client's name.
Pure. The label goes to the model and to the source pills beside the answer."""
import re

_PLAIN = {
    "clinical-qa": "Dr. Glen's clinical position",
    "consultations": "Dr. Glen's clinical experience",
    "case-studies": "Dr. Glen's clinical experience",
    "healing-oasis-records": "Dr. Glen's clinical experience",
    "zyto-sessions": "Dr. Glen's clinical experience",
    "e4l-scans": "Dr. Glen's clinical experience",
    "ingredients": "Ingredient reference",
    "e4l-protocols": "Infoceutical reference",
    "specific-formulations": "Product page",
    "websites": "Dr. Glen's website",
    "business": "Dr. Glen's website",
    "youtube-transcripts": "Dr. Glen's video",
    "rumble-transcripts": "Dr. Glen's video",
    "clips": "Dr. Glen's video",
    "training": "Dr. Glen's teaching",
    "training-transcripts": "Dr. Glen's teaching",
    "glen-authored-works": "Dr. Glen's writing",
    "mentors": "Mentor reference",
    "citations": "Published reference",
    "clinical-references": "Published reference",
}
_DEFAULT = "Dr. Glen's notes"
# Never a title from these: it is a client's name, or a working note's file name.
_NO_TITLE = {"clinical-qa", "consultations", "case-studies", "healing-oasis-records",
             "zyto-sessions", "e4l-scans"}
# A title or field that is really an origin: a path, a file, a slug or a tool.
_INTERNAL = re.compile(
    r"[/\\]|\.(?:md|txt|json|pdf|docx?|html?|csv)\b|@|\b(?:obsidian|apple.?notes|textedit|otter|"
    r"zoom|transcript|bridge card|draft|claude|namespace|drive)\b|^[a-z0-9]+(?:[-_][a-z0-9]+){2,}$", re.I)


def _clean(value):
    text = str(value or "").strip()
    return "" if text.lower() in ("", "none", "unknown") or _INTERNAL.search(text) else text


def public_label(meta):
    meta = meta or {}
    ns = str(meta.get("_source_ns") or meta.get("namespace") or "")
    title = "" if ns in _NO_TITLE else _clean(meta.get("name")) or _clean(meta.get("book"))
    return title or _PLAIN.get(ns, _DEFAULT)


def public_field(meta):
    meta = meta or {}
    return _clean(meta.get("field") or meta.get("source_type"))
