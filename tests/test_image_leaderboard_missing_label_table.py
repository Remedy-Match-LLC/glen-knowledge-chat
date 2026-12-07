"""/console/image-leaderboard 500'd on prod, 7 Dec 2026: _labels caught a SELECT on a missing
table, which on Postgres leaves the transaction aborted, so the next query raised
InFailedSqlTransaction. A missing table must be detected without running a failing query."""
import sqlite3

from dashboard import sales_image_leaderboard as lb


class _AbortingCx:
    """Acts like a Postgres connection: one failed statement poisons every later one."""
    def __init__(self):
        self.cx = sqlite3.connect(":memory:")
        self.aborted = False

    def execute(self, sql, args=()):
        if self.aborted:
            raise RuntimeError("InFailedSqlTransaction")
        try:
            return self.cx.execute(sql, args)
        except sqlite3.OperationalError:
            self.aborted = True
            raise

    def commit(self):
        self.cx.commit()


def test_a_missing_label_table_leaves_the_transaction_usable():
    cx = _AbortingCx()
    assert lb._labels(cx, "sales_prompt_variations") == {}
    assert cx.aborted is False
    assert cx.execute("SELECT 1").fetchone() == (1,)


def test_labels_still_read_when_the_table_exists():
    cx = sqlite3.connect(":memory:")
    cx.execute("CREATE TABLE sales_image_models (id INTEGER, label TEXT)")
    cx.execute("INSERT INTO sales_image_models VALUES (1, 'Flux')")
    assert lb._labels(cx, "sales_image_models") == {1: "Flux"}
