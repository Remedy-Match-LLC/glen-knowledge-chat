"""Card #1791: the children's paragraph from the titration page, stored whole.

Glen, card 1779: "the chatbot may show this whole children's paragraph, word for word with
the link". The text lives in data/titration_children_paragraph.json with its sha256. A file
whose text does not match its hash loads as None, so the chat shows nothing rather than a
changed paragraph. scripts/check_titration_paragraph.py compares it with the live page.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

LINK = "https://clinicalpraxis.com/titration"
_PATH = Path(__file__).resolve().parent.parent / "data" / "titration_children_paragraph.json"


def load(path=None):
    """The stored record, or None when it is missing or its text fails its own hash."""
    try:
        rec = json.loads(Path(path or _PATH).read_text(encoding="utf-8"))
        block = "\n".join([rec["heading"], *rec["sentences"]])
        if block != rec["block"]:
            return None
        if hashlib.sha256(block.encode("utf-8")).hexdigest() != rec["sha256"]:
            return None
        return rec
    except Exception:  # noqa: BLE001 - fail closed: no paragraph
        return None


def answer_block(path=None) -> str:
    """The heading, the sentences one per line, then the link. Empty when the file fails."""
    rec = load(path)
    if not rec:
        return ""
    return rec["block"] + "\n\n" + LINK
