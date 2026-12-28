"""Amygdalin warning on four product pages, scaled to each product's amount.

Glen approved the warning principle on card 1285 ("Go ahead with it.") and card 1290 ("scaled
to the amount."), 28 Dec 2026. The sentences are from the report
YouCloned/Reports/three-missing-warnings-2026-12-16.md (md5 df392e2f813716dcfbae71cfde8114c8):
the 100 mg paragraph, then the 30 mg and 15 mg versions, which change only the amount and the
limit sentence. Rise & Shine adds one sentence after its limit sentence.

Each product keeps its earlier caution (the vinpocetine line on three of them), then one space,
then the amygdalin paragraph. Breast Support had no caution at all, so the paragraph is its
whole caution, and its chat caution is switched on.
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


# Imported by tests/test_vinpocetine_pregnancy_caution.py, which pins the earlier line.
AMYGDALIN_BY_SLUG = {s: paragraph(v) for s, (v, _) in PRODUCTS.items()}


def _load(name):
    d = json.load(open(os.path.join(ROOT, "data", name), encoding="utf-8"))
    return d.get("products", d)


def test_the_100_mg_paragraph_is_the_reports_text():
    assert hashlib.sha256(P100.encode()).hexdigest() == P100_SHA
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
        assert r["warning"] == expected(slug)
        assert r["chat_caution"] is True
        assert r["warning"].count("amygdalin, also called vitamin B17") == 1
    before = PRODUCTS[slug][1]
    for s in _sentences(before) if before else []:
        assert s in p["warning"], s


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
        assert rebuilt[slug]["warning"] == expected(slug), slug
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
    assert body == expected(slug)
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
        assert expected(slug) in block, q


@pytest.mark.parametrize("member", [False, True])
@pytest.mark.parametrize("slug", sorted(PRODUCTS))
def test_the_live_chat_block_never_says_there_is_none(appmod, slug, member):
    name = NAMES[slug]
    block = appmod.named_product_facts_block(f"Is {name} safe in pregnancy?", member=member)
    assert f"### {name}" in block
    assert f"carries no caution for {name}" not in block and "has no caution" not in block
    if member:
        # The members' chat quotes the caution in full (Glen, 2026-11-01).
        assert f"Caution: {expected(slug)}" in block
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
