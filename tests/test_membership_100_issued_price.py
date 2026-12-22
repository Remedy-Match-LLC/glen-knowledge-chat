"""Card #1428 (Glen, 22 Dec 2026): the Membership invoice line is now $100. It was $99.

Nothing already sold may change. An invoice that already carries a Membership line at
$99 keeps $99 through an edit, paid or unpaid. A new Membership line is $100.
"""
import pytest

from tests import test_whole_dollar_open_invoice as W


def _real_catalog_app(tmp_path, monkeypatch, **kw):
    appmod, client, db = W._app(tmp_path, monkeypatch, slug="membership", **kw)
    # Use the real catalog, not the fixture's stand-in product.
    real = appmod._PRODUCTS["products"]["membership"]
    monkeypatch.setattr(appmod, "_get_product",
                        lambda s: dict(real, slug="membership") if s == "membership" else None)
    return appmod, client, db


def test_the_catalog_membership_line_is_100(tmp_path, monkeypatch):
    appmod, _, _ = _real_catalog_app(tmp_path, monkeypatch)
    assert appmod._PRODUCTS["products"]["membership"]["price_cents"] == 10000


@pytest.mark.parametrize("pay_status", ["unpaid", "paid"])
def test_an_existing_99_membership_line_keeps_99_through_an_edit(tmp_path, monkeypatch,
                                                                 pay_status):
    _, client, db = _real_catalog_app(tmp_path, monkeypatch, unit_cents=9900,
                                      pay_status=pay_status)
    W._edit(client, [{"slug": "membership", "qty": 1}])
    o = W._order(db)
    assert o["items"][0]["unit_cents"] == 9900
    assert o["total_cents"] == 9900


def test_a_new_membership_line_is_100(tmp_path, monkeypatch):
    appmod, _, _ = _real_catalog_app(tmp_path, monkeypatch)
    out = appmod._price_inhouse_invoice([{"slug": "membership", "qty": 1}],
                                        email="new@x.com", pickup=True, ship={})
    assert out["items_rec"][0]["unit_cents"] == 10000
