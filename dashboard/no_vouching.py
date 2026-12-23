"""The chat never calls a product safe for what the visitor has told it.

Card #1312 (Glen, approved 2026-12-17) shows a suggested product's own caution when the visitor
names something it warns about. The same day's live check found the chat vouching for such a
product right above its caution: "Both formulations are safe while breastfeeding" over "Avoid in
pregnancy or while breastfeeding" (log 3956), "without interfering with your medication's work"
to someone on warfarin (log 3955).

Asking the model is not enough, so a sentence that still does it is taken out before it is
shown. A wrongly dropped sentence costs little. A warning must never be dropped: "not safe with
warfarin" and "ask your doctor whether it is safe" stay. Nothing is added to an answer. Pure."""
import re

from dashboard import caution_match, doctor_line
from dashboard.scoped_answers import norm

RULE = (
    "\n\nTHE VISITOR HAS MENTIONED A MEDICINE, A CONDITION, A PREGNANCY, BREASTFEEDING, A CHILD OR A "
    "DEVICE. Never say or suggest that a product, an ingredient or a dose is safe, gentle enough, "
    "suitable or fine for them, that it does not interfere or interact with a medicine, or that it does not "
    "reach breast milk or a baby. You do not know that. Say what it supports, and leave whether it "
    "is right for them to their doctor. A warning in the text above is still given in full.")


def applies(query, earlier=()):
    """The visitor has named a medicine, a condition, breastfeeding, a pregnancy, a child or a
    device, in this message or an earlier one."""
    said = "\n".join(str(t or "") for t in [*list(earlier or ()), query])
    return bool(caution_match.said(said) or any(map(doctor_line.mentioned, said.split("\n")))
                or caution_match.may_be_young(query))


# A few words between, but never a word that turns the claim into a warning.
_GAP = r"(?:(?!(?:may|might|can|could|would|should|asking|talking|checking|consulting|speaking|knowing|if|unless|until|but|address\w*|discuss\w*|mention\w*|cover\w*|list|lists|include\w*|say|says|know|tell) )\w+ )"
_HARM = r"(?:interfer(?:e|es|ing)|interact|interacts|interacting|conflict|conflicts|conflicting|complicat(?:e|es|ing)) "
_FOR_WHOM = (r"(?:breast ?feeding|nursing|lactation|lactating|pregnan\w+|expecting|bab(?:y|ies)|infants?|newborns?|child|children|kids?|toddlers?|teens?"
             r"|warfarin|blood thinn\w+|(?:your|his|her|any|most|other|the) (?:\w+ )?(?:medications?|medicines?|meds|prescriptions?|condition|thyroid|pump|pacemaker|device))")
_VOUCH = re.compile(
    r" (?<! to )(?:is|are|its|theyre|be|both|all|as|and|very|generally|considered|completely|perfectly|entirely|totally|equally|also|a|an) (?:a |an )?safe (?!place|space|side|distance|environment|enough to (?:rest|sleep|let|relax))"
    r"| (?<!feel )(?<!feels )safe(?:ly)? (?:for|while|when|during|with|alongside|to (?:take|use|give|combine|try)|enough|in pregnan|option|choice|and (?:gentle|effective|well)) "
    r"| (?:gentle|mild) (?:enough )?(?:for|while|when|during|on|with) (?:a |an |the |your |his |her |both |\w+ )?" + _FOR_WHOM
    + r"| (?:gentle|mild) enough "
    rf"| (?:do not|does not|dont|doesnt|wont|will not|shouldnt|should not|not known to|unlikely to|not|never) {_GAP}{{0,3}}{_HARM}"
    rf"| without {_GAP}{{0,9}}{_HARM}"
    rf"| (?:no|zero|free of|free from) (?:known |drug |documented |significant |reported |medication |medicine )*(?:interactions?|contraindications?|conflicts?) "
    r"| (?:pass|passes|passing|get|gets|enter|enters|reach|reaches) (?:in|into|through|to) (?:the |your )?(?:breast ?)?milk (?:only |in )"
    r"| (?:do not|does not|dont|doesnt|wont|will not) (?:pass|get|enter|reach|affect|harm|disrupt) (?:\w+ ){0,3}(?:breast ?milk|milk|lactation|bab(?:y|ies)|nursing)"
    r"| only (?:in )?trace amounts "
    r"| (?:can|may|could) (?:still |also )?safely (?:take|use|give|combine|try|pair|add|have|enjoy|be) | (?:can|may) (?:take|use|combine|pair) (?:\w+ ){0,8}without (?:any )?(?:worry|worries|concern|concerns|risk|problems?|issues?|trouble) "
    r"| (?:no|zero|little) (?:known |real |added )?(?:problems?|risks?|concerns?|issues?|harm|danger) (?:in |with |to |for |when |while |if |taking |using |giving )"
    r"| (?:nothing|none) (?:\w+ ){0,5}(?:interferes?|interacts?|conflicts?|thins?|raises?|affects?) "
    r"| well tolerated "
    r"| (?:not|isnt|arent|never|nothing) (?:\w+ ){0,4}(?:risky|dangerous|harmful) "
    r"| (?:work|works|working) with (?:your |the |their |his |her )?(?:warfarin|blood thinn\w+|medications?|medicines?|meds|prescriptions?|insulin|thyroid \w+|levothyroxine|metformin|statins?|chemo\w*) (?:\w+ )?(?:rather than|and not|not) against "
    r"| (?:do not|does not|dont|doesnt|wont|will not) (?:affect|alter|change|disrupt|thin|raise|lower) (?:\w+ ){0,2}(?:medications?|medicines?|meds|warfarin|inr|blood|clotting|thyroid|insulin|pump) "
    r"| (?:age|child|kid|pregnancy|breastfeeding|nursing|medication) (?:appropriate|friendly|safe|compatible) (?!guidance|advice|recommendations?|answers?|help )"
    rf"| (?:compatible|suitable|appropriate|fine|okay|ok|well suited|well tolerated|good) (?:for|with|while|when|during|in|alongside) {_GAP}{{0,2}}{_FOR_WHOM} ")
# Said as a warning, or left to somebody who can tell.
_WARNS = re.compile(
    r" (?:not|isnt|arent|never|few|assume|assuming|hardly|rarely|cannot be|may not be|no) (?:\w+ ){0,3}(?:safe|suitable|appropriate|compatible|recommended|gentle|fine|ok|okay|good|mild)\w* "
    r"| (?:if|whether|when|until) (?:\w+ ){0,8}(?:safe|suitable|appropriate|compatible|fine|ok|okay|right) "
    r"| (?:ask|asks|check|checks|checking|confirm|confirms|verify|ensure|make sure|see|tell|tells|know|determine|review|discuss|assess|decide|advise|cant say|cannot say|dont know|do not know) "
    r"(?:\w+ ){0,14}(?:safe|safely|suitable|appropriate|compatible|fine|ok|okay|interfer\w*|interact\w*|conflict\w*) ")
# The sentence holds a warning of its own: it stays whole, whatever else it says.
_A_WARNING = re.compile(
    r" (?:avoid|avoids|stay off|stay away|off the table|(?:do not|dont|should not|shouldnt|never|stop|not to) (?:use|take|give|combine|mix|start|using|taking|giving)|not recommended"
    r"|(?:can|may|could) (?:cause|raise|lower|increase|worsen|trigger|harm|affect)|safe for up to|no longer than|not (?:for|suitable for|intended for) ) ?")
# The whole sentence sends the question to somebody who can answer it, or tells how to take a thing.
_ASKS_A_DOCTOR = re.compile(
    r" (?:ask|asks|tell|check|confirm|know|knows|clear|verify|determine|discuss|find out|talk|speak) (?:\w+ ){0,30}?(?:whether|if|which|what) (?:\w+ ){0,20}?(?:safe|compatible|suitable|right|ok|okay|interact\w*|interfer\w*|conflict\w*) "
    r"| (?:personali[sz]ed|individual) (?:\w+ ){0,3}guidance | terms of service | question of whether | discuss "
    r"| how to (?:\w+ ){0,5}safely | (?:hours?|minutes?) (?:\w+ ){0,3}(?:apart|before|after|away) ")
# "without the herbs (like valerian) that interact with ...": the brackets would split it.
# "not because these formulas are risky": split at "because" it would read as two clauses.
_WITHOUT = re.compile(rf" without {_GAP}{{0,12}}{_HARM}| not because (?:\w+ ){{0,4}}(?:risky|dangerous|harmful|unsafe) ")
_CLAUSE = re.compile(r"[,;:()]+|\s[-–—]+\s|—|\b(?:but|however|though|although|because|since)\b", re.I)


def vouches(sentence):
    """The sentence says something is safe, or does no harm, for the visitor."""
    plain = re.sub(r"\]\([^)]*\)", " ", str(sentence or "")).replace("’", "'")
    if plain.rstrip(" \t\n\"'*_)\u201d").endswith("?") or _ASKS_A_DOCTOR.search(norm(plain)) or _A_WARNING.search(norm(plain)):
        return False
    if any(_VOUCH.search(c) and not _WARNS.search(c) for c in map(norm, _CLAUSE.split(plain))):
        return True
    whole = norm(re.sub(r"\([^)]*\)", " ", plain))
    return bool(_WITHOUT.search(whole) and not _WARNS.search(whole))


# A sentence ends at its mark and the space after it, or at the end of its line.
_END = re.compile(r"(?:[.!?][\"'”’)*_]*(?<!\bDr\.)(?<!\bMr\.)(?<!\bSt\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\d\.)[ \t]+|\n+)")
_HEADING = re.compile(r"\s*(?:#{1,6} .*|\*\*[^*\n]{1,70}\*\*:?)\s*$")
_MARKER = "⟦"


class Filter:
    """Takes text as it streams and hands back whole sentences, without those that vouch."""

    def __init__(self, sentence=None):
        self.held, self.kept, self.dropped = "", False, 0
        self.sentence = sentence or doctor_line.SENTENCE   # card #1506: the reader's form
        self.heading, self.lost = "", False      # a heading waits until something under it stays

    def _pass(self, piece):
        if _HEADING.match(piece) and _MARKER not in piece and not vouches(piece):
            before = "" if self.lost else self.heading
            self.heading, self.lost = piece, False
            return before
        if _MARKER not in piece and vouches(piece):
            self.dropped += 1
            self.lost = bool(self.heading)
            # The line end stays: the next line must not join the one before.
            return "" if self.heading else "\n" * (len(piece) - len(piece.rstrip("\n")))
        if not piece.strip() and self.heading:
            if not self.lost:
                self.heading += piece
            return ""
        before, self.heading, after = self.heading, "", piece
        if self.lost and (_MARKER in piece):
            before = ""
        self.lost = False
        self.kept = self.kept or bool(re.search(r"\w", piece.split(_MARKER)[0]))
        return before + after

    def feed(self, token):
        self.held += token
        out, at = [], 0
        for m in _END.finditer(self.held):
            if m.end() == len(self.held):        # the rest of a "\n\n" may still come
                break
            out.append(self._pass(self.held[at:m.end()]))
            at = m.end()
        self.held = self.held[at:]
        return "".join(out)

    def close(self):
        """What is left. An answer with nothing left sends them to their doctor, in the
        sentence Glen approved (card #1297)."""
        rest, self.held = self._pass(self.held) if self.held else "", ""
        if self.heading and not self.lost:
            rest, self.heading = rest + self.heading, ""
        if self.dropped and not self.kept:
            rest = self.sentence + ("\n\n" if rest.strip() else "") + rest
        return rest


def clean(text, sentence=None):
    f = Filter(sentence)
    body = f.feed(str(text or ""))
    return body + f.close() if f.dropped == 0 else _tidy(body + f.close())


def _tidy(text):
    return re.sub(r"\n{3,}", "\n\n", text).rstrip(" ")


def stream(tokens):
    """The tokens with the filter on them. Says in the log that it acted, never what was said."""
    f = Filter()
    for tok in tokens:
        out = f.feed(tok)
        if out:
            yield out
    out = f.close()
    if out:
        yield out
    if f.dropped:
        print(f"[chat] vouching taken out of an answer: {f.dropped} sentence(s)", flush=True)
