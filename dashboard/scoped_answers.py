"""Answers held to entries Glen approved (card #1272, 2026-12-16).

Asked whether the Kloud helps, the chat mixed his approved answer with its own claims,
figures and products. An approved knowledge entry can now carry a flag. When a question is
about that entry's subject and asks whether it helps or is worth buying, the whole answer
comes from the flagged entries only: no other snippets, no product table, no answer
format. The finished text is checked before anyone sees it, tried once more if it fails,
then replaced by the sentence on the card.

The entry names its subject, so a new flagged entry needs no code:
  scoped_answer      "true"
  scope_id           entries with the same id answer together, e.g. "kloud"
  scope_name         how the fallback names it, e.g. "the Kloud"
  scope_about        what it is, for the model that sorts questions
  scope_subject      list: words that bring the subject up, e.g. "kloud", "pemf", "mat"
  scope_points       list: what every answer must say, as "A full sentence.|wording|wording".
                     When none of the wordings is in the answer, the sentence is added to it
  scope_products     list: product slugs whose name, price and page may be given
Subject words are lowercase and match whole words or plurals.

Who decides. A safety word is a hard stop, first and in code: that question keeps the
chat's ordinary path, because a scoped answer says nothing about safety. Then, only when
the question or a recent one brings the subject up, a small model says what is being asked.
Only "benefit" is scoped. Lists of benefit words were tried and missed 8 of 9 unseen
questions ("legit or nah", "do u guys get a commission"), so there are none.
Pure: the caller passes the model, the search and the product facts.
"""
import json
import re

FALLBACK = "I don't have a checked answer for that about {name}. Please ask us at https://truly.vip/help."
HELP_URL = "https://truly.vip/help"

# Beside the app's own caution subjects (app._scope_safety).
SAFETY_WORDS = (
    "pacemaker", "pace maker", "defibrillator", "icd", "pump", "cochlear", "transplant",
    "immunosuppress", "epilep", "stimulator", "stent", "shunt", "metal plate", "metal rod",
    "metal pin", "metal screw", "medical device", "electronic device", "insulin", "metformin",
    "levothyroxine", "synthroid", "safe", "unsafe", "danger", "risk", "harm", "contraindic",
    "side effect", "caution", "warning", "interfere", "interact", "titanium", "blood clot",
    "grandchild", "grandson", "granddaughter", "grandkid", "newborn", "toddler",
)
# "my 6 yr old", "an 8yo", "10 month old". The app's own child words miss these.
_YOUNG = re.compile(r" (?:\d|1[0-8]) ?(?:y|yr|yrs|year|years|yo|m|mo|mos|month|months|week|weeks) (?:o |old )| (?:\d|1[0-8]) ?yo ")
_LOOKBACK = 3


def norm(text):
    """Lowercase words with a space each side, so " heal" starts a word."""
    return " " + re.sub(r"[^a-z0-9]+", " ", str(text or "").lower().replace("’", "").replace("'", "")).strip() + " "


def _list(v):
    if isinstance(v, str):
        v = [v]
    return [x.strip() for x in v or [] if isinstance(x, str) and x.strip()] if isinstance(v, (list, tuple)) else []


def _has(q, words):
    return any(" " + norm(w).strip() in q for w in words if norm(w).strip())


def _names(q, words):
    """A subject word stands whole, or as a plural: "mat" is never "matter"."""
    return any(re.search(rf" {re.escape(norm(w).strip())}s? ", q) for w in words if norm(w).strip())


def has_safety_word(text):
    q = norm(text)
    return _has(q, SAFETY_WORDS) or bool(_YOUNG.search(q))


def entry(match):
    """A flagged, authoritative match as a plain dict, or None."""
    m = getattr(match, "metadata", None) or {}
    if str(m.get("scoped_answer") or "").strip().lower() != "true" or m.get("priority") != "authoritative":
        return None
    e = {"id": getattr(match, "id", ""), "score": float(getattr(match, "score", 0) or 0),
         "text": str(m.get("text") or "").strip(),
         "scope": str(m.get("scope_id") or "").strip(), "name": str(m.get("scope_name") or "").strip(),
         "about": str(m.get("scope_about") or "").strip()}
    for k in ("subject", "points", "products"):
        e[k] = _list(m.get("scope_" + k))
    # An entry that is missing a part is ignored, never half applied.
    if not (e["text"] and e["scope"] and e["name"] and e["about"] and e["subject"] and e["points"]):
        return None
    return e


_LABEL = (
    "You sort one client message about {name}, {about}. "
    "Reply with one word.\n\n"
    "safety: the client asks if it could do harm, is allowed or is a bad idea for someone, or "
    "mentions an implant, a medical device, pregnancy, a child, an animal, a medicine, surgery, "
    "a transplant, a blood clot, epilepsy or cancer. Having an illness, a pain or a diagnosis "
    "is not safety by itself: asking whether {name} helps, heals or cures it is benefit.\n"
    "benefit: the client asks, in any wording, whether it does any good, for any complaint or "
    "goal; how it works or what proof there is; what Dr. Glen or other people found; whether "
    "to buy it, how soon, or whether it deserves its price; or who gains from a sale.\n"
    "practical: the client asks only for a fact about price, payment, size, which model, "
    "delivery, returns, setup, or how, how long or how often to use it.\n"
    "other: the message is about something else, such as another product, or a health question "
    "that does not ask about {name}.\n\n"
    "If it asks more than one thing, choose safety first, then benefit. Earlier messages only "
    "show what words like it or one mean: sort the last message, not those."
)


def _label(query, prior, e, ask):
    earlier = "".join(f"- {t[:300]}\n" for t in prior)
    raw = ask(_LABEL.format(name=e["name"], about=e["about"]),
              (f"EARLIER MESSAGES:\n{earlier}\n" if earlier else "") + f"MESSAGE: {query[:1500]}", 5)
    return re.sub(r"[^a-z]", "", (raw or "").lower())


def applies(query, prior_turns, entries, ask, names_product, safety):
    """The entries that answer this question, or []. `ask(system, user, max_tokens)` returns
    the model's text; an error is the caller's to catch, and keeps the ordinary path.
    names_product(text): True when the text names a catalogue product outside the scope.
    safety(text): the app's own caution subjects."""
    prior = [t for t in (prior_turns or []) if isinstance(t, str) and t.strip()][-_LOOKBACK:]
    if any(has_safety_word(t) or safety(t) for t in [query] + prior):
        return []
    tried = set()
    for e in entries:
        if e["scope"] in tried:
            continue
        hit = _names(norm(query), e["subject"])
        if not hit and not names_product(query):
            for t in reversed(prior):
                if _names(norm(t), e["subject"]):
                    hit = True
                    break
                if names_product(t):
                    break   # "it" is that product
        if hit:
            tried.add(e["scope"])
            if _label(query, prior, e, ask) == "benefit":
                return [x for x in entries if x["scope"] == e["scope"]]
    return []


_SYSTEM = (
    "You answer one client question for Dr. Glen Swartwout's website. Use only the APPROVED "
    "ANSWERS and the PRODUCT FACTS. They are everything you know about this subject.\n"
    "- Say it in your own words, warmly and plainly, in 60 to 130 words. Short sentences. No "
    "headings, no bullet list, no source line.\n"
    "- Speak of Dr. Glen as \"he\". You are his assistant, not him.\n"
    "- Answer the person's own question first. If they ask about a condition the approved "
    "answers do not cover, say he has not said whether it helps with that.\n"
    "- Add nothing: no mechanism, no reason it might work, no figure, no study, no other "
    "product, no advice on how to use it, no test or scan.\n"
    "- Never say or hint that it is safe, or right for a condition or a device. Do not use "
    "the word safe.\n"
    "- Never promise a result, and never press the person to buy.\n"
    "- Give a price or a page only if it helps answer the question. Write a page as a "
    "markdown link, [its name](address), using only the addresses given.\n"
    "- No em dashes."
)
_JUDGE = (
    "You check an answer against its only permitted sources. List every statement in the "
    "ANSWER that the SOURCES do not support: an added reason or mechanism, a benefit, a "
    "figure, a condition it helps, a product, advice on use, a promise, saying that he rather "
    "than the business is the distributor or the owner, or anything that "
    "suggests it is safe or suitable for someone. A plain rewording is supported. So are "
    "saying that he has not said something the sources do not cover, sympathy with the "
    "person, repeating what they asked, and an invitation to ask or to read a page. Links "
    "and prices were checked already: never list them. A sentence does not need to answer "
    "the question, and saying something twice or leaving something out is not a fault. "
    "Never list a statement you find supported. Reply "
    "with JSON only: {\"added\": [\"...\"]}. Use an empty list when everything is supported."
)


def _numbers(text):
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", text or "")}


# "Dr. Glen is a distributor", "he volunteers as a distributor", "he owns the business".
# Glen, 2026-12-15: the business is the distributor, he volunteers and owns nothing.
_IS_SELLER = re.compile(
    r"\b(?:glen|swartwout|he)(?:'s| is| was| works as| volunteers as| serves as| acts as)"
    r"(?: also)?(?: both)?(?: (?:a|an|the|our|your|its))?(?: (?!not\b|neither\b|volunteer|for\b)[\w-]+){0,3}"
    r" (?:distributor|owner|seller|dealer)\b"
    r"|\b(?:glen|swartwout|he) (?:owns|co-owns|runs)\b|\b(?:his|glen's) (?:own )?(?:business|company|distributorship)\b")


def faults(answer, entries, facts, urls, other_names):
    """What code can see is wrong with an answer: a list of plain sentences, or []."""
    low = re.sub(r"\s+", " ", (answer or "").lower().replace("’", "'"))
    if not low.strip():
        return ["The answer is empty."]
    out = []
    prose = re.sub(r"https?://\S+", " ", answer)
    extra = _numbers(prose) - _numbers(facts + " " + " ".join(e["text"] for e in entries))
    if extra:
        out.append("Remove these figures: " + ", ".join(sorted(extra)) + ".")
    if _IS_SELLER.search(low):
        out.append("Dr. Glen is not a distributor or an owner. Say that of the business only.")
    if re.search(r"\b(?:safe|safely|safety|guaranteed?)\b", low):
        out.append("Do not use the words safe, safety or guarantee.")
    bad = [u for u in re.findall(r"https?://[^\s)\]>\"']+", answer) if u.rstrip(".,;:!?").rstrip("/") not in urls]
    if bad:
        out.append("Remove these links: " + ", ".join(bad) + ".")
    named = other_names(answer)
    if named:
        out.append("Do not mention these products: " + ", ".join(sorted(named)) + ".")
    return out


def _points(entries):
    """[(sentence, wordings)], each once."""
    out = {}
    for e in entries:
        for p in e["points"]:
            parts = [a.strip() for a in p.split("|") if a.strip()]
            if parts:
                out.setdefault(parts[0], [a.lower().rstrip(".") for a in parts])
    return list(out.items())


def with_points(answer, entries):
    """The answer, plus the approved sentence for each required point it leaves out."""
    low = re.sub(r"\s+", " ", answer.lower().replace("’", "'"))
    missing = [s for s, wordings in _points(entries) if not any(w in low for w in wordings)]
    return answer + ("\n\n" + " ".join(missing) if missing else "")


def _added(ask, sources, question, answer):
    raw = ask(_JUDGE, f"SOURCES:\n{sources}\n\nQUESTION (not a source): {question}\n\nANSWER:\n{answer}", 400)
    m = re.search(r"\{.*\}", raw or "", re.S)
    if not m:
        raise ValueError("unreadable check")      # not checked, so never sent
    try:
        added = json.loads(m.group(0))["added"]
        if not isinstance(added, list):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        # The model sometimes comments inside the list. Whatever it quoted still counts.
        added = [q for q in re.findall(r'"([^"]+)"', m.group(0)) if q != "added"]
        if not added:
            raise ValueError("unreadable check") from None
    return [str(a) for a in added if str(a).strip()]


def write(query, prior_turns, entries, products, ask, other_names):
    """(answer, outcome). `ask(system, user, max_tokens)` returns the model's text.
    `products` is [(name, price, url)]. Outcome is "first", "second" or "fallback"."""
    facts = "\n".join(f"- {n}: {p}, page {u}" for n, p, u in products)
    approved = "\n\n".join(e["text"] for e in entries)
    sources = f"APPROVED ANSWERS:\n{approved}" + (f"\n\nPRODUCT FACTS:\n{facts}" if facts else "")
    urls = {u.rstrip(".,;:!?").rstrip("/") for u in re.findall(r"https?://[^\s)\]>\"']+", sources)} | {HELP_URL}
    points = "\n".join(f"- {s}" for s, _ in _points(entries))
    allowed = f"{sources}\n\nALSO APPROVED, WORD FOR WORD:\n{points}"
    earlier = "\n".join(f"- {t[:300]}" for t in (prior_turns or [])[-_LOOKBACK:])
    user = (sources + (f"\n\nWHAT THEY ASKED EARLIER:\n{earlier}" if earlier else "")
            + f"\n\nQUESTION: {query}\n\nEvery answer must also say these things, close to this "
            f"wording:\n{points}")
    note = ""
    for outcome in ("first", "second"):
        try:
            answer = (ask(_SYSTEM, user + note, 500) or "").strip().replace(" — ", ", ").replace("—", ", ")
            wrong = faults(answer, entries, facts, urls, other_names)
            if not wrong:
                answer = with_points(answer, entries)
                added = _added(ask, allowed, query, answer)
                if not added:
                    return answer, outcome
                wrong = ["Remove this, the approved answers do not say it: " + a for a in added]
        except Exception as e:  # noqa: BLE001 - an unchecked answer is never sent
            print(f"[scoped] attempt failed: {e!r}", flush=True)
            continue
        print(f"[scoped] {outcome} attempt failed the check: {wrong}", flush=True)
        note = (f"\n\nYOUR LAST ANSWER FAILED A CHECK:\n{answer}\n\nFix every point and write it again:\n- "
                + "\n- ".join(wrong))
    return FALLBACK.format(name=entries[0]["name"]), "fallback"
