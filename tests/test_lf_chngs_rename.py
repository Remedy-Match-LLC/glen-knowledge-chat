"""LF-CHNG was renamed LF-CHNGS on 2026-12-21. Remedies picked from FileMaker still carry
the old name, so the old name must bill, publish and dose as this product, never as a
plain Terrain Restore bottle (review round 1)."""
import json
import sqlite3

from dashboard import biofield_authoring as ba
from dashboard import biofield_invoice as bi
from dashboard import biofield_portal_publish as bp

SLUG = "lf-chng-flower-essence-in-terrain-restore"
OLD = "LF-CHNG Flower Essence in Terrain Restore"
NEW = "LF-CHNGS Flower Essence in Terrain Restore"


def _products():
    with open(ba._PRODUCTS_JSON) as f:
        return json.load(f)["products"]


def test_the_store_shows_the_new_name():
    p = _products()[SLUG]
    assert p["name"] == NEW
    assert p["pinecone_title"] == OLD


def test_both_names_bill_as_this_product():
    catalog = [{"slug": s, **p} for s, p in _products().items()]
    assert bi.resolve_line_slug(NEW, catalog) == SLUG
    assert bi.resolve_line_slug(OLD, catalog) == SLUG


def test_both_names_publish_as_this_product():
    catalog = _products()
    assert bp._match(NEW, catalog) == SLUG
    assert bp._match(OLD, catalog) == SLUG


def test_the_new_name_takes_the_filemaker_dose():
    cx = sqlite3.connect(":memory:")
    cx.execute("CREATE TABLE fmp_snap_products(product_name TEXT, dosage TEXT, "
               "dosage_freq TEXT, dosage_timing TEXT)")
    cx.execute("INSERT INTO fmp_snap_products VALUES (?,?,?,?)",
               (OLD, "10 drops", "3x day", "30 min before food"))
    want = {"dosage": "10 drops", "frequency": "3x day", "timing": "30 min before food"}
    assert ba.remedy_dosing(cx, NEW) == want
    assert ba.remedy_dosing(cx, OLD) == want
