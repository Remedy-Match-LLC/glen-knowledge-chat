"""Amygdalin warning on four product pages, scaled to each product's amount.

Glen approved the warning principle on card 1285 ("Go ahead with it.") and card 1290 ("scaled
to the amount."), 28 Dec 2026. The sentences are from the report
YouCloned/Reports/three-missing-warnings-2026-12-16.md (md5 df392e2f813716dcfbae71cfde8114c8):
the 100 mg paragraph, then the 30 mg and 15 mg versions, which change only the amount and the
limit sentence. Rise & Shine adds one sentence after its limit sentence.

Each product keeps its earlier caution (the vinpocetine line on three of them), then one space,
then the amygdalin paragraph. Breast Support had no caution at all, so the paragraph is its
whole caution, and its chat caution is switched on.

Card 1725, 29 Dec 2026: Glen approved new cautions for Rise & Shine, Vital Energy Be and
Sustain. Each states the combined daily amount of the three instead of forbidding other
amygdalin products. The approved text is marketing/04 Copy/amygdalin-caution-2026-12-29/
change.md, lines 13, 23 and 33 without the "> " quote mark. A byte copy is committed at
tests/fixtures/amygdalin-caution-card-1725-change.md and pinned by its md5. Breast Support
keeps its card 1285 caution unchanged.

Card 1871, 31 Dec 2026 (Approved, 23:11:29Z): Glen approved new cautions for all four. They
name the European Food Safety Authority's one-day cyanide limit, convert it to about 23 mg of
amygdalin (card 1864), and say no daily limit exists (card 1865). They supersede the card 1725
text for the three and the card 1285 text for Breast Support. The approved page is
YouCloned/Reports/what-each-page-will-say-about-the-limit-2026-12-31.md, copied byte for byte
to tests/fixtures/amygdalin-caution-card-1871-2026-12-31.md and pinned by its md5. Each caution
is the "> " quote on the lines named in APPROVED_1871_LINES, joined with single spaces.
The card 1725 fixture is left as it was, as the record of what card 1725 approved.
"""
import hashlib
import importlib
import json
import os
import re
import shutil

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The 100 mg paragraph exactly as the report gives it.
P100 = ("This formula contains amygdalin, also called vitamin B17. The body breaks it down into "
        "cyanide. One dose gives about 100 mg of amygdalin. That is about four times a published "
        "one-day limit for cyanide in an adult. Take only one dose a day. Do not take it with "
        "other amygdalin or B17 products. Apricot kernels, bitter almonds and fruit pits count "
        "too. Vitamin C increases the amount of cyanide released. Stop at the first sign of "
        "headache, dizziness, lightheadedness, weakness, nausea, vomiting or confusion. Call "
        "Poison Control on 1-800-222-1222. Do not use it in pregnancy or while breastfeeding. "
        "Do not give it to children.")
# sha256 of the report's 100 mg paragraph, so one changed character fails.
P100_SHA = "2fdbf3e3d70945784d2fafdc8550484e3784f135a275e325afbc19d019c0527e"

AMOUNT_100 = "One dose gives about 100 mg of amygdalin."
LIMIT_100 = "That is about four times a published one-day limit for cyanide in an adult."

# Per version: the amount sentence, the limit sentence, and any sentence added after it.
VERSIONS = {
    "100": (AMOUNT_100, LIMIT_100, []),
    "30": ("One dose gives about 30 mg of amygdalin.",
           "That is a little over a published one-day limit for cyanide in an adult.", []),
    "15": ("One dose gives about 15 mg of amygdalin.",
           "That is about two thirds of a published one-day limit for cyanide in an adult.",
           ["One more amygdalin product the same day takes you over that limit."]),
}

VINPO = ("This formula contains vinpocetine, so do not use it if you are pregnant or could "
         "become pregnant.")
# slug -> (version, the caution it carried before card 1285)
PRODUCTS = {
    "sustain": ("100", VINPO),
    "breast-support": ("100", ""),
    "vital-energy-be": ("30", VINPO),
    "rise--shine": ("15", VINPO),
}


def _sentences(text):
    return re.split(r"(?<=\.) ", text)


def paragraph(version):
    amount, limit, added = VERSIONS[version]
    out = []
    for s in _sentences(P100):
        if s == AMOUNT_100:
            out.append(amount)
        elif s == LIMIT_100:
            out.extend([limit, *added])
        else:
            out.append(s)
    return " ".join(out)


def expected(slug):
    version, before = PRODUCTS[slug]
    return f"{before} {paragraph(version)}" if before else paragraph(version)


# Card 1725: the approved file, its md5, and the line each slug's caution sits on.
APPROVED_1725 = os.path.join(ROOT, "tests", "fixtures", "amygdalin-caution-card-1725-change.md")
APPROVED_1725_MD5 = "e55b3c73b2b7f5c73965301317952766"
APPROVED_1725_LINES = {"rise--shine": 13, "vital-energy-be": 23, "sustain": 33}
# The card 1285 sentence that card 1725 removed. Breast Support still carries it.
FORBIDS = "Do not take it with other amygdalin or B17 products."


def _approved_1725():
    raw = open(APPROVED_1725, "rb").read()
    assert hashlib.md5(raw).hexdigest() == APPROVED_1725_MD5
    lines = raw.decode("utf-8").split("\n")
    out = {}
    for slug, n in APPROVED_1725_LINES.items():
        assert lines[n - 1].startswith("> "), (slug, n)
        out[slug] = lines[n - 1][2:]   # drop the "> " quote mark
    return out


CARD_1725 = _approved_1725()

# Card 1871: the approved page, its md5, and where each caution sits in it:
# (the "### " heading line, the first quoted line, the last quoted line), counted from 1.
APPROVED_1871 = os.path.join(ROOT, "tests", "fixtures", "amygdalin-caution-card-1871-2026-12-31.md")
APPROVED_1871_MD5 = "2a465a5f0ef15044862936bfe76ef36b"
APPROVED_1871_LINES = {
    "rise--shine": ("Rise & Shine", 81, 83, 97),
    "vital-energy-be": ("Vital Energy Be", 99, 101, 115),
    "sustain": ("Sustain", 117, 119, 133),
    "breast-support": ("Breast Support", 135, 137, 148),
    "_cart_notice": ("The cart notice", 150, 154, 160),
}


def quote_at(lines, heading, h, first, last):
    """The "> " quote on lines first..last, under the heading on line h. A layout drift fails:
    the heading must be on line h, every line in the range quoted, and the lines either side
    not."""
    assert lines[h - 1] == "### " + heading, (heading, h)
    block = lines[first - 1:last]
    assert block and all(x.startswith("> ") for x in block), heading
    assert not lines[first - 2].startswith(">") and not lines[last].startswith(">"), heading
    assert not [x for x in lines[h:first - 1] if x.startswith(">")], heading
    return " ".join(x[2:] for x in block)


def _approved_1871():
    raw = open(APPROVED_1871, "rb").read()
    assert hashlib.md5(raw).hexdigest() == APPROVED_1871_MD5
    lines = raw.decode("utf-8").split("\n")
    return {slug: quote_at(lines, *where) for slug, where in APPROVED_1871_LINES.items()}


_CARD_1871_ALL = _approved_1871()
# The cart notice is held by tests/test_amygdalin_cart_notice_card_1728.py.
CARD_1871_CART_NOTICE = _CARD_1871_ALL.pop("_cart_notice")
CARD_1871 = _CARD_1871_ALL


# Card 1871's 100 mg paragraph (Breast Support's whole caution). sha256, so one changed
# character fails. P100_SHA above still pins the card 1285 paragraph it replaced.
P100_1871_SHA = "3be25f5155ea6154f12fcdbf77bf89affceea03c1cbea95133ddae0fe9b9d8d0"
# What card 1871 replaced on each page: card 1725's text on the three, card 1285's on
# Breast Support. Other tests that pin whole records swap this back to prove nothing else moved.
SUPERSEDED_BY_1871 = {**CARD_1725, "breast-support": paragraph("100")}


def current(slug):
    """The caution each product carries now: card 1871's text. Card 1871 superseded card
    1725's text (the three) and card 1285's (Breast Support); those stay pinned above as the
    record of what was replaced."""
    return CARD_1871[slug]


def _amygdalin_part(slug):
    before = PRODUCTS[slug][1]
    text = current(slug)
    if before:
        assert text.startswith(before + " "), slug
        return text[len(before) + 1:]
    return text


# Imported by tests/test_vinpocetine_pregnancy_caution.py, which pins the earlier line.
AMYGDALIN_BY_SLUG = {s: _amygdalin_part(s) for s in PRODUCTS}


def test_the_card_1725_text_keeps_the_earlier_line_and_drops_the_forbidding_sentence():
    assert set(CARD_1725) == {"sustain", "vital-energy-be", "rise--shine"}
    for slug, text in CARD_1725.items():
        assert text.startswith(VINPO + " "), slug
        assert text.count(VINPO) == 1, slug
        assert FORBIDS not in text, slug
        assert "One more amygdalin product the same day" not in text, slug
        assert "give about 145 mg of amygdalin a day." in text, slug
        assert "—" not in text, slug
    # Card 1871 superseded card 1285's text for Breast Support. It keeps the forbidding line.
    assert current("breast-support") != paragraph("100") and FORBIDS in current("breast-support")


# Each slug's dose sentence and ratio sentence in the card 1871 text, checked by hand against
# 23 mg: 15/23 = 0.65, 30/23 = 1.30, 100/23 = 4.35, 145/23 = 6.30.
RATIO_1871 = {
    "rise--shine": ("One dose gives about 15 mg of amygdalin.", "One dose is about two thirds of that."),
    "vital-energy-be": ("One dose gives about 30 mg of amygdalin.", "One dose is about a third over that."),
    "sustain": ("One dose gives about 100 mg of amygdalin.", "One dose is more than four times that."),
    "breast-support": ("One dose gives about 100 mg of amygdalin.", "One dose is more than four times that."),
}
LIMIT_1871 = ("The European Food Safety Authority sets a one-day cyanide limit of 20 micrograms "
              "per kilogram of body weight. That is about 23 mg of amygdalin for a 70 kg adult, "
              "and less for a lighter one.")
NO_DAILY_1871 = ("That limit covers one day only. The same authority found the evidence too "
                 "limited to set a limit for daily use, so there is none to compare against.")
COMBINED_1871 = "That is more than six times the one-day limit above."


@pytest.mark.parametrize("slug", sorted(PRODUCTS))
def test_the_card_1871_text_names_the_limit_and_the_ratio(slug):
    text = CARD_1871[slug]
    amount, ratio = RATIO_1871[slug]
    assert text.count(amount) == 1 and text.count(ratio) == 1, slug
    assert text.index(amount) < text.index(LIMIT_1871) < text.index(ratio) < text.index(NO_DAILY_1871)
    assert "published" not in text and "—" not in text, slug
    assert text.count("amygdalin, also called vitamin B17") == 1, slug
    before = PRODUCTS[slug][1]
    assert not before or text.startswith(before + " "), slug
    if slug == "breast-support":
        assert FORBIDS in text and "145 mg" not in text
    else:
        assert FORBIDS not in text
        assert "give about 145 mg of amygdalin a day. " + COMBINED_1871 in text, slug


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


def test_the_100_mg_paragraph_is_the_reports_text():
    assert hashlib.sha256(P100.encode()).hexdigest() == P100_SHA
    # Re-pinned for card 1871: the live 100 mg paragraph is the approved page's.
    assert hashlib.sha256(CARD_1871["breast-support"].encode()).hexdigest() == P100_1871_SHA
    assert current("breast-support") == CARD_1871["breast-support"]
    assert "—" not in "".join(paragraph(v) for v in VERSIONS)
    assert len(_sentences(P100)) == 12


@pytest.mark.parametrize("version", sorted(VERSIONS))
def test_each_version_differs_from_100_mg_only_where_allowed(version):
    base, got = _sentences(P100), _sentences(paragraph(version))
    amount, limit, added = VERSIONS[version]
    assert len(got) == len(base) + len(added)
    i_limit = base.index(LIMIT_100)
    # Drop the added sentences, which sit directly after the limit sentence.
    assert got[i_limit + 1:i_limit + 1 + len(added)] == added
    trimmed = got[:i_limit + 1] + got[i_limit + 1 + len(added):]
    diffs = {i for i, (a, b) in enumerate(zip(base, trimmed)) if a != b}
    assert diffs <= {base.index(AMOUNT_100), i_limit}
    assert trimmed[base.index(AMOUNT_100)] == amount and trimmed[i_limit] == limit


@pytest.mark.parametrize("slug", sorted(PRODUCTS))
def test_the_record_and_its_correction_carry_it(slug):
    p, c = _load("products.json")[slug], _load("products-manual-corrections.json")[slug]
    for r in (p, c):
        assert r["warning"] == current(slug)
        assert r["chat_caution"] is True
        assert r["warning"].count("amygdalin, also called vitamin B17") == 1
    before = PRODUCTS[slug][1]
    for s in _sentences(before) if before else []:
        assert s in p["warning"], s
    # The enrichment source carries no caution for these slugs, so it cannot bring the card
    # 1285 text back. If it ever carries one, it must be the current text.
    e = _load("products-enrich-clean.json").get(slug, {}).get("warning") or ""
    assert e in ("", current(slug)), slug


# Breast Support's entries as origin/main held them on 2026-12-28 (1118fde1). Card 1725 changed
# only the three vinpocetine products, so any change here fails. The sha256 values pin the
# committed copy itself, so editing the fixture to match a change also fails.
BREAST_SUPPORT_FIXTURE = os.path.join(ROOT, "tests", "fixtures", "breast-support-entries-2026-12-28.json")
BREAST_SUPPORT_SHA = {
    "products.json": "2596878d62abdab43db6034dc27a4cd85b4460a1ba7fd05a2fb779a8a1a9138a",
    "products-manual-corrections.json": "4ac137652476495e032d2cd74b94d6ceb6fd0cafbe973b5a94c04dc51463cf5d",
}


def _canon(entry):
    return json.dumps(entry, sort_keys=True, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize("name", sorted(BREAST_SUPPORT_SHA))
def test_breast_support_is_unchanged_in_both_files(name):
    pinned = json.load(open(BREAST_SUPPORT_FIXTURE, encoding="utf-8"))[name]
    assert hashlib.sha256(_canon(pinned)).hexdigest() == BREAST_SUPPORT_SHA[name]
    # Card 1871 (2026-12-31) replaced Breast Support's warning, and only that field. Every
    # other field must still match the 2026-12-28 copy byte for byte.
    assert pinned["warning"] == paragraph("100")
    expected_entry = dict(pinned, warning=CARD_1871["breast-support"])
    assert _canon(_load(name)["breast-support"]) == _canon(expected_entry)


# Was "agree on the card 1725 text" for the three; card 1871 superseded that text and adds
# Breast Support.
@pytest.mark.parametrize("slug", sorted(CARD_1871))
def test_the_record_and_its_correction_agree_on_the_card_1871_text(slug):
    # apply_enrichment.main() replays the corrections over products.json, and the app serves
    # products.json. Both must hold the approved text, or the next run changes the page.
    assert _load("products.json")[slug]["warning"] == CARD_1871[slug]
    assert _load("products-manual-corrections.json")[slug]["warning"] == CARD_1871[slug]


def test_b17_products_are_untouched():
    for slug in ("b17-max", "b17-syntropy"):
        w = _load("products.json")[slug].get("warning") or ""
        assert "about 100 mg of amygdalin" not in w and "note_card_1285" not in _load("products.json")[slug]


def test_a_rebuild_keeps_it(tmp_path, monkeypatch):
    from scripts import apply_enrichment as ae
    for name, attr in (("products.json", "PRODUCTS"), ("products-enrich-clean.json", "CLEAN"),
                       ("products-manual-corrections.json", "CORRECTIONS")):
        shutil.copy(os.path.join(ROOT, "data", name), tmp_path / name)
        monkeypatch.setattr(ae, attr, str(tmp_path / name))
    # Strip the caution from the seed, so only the corrections replay can restore it.
    seed = json.load(open(tmp_path / "products.json"))
    for slug in PRODUCTS:
        for k in ("warning", "chat_caution", "note_card_1285"):
            seed["products"][slug].pop(k, None)
    json.dump(seed, open(tmp_path / "products.json", "w"), indent=1, ensure_ascii=False)
    ae.main()
    rebuilt = json.load(open(tmp_path / "products.json"))["products"]
    for slug in PRODUCTS:
        assert rebuilt[slug]["warning"] == current(slug), slug
    for slug, text in CARD_1871.items():   # the approved page's exact text, card 1871
        assert rebuilt[slug]["warning"] == text, slug
        assert rebuilt[slug]["chat_caution"] is True, slug
    # A second run on its own output changes nothing: the paragraph is set, never appended,
    # so it is not doubled, and the flags hold (review round 2).
    first = {s: {k: rebuilt[s].get(k) for k in ("warning", "chat_caution", "note_card_1285")}
             for s in PRODUCTS}
    ae.main()
    again = json.load(open(tmp_path / "products.json"))["products"]
    for slug in PRODUCTS:
        got = {k: again[slug].get(k) for k in ("warning", "chat_caution", "note_card_1285")}
        assert got == first[slug], slug
        assert got["warning"].count("This formula contains amygdalin") == 1, slug
        assert got["warning"] == CARD_1871[slug], slug
        assert got["warning"].count("This formula contains vinpocetine") == (
            1 if PRODUCTS[slug][1] else 0), slug


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    monkeypatch.setenv("PINECONE_API_KEY", "pcsk_fake")
    import app as a
    importlib.reload(a)
    return a


@pytest.mark.parametrize("slug", sorted(PRODUCTS))
def test_the_store_page_caution_section_serves_it(appmod, slug):
    r = appmod.app.test_client().get(f"/begin/product-page-data/{slug}")
    assert r.status_code == 200
    secs = {s["id"]: s for s in r.get_json()["sections"]}
    body = secs["caution"]["body"]
    assert body == current(slug)
    assert AMYGDALIN_BY_SLUG[slug] in body
    before = PRODUCTS[slug][1]
    assert not before or body.startswith(before + " ")


NAMES = {"sustain": "Sustain", "breast-support": "Breast Support",
         "vital-energy-be": "Vital Energy Be", "rise--shine": "Rise & Shine"}


@pytest.mark.parametrize("slug", sorted(PRODUCTS))
def test_the_chat_quotes_it(appmod, slug):
    name = NAMES[slug]
    for q in (f"Is {name} safe in pregnancy?", f"Can I take {name} with vitamin C?"):
        block = appmod._named_product_facts(q)
        assert f"### {name}" in block, q
        assert "has no caution" not in block and f"carries no caution for {name}" not in block
        assert current(slug) in block, q


@pytest.mark.parametrize("member", [False, True])
@pytest.mark.parametrize("slug", sorted(PRODUCTS))
def test_the_live_chat_block_never_says_there_is_none(appmod, slug, member):
    name = NAMES[slug]
    block = appmod.named_product_facts_block(f"Is {name} safe in pregnancy?", member=member)
    assert f"### {name}" in block
    assert f"carries no caution for {name}" not in block and "has no caution" not in block
    if member:
        # The members' chat quotes the caution in full (Glen, 2026-11-01).
        assert f"Caution: {current(slug)}" in block
    else:
        # The public chat links it instead: the block says the caution applies, withholds its
        # words, and the answer gets a button that opens the page's Caution section, which
        # test_the_store_page_caution_section_serves_it holds to the full text.
        assert f"{name} has a caution on its product page that covers what the user asks about." in block
        assert AMYGDALIN_BY_SLUG[slug] not in block
        q = f"Is {name} safe in pregnancy?"
        assert slug in appmod._caution_link_slugs(q)
        url = appmod._caution_link_url(slug)
        assert url.endswith(f"/begin/product/{slug}#caution")
        assert url in json.dumps(appmod._caution_link_ctas(q), ensure_ascii=False)
