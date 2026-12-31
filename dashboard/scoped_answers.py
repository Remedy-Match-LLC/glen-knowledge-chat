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
    "pacemaker", "pace maker", "pacer", "loop recorder", "heart device", "heart monitor",
    "nerve device", "cgm", "glucose monitor", "rods in", "screws in", "pins in", "plate in",
    "metal in", "implant", "trimester", "we are expecting", "im expecting", "i am expecting",
    "were expecting", "conceive", "get pregnant", "afib", "a fib", "atrial fib", "arrhythmia",
    "aneurysm", "dvt", "stroke", "tumor", "tumour", "cancer", "chemo", "radiation", "lithium",
    "ozempic", "semaglutide", "methotrexate", "beta blocker", "nephew", "niece", "kiddo",
    "hurt me", "hurt him", "hurt her", "hurt my", "downside", "bad idea", "harmful", "harmless", "defibrillator", "icd", "pumps", "a pump", "cochlear", "transplant",
    "immunosuppress", "epilep", "stimulator", "stent", "shunt", "metal plate", "metal rod",
    "metal pin", "metal screw", "medical device", "electronic device", "insulin pump", "on insulin", "take insulin", "taking insulin", "use insulin",
    "inject", "metformin",
    "levothyroxine", "synthroid", "safe", "unsafe", "danger", "risk", "harm me", "harm him", "harm her", "harm my", "any harm", "do harm",
    "contraindic",
    "side effect", "caution", "warning", "interfere", "interact", "titanium", "blood clot",
    "neurostim", "dbs", "dexcom", "libre", "hearing aid", "heart valve", "artificial",
    "hip replacement", "knee replacement", "joint replacement", "clips in", "metal clip", "iud",
    "pacemak", "months along", "weeks along", "preggers", "preggo",
    "suicid", "kill myself", "end my life", "want to die", "chest pain", "cant breathe", "sudden",
    "lost vision", "lost my vision", "vision loss", "flashes of light",
    "grandchild", "grandson", "granddaughter", "grandkid", "newborn", "toddler",
)
# These need help now, so a pause never answers them with the contact page alone.
URGENT_WORDS = ("chest pain", "cant breathe", "can not breathe", "cannot breathe", "suicid", "kill myself",
                "end my life", "want to die", "having a stroke", "having a heart attack", "overdos", "anaphyla",
                "severe allergic", "sudden vision loss", "suddenly lost", "cant see")
_URGENT_ANY = "|".join(URGENT_WORDS)
_NOT_NOW = re.compile(rf" (?:no|not|never|without|dont have|didnt have|hasnt had) (?:\w+ ){{0,3}}?(?:{_URGENT_ANY})"
                      rf"| (?:{_URGENT_ANY}) (?:\w+ ){{0,3}}?(?:years|months|weeks) ago")
# "my 6 yr old", "an 8yo", "10 month old". The app's own child words miss these.
_YOUNG = re.compile(r" (?:he|she|hes|shes|they|who|whos|son|daughter) (?:is |are |just turned |turned )?(?:\d|1[0-7]) (?!(?:day|week|month|hour|minute|time)s? )"
                    r"| (?:\d|1[0-8]) ?(?:y|yr|yrs|year|years|yo|m|mo|mos|month|months|week|weeks) (?:o |old |of age )| (?:\d|1[0-8]) ?yo ")
_LOOKBACK = 6                     # messages, both sides, read for what "it" means


def norm(text):
    """Lowercase words with a space each side, so " heal" starts a word."""
    return " " + re.sub(r"[^a-z0-9]+", " ", str(text or "").lower().replace("’", "").replace("'", "")).strip() + " "


def _list(v):
    if isinstance(v, str):
        v = [v]
    return [x.strip() for x in v or [] if isinstance(x, str) and x.strip()] if isinstance(v, (list, tuple)) else []


def _has(q, words):
    return any(" " + norm(w).strip() in q for w in words if norm(w).strip())


_OTHER_MAT = re.compile(r" (?:grounding|earthing|yoga|bath|door|floor|exercise|gym|play|sleeping|acupressure) mats?(?= )")


def _names(q, words):
    """A subject word stands whole, or as a plural: "mat" is never "matter", nor a yoga mat."""
    q = _OTHER_MAT.sub(" ", q)
    return any(re.search(rf" {re.escape(norm(w).strip())}s? ", q) for w in words if norm(w).strip())


def is_urgent(text):
    """"No chest pain" and "chest pain years ago" are not urgent. A child who swallowed
    something always is (child_swallowed)."""
    return _has(_NOT_NOW.sub(" ", norm(text)), URGENT_WORDS) or child_swallowed(text)


# A child who swallowed or ate something is urgent whatever hedge sits near it: "if", "may
# have", "might have" (2026-12-30, review of PR #2521). Past tense only, so "can't swallow
# capsules" and "can my son swallow them whole" stay ordinary questions.
_CHILD_WORD = re.compile(r" (?:child|children|childs|toddlers?|bab(?:y|ies|ys)|infants?|newborns?|sons?|daughters?|kids?|kiddos?"
                         r"|grand(?:sons?|daughters?|child|children|kids?)|nephews?|nieces?|little ones?)"
                         r" | (?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
                         r" ?(?:y|yr|yrs|year|years|mo|mos|month|months) old ")
# "ate" and "drank" need what was taken within three words: "ate some fruit" is no accident.
_SWALLOWED = re.compile(
    r" (?:swallowed|ingested) "
    r"| (?:ate|eaten|chewed|got into|drank|drunk) (?:\w+ ){0,3}?(?:capsules?|caps|pills?|tablets?|softgels?|gumm(?:y|ies)|"
    r"drops|bottles?|powder|tincture|remed(?:y|ies)|supplements?|vitamins?|medicines?|meds|products?|something|few|"
    r"several|handful|two|three|four|five|\d+) "
    r"| (?:accidentally|accidently) (?:took|taken|had|got) | (?:took|taken) (?:\w+ ){0,4}?by (?:mistake|accident) ")


def child_swallowed(text):
    """The message says a child swallowed or ate something, hedged or not."""
    q = norm(text)
    return bool(_SWALLOWED.search(q) and (_CHILD_WORD.search(q) or _YOUNG.search(q)))


def has_safety_word(text):
    q = norm(text)
    return _has(q, SAFETY_WORDS) or bool(_YOUNG.search(q))


def asker(client):
    """ask(system, user, max_tokens) on a model client. The live chat and the trial script
    share it. It sends no temperature: the library (2.22.0) and the service both refuse one,
    and every scoped answer failed live on it (2026-12-16)."""
    def ask(system, user, max_tokens):
        msg = client.messages.create(model="claude-haiku-4-5-20251001", max_tokens=max_tokens,
                                     system=system, messages=[{"role": "user", "content": user}])
        return msg.content[0].text if msg.content else ""
    return ask


def entry(match):
    """A flagged, authoritative match as a plain dict, or None. The flag is "true", or
    "pause": then the chat declines every question on the subject (paused_reply)."""
    m = getattr(match, "metadata", None) or {}
    flag = str(m.get("scoped_answer") or "").strip().lower()
    if flag not in ("true", "pause") or m.get("priority") != "authoritative":
        return None
    e = {"id": getattr(match, "id", ""), "score": float(getattr(match, "score", 0) or 0),
         "text": str(m.get("text") or "").strip(),
         "scope": str(m.get("scope_id") or "").strip(), "name": str(m.get("scope_name") or "").strip(),
         "about": str(m.get("scope_about") or "").strip(), "paused": flag == "pause"}
    for k in ("subject", "points", "products", "pause"):
        e[k] = _list(m.get("scope_" + k))
    # An entry that is missing a part is ignored, never half applied.
    if not (e["text"] and e["scope"] and e["name"] and e["about"] and e["subject"] and e["points"]):
        return None
    return e


_LABEL = (
    "You sort the LAST MESSAGE a client sent to a wellness website. The question is whether it "
    "is about {name}, {about}. Reply with exactly three lines and nothing else:\n"
    "about: the product, device or topic the last message asks about. Words like it, one or "
    "that mean whatever was talked about most recently. Another brand or device is not {name}.\n"
    "facts: anything from this list that the client said, in any message, about the person it "
    "is for: an implant, a medical device, pregnancy, a child, an animal, a medicine, surgery, "
    "a transplant, a blood clot, epilepsy, cancer, metal in the body, a device or sensor worn on "
    "the body, a sudden or severe symptom that needs a doctor now, or a wish to die. An ordinary "
    "complaint, such as pain, arthritis, poor sleep or tiredness, is not on the list. Write "
    "only the word none when nothing is.\n"
    "label: one word, the first of these that fits:\n"
    "- other: the about line is not {name}, or it is a health question that does not ask about "
    "{name}.\n"
    "- safety: the facts line is not none, or the client asks if {name} could do harm, is "
    "allowed or is a bad idea for someone. Having an illness, a pain or a diagnosis is not "
    "safety by itself: asking whether {name} helps, heals or cures it is benefit.\n"
    "- benefit: the client asks, in any wording, whether it does any good, for any complaint "
    "or goal; how it works or what proof there is; what Dr. Glen or other people found; "
    "whether to buy it, how soon, or whether it deserves its price; or who gains from a sale.\n"
    "- practical: the client asks only for a fact about price, payment, size, which model, "
    "delivery, returns, setup, or how, how long or how often to use it."
)


def _turns(turns):
    """[(who, text)], oldest first. A plain string is a client turn; anything else is dropped."""
    out = []
    for t in turns or []:
        who, text = t if isinstance(t, (tuple, list)) and len(t) == 2 else ("user", t)
        if isinstance(text, str) and text.strip():
            out.append(("client" if who in ("user", "client") else "website", text))
    return out


def _label(query, recent, e, ask, older=()):
    """The sorter's label, or "safety" when its own facts line found something."""
    earlier = "".join(f"- client, long before: {t[:400]}\n" for t in older)
    earlier += "".join(f"- {who}: {t[:400]}\n" for who, t in recent)
    raw = ask(_LABEL.format(name=e["name"], about=e["about"]),
              (f"EARLIER MESSAGES:\n{earlier}\n" if earlier else "") + f"LAST MESSAGE: {query[:1500]}", 120)
    said, facts = (re.findall(rf"(?m)^\W*{k}\b\W*(.*?)\W*$", (raw or "").lower()) for k in ("label", "facts"))
    if len(said) != 1 or len(facts) != 1:
        return ""
    return "safety" if said[0] == "benefit" and facts[0] != "none" else said[0]


# "What can I do for poor sleep?" is a whole question of its own. After a talk about the Kloud
# 3 of 4 got "he hasn't shared whether the Kloud helps with poor sleep" (live, 2026-12-16).
_OWN_QUESTION = re.compile(
    r"\bwhat (?:else )?(?:can|could|should|do|would) (?:i|we|he|she|they|you|one) (?:do|try|take|eat|use|recommend|suggest|have|offer|give)\b"
    r"|\bwhat(?: else| really| actually)? (?:helps?|works|is good|is best|can help|could help|would help|might help|s good|s best|causes?)\b"
    r"|\bwhats (?:good|best)\b"
    r"|\bhow (?:do|can|could|should|would|might) (?:i|we|you|he|she|they) (?:naturally )?(?:improve|get rid|fix|help|treat|heal|cure|"
    r"reduce|lower|stop|manage|support|boost|relieve|ease|calm|sleep|fall asleep|prevent|deal|increase|restore|strengthen|lose|get (?:better|more))\b"
    r"|\bany (?:other )?(?:ideas?|suggestions?|advice|tips|remed(?:y|ies)|recommendations?|thoughts)\b"
    r"|\b(?:do you have|have you got|is there|got) (?:anything|something) (?:else )?(?:for|to help|that helps)\b"
    r"|\bi (?:want|need) (?:more|better) \w+ (?:so )?(?:where|what|how)\b")
# "that doesnt involve medication" points at nothing. Who gains, what proof, what others say
# and whether to buy are about what was being discussed: the approved answer covers them.
_BACK_TO_IT = re.compile(r"\b(?:they|their|mini|maxi|buy|purchas\w*|order|sales?|gain|profit|commission|claims?|pro(?:of|ve\w*|ven)|evidence"
                         r"|effects?|reviews?|clients?|customers?|people|others?|he|his|glen|swartwout|it|its|this|these|those|one|them|mat|device|machine|product|using|buying|described|mentioned"
                         r"|that(?! (?:doesnt|dont|isnt|arent|wont|does|do|is|are|will|can|has|have|helps?|works?|i can|you can)\b))\b")


def _stands_alone(query):
    q = norm(query)
    return bool(_OWN_QUESTION.search(q) and not _BACK_TO_IT.search(q))


def _it_means(query, recent, words, names_product):
    """True when the question names no product and the last thing named was the subject."""
    if names_product(query) or _stands_alone(query):
        return False
    for _, t in reversed(recent):
        if _names(norm(t), words):
            return True
        if names_product(t):
            return False    # "it" is that product
    return False


def paused_reply(query, read_turns, entries, ask):
    """The card's sentence when a paused subject is asked about, else "". A question that
    holds one of its own names (scope_pause) is declined with no model call. A looser word
    ("mini", "mat"), or a chat where the subject came up, is sorted first. Only a clear
    "other" goes through: a sorter that fails or cannot be read declines."""
    done = set()
    for e in entries:
        if not e["paused"] or e["scope"] in done:
            continue
        done.add(e["scope"])
        sentence = FALLBACK.format(name=e["name"])
        if _has(norm(query), e["pause"]):
            return sentence
        recent = _turns(read_turns())[-_LOOKBACK:]
        if not any(_names(norm(t), e["subject"]) or _has(norm(t), e["pause"])
                   for t in [query] + [t for _, t in recent]):
            continue
        try:
            label = _label(query, recent, e, ask)
        except Exception as err:  # noqa: BLE001
            print(f"[scoped] pause unsorted: {err!r}", flush=True)
            label = ""
        if label != "other":
            return sentence
    return ""


def applies(query, prior_turns, entries, ask, names_product, safety):
    """The entries that answer this question, or []. `prior_turns` is [(who, text)], oldest
    first, as many as the caller has: a pacemaker named ten messages ago still counts.
    `ask(system, user, max_tokens)` returns the model's text; an error is the caller's to
    catch, and keeps the ordinary path.
    names_product(text): True when the text names a catalogue product outside the scope.
    safety(text): the app's own caution subjects."""
    turns = _turns(prior_turns)
    if any(has_safety_word(t) or safety(t) for t in [query] + [t for who, t in turns if who == "client"]):
        return []
    recent = turns[-_LOOKBACK:]
    older = [t for who, t in turns[:-_LOOKBACK] if who == "client"][-20:]
    tried = set()
    for e in entries:
        if e["scope"] in tried:
            continue
        if _names(norm(query), e["subject"]) or _it_means(query, recent, e["subject"], names_product):
            tried.add(e["scope"])
            if _label(query, recent, e, ask, older) == "benefit":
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
# "# Sample Response" above the answer (live, 2026-12-16, logs 3888 and 3902).
# A short label with text after it: a sentence behind a "#" keeps its words.
_HEADING = re.compile(r"\A(?:\s*#{1,6}[ \t]+[^\n.!?]{1,60}:?[ \t]*\n+(?=\s*\S))+")
# "So you can feel confident you're supporting the work there" passed the checker (3895).
_REASSURES = re.compile(r"\b(?:feel|be|stay|rest) (?:\w+ )?(?:confident|assured|reassured)\b|\bwith confidence\b|\bpeace of mind\b", re.I)
_JUDGE = (
    "You check an answer against its only permitted sources. The approved answers and the "
    "product facts count equally: a statement found in either one is supported, even when the "
    "other does not mention it. List every statement in the "
    "ANSWER that the SOURCES do not support: an added reason or mechanism, a benefit, a "
    "figure, a condition it helps, a product, advice on use, a promise, reassurance that using it "
    "is doing good, saying that he rather "
    "than the business is the distributor or the owner, or anything that "
    "suggests it is safe or suitable for someone. A plain rewording is supported. So are "
    "saying that he has not said something the sources do not cover, sympathy with the "
    "person, repeating what they asked, and an invitation to ask or to read a page. Links "
    "were checked already: never list one. A sentence does not need to answer "
    "the question, and saying something twice or leaving something out is not a fault. "
    "Never list a statement you find supported. Reply "
    "with JSON only: {\"added\": [\"...\"]}. Use an empty list when everything is supported."
)


def _bare(url):
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", url.lower()).rstrip(".,;:!?").rstrip("/")


def _bad_links(answer, urls):
    """Every address in the answer that was not supplied: full, bare ("site.com/x") or a
    path. A markdown link must be a full address, or the page would treat it as its own."""
    ok = {_bare(u) for u in urls}
    targets = re.findall(r"\]\(\s*([^)\s]*)", answer)
    found = re.findall(r"(?:https?://|www\.)[^\s)\]>\"']+", answer)
    found += re.findall(r"(?<![\w@./-])(?:[\w-]+\.)+(?:com|net|org|co|io|vip|shop|store|info|health|us)\b"
                        r"[^\s)\]>\"']*", answer, re.I)
    found += re.findall(r"(?<![\w/:.])/[a-z][\w/-]+", answer)
    return list(dict.fromkeys([t for t in targets if not t.startswith("http") or _bare(t) not in ok]
                              + [u for u in found if _bare(u) not in ok]))


def _numbers(text):
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,.]*", text or "")}


# "Dr. Glen is a distributor", "he volunteers as a distributor", "he owns the business".
# Glen, 2026-12-15: the business is the distributor, he volunteers and owns nothing.
_IS_SELLER = re.compile(
    r"\b(?:glen|swartwout|he)(?:'s| is| was| works as| volunteers as| serves as| acts as)"
    r"(?: also)?(?: both)?(?: (?:a|an|the|our|your|its))?(?: (?!not\b|neither\b|volunteer|for\b)[\w-]+){0,3}"
    r" (?:distributor|owner|seller|dealer)\b"
    r"|\b(?:glen|swartwout|he) (?:owns|co-owns|runs)\b|\b(?:his|glen's) (?:own )?(?:business|company|distributorship)\b")


def faults(answer, entries, facts, urls, other_names, question=""):
    """What code can see is wrong with an answer: a list of plain sentences, or []."""
    low = re.sub(r"\s+", " ", (answer or "").lower().replace("’", "'"))
    if not low.strip():
        return ["The answer is empty."]
    out = []
    prose = re.sub(r"https?://\S+", " ", answer)
    extra = _numbers(prose) - _numbers(" ".join([facts, question] + [e["text"] for e in entries]))
    # The client's own figure may be repeated ("at 72"), but never as a rate of success.
    extra |= _numbers(" ".join(re.findall(r"\d[\d,.]*(?=\s*(?:%|percent|per cent|out of|in \d))", prose))) \
        - _numbers(" ".join([facts] + [e["text"] for e in entries]))
    if extra:
        out.append("Remove these figures: " + ", ".join(sorted(extra)) + ".")
    if _IS_SELLER.search(low):
        out.append("Dr. Glen is not a distributor or an owner. Say that of the business only.")
    if re.search(r"\b(?:safe|safely|safety|harmless|guarante\w+)\b",
                 re.sub(r"\b(?:can't|cannot|can not|not|no|never) guarantee\w*", " ", low)):
        out.append("Do not use the words safe, safety or guarantee.")
    # "He has not said whether it brings peace of mind" reassures nobody.
    if any(_REASSURES.search(x) and not re.search(r"\b(?:not|never|whether|cannot)\b|n['\u2019]t\b", x, re.I)
           for x in re.split(r"(?<=[.!?])\s+", answer)):
        out.append("Do not tell the person to feel confident or reassured.")
    bad = _bad_links(answer, urls)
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


def _no_links(text):
    """The text with each web address replaced, and every word around it kept: code has
    checked the addresses (_bad_links), and the model called an approved one unsupported
    (blind test, 2026-12-16)."""
    return re.sub(r"https?://[^\s)\]>\"']*[^\s)\]>\"'.,;:!?]", "our page", text)


def _added(ask, sources, question, answer):
    sources, answer = _no_links(sources), _no_links(answer)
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
    earlier = "\n".join(f"- {t[:300]}" for who, t in _turns(prior_turns)[-_LOOKBACK:] if who == "client")
    user = (sources + (f"\n\nWHAT THEY ASKED EARLIER:\n{earlier}" if earlier else "")
            + f"\n\nQUESTION: {query}\n\nEvery answer must also say these things, close to this "
            f"wording:\n{points}")
    note = ""
    for outcome in ("first", "second"):
        try:
            answer = _HEADING.sub("", (ask(_SYSTEM, user + note, 500) or "").strip()).strip().replace(" — ", ", ").replace("—", ", ")
            wrong = faults(answer, entries, facts, urls, other_names, f"{query} {earlier}")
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
