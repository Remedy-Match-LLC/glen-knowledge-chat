"""Card 1833, approved by Glen 2026-12-30: blank-amount rows on six product pages.

1. OcuFlow Bedtime: bilberry, grape OPC and hesperidin methyl chalcone (HMC) rows gone.
2. Macular Wellness Lutein and Zeaxanthin: both Salvianolic Acid B rows gone.
3. Macular Wellness Mesozeaxanthin: its Salvianolic Acid B rows gone (labels carried none
   since February 2026).
4. Macular Wellness Safranal and Crocin: Salvianolic Acid B shows 20 mg, the amount their
   October 2025 label and run both carry.

Every `warning` of the six stays byte-identical to origin/main at PIN, including the
warfarin/danshen sentence that names salvianolic acid B: Glen has not ruled on it. Every
other product, and every other key of the six, is unchanged from PIN too.

The checks are sha256 pins taken from PIN, so they hold in CI's shallow checkout. Where
PIN itself is available, the last tests re-derive the expected state from it."""
import copy
import hashlib
import json
import os
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

PIN = "fb841b40bae14aa0d5d1e90be313fe6e1abf9c49"   # origin/main when card 1833 was built

HMC = ("Hesperidin Methyl Chalcone HMC 5, 7, 3'-trihydroxy-4'-methoxyflavanone "
       "hesperitin-7-O-rutinoside Hesperitin glycoside glucosyl hesperidin Vitamin P "
       "hesperitin G-hesperidin Diosmin")
BILBERRY = "Bilberry 25% Anthocyanin Organic Extract"
GRAPE = "Grape Seed PCO Procyanidolic oligomers Vitis vinifera"
SAB, SAB20 = "Salvianolic Acid B", "Salvianolic Acid B 20%"

GONE = {
    "ocuflow-bedtime": [BILBERRY, GRAPE, HMC],
    "macular-wellness-lutein": [SAB20, SAB],
    "macular-wellness-zeaxanthin": [SAB20, SAB],
    "macular-wellness-mesozeaxanthin": [SAB, SAB20],
}
DOSED = {"macular-wellness-safranal": "20 mg", "macular-wellness-crocin": "20 mg"}
SIX = sorted(GONE) + sorted(DOSED)
# Card 1879 (Glen, 2027-01-01) changed Meso-Zeaxanthin after this card: card 1845's caution
# replaced its warning, and its rows and amounts were brought to the 7 December record (a
# list pinned in products-manual-corrections.json). The pins below are card 1833's, so that
# one slug is carved out of the warning, rest-of-record and list checks, and out of the
# corrections file's byte check. tests/test_card_1879_mesozeaxanthin.py checks it instead,
# including that its salvianolic rows stay off. test_3 below still holds for it.
SUPERSEDED_1879 = {"macular-wellness-mesozeaxanthin"}
STILL_1833 = [s for s in SIX if s not in SUPERSEDED_1879]

# sha256 of each `warning` string at PIN (UTF-8).
WARNING_AT_PIN = {
    "ocuflow-bedtime": "68ea8045a4cdf5299318d168fd3b2a221fa0a10a672b086ee8cfa34ada93d173",
    "macular-wellness-lutein": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "macular-wellness-zeaxanthin": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "macular-wellness-mesozeaxanthin": "a0063a6f9b4b6ddad023e234619872b9872ffe6f724203e1e6c00f4beac52e57",
    "macular-wellness-safranal": "fcf43f2e8b766fdbdbf2c192c63cd1a126a3e9f5fd406bca7ed05930dd7c8c30",
    "macular-wellness-crocin": "40be733e37c030fae0ab9f59b90e39cad8a2b82a8cd651cbef1cf80d152b36b7",
}
# sha256 of each of the six records without `ingredients`, at PIN (json.dumps sort_keys).
REST_AT_PIN = {
    "ocuflow-bedtime": "9c04c12889798c2a4c273de885cea0ba6ae7c0903b518f70fe218ce7f993f086",
    "macular-wellness-lutein": "99a57acc99bafe393d2536e89dd91a6f1209a7ecf9fd24c4fa9b470369b6ebb5",
    "macular-wellness-zeaxanthin": "cdb647df09419d4691f9e1eadc63f8ac76aa93144c32d2d9e5ca5268894bd0f4",
    "macular-wellness-mesozeaxanthin": "0a07d440605686c3f2e92d7aaf2a4d19b4cbdcf2c0d69a65f81d60fbcf8a9b57",
    "macular-wellness-safranal": "d65844fa53a0547cb0e9b7b40866b6995f0a528b80251266e4c3f2e21ca4d731",
    "macular-wellness-crocin": "37107faa532bde6da4b4b664e03af8335c6fa229b905fcc9fad90c20b673f063",
}
# sha256 of each of the six ingredient lists after card 1833: PIN's list less the rows above.
INGREDIENTS_AFTER = {
    "ocuflow-bedtime": "d5f6240af1535fb46ef009e0c4d228405f8f43b1656723625a91990e956c20c7",
    "macular-wellness-lutein": "1709ed66b92226695a26d1a712fbf6a5e1c93b32cee23667f1f9ec0d41703e3f",
    "macular-wellness-zeaxanthin": "196b0a254aebae18fc1d29cf94de3c7d18b2efbfd07db5f566ce99ac30744ad0",
    "macular-wellness-mesozeaxanthin": "27334c4b350b2ea800e9fbe8bcc4881be3dc255bfce479744e7c12eaf31fef26",
    "macular-wellness-safranal": "49e8eb375ef95f967f7c21c0410b7d879d8e0f306b746e4a9ea221deced1cf1c",
    "macular-wellness-crocin": "1ce8316dfa0b6c4e3636494147895221f06b504af3e5010314d57880cf7dc171",
}
# Every product but the six (1,104 records), and the file's top-level keys, at PIN.
OTHERS_AT_PIN = "a0e77573693b9479b79d5e8ad34316d883c932fccf308fcdcff4ee39eb7f9f2e"
OTHERS_COUNT = 1104
TOP_AT_PIN = "cea1b34e2c46ab854569479c3dc0f0160e225dc162638666d4bfbb4593cdfa58"
# Raw bytes of the files this card leaves alone, at PIN.
RAW_AT_PIN = {
    "products-manual-corrections.json": "fc7e38530a2f673117deab351163bb63157b09deea65a26865a05a1f5d8be6a8",
    "products-enrich-clean.json": "9a993dd708f74115a70fe45764628eb52e623ea6878a2e33eb7619a53ad33458",
}


def _h(o):
    return hashlib.sha256(json.dumps(o, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _doc():
    with open(os.path.join(DATA, "products.json"), encoding="utf-8") as f:
        return json.load(f)


def _products():
    return _doc()["products"]


def _rows(slug):
    return [(i.get("name"), i.get("dose")) for i in _products()[slug]["ingredients"]]


# ── 1 to 4, by name ──────────────────────────────────────────────────────────

def test_1_ocuflow_bedtime_loses_bilberry_grape_opc_and_hmc():
    names = [n for n, _ in _rows("ocuflow-bedtime")]
    for gone in (BILBERRY, GRAPE, HMC):
        assert gone not in names
    assert not [n for n in names if "hesperidin methyl chalcone" in n.lower()]
    assert not [n for n in names if "bilberry" in n.lower() or "grape seed" in n.lower()]
    # Its Salvianolic Acid B 20% row at 12 mg has an amount, and the card leaves it.
    assert (SAB20, "12 mg") in _rows("ocuflow-bedtime")


@pytest.mark.parametrize("slug", ["macular-wellness-lutein", "macular-wellness-zeaxanthin"])
def test_2_lutein_and_zeaxanthin_lose_both_salvianolic_rows(slug):
    assert not [n for n, _ in _rows(slug) if "salvianolic" in n.lower()]


def test_3_mesozeaxanthin_loses_its_salvianolic_rows():
    assert not [n for n, _ in _rows("macular-wellness-mesozeaxanthin") if "salvianolic" in n.lower()]


@pytest.mark.parametrize("slug", sorted(DOSED))
def test_4_safranal_and_crocin_show_salvianolic_acid_b_at_20_mg(slug):
    rows = [r for r in _rows(slug) if "salvianolic" in r[0].lower()]
    assert rows == [(SAB, DOSED[slug])]


# ── The warnings, byte for byte ──────────────────────────────────────────────

@pytest.mark.parametrize("slug", STILL_1833)
def test_warning_is_byte_identical_to_pin(slug):
    """Including the danshen sentence on the four that no longer list salvianolic acid B."""
    w = _products()[slug]["warning"]
    assert hashlib.sha256(w.encode("utf-8")).hexdigest() == WARNING_AT_PIN[slug]


# ── Nothing else changed ─────────────────────────────────────────────────────

@pytest.mark.parametrize("slug", STILL_1833)
def test_the_six_change_only_their_ingredient_lists(slug):
    p = copy.deepcopy(_products()[slug])
    p.pop("ingredients")
    assert _h(p) == REST_AT_PIN[slug]
    assert _h(_products()[slug]["ingredients"]) == INGREDIENTS_AFTER[slug]


def test_every_other_product_is_unchanged_from_pin():
    doc = _doc()
    others = {k: v for k, v in doc["products"].items() if k not in SIX}
    assert len(others) == OTHERS_COUNT
    assert _h(others) == OTHERS_AT_PIN
    assert _h({k: v for k, v in doc.items() if k != "products"}) == TOP_AT_PIN


@pytest.mark.parametrize("fname", sorted(RAW_AT_PIN))
def test_files_this_card_leaves_alone_are_byte_identical(fname):
    if fname == "products-manual-corrections.json":
        pytest.skip("card 1879 added a Meso-Zeaxanthin entry; checked without it below")
    with open(os.path.join(DATA, fname), "rb") as f:
        assert hashlib.sha256(f.read()).hexdigest() == RAW_AT_PIN[fname]


# products-manual-corrections.json without card 1879's Meso-Zeaxanthin entry, at PIN (json).
CORR_LESS_1879_AT_PIN = "6d880112d3c54c350a3611838b70bbea0ea96b47cd935d1d9e0278d0b1591bdf"


def test_corrections_are_pins_except_the_card_1879_entry():
    with open(os.path.join(DATA, "products-manual-corrections.json"), encoding="utf-8") as f:
        c = json.load(f)
    assert _h({k: v for k, v in c.items() if k not in SUPERSEDED_1879}) == CORR_LESS_1879_AT_PIN


# ── Re-derived from PIN itself, where the checkout has it ────────────────────

def _at_pin(name):
    try:
        out = subprocess.run(["git", "show", f"{PIN}:data/{name}"], cwd=ROOT,
                             capture_output=True, text=True, check=True).stdout
    except Exception:
        pytest.skip(f"{PIN[:8]} not in this checkout")
    return json.loads(out)


def test_pins_match_the_pinned_commit():
    """The hashes above are PIN's, not today's main: re-derive them from PIN."""
    old = _at_pin("products.json")
    P = old["products"]
    for slug in SIX:
        assert hashlib.sha256(P[slug]["warning"].encode("utf-8")).hexdigest() == WARNING_AT_PIN[slug]
        assert _h({k: v for k, v in P[slug].items() if k != "ingredients"}) == REST_AT_PIN[slug]
    assert _h({k: v for k, v in P.items() if k not in SIX}) == OTHERS_AT_PIN
    assert _h({k: v for k, v in old.items() if k != "products"}) == TOP_AT_PIN


@pytest.mark.parametrize("slug", STILL_1833)
def test_each_list_is_pins_list_less_the_ruled_rows(slug):
    """Order kept, every other row byte-identical, and only the named rows touched."""
    old = _at_pin("products.json")["products"][slug]["ingredients"]
    want = []
    for row in old:
        if row.get("name") in GONE.get(slug, []):
            continue
        row = dict(row)
        if slug in DOSED and row.get("name") == SAB:
            assert row["dose"] == ""          # blank at PIN: the run carried it, FileMaker did not
            row["dose"] = DOSED[slug]
        want.append(row)
    assert len(old) - len(want) == len(GONE.get(slug, []))
    assert _products()[slug]["ingredients"] == want
