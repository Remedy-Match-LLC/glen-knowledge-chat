"""A rebuild files a merged client's purchases under their current address (2026-12-22).

FileMaker keeps a merged client's old address. Rebuilds wrote under it, so for up to an
hour, until the merge sweep ran, the member had no purchase history and a reconcile
judged them wrongly."""
import sqlite3

from dashboard import purchase_history as ph, person_aliases as pa


def _cx():
    cx = sqlite3.connect(":memory:")
    ph.init_purchase_history_table(cx)
    pa.init_tables(cx)   # the real alias table
    return cx


def test_rows_under_a_merged_address_land_on_the_survivor():
    cx = _cx()
    pa.add_alias(cx, "old@x.com", "new@x.com", 1)
    ph.replace_source(cx, "fmp", [(" Old@X.com ", "a-slug", "2026-03-01", "1"),
                                  ("other@x.com", "b-slug", "2026-03-01", "2")], resolve=lambda s: s)
    rows = sorted(cx.execute("SELECT email, slug FROM purchase_history").fetchall())
    assert rows == [("new@x.com", "a-slug"), ("other@x.com", "b-slug")]
    assert ph.slugs_since(cx, "new@x.com", 3650) == {"a-slug"}


def test_a_chain_of_merges_and_a_loop_both_end():
    cx = _cx()
    pa.add_alias(cx, "a@x.com", "b@x.com", 1)
    pa.add_alias(cx, "b@x.com", "c@x.com", 2)
    # A loop cannot be made through add_alias; write it raw to prove the walk ends.
    cols = [r[1] for r in cx.execute("PRAGMA table_info(email_aliases)").fetchall()]
    for a, c in (("p@x.com", "q@x.com"), ("q@x.com", "p@x.com")):
        vals = {"alias_email": a, "canonical_email": c}
        vals.update({k: "x" for k in cols if k not in vals})
        cx.execute(f"INSERT INTO email_aliases ({','.join(vals)}) VALUES ({','.join('?' * len(vals))})", list(vals.values()))
    ph.replace_source(cx, "fmp", [("a@x.com", "s1", "2026-01-01", "1"), ("p@x.com", "s2", "2026-01-01", "2")],
                      resolve=lambda s: s)
    got = dict(cx.execute("SELECT slug, email FROM purchase_history").fetchall())
    assert got["s1"] == "c@x.com" and got["s2"] in ("p@x.com", "q@x.com")


def test_no_alias_table_changes_nothing():
    cx = sqlite3.connect(":memory:")
    ph.init_purchase_history_table(cx)
    ph.replace_source(cx, "fmp", [("Ann@x.com", "s", "2026-01-01", "1")], resolve=lambda s: s)
    assert cx.execute("SELECT email FROM purchase_history").fetchone()[0] == "ann@x.com"
