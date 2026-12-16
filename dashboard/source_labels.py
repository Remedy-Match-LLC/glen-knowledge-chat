"""What a visitor may read as the name of a source.

A knowledge note with no title was labelled with its raw origin, and the chat printed it:
"Sources: email-clinical-qa, apple-notes (speaking archive)" (found 2026-12-16). The label
now is the note's own title, or plain words for the part of the knowledge base it came
from. The raw origin is never shown.

A title is shown only from the parts listed in _TITLED. Any other part, and any part added
later, gets plain words, because a title there can be a client's name.
Pure. The label goes to the model and to the source pills beside the answer."""
import re

# Each label must be true of everything in that part. Some parts are mixed, so they get a
# general one: business holds working notes beside site pages, and clinical-references
# holds research summaries beside published books.
_PLAIN = {
    "clinical-qa": "Dr. Glen's clinical position",
    "consultations": "Dr. Glen's clinical notes",
    "case-studies": "Case studies",
    "ingredients": "Ingredient reference",
    "e4l-protocols": "Infoceutical reference",
    "specific-formulations": "Product information",
    "websites": "Dr. Glen's website",
    "youtube-transcripts": "Dr. Glen's video",
    "rumble-transcripts": "Dr. Glen's video",
    "clips": "Dr. Glen's video",
    "training": "Training material",
    "training-transcripts": "Training material",
    "glen-authored-works": "Dr. Glen's writing",
    "mentors": "Mentor reference",
    "citations": "Research reference",
    "clinical-references": "Research reference",
}
_DEFAULT = "Dr. Glen's notes"
_TITLED = {"ingredients", "e4l-protocols", "specific-formulations", "training", "citations",
           "glen-authored-works", "mentors", "clinical-references"}
# The one machine value the code reads back (app.PROTOCOL_SOURCE_TYPE).
_PROTOCOL = "clinical-protocol"
# A title that is really an origin: a file, a folder path or a note tool. A slash or a
# hyphen alone is ordinary: "Jaw/TMJ", "Louis-Claude Vincent".
_ORIGIN = re.compile(r"\\|@|^[~/]|^\d\d [^/]+/|^[a-z0-9_.-]+/|\.[A-Za-z]{2,5}$|"
                     r"\b(?i:obsidian|apple.?notes|textedit)\b|\bclaude\b")
_SLUG = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)+$")


def _clean(value):
    text = str(value or "").strip()
    return "" if text.lower() in ("", "none", "unknown") or _ORIGIN.search(text) else text


def _title(value):
    """A book saved under its slug ("dry-eye") reads as words."""
    text = _clean(value)
    if _SLUG.match(text):
        text = re.sub(r"[-_]", " ", text)
    return text[:1].upper() + text[1:]


def public_label(meta):
    meta = meta or {}
    ns = str(meta.get("_source_ns") or meta.get("namespace") or "")
    title = (_title(meta.get("name")) or _title(meta.get("book"))) if ns in _TITLED else ""
    return title or _PLAIN.get(ns, _DEFAULT)


def public_field(meta):
    """A subject such as "Biophoton Research". A file type ("epub", "text-file") is not one,
    and every subject starts with a capital."""
    meta = meta or {}
    raw = meta.get("field") or meta.get("source_type")
    if str(raw or "").strip().lower() == _PROTOCOL:
        return _PROTOCOL
    ns = str(meta.get("_source_ns") or meta.get("namespace") or "")
    text = _clean(raw) if ns in _TITLED else ""
    return text if text[:1].isupper() else ""
