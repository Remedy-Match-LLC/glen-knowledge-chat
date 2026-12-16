"""Every order, live and past, in one read-only list (Glen, card #1243, 15 Dec 2026).

Past orders stay where they are and are never copied into `orders`, so stock, sales
figures, reports and customer emails never act on them. This reads:
  - fmp_invoices: both FileMaker files (Healing Oasis rows carry status 'Historical');
  - past_store_orders: remedymatch.com orders from before the live feed, read from the
    store's "New order" emails. Only this page reads that table;
  - orders: the live board.

One order can be in two of them, usually a store order typed into FileMaker later. Same
email, same total, within 14 days: shown once, naming both places. Same email within 14
days with a different total: both shown and marked. Nothing is deleted or rewritten."""
import json
from collections import Counter, defaultdict
from datetime import date

HEALING_OASIS = "Healing Oasis FileMaker"
REMEDY_MATCH = "Remedy Match FileMaker"
STORE = "remedymatch.com"
SAME_ORDER_DAYS = 14

# Where an app order was placed, by orders.source. Anything new shows its raw source.
_APP_PLACES = {
    "groovekart": STORE, "funnel": "illtowell.com", "portal-reorder": "illtowell.com portal",
    "reorder": "illtowell.com portal", "biofield": "illtowell.com (Biofield)",
    "biofield_trial": "illtowell.com (Biofield)", "prepay_term": "illtowell.com (prepaid)",
    "in-house": "In-house, in the app", "manual": "Entered by hand, in the app",
    "dropship": "Practitioner order, in the app", "personal": "Personal order, in the app",
}


def init_table(cx):
    cx.execute("""CREATE TABLE IF NOT EXISTS past_store_orders (
        store_number INTEGER PRIMARY KEY, order_code TEXT, ordered_on TEXT NOT NULL,
        email TEXT, name TEXT, total_cents INTEGER, payment TEXT, items_json TEXT,
        created_at TEXT DEFAULT (datetime('now')))""")


def add_store_orders(cx, rows):
    """Save store orders that are not there yet. A stored row is never changed. Returns the
    number written. The caller commits."""
    n = 0
    for r in rows:
        n += cx.execute(
            "INSERT INTO past_store_orders (store_number, order_code, ordered_on, email, name, "
            "total_cents, payment, items_json) VALUES (?,?,?,?,?,?,?,?) "
            "ON CONFLICT(store_number) DO NOTHING",
            (r["store_number"], r["order_code"], r["ordered_on"], r["email"], r["name"],
             r["total_cents"], r["payment"], json.dumps(r["items"]))).rowcount
    return n


def clean_store_order(r):
    """One imported row, checked, or ValueError naming the field."""
    if not isinstance(r, dict):
        raise ValueError("row")
    out = {}
    for k in ("store_number", "total_cents"):
        v = r.get(k)
        if isinstance(v, bool) or not isinstance(v, int) or not (k == "store_number") <= v < 2**31:
            raise ValueError(k)
        out[k] = v
    try:
        out["ordered_on"] = date.fromisoformat(str(r.get("ordered_on"))).isoformat()
    except ValueError:
        raise ValueError("ordered_on") from None
    for k in ("order_code", "email", "name", "payment"):
        if not isinstance(r.get(k), str) or len(r[k]) > 200:
            raise ValueError(k)
        out[k] = r[k].strip()
    out["email"] = out["email"].lower()
    items = r.get("items")
    if not isinstance(items, list) or not all(
            isinstance(i, dict) and set(i) == {"name", "qty", "price", "total"} for i in items):
        raise ValueError("items")
    out["items"] = items
    return out


def _cents(v):
    try:
        return round(float(str(v or "").replace("$", "").replace(",", "").strip()) * 100)
    except (ValueError, OverflowError):
        return None


def _day(v):
    try:
        return date.fromisoformat(str(v or "")[:10])
    except ValueError:
        return None


def _has(cx, table, column):
    from dashboard import db
    return db.column_exists(cx, table, column)


def _read(cx):
    out = []
    if _has(cx, "fmp_invoices", "id_pk") and _has(cx, "fmp_clients", "id_pk"):
        who = {}
        for cid, f, l, co, em in cx.execute(
                "SELECT id_pk, name_first, name_last, company, email FROM fmp_clients").fetchall():
            if str(cid or "").strip():
                names, emails = who.setdefault(cid, ({}, {}))
                name = " ".join(x.strip() for x in (f or "", l or "") if x.strip()) or (co or "").strip()
                for seen_, v in ((names, name), (emails, (em or "").strip().lower())):
                    if v:
                        seen_.setdefault(v.lower(), v)
        # A few client numbers name two people. Both are shown, since neither can be ruled
        # out, and "a or b" equals no one's email, so such an invoice is never joined.
        who = {c: tuple(" or ".join(sorted(v.values())) for v in pair) for c, pair in who.items()}
        seen = Counter()
        for iid, cid, d, st, tot in cx.execute(
                "SELECT id_pk, id_fk_client, invoice_date, status, total FROM fmp_invoices "
                "ORDER BY invoice_date").fetchall():
            legacy = st == "Historical"
            name, email = who.get(cid, ("", ""))
            kind = "ho" if legacy else "rm"
            seen[(kind, iid)] += 1
            out.append({"key": f"{kind}:{iid}:{seen[(kind, iid)]}", "kind": kind, "number": str(iid),
                        "date": _day(d), "name": name, "email": email, "total": _cents(tot),
                        "status": "", "place": HEALING_OASIS if legacy else REMEDY_MATCH})
    if _has(cx, "past_store_orders", "store_number"):
        for n, d, em, name, tot in cx.execute(
                "SELECT store_number, ordered_on, email, name, total_cents FROM past_store_orders").fetchall():
            out.append({"key": f"store:{n}", "kind": "store", "number": str(n), "date": _day(d),
                        "name": name or "", "email": (em or "").strip().lower(), "total": tot,
                        "status": "", "place": STORE})
    if _has(cx, "orders", "external_ref"):
        replaced = "superseded_by_order_id" if _has(cx, "orders", "superseded_by_order_id") else "NULL"
        for oid, d, src, ref, em, name, tot, st, new in cx.execute(
                f"SELECT id, created_at, source, external_ref, email, name, total_cents, status, {replaced} FROM orders").fetchall():
            out.append({"key": f"app:{oid}", "kind": "app", "number": str(ref) if src == "groovekart" else str(oid),
                        "date": _day(d), "name": name or "", "email": (em or "").strip().lower(), "total": tot,
                        "status": f"replaced by order {new}" if new else st or "", "replaced": bool(new), "place": _APP_PLACES.get(src) or f"In the app ({src})",
                        "store": src == "groovekart"})
    return out


_FIRST = {"store": 0, "app": 1, "ho": 2, "rm": 2}    # an order is typed into FileMaker last


def _pair(rows):
    """Join records of one order, and mark the ones that only may be."""
    parent = {r["key"]: r["key"] for r in rows}
    group = {r["key"]: [r] for r in rows}

    def join(a, b):
        x, y = parent[a["key"]], parent[b["key"]]
        if x == y or {r["kind"] for r in group[x]} & {r["kind"] for r in group[y]}:
            return
        days = [r["date"] for r in group[x] + group[y]]      # 14 days across all of them
        if not all(days) or (max(days) - min(days)).days > SAME_ORDER_DAYS:
            return
        for r in group[y]:
            parent[r["key"]] = x
        group[x] += group.pop(y)

    live = {r["number"]: r for r in rows if r.get("store")}      # the same store number
    clash = set()
    for r in rows:
        if r["kind"] == "store" and r["number"] in live:
            if r["total"] == live[r["number"]]["total"]:
                join(r, live[r["number"]])
            else:
                clash |= {r["key"], live[r["number"]]["key"]}
    by_email = defaultdict(list)
    for r in rows:
        if r["email"] and r["date"] and (r["total"] or 0) > 0 and r["status"] != "cancelled" \
                and not r.get("replaced"):
            by_email[r["email"]].append(r)
    near = []
    for rs in by_email.values():
        for i, a in enumerate(rs):
            for b in rs[i + 1:]:
                gap = abs((a["date"] - b["date"]).days)
                if a["kind"] != b["kind"] and gap <= SAME_ORDER_DAYS:
                    near.append((gap, a["key"], b["key"], a, b))
    near.sort(key=lambda t: t[:3])
    for _, _, _, a, b in near:
        if a["total"] == b["total"]:
            join(a, b)
    maybe = clash
    for _, _, _, a, b in near:
        if a["total"] != b["total"] and parent[a["key"]] != parent[b["key"]]:
            maybe |= {a["key"], b["key"]}
    return list(group.values()), maybe


def build(cx):
    """(entries newest first, counts). counts are records per place, before joining."""
    rows = _read(cx)
    groups, maybe = _pair(rows)
    out = []
    for g in groups:
        # The live feed's own record first, then the store email, the app, FileMaker.
        g.sort(key=lambda r: (not r.get("store"), _FIRST[r["kind"]], r["date"] or date.max))
        top = g[0]
        out.append({"keys": [r["key"] for r in g], "number": top["number"],
                    "date": top["date"].isoformat() if top["date"] else "",
                    "name": next((r["name"] for r in g if r["name"]), ""), "email": top["email"],
                    "total_cents": top["total"],
                    "status": next((r["status"] for r in g if r["status"]), ""),
                    "placed": top["place"], "also_in": [{"place": r["place"], "number": r["number"], "key": r["key"],
                                 "date": r["date"].isoformat() if r["date"] else ""} for r in g[1:]],
                    "maybe_same": any(r["key"] in maybe for r in g)})
    out.sort(key=lambda r: (r["date"], r["keys"][0]), reverse=True)
    return out, {"by_place": dict(Counter(r["place"] for r in rows).most_common()), "records": len(rows),
                 "shown": len(out), "joined": len(rows) - len(out), "maybe_same": len(maybe)}


def search(entries, q="", place="", limit=100, offset=0):
    q = (q or "").strip().lower().lstrip("#")
    hit = [e for e in entries
           if (not place or place == e["placed"] or any(place == a["place"] for a in e["also_in"]))
           and (not q or q in e["name"].lower() or q in e["email"] or q == e["number"].lower()
                or any(q == a["number"].lower() for a in e["also_in"]))]
    return hit[offset:offset + limit], len(hit)


def sharing(cx, key):
    """How many invoices in that FileMaker file carry this record's number. FileMaker lines
    name only the number, so with two invoices nobody can say whose line it is."""
    kind, _, rest = str(key or "").partition(":")
    if kind not in ("ho", "rm"):
        return 1
    op = "=" if kind == "ho" else "<>"
    return cx.execute(f"SELECT count(*) FROM fmp_invoices WHERE id_pk=? AND COALESCE(status,'') {op} ?",
                      (rest.rpartition(":")[0], "Historical")).fetchone()[0]


def lines(cx, key):
    """The item lines of one record: [{name, qty, total}]. Totals are text as stored."""
    kind, _, rest = str(key or "").partition(":")
    if kind in ("ho", "rm"):
        iid = rest.rpartition(":")[0]
        # Both files number from their own start. Healing Oasis lines carry a prefixed id.
        op = "LIKE" if kind == "ho" else "NOT LIKE"
        return [{"name": d or "", "qty": q or "", "total": t or ""} for d, q, t in cx.execute(
            f"SELECT description, qty, ext_price FROM fmp_invoice_items WHERE id_fk_invoice=? "
            f"AND id_pk {op} ?", (iid, "healing-oasis:%")).fetchall()]
    if kind == "store":
        r = cx.execute("SELECT items_json FROM past_store_orders WHERE store_number=?", (int(rest),)).fetchone()
        return [{"name": i["name"], "qty": i["qty"], "total": i["total"]} for i in json.loads(r[0])] if r else []
    if kind == "app":
        from dashboard.orders import line_qty
        r = cx.execute("SELECT items_json FROM orders WHERE id=?", (int(rest),)).fetchone()
        try:
            items = json.loads(r[0] or "[]") if r else []
        except ValueError:
            items = []
        return [{"name": str(i.get("name") or i.get("title") or i.get("slug") or ""),
                 "qty": str(line_qty(i)), "total": ""}
                for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    raise ValueError("unknown order")
