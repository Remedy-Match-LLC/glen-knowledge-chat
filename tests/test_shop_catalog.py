"""What the public store lists, how search matches, and how concern groups form."""
from dashboard import shop_catalog as sc

CATALOG = {
    "terrain-restore": {"slug": "terrain-restore", "name": "Terrain Restore",
                        "price_cents": 6997, "description": "gut terrain",
                        "ingredients": [{"name": "Humic acid"}]},
    "microbiome": {"slug": "microbiome", "name": "Microbiome", "price_cents": 6997,
                   "description": "flora", "image": "/static/product-photos/m.webp"},
    "info-page": {"slug": "info-page", "name": "Info Page", "info_only": True},
    "consult": {"slug": "consult", "name": "Consult", "service": True},
    # `competitor` on a product is the price comparison its own page shows, e.g. the Mithreal
    # cap against DefenderShield's. It marks our product, never a rival's.
    "mithreal-cap": {"slug": "mithreal-cap", "name": "Mithreal Cap", "price_cents": 5997,
                     "competitor": {"brand": "DefenderShield", "price_cents": 6499}},
    "electrolyte-mineral-manna": {"slug": "electrolyte-mineral-manna",
                                  "name": "Electrolyte Mineral Manna", "price_cents": 4997},
}


def get_product(slug):
    p = CATALOG.get(slug)
    return dict(p) if p else None


def test_listable_leaves_out_info_service_and_missing():
    assert sc.listable(get_product("terrain-restore"))
    for slug in ("info-page", "consult"):
        assert not sc.listable(get_product(slug))
    assert not sc.listable(None)


def test_card_links_the_new_product_page_and_keeps_the_image():
    c = sc.card(get_product("microbiome"))
    assert c == {"slug": "microbiome", "name": "Microbiome", "price_cents": 6997,
                 "image": "/static/product-photos/m.webp", "url": "/begin/product/microbiome"}


def test_card_falls_back_to_the_first_gallery_image_when_image_is_empty():
    product = {"slug": "nous-energy", "name": "Nous Energy", "price_cents": 5997,
               "images": [{"src": "/static/product-photos/nous-energy-1.webp", "alt": "Noni fruit"},
                          {"src": "/static/product-photos/nous-energy-2.webp", "alt": "Noni on lava rock"}]}
    c = sc.card(product)
    assert c["image"] == "/static/product-photos/nous-energy-1.webp"


def test_search_matches_name_description_and_ingredients():
    assert [c["slug"] for c in sc.search(CATALOG, get_product, "humic")] == ["terrain-restore"]
    assert [c["slug"] for c in sc.search(CATALOG, get_product, "FLORA")] == ["microbiome"]


def test_empty_search_lists_every_listable_product_by_name():
    slugs = [c["slug"] for c in sc.search(CATALOG, get_product, "")]
    assert slugs == ["electrolyte-mineral-manna", "microbiome", "mithreal-cap", "terrain-restore"]


def test_search_respects_the_limit():
    assert len(sc.search(CATALOG, get_product, "", limit=2)) == 2


def test_concern_groups_skip_unlistable_and_do_not_recommend_products():
    programs = [
        {"condition_key": "symptom-digestion", "label": "Digestive Discomfort / Bloating",
         "items": [{"slug": "microbiome"}, {"slug": "info-page"},
                   {"slug": "electrolyte-mineral-manna"}, {"slug": "terrain-restore"}]},
        {"condition_key": "empty", "label": "Nothing sellable", "items": [{"slug": "consult"}]},
    ]
    groups = sc.concern_groups(programs, get_product)
    assert groups == [{"key": "symptom-digestion", "label": "Digestive Discomfort / Bloating",
                       "slugs": ["microbiome", "terrain-restore"]}]


def test_a_product_with_a_price_comparison_is_listed():
    assert sc.listable(get_product("mithreal-cap"))


def test_a_waiting_list_product_shows_no_price():
    """Glen, card #1546 (2026-12-23): "Fix the shop listing now". A waitlist_only card
    leads to a page that takes no order, so it carries no price. Others keep theirs."""
    c = sc.card({"slug": "x", "name": "X", "price_cents": 7000, "waitlist_only": True})
    assert c["price_cents"] is None
    assert sc.card({"slug": "y", "name": "Y", "price_cents": 7000})["price_cents"] == 7000


def test_the_shop_page_omits_the_price_when_there_is_none():
    from pathlib import Path
    page = (Path(__file__).resolve().parent.parent / "static" / "shop.html").read_text()
    assert "(p.price_cents == null ? '' : '<span class=\"pr\">from ' + money(p.price_cents)" in page


def test_every_waiting_list_product_in_the_catalog_lists_without_a_price():
    import json
    from pathlib import Path
    prods = json.loads((Path(__file__).resolve().parent.parent / "data/products.json").read_text())["products"]
    wl = [s for s, p in prods.items() if isinstance(p, dict) and p.get("waitlist_only") and not p.get("inactive")]
    assert wl
    for s in wl:
        assert sc.card({**prods[s], "slug": s})["price_cents"] is None, s


def test_a_solution_page_card_shows_no_price_for_a_waiting_list():
    from dashboard import solution_pages as sp
    assert "sol-price" not in sp._card_html({"url": "/x", "name": "X", "price_cents": None, "image": ""})
    assert '<div class="sol-price">$70.00</div>' in sp._card_html(
        {"url": "/x", "name": "X", "price_cents": 7000, "image": ""})


def test_portal_search_gives_a_waiting_list_product_no_price():
    from dashboard import portal_search as ps
    prods = {"w": {"slug": "w", "name": "W", "price_cents": 7000, "waitlist_only": True},
             "o": {"slug": "o", "name": "O", "price_cents": 7000}}
    docs = {d["slug"]: d for d in ps.product_docs(
        prods, lambda s: prods.get(s), lambda s, p=None: not (p or prods[s]).get("waitlist_only"))}
    assert docs["w"]["price"] == "" and docs["o"]["price"] == "$70.00"


def test_the_shop_renderer_runs_with_and_without_a_price():
    """Runs shop.html's own renderCards in node: a null price leaves no price span and no
    "$0.00"; an ordinary product keeps "from $70.00"."""
    import re
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        import pytest
        pytest.skip("node not installed")
    page = (Path(__file__).resolve().parent.parent / "static" / "shop.html").read_text()
    money = re.search(r"function money\(c\)\{[^}]*\}", page).group(0)
    esc = re.search(r"function esc\(s\)\{.*?\n    \}", page, re.S) or re.search(r"function esc\([^)]*\)\s*\{[^}]*\}", page)
    render = re.search(r"function renderCards\(products\)\{.*?\n    \}", page, re.S).group(0)
    js = ("var status={}, grid={};" + money + "\n" + (esc.group(0) if esc else "function esc(s){return String(s);}") +
          "\n" + render + "\nrenderCards([{name:'W',url:'/w',price_cents:null,image:''},"
          "{name:'O',url:'/o',price_cents:7000,image:''}]);console.log(grid.innerHTML);")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    w, o = out.stdout.split("</a>")[:2]
    assert 'class="pr"' not in w and "$0.00" not in w
    assert '<span class="pr">from $70.00</span>' in o
