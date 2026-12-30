"""Thermogenesis matches production's approved app spec (Glen "send", production tab,
25 Nov 2026: production/05 Formulations/_store-updates/2026-11-25-thermogenesis-app.md,
v3, after three blind rounds and a confirm round). Store page v5 is live on remedymatch.com.

The app listed "Chromium Polynicotinate 120 mcg" (15 mcg of chromium), "Potassium Iodide
KI 195 mcg" and "Kelp", had no directions, and its caution held two lines. Only eight keys
change, in both data files, so a rebuild cannot drop them.
"""
import copy
import importlib
import json
import os
import re
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.expanduser("~/AI-Training/production/05 Formulations/_store-updates/"
                          "2026-11-25-thermogenesis-app.md")
ROWS = [
    ("Chromium (as GTF chromium polynicotinate)", "15 mcg"),
    ("Iodine (as potassium iodide)", "150 mcg"),
    ("Vanadium (as amino acid chelate)", "100 mcg"),
    ("L-carnitine", "100 mg"),
    ("Lipase (Aspergillus niger)", "5 mg"),
    ("Hydroxycitric acid 60% (Garcinia cambogia)", "100 mg"),
    ("Green tea polyphenols 98%, EGCG 50% (Camellia sinensis)", "50 mg"),
    ("Bai zhu 30:1 (Atractylodes macrocephala) (root)", "50 mg"),
    ("Naringin 98% (Citrus spp.)", "50 mg"),
    ("Rhodiola: rosavins 3%, salidroside 1% (Rhodiola rosea) (root)", "40 mg"),
    ("Hesperidin methyl chalcone 98% (Citrus aurantium)", "10 mg"),
    ("Synephrine 99% (Citrus aurantium)", "2 mg"),
    ("Fucoxanthin 85% (brown seaweed, Laminaria spp.)", "2 mg"),
    ("Bioavailability Blend", "34.5 mg"),
]
DIRECTIONS = "1 to 3 capsules daily, 30 to 60 minutes before meals, or as guided."
WARNING = (
    "Do not use if you are pregnant or breastfeeding, or if you are under 18. Synephrine, from "
    "bitter orange, may raise heart rate and blood pressure. Do not combine with additional "
    "caffeine or other stimulants, such as energy drinks, decongestants or ADHD medicine. Stop "
    "use and get medical help right away if you notice chest pain or an irregular heartbeat. "
    "Stop use if you notice a racing heartbeat or dizziness. Consult your health professional "
    "before use if you have high blood pressure or a heart condition, or take any prescription "
    "medicine. This formula contains ginkgo, which may increase bleeding with blood thinners "
    "such as warfarin, aspirin or clopidogrel. If you are planning surgery, tell your surgical "
    "team you take it and ask when to stop. Green tea extract and garcinia are rare causes of "
    "liver injury. Do not use if you have liver disease. Stop use and consult your physician if "
    "you notice yellowing of the skin or eyes, dark urine, or abdominal pain. Each capsule "
    "contains about 150 mcg of iodine, the adult daily requirement. If you have a thyroid "
    "condition or take other iodine products, consult your health professional before use. "
    "This formula contains vinpocetine, so do not use it if you are pregnant or could become "
    "pregnant.")
PANEL_NOTE = (
    "Bioavailability Blend contains: Phosphatides (Helianthus annuus), humic and fulvic acids, "
    "moringa 100:1 (Moringa oleifera), gingerol 10% (Zingiber officinale), piperine (Piper "
    "nigrum), EGb 761 (Ginkgo biloba), niacin 5 mg, vinpocetine (Vinca minor), licorice "
    "(Glycyrrhiza glabra) and Spirit Minerals. Other ingredients: organic pullulan vegicaps, "
    "Healing Energy, Love and Prayer. 30 vegicaps. Vegetarian and vegan. Contains less than 1 "
    "mg of caffeine per capsule.")
KEYS = {"ingredients", "ingredients_source", "directions", "warning", "copy_pinned",
        "panel_note", "content_since", "chat_caution"}


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    return a


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_both_files_carry_the_eight_keys(name):
    p = _load(name)["thermogenesis"]
    assert [(i["name"], i["dose"]) for i in p["ingredients"]] == ROWS
    assert p["ingredients_source"] == "store-page-2026-11-25"
    assert p["directions"] == DIRECTIONS
    assert p["warning"] == WARNING
    assert p["copy_pinned"] == ["directions", "ingredients"]
    assert p["panel_note"] == PANEL_NOTE
    assert p["content_since"] >= "2026-11-25T"
    assert p["chat_caution"] is True


def _main(name):
    try:
        base = subprocess.run(["git", "show", f"origin/main:data/{name}"], cwd=ROOT,
                              capture_output=True, text=True, check=True).stdout
    except Exception:
        pytest.skip("origin/main not available")
    d = json.loads(base)
    return d.get("products", d)


@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_no_other_product_or_key_changes(name):
    # Review round 2: compare every product, not only this one.
    old, new = _main(name), _load(name)
    # The 26 Nov "or as guided" lines (Glen "approve", production tab) added seven
    # directions-only correction entries.
    from tests.test_or_as_guided_directions_2026_11_26 import APPROVED as _AS_GUIDED
    added = set(new) - set(old)
    assert set(old) <= set(new)
    if name == "products-manual-corrections.json":
        # Only these seven may be new, each with only these two keys (round 2). Once
        # #2344 is on main they are in origin/main too, so none is new: still checked.
        seven = {"soothe-powder", "allerfree-homeoenergetic-drops", "cistus-shield",
                 "gerd-guard", "gerd-guard-powder", "ocuheal-eye-drops",
                 "ocuheal-plus-eye-drops"}
        # The DHEA sport line (Glen "yes" 2026-10-31, production tab) added these three.
        # tests/test_dhea_sport_caution.py holds their text.
        dhea = {"endocrine-restore", "endocrine-restore-powder", "dental-regen-powder",
                "dhea-sulfate-in-terrain-restore"}  # card #1249, 2026-12-16
        # Cards #1292 and #1294, 2026-12-16 (tests/test_kloud_and_cinnamon_cautions.py).
        mats = {"kloud-pemf-mini", "kloud-pemf-maxi", "cinnamon-blue-drops",
                "spleen-support", "macular-wellness-crocin", "immune-intelligence-powder"}  # card #1288
        # Card #1512, 2026-12-23: Astaxanthin's list pinned (tests/test_card_1512_lycopene_astaxanthin_rows.py).
        # Card 1655, 2026-12-28: standalone Lycopene's caution (tests/test_danshen_caution_card_1655.py).
        # 2026-12-30: descriptions pinned after sentences were deleted
        # (tests/test_bracket_notes_reader.py).
        trimmed = {"quercetin-dihydrate", "dmannose-syntropy", "alcar", "fulvic-acid", "lutein",
                   "silymarin"}
        assert added <= seven | dhea | mats | trimmed | {"macular-wellness-astaxanthin", "seaaminos",
                                                         "lycopene"}, added
        for s in trimmed & added:
            assert set(new[s]) == {"description", "ingredients_source"}, s
        if "lycopene" in added:
            assert set(new["lycopene"]) == {"warning", "ingredients_source", "note_card_1655",
                                            "description"}
        for s in dhea:
            assert set(new[s]) == {"warning", "chat_caution", "ingredients_source"}, s
        for s in seven:
            # OcuHeal+ also pins its 16 Oct 2026 panel (spec 2026-10-16-ocuheal-plus-panel,
            # reviewed 7 Dec 2026), so its entry carries `ingredients` too.
            extra = {"ingredients"} if s == "ocuheal-plus-eye-drops" else set()
            assert set(new[s]) == {"directions", "ingredients_source"} | extra, s
            assert new[s]["directions"] == _AS_GUIDED[s], s
    else:
        # The membership month (Glen "yes, sell the membership month as a store page",
        # platform tab, 2026-11-26) is the one new product record.
        # The ten-ebook bundle (Glen, platform tab, 2026-11-30) is the second.
        assert added <= {"membership-month", "ebook-bundle-10"}, added
    # Later approved changes to other records, each held to its approved keys (Nerve Pulse,
    # Glen "yes" 2026-11-26; review round 2).
    later = {"nerve-repair": {"copy_pinned", "copy_pinned_note"},  # Glen 2026-11-26
             "nerve-pulse": {"ingredients", "ingredients_source", "description", "directions",
                             "warning", "copy_pinned", "content_since", "enrichment_note",
                             "note"}}
    later.update({s: {"directions"} for s in _AS_GUIDED})
    # The Black Friday sale on Pollen Power (Glen "yes, Pollen Power with those
    # defaults", platform tab, 2026-11-26) adds only its `sale` record.
    later["pollen-power"] = {"sale"}
    # The USB scanner's sale, and the two scanner pages retired to it (same ruling).
    # Plus marketing's page text, Glen 2026-11-26 platform tab: "yes, publish marketing's
    # USB page text".
    later["bioenergetic-wellness-scanner-usb"] = {"sale", "name", "display_name", "aliases", "intro",
                                                  "description", "copy_pinned", "copy_source"}
    # Dental Powder's v12 page text, Glen 2026-11-29 platform tab: "yes".
    later["dental-powder"] = {"ingredients", "ingredients_source", "intro", "description",
                              "directions", "directions_label", "warning", "chat_caution",
                              "copy_pinned", "hide_sections", "related_exclude", "copy_source",
                              "how_it_works", "benefits", "learn_markdown"}
    # OcuHeal+'s 16 Oct 2026 panel and intro (spec 2026-10-16-ocuheal-plus-panel, Glen
    # approved it for review 7 Dec 2026, review rounds 7 Dec).
    later["ocuheal-plus-eye-drops"] = {"directions", "ingredients", "ingredients_source",
                                       "intro", "description"}
    later["nes-scanner"] = {"inactive", "superseded_by", "retired_note"}
    later["bioenergetic-wellness-scanner"] = {"inactive", "superseded_by", "retired_note"}
    # Bone Builder's December label (Glen, card #1248, 2026-12-16), held word for word by
    # tests/test_catalog_dose_only_correction.py.
    later["bone-builder"] = {"ingredients", "ingredients_source", "ingredient_doses", "panel_note",
                             "description", "directions", "copy_pinned", "content_since",
                             "enrichment_note", "note", "gk_stale", "gk_stale_reason",
                             # Page words (card #1275), held by test_bone_builder_page_wording.py.
                             "page_text"}
    # SeaAmino Syntropy's waiting list (cards #1526 and #1528, 2026-12-23), held by
    # tests/test_seaamino_syntropy_waitlist.py.
    later.setdefault("seaamino-syntropy", set()).update({"waitlist_only", "hide_sections", "out_of_stock"})
    # SeaAmino Powder is one ingredient (Glen 2026-12-23), held by
    # tests/test_seaamino_powder_one_ingredient.py.
    later.setdefault("seaaminos", set()).update({"ingredients", "ingredients_source", "intro", "description", "copy_pinned"})
    # The pairing sentence off Learn more (card 1559, 2026-12-24), same test file.
    later["seaaminos"].update({"page_text", "note_card_1559"})
    from tests.test_dhea_sport_caution import WANT as _DHEA
    from tests.test_kloud_and_cinnamon_cautions import WANT as _MATS  # cards #1292, #1294
    for s in [*_DHEA, *_MATS]:
        later.setdefault(s, set()).update({"warning", "chat_caution"})
    # Card #1288, 2026-12-16, held by tests/test_vinpocetine_pregnancy_caution.py.
    for s in ("spleen-support", "nous-energy", "macular-wellness-crocin", "immune-intelligence-powder",
              "spike-shield", "vitreous-vitality", "stress-release", "b17-max"):
        later.setdefault(s, set()).update({"warning", "chat_caution"})
    later["bioavailability-blend"] = {"ingredients", "content_since"}   # two amounts, held just below that test
    # Card #1512 (Glen approved 2026-12-23T18:07:48Z): rows only, warnings unchanged.
    # Held by tests/test_card_1512_lycopene_astaxanthin_rows.py.
    later.setdefault("macular-wellness-lycopene", set()).update({"ingredients", "note_card_1512"})
    later.setdefault("macular-wellness-astaxanthin", set()).update(
        {"ingredients", "ingredients_source", "note_card_1512", "note_card_1512_panel",
         # Card #1519: page text pinned (tests/test_card_1519_astaxanthin_page_text.py).
         "page_text", "note_card_1519"})
    # Card #1313: Cinnamon Blue Drops' Learn more held (tests/test_cinnamon_blue_learn_held.py).
    later.setdefault("cinnamon-blue-drops", set()).update({"learn_held", "note_card_1313"})
    # Reverse AGE zinc 17 mg and 1 to 2 capsules (Glen 2026-11-15), held by
    # tests/test_reverse_age_zinc_and_dose.py.
    later.setdefault("reverse-age", set()).update({"ingredients", "directions", "intro", "description",
                                                   "learn_markdown", "note_zinc_dose",
                                                   # Card 1568 caution (tests/test_reverse_age_caution_card_1568.py).
                                                   "warning", "chat_caution", "note_card_1568"})
    # Card 1285 amygdalin caution, held by tests/test_amygdalin_scaled_warnings_card_1285.py.
    for s in ("sustain", "breast-support", "vital-energy-be", "rise--shine"):
        later.setdefault(s, set()).update({"warning", "chat_caution", "note_card_1285"})
    # 5-HTP sentences, cards 1302 and 1303 (tests/test_5htp_warnings_cards_1302_1303.py).
    for s in ("brain-cleanse", "sleep-syntropy"):
        later.setdefault(s, set()).update({"warning", "note_cards_1302_1303"})
    # The same sentence on Vagus Nerve Support, cards 1661 and 1665 (tests/test_vagus_5htp_card_1661.py).
    later.setdefault("vagus-nerve-support", set()).update({"warning", "note_cards_1661_1665"})
    # FileMaker 469's list, held by tests/test_shields_up_filemaker_469.py.
    later.setdefault("shields-up", set()).update({"ingredients", "ingredients_source", "enrichment_note", "note"})
    # Card 1655 danshen caution on standalone Lycopene, held by tests/test_danshen_caution_card_1655.py.
    later.setdefault("lycopene", set()).update({"warning", "note_card_1655"})
    later.setdefault("ocuflow-daytime", set()).update({"warning", "note_card_1655"})
    later.setdefault("macular-wellness-lycopene", set()).update({"warning", "note_card_1655"})
    # Bracketed database notes out of reader text (Glen 2026-12-28), and the B17 chat
    # caution opt-in, held by tests/test_bracket_notes_reader.py.
    for s in ("rise--shine", "vital-energy-be"):
        later.setdefault(s, set()).add("ingredients")
    for s in ("fulvic-acid", "quercetin-dihydrate", "artemisinin", "lycopene", "tmg", "alcar",
              "dmannose-syntropy", "lutein", "silymarin"):
        later.setdefault(s, set()).add("description")
    for s in ("b17-max", "b17-syntropy"):
        later.setdefault(s, set()).add("chat_caution")
    for slug in old:
        if slug in later:
            moved ={k for k in set(old[slug]) | set(new[slug])
                     if old[slug].get(k) != new[slug].get(k)}
            assert moved <= later[slug] | _PROSE_COPIES.get(slug, set()), (slug, moved)
            # A field a later spec replaced whole (OcuHeal+ intro and description) is held
            # by that spec's own equality test, not by the one-sentence rule.
            for k in (moved & _PROSE_COPIES.get(slug, set())) - later[slug]:
                # Only the approved sentence may differ (review round 2).
                from tests.test_or_as_guided_prose_copies_2026_11_26 import PAIRS as _PP
                o, n = _PP[slug]
                assert new[slug].get(k) == (old[slug].get(k) or "").replace(o, n), (slug, k)
        elif slug != "thermogenesis":
            assert old[slug] == new[slug], slug
    changed = {k for k in set(old["thermogenesis"]) | set(new["thermogenesis"])
               if old["thermogenesis"].get(k) != new["thermogenesis"].get(k)}
    assert changed <= KEYS, changed


def test_a_rebuild_restores_all_eight_keys_from_the_pin():
    # Review round 2: start from the old raw record with every approved key gone, as a
    # rebuild from the store scrape leaves it, and require the replay to restore each.
    import sys
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import apply_enrichment as ae
    corr = _load("products-manual-corrections.json")
    want = _load("products.json")["thermogenesis"]
    raw = {k: v for k, v in want.items() if k not in KEYS}
    raw["ingredients"] = [{"name": "Chromium Polynicotinate", "dose": "120 mcg"},
                          {"name": "Kelp", "dose": "2 mg"}]
    raw["ingredients_source"] = "db-formulations-2026-06-25"
    products = {"thermogenesis": copy.deepcopy(raw)}
    ae.apply_corrections(products, corr)
    for k in sorted(KEYS):
        assert products["thermogenesis"].get(k) == want[k], k
    # Each pinned key is what protects its field: drop it from the pin and it is lost.
    for k in sorted(KEYS - {"chat_caution"}):
        thin = copy.deepcopy(corr)
        del thin["thermogenesis"][k]
        products = {"thermogenesis": copy.deepcopy(raw)}
        ae.apply_corrections(products, thin)
        assert products["thermogenesis"].get(k) != want[k], k


def test_the_product_page_data_carries_the_approved_page(appmod):
    d = appmod.app.test_client().get("/begin/product-page-data/thermogenesis").get_json()
    s = json.dumps(d, ensure_ascii=False)
    assert next(x for x in d["sections"] if x["id"] == "caution")["body"] == WARNING
    body = next(x for x in d["sections"] if x["id"] == "ingredients")["body"]
    assert [(i["name"], i["dose"]) for i in body["ingredients"]] == ROWS
    assert body["directions"] == DIRECTIONS
    assert body["note"] == PANEL_NOTE
    for want in ("15 mcg", DIRECTIONS, "Fucoxanthin", "less than 1 mg of caffeine"):
        assert want in s, want
    for gone in ("120 mcg", "195 mcg", "Kelp", "caffeine-free"):
        assert gone not in s, gone


def test_the_product_data_route_lists_the_fourteen_rows(appmod):
    d = appmod.app.test_client().get("/begin/product-data/thermogenesis").get_json()
    s = json.dumps(d, ensure_ascii=False)
    assert "15 mcg" in s and "120 mcg" not in s
    rows = [(i["name"], i["dose"]) for i in d["ingredients"]]
    assert rows == ROWS
    for absent in ("directions", "panel_note", "warning"):
        assert absent not in d, absent


# The spec also names "thermogenesis dose". Lowercase "thermogenesis" is an everyday biology
# word, so _VINPOCETINE_EVERYDAY_NAMES names the product in lowercase only for a safety
# question (2026-10-28). Widening that is a matcher ruling, not this data change; reported
# to production. The capitalised form with a cue word counts.
@pytest.mark.parametrize("q", ["How do I take Thermogenesis?", "Thermogenesis dose?"])
def test_the_chat_block_holds_the_directions_and_the_caution(appmod, q):
    block = appmod.named_product_facts_block(q)
    assert "### Thermogenesis" in block
    assert DIRECTIONS in block
    assert WARNING in block


@pytest.mark.skipif(not os.path.exists(SPEC), reason="the vault spec is not on this machine")
def test_the_pinned_text_is_the_spec_text():
    spec = open(SPEC, encoding="utf-8").read()
    assert "> " + WARNING + "\n" in spec
    assert "> " + PANEL_NOTE + "\n" in spec
    assert f"| `directions` | `{DIRECTIONS}` |" in spec
    rows = [(n.replace("*", ""), d) for n, d in
            re.findall(r"^\d+\. (.+), ([\d.]+ (?:mcg|mg))$", spec, re.M)]
    assert rows == ROWS


# The "or as guided" prose copies (Glen, platform tab, 2026-11-26: "yes, apply the
# or-as-guided prose copies") change only these fields of these eight records.
_PROSE_COPIES = {s: {"description", "intro", "learn_markdown"} for s in (
    "soothe-powder", "vitamin-a-syntropy", "vitamin-c-syntropy", "curcu-guard",
    "moisture-eyes-night-oil", "ocuheal-eye-drops", "ocuheal-plus-eye-drops", "reverse-age")}
