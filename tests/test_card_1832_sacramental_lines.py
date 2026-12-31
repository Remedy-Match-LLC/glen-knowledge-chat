"""Card 1832 (Glen, 2026-12-30): the dose lines above Order for Sustain, Vital Energy Be and
Rise & Shine, in the labels' own "Sacramental Healing" heading.

#2512 opted the three in with empty directions. This fills in the approved wording,
verbatim. The heading is the record's own `directions_label`, so nothing on another
product changes, and "Suggested use" never appears on these three lines.
"""
import importlib
import json
import pathlib
import subprocess

import pytest

from tests.test_dose_above_order import KEY, _fn, _node, _page, _src, _DOM

ROOT = pathlib.Path(__file__).resolve().parents[1]
# origin/main when this change was made: #2512 merged, wording still empty.
PINNED = "fb841b40bae14aa0d5d1e90be313fe6e1abf9c49"
HEADING = "Sacramental Healing"
# Glen's approved text, card 1832. Word for word: do not edit without his yes.
APPROVED = {
    "sustain": "1 capsule a day with dinner, or as guided.",
    "vital-energy-be": "1 capsule daily with lunch, or as guided. Synergistic with Microbiome.",
    "rise--shine": ("1 capsule daily in the morning with food, or as guided. "
                    "Synergistic with Microbiome."),
}
CHANGED = {"directions", "directions_label"}


@pytest.fixture
def appmod(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app as a
    importlib.reload(a)
    a.app.config["TESTING"] = True
    monkeypatch.setattr(a, "_product_card", lambda p: {})
    monkeypatch.setattr(a, "_product_how", lambda p: "")
    return a


def _load(name):
    d = json.loads((ROOT / "data" / name).read_text())
    return d.get("products", d)


def _pinned(name):
    r = subprocess.run(["git", "show", f"{PINNED}:data/{name}"], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip(f"{PINNED[:8]} not available")
    d = json.loads(r.stdout)
    return d.get("products", d)


# ── Data ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["products.json", "products-manual-corrections.json"])
def test_records_carry_the_approved_text_exactly(name):
    cat = _load(name)
    for s, text in APPROVED.items():
        assert cat[s]["directions"] == text, (name, s)
        assert cat[s]["directions_label"].strip() == HEADING, (name, s)
        assert "suggested use" not in json.dumps(cat[s]).lower(), (name, s)


def test_nothing_else_changed_against_pinned_main():
    """Only directions and directions_label, only on the three. Every other record, and
    every other field of the three, is exactly what PINNED held."""
    for name in ("products.json", "products-manual-corrections.json"):
        now, then = _load(name), _pinned(name)
        assert set(now) == set(then), name
        for s in now:
            if s in APPROVED:
                assert not (then[s].get("directions") or "").strip(), (name, s)
                assert {k: v for k, v in now[s].items() if k not in CHANGED} == then[s], (name, s)
            else:
                assert now[s] == then[s], (name, s)


def test_only_the_three_have_a_dose_line():
    cat = _load("products.json")
    shown = sorted(s for s, p in cat.items() if isinstance(p, dict)
                   and p.get("dose_visible") is True and (p.get("directions") or "").strip())
    assert shown == sorted(APPROVED)


# ── Page data and the rendered line ────────────────────────────────────────────

def test_page_data_for_the_three(appmod):
    for s, text in APPROVED.items():
        d = _page(appmod, s)[KEY]
        assert d["directions"] == text and d["directions_label"].strip() == HEADING, s


def test_no_other_served_page_sends_a_dose_line(appmod):
    c = appmod.app.test_client()
    seen = 0
    for s in appmod._PRODUCTS["products"]:
        if s in APPROVED or s.startswith("_") or appmod._superseded(s) in APPROVED:
            continue
        r = c.get(f"/begin/product-page-data/{s}")
        if r.status_code != 200:
            continue
        seen += 1
        assert KEY not in r.get_json(), s
    assert seen > 500


def _dose_line(data):
    """The page's own renderDoseLine: the first line's label and full text."""
    js = _DOM + _fn(_src(), "function renderDoseLine", "// ── Build persistent CTA block") + r"""
    var w = renderDoseLine(JSON.parse(process.argv[1]));
    var p = w.kids[0];
    console.log(JSON.stringify({n: w.kids.length, label: p.kids[0].textContent,
                                text: flat(w)}));
    """
    return _node(js, json.dumps(data))


@pytest.mark.parametrize("slug", sorted(APPROVED))
def test_rendered_dose_line_is_exact(appmod, slug):
    out = _dose_line(_page(appmod, slug))
    assert out["label"] == HEADING
    assert out["n"] == 1
    assert out["text"] == HEADING + " " + APPROVED[slug]
    assert "Suggested use" not in out["text"]


@pytest.mark.parametrize("slug", sorted(APPROVED))
def test_whats_inside_shows_the_same_line(appmod, slug):
    body = next(s for s in _page(appmod, slug)["sections"] if s["id"] == "ingredients")["body"]
    fn = _fn(_src(), "function renderIngredientsBody", "function renderComparisonBody")
    js = _DOM + fn + r"""
    var w=renderIngredientsBody(JSON.parse(process.argv[1]));
    console.log(JSON.stringify(w.kids.filter(function(k){
      return k.className==='sp-ing-directions'}).map(flat)));
    """
    assert _node(js, json.dumps(body)) == [HEADING + " " + APPROVED[slug]]
