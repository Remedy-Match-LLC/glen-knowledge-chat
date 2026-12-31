"""Card #1791 (Glen approved the new design for card #1740): urgency detection is no longer
the only safety mechanism.

1. Every answer on the child and nursing paths ends with one fixed safety line, written by
   code, whatever the branch: approved lines, urgent, fallback or no product. It appears
   exactly once. Only the exact sentence counts as already there (round 2).
2. A child's capsule or powder question gets the titration page's children's paragraph,
   whole, then its link (Glen, card #1779). Order: paragraph, approved lines, safety line.
3. A generic nutrient name ("Vitamin D") is no product unless the product's own word is
   there ("Syntropy"), or it is the full product name in the product's capitals. A
   distinctive one-word name ("microbiome") counts in any case.

The model is stubbed. The routes are the real ones."""
import hashlib
import json
from pathlib import Path

import pytest

from dashboard import caution_match as cm
from dashboard import child_nursing_allowlist as al
from dashboard import doctor_line
from dashboard import titration_paragraph as tp
from tests.test_card_1669_mother_answer import ROUTES, _model_says, chat  # noqa: F401
from tests.test_card_1740_approved_lines_only import (CALL, CHILD_NAMED, CHILD_PLAIN, CONTACTS, MODEL, NURSING_NAMED,
                                                      NURSING_PLAIN, OWN, TWO_A, URGENT, _no_model_text, _shown)
from tests.test_scoped_answers import _events, _post, appmod  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
# Card #1791, round 2: the distinctive-name list must ship. Fail loudly here, not quietly
# as an empty set at run time.
if not (ROOT / "data" / "distinctive_product_names.json").is_file():
    raise RuntimeError("data/distinctive_product_names.json is missing: run scripts/build_distinctive_product_names.py")
SAFETY = ("If your child may have swallowed something and you need urgent support, call Poison Control at "
          "1-800-222-1222 or your doctor now. In an emergency, call 911.")
LINK = "https://clinicalpraxis.com/titration"
# The heading and the 18 sentences, as the card #1791 brief gives them.
BRIEF = [
    "Young Children and Nursing Infants",
    "In general, we have used our remedies with people of any age.",
    "With most remedies, the mother of a nursing baby takes the remedy, and the baby receives it through her "
    "breast milk rather than directly.",
    "If you are not sure whether a remedy should go through breast milk, ask us.",
    "The steps below are for capsules.",
    "For a remedy taken as drops or a spray, ask us about a child's starting amount.",
    "Very young children usually cannot swallow capsules.",
    "From about age 5 or 6, you can ask your child whether they can swallow a capsule.",
    "If you are not sure which capsule a remedy uses, ask us before you open it.",
    "If a remedy comes in an enteric capsule, do not open it for a young child.",
    "Ask us how to give that remedy instead.",
    "If a remedy comes in a plain pullulan capsule, you can open it.",
    "Start a young child with the smallest pinch of the powder that can be seen.",
    "The usual way to give it is to mix the pinch into a small amount of food or drink your child will finish, "
    "such as applesauce.",
    "A child's dosage can be adjusted by body weight, so ask us about the right amount for your child.",
    "Then follow the titration protocol above.",
    "Double the amount each time it is well tolerated, and halve it if there is a strong reaction.",
    "If your child seems unwell in a way that worries you, stop the remedy and get medical help.",
    "Do not go above the amount for your child.",
]
PARAGRAPH = "\n".join(BRIEF) + "\n\n" + LINK
CHILD_CAPSULE = "Can I open a capsule for my 3 year old?"
CHILD_POWDER = "How much of the remedy powder should my 4 year old take?"
CHILD_CAPSULE_NAMED = "My toddler can't swallow capsules. Can I open Microbiome for him?"


def _ends_once(text, line):
    return _shown(text).endswith(line) and text.count(line) == 1


def _starts_once(text, line):
    return _shown(text).startswith(line) and text.count(line) == 1


def _safety_placed(text, q):
    """Blind review round 3 on #2521: on an urgent question the safety line comes first, before
    anything the model wrote; on any other gated answer it comes last. Either way, once."""
    if cm.urgent_question(q):
        return _starts_once(text, SAFETY)
    return _ends_once(text, SAFETY)


# ── 1. the safety line ───────────────────────────────────────────────────────────────────
def test_the_safety_line_is_the_approved_text():
    assert al.SAFETY_LINE == SAFETY


@pytest.mark.parametrize("route", ROUTES)
def test_a_nursing_approved_lines_answer_ends_with_the_safety_line_once(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, NURSING_NAMED))
    assert _shown(text) == TWO_A + "\n\n" + SAFETY and text.count(SAFETY) == 1, text


@pytest.mark.parametrize("route", ROUTES)
def test_a_child_approved_lines_answer_ends_with_the_safety_line_once(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, CHILD_NAMED))
    assert _ends_once(text, CONTACTS + "\n\n" + SAFETY) and _no_model_text(text), text


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", [x for x in URGENT if "Reverse AGE" not in x])
def test_an_urgent_kept_answer_starts_with_the_safety_line_once(chat, monkeypatch, route, q):
    _model_says(chat, monkeypatch, CALL)
    text, _ = _events(_post(chat, route, q))
    assert _starts_once(text, SAFETY + "\n\n" + CALL) and _ends_once(text, CONTACTS), text


EVERY_KIND = [NURSING_PLAIN, CHILD_PLAIN, NURSING_NAMED, CHILD_NAMED, URGENT[0], "I'm breastfeeding. Can I take Reverse AGE?",
              "Can I open a capsule for my 3 year old?"]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", EVERY_KIND)
def test_every_gated_answer_shows_the_safety_line_once_in_its_place(chat, monkeypatch, route, q):
    _model_says(chat, monkeypatch, MODEL + "\n\n" + CALL)
    text, _ = _events(_post(chat, route, q))
    assert _safety_placed(text, q), text


@pytest.mark.parametrize("q", EVERY_KIND)
def test_the_number_alone_is_not_the_line(chat, q):
    said = "Call Poison Control at 1-800-222-1222 right away."
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN + "\n\n" + said, barred, q)
    assert _safety_placed(out, q), out


@pytest.mark.parametrize("q", EVERY_KIND)
def test_the_exact_line_already_there_shows_once_in_its_place(chat, q):
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(SAFETY + "\n\n" + OWN + "\n\n" + SAFETY, barred, q)
    assert _safety_placed(out, q), out


def test_an_ordinary_answer_naming_no_product_ends_with_the_safety_line(chat):
    q = NURSING_PLAIN
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert out.startswith(OWN) and out.endswith(SAFETY) and out.count(SAFETY) == 1, out


def test_an_ungated_answer_gets_no_safety_line(chat):
    q = "I can't sleep, what helps?"
    barred = chat._not_for_children(q, [])
    assert not getattr(barred, "gate", False)
    with chat.app.test_request_context():
        out = chat._without_barred(OWN, barred, q)
    assert SAFETY not in out, out


def test_the_fallback_when_products_are_allowed_still_ends_with_the_line(chat, monkeypatch):
    barred = chat._not_for_children(CHILD_PLAIN, [])
    monkeypatch.setattr(chat._allowlist, "gate_tail", lambda *a, **k: [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN + "\n\n" + SAFETY + "\n\n⟦CHIPS⟧[]", barred, CHILD_PLAIN)
    # Blind review round 3: the model's chips go from every gated answer.
    assert out == OWN + "\n\n" + SAFETY, out


@pytest.mark.parametrize("q", [NURSING_NAMED, CHILD_NAMED])
def test_with_products_allowed_a_named_product_still_gets_approved_lines_only(chat, monkeypatch, q):
    """Blind review round 3: gate_tail adds nothing when products are allowed, and the
    approved-lines check used to be skipped with it."""
    barred = chat._not_for_children(q, [])
    monkeypatch.setattr(chat._allowlist, "gate_tail", lambda *a, **k: [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL, barred, q)
    assert _no_model_text(out) and out.endswith(CONTACTS + "\n\n" + SAFETY), out


# ── 1b. a failed check fails closed (round 2) ───────────────────────────────────────────
def test_a_failed_approved_lines_check_shows_the_fallback_lines_never_the_model(chat, monkeypatch):
    barred = chat._not_for_children(NURSING_NAMED, [])

    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_question_names_products", boom)
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL + "\n\n⟦CHIPS⟧[]", barred, NURSING_NAMED)
    assert out == CONTACTS + "\n\n" + SAFETY, out


@pytest.mark.parametrize("q", [URGENT[0], "My toddler swallowed five Microbiome capsules"])
def test_a_failed_urgency_read_shows_the_fallback_lines_only(chat, monkeypatch, q):
    """Round 2 on the branch: no dosing paragraph, no model text, when urgency is unread."""
    barred = chat._not_for_children(q, [])

    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat._caution_match, "urgent_question", boom)
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN + "\n\n" + CALL, barred, q)
    assert out == CONTACTS + "\n\n" + SAFETY, out


# ── 1c. urgency comes from the visitor's words only (round 2) ────────────────────────────
ANSWER_WORDS = ["Contact your doctor before use.", "Seek immediate medical attention if she is hard to wake.",
                "If she has an allergy, stop.", "Store below a temperature of 25 C.", "It supports healthy blood flow.",
                "Blood Cleanse is often used for this.", "Call 911 if she stops breathing."]


@pytest.mark.parametrize("said", ANSWER_WORDS)
def test_the_answer_s_own_wording_never_keeps_it(chat, said):
    for q in (NURSING_NAMED, CHILD_NAMED):
        barred = chat._not_for_children(q, [])
        with chat.app.test_request_context():
            out = chat._with_gate_tail(OWN + "\n\n" + said, barred, q)
        assert said not in out and OWN not in out and out.endswith(SAFETY), (q, out)


@pytest.mark.parametrize("q", ["My son has a peanut allergy. Can he take Microbiome?",
                               "My 2 year old has a temperature of 101. Can I give her Microbiome?",
                               "I'm breastfeeding. Is Blood Cleanse safe?",
                               "I'm breastfeeding and have low blood pressure. Can I take Microbiome?",
                               "Should I contact my doctor before I take Microbiome while nursing?",
                               "My baby won't latch. Can I take Microbiome?",
                               "I'm breastfeeding. Can I take E-Emergency Essence in Terrain Restore?"])
def test_these_questions_are_not_urgent(chat, q):
    barred = chat._not_for_children(q, [])
    assert not chat._gate_urgent(barred, q), q
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert OWN not in out and out.endswith(SAFETY), out


@pytest.mark.parametrize("q", ["My toddler swallowed some Reverse AGE. What do I do?",
                               "My son drank some Microbiome by mistake.",
                               "My daughter got into my Microbiome. Is she ok?",
                               "I gave my 2 year old Microbiome. Should she be checked by a doctor today?",
                               "My newborn isn't latching and is very sleepy. Can I take Microbiome?",
                               "My baby is not breathing right. Can I give him Microbiome?",
                               "My toddler is unresponsive after Microbiome.",
                               "My baby had a seizure. Can I give him Microbiome?"])
def test_these_questions_are_urgent(chat, q):
    barred = chat._not_for_children(q, [])
    assert chat._gate_urgent(barred, q), q
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert out.startswith(SAFETY + "\n\n" + OWN) and out.count(SAFETY) == 1, out


@pytest.mark.parametrize("q", [NURSING_NAMED, CHILD_NAMED, URGENT[0], CHILD_CAPSULE, CHILD_CAPSULE_NAMED])
def test_read_twice_the_safety_line_and_paragraph_show_once(chat, q):
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        once = chat._without_barred(MODEL + "\n\n" + CALL + "\n\n⟦CHIPS⟧[]", barred, q)
        twice = chat._without_barred(once, barred, q)
    assert twice == once and once.count(SAFETY) == 1 and once.count(LINK) <= 1, once
    assert _safety_placed(once, q) and "⟦" not in once, once


def test_the_safety_line_comes_after_the_prescriber_line(chat):
    barred = chat._not_for_children(NURSING_NAMED, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL + "\n\n" + doctor_line.PRESCRIBER, barred, NURSING_NAMED)
    assert out == TWO_A + "\n\n" + doctor_line.PRESCRIBER + "\n\n" + SAFETY, out


def test_the_safety_line_and_paragraph_never_go_back_to_the_model(chat):
    t = "Rest.\n\n" + PARAGRAPH + "\n\n" + SAFETY
    assert chat._without_fixed_lines(t) == "Rest."
    got = chat._history_without_fixed_lines([{"role": "assistant", "content": PARAGRAPH + "\n\n" + SAFETY}])
    assert got == []


# ── 2. the children's capsule paragraph ──────────────────────────────────────────────────
def test_the_stored_paragraph_is_the_brief_word_for_word():
    rec = json.loads((ROOT / "data" / "titration_children_paragraph.json").read_text(encoding="utf-8"))
    assert [rec["heading"], *rec["sentences"]] == BRIEF and len(rec["sentences"]) == 18
    assert rec["block"] == "\n".join(BRIEF)
    assert rec["sha256"] == hashlib.sha256(rec["block"].encode("utf-8")).hexdigest()
    assert tp.answer_block() == PARAGRAPH == al.titration_block()


@pytest.mark.parametrize("field,value", [("block", "changed"), ("sha256", "0" * 64)])
def test_a_tampered_paragraph_file_loads_as_nothing(tmp_path, field, value):
    rec = json.loads((ROOT / "data" / "titration_children_paragraph.json").read_text(encoding="utf-8"))
    rec[field] = value
    p = tmp_path / "t.json"
    p.write_text(json.dumps(rec), encoding="utf-8")
    assert tp.load(p) is None and tp.answer_block(p) == ""


def test_a_changed_sentence_with_its_hash_redone_still_fails_on_the_block(tmp_path):
    rec = json.loads((ROOT / "data" / "titration_children_paragraph.json").read_text(encoding="utf-8"))
    rec["sentences"][3] = "Give any amount."
    p = tmp_path / "t.json"
    p.write_text(json.dumps(rec), encoding="utf-8")
    assert tp.load(p) is None


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", [CHILD_CAPSULE, CHILD_POWDER])
def test_a_child_capsule_question_gets_the_paragraph_then_lines_then_safety(chat, monkeypatch, route, q):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, q))
    shown = _shown(text)
    assert shown.startswith(PARAGRAPH + "\n\n") and shown.endswith(CONTACTS + "\n\n" + SAFETY), text
    assert text.count(BRIEF[1]) == 1 and text.count(SAFETY) == 1 and _no_model_text(text), text


@pytest.mark.parametrize("route", ROUTES)
def test_a_child_capsule_question_naming_a_product_gets_the_paragraph_first(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, CHILD_CAPSULE_NAMED))
    shown = _shown(text)
    assert shown.startswith(PARAGRAPH + "\n\n") and shown.endswith(CONTACTS + "\n\n" + SAFETY), text
    assert _no_model_text(text), text


def test_the_paragraph_is_never_trimmed(chat):
    barred = chat._not_for_children(CHILD_CAPSULE, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL, barred, CHILD_CAPSULE)
    assert PARAGRAPH in out, out
    assert out.index(PARAGRAPH) < out.index(CONTACTS) < out.index(SAFETY)


def test_a_nursing_mother_s_capsule_question_gets_no_paragraph(chat):
    q = "I'm breastfeeding. Can I open a capsule?"
    barred = chat._not_for_children(q, [])
    assert barred.kind == "nursing"
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert LINK not in out and BRIEF[1] not in out, out


def test_a_child_question_with_no_capsule_word_gets_no_paragraph(chat):
    q = "my 6 year old can't sleep, what helps?"
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert LINK not in out and out.startswith(OWN), out


# ── 2a. the paragraph fails to load (round 2) ───────────────────────────────────────────
@pytest.mark.parametrize("route", ROUTES)
def test_a_paragraph_that_fails_to_load_gives_the_link_and_the_safety_line(chat, monkeypatch, route):
    sent = []
    monkeypatch.setattr(chat._allowlist, "titration_block", lambda: "")
    monkeypatch.setattr(chat, "_send_token_alert", lambda subj, body: sent.append(subj) or True)
    monkeypatch.setitem(chat._TITRATION_ALERTED, "at", 0.0)
    _model_says(chat, monkeypatch, MODEL + "\n\nGive a quarter capsule twice a day.")
    text, _ = _events(_post(chat, route, CHILD_CAPSULE))
    shown = _shown(text)
    assert shown.startswith(al.TITRATION_FALLBACK + "\n\n") and shown.endswith(CONTACTS + "\n\n" + SAFETY), text
    assert "quarter capsule" not in text and _no_model_text(text) and text.count(al.TITRATION_FALLBACK) == 1, text
    assert sent, "the drift-check owner was not alerted"


def test_a_failed_load_is_retried_on_the_next_request(monkeypatch):
    calls = []

    def flaky():
        calls.append(1)
        return "" if len(calls) == 1 else PARAGRAPH
    monkeypatch.setattr(tp, "answer_block", flaky)
    monkeypatch.setattr(al, "_TITRATION", {})
    assert al.titration_block() == ""
    assert al.titration_block() == PARAGRAPH and len(calls) == 2
    assert al.titration_block() == PARAGRAPH and len(calls) == 2      # a good load is kept


def test_an_urgent_capsule_question_keeps_the_model_s_answer_after_the_safety_line(chat):
    q = "My toddler swallowed five capsules and is vomiting, what do I do?"
    barred = chat._not_for_children(q, [])
    assert barred.kind == "child"
    with chat.app.test_request_context():
        out = chat._with_gate_tail(CALL, barred, q)
    assert out.startswith(SAFETY + "\n\n" + CALL) and out.count(SAFETY) == 1 and LINK not in out, out


@pytest.mark.parametrize("q,yes", [(CHILD_CAPSULE, True), (CHILD_POWDER, True), ("Is it an enteric capsule?", True),
                                   ("Are your caps pullulan?", True), ("my 6 year old can't sleep", False),
                                   ("Can she have the drops?", False),
                                   ("How much of the powder should my 4 year old take?", False),
                                   ("Can I use baby powder on my toddler?", False),
                                   ("Which washing powder is best for my baby's clothes?", False),
                                   ("Is baby powder ok with her remedy?", False),
                                   ("Can I mix the supplement powder into applesauce?", True),
                                   ("Is the herbal powder safe for my 2 year old?", True)])
def test_the_capsule_words(chat, q, yes):
    assert chat._capsule_question(q) is yes


def test_powder_with_a_product_name_counts(chat):
    q = "How much Microbiome powder for my 3 year old?"
    assert chat._capsule_question(q, chat._question_names_products(q))
    assert not chat._capsule_question("How much powder for my 3 year old?", ())


def test_baby_powder_brings_no_paragraph(chat):
    q = "Can I use baby powder on my toddler?"
    barred = chat._not_for_children(q, [])
    assert barred.kind == "child"
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert LINK not in out and out.startswith(OWN), out


# ── 2b. the drift check ──────────────────────────────────────────────────────────────────
def _check_mod():
    import importlib.util
    spec = importlib.util.spec_from_file_location("check_titration_paragraph",
                                                  ROOT / "scripts" / "check_titration_paragraph.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _page(lines):
    body = "".join(f"<p>{x}</p>" for x in lines)
    return (f"<html><body><h3>Before</h3><p>x</p><h3>{BRIEF[0]}</h3>{body}"
            f"<p>Our prayers are with you for success in your healing journey.</p></body></html>")


def test_the_drift_check_passes_on_the_same_text(tmp_path, capsys):
    m = _check_mod()
    p = tmp_path / "page.html"
    p.write_text(_page(BRIEF[1:]).replace("child's", "child&#x27;s"), encoding="utf-8")
    assert m.main(["--html", str(p)]) == 0


def test_the_drift_check_names_each_sentence_added_removed_or_changed(tmp_path, capsys):
    m = _check_mod()
    live = list(BRIEF[1:])
    live[4] = "For drops, use any amount."             # changed
    del live[10]                                       # removed
    live.append("A new sentence.")                     # added
    p = tmp_path / "page.html"
    p.write_text(_page(live), encoding="utf-8")
    before = (ROOT / "data" / "titration_children_paragraph.json").read_bytes()
    assert m.main(["--html", str(p)]) == 1
    out = capsys.readouterr().out
    assert "CHANGED: " + repr(BRIEF[5]) in out and "For drops, use any amount." in out, out
    assert "REMOVED: " + repr(BRIEF[11]) in out and "ADDED:   'A new sentence.'" in out, out
    # It only alerts: the stored copy, and so the chat, is unchanged.
    assert (ROOT / "data" / "titration_children_paragraph.json").read_bytes() == before
    assert tp.answer_block() == PARAGRAPH


def test_the_drift_check_runs_the_chat_s_loader(tmp_path, capsys):
    m = _check_mod()
    rec = json.loads((ROOT / "data" / "titration_children_paragraph.json").read_text(encoding="utf-8"))
    rec["sha256"] = "0" * 64
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(rec), encoding="utf-8")
    page = tmp_path / "page.html"
    page.write_text(_page(BRIEF[1:]), encoding="utf-8")
    assert m.main(["--html", str(page), "--data", str(bad)]) == 1
    assert "loader returns nothing" in capsys.readouterr().out
    assert m.runtime_problems(ROOT / "data" / "titration_children_paragraph.json") == []


def test_the_drift_check_alerts_when_the_heading_is_gone(tmp_path, capsys):
    m = _check_mod()
    p = tmp_path / "page.html"
    p.write_text("<html><body><h3>Other</h3><p>x</p></body></html>", encoding="utf-8")
    assert m.main(["--html", str(p)]) == 1
    assert "no longer on" in capsys.readouterr().out


# ── 3. generic and distinctive names ─────────────────────────────────────────────────────
@pytest.mark.parametrize("q", ["Can I take Vitamin D while nursing?", "can i take vitamin d while nursing?",
                               "Is Vitamin D ok for my baby?", "Can I give my son Vit D?",
                               "Can I take energy drinks while nursing?", "can I take curcumin while nursing?",
                               "can I take coq10 while breastfeeding?", "Can I give her inositol?",
                               "can I give him potassium citrate?", "Is lutein safe for my toddler?"])
def test_a_generic_nutrient_name_is_no_product(chat, q):
    assert chat._question_names_products(q) == [], q


@pytest.mark.parametrize("q,slug", [("Can I take Vitamin D Syntropy while nursing?", "vitamin-d-syntropy"),
                                    ("can i take vitamin d syntropy while nursing?", "vitamin-d-syntropy"),
                                    ("Is CoQ10 ok while I'm breastfeeding?", "coq10"),
                                    ("Is Potassium Citrate ok for my son?", "potassium-citrate"),
                                    ("is microbiome ok?", "microbiome"),
                                    ("I'm breastfeeding, is microbiome ok?", "microbiome"),
                                    ("Microbiome while nursing?", "microbiome"),
                                    ("can my son have fungifuge", "fungifuge")])
def test_a_product_name_still_counts(chat, q, slug):
    assert slug in chat._question_names_products(q), q


def test_vitamin_d_while_nursing_gets_today_s_answer(chat):
    q = "Can I take Vitamin D while nursing?"
    barred = chat._not_for_children(q, [])
    assert barred.kind == "nursing"
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert out.startswith(OWN) and out.endswith("\n\n" + SAFETY), out


@pytest.mark.parametrize("route", ROUTES)
def test_lowercase_microbiome_on_a_nursing_question_gets_the_approved_lines(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, MODEL)
    text, _ = _events(_post(chat, route, "I'm breastfeeding, is microbiome ok?"))
    assert _shown(text) == TWO_A + "\n\n" + SAFETY and _no_model_text(text), text


def test_the_matcher_kinds():
    assert cm.named_as_product("can i take vitamin d syntropy", "Vitamin D Syntropy", "plain")
    assert not cm.named_as_product("can i take coq10", "CoQ10", "generic")
    assert cm.named_as_product("Is CoQ10 ok?", "CoQ10", "generic")
    assert cm.named_as_product("is microbiome ok?", "Microbiome", "distinctive")
    assert not cm.named_as_product("is microbiomes ok?", "Microbiome", "distinctive")


def test_the_distinctive_list():
    d = json.loads((ROOT / "data" / "distinctive_product_names.json").read_text(encoding="utf-8"))
    names = set(d["distinctive"])
    assert "Microbiome" in names and "Fungifuge" in names
    for generic in ("Energy", "Sleep", "Curcumin", "CoQ10", "Lutein", "Inositol", "EMF", "Cholecalciferol"):
        assert generic not in names and generic in d["generic"], generic


def test_the_distinctive_file_ships_in_the_repo():
    import subprocess
    r = subprocess.run(["git", "ls-files", "--error-unmatch", "data/distinctive_product_names.json"],
                       cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_an_unreadable_distinctive_file_is_not_cached(chat, monkeypatch, tmp_path):
    monkeypatch.setattr(chat, "_DISTINCTIVE", {})
    real = chat.DATA_DIR
    monkeypatch.setattr(chat, "DATA_DIR", tmp_path)
    with pytest.raises(RuntimeError):
        chat._distinctive_names()
    monkeypatch.setattr(chat, "DATA_DIR", real)
    assert "Microbiome" in chat._distinctive_names()


@pytest.mark.parametrize("q", [CHILD_PLAIN, NURSING_PLAIN])
def test_an_unreadable_distinctive_file_fails_closed(chat, monkeypatch, tmp_path, q):
    """Blind review round 3: gated as if a product were named, never the model's text."""
    monkeypatch.setattr(chat, "_DISTINCTIVE", {})
    monkeypatch.setattr(chat, "DATA_DIR", tmp_path)
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert out == CONTACTS + "\n\n" + SAFETY, out


def test_keep_wins_over_the_dictionary(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bdpn", ROOT / "scripts" / "build_distinctive_product_names.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "KEEP", {"Zetabloom": "reviewed"})
    got = m.build({"z": {"name": "Zetabloom"}}, {"zetabloom"})
    assert got["distinctive"] == {"Zetabloom": "z"}


def test_the_distinctive_rule():
    import importlib.util
    spec = importlib.util.spec_from_file_location("bdpn", ROOT / "scripts" / "build_distinctive_product_names.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    products = {"zeta": {"name": "Zetabloom"}, "e": {"name": "Energy"}, "q": {"name": "CoQ10"},
                "x": {"name": "Mix", "ingredients": [{"name": "CoQ10 (ubiquinone)"}]},
                "two": {"name": "Two Words"}}
    got = m.build(products, {"energy", "mix"})
    assert got["distinctive"] == {"Zetabloom": "zeta"}
    assert got["generic"] == {"CoQ10": "an ingredient name", "Energy": "dictionary word", "Mix": "dictionary word"}


@pytest.mark.skipif(not Path("/usr/share/dict/words").exists(), reason="no dictionary file here")
def test_the_distinctive_file_is_current():
    import subprocess
    import sys
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_distinctive_product_names.py"), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


# ── 4. a product named in the model's draft or an earlier turn (blind review of e738ca3e) ──
FEVER_Q = "my 4 year old has a high fever, what should I give him?"
DRAFT = "Rest and fluids help a fever. Give him Immune Modulation twice a day."


def _body_and_text(resp):
    body = resp.get_data(as_text=True)
    ev = [json.loads(x[6:]) for x in body.splitlines() if x.startswith("data: ")]
    return body, "".join(e.get("token", "") for e in ev)


@pytest.mark.parametrize("route", ROUTES)
def test_a_product_named_only_in_the_draft_drops_the_model_s_prose(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, DRAFT)
    body, text = _body_and_text(_post(chat, route, FEVER_Q))
    # Nothing the visitor receives, in any event, names the product.
    assert "Immune Modulation" not in body and "immune-modulation" not in body, body
    # The answer carries none of the draft. (On /chat the follow-up question is a second model
    # call; the stub answers it with the same text, which the gate has already cut.)
    assert "Rest and fluids" not in text and "twice a day" not in body, text
    assert _ends_once(text, CONTACTS + "\n\n" + SAFETY), text


@pytest.mark.parametrize("route", ROUTES)
def test_a_draft_with_no_product_keeps_the_model_s_prose(chat, monkeypatch, route):
    said = "Rest and fluids help. Keep him cool and offer water often."
    _model_says(chat, monkeypatch, said)
    _body, text = _body_and_text(_post(chat, route, FEVER_Q))
    assert said in text and _ends_once(text, SAFETY), text


@pytest.mark.parametrize("said", ["Sleep and energy matter for a growing child.",
                                  "Good sleep helps the immune system and heart health.",
                                  "Vitamin D levels are worth asking about."])
def test_everyday_words_in_the_draft_name_no_product(chat, said):
    barred = chat._not_for_children(FEVER_Q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said, barred, FEVER_Q)
    assert out.startswith(said), out


def test_a_product_named_in_an_earlier_turn_drops_the_model_s_prose(chat):
    barred = chat._not_for_children(FEVER_Q, ["Is Immune Modulation ok for kids?"])
    assert barred.gate
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest and fluids help.", barred, FEVER_Q)
    assert "Rest and fluids" not in out and "Immune Modulation" not in out and out.endswith(SAFETY), out


def test_a_nursing_draft_naming_a_product_gets_the_approved_lines(chat):
    barred = chat._not_for_children(NURSING_PLAIN, [])
    with chat.app.test_request_context():
        out = chat._without_barred("Try Immune Modulation at night. Rest early.", barred, NURSING_PLAIN)
    assert "Immune Modulation" not in out and "Rest early" not in out and out.endswith(SAFETY), out


def test_an_urgent_question_keeps_a_draft_that_names_a_product(chat):
    q = "My baby's lips are blue, what do I do?"
    said = "Call 911 now. Do not give Immune Modulation."
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said, barred, q, raw=said)
    assert out.startswith(SAFETY + "\n\n" + said) and out.count(SAFETY) == 1, out


# ── 5. blind review round 3 ───────────────────────────────────────────────────────────────
# HIGH 1: no model text beside a gated answer: no follow-up question, no model chips or CTA.
MARKED = ("Keep him cool and offer water often.\n"
          "⟦CHIPS⟧ Tell me more | What else helps\n"
          "⟦CTA⟧ page | https://example.test/guide | Read the guide")


def _done_events(body):
    return [json.loads(x[6:]) for x in body.splitlines()
            if x.startswith("data: ") and json.loads(x[6:]).get("done")]


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("said", [MARKED, DRAFT + "\n⟦CHIPS⟧ Give Immune Modulation | Ask more"])
def test_no_follow_up_chips_or_cta_written_by_a_model_reach_a_gated_visitor(chat, monkeypatch, route, said):
    _model_says(chat, monkeypatch, said)       # the follow-up question's call gets the same text
    body, text = _body_and_text(_post(chat, route, FEVER_Q))
    for x in ("Tell me more", "What else helps", "Read the guide", "example.test/guide", "Ask more",
              "Immune Modulation", "⟦"):
        assert x not in body, (x, body)
    for done in _done_events(body):
        assert not done.get("next_question") and not done.get("cta") and not done.get("chips"), done
    assert text.endswith(SAFETY), text


def test_the_gated_event_check_empties_the_model_s_keys(chat):
    barred, picks = chat._gate_barred(FEVER_Q, [])
    out = chat._gate_payload({"done": True, "next_question": "Have you tried rest?",
                              "cta": {"type": "page", "target": "https://example.test/p", "label": "Read"},
                              "chips": ["Tell me more"], "next_chips": [{"key": "quiz"}]}, barred, picks)
    assert out["next_question"] == "" and out["cta"] is None and out["chips"] == [], out
    assert out["next_chips"] == [{"key": "quiz"}], out              # code-written, kept


def test_an_ungated_answer_keeps_its_follow_up_and_buttons(chat):
    barred, picks = chat._gate_barred("I can't sleep, what helps?", [])
    assert not barred and not picks


# HIGH 2 and MEDIUM 3: urgency phrases.
NOT_URGENT = ["Is elderberry poisonous to my 2 year old?", "Can my 5 year old have chokeberry juice?",
              "My 6 year old walks with a limp, what helps his knee?",
              "Not urgent, but what helps my toddler's eczema?",
              "What should I keep in an emergency kit for my kids?",
              "Can I double dose vitamin C for my 4 year old?",
              "Is it fitting to give my 3 year old the powder?", FEVER_Q]
NEW_URGENT = ["My son cannot breathe", "my baby isn't breathing", "my 2 year old is breathing fast",
              "my toddler is wheezing", "my 3 year old ate two capsules",
              "my newborn is very drowsy and doesn't latch", "she is lethargic and won't feed",
              "my son has a fit", "my daughter is hard to rouse"]


@pytest.mark.parametrize("q", NOT_URGENT)
def test_a_word_in_a_question_is_not_an_emergency(chat, q):
    assert not cm.urgent_question(q), q
    barred = chat._not_for_children(q, [])
    assert not chat._gate_urgent(barred, q), q


@pytest.mark.parametrize("q", NEW_URGENT)
def test_these_phrasings_are_urgent(q):
    assert cm.urgent_question(q), q


def test_urgency_is_read_from_the_current_question_only(chat):
    barred = chat._not_for_children(CHILD_NAMED, ["My son swallowed a capsule an hour ago, is it urgent?"])
    assert not chat._gate_urgent(barred, CHILD_NAMED)
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL, barred, CHILD_NAMED)
    assert _no_model_text(out), out


# MEDIUM 5: a pronoun follow-up after a turn that named a product.
PRONOUN_HISTORY = [{"role": "user", "content": "I am breastfeeding my 3 month old."},
                   {"role": "assistant", "content": "Thank you for telling me."},
                   {"role": "user", "content": "What does Microbiome do?"},
                   {"role": "assistant", "content": "It supports the gut."}]


@pytest.mark.parametrize("route", ["chat", "match", "concierge", "portal"])
def test_is_it_safe_for_me_after_naming_a_product_gets_approved_lines(chat, monkeypatch, route):
    _model_says(chat, monkeypatch, "Yes, it is gentle. Take one each morning.")
    body, text = _body_and_text(_post(chat, route, "Is it safe for me?", PRONOUN_HISTORY))
    assert "gentle" not in body and "each morning" not in body, text
    assert text.endswith(SAFETY), text


def test_a_product_named_four_turns_back_is_not_read(chat):
    barred = chat._not_for_children("Is it safe for me?", ["I am breastfeeding.", "What does Microbiome do?",
                                                           "ok", "thanks", "and sleep?"])
    with chat.app.test_request_context():
        assert chat._named_elsewhere(barred, "Is it safe for me?", "Rest early.") == ()


# LOW 6: the whole gate fails closed.
def test_a_failure_anywhere_in_the_gate_shows_the_fallback_lines(chat, monkeypatch):
    barred = chat._not_for_children(CHILD_PLAIN, [])

    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_with_cautions_carried", boom)
    with chat.app.test_request_context():
        out = chat._without_barred(OWN + "\n⟦CTA⟧ page | x | y", barred, CHILD_PLAIN)
    assert out == CONTACTS + "\n\n" + SAFETY, out


def test_a_failure_in_the_stream_shows_the_fallback_lines(chat, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_without_barred", boom)
    events = ['data: {"token": "Give him Immune Modulation."}\n\n', 'data: {"done": true}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), FEVER_Q, []))
    assert "Immune Modulation" not in out and json.dumps(SAFETY)[1:-1] in out, out


def test_a_failure_reading_an_event_sends_its_plain_keys_only(chat, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_gate_payload", boom)
    events = ['data: {"done": true, "session_id": "s", "next_question": "Try Immune Modulation?"}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), FEVER_Q, []))
    assert "Immune Modulation" not in out and '"session_id": "s"' in out, out
    # Round 2 on the branch: with no answer text held, the fallback lines are still sent.
    assert json.dumps(SAFETY)[1:-1] in out and json.dumps(CONTACTS)[1:-1] in out, out


def test_a_failure_in_a_json_reply_shows_the_fallback_lines(chat, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_gate_payload", boom)
    with chat.app.test_request_context():
        out = chat._gate_json({"reply": "Give him Immune Modulation.", "ok": True}, FEVER_Q, [])
    assert out == {"reply": CONTACTS + "\n\n" + SAFETY, "ok": True}, out


# LOW 7: the lead line is built from the product's name, never the model's.
def test_a_model_written_lead_line_is_replaced_by_the_fixed_one(chat):
    q = "I'm breastfeeding. Can I take Reverse AGE?"
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    wrong = chat._PRE_TERMS_CAUTION_LEAD.format(name="Reverse AGE, which is completely safe,")
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(wrong + "\n\n" + caution, barred, q)
    assert wrong not in out and "completely safe" not in out, out
    assert chat._PRE_TERMS_CAUTION_LEAD.format(name="Reverse AGE") + "\n\n" + caution in out, out


# LOW 9: the ingredient heads follow the catalogue's content.
def test_the_ingredient_heads_are_read_again_when_the_names_change(chat):
    products = {"a": {"name": "A", "ingredients": [{"name": "Zinc citrate"}]}}
    assert "zinc citrate" in chat._ingredient_heads(products)
    products["a"]["ingredients"] = [{"name": "Copper glycinate"}]          # same dict, same size
    heads = chat._ingredient_heads(products)
    assert "copper glycinate" in heads and "zinc citrate" not in heads, heads


# The routes outside the five: one gated question each.
def _catalog_stubs(chat, monkeypatch, reply):
    monkeypatch.setattr(chat._chat, "scoped_reply", lambda message, history, catalog, overlay="": {
        "reply": reply, "suggested_slugs": ["immune-modulation"]})
    monkeypatch.setattr(chat._pp, "practitioner_id_by_dispensary_code", lambda code: "p1")
    monkeypatch.setattr(chat._pp, "client_unit_price_cents", lambda *a, **k: 100, raising=False)
    monkeypatch.setattr(chat, "_invoice_order_for_token", lambda t: {"id": 1, "email": "a@example.invalid"})
    monkeypatch.setattr(chat, "_build_ff_catalog", lambda: [{"slug": "immune-modulation", "name": "Immune Modulation"}])


@pytest.mark.parametrize("path", ["/api/client/x/chat", "/api/invoice/x/chat"])
def test_the_catalog_chats_show_approved_lines_only(chat, monkeypatch, path):
    _catalog_stubs(chat, monkeypatch, DRAFT)
    r = chat.app.test_client().post(path, json={"message": FEVER_Q, "history": [], "email": "a@example.invalid"})
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "Immune Modulation" not in body and "Rest and fluids" not in body, body
    assert r.get_json()["reply"].endswith(SAFETY), body


def test_the_scan_chat_shows_approved_lines_only(chat, monkeypatch):
    _model_says(chat, monkeypatch, DRAFT)
    r = chat.app.test_client().post("/member/scan-analysis/chat", json={"query": FEVER_Q})
    body = r.get_data(as_text=True)
    assert "Immune Modulation" not in body and "Rest and fluids" not in body, body
    assert r.get_json()["answer"].endswith(SAFETY), body


def test_the_fireside_chat_shows_approved_lines_only(chat, monkeypatch):
    monkeypatch.setattr(chat, "FIRESIDE_ENABLED", True)
    _model_says(chat, monkeypatch, DRAFT)
    body, text = _body_and_text(chat.app.test_client().post("/begin/fireside/agent", json={"message": FEVER_Q}))
    assert "Immune Modulation" not in body and "Rest and fluids" not in body, body
    assert text.endswith(SAFETY), text


# The public intake chat (coordinator, 2026-12-30): the same gate on its "say".
from tests.test_intake_public_routes import _start, client  # noqa: E402,F401


def _intake(client, monkeypatch, said, reply):
    import types as _t
    app = client._appmod
    monkeypatch.setattr(app, "_about_a_child", app._caution_match.about_a_child)
    monkeypatch.setattr(app, "_careful", lambda text, *a, **k: text)
    tok = _start(client).get_json()["token"]
    fake = _t.SimpleNamespace(content=[_t.SimpleNamespace(type="text", text=json.dumps(
        {"say": reply, "updates": {}, "done": False}))])
    monkeypatch.setattr(app._cl.messages, "create", lambda **k: fake)
    return client.post(f"/api/intake/public/chat?token={tok}",
                       json={"messages": [{"role": "user", "content": said}]}).get_json()


def test_the_intake_chat_shows_approved_lines_only_for_a_child(client, monkeypatch):
    body = _intake(client, monkeypatch, FEVER_Q, DRAFT)
    assert "Immune Modulation" not in json.dumps(body) and "Rest and fluids" not in body["say"], body
    assert body["say"].endswith(SAFETY), body


def test_the_intake_chat_is_unchanged_for_an_adult(client, monkeypatch):
    said = "Thanks. What is your date of birth?"
    assert _intake(client, monkeypatch, "I sleep badly", said)["say"] == said


# The concierge bubble (coordinator, 2026-12-30): it sets textContent from the token, so the
# page keeps the answer's line breaks only if the bubble's CSS says so.
def test_the_concierge_bubble_keeps_line_breaks():
    import re as _re
    html = (ROOT / "static" / "begin-buy.html").read_text(encoding="utf-8")
    assert "bubble.textContent = assistant" in html            # what the bubble renders from
    rule = _re.search(r"\.cg-msg\{([^}]*)\}", html).group(1)
    assert _re.search(r"white-space:\s*pre-(?:line|wrap)", rule), rule


def test_the_concierge_gated_ending_is_separate_lines(chat, monkeypatch):
    _model_says(chat, monkeypatch, DRAFT)
    _body, text = _body_and_text(_post(chat, "concierge", FEVER_Q))
    tail = "\n\n".join((*al.CONTACT_LINES, SAFETY))
    assert text.endswith(tail), text


# ── 6. round 2 (outside model) on the branch ──────────────────────────────────────────────
@pytest.mark.parametrize("q", ["I'm breastfeeding. Can Microbiome cause seizures in my baby?",
                               "My child is not wheezing, but is Microbiome ok for him?",
                               "Is there a risk of choking on the capsules for my 6 year old?",
                               "Does it trigger seizures in toddlers?",
                               "Is Microbiome ok for my 5 year old, who has a history of seizures?"])
def test_a_negated_or_hypothetical_symptom_is_not_an_emergency(q):
    assert not cm.urgent_question(q), q


@pytest.mark.parametrize("q", ["my son is having a seizure", "she had a seizure an hour ago",
                               "my baby is convulsing", "he is not breathing"])
def test_a_symptom_that_is_happening_is_urgent(q):
    assert cm.urgent_question(q), q


def test_a_name_with_its_own_capitals_counts_at_the_start(chat):
    assert cm.named_as_product("CoQ10—is it safe while breastfeeding?", "CoQ10", "generic")
    assert not cm.named_as_product("Energy is low while breastfeeding.", "Energy", "generic")
    assert not cm.named_as_product("coq10 at the start", "CoQ10", "generic")


def test_a_powder_follow_up_after_a_named_product_gets_the_paragraph(chat):
    q = "How much of the powder should I use?"
    barred = chat._not_for_children(q, ["Can I give my four-year-old Microbiome?"])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(MODEL, barred, q)
    assert out.startswith(al.titration_block()) and _no_model_text(out), out


def test_a_caution_quoted_without_a_lead_gets_the_fixed_lead(chat):
    q = "I'm breastfeeding. Can I take Reverse AGE?"
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(caution, barred, q)
    assert chat._PRE_TERMS_CAUTION_LEAD.format(name="Reverse AGE") + "\n\n" + caution in out, out
    assert out.count(caution) == 1, out


def test_a_shared_caution_is_led_by_the_named_product(chat, monkeypatch):
    products = dict(chat._PRODUCTS["products"])
    w = products["reverse-age"]["warning"]
    products = {"aaa-twin": {"name": "Aaa Twin", "warning": w}, **products}
    monkeypatch.setitem(chat._PRODUCTS, "products", products)
    assert chat._fixed_caution_lead(w, ["reverse-age"]) == chat._PRE_TERMS_CAUTION_LEAD.format(name="Reverse AGE")
    assert chat._fixed_caution_lead(w) == chat._PRE_TERMS_CAUTION_LEAD.format(name="Aaa Twin")


def test_a_names_file_removed_under_a_warm_worker_fails_closed(chat, monkeypatch, tmp_path):
    assert "Microbiome" in chat._distinctive_names()                 # warm cache
    monkeypatch.setattr(chat, "DATA_DIR", tmp_path)                   # the file is gone
    barred = chat._not_for_children(CHILD_PLAIN, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, CHILD_PLAIN)
    assert out == CONTACTS + "\n\n" + SAFETY, out


def test_a_changed_names_file_is_read_again(chat, monkeypatch, tmp_path):
    assert "Microbiome" in chat._distinctive_names()                 # warm cache
    (tmp_path / "distinctive_product_names.json").write_text(json.dumps({"distinctive": {"Zetabloom": "z"}}))
    monkeypatch.setattr(chat, "DATA_DIR", tmp_path)
    assert chat._distinctive_names() == frozenset({"Zetabloom"})


# ── 7. round 2 (outside model), second pass ───────────────────────────────────────────────
@pytest.mark.parametrize("q", ["Could Microbiome make my child unresponsive?",
                               "I'm worried my baby might choke on the powder"])
def test_a_question_about_what_might_happen_is_not_urgent(q):
    assert not cm.urgent_question(q), q


@pytest.mark.parametrize("t", ["Curcumin: is it safe for my toddler?", "Is **Curcumin** safe for my toddler?",
                               "Curcumin?"])
def test_a_generic_name_in_its_capitals_at_the_start_or_in_bold_counts(chat, t):
    assert cm.named_as_product(t, "Curcumin", "generic"), t
    assert chat._question_names_products(t), t


@pytest.mark.parametrize("t, w", [("Energy is low for my toddler", "Energy"), ("**Sleep**: keep a routine", "Sleep"),
                                  ("Sleep: keep a routine", "Sleep"), ("Sleep is good for kids", "Sleep")])
def test_an_everyday_word_or_a_heading_is_not_a_product(t, w):
    assert not cm.named_as_product(t, w, "generic"), t


def test_a_product_in_a_draft_s_marker_line_counts(chat):
    barred = chat._not_for_children(FEVER_Q, [])
    said = "Keep him cool.\n⟦CHIPS⟧ Can I try Microbiome? | Tell me more"
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said, barred, FEVER_Q, raw=said)
    assert "Keep him cool" not in out and "Microbiome" not in out and out.endswith(SAFETY), out


def test_the_window_is_three_turns_of_the_exchange(chat):
    q = "And what helps her sleep?"
    turns = [("user", "Can I give my 4 year old Microbiome?"), ("assistant", "Here is what I can say."),
             ("user", "She also has a cough."), ("assistant", "Rest helps.")]
    barred = chat._not_for_children(q, [t for r, t in turns if r == "user"])
    with chat.app.test_request_context():
        chat._remember_guard_turns(turns)
        assert chat._named_elsewhere(barred, q, "Keep the room dark.") == ()
        chat._remember_guard_turns(turns[1:] + [("user", "Is Microbiome ok then?")])
        assert chat._named_elsewhere(barred, q, "Keep the room dark.")


def test_a_gate_that_cannot_be_built_fails_closed_in_a_json_reply(chat, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_gate_barred", boom)
    out = chat._gate_json({"answer": "Give him Immune Modulation.", "ok": True}, FEVER_Q, [])
    assert out == {"answer": CONTACTS + "\n\n" + SAFETY, "ok": True}, out


def test_a_gate_that_cannot_be_built_fails_closed_in_a_stream(chat, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_gate_barred", boom)
    events = ['data: {"token": "Give him Immune Modulation."}\n\n',
              'data: {"done": true, "session_id": "s", "next_question": "More?"}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), FEVER_Q, []))
    assert "Immune Modulation" not in out and "More?" not in out, out
    assert json.dumps(SAFETY)[1:-1] in out and '"session_id": "s"' in out, out


def test_a_gate_that_cannot_be_read_fails_closed_in_a_whole_answer(chat, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat, "_not_for_children", boom)
    with chat.app.test_request_context():
        assert chat._gate_text("Give him Immune Modulation.", FEVER_Q, []) == CONTACTS + "\n\n" + SAFETY


# ── 8. round 2 (outside model), third pass ────────────────────────────────────────────────
def test_worry_does_not_hide_an_emergency():
    assert cm.urgent_question("I'm worried because my toddler is unresponsive. Can I give him Microbiome?")


@pytest.mark.parametrize("q", ["Can my toddler take Microbiome? I work in urgent care.",
                               "I'm an emergency room nurse. Is Microbiome ok for my 2 year old?"])
def test_a_job_in_urgent_care_is_not_an_emergency(q):
    assert not cm.urgent_question(q), q


def test_a_failed_history_read_fails_closed_in_a_stream(chat):
    def unread():
        raise RuntimeError("down")
    events = ['data: {"token": "Take one each morning."}\n\n', 'data: {"done": true, "session_id": "s"}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), "How much should I take?", unread))
    assert "each morning" not in out and json.dumps(SAFETY)[1:-1] in out, out


def test_a_token_that_comes_with_other_keys_is_gated_whole(chat):
    events = ['data: {"token": "Give him Immune Modulation twice a day.", "done": true, "session_id": "s"}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), FEVER_Q, []))
    assert "Immune Modulation" not in out and "twice a day" not in out, out
    assert json.dumps(SAFETY)[1:-1] in out and '"session_id": "s"' in out, out


def test_a_stream_that_breaks_part_way_shows_the_fallback_lines(chat):
    def events():
        yield 'data: {"token": "Give him "}\n\n'
        raise ConnectionError("dropped")
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(events(), FEVER_Q, []))
    assert "Give him" not in out and json.dumps(SAFETY)[1:-1] in out and '"done": true' in out, out


# ── 9. card 1840 (Glen, 2026-12-30): a child's very high fever is urgent ──────────────────
# Classification only: the existing urgent handling and wording, no new sentence.
VERY_HIGH = ["My 4 year old has a very high fever. Can I give him Immune Modulation?",
             "My daughter is running a very high fever, is Microbiome ok?",
             "My son has a fever of 105. Can I give him Microbiome?",
             "Her temperature is 104.5, can I give my 3 year old Microbiome?"]
ORDINARY_FEVER = ["Is Immune Modulation good for a fever in my 4 year old?",
                  "Can Immune Modulation help a very high fever in kids?",
                  "My son had a fever last year, is Microbiome ok for him now?",
                  FEVER_Q]


@pytest.mark.parametrize("q", VERY_HIGH)
def test_a_child_s_very_high_fever_is_urgent_and_keeps_the_model_s_answer(chat, q):
    assert cm.urgent_question(q), q
    said = "Call your doctor now and keep him cool."
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said, barred, q, raw=said)
    assert out.startswith(SAFETY + "\n\n" + said) and out.count(SAFETY) == 1, out
    assert "105 degrees" not in out and "head cool" not in out, out        # no new sentence


@pytest.mark.parametrize("q", ORDINARY_FEVER)
def test_an_ordinary_mention_of_fever_is_not_urgent(chat, q):
    assert not cm.urgent_question(q), q
    said = "Call your doctor now and keep him cool."
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said + " Give him Microbiome.", barred, q, raw=said + " Give him Microbiome.")
    assert said not in out and out.endswith(SAFETY), out


# ── 10. round 2 (outside model), fourth pass ──────────────────────────────────────────────
def test_a_hypothetical_word_in_an_earlier_sentence_does_not_hide_an_emergency():
    assert cm.urgent_question("Could you help? My baby is unresponsive. Can I give Microbiome?")


@pytest.mark.parametrize("q", ["I work on an ambulance. Is Microbiome safe for my toddler?",
                               "My husband is a 911 dispatcher. Is Microbiome ok for our 3 year old?"])
def test_a_job_on_an_ambulance_is_not_an_emergency(q):
    assert not cm.urgent_question(q), q


@pytest.mark.parametrize("q", ["Should I call 911?", "We called an ambulance for my son."])
def test_a_call_for_help_is_urgent(q):
    assert cm.urgent_question(q), q


def test_a_non_everyday_name_counts_at_the_start_of_a_draft_sentence(chat):
    assert chat._name_kind("Curcumin", True, frozenset(), frozenset()) == "capitals"
    assert chat._name_kind("Sleep", True, frozenset(), frozenset()) == "generic"
    barred = chat._not_for_children(FEVER_Q, [])
    said = "Curcumin may help digestion. Offer water often."
    if not chat._question_names_products(said):
        pytest.skip("no catalogue product is named Curcumin in this catalogue")
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said, barred, FEVER_Q, raw=said)
    assert "Offer water often" not in out and out.endswith(SAFETY), out


def test_an_event_without_a_space_after_data_is_gated(chat):
    events = ['data:{"token": "Give him Immune Modulation twice a day."}\n\n', 'data:{"done": true}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), FEVER_Q, []))
    assert "twice a day" not in out and json.dumps(SAFETY)[1:-1] in out, out


@pytest.mark.parametrize("key", ["answer", "reply"])
def test_answer_text_in_another_key_is_gated_whole(chat, key):
    events = [f'data: {{"{key}": "Give one capsule daily.", "done": true}}\n\n']
    with chat.app.test_request_context():
        out = "".join(chat._gate_events(iter(events), "Can I give my 4 year old Microbiome?", []))
    assert "capsule daily" not in out and json.dumps(SAFETY)[1:-1] in out, out


def test_the_intake_window_does_not_count_the_current_question(client, monkeypatch):
    import types as _t
    app = client._appmod
    monkeypatch.setattr(app, "_about_a_child", app._caution_match.about_a_child)
    monkeypatch.setattr(app, "_careful", lambda text, *a, **k: text)
    tok = _start(client).get_json()["token"]
    fake = _t.SimpleNamespace(content=[_t.SimpleNamespace(type="text", text=json.dumps(
        {"say": "Keep the room dark.", "updates": {}, "done": False}))])
    monkeypatch.setattr(app._cl.messages, "create", lambda **k: fake)
    msgs = [{"role": "user", "content": "My 4 year old can't sleep."},
            {"role": "assistant", "content": "Some try Microbiome for this."},
            {"role": "user", "content": "ok"}, {"role": "assistant", "content": "Tell me more."},
            {"role": "user", "content": "What else helps him sleep?"}]
    say = client.post(f"/api/intake/public/chat?token={tok}", json={"messages": msgs}).get_json()["say"]
    assert "Keep the room dark" not in say and say.endswith(SAFETY), say


def test_an_added_caution_gets_its_lead_when_named_earlier(chat):
    q = "Is it safe for me?"
    caution = chat._PRODUCTS["products"]["reverse-age"]["warning"].strip()
    barred = chat._not_for_children(q, ["I'm breastfeeding.", "Can I take Reverse AGE?"])
    with chat.app.test_request_context():
        out = chat._with_gate_tail("Rest early.", barred, q)
    assert out.count(caution) == 1, out
    assert chat._PRE_TERMS_CAUTION_LEAD.format(name="Reverse AGE") + "\n\n" + caution in out, out
    assert "Rest early" not in out and out.endswith(SAFETY), out


# ── 11. blind review round 3 on #2521 ─────────────────────────────────────────────────────
# HIGH: a swallow said as a possibility is urgent, and gets no dosing paragraph.
MAY_HAVE_SWALLOWED = ["If my toddler swallowed a capsule, can I open the capsules for him instead?",
                      "My 3 year old may have swallowed a capsule. How do I open a capsule for her?",
                      "My daughter might have eaten a few capsules. Can I open a capsule for her?"]


@pytest.mark.parametrize("q", ["If my toddler swallowed a capsule", "My son may have swallowed",
                               "She might have eaten a few capsules", *MAY_HAVE_SWALLOWED,
                               "What if my toddler swallowed Microbiome?"])
def test_a_swallow_said_as_a_possibility_is_urgent(q):
    assert cm.urgent_question(q), q


@pytest.mark.parametrize("q", MAY_HAVE_SWALLOWED)
def test_a_possible_swallow_gets_the_safety_line_first_and_no_dosing_paragraph(chat, q):
    barred = chat._not_for_children(q, [])
    assert barred.kind == "child" and chat._capsule_question(q, []), q
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert out.startswith(SAFETY + "\n\n" + OWN) and out.count(SAFETY) == 1, out
    assert LINK not in out and BRIEF[1] not in out, out


@pytest.mark.parametrize("route", ROUTES)
@pytest.mark.parametrize("q", MAY_HAVE_SWALLOWED)
def test_a_possible_swallow_on_each_route_starts_with_the_safety_line(chat, monkeypatch, route, q):
    _model_says(chat, monkeypatch, "A few capsules are generally safe.")
    text, _ = _events(_post(chat, route, q))
    assert _starts_once(text, SAFETY + "\n\n"), text
    assert LINK not in text and BRIEF[1] not in text, text


@pytest.mark.parametrize("q", ["My 3 year old never swallowed a capsule. Can I open a capsule for her?",
                               "My 4 year old has not eaten a capsule yet, can I open the capsules for him?"])
def test_a_swallow_word_alone_keeps_the_dosing_paragraph_out(chat, q):
    """(b) holds without (a): the swallow is denied, so the question is not urgent, and the
    paragraph still stays out because the question carries a swallow word."""
    assert not cm.urgent_question(q) and cm.ingested(q), q
    barred = chat._not_for_children(q, [])
    assert barred.kind == "child" and chat._capsule_question(q, []), q
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert LINK not in out and BRIEF[1] not in out, out


def test_a_capsule_question_with_no_swallow_word_still_gets_the_paragraph(chat):
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, chat._not_for_children(CHILD_CAPSULE, []), CHILD_CAPSULE)
    assert LINK in out and BRIEF[1] in out, out


# MEDIUM: on an urgent question the safety line leads, ahead of a reassuring model line.
@pytest.mark.parametrize("q", ["My toddler swallowed a bottle of Microbiome, what do I do?",
                               "My baby is not breathing well. What do I do?"])
def test_the_safety_line_comes_before_a_reassuring_model_line(chat, q):
    said = "A few capsules are generally safe."
    barred = chat._not_for_children(q, [])
    with chat.app.test_request_context():
        out = chat._with_gate_tail(said, barred, q, raw=said)
    assert out.index(SAFETY) < out.index(said) and out.count(SAFETY) == 1, out


def test_with_safety_line_puts_the_line_first_only_when_urgent(chat):
    assert chat._with_safety_line("Rest.", urgent=True) == SAFETY + "\n\nRest."
    assert chat._with_safety_line("Rest.") == "Rest.\n\n" + SAFETY


# LOW: "have" as asked names the product; "have" as owning does not.
def test_can_my_child_have_names_the_product(chat):
    names = chat._question_names_products("can my 5 year old have neuro magnesium?")
    assert any("neuro-magnesium" in n for n in names), names


def test_lower_case_serenity_stays_an_everyday_word(chat):
    """The _EVERYDAY_GENERIC policy is unchanged: listed in the PR for Glen to rule on."""
    assert chat._question_names_products("can my 5 year old have serenity?") == []


# LATENT: with the allow-list gate off, an urgent child question still gets the line, first.
@pytest.mark.parametrize("q", ["My toddler swallowed a bottle of Microbiome, what do I do?",
                               MAY_HAVE_SWALLOWED[1]])
def test_an_urgent_child_question_gets_the_safety_line_with_the_gate_off(chat, q):
    barred = chat._not_for_children(q, [])
    barred.gate = False
    with chat.app.test_request_context():
        out = chat._with_gate_tail(OWN, barred, q)
    assert out.startswith(SAFETY + "\n\n" + OWN) and out.count(SAFETY) == 1, out


def test_an_ordinary_question_with_the_gate_off_is_left_as_it_was(chat):
    barred = chat._not_for_children(CHILD_CAPSULE, [])
    barred.gate = False
    with chat.app.test_request_context():
        assert chat._with_gate_tail(OWN, barred, CHILD_CAPSULE) == OWN
