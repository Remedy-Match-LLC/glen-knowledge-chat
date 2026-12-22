"""Role-aware portal view assembler.

`get_portal_view(cx, person_id)` composes ONE payload from the unified person
row plus orders, points, and the existing biofield portal content. The page and
APIs render whichever blocks come back; visibility is driven by roles, and any
absent/unavailable data hides its block rather than erroring.

Self-contained (takes a `cx`, never imports `app`) so it unit-tests in isolation.
Order/points/biofield reads are defensive: a failure degrades to an empty block.
"""
import datetime
import json

from dashboard import affiliate_dashboard as _ad
from dashboard import cart_block as _cb
from dashboard import client_portal as _cp
from dashboard import entity_refs as _er
from dashboard import health_profile as _hp
from dashboard import oasis_block as _ob
from dashboard import portal_biofield_reports as _pbr
from dashboard import portal_offers as _po
from dashboard import remedies_block as _rb
from dashboard import supplement_reviews as _sr


def _product_exists(slug):
    """True when `slug` is a live, non-superseded product page — the only case
    where a remedy earns a click-through link. A catalog miss or a superseded
    slug degrades to a pop-up only (never a wrong/dead link)."""
    try:
        from dashboard import products as _pr
        return bool(slug) and slug in _pr.load_products() and not _pr.superseded_slug(slug)
    except Exception:
        return False


def entity_refs_remedy(cx, name):
    """Seam (monkeypatchable in tests): remedy -> {name, info, href}."""
    return _er.remedy_ref(cx, name, product_exists=_product_exists)


def entity_refs_function(cx, title):
    """Seam (monkeypatchable in tests): layer title/function -> {name, info, href}."""
    return _er.function_ref(cx, title)

# roles → human-friendly badge labels. Roles not listed fall back to Title Case.
_BADGE = {
    "client": "Client",
    "student": "Student",
    "practitioner": "Practitioner",
    "affiliate": "Affiliate",
    "wholesale": "Wholesale",
}

_ADDRESS_KEYS = ("address1", "address2", "city", "state", "zip", "country")


def _safe_points_cents(cx, email):
    try:
        from dashboard import points as _pts
        return int(_pts.balance(cx, email))
    except Exception:
        return 0


def _orders_block(cx, email, roles):
    """Order history, visible to clients (the default role). Summarized to what
    the shell needs; full detail stays in the order/invoice surfaces."""
    visible = ("client" in roles) or (not roles)
    if not visible:
        return {"visible": False, "items": []}
    items = []
    try:
        import sqlite3
        from dashboard import orders as _o
        from dashboard import order_payments as _op
        cx.row_factory = sqlite3.Row
        for o in _o.list_orders_by_email(cx, email, limit=50):
            if (o.get("status") or "") == "cancelled":
                continue  # clients never see cancelled orders
            item = {
                "id": o.get("id"),
                "date": o.get("created_at", ""),
                "total_cents": int(o.get("total_cents") or 0),
                "status": o.get("status", ""),
            }
            try:
                payers = _op.caregiver_payers_for(cx, o.get("id"), email)
            except Exception:
                payers = []
            item["paid_by_caregiver"] = bool(payers)
            item["caregiver_payers"] = payers
            items.append(item)
    except Exception:
        items = []
    return {"visible": True, "items": items}


def _biofield_block(cx, email, scan_date=None, unlocked=True):
    """The 'healing adventure' map — per-scan from portal_biofield_reports
    (an explicit scan_date, else the portal's current_scan_date pointer, else the
    newest: portal_biofield_reports.pick_current_report), falling back to the legacy
    client_portals content as a single confirmed report when no rows exist.

    `unlocked` = the client has PAID for this content (paid Biofield Analysis or
    active membership). When False, remedies/dosing/pricing stay blurred even on a
    'confirmed' report — a free E4L reveal published to the portal doesn't hand out
    the product list until they pay. Caller computes it (this module stays pure)."""
    try:
        _pbr.init_table(cx)
        dates = _pbr.list_report_dates(cx, email)
    except Exception:
        dates = []
    try:
        from dashboard import biofield_reveals as _br
        _reveals = _br.list_for_email(cx, email)
    except Exception:
        _reveals = []
    _reveal_by_date = {r["scan_date"]: r for r in _reveals}
    _all_dates = sorted(set(dates) | set(_reveal_by_date), reverse=True)
    # The same picker /api/portal/<token> and the notify email use, so this card names
    # the report the page payload and the email name. It follows the portal's
    # current_scan_date pointer, which this block used to ignore.
    try:
        _rec0 = _cp.get_portal_content_by_email(cx, email)
    except Exception:
        _rec0 = None
    cur_ptr = ((_rec0 or {}).get("content") or {}).get("current_scan_date")
    source, picked = _pbr.pick_current_report(dates, list(_reveal_by_date), cur_ptr,
                                              scan_date or "")

    if source == "reveal":
        _content = _reveal_as_report_content(_reveal_by_date[picked])
        if not _content["layers"] and not _content["greeting"]:
            return {"visible": False}
        # A reveal picked by date sits in the full history; a reveal shown by default
        # (no stored reports) lists the reveal dates only, as before.
        _dates = _all_dates if picked == scan_date else list(_reveal_by_date)
        # status 'confirmed' so the assembler's show-gate depends only on `unlocked`
        # (paid): binary blur, identical to a paid System B report.
        return _assemble_biofield(cx, _content, "confirmed", scan_date=picked,
                                  scan_dates=_dates, actionable=False, unlocked=unlocked,
                                  report_kind=_pbr.REMEDY_MATCH)
    if source == "report":
        rep = _pbr.get_report(cx, email, picked) or {}
        content = rep.get("content") or {}
        status = rep.get("status") or "confirmed"
        today = datetime.date.today().isoformat()
        actionable = (status != "confirmed") and _pbr.is_actionable(picked, today)
        return _assemble_biofield(cx, content, status, scan_date=picked,
                                  scan_dates=_all_dates, actionable=actionable,
                                  unlocked=unlocked, report_kind=rep.get("report_kind"))
    # Legacy fallback: single confirmed report, no tabs.
    content = (_rec0 or {}).get("content") or {}
    if not (content.get("greeting") or content.get("layers") or content.get("video")):
        return {"visible": False}
    # Legacy portals (no biofield_status) are treated as confirmed → render fully.
    status = content.get("biofield_status") or "confirmed"
    return _assemble_biofield(cx, content, status, scan_date=None,
                              scan_dates=[], actionable=False, unlocked=unlocked)


def _assemble_biofield(cx, content, status, *, scan_date, scan_dates, actionable, unlocked=True,
                       report_kind=None):
    # report_kind picks the page's words: a reveal is always a Remedy Match; a stored
    # row carries its own; the legacy single-content fallback uses the rule.
    # A report's remedies un-blur only when it's confirmed AND the client has paid.
    # `status` is still reported truthfully (the report exists); only the gated
    # content and `blurred` flag depend on payment.
    show = (status == "confirmed") and bool(unlocked)
    layers = []
    for L in (content.get("layers") or []):
        item = {"n": L.get("n"), "title": L.get("title", ""), "meaning": L.get("meaning", "")}
        fn = entity_refs_function(cx, item["title"])
        item["function_info"] = fn["info"]
        item["function_href"] = fn["href"] or ""
        if show:  # unconfirmed OR unpaid remedies NEVER leave the server
            item["remedy"] = L.get("remedy", "")
            item["dosing"] = L.get("dosing", "")
            rr = entity_refs_remedy(cx, item["remedy"]) if item["remedy"] else {"info": "", "href": None}
            item["remedy_info"] = rr["info"]
            item["remedy_href"] = rr["href"] or ""
        layers.append(item)
    return {"visible": True, "status": status, "blurred": not show,
            "report_kind": _pbr.normalize_kind(report_kind) or _pbr.effective_kind(None, content),
            "actionable": actionable, "scan_date": scan_date, "scan_dates": scan_dates,
            "greeting": content.get("greeting", ""), "video": content.get("video") or {},
            "layers": layers, "pricing_note": content.get("pricing_note", "") if show else ""}


def _reveal_as_report_content(reveal):
    """Normalize a biofield_reveals row into the portal report-content shape so the
    existing assemblers render it identically to a System B report. Remedy/dosing
    are strings; the caller's blur gate decides whether they leave the server."""
    greeting = ((reveal.get("interpretation") or {}).get("greeting") or "").strip()
    layers = []
    raw = reveal.get("layers") or []
    if raw:
        for L in raw:
            rem = L.get("remedy") if isinstance(L.get("remedy"), dict) else {}
            layers.append({
                "n": L.get("n"),
                "title": L.get("title", "") or "",
                "meaning": (L.get("meaning") or L.get("summary") or ""),
                "remedy": (rem.get("name") or ""),
                "dosing": (rem.get("dosing") or ""),
            })
    else:
        for i, r in enumerate(reveal.get("remedies") or []):
            if not isinstance(r, dict):
                continue
            layers.append({"n": i + 1, "title": "", "meaning": (r.get("meaning") or ""),
                           "remedy": (r.get("name") or ""), "dosing": (r.get("dosing") or "")})
    return {"greeting": greeting, "layers": layers, "video": {}}


def _upgrade_block(cx, email, roles, enabled_keys):
    """The single next eligible ladder rung, or disabled when none/flags off."""
    if not enabled_keys:
        return {"enabled": False}
    try:
        offers = _po.next_offers(cx, email, roles, enabled_keys=enabled_keys)
    except Exception:
        offers = []
    if not offers:
        return {"enabled": False}
    return {"enabled": True, "offer": offers[0]}


def _membership_block(cx, email, paid_member=False):
    """Current client-facing membership level, independent of upgrade eligibility."""
    from datetime import datetime, timezone
    from dashboard import membership_products as _membership_products
    from dashboard import subscriptions as _subscriptions

    now = datetime.now(timezone.utc).isoformat()
    source_labels = {
        tier["source"]: tier["label"] for tier in _membership_products.all_tiers()
    }
    try:
        sources = tuple(source_labels)
        placeholders = ",".join("?" for _ in sources)
        row = cx.execute(
            f"SELECT source,expires_at FROM memberships "
            f"WHERE lower(email)=lower(?) AND expires_at>? "
            f"AND source IN ({placeholders}) ORDER BY expires_at DESC LIMIT 1",
            (email, now, *sources),
        ).fetchone()
        if row:
            source, expires_at = row[0], row[1]
            return {
                "level": source_labels.get(source, "Healing Oasis Membership"),
                "status": "Active",
                "detail": f"Active through {str(expires_at)[:10]}" if expires_at else "Active",
                "next_step": {
                    "label": "Review your current recommendations",
                    "href": "#recs",
                },
            }
    except Exception:
        pass

    # Legacy/prepay Continuous Care, founding, care-taster, studio-credit, and
    # family-plan memberships may be authoritative paid memberships without a
    # membership-product source or subscriptions row. The route supplies the
    # canonical paid-member verdict so this presentation layer cannot drift.
    if paid_member:
        return {
            "level": "Healing Oasis Membership",
            "status": "Active",
            "detail": "Your paid membership is active",
            "next_step": {
                "label": "Review your current recommendations",
                "href": "#recs",
            },
        }

    try:
        rows = _subscriptions.active_memberships_by_email(cx, email)
        if rows:
            sub = rows[0]
            category = _subscriptions.classify_sub(sub)
            labels = {
                "full": "Healing Oasis Membership",
                "trial": "Trial Membership",
                "paused": "Paused Membership",
            }
            detail = "Active"
            if category == "paused":
                detail = "Paused"
            elif sub.get("next_charge_date"):
                detail = f"Next renewal {str(sub['next_charge_date'])[:10]}"
            return {
                "level": labels.get(category, "Healing Oasis Membership"),
                "status": category.title(),
                "detail": detail,
                "next_step": {
                    "label": "Review your current recommendations",
                    "href": "#recs",
                },
            }
    except Exception:
        pass

    return {
        "level": "Client Portal Access",
        "status": "Free",
        "detail": "Your free portal access is active",
        "next_step": {
            "label": "Review your recommendations",
            "href": "#recs",
        },
    }


def _ambassador_block(cx, email, quiz_url, public_base_url):
    """Affiliate/ambassador status for the personal portal, by email. None-raising.
    enrolled -> referral links (from slug); pending -> under review; else signup CTA."""
    em = (email or "").strip().lower()
    base = (public_base_url or "").rstrip("/")
    # The public GET page contains the simple application form. /apply-form is
    # POST-only and must never be used as a navigation link.
    signup = {"status": "none", "signup_url": f"{base}/affiliate"}
    if not em:
        return signup
    try:
        row = cx.execute(
            "SELECT slug, status FROM affiliate_signups WHERE lower(email)=? LIMIT 1",
            (em,)).fetchone()
    except Exception:
        return signup
    if not row:
        if _ad.autoenroll_enabled():
            made = _ad.ensure_affiliate(cx, em, name="")
            if made and made.get("slug"):
                row = (made["slug"], made.get("status") or "approved")
        if not row:
            return signup
    slug, status = row[0], (row[1] or "")
    if status != "approved":
        return {"status": "pending", "portal_url": f"{base}/affiliate"}
    block = {
        "status": "enrolled",
        "slug": slug,
        "portal_url": f"{base}/affiliate",
        "referral_url": f"{quiz_url}?utm_source={slug}&utm_medium=affiliate&utm_campaign=scoreapp-quiz",
        "recruit_url": f"{base}/affiliate?ref={slug}",
    }
    try:
        block["dashboard"] = _ad.build_dashboard(cx, slug, quiz_url=quiz_url, public_base_url=public_base_url)
    except Exception:
        pass
    return block


def _supplement_reviews_block(cx, email, enabled):
    """Free product reviews the client has requested. Returns {"status":"off"}
    unless the feature flag is on. A review's TEXT is exposed only once it is
    'confirmed' by Glen in the console; requested/ai_draft rows show status only
    (the client sees "in progress"). None-raising: any failure degrades to empty."""
    if not enabled:
        return {"status": "off"}
    em = (email or "").strip().lower()
    if not em:
        return {"status": "empty", "reviews": []}
    try:
        _sr.init_table(cx)
        if not _sr.access_enabled(cx, em):
            return {"status": "off"}  # per-client access revoked (default is on)
        rows = _sr.list_for_email(cx, em)
    except Exception:
        return {"status": "empty", "reviews": []}
    reviews = []
    for r in rows:
        item = {"product_name": r["product_name"], "product_brand": r["product_brand"],
                "status": r["status"]}
        if r["status"] == "confirmed":
            item["review"] = r["review_text"] or ""
        reviews.append(item)
    return {"status": "has_reviews" if reviews else "empty", "reviews": reviews}


def _practitioner_finder_block(address, enabled):
    """Prefill data for the embedded /practitioner-finder card. Zip beats city
    (more precise); country defaults to US. An absent address yields an empty
    location so the finder falls back to its own type-to-search default."""
    address = address or {}
    location = (address.get("zip") or "").strip() or (address.get("city") or "").strip()
    country = (address.get("country") or "").strip() or "US"
    return {"enabled": bool(enabled), "location": location, "country": country}


def _consult_block(cx, email):
    """Ready/booked status + objective stage checklist for the portal's Biofield
    Consult card. Defensive: any failure (missing tables, import error) falls
    back to a safe not-ready/not-booked default so the consult block never
    breaks the rest of the portal payload."""
    from dashboard import consult as _consult
    try:
        _consult.init_consult_tables(cx)
        ready = _consult.consult_is_ready(cx, email)
        paid = _consult.has_paid_purchase(cx, email, _consult.CONSULT["test_slug"])
        booked_start = None
        try:
            row = cx.execute("SELECT start_ts FROM evox_bookings WHERE lower(email)=? "
                             "AND session_type='biofield-consult' AND status='booked' "
                             "ORDER BY start_ts DESC LIMIT 1", (email,)).fetchone()
            booked_start = row[0] if row else None
        except Exception:
            pass
        return {"ready": ready, "booked": booked_start is not None,
                "booked_start": booked_start,
                "stages": {"test_paid": paid, "ready": ready}}
    except Exception:
        return {"ready": False, "booked": False, "booked_start": None, "stages": {}}


def _onboarding_block(cx, email):
    """Whether the member has a booked new-member welcome call. Membership
    eligibility is decided by the client JS via /api/onboarding/state (this
    layer has no app import); here `eligible` is a render hint that is True only
    when a booking already exists. Defensive: any failure falls back to a safe
    not-eligible/not-booked default so it never breaks the portal payload."""
    from dashboard import onboarding as _ob
    try:
        row = _ob.existing_onboarding(cx, email)
        start = row["start_ts"] if row else None
        return {"eligible": start is not None, "booked_start": start}
    except Exception:
        return {"eligible": False, "booked_start": None}


def _biofield_prereqs_block(cx, email):
    """Glen 2026-10-02: the Biofield card opens payment only once the fresh scan, intake
    and photo are done. Same answer the checkout enforces (dashboard/biofield_prereqs)."""
    from dashboard import biofield_prereqs as _bp
    try:
        out = _bp.status(cx, email, today=_bp.business_today())
    except Exception:
        out = {"photo": False, "intake": False, "scan": False, "ready": False}
    out["scan_window_days"] = _bp.SCAN_WINDOW_DAYS
    # Paid but not yet reported: the card must not offer a second payment.
    out["paid"] = _bp.is_paid(cx, email)
    return out


def _journey_block(cx, email, paid_member=False):
    """Authoritative milestone state used by hub-card progress treatments."""
    try:
        from dashboard import portal_onboarding as _journey
        # The portal names its FileMaker person; the Photo step counts only that
        # person's own photo, as the onboarding API does (review round 3, 2026-10-09).
        client_id = None
        try:
            from dashboard import client_portal as _cp
            rec = _cp.get_portal_content_by_email(cx, email) or {}
            client_id = str((rec.get("content") or {}).get("client_id") or "").strip() or None
        except Exception:
            client_id = None
        status = _journey.build_status(cx, email, client_id)
        status["member"] = bool(paid_member)
        return status
    except Exception:
        return {"phases": []}


def _caregiver_pay_block(cx, email, enabled):
    """Orders this person may pay for household members who granted pay-consent.
    Thin + firewall-safe: amounts/status only, line items only when the member's
    scope allows. NEVER reads the member's clinical data."""
    if not enabled:
        return {"members": [], "orders": []}
    try:
        from dashboard import household as _hh
        members = _hh.payable_members_for(cx, email)
    except Exception:
        # Earlier optional portal blocks may swallow a missing-schema error while
        # PostgreSQL keeps the shared read transaction aborted. Recover once and
        # retry this consent-gated block instead of silently hiding payable orders.
        try:
            cx.rollback()
            members = _hh.payable_members_for(cx, email)
        except Exception:
            return {"members": [], "orders": []}
    from dashboard import invoice_approval as _ia
    # Rae's approval is read in the same SELECT and decided from this content.
    _approval_cols = _ia.approval_sql()
    orders = []
    for mem in members:
        scope = mem["pay_share_scope"]
        try:
            rows = cx.execute(
                "SELECT id, total_cents, COALESCE(invoice_token,''), COALESCE(items_json,'[]'), "
                + _approval_cols + " "
                "FROM orders WHERE lower(coalesce(email,''))=? "
                "AND coalesce(pay_status,'')<>'paid' AND coalesce(invoice_token,'')<>'' "
                "AND coalesce(status,'') NOT IN ('cancelled','delivered','done') "
                "AND coalesce(source,'')<>'groovekart' "
                "ORDER BY id DESC", (mem["member_email"],)).fetchall()
        except Exception:
            try:
                cx.rollback()
                rows = cx.execute(
                    "SELECT id, total_cents, COALESCE(invoice_token,''), COALESCE(items_json,'[]'), "
                    + _approval_cols + " "
                    "FROM orders WHERE lower(coalesce(email,''))=? "
                    "AND coalesce(pay_status,'')<>'paid' AND coalesce(invoice_token,'')<>'' "
                    "AND coalesce(status,'') NOT IN ('cancelled','delivered','done') "
                    "AND coalesce(source,'')<>'groovekart' "
                    "ORDER BY id DESC", (mem["member_email"],)).fetchall()
            except Exception:
                rows = []
        for r in rows:
            oid, tc, tok, items = tuple(r)[:4]
            # Rae approves every invoice before it is shown or paid (Glen, 2026-12-21).
            if not _ia.approved_row(tuple(r)[4:]):
                continue
            orders.append({
                "order_id": oid,
                "beneficiary_email": mem["member_email"],
                "beneficiary_name": mem["label"] or mem["member_email"],
                "amount_dollars": f"{(tc or 0) / 100:.2f}",
                "token": tok,
                "items": (items if scope == "line_items" else None),
            })
    return {"members": members, "orders": orders}


def _brain_block(enabled, url):
    """Link out to the published Clinical Theory of Everything brain.

    No client data is involved, so the whole block is a flag and a URL. Both are
    required: a flag flipped on with no URL configured would otherwise ship a tile
    pointing at an empty href.
    """
    url = (url or "").strip()
    return {"enabled": bool(enabled and url), "url": url}


def get_portal_view(cx, person_id, *, offers_enabled_keys=None, scan_date=None,
                    quiz_url="", public_base_url="", finder_enabled=False,
                    hub_enabled=False, shell_enabled=False, health_profile_enabled=False,
                    remedies_enabled=False,
                    biofield_unlocked=True, supplement_review_enabled=False,
                    oasis_enabled=False, terrain_phase=None,
                    cart_enabled=False,
                    brain_enabled=False, brain_url="",
                    caregiver_pay_enabled=False, paid_member=False):
    import sqlite3
    cx.row_factory = sqlite3.Row
    prow = cx.execute("SELECT * FROM people WHERE id=?", (person_id,)).fetchone()
    if not prow:
        return None
    p = {k: prow[k] for k in prow.keys()}
    email = (p.get("email") or "").strip().lower()
    try:
        roles = list(json.loads(p.get("roles") or "[]"))
    except Exception:
        roles = []

    name = (p.get("name") or "").strip() or \
        ((p.get("first_name", "") or "") + " " + (p.get("last_name", "") or "")).strip()
    account = {
        "name": name,
        "email": email,
        "address": {k: (p.get(k) or "") for k in _ADDRESS_KEYS},
        "points_cents": _safe_points_cents(cx, email),
        "roles": roles,
        "role_badges": [_BADGE.get(r, r.replace("_", " ").title()) for r in roles],
    }
    return {
        "person_id": person_id,
        "roles": roles,
        "account": account,
        "orders": _orders_block(cx, email, roles),
        "biofield": _biofield_block(cx, email, scan_date=scan_date, unlocked=biofield_unlocked),
        "upgrade": _upgrade_block(cx, email, roles, offers_enabled_keys),
        "membership": _membership_block(cx, email, paid_member=paid_member),
        "ambassador": _ambassador_block(cx, email, quiz_url, public_base_url),
        "practitioner_finder": _practitioner_finder_block(account["address"], finder_enabled),
        "hub_enabled": bool(hub_enabled),
        "shell_enabled": bool(shell_enabled),
        "health_profile": _hp.build_block(cx, email, health_profile_enabled),
        "consult": _consult_block(cx, email),
        "onboarding": _onboarding_block(cx, email),
        "journey": _journey_block(cx, email, paid_member=paid_member),
        "biofield_prereqs": _biofield_prereqs_block(cx, email),
        "supplement_review": _supplement_reviews_block(cx, email, supplement_review_enabled),
        "remedies": _rb.build_block(cx, email, remedies_enabled),
        "oasis": _ob.build_block(cx, email, oasis_enabled, terrain_phase),
        "cart": _cb.build_block(cx, email, cart_enabled),
        "brain": _brain_block(brain_enabled, brain_url),
        "caregiver_pay": _caregiver_pay_block(cx, email, caregiver_pay_enabled),
        "caregiver_pay_enabled": bool(caregiver_pay_enabled),
    }
