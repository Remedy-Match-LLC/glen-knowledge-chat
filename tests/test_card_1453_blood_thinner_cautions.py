"""Card #1453: each of the ten approved cautions is live, and survives the corrections replay."""
import copy
import json
import os

import pytest

from tests.card_1453_warnings import WARNINGS

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def _load(name):
    d = json.load(open(os.path.join(DATA, name)))
    return d.get("products", d)


def test_all_ten_slugs():
    assert len(WARNINGS) == 10 and "macular-wellness-safranal" in WARNINGS


# Card 1845 (Glen, 2026-12-31, "Go ahead with it.") approved new caution text on these two.
# Their text is pinned in test_bleeding_caution_card_1845.py.
SUPERSEDED = {"macular-wellness-lutein", "macular-wellness-zeaxanthin"}
LIVE = sorted(set(WARNINGS) - SUPERSEDED)


def test_only_card_1845_supersedes_card_1453():
    assert SUPERSEDED <= set(WARNINGS) and len(LIVE) == 8


@pytest.mark.parametrize("slug", LIVE)
def test_the_record_carries_the_approved_text(slug):
    assert _load("products.json")[slug]["warning"] == WARNINGS[slug]


@pytest.mark.parametrize("slug", LIVE)
def test_the_replay_never_restores_old_text(slug):
    from scripts.apply_enrichment import apply_corrections
    p = {slug: copy.deepcopy(_load("products.json")[slug])}
    corr = _load("products-manual-corrections.json")
    if slug in corr:
        apply_corrections(p, {slug: corr[slug]})
    assert p[slug]["warning"] == WARNINGS[slug]
