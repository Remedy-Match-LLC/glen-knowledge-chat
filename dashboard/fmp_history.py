"""Derive slug-keyed `purchase_history` rows from the FMP invoice-history
projection (`fmp_invoice_items` / `fmp_invoices` / `fmp_clients`, built by
`dashboard.fmp_orders`).

Maps each line item's `id_fk_product` to a product slug via the FINALIZED
`resolved` map in `data/fmp_slug_map.json` (built by the Task 2 mapping
script). Ids in `exclude` (and any id not in `resolved`) are skipped. Rows
with no client email on file are skipped. Writes into `purchase_history`
(source='fmp') via `dashboard.purchase_history.replace_source`, which fully
replaces the 'fmp' slice each run (idempotent re-derivation on every ingest).

Pure: caller passes cx (and the already-loaded slug_map dict).
"""
from dashboard import purchase_history as _ph

# Lines merged from the Healing Oasis legacy file (dashboard.legacy_fmp_invoices)
# carry this id prefix. That file numbers its products differently from Remedy
# Match, so its product ids must never go through the Remedy Match `resolved`
# map: legacy 385 is "BA Biofield Local", Remedy Match 385 is Sulfur Syntropy
# (2 Dec 2026, all 311 shared ids differed). Legacy ids resolve only through
# `legacy_resolved`, which holds reviewed matches; an unlisted one is skipped.
LEGACY_LINE_PREFIX = "healing-oasis:"


def is_legacy_line(line_id):
    return str(line_id or "").startswith(LEGACY_LINE_PREFIX)


def slug_for_line(slug_map, line_id, product_id):
    """The catalog slug for one FileMaker invoice line, or "" when unmapped."""
    m = slug_map if isinstance(slug_map, dict) else {}
    pid = str(product_id or "")   # callers own any trimming, as before
    if not pid:
        return ""
    if is_legacy_line(line_id):
        return str((m.get("legacy_resolved") or {}).get(pid) or "").strip()
    # `exclude` is the rebuild's own filter, applied before this; the portal
    # never used it, so it is not applied here.
    return str((m.get("resolved") or {}).get(pid) or "").strip()


def rebuild_from_fmp(cx, slug_map):
    """Rebuild the 'fmp' slice of `purchase_history` from the FMP projection
    tables already loaded into `cx` (fmp_clients / fmp_invoices /
    fmp_invoice_items — see dashboard.fmp_orders). `slug_map` is the loaded
    data/fmp_slug_map.json dict; only its 'resolved' {id: slug} map is used
    for id->slug resolution. Returns row/skip counts."""
    exclude = set(str(x) for x in ((slug_map or {}).get("exclude") or []))

    rows = []
    skipped_excluded = 0
    skipped_unmapped = 0
    skipped_noemail = 0

    q = cx.execute(
        "SELECT it.id_pk, it.id_fk_product, inv.invoice_date, cl.email "
        "FROM fmp_invoice_items it "
        "JOIN fmp_invoices inv ON inv.id_pk = it.id_fk_invoice "
        "JOIN fmp_clients cl ON cl.id_pk = inv.id_fk_client")
    for item_id, product_id, invoice_date, email in q.fetchall():
        pid = str(product_id or "")
        if pid in exclude and not is_legacy_line(item_id):
            skipped_excluded += 1
            continue
        slug = slug_for_line(slug_map, item_id, pid)
        if not slug:
            skipped_unmapped += 1
            continue
        if not (email or "").strip():
            skipped_noemail += 1
            continue
        rows.append((email, slug, invoice_date, item_id))

    n = _ph.replace_source(cx, "fmp", rows)
    return {"rows": n, "skipped_excluded": skipped_excluded,
            "skipped_unmapped": skipped_unmapped, "skipped_noemail": skipped_noemail}
