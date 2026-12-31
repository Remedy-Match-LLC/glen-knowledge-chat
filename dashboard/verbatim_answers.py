"""Serve an approved clinical-qa record as written (card 1830, 2026-12-30).

The chemotherapy record held Glen's approved answer. Live, the model quoted part of it,
then added its own prose against oncology care, claims of effect, a wrong product link and
an invented Sources entry (knowledge/07 Knowledge-Base/live-chat-checks/
2026-12-30-chemo-record-check.md, logs 4222-4226). The approved_wording prompt rule did not
stop it. So the answer is composed from the record and never written by the model: the
card 1740 pattern. Model prose is never filtered here, because none is asked for.

A record opts in by its own metadata. No record id is held in code.
  serve_verbatim            "true"
  question                  the question the record answers (else the text's QUESTION: line)
  serve_verbatim_products   optional, a JSON object {"Display Name": "slug"}. Pinecone
                            metadata holds no nested object, so it is stored as a JSON
                            string; a dict is read too. The only source of product links.
  serve_verbatim_sources    optional, a string or a list of strings: the Sources line.
The record must also be type clinical-qa and priority authoritative.

Pure: the caller passes the catalogue and the page address of a slug.
"""
import json
import re

from dashboard.scoped_answers import norm

FLAG = "serve_verbatim"
PRODUCTS = "serve_verbatim_products"
SOURCES = "serve_verbatim_sources"

_QUESTION = re.compile(r"^\s*QUESTION:\s*(.*?)\s*(?:\n\s*\n|\n\s*ANSWER:)", re.S)
_ANSWER = re.compile(r"\n\s*ANSWER:[ \t]*")


def opted_in(meta) -> bool:
    meta = meta or {}
    return (str(meta.get(FLAG) or "").strip().lower() == "true"
            and meta.get("type") == "clinical-qa" and meta.get("priority") == "authoritative")


def question_of(meta) -> str:
    """The record's question: its question field, else the text's QUESTION: line, else ""."""
    meta = meta or {}
    q = str(meta.get("question") or "").strip()
    if q:
        return q
    m = _QUESTION.match(str(meta.get("text") or ""))
    return m.group(1).strip() if m else ""


def body_of(meta) -> str:
    """The text the visitor is given: after "ANSWER:" when the text is in question and answer
    form, else the whole text. A text that opens with QUESTION: and has no ANSWER: gives ""."""
    text = str((meta or {}).get("text") or "")
    parts = _ANSWER.split(text, maxsplit=1)
    if len(parts) == 2:
        return parts[1].strip()
    return "" if text.lstrip().startswith("QUESTION:") else text.strip()


def same_question(query, question) -> bool:
    """The question as asked is the record's own question: the same words in the same order.
    Case, punctuation, apostrophes and spacing are ignored. Nothing else is."""
    a, b = norm(query).strip(), norm(question).strip()
    return bool(a) and a == b


def product_map(meta, products) -> dict:
    """{display name: slug} from the record's own map, keeping only a slug that is in the
    catalogue and not inactive. Any other entry, or a map that cannot be read, gives no link:
    the name then prints as plain text. Never a catalogue or alias lookup."""
    raw = (meta or {}).get(PRODUCTS)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, slug in raw.items():
        if not (isinstance(name, str) and name.strip() and isinstance(slug, str)):
            continue
        p = (products or {}).get(slug.strip())
        if isinstance(p, dict) and not p.get("inactive"):
            out[name.strip()] = slug.strip()
    return out


def with_links(body, links, url_for) -> str:
    """The body with the first whole, exact-case use of each mapped name made a link. The
    words themselves are left exactly as written."""
    if not links:
        return body
    names = sorted(links, key=len, reverse=True)
    pattern = re.compile(r"(?<![\w-])(" + "|".join(re.escape(n) for n in names) + r")(?![\w-])")
    done = set()

    def _link(m):
        n = m.group(1)
        if n in done:
            return n
        done.add(n)
        return f"[{n}]({url_for(links[n])})"
    return pattern.sub(_link, body)


def sources_line(meta) -> str:
    """The Sources line from the record's own serve_verbatim_sources, or ""."""
    raw = (meta or {}).get(SOURCES)
    items = [raw] if isinstance(raw, str) else raw if isinstance(raw, (list, tuple)) else []
    items = [s.strip() for s in items if isinstance(s, str) and s.strip()]
    return ("**Sources:** " + "; ".join(items)) if items else ""


def compose(meta, products, url_for, linked=True) -> str:
    """The whole served text, or "" when the record has no body."""
    body = body_of(meta)
    if not body:
        return ""
    text = with_links(body, product_map(meta, products) if linked else {}, url_for)
    src = sources_line(meta)
    return text + ("\n\n" + src if src else "")
