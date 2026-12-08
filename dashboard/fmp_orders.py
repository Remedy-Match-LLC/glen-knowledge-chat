"""FMP client order history — read-only reference import.

One projection schema (4 TEXT tables) built from the already-exported FileMaker
CSVs, used identically for the local lookup and the prod push, so the lookup
logic is the same in both places.

PRIVACY: the projection carries ONLY names, company, email, phone, addresses,
and order data (dates / amounts / line items / status). It deliberately excludes
every clinical field in the FMP client master (diagnose1..3, dob, gender,
doctor, notes, biofield/causal-chain). The fixed column lists below ARE the
privacy boundary.

Ship-to is client-level, not per-order: FMP invoices carry no ship-to FK and
clients_address links to the client only. Addresses are surfaced as
"on file for this client", not per-order.

stdlib-only (csv, json, sqlite3, os) so it is offline-testable.
"""

import csv
import json
import os

_CLIENT_COLS = ["id_pk", "name_first", "name_last", "company", "email",
                "phone_res", "phone_cell", "phone_business"]
_INV_COLS    = ["id_pk", "id_fk_client", "invoice_date", "status",
                "subtotal", "total", "shipping", "outstanding"]
_ITEM_COLS   = ["id_pk", "id_fk_invoice", "id_fk_product", "description",
                "qty", "price", "ext_price"]
_ADDR_COLS   = ["id_pk", "id_fk_client", "type", "street", "city",
                "province", "postal_code", "country"]

# FMP CSV column -> projection column (only where the names differ).
# NOTE: status comes from `closed` (the real status flag, e.g. "Active") — NOT
# `zcRecordStatus` (a FileMaker record-position calc). outstanding comes from
# `zc_overdue_balance` (per-invoice) — NOT `zs_ar_os_total` (a client-level AR
# summary repeated on every row).
_INV_MAP  = {"closed": "status", "zc_invoice_subtotal": "subtotal",
             "zc_invoice_total": "total", "shipping_fee": "shipping",
             "zc_overdue_balance": "outstanding"}
_ITEM_MAP = {"zc_ext_price": "ext_price"}
_ADDR_MAP = {"address_street": "street", "address_city": "city",
             "address_province": "province", "address_postal_code": "postal_code",
             "address_country": "country"}

_TABLES = {
    "fmp_clients": _CLIENT_COLS,
    "fmp_invoices": _INV_COLS,
    "fmp_invoice_items": _ITEM_COLS,
    "fmp_client_addresses": _ADDR_COLS,
}


def ensure_tables(cx):
    for t, cols in _TABLES.items():
        cx.execute(f"CREATE TABLE IF NOT EXISTS {t} ("
                   + ", ".join(f"{c} TEXT" for c in cols) + ")")
    ensure_indexes(cx)
    ensure_links_table(cx)


def ensure_links_table(cx):
    """FileMaker clients linked to an app person's email by exact unique name (Glen,
    card #844, 2026-12-08). Kept apart from fmp_clients because an ingest merges that
    table by id and would overwrite anything written into it.

    One email links one client: a second link for the same email is refused by the
    database, so one person can never be shown two FileMaker clients' invoices by a
    link. dashboard/fmp_client_links.py makes the links."""
    cx.execute("""CREATE TABLE IF NOT EXISTS fmp_client_links (
        fmp_client_id TEXT PRIMARY KEY,
        email         TEXT NOT NULL,
        name_key      TEXT NOT NULL,
        source        TEXT,
        created_at    TEXT)""")
    cx.execute("CREATE UNIQUE INDEX IF NOT EXISTS uq_fmp_client_links_email "
               "ON fmp_client_links(lower(email))")


def ensure_indexes(cx):
    """Indexes for the client-portal invoice-history read path.

    The projection is large and otherwise performs a full client scan followed
    by one full invoice-item scan per historical invoice.
    """
    cx.execute("CREATE INDEX IF NOT EXISTS idx_fmp_clients_email_lower "
               "ON fmp_clients(lower(email))")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_fmp_invoices_client "
               "ON fmp_invoices(id_fk_client)")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_fmp_invoice_items_invoice "
               "ON fmp_invoice_items(id_fk_invoice)")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_fmp_addresses_client "
               "ON fmp_client_addresses(id_fk_client)")


def _replace(cx, table, cols, rows):
    """DESTRUCTIVE full rebuild. Drops the table and everything in it.

    Only correct when the payload is the ONLY source for this table, which it is
    not: see _merge. Kept for a deliberate rebuild, never the default.
    """
    cx.execute(f"DROP TABLE IF EXISTS {table}")
    cx.execute(f"CREATE TABLE {table} (" + ", ".join(f"{c} TEXT" for c in cols) + ")")
    ph = ",".join("?" * len(cols))
    cx.executemany(f"INSERT INTO {table} VALUES ({ph})", rows)
    return len(rows)


def _merge(cx, table, cols, rows):
    """Upsert by `id_pk`, leaving every row the payload does not mention alone.

    WHY THIS IS THE DEFAULT. These four tables are a UNION of two sources:
    this projection (Remedy Match.fmp12, replaced wholesale) and
    `legacy_fmp_invoices` (Healing Oasis Invoices.fmp12, which only ever appends).
    So a drop-and-rebuild from one source silently deletes the other's rows.

    Measured 2026-09-11 before this existed: a fresh export carried 483 invoices
    while production held about 16,300, the rest being 15,822 legacy invoices going
    back to 1999-05-21. An ingest would have destroyed all of them, and they could
    NOT have been rebuilt: `legacy_fmp_invoices.build_payload` needs an invoice
    summary carrying Contact ID, and the only retained legacy files are line items
    with no Contact ID. That history lives solely inside a FileMaker file.

    Delete-then-insert per incoming key rather than ON CONFLICT, because these
    tables carry no unique constraint and the legacy source is known to contain
    duplicate invoice ids. A UNIQUE index would fail to create on live data.
    """
    ph = ",".join("?" * len(cols))
    rows = [tuple(r) for r in rows]
    keys = [r[0] for r in rows if r and r[0] not in (None, "")]
    # Chunked so a large payload cannot exceed SQLite's variable limit.
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        cx.execute(f"DELETE FROM {table} WHERE {cols[0]} IN "
                   f"({','.join('?' * len(chunk))})", chunk)
    cx.executemany(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({ph})", rows)
    return len(rows)


def _iso_date(s):
    """Normalize an FMP date to sortable ISO 'YYYY-MM-DD'. FMP exports
    'M/D/YYYY'; pass through values already ISO; leave anything unparseable
    as-is (it just sorts to one end)."""
    s = (s or "").strip()
    if not s:
        return ""
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s  # already ISO
    parts = s.split("/")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        m, d, y = parts
        return f"{int(y):04d}-{int(m):02d}-{int(d):02d}"
    return s


def _csv_rows(path, cols, colmap):
    """Read `path`, returning row tuples in `cols` order. Each projection col is
    read from its CSV source name (colmap maps the differing names; same-named
    cols are read directly).

    NUL bytes are stripped. FileMaker's AppleScript export writes the occasional
    field as UTF-16LE inside an otherwise UTF-8 file, which lands as real text with
    a NUL between every character. SQLite stores those happily; Postgres refuses the
    whole INSERT with "text fields cannot contain NUL (0x00) bytes", so one address
    failed an entire 17,420-row ingest on 2026-09-11.

    Stripping is the right repair rather than a workaround: dropping the NULs out of
    a UTF-16LE run turns it back into exactly the intended characters, verified on
    that row ("2001 Miraloma Ave, Placentia, CA 92870"). A NUL is never content in
    this data.
    """
    src = {v: k for k, v in colmap.items()}  # projcol -> csvcol
    out = []
    with open(path, encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out.append(tuple((r.get(src.get(c, c), "") or "").replace("\x00", "")
                             for c in cols))
    return out


def build_projection_from_csv(cx, export_dir, *, replace=False):
    """Load the four projection tables from an FMP CSV export dir.

    MERGES by default: rows the export does not mention are left alone, because
    these tables are shared with `legacy_fmp_invoices`. Pass replace=True only for
    a deliberate full rebuild, knowing it deletes the legacy history. Idempotent
    either way; returns row counts.
    """
    export_dir = str(export_dir)
    write = _replace if replace else _merge
    if not replace:
        ensure_tables(cx)      # merging needs somewhere to merge INTO
    counts = {}
    counts["clients"]   = write(cx, "fmp_clients", _CLIENT_COLS,
                                _csv_rows(os.path.join(export_dir, "clients.csv"), _CLIENT_COLS, {}))
    inv_rows = _csv_rows(os.path.join(export_dir, "invoices.csv"), _INV_COLS, _INV_MAP)
    _di = _INV_COLS.index("invoice_date")
    inv_rows = [tuple(_iso_date(v) if i == _di else v for i, v in enumerate(r)) for r in inv_rows]
    counts["invoices"]  = write(cx, "fmp_invoices", _INV_COLS, inv_rows)
    counts["items"]     = write(cx, "fmp_invoice_items", _ITEM_COLS,
                                _csv_rows(os.path.join(export_dir, "invoice_items.csv"), _ITEM_COLS, _ITEM_MAP))
    counts["addresses"] = write(cx, "fmp_client_addresses", _ADDR_COLS,
                                _csv_rows(os.path.join(export_dir, "clients_address.csv"), _ADDR_COLS, _ADDR_MAP))
    cx.commit()
    return counts


def _clients_where(client_id, email, name, fills=False):
    if client_id:
        return "id_pk=?", [client_id]
    if email and fills:
        # An email found later for a row that had none (dashboard/client_email_fills).
        # A fill counts only while its row still has no email and no row has that one:
        # an ingest that brings either wins (review round 2).
        return ("(lower(email)=lower(?) OR id_pk IN (SELECT f.fmp_client_id FROM "
                "client_email_fills f JOIN fmp_clients c ON c.id_pk = f.fmp_client_id "
                "WHERE lower(f.email)=lower(?) AND coalesce(trim(c.email),'')='' "
                "AND NOT EXISTS (SELECT 1 FROM fmp_clients o "
                "WHERE lower(o.email)=lower(f.email))))"), [email, email]
    if email:
        return "lower(email)=lower(?)", [email]
    if name:
        return "(name_first LIKE ? OR name_last LIKE ? OR company LIKE ?)", [f"%{name}%"] * 3
    return "0", []


_LINK_SP = 0


def _guarded(cx, fn, default):
    """Run one read inside a savepoint. On Postgres a failed statement aborts the whole
    transaction, so a missing fmp_client_links table would otherwise break every later
    read on the portal's shared connection. Same pattern as biofield_prereqs._guard."""
    global _LINK_SP
    _LINK_SP += 1
    sp = f"fmplink_{_LINK_SP}"
    try:
        cx.execute(f"SAVEPOINT {sp}")
    except Exception:
        sp = None
    try:
        out = fn()
        if sp:
            cx.execute(f"RELEASE SAVEPOINT {sp}")
        return out
    except Exception:
        if sp:
            try:
                cx.execute(f"ROLLBACK TO SAVEPOINT {sp}")
                cx.execute(f"RELEASE SAVEPOINT {sp}")
            except Exception:
                pass
        return default


def link_key(key):
    """A client_email_fills name key (first, last) as stored on a link: "first|last".
    Name parts hold only a-z and spaces, so the bar cannot occur inside one."""
    return f"{key[0]}|{key[1]}"


def _row_sig(first, last, company, email):
    from dashboard.client_email_fills import name_keys
    return (frozenset(link_key(k) for k in name_keys(first, last)),
            (company or "").strip().lower(), (email or "").strip().lower())


def id_rows_conflict(rows):
    """True when one FileMaker id's rows disagree on name keys, company or email.
    rows: [(first, last, company, email)]. Such an id may be two people (review round 1)."""
    return len({_row_sig(*r) for r in rows}) > 1


def link_still_valid(rows, key):
    """The id's current rows agree, give exactly the stored name key, and carry no
    company name."""
    if not rows or not key or id_rows_conflict(rows):
        return False
    keys, company, _email = _row_sig(*rows[0])
    return keys == frozenset([key]) and not company


def linked_client_ids(cx, email):
    """FileMaker client ids linked to exactly this email (fmp_client_links, card #844).

    Each link is re-checked here, at read time, against today's data (review round 2).
    It applies only while all of these hold:
      - the client's rows still agree and give exactly the stored name key, no company;
      - no other FileMaker client gives that name key;
      - the email is on exactly one people row;
      - no FileMaker email field holds the address, as a whole parsed token;
      - no client_email_fills row gives the address to another client.
    Any failure, a missing table or an error included, means no link: the lookup then
    behaves exactly as it did before links existed."""
    from dashboard.client_email_fills import _emails_in, name_keys
    e = (email or "").strip().lower()
    if not e:
        return []

    def read():
        links = cx.execute("SELECT fmp_client_id, name_key, email FROM fmp_client_links "
                           "WHERE lower(trim(email))=?", (e,)).fetchall()
        if not links:
            return []
        n_people = cx.execute("SELECT count(*) FROM people WHERE lower(trim(email))=?",
                              (e,)).fetchone()[0]
        if n_people != 1:
            return []
        filled = {str(r[0]) for r in cx.execute(
            "SELECT fmp_client_id FROM client_email_fills WHERE lower(trim(email))=?",
            (e,)).fetchall()}
        rows_by_id, ids_by_key = {}, {}
        for cid, first, last, company, em in cx.execute(
                "SELECT id_pk, name_first, name_last, company, email FROM fmp_clients"):
            if e in _emails_in(em):
                return []           # the address reaches a FileMaker client by itself
            cid = str(cid)
            rows_by_id.setdefault(cid, []).append((first, last, company, em))
            for k in name_keys(first, last):
                ids_by_key.setdefault(link_key(k), set()).add(cid)
        out = []
        for cid, key, link_email in links:
            cid = str(cid)
            if (link_email or "").strip().lower() != e:
                continue            # belt and braces: a link shows only to its own email
            if filled - {cid}:
                continue
            if not link_still_valid(rows_by_id.get(cid), key):
                continue
            if ids_by_key.get(key) != {cid}:
                continue
            out.append(cid)
        return out

    return _guarded(cx, read, [])


def client_order_history(cx, *, client_id=None, email=None, name=None, fills=False):
    """Resolve matching client(s) and return their order history newest-first,
    each order with its line items, plus the client's address(es) on file.
    None-raising; empty list if nothing matches.

    An email lookup also returns the FileMaker clients linked to that exact email
    (fmp_client_links, card #844). Only the linked email reaches them that way: a
    lookup by the FileMaker row's own household email is unchanged."""
    cx.row_factory = None
    where, args = _clients_where(client_id, email, name, fills)
    if email and not client_id:
        linked = linked_client_ids(cx, email)
        if linked:
            where = f"({where}) OR id_pk IN ({','.join('?' * len(linked))})"
            args = list(args) + linked
    clients = cx.execute(
        f"SELECT {','.join(_CLIENT_COLS)} FROM fmp_clients WHERE {where} "
        f"ORDER BY name_last, name_first LIMIT 50", args).fetchall()
    out = []
    for row in clients:
        c = dict(zip(_CLIENT_COLS, row))
        cid = c["id_pk"]
        addrs = [dict(zip(_ADDR_COLS, a)) for a in cx.execute(
            f"SELECT {','.join(_ADDR_COLS)} FROM fmp_client_addresses WHERE id_fk_client=?",
            [cid]).fetchall()]
        invs = cx.execute(
            f"SELECT {','.join(_INV_COLS)} FROM fmp_invoices WHERE id_fk_client=? "
            f"ORDER BY invoice_date DESC", [cid]).fetchall()
        orders = []
        for iv in invs:
            ivd = dict(zip(_INV_COLS, iv))
            items = [dict(zip(_ITEM_COLS, it)) for it in cx.execute(
                f"SELECT {','.join(_ITEM_COLS)} FROM fmp_invoice_items WHERE id_fk_invoice=?",
                [ivd["id_pk"]]).fetchall()]
            orders.append({
                "id": ivd["id_pk"], "date": ivd["invoice_date"], "status": ivd["status"],
                "subtotal": ivd["subtotal"], "total": ivd["total"],
                "shipping": ivd["shipping"], "outstanding": ivd["outstanding"],
                "items": [{"description": i["description"], "qty": i["qty"],
                           "price": i["price"], "ext_price": i["ext_price"],
                           "product_id": i["id_fk_product"], "line_id": i["id_pk"]} for i in items],
            })
        out.append({
            "client": {"id": cid, "name": (c["name_first"] + " " + c["name_last"]).strip(),
                       "company": c["company"], "email": c["email"],
                       "phones": [p for p in (c["phone_cell"], c["phone_res"], c["phone_business"]) if p]},
            "addresses": [{k: a[k] for k in ("type", "street", "city", "province", "postal_code", "country")}
                          for a in addrs],
            "orders": orders,
        })
    return out


LEGACY_STATUS = "Historical"   # set on every Invoices.fmp12 row by legacy_fmp_invoices


def _key(v):
    """FMP ids arrive with stray padding ('6057  ') and float tails ('23.0')."""
    v = (v or "").strip()
    return v[:-2] if v.endswith(".0") and v[:-2].isdigit() else v


def product_buyer_counts(cx, products, groups=None, compare=None):
    """Count FMP buyers of named products across EVERY client. Numbers only.

    products: {label: [substring, ...]}, matched case-insensitively on the line
    description. groups: {name: [label, ...]}.
    compare: {group: {source: [email, ...]}}, other systems' buyers of that group,
    used only for overlap counts.

    Splits legacy (Invoices.fmp12, status Historical) from the current FMP file,
    and reports how many invoices reach a client and an email, so a count is
    never read without its coverage. Returns no email, name or id.
    """
    cx.row_factory = None
    email = {_key(c): (e or "").strip().lower()
             for c, e in cx.execute("SELECT id_pk, email FROM fmp_clients").fetchall()}
    inv = {}
    for iid, cid, status in cx.execute(
            "SELECT id_pk, id_fk_client, status FROM fmp_invoices").fetchall():
        inv[_key(iid)] = ("legacy" if (status or "") == LEGACY_STATUS else "current", _key(cid))

    cover = {s: {"invoices": 0, "linked_to_client": 0, "client_has_email": 0}
             for s in ("legacy", "current")}
    for src, cid in inv.values():
        cover[src]["invoices"] += 1
        if cid in email:
            cover[src]["linked_to_client"] += 1
            if email[cid]:
                cover[src]["client_has_email"] += 1

    terms = {lab: [t.lower() for t in ts] for lab, ts in products.items()}
    hits = {lab: {s: {"invoices": set(), "clients": set(), "emails": set()}
                  for s in ("legacy", "current")} for lab in terms}
    orphan_lines = {lab: 0 for lab in terms}
    for iid, desc in cx.execute(
            "SELECT id_fk_invoice, description FROM fmp_invoice_items").fetchall():
        d = (desc or "").lower()
        labs = [lab for lab, ts in terms.items() if any(t in d for t in ts)]
        if not labs:
            continue
        src, cid = inv.get(_key(iid), (None, None))
        for lab in labs:
            if src is None:
                orphan_lines[lab] += 1
                continue
            h = hits[lab][src]
            h["invoices"].add(_key(iid))
            if cid in email:
                h["clients"].add(cid)
                if email[cid]:
                    h["emails"].add(email[cid])

    out_products = {lab: {s: {k: len(v) for k, v in h.items()} for s, h in by.items()}
                    for lab, by in hits.items()}
    for lab in out_products:
        out_products[lab]["lines_without_invoice"] = orphan_lines[lab]

    out_groups = {}
    for name, labs in (groups or {}).items():
        cmp = {s: {(e or "").strip().lower() for e in es if (e or "").strip()}
               for s, es in ((compare or {}).get(name) or {}).items()}
        labs = [lab for lab in labs if lab in hits]
        g = {s: set().union(*[hits[lab][s]["emails"] for lab in labs]) for s in ("legacy", "current")}
        clients = set().union(*[hits[lab][s]["clients"] for lab in labs for s in ("legacy", "current")])
        fmp = g["legacy"] | g["current"]
        no_email = {c for c in clients if not email.get(c)}
        out_groups[name] = {
            "legacy_emails": len(g["legacy"]), "current_emails": len(g["current"]),
            "fmp_emails": len(fmp), "fmp_clients_without_email": len(no_email),
            "overlap_with": {s: len(fmp & es) for s, es in cmp.items()},
            "total_unique_emails": len(fmp.union(*cmp.values())) if cmp else len(fmp),
        }
    return {"coverage": cover, "products": out_products, "groups": out_groups}


def to_payload(cx):
    """Dump the four projection tables as a JSON-able dict for the prod push."""
    spec = {"clients": ("fmp_clients", _CLIENT_COLS), "invoices": ("fmp_invoices", _INV_COLS),
            "items": ("fmp_invoice_items", _ITEM_COLS), "addresses": ("fmp_client_addresses", _ADDR_COLS)}
    return {key: [list(r) for r in cx.execute(f"SELECT {','.join(cols)} FROM {tbl}").fetchall()]
            for key, (tbl, cols) in spec.items()}


def ingest_payload(cx, payload, *, replace=False):
    """Load the four projection tables from a to_payload() dict.

    MERGES by default, upserting on id_pk and leaving unmentioned rows in place.
    These tables hold the union of this projection and the Healing Oasis legacy
    history, so a rebuild from one source deletes the other's rows and, in the
    legacy case, deletes them irrecoverably. See _merge.

    replace=True restores the old destructive behaviour for a deliberate rebuild.
    Idempotent either way.
    """
    write = _replace if replace else _merge
    ensure_tables(cx)          # merging needs the tables to exist first
    counts = {}
    counts["clients"]   = write(cx, "fmp_clients", _CLIENT_COLS, [tuple(r) for r in payload.get("clients", [])])
    counts["invoices"]  = write(cx, "fmp_invoices", _INV_COLS, [tuple(r) for r in payload.get("invoices", [])])
    counts["items"]     = write(cx, "fmp_invoice_items", _ITEM_COLS, [tuple(r) for r in payload.get("items", [])])
    counts["addresses"] = write(cx, "fmp_client_addresses", _ADDR_COLS, [tuple(r) for r in payload.get("addresses", [])])
    ensure_indexes(cx)
    cx.commit()
    return counts


if __name__ == "__main__":
    import sqlite3
    import sys
    db = os.environ.get("LOCAL_DB", "chat_log.db")
    export = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fmp-export/newapp"
    cx = sqlite3.connect(db)
    ensure_tables(cx)
    print(build_projection_from_csv(cx, export))
