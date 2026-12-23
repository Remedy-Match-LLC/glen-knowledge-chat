"""Card #1504 (Glen approved 2026-12-23): Nerve Pulse's warning opens with marketing's v5 text,
word for word from marketing/04 Copy/nerve-pulse-ssri-2026-12-23/change.md, in its order.
Everything from "Do not use if you are pregnant or breastfeeding" is unchanged."""
import json
import os

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
PARAS = [
    "This formula contains St. John's wort.",
    "Do not take this formula if you take an antidepressant, including one prescribed for pain, sleep, anxiety or quitting smoking. St. John's wort together with an antidepressant can cause serotonin syndrome, which can be dangerous. This includes an antidepressant you stopped in the past five weeks, because some stay active that long.",
    "Do not take it with triptans, tramadol, dextromethorphan, 5-HTP or other serotonin-raising products either. If you are not sure about a product, ask your pharmacist.",
    "If you have already taken this formula with any of these, stop this formula now. If you feel agitated, confused, shaky, sweaty or feverish, or have muscle twitching or stiffness, or a racing heart, get emergency help.",
    "If you take an antidepressant, do not stop or change it to make room for this formula. Any change to what you were prescribed is for you and your prescribing doctor to decide together.",
    "St. John's wort also makes many other medicines work less well. These include birth control pills, blood thinners such as warfarin, apixaban, rivaroxaban and dabigatran, and HIV and transplant medicines. Do not use it with these or other prescription medicines unless your prescribing doctor approves. That exception never applies to antidepressants or the serotonin-raising products above.",
    "If you already take this formula with one of these other medicines, ask your prescriber before stopping it, because stopping can raise the medicine's level too high. Its effect on other medicines can last about two weeks after you stop it, so tell any prescriber you have taken it.",
    "If you also take an antidepressant, stop this formula now anyway. Then tell the prescriber of your other medicine today, because its level may rise.",
]

# The retained part, frozen from the live warning before card #1504. Not one byte may change.
TAIL = "Do not use if you are pregnant or breastfeeding. Consult your health professional before use if you take memory medicines such as donepezil, rivastigmine or galantamine, prescription eye drops for eye pressure, or beta-blockers. Also consult first if you have a slow heart rate, asthma, seizures, a stomach ulcer, or a bowel or urinary blockage. R-lipoate may lower blood sugar. Consult first if you have diabetes or episodes of low blood sugar, or take diabetes medicines. If you feel shaky, sweaty or confused, stop use. If you are alert and can swallow, take something sugary. Seek medical help if symptoms persist or return. Get emergency help for fainting, a seizure or severe confusion. St. John's wort may trigger mania in some people. Consult first if you have bipolar disorder or a history of mania. Stop use and seek medical advice if your mood becomes unusually high or irritable, or you need much less sleep than usual. St. John's wort may increase sensitivity to sunlight. Stop 2 weeks before planned surgery. Keep out of reach of children."


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_the_warning_opens_with_the_approved_text_in_order(name):
    d = json.load(open(os.path.join(ROOT, "data", name)))
    w = d.get("products", d)["nerve-pulse"]["warning"]
    assert w == "\n\n".join(PARAS) + "\n\n" + TAIL
    assert "interacts with many medicines" not in w and "unless your physician approves" not in w
    assert w.count("That exception never applies to antidepressants or the serotonin-raising products above.") == 1


@pytest.mark.parametrize("q", ["I take warfarin", "I'm on Eliquis", "I take a blood thinner",
                               "I take Zoloft", "I'm on an antidepressant", "I take sertraline"])
def test_a_stated_medicine_still_holds_the_dose_back(q):
    """Review: the blood thinners moved into a "These include" sentence, and the dose check
    read only "do not use" sentences. A visitor on one must still get the caution, no dose."""
    import app
    w = app._PRODUCTS["products"]["nerve-pulse"]["warning"]
    assert app._stated_do_not_use(w, q)


@pytest.mark.parametrize("q", ["I'm tired", "I take vitamin D", "what helps nerve pain?"])
def test_an_unrelated_message_does_not(q):
    import app
    assert not app._stated_do_not_use(app._PRODUCTS["products"]["nerve-pulse"]["warning"], q)



@pytest.mark.parametrize("warning,q,held", [
    # A dose limit is not a do-not-use sentence, and "these capsules" is not the medicine.
    ("Consult your doctor if taking antidepressants; do not take more than the recommended dose.", "I take sertraline", False),
    ("Ask your doctor about use alongside antidepressants. Do not take more than two of these capsules daily.", "I take Zoloft", False),
    # A warning that names the drug, not the class.
    ("Do not take this formula with sertraline.", "I take sertraline", True),
    ("Do not use it with Zoloft or other SSRIs.", "I'm on an SSRI", True),
])
def test_review_cases_on_other_warnings(warning, q, held):
    import app
    assert app._stated_do_not_use(warning, q) is held
