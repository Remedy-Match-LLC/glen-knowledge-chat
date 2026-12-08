"""Link FileMaker clients to an app person by exact unique name (Glen, card #844,
2026-12-08): "Link 31 FileMaker clients (437 old invoices) to their app record by exact
unique name, so those invoices show in their portal?"

Thirty of the 31 carry an email in FileMaker: a household email shared with other
clients, or one no app person has. client_email_fills only acts on a row with no email,
so it cannot carry them. A link here is keyed by the FileMaker client id, and the order
lookup (fmp_orders.linked_client_ids) returns the client to that one email only, after
re-checking the link against the current data.

The rule is the dry run's (00 System/scripts/prod-queries/
fmp-invoice-name-link-dryrun-2026-12-08.py, bucket ONE_PERSON_BY_NAME), which is Glen's
10-16 name rule (client_email_fills.name_keys):
  - the client has invoices and is not already reached by email (its own email is on
    exactly one FileMaker client and is an app person's);
  - its id rows agree on name keys, company and email, and it has no company name;
  - its name gives exactly one name key ("Ann/Bob" is a couple, never linked);
  - that key is unique among FileMaker clients;
  - the key reaches exactly one people email, that email is on exactly one people row,
    on no FileMaker client, and in no client_email_fills row.
An email planned for two clients links neither, the same as the fills rule.

Reads never create tables or commit. The table is created by fmp_orders.ensure_tables.
"""
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone

from dashboard import client_email_fills as cef
from dashboard import fmp_orders as fo
from dashboard.actions import action, LOW_WRITE
from dashboard.rbac import OWNER

SOURCE = "name_rule_card_844"

_SP = 0


def _savepoint(cx, fn):
    """Run fn inside a savepoint. On error roll back to it and re-raise, so a failed
    statement never leaves a Postgres transaction aborted for the caller."""
    global _SP
    _SP += 1
    sp = f"fmplinkw_{_SP}"
    cx.execute(f"SAVEPOINT {sp}")
    try:
        out = fn()
    except Exception:
        try:
            cx.execute(f"ROLLBACK TO SAVEPOINT {sp}")
            cx.execute(f"RELEASE SAVEPOINT {sp}")
        except Exception:
            pass
        raise
    cx.execute(f"RELEASE SAVEPOINT {sp}")
    return out


def _read(cx, sql, args=()):
    """A read that returns None when it fails (a missing table, say), leaving the
    connection usable."""
    return fo._guarded(cx, lambda: cx.execute(sql, args).fetchall(), None)


def digest(links):
    """SHA-256 of the sorted (fmp_client_id, email) pairs, first 16 hex. Names the
    reviewed set without carrying a name or an email."""
    pairs = sorted([str(x["fmp_client_id"]), x["email"].strip().lower()] for x in links)
    return hashlib.sha256(json.dumps(pairs).encode()).hexdigest()[:16]


def _empty(reason):
    return {"links": [], "counts": {"links": 0, "link_invoices": 0, reason: 1},
            "digest": digest([])}


def plan_links(cx):
    """Work out the links. Reads only: creates nothing and commits nothing, and leaves
    cx.row_factory as it found it. Returns {"links": [{fmp_client_id, email, name_key,
    invoices}], "counts": {...}, "digest"}; counts are numbers of clients, and
    invoices_* the invoice totals for the same buckets."""
    saved = getattr(cx, "row_factory", None)
    cx.row_factory = None
    try:
        return _plan(cx)
    finally:
        cx.row_factory = saved


def _plan(cx):
    clients = _read(cx, "SELECT id_pk, name_first, name_last, company, email FROM fmp_clients")
    people = _read(cx, "SELECT email FROM people")
    invoices = _read(cx, "SELECT id_fk_client FROM fmp_invoices")
    if clients is None or people is None or invoices is None:
        return _empty("tables_missing")
    fills = {str(r[0]): r[1] for r in
             (_read(cx, "SELECT fmp_client_id, email FROM client_email_fills") or [])}
    link_rows = _read(cx, "SELECT fmp_client_id, email FROM fmp_client_links") or []
    existing = {str(r[0]) for r in link_rows}
    existing_emails = {(r[1] or "").strip().lower() for r in link_rows}

    rows = defaultdict(list)
    for r in clients:
        rows[str(r[0])].append(r)
    cl = {}
    fkey = Counter()
    for i, v in rows.items():
        r = v[0]
        em = (fills.get(i) or (r[4] or "")).strip().lower()
        conflict = fo.id_rows_conflict([(x[1], x[2], x[3], x[4]) for x in v])
        keys = set()
        for x in v:                     # every row's names count towards uniqueness
            keys |= cef.name_keys(x[1], x[2])
        for k in keys:
            fkey[k] += 1
        cl[i] = (r[1] or "", r[2] or "", (r[3] or "").strip(), em, conflict)

    people_rows = Counter((r[0] or "").strip().lower() for r in people)
    people_emails = set(people_rows)
    pkey = defaultdict(set)
    for c in (fo._guarded(cx, lambda: cef.people_candidates(cx), None) or []):
        if c["email"]:
            pkey[c["key"]].add(c["email"].strip().lower())
    by_email = Counter(c[3] for c in cl.values() if c[3])
    # Every address in a FileMaker email field counts as taken, however it was typed.
    taken = set(by_email) | set(fills.values()) | existing_emails
    for v in rows.values():
        for x in v:
            taken |= cef._emails_in(x[4])

    inv = Counter(str(r[0]) for r in invoices)
    counts, inv_counts = Counter(), Counter()
    planned = []
    for i, n in inv.items():
        c = cl.get(i)
        if c is None:
            k = "no_client_row"
        elif c[3] and c[3] in people_emails and by_email[c[3]] == 1:
            k = "already_by_email"
        elif c[4]:
            k = "dup_id_conflict"
        elif c[2]:
            k = "has_company"
        else:
            keys = cef.name_keys(c[0], c[1])
            if not keys:
                k = "no_usable_name"
            elif len(keys) > 1:
                k = "several_name_keys"
            else:
                key = next(iter(keys))
                hits = pkey.get(key, set())
                if fkey[key] != 1:
                    k = "name_not_unique_in_fmp"
                elif not hits:
                    k = "no_person_by_name"
                elif len(hits) > 1:
                    k = "several_people_by_name"
                elif i in existing:
                    k = "already_linked"
                elif people_rows[next(iter(hits))] != 1:
                    k = "email_on_several_people"
                elif next(iter(hits)) in taken:
                    k = "person_email_on_other_client"
                else:
                    k = "link"
                    planned.append({"fmp_client_id": i, "email": next(iter(hits)),
                                    "name_key": fo.link_key(key), "invoices": n})
        counts[k] += 1
        inv_counts[k] += n

    claimed = Counter(p["email"] for p in planned)
    links = []
    for p in planned:
        if claimed[p["email"]] > 1:
            counts["link"] -= 1
            inv_counts["link"] -= p["invoices"]
            counts["email_claimed_twice"] += 1
            inv_counts["email_claimed_twice"] += p["invoices"]
        else:
            links.append(p)
    out = {k: v for k, v in counts.items() if v}
    out.update({"invoices_" + k: v for k, v in inv_counts.items() if v})
    out["links"] = len(links)
    out["link_invoices"] = sum(p["invoices"] for p in links)
    return {"links": links, "counts": dict(sorted(out.items())), "digest": digest(links)}


def apply_links(cx, links, source=SOURCE):
    """Write the planned links inside a savepoint; on any error roll back to it and
    re-raise. A client already linked, or an email already linked to another client,
    is skipped by the database itself. Does not commit: the caller does, after this.
    Returns the number written."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def write():
        n = 0
        for link in links:
            cur = cx.execute(
                "INSERT INTO fmp_client_links(fmp_client_id, email, name_key, source, "
                "created_at) VALUES(?,?,?,?,?) ON CONFLICT DO NOTHING",
                (str(link["fmp_client_id"]), link["email"].strip().lower(),
                 link["name_key"], source, now))
            n += max(0, getattr(cur, "rowcount", 0) or 0)
        return n

    return _savepoint(cx, write)


def _truthy(v):
    return v is True or str(v).strip().lower() in ("1", "true", "yes")


def _link_clients_exec(params, ctx):
    """Dry run unless params["commit"]. A commit needs params["expect"] and
    params["digest"] equal to the dry run's, so what is written is the set reviewed.
    The result, which the event log keeps, carries counts and the digest only.

    The SQL runs inside a savepoint, so a failure leaves the dispatch connection usable
    for its failure event. Only the commit path commits, after its own writes."""
    params = params or {}
    cx = (ctx or {}).get("cx") or params.get("cx")
    if cx is None:
        raise ValueError("no db connection")
    commit = _truthy(params.get("commit"))
    saved = getattr(cx, "row_factory", None)

    def run():
        if commit:
            fo.ensure_tables(cx)
        plan = plan_links(cx)
        counts, dg = plan["counts"], plan["digest"]
        if not commit:
            return {"dry_run": True, "counts": counts, "digest": dg, "written": 0,
                    "message": f"Dry run: {counts['links']} clients "
                               f"({counts['link_invoices']} invoices) would be linked."}
        try:
            expect = int(params.get("expect"))
        except (TypeError, ValueError):
            raise ValueError("a commit needs expect and digest from the dry run")
        if expect != counts["links"] or str(params.get("digest") or "") != dg:
            raise ValueError("the plan no longer matches the dry run; nothing written. "
                             "Run the dry run again.")
        written = apply_links(cx, plan["links"])
        return {"dry_run": False, "counts": counts, "digest": dg, "written": written,
                "message": f"Linked {written} FileMaker clients by exact unique name."}

    try:
        out = _savepoint(cx, run)
    finally:
        cx.row_factory = saved
    if commit:
        cx.commit()
    return out


action(key="orders.link_fmp_clients_by_name", module="orders",
       title="Link FileMaker clients by name",
       description="Link FileMaker clients to one app person by exact unique name, so "
                   "their old invoices show in that person's portal. Dry run unless "
                   "commit with the dry run's count and digest; reports counts only.",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_link_clients_exec)
