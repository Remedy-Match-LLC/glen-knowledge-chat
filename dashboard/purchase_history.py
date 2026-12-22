"""Slug-keyed client purchase history backfilled from external sources
(FMP, GrooveKart). Separate from the live `orders` board. Feeds repertoire
seeding only. Pure: caller passes cx."""
from datetime import datetime, timedelta, timezone

def _norm(v): return (v or "").strip().lower()

def init_purchase_history_table(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS purchase_history (
        email TEXT NOT NULL, slug TEXT NOT NULL,
        purchased_at TEXT NOT NULL, source TEXT NOT NULL,
        source_ref TEXT NOT NULL,
        PRIMARY KEY (source, source_ref, slug))""")
    cx.execute("CREATE INDEX IF NOT EXISTS ix_ph_email ON purchase_history(email)")
    cx.commit()

def _default_resolve(slug):
    """Redirect a retired slug onto its live twin. Imported lazily: this module is
    otherwise pure (caller passes cx) and used in tests without the catalog."""
    from dashboard.products import superseded_slug
    return superseded_slug(slug)


def _canonical_emails(cx):
    """A merged address -> the surviving one, read once per rebuild (2026-12-22).

    A rebuild writes under the address the source holds. FileMaker keeps a merged
    client's old address, so every rebuild filed their history under it until the
    hourly merge sweep moved it back, and for that hour they had no purchases."""
    from dashboard.db import column_exists
    if not column_exists(cx, "email_aliases", "alias_email"):
        return lambda e: e
    amap = {_norm(a): _norm(c) for a, c in cx.execute(
        "SELECT alias_email, canonical_email FROM email_aliases").fetchall()}

    def canon(e):
        seen = set()
        while e in amap and e not in seen:   # chains, loop-safe
            seen.add(e)
            e = amap[e]
        return e
    return canon


def replace_source(cx, source, rows, *, resolve=None, allow_empty=False):
    """`resolve` defaults to the REAL catalog redirect, never a no-op — the 'groovekart'
    slice scrapes slugs out of storefront URLs and happily yields retired ones, and a
    dead slug stored here silently costs a member their repertoire reorder discount.

    Builds the storable set BEFORE touching the table. If it is empty and allow_empty is
    False, the DELETE is SKIPPED and 0 returned: an empty extraction almost always means
    the SOURCE failed (FMP projection tables not loaded, Gmail fetch errored, every slug
    filtered out), and wiping a whole slice on a source hiccup is unrecoverable. A caller
    that means to clear a slice passes allow_empty=True."""
    resolve = resolve or _default_resolve
    canon = _canonical_emails(cx)
    valid = []
    for email, slug, purchased_at, source_ref in rows:
        e, s = _norm(email), _norm(slug)
        e = canon(e)
        if not (e and s):
            continue
        s = _norm(resolve(s))
        if not s:
            continue
        valid.append((e, s, purchased_at, source, str(source_ref)))
    if not valid and not allow_empty:
        return 0
    cx.execute("DELETE FROM purchase_history WHERE source=?", (source,))
    n = 0
    for row in valid:
        if cx.execute("INSERT OR IGNORE INTO purchase_history"
                      "(email, slug, purchased_at, source, source_ref) VALUES (?,?,?,?,?)",
                      row).rowcount == 1:
            n += 1
    cx.commit()
    return n

def last_purchased(cx, email):
    """{slug: latest purchased_at} for this email, all dates. Read only."""
    return {r[0]: r[1] for r in cx.execute(
        "SELECT slug, MAX(purchased_at) FROM purchase_history WHERE email=? GROUP BY slug",
        (_norm(email),))}

def slugs_since(cx, email, window_days):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=int(window_days))).isoformat()
    return {r[0] for r in cx.execute(
        "SELECT DISTINCT slug FROM purchase_history WHERE email=? AND purchased_at>=?",
        (_norm(email), cutoff))}
