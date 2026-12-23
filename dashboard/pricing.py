"""Single source of truth for cart pricing: one % discount, points, and the
wholesale (57%) / points (43%) floors. Pure + injectable for testing."""

DEFAULTS = {
    "discount_floor_pct": 0.57,           # all % discounts clamp up to list * this (= wholesale)
    "points_floor_pct": 0.43,             # points clamp up to list * this
    "points_earn_pct": 0.05,              # earn 5% of full-price spend, as redemption-value cents
    "points_redeem_per_point_cents": 5,   # 1 point = 5 cents (20 points = $1)
    "subscribe_tiers": [5, 10, 15],       # % by completed-order count (1st,2nd,3rd+)
    "cadences": [1, 2, 3],                # months
    # volume ramp: [total_months, pct_off] knots, ascending; linear interp; flat beyond last.
    # A straight LINEAR line from 1 unit (0% off, base $70) to 12 units (29% off, floor $50),
    # flat beyond 12 — two anchors only, so the per-unit discount grows evenly with quantity
    # (not steep-early). Edit rows in the console to reshape.
    "volume_anchors": [[1, 0], [12, 29]],
    "repertoire_reorder_pct": 0.29,   # member flat reorder rate on repertoire SKUs (~$50 on $70)
    # Absolute per-unit price floor for volume-eligible FF (qty_pricing, not info_only):
    # the ramp's 29% off $70 lands at $49.70, but the FF minimum unit price is a clean
    # $50. Applied only when list >= this floor, so cheaper FFs (e.g. 50%-off powders)
    # keep their own lower wholesale floor + full volume discount. Glen 2026-07-11.
    "ff_min_unit_cents": 5000,
    # discount TYPES (console-toggleable, non-additive; see pricing_settings.py):
    # same_sku = per-line SKU qty (open to everyone); program_total = order-total,
    # gated on paid membership; open_total = order-total, everyone (default OFF —
    # conflicts with the public store; inherits legacy volume_anchors on back-compat).
    "discounts": {
        "same_sku":      {"enabled": True,  "anchors": [[1, 0], [12, 29]]},
        # Member order-total curve reaches the $50 floor at 12 bottles, the curve Rae's
        # invoices run (volume_anchors): $65 at 4, $61 at 6, $56 at 9 (card #1467).
        "program_total": {"enabled": True,  "anchors": [[1, 0], [12, 29]]},
        "open_total":    {"enabled": False, "anchors": [[1, 0], [12, 0]]},
    },
}


def load_settings(overrides):
    """DEFAULTS merged with a dict of overrides (e.g. from pricing-settings.json)."""
    s = dict(DEFAULTS)
    for k, v in (overrides or {}).items():
        if v is not None:
            s[k] = v
    return s


def unit_floor_cents(product, list_cents, settings, kind):
    """Per-unit floor in cents. kind in ('discount','points').
    Precedence: absolute wholesale_cents > per-SKU pct > global pct."""
    list_cents = int(list_cents)
    whole = product.get("wholesale_cents")
    if kind == "discount":
        if whole is not None:
            base_floor = int(whole)
        else:
            pct = product.get("sku_discount_floor_pct", settings["discount_floor_pct"])
            base_floor = int(round(list_cents * pct))
        # FF minimum unit price: a volume-eligible FF (qty_pricing, not info_only) never
        # discounts below ff_min_unit_cents ($50) — but only when its list is at/above that
        # floor, so a cheap FF keeps its own lower floor and full volume discount. Explicit
        # per-client/override prices bypass this (callers return the override before the floor).
        ff_min = int(settings.get("ff_min_unit_cents") or 0)
        if (ff_min and list_cents >= ff_min
                and product.get("qty_pricing") and not product.get("info_only")):
            return max(base_floor, ff_min)
        return base_floor
    if kind == "points":
        if whole is not None:
            allowance = int(round(list_cents * (settings["discount_floor_pct"]
                                                - settings["points_floor_pct"])))
            return int(whole) - allowance
        pct = product.get("sku_points_floor_pct", settings["points_floor_pct"])
        return int(round(list_cents * pct))
    raise ValueError(f"unknown kind: {kind!r}")


def apply_discount(list_cents, pct, floor_cents):
    """Apply a single percentage discount, never below floor_cents.

    A discounted price is a whole dollar, rounded UP, and so is the floor it clamps to.
    Glen 2026-10-02: "We're getting away from uneven dollar pricing." No discount leaves
    the list price as the catalog has it, and rounding never lifts a price above its list.
    Price PER UNIT: rounding a multi-unit line total would leave cents on each bottle.

    A discount that would round away to nothing (5% off $9.97 rounds back up to $9.97)
    drops to the next whole dollar below list instead, if the floor allows: the buyer
    always saves something. Glen 2026-10-02: "10% off a $10 item, so it would be $9"."""
    list_cents = int(list_cents)
    if not pct or pct <= 0:
        return list_cents
    discounted = int(round(list_cents * (1 - pct / 100.0)))
    price = max(discounted, int(floor_cents))
    price = min(-(-price // 100) * 100, list_cents)
    if price >= list_cents and discounted < list_cents:
        next_down = (list_cents - 1) // 100 * 100
        if next_down >= int(floor_cents) and next_down > 0:
            price = next_down
    return price


def whole_dollars(cents):
    """Cents rounded DOWN to a whole dollar. Points redeem in whole dollars only, 20
    points at a time (Glen, 2026-10-01), so a redemption never leaves cents on a price."""
    return max(0, int(cents)) // 100 * 100


def apply_points(price_cents, points_cents, floor_cents):
    """Subtract points (in redemption-value cents) but never below floor_cents, in
    whole dollars only. Returns (new_price_cents, points_actually_used_cents)."""
    price_cents = int(price_cents)
    reducible = max(0, price_cents - int(floor_cents))
    used = whole_dollars(min(max(0, int(points_cents)), reducible))
    return price_cents - used, used


# Points redeem on services only (Glen, 2026-10-10: "the 5% is earned on purchase of
# products at full price, and redeemable on services"; "membership and courses, too").
# Never on a product line or shipping. water-ionizer-installment is a payment toward an
# ionizer balance, so it is not a service here.
POINTS_REDEEM_SLUGS = frozenset({
    "biofield-analysis", "evox-session", "membership", "family-membership",
    "ash-practitioner-cert", "ash-practitioner-cert-monthly", "oasis-tools-install-cert",
})
# Invoice membership lines carry "membership:<tier>" slugs (dashboard.membership_products).
_MEMBERSHIP_LINE_PREFIX = "membership:"
# Per-order points cap on one service. Glen, 2026-10-11, on the $13,997 install: "It could
# pay for a portion of it, say up to $1000". Sold as one item, so the cap is per order.
POINTS_REDEEM_CAP_CENTS = {"oasis-tools-install-cert": 100_000}


def points_redeemable(slug):
    """True when points may be spent on a line with this slug."""
    s = (slug or "").strip().lower()
    return s in POINTS_REDEEM_SLUGS or s.startswith(_MEMBERSHIP_LINE_PREFIX)


class PointsCapTracker:
    """Per-order points cap per slug across the order's lines."""

    def __init__(self):
        self._used = {}

    def allow(self, slug, cents):
        """How much of `cents` the slug's cap still allows. Records nothing."""
        s = (slug or "").strip().lower()
        cap = POINTS_REDEEM_CAP_CENTS.get(s)
        cents = max(0, int(cents))
        return cents if cap is None else min(cents, max(0, cap - self._used.get(s, 0)))

    def record(self, slug, cents):
        s = (slug or "").strip().lower()
        self._used[s] = self._used.get(s, 0) + max(0, int(cents))


def points_room_cents(lines, settings, product_for, product_points_cents=0):
    """Most points (cents, whole dollars) an order's stored lines can take: the services,
    each above its points floor and within any per-order cap, plus up to
    product_points_cents on the products, each above its points floor. Used by the
    invoice paths, which price outside compute(). lines: stored order items with slug,
    unit_cents and qty. product_for(slug) returns the catalog product or {}."""
    service, product = _room_split(lines, settings, product_for)
    return whole_dollars(service + min(product, max(0, int(product_points_cents or 0))))


def service_room_cents(lines, settings, product_for):
    """The part of points_room_cents the service lines can take."""
    return whole_dollars(_room_split(lines, settings, product_for)[0])


def _room_split(lines, settings, product_for):
    caps = PointsCapTracker()
    service = product = 0
    for it in lines or []:
        if not isinstance(it, dict) or it.get("gift"):
            continue
        slug = it.get("slug") or ""
        p = product_for(slug) or {}
        unit = int(it.get("unit_cents") or 0)
        list_cents = int(p.get("price_cents") or unit)
        floor = unit_floor_cents(p, list_cents, settings, "points")
        line_room = max(0, unit - floor) * int(it.get("qty") or 1)
        if points_redeemable(slug):
            take = caps.allow(slug, line_room)
            caps.record(slug, take)
            service += take
        else:
            product += line_room
    return service, product


def _ramp_pct(qty, anchors):
    """Linear-interpolated pct through ascending [qty, pct] anchors; flat beyond the last."""
    q = max(0, int(qty or 0))
    if q <= anchors[0][0]:
        return float(anchors[0][1])
    for (m0, p0), (m1, p1) in zip(anchors, anchors[1:]):
        if q <= m1:
            return p0 + (p1 - p0) * (q - m0) / (m1 - m0)
    return float(anchors[-1][1])


def volume_pct(months, settings):
    """Legacy OWNER in-house / product-page order-total ramp (reads volume_anchors)."""
    return _ramp_pct(months, settings["volume_anchors"])


def _discount_cfg(settings):
    """Back-compat mirror of pricing_settings.effective(): return settings['discounts']
    if present+truthy, else synthesize from legacy volume_anchors with open_total DISABLED."""
    d = settings.get("discounts")
    if isinstance(d, dict) and d:
        return d
    legacy = settings.get("volume_anchors") or DEFAULTS["volume_anchors"]
    base = DEFAULTS["discounts"]
    return {
        "same_sku":      {"enabled": base["same_sku"]["enabled"],
                          "anchors": [list(a) for a in base["same_sku"]["anchors"]]},
        "program_total": {"enabled": base["program_total"]["enabled"],
                          "anchors": [list(a) for a in base["program_total"]["anchors"]]},
        "open_total":    {"enabled": False, "anchors": [list(a) for a in legacy]},
    }


def same_sku_pct(line_qty, settings):
    """Per-line SKU-quantity discount pct (open to everyone, default ON)."""
    d = _discount_cfg(settings)["same_sku"]
    return _ramp_pct(line_qty, d["anchors"]) if d.get("enabled") else 0.0


def program_total_pct(total_qty, settings, program_member):
    """Order-total discount pct, gated on paid-program membership (default ON)."""
    d = _discount_cfg(settings)["program_total"]
    return _ramp_pct(total_qty, d["anchors"]) if (d.get("enabled") and program_member) else 0.0


def open_total_pct(total_qty, settings):
    """Order-total discount pct, open to everyone (default OFF)."""
    d = _discount_cfg(settings)["open_total"]
    return _ramp_pct(total_qty, d["anchors"]) if d.get("enabled") else 0.0


def compute(items, *, settings, subscriber_tier_pct=None, coupon_pct=None,
            points_to_redeem_cents=0, channel="retail", ship_to_state=None,
            resale_ok=False, tax_fn=None, program_member=False, repertoire_slugs=None,
            product_points_cents=0):
    """Price a cart. The single % discount per line = the best (non-additive) of:
    type1 same-SKU (this line's own qty, open to everyone, default ON), type2
    program-total (order-total months, gated on program_member, default ON) or
    type3 open-total (order-total months, everyone, default OFF), and sub-or-coupon.
    Subscriber tier and coupon never stack (subscriber wins if present). Points apply
    after, then GET tax on the discounted subtotal. Base is the TRUE single-unit list, so
    floors always anchor to list.

    items: [{"slug","name","qty","product","unit_cents","months","volume_eligible"}]
    Returns a dict with per-line breakdown + order totals.

    subscriber_tier_pct may be an int|None (applied uniformly to every line, back-compat)
    or a callable(item)->int|None applied per line (e.g. a richer loyalty ladder for
    bundle lines vs. single-SKU lines within the same subscription/order).

    Points are allocated greedily in item-list order; the first item consumes points first.
    Service lines take points first (points_redeemable), within POINTS_REDEEM_CAP_CENTS.
    Product lines then take at most product_points_cents of what is left: the buyer's
    referral and other non-purchase points (Glen, 2026-10-11). Own-purchase points never
    reach a product. Each line still stops at its points floor.
    """
    def _sub_pct(it):
        v = subscriber_tier_pct(it) if callable(subscriber_tier_pct) else subscriber_tier_pct
        return v

    # A fixed-price product (the custom Terrain Restore, Glen 2026-10-19) still counts
    # toward the order's volume months when flagged counts_toward_volume.
    total_months = sum(int(it.get("months") or 0) for it in items
                       if it.get("volume_eligible")
                       or (it.get("product") or {}).get("counts_toward_volume"))
    open_pct = open_total_pct(total_months, settings)
    prog_pct = program_total_pct(total_months, settings, program_member)
    points_left = whole_dollars(points_to_redeem_cents or 0)
    caps = PointsCapTracker()
    priced = []   # (item, qty, line_list, after_disc, pts_floor, line_pct)

    for it in items:
        p = it["product"]
        qty = int(it["qty"])
        unit_list = int(it["unit_cents"])
        line_list = unit_list * qty
        eligible = bool(it.get("volume_eligible"))
        sub_pct = _sub_pct(it)
        base_pct = coupon_pct or 0
        if sub_pct is not None:
            base_pct = sub_pct              # subscriber tier wins whenever present, even 0
        t1 = same_sku_pct(qty, settings) if eligible else 0.0       # type1: this line's SKU qty
        order_pct = max(prog_pct, open_pct) if eligible else 0.0     # type2 (gated) / type3
        rep_pct = 0.0
        if repertoire_slugs and eligible and (it.get("slug") or "").strip().lower() in repertoire_slugs:
            # repertoire_reorder_pct is stored as a 0-1 fraction (like discount_floor_pct);
            # line_pct/apply_discount work in 0-100 percent, so convert here.
            rep_pct = float(settings.get("repertoire_reorder_pct") or 0.0) * 100.0
        line_pct = max(t1, order_pct, base_pct, rep_pct)             # non-additive: best single offer
        if p.get("fixed_price"):
            line_pct = 0.0          # never discounted: "yes, always $70" (Glen, 2026-10-19)
        disc_floor = unit_floor_cents(p, unit_list, settings, "discount")
        pts_floor = unit_floor_cents(p, unit_list, settings, "points") * qty
        # Per unit, then times qty, so every bottle is a whole dollar (see apply_discount).
        after_disc = apply_discount(unit_list, line_pct, disc_floor) * qty
        priced.append([it, qty, line_list, after_disc, pts_floor, line_pct, 0])

    # Services first, within any per-order cap on the slug; then products, from the
    # product allowance only.
    for row in priced:
        it, after_disc, pts_floor = row[0], row[3], row[4]
        if not points_redeemable(it.get("slug")):
            continue
        _, used = apply_points(after_disc, caps.allow(it.get("slug"), points_left), pts_floor)
        caps.record(it.get("slug"), used)
        points_left -= used
        row[6] = used
    product_left = min(points_left, whole_dollars(product_points_cents or 0))
    product_points = 0
    for row in priced:
        it, after_disc, pts_floor = row[0], row[3], row[4]
        if points_redeemable(it.get("slug")):
            continue
        _, used = apply_points(after_disc, product_left, pts_floor)
        product_left -= used
        product_points += used
        row[6] = used

    lines, subtotal, total_discount, total_points = [], 0, 0, 0
    for it, qty, line_list, after_disc, _floor, line_pct, used in priced:
        after_pts = after_disc - used
        lines.append({
            "slug": it["slug"], "name": it["name"], "qty": qty,
            "list_cents": line_list, "discount_cents": line_list - after_disc,
            "points_cents": used, "line_total_cents": after_pts, "pct_applied": line_pct,
        })
        subtotal += after_pts
        total_discount += (line_list - after_disc)
        total_points += used

    get_cents = tax_fn(subtotal, channel=channel, ship_to_state=ship_to_state,
                       resale_ok=resale_ok) if tax_fn else 0
    return {
        "lines": lines,
        "subtotal_cents": subtotal,
        "discount_cents": total_discount,
        "points_redeemed_cents": total_points,
        "points_product_cents": product_points,
        "volume_months": total_months,
        "volume_pct": max(prog_pct, open_pct),
        "get_cents": get_cents,
        "total_cents": subtotal + get_cents,
    }
