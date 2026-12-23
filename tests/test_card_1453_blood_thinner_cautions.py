"""Card #1453: each of the nine approved cautions is live, and survives the corrections replay."""
import copy
import json
import os

import pytest

from tests.card_1453_warnings import WARNINGS

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def _load(name):
    d = json.load(open(os.path.join(DATA, name)))
    return d.get("products", d)


def test_nine_slugs_and_safranal_held_out():
    assert len(WARNINGS) == 9 and "macular-wellness-safranal" not in WARNINGS


@pytest.mark.parametrize("slug", sorted(WARNINGS))
def test_the_record_carries_the_approved_text(slug):
    assert _load("products.json")[slug]["warning"] == WARNINGS[slug]


@pytest.mark.parametrize("slug", sorted(WARNINGS))
def test_the_replay_never_restores_old_text(slug):
    from scripts.apply_enrichment import apply_corrections
    p = {slug: copy.deepcopy(_load("products.json")[slug])}
    corr = _load("products-manual-corrections.json")
    if slug in corr:
        apply_corrections(p, {slug: corr[slug]})
    assert p[slug]["warning"] == WARNINGS[slug]
