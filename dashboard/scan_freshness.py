"""Server-side mirror of e4l scan freshness (email -> latest scan date), pushed from
the local e4l ingestion, so the Biofield gate can auto-verify a fresh voice scan."""

def init_table(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS scan_freshness (
        email TEXT PRIMARY KEY, last_scan_date TEXT, updated_at TEXT)""")
    cx.commit()

def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def upsert(cx, rows):
    """rows: [{email, last_scan_date}]. Keeps the NEWEST date per email (ISO dates sort lexically).

    A CASE, not MAX(a, b): two-argument MAX is SQLite only. On Postgres it raised
    UndefinedFunction, so every push returned 500 and nothing was stored (found 3 Dec 2026)."""
    for r in rows or []:
        email = (r.get("email") or "").strip().lower()
        d = (r.get("last_scan_date") or "").strip()
        if not email or not d:
            continue
        cx.execute("""INSERT INTO scan_freshness (email, last_scan_date, updated_at)
                      VALUES (?,?,?)
                      ON CONFLICT(email) DO UPDATE SET
                        last_scan_date=CASE
                          WHEN scan_freshness.last_scan_date IS NULL
                            OR excluded.last_scan_date > scan_freshness.last_scan_date
                          THEN excluded.last_scan_date
                          ELSE scan_freshness.last_scan_date END,
                        updated_at=excluded.updated_at""",
                   (email, d, _now()))
    cx.commit()

def new_scanners(cx, rows):
    """Emails in `rows` whose scan is NEW — no stored row, or a date newer than
    the stored one. MUST be called BEFORE upsert(), which is what makes "new"
    meaningful.

    Exists so a caller can react to a scan actually arriving. The ingest is a
    cron that re-sends the same rows every run (up to 5000 at a time), so
    reacting per row would fire on every unchanged record forever."""
    out = []
    seen = set()
    for r in rows or []:
        email = (r.get("email") or "").strip().lower()
        d = (r.get("last_scan_date") or "").strip()
        if not email or not d or email in seen:
            continue
        seen.add(email)
        prior = latest_scan_date(cx, email)
        if not prior or d > prior:     # ISO dates sort lexically, as upsert relies on
            out.append(email)
    return out


def latest_scan_date(cx, email):
    row = cx.execute("SELECT last_scan_date FROM scan_freshness WHERE email=lower(?)",
                     (str(email or "").strip(),)).fetchone()
    return row[0] if row else None

def is_fresh(cx, email, *, today, window_days=7):
    d = latest_scan_date(cx, email)
    if not d:
        return False
    from datetime import date
    try:
        sd = date.fromisoformat(d); td = date.fromisoformat(today)
    except ValueError:
        return False
    return 0 <= (td - sd).days <= window_days
