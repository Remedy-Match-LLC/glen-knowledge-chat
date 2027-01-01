"""Every product whose formula carries vinpocetine gets a pregnancy line on its page and in chat.

The FDA advised on 3 June 2019 "pregnant women and women who could become pregnant not to
take vinpocetine". Glen said yes on 28 October to a line on every such page, approved the
wording on 30 October (formulation tab) and the write the same day (platform tab). Spec:
production/05 Formulations/_store-updates/2026-10-28-vinpocetine-pregnancy-caution.md.
"""
import json
import os
import shutil

import pytest

import app
from tests.card_1453_warnings import WARNINGS as CARD_1453

ROOT = os.path.join(os.path.dirname(__file__), "..")
LINE = ("This formula contains vinpocetine, so do not use it if you are pregnant or could "
        "become pregnant.")
SOLO = "Do not use vinpocetine if you are pregnant or could become pregnant."
# Brain Boost left the list: its July 2026 label has no vinpocetine, and no older bottle is
# for sale (Glen, 30 October, "no"; spec 2026-10-30-brain-boost-one-record).
OWN_ROW = ["bioavailability-blend", "bioavailability-blend-powder",
           "iron-out", "iron-syntropy", "longevity", "melatonin-max",
           "migrafree", "muscle-mass", "one-step", "seaamino-syntropy", "stone-solvent",
           "sustain", "vagus-nerve-support"]
BLEND_ROW = ["acetaldehyde-detox", "apoptogenesis", "appestat", "blood-cleanse",
             "c15-syntropy", "c15-syntropy-pentadecanoic-acid", "curcu-guard", "dht-blocker",
             "lens-zyme", "magnesium-syntropy", "mitochondrial-biogenesis", "night-vision",
             "rescue", "rescue-phytochromotherapy", "rise--shine",
             "thermogenesis", "three-treasures", "tmg-syntropy-powder", "vein-support",
             "vital-energy-be", "vitamin-c-syntropy"]
# Nerve Pulse left the list: its "description" was Nerve Repair's copy, and run 140 has no
# Bioavailability Blend (Glen "yes" 2026-11-26, platform tab: match the store page).
DESCRIPTION_ONLY = ["nerve-repair"]
# Their earlier warning stays first, then one space and the line.
# Iron Out's "Take up to 4 capsules a day." left its warning, so it carries the line alone:
# the directions carry the dose (Glen "yes", 2026-11-01, platform tab).
# Card #1288, 2026-12-16: eight more, whose bottles hold the Bioavailability Blend. Four had
# no warning; four had one, and the line follows it.
CARD_1288_NEW = ["spleen-support", "nous-energy", "macular-wellness-crocin", "immune-intelligence-powder"]
APPENDED = {"sleep-syntropy": None, "vitality": None, "spike-shield": None, "vitreous-vitality": None,
            "stress-release": None}
# Sentences added after the appended vinpocetine line. Sleep Syntropy: 5-HTP, cards 1302 and
# 1303, held by tests/test_5htp_warnings_cards_1302_1303.py.
from tests.test_5htp_warnings_cards_1302_1303 import FIVE_HTP, FIVE_HTP_SLEEP  # noqa: E402
AFTER_LINE = {"sleep-syntropy": FIVE_HTP + " " + FIVE_HTP_SLEEP}
# Vagus Nerve Support: the same 5-HTP sentence follows its line (cards 1661 and 1665),
# held by tests/test_vagus_5htp_card_1661.py.
AFTER_LINE["vagus-nerve-support"] = FIVE_HTP
# A later caution line follows the vinpocetine line (iodine, Glen "yes" 2026-10-31).
FOLLOWED = {
    # Glen "yes" in the marketing tab, 2026-11-04 (marketing/04 Copy/
    # vein-support-caution-2026-11-02/change-v3.md, three review rounds).
    "vein-support": (
    "Do not use this formula if you take warfarin or another vitamin K antagonist, because it "
    "contains vitamin K2. Other ingredients may also affect bleeding. If you take any other "
    "blood thinner or antiplatelet medicine, have a bleeding disorder, or are planning surgery, "
    "consult your physician before use. If you take any other prescription medicine, "
    "especially blood pressure medicine, consult your physician or pharmacist before use. If "
    "you have liver disease, consult your physician before use. Stop use and consult your "
    "physician if your skin or the whites of your eyes turn yellow. If you are breastfeeding, "
    "consult your physician before use. If you are under 18, consult your physician before "
    "use. Keep out of reach of children."),
    # Glen "yes" 2026-10-31, production tab (2026-10-31-dhea-in-sport).
    "acetaldehyde-detox": (
    "Contains 7-keto DHEA, which is prohibited in sport. If you compete in drug-tested sport, "
    "do not use this product.")}
# Card 1285, 2026-12-28: the amygdalin paragraph, scaled to each product's amount, follows the
# line. Card 1725, 2026-12-29: the approved rewrite for these three keeps the line first.
# Both held word for word by tests/test_amygdalin_scaled_warnings_card_1285.py.
from tests.test_amygdalin_scaled_warnings_card_1285 import AMYGDALIN_BY_SLUG as _AMYG  # noqa: E402
from tests.test_amygdalin_scaled_warnings_card_1285 import CARD_1725  # noqa: E402
FOLLOWED.update({s: _AMYG[s] for s in ("sustain", "vital-energy-be", "rise--shine")})
# Its label's Bioavailability Factors list vinpocetine, while the app rows wait on the panel
# spec (formulation, 2026-10-31-macular-wellness-safranal-contents).
LABEL_ONLY = ["macular-wellness-safranal"]
ALL = (OWN_ROW + BLEND_ROW + ["vinpocetine"] + DESCRIPTION_ONLY + list(APPENDED) + CARD_1288_NEW
       + LABEL_ONLY)
# Blood Cleanse's store caution v2 opens with its own vinpocetine sentence and adds
# breastfeeding (marketing/04 Copy/blood-cleanse-niacin-2026-10-31/change-v2.md).
REPLACED = {
    # Store page v4, Glen "approve" 2026-11-25: the vinpocetine line now ends it.
    "thermogenesis": "Do not use if you are pregnant or breastfeeding, or if you are under 18. Synephrine, from bitter orange, may raise heart rate and blood pressure. Do not combine with additional caffeine or other stimulants, such as energy drinks, decongestants or ADHD medicine. Stop use and get medical help right away if you notice chest pain or an irregular heartbeat. Stop use if you notice a racing heartbeat or dizziness. Consult your health professional before use if you have high blood pressure or a heart condition, or take any prescription medicine. This formula contains ginkgo, which may increase bleeding with blood thinners such as warfarin, aspirin or clopidogrel. If you are planning surgery, tell your surgical team you take it and ask when to stop. Green tea extract and garcinia are rare causes of liver injury. Do not use if you have liver disease. Stop use and consult your physician if you notice yellowing of the skin or eyes, dark urine, or abdominal pain. Each capsule contains about 150 mcg of iodine, the adult daily requirement. If you have a thyroid condition or take other iodine products, consult your health professional before use. This formula contains vinpocetine, so do not use it if you are pregnant or could become pregnant.",
    "blood-cleanse": (
    "This formula contains vinpocetine. Do not use if you are pregnant, could become "
    "pregnant, or are breastfeeding. It is not for children. Consult your physician before "
    "use if you take any medicine, including aspirin or other pain relievers. This matters "
    "most with blood pressure, heart, blood thinning, blood sugar, cholesterol or "
    "immune-suppressing medicines. Also consult first if you have liver disease, gout, a "
    "stomach ulcer, low blood pressure, a bleeding disorder, an autoimmune condition or a "
    "seizure disorder, or are planning surgery. Niacin may cause a temporary flush. Stop use "
    "and consult your physician if you notice yellowing of the skin or eyes, or dark urine. "
    "This formula may change blood pressure and blood sugar, affect bleeding, and change how "
    "some medications are processed.")}
EVERYDAY = {"longevity": "Longevity", "heart-health": "Heart Health",
            "muscle-mass": "Muscle Mass", "sustain": "Sustain", "one-step": "One Step",
            "rescue": "Rescue", "night-vision": "Night Vision", "perfect-skin": "Perfect Skin",
            "vein-support": "Vein Support", "three-treasures": "Three Treasures",
            "thermogenesis": "Thermogenesis", "rise--shine": "Rise & Shine",
            "mitochondrial-biogenesis": "Mitochondrial Biogenesis",
            "vital-energy-be": "Vital Energy Be"}


def _data(name):
    return json.load(open(os.path.join(ROOT, "data", name)))


def _expected(slug, before=None):
    line = SOLO if slug == "vinpocetine" else LINE
    return f"{before} {line}" if before else line


def _products():
    return _data("products.json")["products"]


def test_the_list_is_the_spec_list():
    # 42 in the spec. Heart Health and Perfect Skin left on 2026-11-20: Glen approved
    # formulas without vinpocetine (test_catalog_batch1_panels_2026_11_20). Nerve Pulse left
    # on 2026-11-26: run 140 has none. Its St. John's wort caution keeps a pregnancy
    # sentence mid-text, so it is not in FORMER.
    assert len(ALL) == len(set(ALL)) == 46
    assert not set(ALL) & set(FORMER)


# They keep a pregnancy line, so a lowercase pregnancy question still reaches it.
FORMER = {"heart-health": "Don't use this if you're pregnant or breastfeeding.",
          "perfect-skin": "Don't use this if you're pregnant or breastfeeding."}


# Perfect Skin's caution opens with the vinpocetine line again, in front of its former
# pregnancy line, because its shelf bottles hold the Bioavailability Blend (cards 1781, 1782
# and 1795, 2026-12-30; tests/test_blend_row_nine_cards_1781_1782_1795.py).
REOPENED = {"perfect-skin": LINE + " "}


@pytest.mark.parametrize("slug", sorted(FORMER))
def test_a_former_vinpocetine_formula_keeps_a_pregnancy_line(slug):
    p, c = _products()[slug], _data("products-manual-corrections.json")[slug]
    assert p["chat_caution"] is True and c["chat_caution"] is True
    prefix = REOPENED.get(slug, "")
    assert c["warning"] == p["warning"] and p["warning"].startswith(prefix + FORMER[slug])
    assert "vinpocetine" not in p["warning"][len(prefix):].lower()
    assert app._PREGNANCY_LINE_FORMER_VINPOCETINE == FORMER
    assert app._carries_pregnancy_line(slug, p)


@pytest.mark.parametrize("slug", ALL)
def test_each_record_and_its_correction_carry_the_line(slug):
    p, c = _products()[slug], _data("products-manual-corrections.json")[slug]
    assert p["chat_caution"] is True and c["chat_caution"] is True
    assert c["warning"] == p["warning"]
    if slug in CARD_1453:   # card #1453 rewrote these; the vinpocetine line stays in them
        assert p["warning"] == CARD_1453[slug] and LINE in p["warning"]
    elif slug in APPENDED:
        w, tail = p["warning"], AFTER_LINE.get(slug)
        if tail:
            assert w.endswith(" " + tail)
            w = w[:-len(tail) - 1]
        before = APPENDED[slug] or w[:-len(LINE) - 1]
        assert before and w == _expected(slug, before)
    elif slug in FOLLOWED:
        assert p["warning"] == _expected(slug) + " " + FOLLOWED[slug]
    elif slug in REPLACED:
        assert p["warning"] == REPLACED[slug]
    elif slug in AFTER_LINE:
        assert p["warning"] == _expected(slug) + " " + AFTER_LINE[slug]
    else:
        assert p["warning"] == _expected(slug)


def test_a_new_correction_keeps_the_record_source():
    """apply_corrections() writes "manual" when an entry has no source, and that clears
    gk_stale: sustain would lose it (spec, Catalogue fields). Every other new entry is
    checked against main() in the full enrichment run below."""
    corr, products = _data("products-manual-corrections.json"), _products()
    assert corr["sustain"]["ingredients_source"] == products["sustain"]["ingredients_source"]
    assert products["sustain"]["gk_stale"] is True
    assert "ingredients_source" not in corr["vinpocetine"]


def test_vitamin_a_syntropy_already_covers_pregnancy_and_is_unchanged():
    assert "vinpocetine" not in _products()["vitamin-a-syntropy"]["warning"]


def test_b17_max_carries_it_on_the_page_only():
    # Card #1288 is the page. B17 Max opted in to the chat's caution handling on
    # 2026-12-30 (tests/test_bracket_notes_reader.py), so the chat now carries it too.
    p, c = _products()["b17-max"], _data("products-manual-corrections.json")["b17-max"]
    assert p["warning"].endswith(" " + LINE) and c["warning"] == p["warning"]
    assert p["chat_caution"] is True


def test_spike_shield_says_one_thing_about_pregnancy():
    w = _products()["spike-shield"]["warning"]
    assert w.count("pregnant") == 2 and "are breastfeeding or planning surgery." in w


def test_brain_program_no_longer_lists_brain_boost():
    # Glen, 30 October: no older Brain Boost bottle is for sale ("no").
    for d in (_products(), _data("products-manual-corrections.json")):
        assert d["brain-program"]["caution_components"] == ["brain-cleanse"]
        assert "warning" not in d["brain-boost"] and d["brain-boost"]["chat_caution"] is False


@pytest.mark.parametrize("slug", ["bioavailability-blend", "curcu-guard", "migrafree",
                                  "iron-out", "vinpocetine"])
def test_the_page_data_shows_the_line(slug):
    d = app.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs["caution"]["body"] == _products()[slug]["warning"]


@pytest.mark.parametrize("slug,component", [("sleep-bundle", "sleep-syntropy")])
def test_a_bundle_shows_its_component_line(slug, component):
    d = app.app.test_client().get(f"/begin/product-page-data/{slug}").get_json()
    secs = {s["id"]: s for s in d["sections"]}
    assert secs[f"caution-{component}"]["body"] == _products()[component]["warning"]
    assert LINE in secs[f"caution-{component}"]["body"]


def _named(q):
    return set(app._named_product_spans(q, app._PRODUCTS["products"]))


@pytest.mark.parametrize("q,slug", [
    ("Is Curcu Guard safe in pregnancy?", "curcu-guard"),
    ("Can I take Bioavailability Blend while pregnant?", "bioavailability-blend"),
    ("Is vinpocetine safe when pregnant?", "vinpocetine"),
    ("Is Heart Health safe in pregnancy?", "heart-health"),
])
def test_a_pregnancy_question_links_the_line(q, slug):
    assert _named(q) == {slug}
    assert slug in app._caution_link_slugs(q)
    assert f"### {app._PRODUCTS['products'][slug]['name']}" in app.named_product_facts_block(q)


def test_iron_out_keeps_its_directions():
    b = app._named_product_facts("How do I take Iron Out?")
    assert "Directions: 1 to 4 capsules daily with food, or as guided." in b


@pytest.mark.parametrize("q", [
    "Longevity tips?", "Heart health tips?", "Muscle mass after 60?", "Sustain energy?",
    "Is Rescue Remedy safe for my dog?", "Rescue Remedy dose for anxiety?",
])
def test_an_everyday_phrase_brings_no_product(q):
    assert _named(q) == set()
    assert not app._caution_link_slugs(q)


@pytest.mark.parametrize("slug,name", sorted(EVERYDAY.items()))
def test_a_capitalised_sentence_start_needs_a_product_cue(slug, name):
    for q in (f"{name} tips?", f"{name} matters more after 60. What helps?",
              f"How do I care for my health? {name} is my goal."):
        assert slug not in _named(q), q
    for q in (f"Is {name} safe in pregnancy?", f"Can I take {name} while pregnant?",
              f"{name} dose?"):
        assert slug in _named(q), q
    assert slug in app._caution_link_slugs(f"Can I take {name} while pregnant?")


@pytest.mark.parametrize("q,slug", [
    ("can i take heart health while pregnant?", "heart-health"),
    ("is sustain safe in pregnancy?", "sustain"),
    ("is c15 syntropy safe while pregnant?", "c15-syntropy"),
    ("can i take iron out if i might become pregnant", "iron-out"),
    ("is vitality ok while breastfeeding?", "vitality"),
    ("longevity side effects when trying to conceive?", "longevity"),
    ("Heart Health while pregnant?", "heart-health"),
    ("is perfect skin safe while breastfeeding?", "perfect-skin"),
])
def test_a_pregnancy_or_safety_question_counts_in_any_case(q, slug):
    """Review rounds 1 and 2: lowercase pregnancy questions got no caution. Formulation,
    2026-10-30: any case counts beside a pregnancy or safety cue."""
    assert slug in _named(q), q
    assert slug in app._caution_link_slugs(q), q


@pytest.mark.parametrize("q", [
    "what is longevity?", "how much muscle mass should I have?", "longevity tips?",
    "heart health tips for seniors", "how do i sustain energy all day?",
    "one step at a time", "rescue remedy safe in pregnancy?",
    "What Foods Support Heart Health?",
    "is a blood cleanse safe in pregnancy?", "is a heart health diet safe when pregnant?",
    "is a      heart health diet safe when pregnant?", "an\n\nheart health plan, safe?",
])
def test_a_lowercase_or_title_cased_everyday_phrase_brings_no_product(q):
    assert not (_named(q) & set(ALL)), q


def test_a_safety_phrase_with_an_everyday_name_is_recorded():
    """Accepted by formulation, 2026-10-30: the extra caution block is the cheaper error."""
    assert "muscle-mass" in _named("how much muscle mass is safe while pregnant?")


def test_a_long_near_miss_returns_quickly():
    """Review round 2: an overlapping whitespace pattern backtracked quadratically."""
    import time
    t = time.monotonic()
    app._named_product_spans("heart health breast" + " " * 60000 + "x",
                             app._PRODUCTS["products"])
    assert time.monotonic() - t < 1.5


def test_rescue_yields_to_the_flower_essence_by_its_full_name(monkeypatch):
    """Round 3: with _YIELDS_BEFORE in place this cannot tell which guard held, so it is
    switched off here."""
    monkeypatch.setattr(app, "_YIELDS_BEFORE", {})
    assert "rescue" not in _named("Is Rescue Remedy Flower Essence in Terrain Restore safe?")


@pytest.mark.parametrize("q", ["Can I take Brain Boost while pregnant?",
                               "is brain boost safe while pregnant?"])
def test_brain_boost_brings_its_facts_and_no_vinpocetine_line(q):
    # Glen, 30 October: no older bottle is for sale ("no"). The pinned label facts and the
    # no-caution text answer instead (spec 2026-10-30-brain-boost-one-record).
    assert _named(q) == {"brain-boost"}
    assert "brain-boost" not in app._caution_link_slugs(q)
    b = app.named_product_facts_block(q)
    assert "### Brain Boost" in b and "vinpocetine" not in b.lower()


def test_brain_boost_nootropic_is_brain_boost():
    # "Brain Boost Nootropic" is the retired name of the same product (Glen, 30 October).
    assert _named("What is Brain Boost Nootropic?") == {"brain-boost"}
    assert _named("What is Brain Boost?") == {"brain-boost"}


def test_a_later_standalone_rescue_still_counts():
    assert "rescue" in _named("Is Rescue Remedy like Rescue? Can I take Rescue while pregnant?")


def test_lowercase_vinpocetine_counts():
    assert _named("can i take vinpocetine when pregnant") == {"vinpocetine"}


def test_a_full_enrichment_run_twice_keeps_every_line(tmp_path, monkeypatch):
    """Spec read-back 5: main() twice on a copy, warning and chat_caution stripped first.
    ingredients_source and gk_stale match a control run without the new correction
    entries, so those entries change neither."""
    import scripts.apply_enrichment as ae
    from dashboard.ingredient_exclusions import held_slugs
    names = ("products-enrich-clean.json", "products.json", "products-manual-corrections.json")

    def run(where, strip, drop_new=False):
        where.mkdir()
        for f in names:
            src = os.path.join(ROOT, "data", f)
            if os.path.exists(src):
                shutil.copy(src, where / f)
        monkeypatch.setattr(ae, "CLEAN", str(where / names[0]))
        monkeypatch.setattr(ae, "PRODUCTS", str(where / names[1]))
        monkeypatch.setattr(ae, "CORRECTIONS", str(where / names[2]))
        if drop_new:
            # The control: no new correction entry, so main() alone sets source and flags.
            corr = json.load(open(where / names[2]))
            for s in ALL:
                if set(corr.get(s, {})) <= {"ingredients_source", "warning", "chat_caution"}:
                    corr.pop(s, None)
            json.dump(corr, open(where / names[2], "w"))
        if strip:
            cat = json.load(open(where / names[1]))
            for s in ALL:
                cat["products"][s].pop("warning")
                cat["products"][s].pop("chat_caution")
            json.dump(cat, open(where / names[1], "w"))
        outs = []
        for _ in range(2):
            ae.main()
            outs.append(json.load(open(where / names[1]))["products"])
        return outs

    repo_bytes = open(os.path.join(ROOT, "data", "products.json"), "rb").read()
    control = run(tmp_path / "control", strip=False, drop_new=True)[-1]
    want = _products()
    for out in run(tmp_path / "stripped", strip=True):
        for s in ALL:
            assert out[s]["warning"] == want[s]["warning"], s
            assert out[s]["chat_caution"] is True, s
            if s in CARD_1725:   # card 1725: the approved file's exact text, md5-pinned
                assert out[s]["warning"] == CARD_1725[s], s
                assert out[s]["warning"].startswith(LINE + " "), s
            # A product data/ingredient-exclusions.json names keeps its list through this run
            # (card 1833), so the control, which drops its corrections entry, keeps the old
            # source while the real run replays the entry's. Its gk_stale is still compared.
            held = held_slugs()
            if s != "vinpocetine":
                for k in ("ingredients_source", "gk_stale"):
                    if k == "ingredients_source" and s in held:
                        continue
                    assert out[s].get(k) == control[s].get(k), (s, k)
        assert out["vinpocetine"]["ingredients_source"] == "manual"
    assert open(os.path.join(ROOT, "data", "products.json"), "rb").read() == repo_bytes


def test_a_former_vinpocetine_formula_counts_only_with_its_pregnancy_line():
    # Round 3: the slug alone must not count; its warning must open with the line.
    assert app._carries_pregnancy_line("heart-health", {"warning": FORMER["heart-health"] + " More."})
    assert not app._carries_pregnancy_line("heart-health", {"warning": "Consult first."})
    assert not app._carries_pregnancy_line("glucose-tolerance",
                                           {"warning": "Don't use this if you're pregnant or breastfeeding."})


def test_nerve_pulse_carries_no_vinpocetine_line():
    for f in ("products.json", "products-manual-corrections.json"):
        d = json.load(open(os.path.join(ROOT, "data", f)))
        p = (d["products"] if f == "products.json" else d)["nerve-pulse"]
        assert "vinpocetine" not in p["warning"].lower(), f
        assert p["warning"].startswith("This formula contains St. John's wort."), f   # card #1504
        assert "Lion's Mane" not in p["description"] and "ALCAR" not in p["description"], f


def test_the_blends_pepper_and_fulvic_are_the_recipes_half_milligram():
    """The page said 5 mg of each. FileMaker 879 and the enrichment file say 0.5 (production,
    2026-12-16). A serving, 1/15 of the 500 mg scoop, could not hold the old list."""
    doses = {i["name"]: i["dose"] for i in _products()["bioavailability-blend"]["ingredients"]}
    assert doses["Black pepper extract in Trikatu"] == doses["Fulvic Acid Supernal Sublime"] == "500 mcg"
    assert doses["Niacin"] == "5 mg"
