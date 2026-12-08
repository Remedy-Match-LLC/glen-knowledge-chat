"""Link FileMaker clients to an app person by exact unique name (Glen, card #844,
2026-12-08): "Link 31 FileMaker clients (437 old invoices) to their app record by exact
unique name, so those invoices show in their portal?"

Thirty of the 31 carry an email in FileMaker: a household email shared with other
clients, or one no app person has. client_email_fills only acts on a row with no email,
so it cannot carry them. A link here is keyed by the FileMaker client id, and the order
lookup (fmp_orders.linked_client_ids) returns the client to that one email only.

The rule is the dry run's (00 System/scripts/prod-queries/
fmp-invoice-name-link-dryrun-2026-12-08.py, bucket ONE_PERSON_BY_NAME), which is Glen's
10-16 name rule (client_email_fills.name_keys):
  - the client has invoices and is not already reached by email (its own email is on
    exactly one FileMaker client and is an app person's);
  - its id rows agree on one email, and it has no company name;
  - every name key is unique among FileMaker clients;
  - the name keys reach exactly one people email, and that email is on no FileMaker
    client and in no client_email_fills row.
One addition: an email planned for two clients links neither, the same as the fills rule.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone

from dashboard import client_email_fills as cef
from dashboard import fmp_orders as fo
from dashboard.actions import action, LOW_WRITE
from dashboard.rbac import OWNER

SOURCE = "name_rule_card_844"


def _ensure(cx):
    cef.ensure_table(cx)
    fo.ensure_links_table(cx)
    cx.commit()


def plan_links(cx):
    """Work out the links. Reads only. Returns {"links": [{fmp_client_id, email,
    invoices}], "counts": {...}}; counts are numbers of clients, and invoices_* are the
    invoice totals for the same buckets."""
    _ensure(cx)
    cx.row_factory = None
    fills = cef.filled_map(cx)
    existing = {str(r[0]) for r in
                cx.execute("SELECT fmp_client_id FROM fmp_client_links").fetchall()}
    existing_emails = {(r[0] or "").strip().lower() for r in
                       cx.execute("SELECT email FROM fmp_client_links").fetchall()}

    rows = defaultdict(list)
    for r in cx.execute("SELECT id_pk, name_first, name_last, company, email "
                        "FROM fmp_clients").fetchall():
        rows[str(r[0])].append(r)
    cl = {}
    for i, v in rows.items():
        r = v[0]
        em = (fills.get(i) or (r[4] or "")).strip().lower()
        dup_conflict = len({(x[4] or "").strip().lower() for x in v}) > 1
        cl[i] = (r[1] or "", r[2] or "", (r[3] or "").strip(), em, dup_conflict)

    people_emails = {(r[0] or "").strip().lower()
                     for r in cx.execute("SELECT email FROM people").fetchall()}
    pkey = defaultdict(set)
    for c in cef.people_candidates(cx):
        if c["email"]:
            pkey[c["key"]].add(c["email"].strip().lower())
    fkey = Counter()
    for f, l, _co, _em, _d in cl.values():
        for k in cef.name_keys(f, l):
            fkey[k] += 1
    by_email = Counter(c[3] for c in cl.values() if c[3])
    # Every address in a FileMaker email field counts as taken, however it was typed.
    taken = set(by_email) | set(fills.values()) | existing_emails
    for v in rows.values():
        for x in v:
            taken |= cef._emails_in(x[4])

    inv = Counter(str(r[0]) for r in
                  cx.execute("SELECT id_fk_client FROM fmp_invoices").fetchall())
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
            hits = set()
            for kk in keys:
                hits |= pkey.get(kk, set())
            if not keys:
                k = "no_usable_name"
            elif any(fkey[kk] != 1 for kk in keys):
                k = "name_not_unique_in_fmp"
            elif not hits:
                k = "no_person_by_name"
            elif len(hits) > 1:
                k = "several_people_by_name"
            elif i in existing:
                k = "already_linked"
            elif next(iter(hits)) in taken:
                k = "person_email_on_other_client"
            else:
                k = "link"
                planned.append({"fmp_client_id": i, "email": next(iter(hits)), "invoices": n})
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
    return {"links": links, "counts": dict(sorted(out.items()))}


def apply_links(cx, links, source=SOURCE):
    """Write the planned links. A client already linked, or an email already linked to
    another client, is skipped by the database itself. Returns the number written."""
    _ensure(cx)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    n = 0
    for link in links:
        cur = cx.execute("INSERT INTO fmp_client_links(fmp_client_id, email, source, "
                         "created_at) VALUES(?,?,?,?) ON CONFLICT DO NOTHING",
                         (str(link["fmp_client_id"]), link["email"].strip().lower(),
                          source, now))
        n += max(0, getattr(cur, "rowcount", 0) or 0)
    cx.commit()
    return n


def _truthy(v):
    return v is True or str(v).strip().lower() in ("1", "true", "yes")


def _link_clients_exec(params, ctx):
    """Dry run unless params["commit"]. A commit also needs params["expect"] equal to
    the planned link count, so what is written is what was reviewed. The result, which
    the event log keeps, carries counts only: no name, email or client id."""
    params = params or {}
    cx = (ctx or {}).get("cx") or params.get("cx")
    if cx is None:
        raise ValueError("no db connection")
    plan = plan_links(cx)
    counts = plan["counts"]
    if not _truthy(params.get("commit")):
        return {"dry_run": True, "counts": counts, "written": 0,
                "message": f"Dry run: {counts['links']} clients "
                           f"({counts['link_invoices']} invoices) would be linked."}
    try:
        expect = int(params.get("expect"))
    except (TypeError, ValueError):
        raise ValueError("a commit needs expect: the link count from the dry run")
    if expect != counts["links"]:
        raise ValueError(f"the plan now has {counts['links']} links, not {expect}; "
                         "nothing written. Run the dry run again.")
    written = apply_links(cx, plan["links"])
    return {"dry_run": False, "counts": counts, "written": written,
            "message": f"Linked {written} FileMaker clients by exact unique name."}


action(key="orders.link_fmp_clients_by_name", module="orders",
       title="Link FileMaker clients by name",
       description="Link FileMaker clients to one app person by exact unique name, so "
                   "their old invoices show in that person's portal. Dry run unless "
                   "commit; reports counts only.",
       risk_tier=LOW_WRITE, permission=(OWNER,))(_link_clients_exec)
