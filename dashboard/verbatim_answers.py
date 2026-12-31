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
    """The text the visitor is given: after "ANSWER:" when the text opens with QUESTION:,
    else the whole text, so an "ANSWER:" line inside plain text never cuts its opening off.
    A text that opens with QUESTION: and has no ANSWER: gives ""."""
    text = str((meta or {}).get("text") or "")
    if not text.lstrip().startswith("QUESTION:"):
        return text.strip()
    parts = _ANSWER.split(text, maxsplit=1)
    return parts[1].strip() if len(parts) == 2 else ""


# A body that already carries a link or a Sources line is not served: links and Sources come
# only from the record's own metadata (round 2).
# Inline "](", a reference link "][" or "] [", a reference definition "[x]: ...", a URL,
# or any HTML tag or href.
_OWN_LINK = re.compile(r"\]\s*[(\[]|^\s*\[[^\]]+\]:|https?://|www\.|<\s*/?\s*[a-z]|href\s*=|src\s*=",
                       re.I | re.M)
# A Sources, References or Citations line or heading, with or without a colon.
_OWN_SOURCES = re.compile(r"(?im)^\W*(?:sources?|references?|citations?)\W*(?::|$)")


def servable(body) -> bool:
    return bool(body) and not _OWN_LINK.search(body) and not _OWN_SOURCES.search(body)


def same_question(query, question) -> bool:
    """The question as asked is the record's own question: the same words in the same order.
    Case, punctuation, apostrophes and spacing are ignored. Nothing else is."""
    a, b = norm(query).strip(), norm(question).strip()
    return bool(a) and a == b


def map_readable(meta) -> bool:
    """The record's product map is absent, or a {name: slug} object of strings. Anything else
    is damage, and the record is not served (round 2: a damaged map dropped links and their
    caution pointers in silence)."""
    raw = (meta or {}).get(PRODUCTS)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return True
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return False
    return isinstance(raw, dict) and all(
        isinstance(n, str) and n.strip() and isinstance(v, str) and v.strip() for n, v in raw.items())


def map_resolves(meta, products) -> bool:
    """Every slug in the record's map is in the catalogue. A slug that is not, or an empty
    or unread catalogue, means links and caution pointers cannot be checked, and the record
    is not served (round 2). So does an inactive product: its caution pointer would be lost
    while the text still names it."""
    raw = (meta or {}).get(PRODUCTS)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return False
    if not raw:
        return True
    return isinstance(raw, dict) and bool(products) and all(
        isinstance(v, str) and isinstance(products.get(v.strip()), dict)
        and not products[v.strip()].get("inactive") for v in raw.values())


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


def sources_readable(meta) -> bool:
    """The record's Sources are absent, one string, or a list of strings. Anything else is
    damage, and the record is not served (round 2)."""
    raw = (meta or {}).get(SOURCES)
    items = [raw] if isinstance(raw, str) else raw if raw is not None else []
    # A source carries no link of its own: links come only from the product map.
    return isinstance(items, (list, tuple)) and all(
        isinstance(x, str) and not _OWN_LINK.search(x) for x in items)


def sources_line(meta) -> str:
    """The Sources line from the record's own serve_verbatim_sources, or ""."""
    raw = (meta or {}).get(SOURCES)
    items = [raw] if isinstance(raw, str) else raw if isinstance(raw, (list, tuple)) else []
    items = [s.strip() for s in items if isinstance(s, str) and s.strip()]
    return ("**Sources:** " + "; ".join(items)) if items else ""


def compose(meta, products, url_for, linked=True) -> str:
    """The whole served text, or "" when the record has no body, a body carrying its own link
    or Sources line, a damaged product map or Sources, or a map naming a slug the catalogue
    does not hold or holds as inactive."""
    body = body_of(meta)
    if (not servable(body) or not map_readable(meta) or not sources_readable(meta)
            or not map_resolves(meta, products)):
        return ""
    text = with_links(body, product_map(meta, products) if linked else {}, url_for)
    src = sources_line(meta)
    return text + ("\n\n" + src if src else "")
