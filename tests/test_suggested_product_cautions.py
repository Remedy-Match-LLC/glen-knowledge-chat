"""A suggested product's own caution follows the answer when the visitor mentions a child, a
pregnancy or a device it names (card #1297, 2026-12-16)."""
import json
import pathlib

import pytest

import app
from dashboard.doctor_line import CAREGIVER, THEIR_SENTENCE as SENTENCE   # a son: card #1506
# PUMP is a child on insulin: card #1297's sentence, then Glen's caregiver line (cards #1430, #1457).
DOCTOR = SENTENCE + "\n\n" + CAREGIVER
PRESCRIBER = CAREGIVER

P = json.loads((pathlib.Path(app.__file__).parent / "data/products.json").read_text())["products"]
PUMP = "my son wears an insulin pump and sleeps badly. what helps?"
LIVE = ("[Brain Cleanse](https://myhealingoasis.com/begin/product/brain-cleanse) at bedtime. "
        "[Sleep Syntropy](https://myhealingoasis.com/begin/product/sleep-syntropy) can help him fall back to sleep.")


def tail(q, a):
    return app._closing_lines(q, a)


def test_the_live_answer_gets_both_cautions_then_the_doctor_sentence():
    t = tail(PUMP, LIVE)
    b, s = P["brain-cleanse"]["warning"], P["sleep-syntropy"]["warning"]
    assert t.count(b) == 1 and t.count(s) == 1 and t.index(b) < t.index(s) < t.index(SENTENCE) < t.index(PRESCRIBER)
    assert "The caution on the product page for Brain Cleanse is:" in t
    assert t.endswith(DOCTOR)


def test_a_caution_already_given_is_not_repeated_and_its_other_names_suggest_nothing():
    a = "The caution is:\n\n" + P["brain-cleanse"]["warning"]
    assert tail(PUMP, a) == "\n\n" + DOCTOR


@pytest.mark.parametrize("q,a,slug,shown", [
    ("14 weeks pregnant, what helps sleep?", "Brain Cleanse at bedtime.", "brain-cleanse", True),
    ("What helps sleep?", "Brain Cleanse at bedtime.", "brain-cleanse", False),
    ("I take warfarin, what helps sleep?", "Brain Cleanse at bedtime.", "brain-cleanse", True),
    ("my son is 40 and sleeps badly", "Brain Cleanse at bedtime.", "brain-cleanse", False),
    ("I'm pregnant and tired", "Longevity comes from good habits.", "longevity", False),
    ("I'm pregnant and tired", "Try [it](/begin/buy/longevity).", "longevity", True),
    ("I'm pregnant and tired", "Try Longevity.", "longevity", True),
    ("I'm pregnant and tired", "## Build Longevity\n\nRest.", "longevity", False),
    ("I'm pregnant and tired", "Sustain your energy with rest.", "sustain", False),
    ("14 weeks pregnant, what helps sleep?", "Try brain cleanse at bedtime.", "brain-cleanse", True),
    ("I'm pregnant", "Longevity: take one daily.", "longevity", True),
    ("I'm pregnant", "Longevity would be my recommendation.", "longevity", True),
    ("I'm pregnant", "I recommend longevity.", "longevity", True),
    ("I'm pregnant", "Longevity is my first choice.", "longevity", True),
    ("I'm pregnant", "Try **longevity**.", "longevity", True),
    ("I'm pregnant", "Rest well\nLongevity comes from good habits.", "longevity", False),
    ("I'm pregnant", "- **Longevity** one a day", "longevity", True),
    ("I'm pregnant", "Take _Brain Cleanse_ at night.", "brain-cleanse", True),
    ("I'm pregnant", "Take Brain-Cleanse at night.", "brain-cleanse", True),
    ("I'm pregnant", "[Rescue](https://remedymatch.com/remedies/syntropy/232-rescue)", "rescue", True),
    ("my son is 9", "The Sleep Bundle may help.", "brain-cleanse", True),
    ("my son is 9", "The Sleep Bundle may help.", "sleep-syntropy", True),
    ("my boy can't sleep", "Brain Cleanse at bedtime.", "brain-cleanse", True),
    ("I'm pregnant, what helps focus?", "The Nous Energy (book) explains it.", "nous-energy", False),
    ("is it ok for my toddler?", "Nerve Pulse may help.", "nerve-pulse", False),
    ("I'm pregnant", "Try [it](/begin/product/b17-syntropy).", "b17-syntropy", True),
    ("my daughter is 9", "Moisturize [here](/begin/product/moisturize).", "moisturize", True),
    ("I have a pacemaker, what helps sleep?", "Brain Cleanse at bedtime.", "brain-cleanse", False),
    ("I wear an insulin pump, what helps sleep?", "Brain Cleanse at bedtime.", "brain-cleanse", True),
])
def test_when_it_shows(q, a, slug, shown):
    assert (P[slug]["warning"] in tail(q, a)) is shown


def test_a_failure_never_breaks_the_answer(monkeypatch):
    monkeypatch.setattr(app, "_suggested_product_slugs", lambda a: 1 / 0)
    assert tail(PUMP, LIVE) == "\n\n" + DOCTOR


def test_what_was_said_earlier_counts_and_a_shown_caution_is_not_repeated():
    said = ["my son wears an insulin pump", "he sleeps badly"]
    w = P["brain-cleanse"]["warning"]
    q, a = "which product should he take at bedtime?", "Brain Cleanse at bedtime."
    assert w in app._closing_lines(q, a, said)
    assert w not in app._closing_lines(q, a, said, "Try it.\n\n" + w)
    assert w not in app._closing_lines(q, a, ["I sleep badly"])


def test_a_caution_that_names_the_pump():
    from dashboard.doctor_line import caution_touched
    assert caution_touched("I wear an insulin pump", "Do not use with an insulin pump.")
    assert not caution_touched("my toddler", "Keep out of reach of children.")


def test_the_buttons_of_a_catalog_chat_count():
    r = app._with_closing_lines({"reply": "One at bedtime.", "suggested_slugs": ["brain-cleanse"]}, "14 weeks pregnant", [])
    assert P["brain-cleanse"]["warning"] in r["reply"]
    r = app._with_closing_lines({"reply": "", "suggested_slugs": ["brain-cleanse"]}, "14 weeks pregnant", [])
    assert P["brain-cleanse"]["warning"] in r["reply"]


def test_every_bundle_brings_the_pregnancy_cautions_of_what_it_holds():
    for slug, p in P.items():
        if p.get("bundle") and not p.get("inactive"):
            t = tail("I'm pregnant", f"Try [it](/begin/product/{slug}).")
            for c in p.get("bundle_component_slugs") or []:
                w = (P.get(c["slug"] if isinstance(c, dict) else c) or {}).get("warning") or ""
                if "pregnan" in w.lower():
                    assert w in t, (slug, c)
