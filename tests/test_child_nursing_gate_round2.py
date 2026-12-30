"""Card #1766, review round 2 on the child and nursing gate.

1. Recipe and run are checked per formulation, never merged by slug.
2. run_date is parsed strictly; a tie on the newest value with differing ingredients fails.
3. A line naming two different ingredients counts both names.
4. The newest run and its items come from one query.
5. A slower cache refresh never overwrites a newer one; the stamp is when the read began.
6. The cache is keyed by its sources."""
import json
import threading
import types

import pytest

from dashboard import child_nursing_allowlist as al
from tests.test_child_nursing_bottle_gate import CLEAN, gate  # noqa: F401

BLEND = "Bioavailability Blend"


# ── 1. per formulation ───────────────────────────────────────────────────────
def test_two_formulations_are_never_merged_into_one_clean_bottle(gate):  # noqa: F811
    """Formula 10 has the recipe and no run; formula 11 has the run and no recipe."""
    gate.db.execute("INSERT INTO formulations VALUES (11, ' 890', 'B17 Max copy', NULL)")
    gate.recipe(*CLEAN, form=10)
    gate.run(1, "2026-06-01", *CLEAN, form=11)
    assert gate.allowed() == set()


def test_a_slug_with_two_formulations_is_uncleared_even_if_both_pass(gate):  # noqa: F811
    gate.db.execute("INSERT INTO formulations VALUES (11, '890 ', 'B17 Max copy', NULL)")
    for form, rid in ((10, 1), (11, 2)):
        gate.recipe(*CLEAN, form=form)
        gate.run(rid, "2026-06-01", *CLEAN, form=form)
    assert gate.allowed() == set()


# ── 2. dates ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("bad", ["2025-02-30", "2026-01-01garbage", "2026-13-01", "2026-06-01T25:00:00", "1/2/2026"])
def test_an_invalid_run_date_leaves_the_newest_unknown(gate, bad):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.run(2, bad, *CLEAN, BLEND)
    assert gate.allowed() == set()


def test_timestamps_order_by_their_full_value(gate):  # noqa: F811
    """The later timestamp on the same day is the newest, whatever the ids."""
    gate.recipe(*CLEAN)
    gate.run(2, "2026-06-01T09:00:00", *CLEAN)
    gate.run(1, "2026-06-01T17:00:00", *CLEAN, BLEND)
    assert gate.allowed() == set()


def test_a_later_clean_timestamp_with_a_lower_id_is_the_newest(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01 17:00:00", *CLEAN)
    gate.run(2, "2026-06-01 09:00:00", *CLEAN, BLEND)
    assert gate.allowed() == {"b17-max"}


def test_a_tie_on_the_newest_date_with_different_ingredients_is_uncleared(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(2, "2026-06-01", *CLEAN, BLEND)
    gate.run(3, "2026-06-01", *CLEAN)
    assert gate.allowed() == set()


def test_a_tie_on_the_newest_date_with_the_same_ingredients_clears(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(2, "2026-06-01", *CLEAN)
    gate.run(3, "2026-06-01", *reversed(CLEAN))
    assert gate.allowed() == {"b17-max"}


# ── 3. two names on one line ─────────────────────────────────────────────────
def test_a_run_line_whose_label_differs_from_its_ingredient_counts_both(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", "Pangamic Acid")
    gate.db.execute("INSERT INTO production_run_items (production_run_id, item_type, ingredient_id, item_label) "
                    "VALUES (1, 'ingredient', 1, 'Bioavailability Blend')")
    assert gate.allowed() == set()


def test_a_run_line_whose_label_matches_its_ingredient_counts_once(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", "Pangamic Acid")
    gate.db.execute("INSERT INTO production_run_items (production_run_id, item_type, ingredient_id, item_label) "
                    "VALUES (1, 'ingredient', 1, ' amygdalin ')")
    assert gate.allowed() == {"b17-max"}


def test_a_recipe_line_whose_name_differs_from_its_linked_ingredient_counts_both(gate):  # noqa: F811
    gate.recipe("Pangamic Acid")
    gate.db.execute("INSERT INTO formulation_items (formulation_id, ingredient_id, ingredient_name) "
                    "VALUES (10, 3, 'Amygdalin')")
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == set()


def test_a_recipe_line_whose_name_matches_its_linked_ingredient_counts_once(gate):  # noqa: F811
    gate.recipe("Pangamic Acid")
    gate.db.execute("INSERT INTO formulation_items (formulation_id, ingredient_id, ingredient_name) "
                    "VALUES (10, 1, 'AMYGDALIN')")
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == {"b17-max"}


# ── 4. one query for the run and its items ───────────────────────────────────
def test_the_newest_run_and_its_items_are_read_in_one_statement(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    seen = []
    gate.db.set_trace_callback(seen.append)
    try:
        assert gate.allowed() == {"b17-max"}
    finally:
        gate.db.set_trace_callback(None)
    runs = [q for q in seen if "production_run" in q]
    assert len(runs) == 1 and "production_runs" in runs[0] and "production_run_items" in runs[0], runs


# ── 5 and 6. the cache ───────────────────────────────────────────────────────
class _Cx:
    """A connection whose read returns a fixed bottle map, through read_bottles."""
    def __init__(self, got, before=None):
        self.got, self.before = got, before

    def __enter__(self):
        if self.before:
            self.before()
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture()
def fake_read(monkeypatch, tmp_path):
    monkeypatch.setitem(al._CACHE, "recipes", None)
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"products": {}}))
    monkeypatch.setattr(al, "read_bottles", lambda cx, products: cx.got)
    return p


def test_a_slower_refresh_never_overwrites_a_newer_one(fake_read):
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        assert release.wait(5)
    old = _Cx({"old": 1}, before=slow)
    new = _Cx({"new": 1})
    box = {}

    def connect():
        return box.pop("next")
    box["next"] = old
    t = threading.Thread(target=lambda: box.setdefault("slow", al.recipes(connect, fake_read)))
    t.start()
    assert started.wait(5)
    al._CACHE["recipes"] = None                 # expired while the slow read was out
    box["next"] = new
    assert al.recipes(connect, fake_read) == {"new": 1}
    release.set()
    t.join(5)
    assert box["slow"] == {"old": 1}             # its own caller still gets its read
    box["next"] = _Cx({"third": 1})
    assert al.recipes(connect, fake_read) == {"new": 1}      # the cache kept the newer one


def test_the_cache_is_stamped_when_the_read_began(fake_read, monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(al, "time", types.SimpleNamespace(monotonic=lambda: clock["t"]))

    def slow():
        clock["t"] += 250                       # the read takes 250 seconds
    al.recipes(lambda: _Cx({"a": 1}, before=slow), fake_read)
    assert al._CACHE["recipes_at"] == 1000.0


def test_a_different_products_file_is_not_served_another_files_result(fake_read, tmp_path, monkeypatch):
    """Round 3: the SAME connect for both calls, so only the products path differs."""
    monkeypatch.setattr(al, "read_bottles", lambda cx, products: dict(products))
    fake_read.write_text(json.dumps({"products": {"a": 1}}))
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"products": {"b": 1}}))
    connect = (lambda got: (lambda: _Cx(got)))(None)
    assert al.recipes(connect, fake_read) == {"a": 1}
    assert al.recipes(connect, other) == {"b": 1}


def test_a_different_connection_is_not_served_another_connections_result(fake_read):
    a = (lambda got: (lambda: _Cx(got)))({"a": 1})
    b = (lambda got: (lambda: _Cx(got)))({"b": 1})
    assert al.recipes(a, fake_read) == {"a": 1}
    assert al.recipes(b, fake_read) == {"b": 1}


def test_the_same_source_rebuilt_each_call_still_hits_the_cache(fake_read):
    """app.py builds `lambda: db.connect(LOG_DB)` afresh on every call: it must still cache."""
    calls = []
    target = {"a": 1}

    def make():
        return lambda: calls.append(1) or _Cx(target)
    assert al.recipes(make(), fake_read) == {"a": 1}
    assert al.recipes(make(), fake_read) == {"a": 1}
    assert len(calls) == 1


# ── round 3 ──────────────────────────────────────────────────────────────────
def test_a_line_typed_material_that_carries_an_ingredient_id_counts(gate):  # noqa: F811
    """Only material_id set AND ingredient_id null is a material. An ingredient_id wins."""
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.db.execute("INSERT INTO production_run_items (production_run_id, item_type, ingredient_id, material_id) "
                    "VALUES (1, 'material', 3, 7)")
    assert gate.allowed() == set()


def test_a_line_typed_material_with_no_material_id_counts(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.db.execute("INSERT INTO production_run_items (production_run_id, item_type, item_label) "
                    "VALUES (1, 'material', 'Bioavailability Blend')")
    assert gate.allowed() == set()


def test_a_material_id_line_with_no_ingredient_id_is_a_material_whatever_its_type(gate):  # noqa: F811
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.db.execute("INSERT INTO production_run_items (production_run_id, item_type, material_id, item_label) "
                    "VALUES (1, NULL, 7, 'Plantcaps')")
    assert gate.allowed() == {"b17-max"}


def test_a_run_dated_in_the_future_leaves_the_newest_unknown(gate, monkeypatch):  # noqa: F811
    from datetime import datetime, timezone
    monkeypatch.setattr(al, "_utcnow", lambda: datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc))
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    gate.run(2, "2027-01-01", *CLEAN)               # beyond today plus one day
    assert gate.allowed() == set()


def test_a_run_dated_within_the_one_day_margin_is_accepted(gate, monkeypatch):  # noqa: F811
    from datetime import datetime, timezone
    monkeypatch.setattr(al, "_utcnow", lambda: datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc))
    gate.recipe(*CLEAN)
    gate.run(1, "2026-12-31", *CLEAN)
    gate.run(2, "2026-12-31T10:00:00+00:00", *CLEAN)
    assert gate.allowed() == set()                  # a naive and an aware date cannot be compared
    gate.db.execute("DELETE FROM production_runs WHERE id=2")
    assert gate.allowed() == {"b17-max"}


def test_a_future_timestamp_with_a_timezone_is_rejected(gate, monkeypatch):  # noqa: F811
    from datetime import datetime, timezone
    monkeypatch.setattr(al, "_utcnow", lambda: datetime(2026, 12, 30, 20, 0, tzinfo=timezone.utc))
    gate.recipe(*CLEAN)
    gate.run(1, "2027-01-02T00:00:00+00:00", *CLEAN)
    assert gate.allowed() == set()


# ── round 4: an orphan run clears nothing ────────────────────────────────────
def test_any_run_with_no_formulation_clears_nothing(gate):  # noqa: F811
    """A run that failed to link to its formula may be the newest run of any product."""
    gate.recipe(*CLEAN)
    gate.run(1, "2026-06-01", *CLEAN)
    assert gate.allowed() == {"b17-max"}
    gate.db.execute("INSERT INTO production_runs (id, formulation_id, run_date) VALUES (2, NULL, '2026-07-01')")
    assert gate.allowed() == set()
