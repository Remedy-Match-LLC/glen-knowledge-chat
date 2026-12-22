"""Journey-state engine for the /begin progressive-disclosure funnel.

Pure functions over a sqlite3 connection. Routes in app.py manage the
connection + _db_lock; tests pass their own connection. See
docs/superpowers/specs/2026-05-28-progressive-disclosure-funnel-design.md
"""

import json
import re
import sqlite3
import urllib.parse

from datetime import datetime, timedelta, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


def init_journey_tables(cx):
    cx.execute("""
        CREATE TABLE IF NOT EXISTS journey_state (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id      TEXT,
            email           TEXT,
            first_name      TEXT,
            ref_slug        TEXT,
            current_rung    TEXT    DEFAULT 'arrival',
            unlocked_gates  TEXT    DEFAULT '[]',
            awareness_stage TEXT    DEFAULT 'unknown',
            path            TEXT    DEFAULT 'none',
            tos_agreed_at   TEXT,
            tos_version     TEXT,
            last_signal     TEXT,
            created_at      TEXT    NOT NULL,
            updated_at      TEXT    NOT NULL
        )
    """)
    cx.execute("CREATE INDEX IF NOT EXISTS idx_journey_session ON journey_state(session_id)")
    cx.execute("CREATE INDEX IF NOT EXISTS idx_journey_email   ON journey_state(email)")
    # Slice 2 additive migration — awareness classification timestamp.
    try:
        cx.execute("ALTER TABLE journey_state ADD COLUMN awareness_classified_at TEXT")
    except Exception:
        pass  # already exists
    # Piece 3 additive migration — explicit last name capture.
    try:
        cx.execute("ALTER TABLE journey_state ADD COLUMN last_name TEXT")
    except Exception:
        pass  # already exists
    # Next-step chips — persisted travel style ('mission'|'adventure').
    try:
        cx.execute("ALTER TABLE journey_state ADD COLUMN travel_style TEXT DEFAULT 'unknown'")
    except Exception:
        pass  # already exists
    cx.execute("""
        CREATE TABLE IF NOT EXISTS journey_events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          TEXT NOT NULL,
            session_id  TEXT,
            email       TEXT,
            trigger     TEXT NOT NULL,
            detail      TEXT DEFAULT '',
            rung_before TEXT,
            rung_after  TEXT
        )
    """)
    cx.execute("""
        CREATE TABLE IF NOT EXISTS affiliate_social_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL, slug TEXT NOT NULL, email TEXT,
            url TEXT NOT NULL, platform TEXT DEFAULT '',
            points INTEGER, views INTEGER, likes INTEGER, shares INTEGER,
            reviewed_at TEXT
        )
    """)
    cx.commit()


RUNGS = ["arrival", "listening", "inquire", "personalize", "free_tier",
         "explore_voice", "assess", "choose_path", "ascend", "advocate"]
RUNG_INDEX = {r: i for i, r in enumerate(RUNGS)}

# All accepted unlock triggers. The page (slice 1) only fires the first six;
# the rest are accepted so the engine spine is forward-compatible with later
# slices (rooms built in slices 4-6).
VALID_TRIGGERS = {
    "load", "video", "scroll", "question", "name", "email", "tos",
    "voice", "scan", "quiz", "paid_fork", "purchase", "share_video",
    "deep_link", "care_fork",
    "course_ww", "intake", "masterclass", "biofield", "ascend",
}

# Gate keys stored in unlocked_gates (email/tos drive their own columns, but
# are still recorded as gates for completeness). care_fork is a pure analytics
# fork (solo vs Continuous Care) like load/deep_link — it must NOT create a gate.
GATE_TRIGGERS = VALID_TRIGGERS - {"load", "deep_link", "care_fork"}

# ---------------------------------------------------------------------------
# Awareness-stage inference (Slice 2)
# ---------------------------------------------------------------------------

AWARENESS_RANK = {"unknown": 0, "problem": 1, "solution": 2, "product": 3, "most": 4}

# Deliberately MINIMAL seed lists (refined from data over time, not hand-tuned
# here). Case-insensitive substring match on recent chat text.
_PRODUCT_KEYWORDS = ["e4l", "evox", "neuro magnesium", "retina renew", "zyto",
                     "voice scan", "bioenergetic"]
_SOLUTION_KEYWORDS = ["detox", "cleanse", "frequency", "remedy", "supplement",
                      "protocol", "natural healing", "biofield", "energetic"]
_PROBLEM_KEYWORDS = ["tired", "fatigue", "pain", "can't sleep", "cant sleep",
                     "insomnia", "anxious", "anxiety", "bloated", "headache",
                     "stress", "vision"]
_PRODUCT_GATES = {"paid_fork", "purchase", "scan", "quiz", "voice"}


def _max_awareness(a, b):
    return a if AWARENESS_RANK.get(a, 0) >= AWARENESS_RANK.get(b, 0) else b


def infer_awareness_heuristic(want, gates, query_texts):
    """Cold-start awareness signal from explicit intent, gates opened, and recent
    chat text. Returns one of AWARENESS_RANK's keys."""
    if want:
        return "most"
    gates = set(gates or ())
    if gates & _PRODUCT_GATES:
        return "product"
    text = " ".join(query_texts or []).lower()
    if any(k in text for k in _PRODUCT_KEYWORDS):
        return "product"
    if any(k in text for k in _SOLUTION_KEYWORDS):
        return "solution"
    if any(k in text for k in _PROBLEM_KEYWORDS):
        return "problem"
    return "unknown"


# The E4L handoff goes through our own bridge page, never straight to the
# Energy4Life signup. The bridge names what that form will ask for, captures the
# email so the async scan-freshness ingest can match the scan back to this
# client, and decides portal-vs-signup in ONE place. `?c=` carries the surface
# that sent them, so per-surface attribution survives the extra hop.
SCAN_BRIDGE = "/begin/scan"


def scan_bridge_href(campaign="begin-scan"):
    return f"{SCAN_BRIDGE}?c={campaign}"


WANT_TARGETS = {
    "e4l":     scan_bridge_href("begin-deeplink-e4l"),
    "quiz":    "/begin/doorway",
    "join":    "https://truly.vip/Join",
    "results": "https://truly.vip/Results",
    "voice":   "/begin/voice",
    "path":    "/begin/path",
    "ascend":  "/begin/ascend",
}


def resolve_want(want, ref=""):
    """Return the threaded external URL for a live ?want= target, else None."""
    key = (want or "").strip().lower()
    base = WANT_TARGETS.get(key)
    if not base:
        return None
    if base.startswith("/"):      # internal target — same-origin, no utm
        return base
    slug = (ref or "remedy-match").strip() or "remedy-match"
    sep = "&" if "?" in base else "?"
    return (f"{base}{sep}utm_source={urllib.parse.quote(slug)}"
            f"&utm_medium=affiliate&utm_campaign=begin-deeplink-{key}")


def compute_rung(gates, email, tos_agreed):
    """Derive the highest rung reached. Monotonic in ladder order. The
    free_tier rung specifically requires BOTH an email and ToS agreement."""
    gates = set(gates or ())
    rung = "arrival"
    if "video" in gates or "scroll" in gates:
        rung = "listening"
    if "question" in gates:
        rung = "inquire"
    if "name" in gates:
        rung = "personalize"
    if email and tos_agreed:
        rung = "free_tier"
    if "voice" in gates:
        rung = "explore_voice"
    if "scan" in gates or "quiz" in gates:
        rung = "assess"
    if "paid_fork" in gates:
        rung = "choose_path"
    if "purchase" in gates:
        rung = "ascend"
    if "share_video" in gates:
        rung = "advocate"
    return rung


_RUNG_LAYERS = {
    "arrival":      ["layer0"],
    "listening":    ["layer0", "layer1"],
    "inquire":      ["layer0", "layer1", "layer2"],
    "personalize":  ["layer0", "layer1", "layer2", "layer3"],
    "free_tier":    ["layer0", "layer1", "layer2", "layer3", "layer4", "layer5"],
}
# Full unfolding surface (layer0-5) stays visible at every rung at/above free_tier.
_ALL_LAYERS = ["layer0", "layer1", "layer2", "layer3", "layer4", "layer5"]


def reveal_for(rung, awareness="unknown"):
    # gate-skip: product/most-aware visitors see the full unfolding surface
    if AWARENESS_RANK.get(awareness, 0) >= AWARENESS_RANK["product"]:
        return list(_ALL_LAYERS)
    if RUNG_INDEX.get(rung, 0) >= RUNG_INDEX["free_tier"]:
        return list(_ALL_LAYERS)
    return list(_RUNG_LAYERS.get(rung, ["layer0"]))


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

# Strings the funnel itself puts in front of a client as a tappable first reply.
# Whatever they tap becomes the first message, and the hero used to store that as
# their name -- so four real CRM contacts ended up called "Sharper vision" and got
# "Hi Sharper vision," from the sequences. We own this list, so refusing it at the
# writer is exact: no heuristic, no false positive on a real name like "Mary Alice".
# Built lazily because the chip constants are defined further down this module.
_CHIP_LABELS_CACHE = None


def _norm_label(s):
    """Lowercase, drop commas, collapse whitespace. Applied to BOTH sides of the
    comparison so "Actually, let me explore instead" cannot slip through on its
    punctuation."""
    return " ".join((s or "").lower().replace(",", " ").split())


def _chip_labels():
    global _CHIP_LABELS_CACHE
    if _CHIP_LABELS_CACHE is None:
        _CHIP_LABELS_CACHE = frozenset(
            _norm_label(l) for l in (
                list(SEED_OUTCOME_CHIPS)
                + [c["label"] for c in _STYLE_FORK_CHIPS]
                + [_CROSSOVER_TO_MISSION["label"], _CROSSOVER_TO_ADVENTURE["label"]]))
    return _CHIP_LABELS_CACHE


def _clean_name_like(raw):
    """Python mirror of the hero's cleanName(): strip a lead-in, drop punctuation,
    keep the first two words. "I'm on a mission" -> "on a". Kept in step with
    static/begin.html so the writer refuses exactly what the reader could produce."""
    s = re.sub(r"^(i\s*am|i'?m|my name is|it'?s|this is|call me)\s+", "",
               (raw or "").strip(), flags=re.I)
    s = re.sub(r"[^A-Za-z' -]", " ", s).strip()
    return " ".join(s.split()[:2])[:40] if s else ""


def _chip_label_fragment(name):
    """True if `name` is one of our chip labels, or the fragment cleanName() leaves
    of one. Exact set membership, never a heuristic."""
    n = _norm_label(name)
    if not n:
        return False
    labels = _chip_labels()
    return n in labels or n in {_norm_label(_clean_name_like(l)) for l in labels}


def scrub_first_name(name):
    """A first name we are willing to store. Empty for anything that is really one
    of our own chip labels. Deliberately narrow: guessing whether free text is a
    name is what caused the damage, so this only refuses what we KNOW we emitted."""
    n = (name or "").strip()
    return "" if _chip_label_fragment(n) else n


def _row_for_session(cx, session_id):
    cx.row_factory = sqlite3.Row
    return cx.execute(
        "SELECT * FROM journey_state WHERE session_id=? ORDER BY id DESC LIMIT 1",
        (session_id,)).fetchone()


# ---------------------------------------------------------------------------
# record_unlock — mutating entry point
# ---------------------------------------------------------------------------

def record_unlock(cx, *, session_id, trigger, email="", detail="",
                  first_name="", last_name="", tos=False, ref_slug="", tos_version="",
                  want="", query_texts=None, path=""):
    if trigger not in VALID_TRIGGERS:
        raise ValueError(f"invalid trigger: {trigger!r}")
    cx.row_factory = sqlite3.Row
    now = _now()
    row = _row_for_session(cx, session_id)

    if row is None:
        gates = set()
        existing = dict(email="", first_name="", last_name="", ref_slug="",
                        tos_agreed_at=None, tos_version=None,
                        created_at=now)
    else:
        gates = set(json.loads(row["unlocked_gates"] or "[]"))
        existing = dict(row)

    rung_before = compute_rung(
        gates, existing.get("email") or "",
        bool(existing.get("tos_agreed_at")))

    if trigger in GATE_TRIGGERS:
        gates.add(trigger)
    new_email = (email or existing.get("email") or "").strip().lower()
    new_first = scrub_first_name(first_name) or existing.get("first_name") or ""
    new_first = new_first.strip()
    new_last = (last_name or existing.get("last_name") or "").strip()
    new_ref = (ref_slug or existing.get("ref_slug") or "").strip()
    tos_at = existing.get("tos_agreed_at")
    tos_ver = existing.get("tos_version")
    if trigger == "tos" or tos:
        tos_at = tos_at or now
        tos_ver = tos_version or tos_ver

    rung_after = compute_rung(gates, new_email, bool(tos_at))
    gates_json = json.dumps(sorted(gates))

    _persisted_aw = (existing.get("awareness_stage") if row is not None else "unknown") or "unknown"
    # awareness is inferred from the POST-add gate set (a just-opened
    # product/assessment gate immediately implies product-awareness)
    _new_aw = _max_awareness(_persisted_aw, infer_awareness_heuristic(want, gates, query_texts))

    _persisted_path = (existing.get("path") if row is not None else "none") or "none"
    _new_path = path if (path and path != "none") else _persisted_path

    if row is None:
        cx.execute("""
            INSERT INTO journey_state
              (session_id, email, first_name, last_name, ref_slug, current_rung,
               unlocked_gates, awareness_stage, path, tos_agreed_at,
               tos_version, last_signal, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (session_id, new_email, new_first, new_last, new_ref, rung_after,
              gates_json, _new_aw, _new_path, tos_at, tos_ver, trigger,
              now, now))
    else:
        cx.execute("""
            UPDATE journey_state SET
              email=?, first_name=?, last_name=?, ref_slug=?, current_rung=?,
              unlocked_gates=?, awareness_stage=?, path=?, tos_agreed_at=?,
              tos_version=?, last_signal=?, updated_at=?
            WHERE id=?
        """, (new_email, new_first, new_last, new_ref, rung_after, gates_json,
              _new_aw, _new_path, tos_at, tos_ver, trigger, now, row["id"]))

    cx.execute("""
        INSERT INTO journey_events
          (ts, session_id, email, trigger, detail, rung_before, rung_after)
        VALUES (?,?,?,?,?,?,?)
    """, (now, session_id, new_email, trigger, detail[:500],
          rung_before, rung_after))
    cx.commit()
    state = get_state(cx, session_id=session_id)
    state["rung_before"] = rung_before
    return state


def set_travel_style(cx, *, session_id, style, email=""):
    """Persist the visitor's chosen travel style ('mission'|'adventure')."""
    if style not in ("mission", "adventure"):
        raise ValueError(f"bad travel_style: {style!r}")
    cx.row_factory = sqlite3.Row
    now = _now()
    cur = cx.execute(
        "SELECT id FROM journey_state WHERE session_id=? ORDER BY id DESC LIMIT 1",
        (session_id,)).fetchone()
    if cur is not None:
        cx.execute("UPDATE journey_state SET travel_style=?, updated_at=? WHERE id=?",
                   (style, now, cur["id"]))
    else:
        cx.execute(
            "INSERT INTO journey_state (session_id, email, travel_style, created_at, updated_at) "
            "VALUES (?,?,?,?,?)", (session_id, email, style, now, now))
    cx.execute(
        "INSERT INTO journey_events (ts, session_id, email, trigger, detail) "
        "VALUES (?,?,?,?,?)", (now, session_id, email, "travel_style", style))
    cx.commit()
    return get_state(cx, session_id=session_id, email=email)


# ---------------------------------------------------------------------------
# get_state — non-destructive read + email aggregation
# ---------------------------------------------------------------------------

def _default_state(session_id, email):
    return {
        "session_id": session_id, "email": email or "", "first_name": "",
        "last_name": "",
        "ref_slug": "", "current_rung": "arrival", "unlocked_gates": [],
        "awareness_stage": "unknown", "path": "none",
        "tos_agreed_at": None, "tos_version": None,
        "reveal": reveal_for("arrival"), "surfaced_cards": [],
        "travel_style": "unknown",
    }


def get_state(cx, session_id="", email=""):
    """Return the visitor's aggregated journey state. When an email is known,
    union the gates across ALL rows sharing that email (cross-device
    continuity) plus the current session row. Non-destructive."""
    cx.row_factory = sqlite3.Row
    email = (email or "").strip().lower()
    rows = []
    seen = set()
    if email:
        for r in cx.execute(
                "SELECT * FROM journey_state WHERE LOWER(email)=?", (email,)):
            rows.append(r); seen.add(r["id"])
    if session_id:
        r = _row_for_session(cx, session_id)
        if r is not None and r["id"] not in seen:
            rows.append(r)
    if not rows:
        return _default_state(session_id, email)

    gates = set()
    first_name = ""
    last_name = ""
    ref_slug = ""
    email_final = email
    tos_at = None
    tos_ver = None
    path = "none"
    awareness = "unknown"
    created_at = None
    travel_style = "unknown"
    for r in rows:
        gates |= set(json.loads(r["unlocked_gates"] or "[]"))
        first_name = first_name or (r["first_name"] or "")
        last_name = last_name or (r["last_name"] or "")
        ref_slug = ref_slug or (r["ref_slug"] or "")
        email_final = email_final or (r["email"] or "")
        tos_at = tos_at or r["tos_agreed_at"]
        tos_ver = tos_ver or r["tos_version"]
        if (r["path"] or "none") != "none":
            path = r["path"]
        awareness = _max_awareness(awareness, r["awareness_stage"] or "unknown")
        if created_at is None or (r["created_at"] and r["created_at"] < created_at):
            created_at = r["created_at"]
        if (r["travel_style"] or "unknown") != "unknown":
            travel_style = r["travel_style"]

    rung = compute_rung(gates, email_final, bool(tos_at))
    return {
        "session_id": session_id, "email": email_final, "first_name": first_name,
        "last_name": last_name,
        "ref_slug": ref_slug, "current_rung": rung,
        "unlocked_gates": sorted(gates), "awareness_stage": awareness,
        "path": path, "tos_agreed_at": tos_at, "tos_version": tos_ver,
        "reveal": reveal_for(rung, awareness), "surfaced_cards": [],
        "travel_style": travel_style,
    }


def set_awareness(cx, session_id, stage):
    """Persist an awareness stage upward (never regresses) for a session and
    stamp awareness_classified_at. Used by the background Haiku classifier."""
    cx.row_factory = sqlite3.Row
    now = _now()
    rows = cx.execute(
        "SELECT id, awareness_stage FROM journey_state WHERE session_id=?",
        (session_id,)).fetchall()
    for r in rows:
        merged = _max_awareness(r["awareness_stage"] or "unknown", stage)
        cx.execute(
            "UPDATE journey_state SET awareness_stage=?, awareness_classified_at=?, "
            "updated_at=? WHERE id=?",
            (merged, now, now, r["id"]))
    cx.commit()


# ---------------------------------------------------------------------------
# Slice 3 — CARD_CATALOG + card_href + _card
# ---------------------------------------------------------------------------

CARD_CATALOG = {
    "quiz":               {"title": "Speak with your guide",
                           "sub": "Say what you are living with. In a minute, hear what your body is asking for.",
                           "base_url": "/begin/doorway", "internal": True},
    "e4l_scan":           {"title": "Your Voice Reveals What Your Body Knows",
                           "sub": "A 10-second scan shows your body's current priorities",
                           "base_url": scan_bridge_href("begin-card-e4l_scan"),
                           "internal": True},
    "intake":             {"title": "Begin Your Journey",
                           "sub": "Personalized guidance starts with understanding your story",
                           "base_url": "https://truly.vip/Join", "internal": False},
    "voice_distinctions": {"title": "Listen Deeper — Your Voice & Frequencies",
                           "sub": "5-Element toning · voice-sample analysis · Bioenergetic Wellness Scan · EVOX",
                           "base_url": "/begin/voice", "internal": True},
    "remedy_match":       {"title": "Find Your Perfect Remedy Match",
                           "sub": "A few questions to match you to your one perfect remedy",
                           "base_url": "/begin/match", "internal": True},
    # Internal on purpose: the old remedymatch.com storefront carries only a
    # fraction of the catalog, clients have been unable to check out there, and
    # it is currently serving a maintenance page. Every catalog slug has a live
    # page at /begin/product/<slug>, reached from the matcher.
    "product":            {"title": "Shop Remedies With Guidance",
                           "sub": "Tell Dr. Glen's guide what you need, then open the exact remedy page with current pricing",
                           "base_url": "/begin/match", "internal": True},
    "founding_offer":     {"title": "Neuro Magnesium - Founding Batch",
                           "sub": "Reserve your bottle from the first founding batch",
                           "base_url": "/begin/product/neuro-magnesium", "internal": True},
    "ash_course":         {"title": "Wellness Whispering MasterClass & Community",
                           "sub": "The Accelerated Self Healing™ approach, step by step",
                           "base_url": "https://truly.vip/WellnessWhispering", "internal": False},
    "ash_masterclass":    {"title": "The Path Deeper: Choose Your Depth",
                           "sub": "From a free orientation to full immersion. See the whole spectrum of how you can go further.",
                           "base_url": "/begin/ascend", "internal": True},
    "pay_forward":        {"title": "Share Your Results, Lift Others",
                           "sub": "Pass your healing forward — and earn as you do",
                           "base_url": "/begin/path", "internal": True},
    "practitioner":       {"title": "Find a Practitioner Near You",
                           "sub": "Connect with a practitioner who fits your path",
                           "base_url": "/practitioner-finder", "internal": True},
}


OPENING_PROMPT = ("Are you here on a mission to achieve a certain outcome? "
                  "Or are you looking for an adventure as you explore what's possible?")
MISSION_PROMPT = "What would you love to change?"
SEED_OUTCOME_CHIPS = ["Sharper vision", "More energy", "Deeper sleep", "Calm", "Something else"]

_STYLE_FORK_CHIPS = [
    {"label": "I'm on a mission",   "action": "style", "role": "primary",
     "value": "mission",   "href": None},
    {"label": "I'm here to explore", "action": "style", "role": "primary",
     "value": "adventure", "href": None},
]
_CROSSOVER_TO_MISSION = {"label": "Just tell me where to start", "action": "style",
                         "role": "secondary", "value": "mission", "href": None}
_CROSSOVER_TO_ADVENTURE = {"label": "Actually, let me explore instead", "action": "style",
                           "role": "secondary", "value": "adventure", "href": None}

_MISSION_LABELS = {
    "remedy_match":       "Get your remedy match",
    "e4l_scan":           "Start your Bioenergetic Wellness Scan",
    "voice_distinctions": "Explore what your voice reveals",
    "practitioner":       "Find a practitioner near you",
    "product":            "See your recommended formula",
    "founding_offer":     "See your recommended formula",
    "ash_course":         "Begin the healing course",
    "ash_masterclass":    "Step into the MasterClass",
    "pay_forward":        "Lift someone else",
    "quiz":               "Take the quick assessment",
    "intake":             "Start your intake",
}


def _thread_href(base_url, ref, campaign):
    """Internal (/...) base returned as-is; external base threaded with the
    ref-based utm. Shared by card_href and journey_map so threading stays in sync."""
    if base_url.startswith("/"):
        return base_url
    slug = (ref or "remedy-match").strip() or "remedy-match"
    sep = "&" if "?" in base_url else "?"
    return (f"{base_url}{sep}utm_source={urllib.parse.quote(slug)}"
            f"&utm_medium=affiliate&utm_campaign={campaign}")


def card_href(key, ref=""):
    c = CARD_CATALOG[key]
    return _thread_href(c["base_url"], ref, f"begin-card-{key}")


def _card(key, ref=""):
    c = CARD_CATALOG[key]
    return {"key": key, "title": c["title"], "sub": c["sub"], "href": card_href(key, ref)}


def next_step_prompt(state, query_texts=None):
    """The line ABOVE the chips. Empty on the root turn on purpose.

    The hero's scripted greeting already asks what they would love to change, so a
    prompt here stacked a second question in the same viewport -- and the chips
    beneath answered that second one, leaving the greeting's question hanging."""
    style = (state or {}).get("travel_style", "unknown")
    if style in ("unknown", "mission") and not _match_card_keys(state, query_texts):
        # The greeting is the question on the root turn; do not repeat it.
        return "" if style == "unknown" else MISSION_PROMPT
    return ""


# Glen's ruling 2026-08-22: after a purchase, stop offering the remedy matcher --
# but only for about a month. Their terrain moves; at some point a fresh match is
# the right next step again, not an insult.
PURCHASE_RECENCY_DAYS = 30


def purchased_recently(cx, email="", session_id="", days=PURCHASE_RECENCY_DAYS):
    """True if a purchase was recorded within the window.

    Reads journey_events, not the gate: a gate is permanent and cannot express
    "recently". The checkout already wrote a timestamped event here; it just was
    not being read, and the gate it should have set was never written at all.

    ISO-8601 UTC sorts lexicographically, so a string compare is a date compare."""
    if not (email or session_id):
        return False
    cutoff = (datetime.now(timezone.utc) - timedelta(days=int(days))).isoformat()
    try:
        if email:
            row = cx.execute(
                "SELECT 1 FROM journey_events WHERE trigger='purchase' "
                "AND LOWER(email)=? AND ts >= ? LIMIT 1",
                (email.strip().lower(), cutoff)).fetchone()
            if row:
                return True
        if session_id:
            return cx.execute(
                "SELECT 1 FROM journey_events WHERE trigger='purchase' "
                "AND session_id=? AND ts >= ? LIMIT 1",
                (session_id, cutoff)).fetchone() is not None
    except Exception:
        return False
    return False


def _mission_chips(state, ref="", query_texts=None, signals=None):
    keys = _match_card_keys(state, query_texts) or []
    recent_buyer = bool((signals or {}).get("purchased_recently"))
    dest_key = None
    for k in keys:
        # Bought in the last PURCHASE_RECENCY_DAYS -> don't send them back to the
        # matcher. Keyed on RECENCY, not on the permanent gate: the gate would
        # suppress the matcher forever, and a client whose terrain has moved on
        # should be matched again.
        if k == "remedy_match" and recent_buyer:
            continue
        dest_key = k
        break
    if dest_key is None:
        chips = [{"label": lbl, "action": "text", "role": "primary",
                  "value": None, "href": None} for lbl in SEED_OUTCOME_CHIPS]
        chips.append(dict(_CROSSOVER_TO_ADVENTURE))
        return chips
    card = _card(dest_key, ref)
    label = _MISSION_LABELS.get(dest_key, f"See {card['title']}")
    return [
        {"label": label, "action": "link", "role": "primary",
         "value": None, "href": card["href"]},
        dict(_CROSSOVER_TO_ADVENTURE),
    ]


_ADVENTURE_LABELS = {
    "scan": "Explore my biofield",
    "find": "Explore remedies",
    "heal": "Learn to heal",
    "give": "Lift others",
}


def _adventure_chips(state, ref="", query_texts=None, signals=None):
    jmap = {c["key"]: c for c in journey_map(state, ref=ref, signals=signals)}
    order = ["scan", "find", "heal"]
    rung = (state or {}).get("current_rung", "arrival")
    if RUNG_INDEX.get(rung, 0) >= RUNG_INDEX["free_tier"]:
        order.append("give")
    chips = []
    for k in order:
        card = jmap.get(k)
        if not card or card.get("status") == "done":
            continue
        chips.append({"label": _ADVENTURE_LABELS[k], "action": "link",
                      "role": "primary", "value": None, "href": card["href"]})
        if len(chips) == 3:
            break
    if not chips:   # never dead-end: point onward to giving / paying it forward
        give = jmap.get("give") or {}
        chips.append({"label": _ADVENTURE_LABELS["give"], "action": "link",
                      "role": "primary", "value": None,
                      "href": give.get("href") or "/begin/path"})
    chips.append(dict(_CROSSOVER_TO_MISSION))
    return chips


def next_step_chips(state, ref="", query_texts=None, signals=None):
    """Chips that ANSWER the question currently on screen.

    The root turn used to show the two style chips under OPENING_PROMPT ("mission
    or adventure?"). That asked the client how they would like to be navigated
    before they had said anything about themselves, and it competed with the
    greeting directly above it.

    Travel style is now INFERRED instead: an unknown style behaves as `mission`,
    so the root turn offers the seed outcome chips, which answer the greeting.
    Someone who names a concrete outcome is on a mission by definition, and the
    standing "Actually, let me explore instead" secondary is how they cross over --
    the same escape hatch every other block already had. OPENING_PROMPT and
    _STYLE_FORK_CHIPS are kept for the explicit switcher, not the root turn."""
    style = (state or {}).get("travel_style", "unknown")
    if style == "adventure":
        return _adventure_chips(state, ref, query_texts, signals)
    return _mission_chips(state, ref, query_texts, signals)


# ---------------------------------------------------------------------------
# Begin #2 - fixed 4-step journey map (distinct from surface()/CARD_CATALOG).
# All copy provisional (BNSN site pass later). done_gate/click_trigger are all
# existing VALID_TRIGGERS - no new gates.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# The ladder, named once.
# ---------------------------------------------------------------------------
# Four stages, each with a branded name and a plain verb. Both halves already
# existed and had drifted apart: the ribbon and the quest used the brands, the
# how-it-works block used bare verbs and only listed THREE of them, and the
# journey cards used ad-hoc parentheticals ("Your Biofield", "the root causes")
# of which only one was an actual stage name. A client cannot read a progress
# indicator whose stages they cannot name.
#
# This is the single source. static/shell-map.json must agree with it, and
# tests/test_ladder_naming.py fails if the two ever drift.
LADDER = {
    "scan": {"brand": "Wellness Whispering",       "verb": "Scan"},
    "find": {"brand": "Remedy Match",              "verb": "Find"},
    "heal": {"brand": "Accelerated Self Healing\u2122", "verb": "Heal"},
    "give": {"brand": "Healing Oasis",             "verb": "Give"},
}

LADDER_ORDER = ["scan", "find", "heal", "give"]


def stage_label(key):
    """The plain verb. Leads where the ladder is being EXPLAINED."""
    return LADDER[key]["verb"]


def stage_brand(key):
    """The branded name. Leads on the ribbon, where it is wayfinding."""
    return LADDER[key]["brand"]


JOURNEY_STEPS = [
    {"key": "scan", "label": stage_label("scan"), "paren": stage_brand("scan"), "steps": [
        {"key": "voice_scan", "label": "Bioenergetic Wellness Scan", "src": ("gate", "scan"),       "href": None},
        {"key": "ww_course",  "label": "Wellness Whispering MasterClass & Community", "src": ("gate", "course_ww"),  "href": "https://truly.vip/WellnessWhispering"}]},
    {"key": "find", "label": stage_label("find"), "paren": stage_brand("find"), "steps": [
        {"key": "match_chat", "label": "Match via chat",      "src": ("gate", "question"),   "href": "/begin/match"},
        {"key": "biofield",   "label": "Biofield interpretation", "src": ("gate", "biofield"), "href": "/begin/match"},
        # The map used to stop before the money. A purchase is the completion of
        # finding your remedy, so it belongs to Find rather than to a fifth stage
        # the four-stage canon (and the 5-hotspot quest scene) has no room for.
        {"key": "first_order", "label": "Your first order",   "src": ("gate", "purchase"),   "href": "/begin/match"},
        # The arc reads matched -> interpreted -> ordered -> ordered again. A
        # reorder belongs to Find rather than Heal: it is the same act as the
        # first order, repeated, and Glen confirms clients do it sometimes -- so
        # it lights for some and stays grey for others, which is what a progress
        # map is for. Predicate, not a gate: nothing writes a "reorder" trigger,
        # and inventing one would give us a step that could never light up.
        # href is /reorder (the magic-link reorder cart), NOT /begin/match: a
        # client reordering wants the thing they already chose, not to be matched
        # from scratch.
        #
        # defer_while purchased_recently: without it, a client who has scanned,
        # taken the course, been matched and JUST BOUGHT drops from "Find: done"
        # to "3 of 4" and the card is tagged "your next step" -- pointing a person
        # who paid days ago back at the matcher. That is the exact behaviour Glen
        # asked to suppress for ~30 days, so adding this step re-introduced it by
        # the side door. A reorder is not due while the last order is still fresh;
        # once PURCHASE_RECENCY_DAYS has passed the supply is running out and the
        # step becomes both visible and the honest next thing to do.
        {"key": "reorder",     "label": "Your reorder",       "src": ("predicate", "has_reordered"),
         "href": "/reorder", "defer_while": "purchased_recently"}]},
    {"key": "heal", "label": stage_label("heal"), "paren": stage_brand("heal"), "steps": [
        {"key": "intake",      "label": "Intake form",        "src": ("gate", "intake"),      "href": "https://truly.vip/Join"},
        {"key": "masterclass", "label": "Accelerated Self Healing™ MasterClass & Community",    "src": ("gate", "masterclass"), "href": "https://truly.vip/Intro"}]},
    {"key": "give", "label": stage_label("give"), "paren": stage_brand("give"), "steps": [
        {"key": "ambassador",   "label": "Be an Ambassador",  "src": ("predicate", "ambassador"),     "href": "/affiliate"},
        {"key": "bring_friend", "label": "Bring a friend",    "src": ("predicate", "referred_friend"), "href": "/begin/path"}]},
]


def _step_done(step, gates, signals):
    kind, name = step["src"]
    if kind == "gate":
        return name in gates
    return bool((signals or {}).get(name))


def _scan_first_href(signals, ref):
    """The Scan card's destination: always the bridge.

    #863 threaded `signals` through here so a returning client resolved to the
    portal rather than the signup. The bridge runs that same _has_e4l lookup
    itself, so this hands off unconditionally and there is one place that decides
    portal-vs-signup instead of two that can drift. `signals` and `ref` stay in
    the signature because journey_map passes them; the bridge reads the ref from
    the rm_ref cookie at handoff time, which also survives a client who arrives
    on the bridge from somewhere else."""
    return scan_bridge_href("begin-journey-scan")


def outbound_href(base_url, ref="", campaign="begin-scan"):
    """Thread the ref-based utm onto an external destination. Public wrapper so
    callers outside this module (the bridge route) do not reach into _thread_href."""
    return _thread_href(base_url, ref, campaign)


def journey_map(state, ref="", signals=None):
    """Per-card fractional progress. Each card has an ordered sub-step list;
    fill = done/total; status = done(>=1.0) / next(first<1.0) / available.
    href = the first undone step's destination (smart for Scan). Pure."""
    gates = set((state or {}).get("unlocked_gates") or ())
    out = []
    next_assigned = False
    for card in JOURNEY_STEPS:
        steps_out = []
        done_count = 0
        first_undone_href = None
        # A step may declare `defer_while: <signal>` -- "not due yet". A deferred
        # step leaves the card entirely (not merely shown-and-undone), because an
        # undone step keeps fill below 1.0, which keeps the card off "done" and
        # can hand it the "your next step" tag for something the client should not
        # be doing yet.
        card_steps = [st for st in card["steps"]
                      if not (st.get("defer_while")
                              and bool((signals or {}).get(st["defer_while"])))]
        for step in card_steps:
            done = _step_done(step, gates, signals)
            if done:
                done_count += 1
            elif first_undone_href is None:
                if card["key"] == "scan" and step["key"] == "voice_scan":
                    first_undone_href = _scan_first_href(signals, ref)
                else:
                    first_undone_href = _thread_href(step["href"], ref, f"begin-journey-{card['key']}")
            steps_out.append({"key": step["key"], "label": step["label"], "done": done})
        total = len(card_steps)
        fill = round(done_count / total, 3) if total else 0.0
        if fill >= 1.0:
            status = "done"
        elif not next_assigned:
            status = "next"; next_assigned = True
        else:
            status = "available"
        if first_undone_href is None:  # all steps done -> link to the card's entry dest
            if card["key"] == "scan":
                first_undone_href = _scan_first_href(signals, ref)
            else:
                first_undone_href = _thread_href((card_steps or card["steps"])[0]["href"], ref, f"begin-journey-{card['key']}")
        out.append({"key": card["key"], "label": card["label"], "paren": card["paren"],
                    "href": first_undone_href, "status": status, "fill": fill, "steps": steps_out})
    return out


# ---------------------------------------------------------------------------
# Explore page — non-linear table of contents (served at /begin/explore)
# ---------------------------------------------------------------------------

# Explore-only entries that are intentionally NOT in CARD_CATALOG. CARD_CATALOG
# drives Slice-3 contextual surfacing; keeping these out of it lets the Explore
# directory list them without altering surfacing behavior. Both are internal.
_EXPLORE_EXTRA = {
    "tone": {
        "title": "5-Element Tone Analyzer",
        "sub": "Hear which of the five elements your voice is calling for",
        "base_url": "/begin/tone", "internal": True},
    "practitioner_apply": {
        "title": "Work With Us",
        "sub": "For practitioners: bring Dr. Glen's formulations and methods into your practice",
        "base_url": "/practitioner", "internal": True},
}

# Ordered Explore layout. Each item is either a CARD_CATALOG key, or an
# _EXPLORE_EXTRA key prefixed with "x:". Sections render top-to-bottom.
_EXPLORE_LAYOUT = [
    {"title": "Start Here",
     "blurb": "Three quick ways to learn what your body is asking for.",
     "items": ["quiz", "e4l_scan", "intake"]},
    {"title": "Listen Deeper",
     "blurb": "Your voice carries the signal.",
     "items": ["voice_distinctions", "x:tone"]},
    {"title": "Match & Remedies",
     "blurb": "Find what fits, then explore the formulations.",
     "items": ["remedy_match", "product"]},
    {"title": "Learn to Heal",
     "blurb": "The Accelerated Self Healing™ approach, step by step.",
     "items": ["ash_course"]},
    {"title": "Go Deeper",
     "blurb": "Choose how far you want to take this.",
     "items": ["ash_masterclass"]},
    {"title": "Share & Lift Others",
     "blurb": "Pass your healing forward.",
     "items": ["pay_forward"]},
    {"title": "Find a Practitioner",
     "blurb": "Connect with someone near you.",
     "items": ["practitioner"]},
    {"title": "For Practitioners",
     "blurb": "A different door, for the clinicians among us.",
     "items": ["x:practitioner_apply"], "audience": "practitioner"},
]


def partner_links(trusted_links):
    """Return the external partner/affiliate links for the funnel's 'Recommended
    Tools & Partners' section, sourced from trusted-links.json.

    Only entries flagged `"affiliate": true` are returned (Blushield, Glen's
    Amazon Associates picks); unflagged internal links (E4L, etc.) are excluded
    so they stay name-resolve / auto-open only. `trusted_links` is the parsed
    trusted-links.json dict ({"links": {...}}), injected by the caller so this
    module stays free of app.py / filesystem coupling.

    Each item: {name, url, note, amazon} where `amazon` is True for amzn.to /
    amazon.* links (drives the Amazon Associates disclosure). Order follows the
    JSON insertion order."""
    out = []
    for name, val in (trusted_links.get("links", {}) or {}).items():
        if not isinstance(val, dict) or not val.get("affiliate"):
            continue
        url = val.get("url", "")
        if not url:
            continue
        amazon = "amzn.to" in url or "amazon." in url
        out.append({"name": name, "url": url,
                    "note": val.get("note", ""), "amazon": amazon})
    return out


def partner_page_cards(trusted_links):
    """Build the render payload for the dedicated /begin/tools partner page:
        {cards: [{title, sub, href, external}], disclosure}
    Cards come from partner_links() (all external, open in a new tab). The
    Amazon Associates disclosure is included when any card is an Amazon link."""
    partners = partner_links(trusted_links)
    cards = [{"title": p["name"], "sub": p["note"],
              "href": p["url"], "external": True} for p in partners]
    disclosure = ("As an Amazon Associate, Healing Oasis earns from "
                  "qualifying purchases.") if any(p["amazon"] for p in partners) else ""
    return {"cards": cards, "disclosure": disclosure}


def explore_sections(ref="", trusted_links=None):
    """Build the ordered, ref-threaded section list for the /begin/explore page.

    Renders from CARD_CATALOG (so it stays in sync with the funnel as rooms are
    added) plus the explore-only extras in _EXPLORE_EXTRA. Returns a list of:
        {title, blurb, audience, cards: [{title, sub, href, external}]}
    `external` is True for off-site links (drives target=_blank on the page).
    External hrefs carry the same utm threading as card_href; internal hrefs
    stay bare. All new copy here is em-dash-free (Glen's standing rule).

    Two affiliate-funnel integrations weave into the existing layout (no new
    top-level sections):
      - the affiliate-program door ("Become an Affiliate", -> /affiliate,
        ref-threaded) is appended to the "Share & Lift Others" section, right
        after the pay-it-forward card it belongs with;
      - a single "Recommended Tools & Partners" card (-> /begin/tools, the
        dedicated partner page) is appended to the "Match & Remedies" section
        when `trusted_links` carries at least one partner link."""
    sections = []
    for sec in _EXPLORE_LAYOUT:
        cards = []
        for item in sec["items"]:
            if item.startswith("x:"):
                c = _EXPLORE_EXTRA[item[2:]]
                href = c["base_url"]          # extras are always internal
                external = not c["internal"]
            else:
                c = CARD_CATALOG[item]
                href = card_href(item, ref)
                external = not c["internal"]
            cards.append({"title": c["title"], "sub": c["sub"],
                          "href": href, "external": external})
        sections.append({"title": sec["title"], "blurb": sec["blurb"],
                         "audience": sec.get("audience", "patient"),
                         "cards": cards})

    by_title = {s["title"]: s for s in sections}

    # Affiliate-program door — lives with "Share & Lift Others", after the
    # pay-it-forward card. Ref-threaded so a landing attribution carries through.
    aff_href = "/affiliate"
    if ref:
        aff_href += "?ref=" + urllib.parse.quote(ref)
    share_sec = by_title.get("Share & Lift Others")
    if share_sec is not None:
        share_sec["cards"].append({
            "title": "Become an Affiliate",
            "sub": "Share your link and earn. Points and credit accrue toward your own access as others start their journey through you.",
            "href": aff_href, "external": False})

    # Single card into "Match & Remedies" pointing at the dedicated partner page
    # (/begin/tools). The cookie-borne ref carries attribution; href stays bare.
    if trusted_links and partner_links(trusted_links):
        match_sec = by_title.get("Match & Remedies")
        if match_sec is not None:
            match_sec["cards"].append({
                "title": "Recommended Tools & Partners",
                "sub": "Devices and tools Dr. Glen recommends alongside your remedies.",
                "href": "/begin/tools", "external": False})

    return sections


# ---------------------------------------------------------------------------
# Slice 3 Task 2 — surface()
# ---------------------------------------------------------------------------

_REMEDY_MATCH_CUES = ["remedy for", "what helps", "support for", "what should i take",
                      "what should i use", "help with my"]


def _outcome_cues():
    """The seed chip labels, lowercased, as match cues.

    Derived from SEED_OUTCOME_CHIPS rather than written out, so the outcomes we
    OFFER are by construction the outcomes we RECOGNISE. Before this, all five
    chips were dead ends: a client tapped "Deeper sleep", the label was submitted
    as their message, it matched no card, and the same five chips came back. The
    safety net looped. Adding a chip now wires it up automatically."""
    return [c.strip().lower() for c in SEED_OUTCOME_CHIPS if c.strip()]
_GENERIC_PRODUCT_CUES = ["products", "supplements", "what do you sell",
                         "what do you have", "browse", "store", "shop"]
_VOICE_KEYWORDS = ["voice", "frequency", "evox", "toning", "vibration",
                   "5-element", "5 element", "scan"]
_LEARN_KEYWORDS = ["learn", "understand", "course", "how do i", "study", "diy", "myself"]
_SHARE_KEYWORDS = ["share", "refer", "affiliate", "help others", "testimonial"]
# Seed list — substring match; deliberately minimal, refined from data over time.
_PRACTITIONER_KEYWORDS = ["practitioner", "dentist", "doctor", "chiropractor",
                          "find someone", "near me", "local practitioner",
                          "local doctor", "not happy with", "second opinion",
                          "my doctor", "unhappy", "frustrated with my"]
_DEFAULT_TRIO = ["quiz", "e4l_scan", "intake"]


def _match_card_keys(state, query_texts):
    """Return an ordered, deduped list of matched card keys with NO fallback.
    Extracts the signal-matching logic shared by surface() and surface_for_chat()."""
    state = state or {}
    text = " ".join(query_texts or []).lower()
    aw = state.get("awareness_stage", "unknown")
    rung = state.get("current_rung", "arrival")
    gates = set(state.get("unlocked_gates") or [])
    keys = []
    def add(k):
        if k not in keys:
            keys.append(k)
    if any(k in text for k in _PRACTITIONER_KEYWORDS):
        add("practitioner")
    remedy_intent = (any(c in text for c in _REMEDY_MATCH_CUES)
                     or any(o in text for o in _outcome_cues()))
    specific_product = (any(k in text for k in _PRODUCT_KEYWORDS) or remedy_intent)
    if remedy_intent:
        add("remedy_match")   # Socratic matcher → /begin/match (before generic browse)
    if specific_product:
        add("product")
    generic_product = (not specific_product
                       and any(c in text for c in _GENERIC_PRODUCT_CUES))
    if generic_product:
        add("product")
    if any(k in text for k in _VOICE_KEYWORDS):
        add("voice_distinctions")
    if any(k in text for k in _LEARN_KEYWORDS):
        add("ash_course")
    if any(k in text for k in _SHARE_KEYWORDS):
        add("pay_forward")
    if (AWARENESS_RANK.get(aw, 0) >= AWARENESS_RANK["most"]
            or RUNG_INDEX.get(rung, 0) >= RUNG_INDEX["assess"]
            or len(gates) >= 5):
        add("ash_masterclass")
    return keys


def _pad_to(keys, cap):
    """Top a matched key list up to `cap` from the default trio, preserving match
    order and skipping anything already present.

    Only ever called with a NON-empty match set. `surface()` used to fall back to
    the trio only when nothing matched, so a single match rendered a single card:
    across 675 simulated states, 44% showed one card and 228 of those showed a paid
    or ladder door alone -- under a header that says "Choose the doorway that meets
    you where you are". The most engaged non-buyer in the funnel, typing "hello
    there", was offered nothing but the $300-$50,000 ladder.

    A no-signal state keeps its own deliberate fallback and never reaches here."""
    out = list(keys)
    for k in _DEFAULT_TRIO:
        if len(out) >= cap:
            break
        if k not in out:
            out.append(k)
    return out[:cap]


def surface(state, query_texts, ref=""):
    """Return an ordered, deduped, capped-at-3 list of card dicts for the visitor's
    signals. Falls back to the default trio when no contextual signal fires, and
    tops a shorter match up to three so the rail always offers a free way in."""
    keys = _match_card_keys(state, query_texts)
    if not keys:
        keys = list(_DEFAULT_TRIO)
    else:
        keys = _pad_to(keys, 3)
    return [_card(k, ref) for k in keys[:3]]


def surface_with_founding(state, query_texts, ref="", founding_open=False):
    """surface() plus the founding-offer card prepended when a launch is open.
    Deduped and capped at 3. When founding_open is False this equals surface()."""
    cards = surface(state, query_texts, ref)
    if not founding_open:
        return cards
    cards = [c for c in cards if c["key"] != "founding_offer"]
    return ([_card("founding_offer", ref)] + cards)[:3]


def surface_for_chat(state, query_texts, ref=""):
    """Return an ordered, deduped, capped-at-2 list of card dicts for chat context.

    A no-signal turn keeps its single gentle quiz card -- padding there would only
    make the conversation pushier. A MATCHED single card is topped up, so a lone
    ladder door never stands alone here either."""
    keys = _match_card_keys(state, query_texts)
    if not keys:
        keys = ["quiz"]
    else:
        keys = _pad_to(keys, 2)
    return [_card(k, ref) for k in keys[:2]]


# ---------------------------------------------------------------------------
# Piece 4 -- per-tier ascension catalog (paid tiers 3-8, slug-keyed)
# ---------------------------------------------------------------------------
TIER_CATALOG = {
    # Rung 3, added 2026-08-23. The ladder ran Free -> Free -> $300 -> $3,600 while
    # a monthly membership ($99 then, $100 now) and the formulation line existed and were
    # invisible here: a client who had just bought a $70 formulation was shown a
    # $300 consultation as their next step. This is also the ladder's FIRST
    # self-serve rung -- every other tier says "Book your consultation", so someone
    # ready to spend money had to schedule a call before they could.
    "membership": {"slug": "membership", "n": 3,
        "title": "Healing Oasis Membership",
        "price": "$100/month", "value": "cancel anytime",
        "included": "Member pricing on every formulation, your own client portal, "
                    "and the guidance to use them well.",
        "cta_label": "Start your membership",
        "cta_href": "/membership"},
    "biofield-analysis": {"slug": "biofield-analysis", "n": 4,
        "title": "Causal Biofield Analysis + Program Design + Consultation",
        # `was` is the struck comparison price, added 2026-09-12 on Glen's pick.
        # It is deliberately NOT the `value` field: every other rung uses that for
        # a descriptor ("cancel anytime", "6 months", "1 week") and striking those
        # through would be nonsense. `price_sub` is the line beneath the price.
        "price": "$300", "was": "$1,000", "value": "",
        "price_sub": "$200 for paid members \u00b7 includes your first month",
        "included": "Your ASH Causal Biofield Analysis, a Functional Formulations™ program designed for you, and a consultation.",
        "cta_label": "Book your consultation"},
    "certification": {"slug": "certification", "n": 5,
        "title": "ASH Certification Training", "price": "~$3,600", "value": "",
        "included": "Train in the Accelerated Self Healing™™ method.",
        "cta_label": "Book your consultation"},
    "one-to-one": {"slug": "one-to-one", "n": 6,
        "title": "ASH 1:1 Live Support + Certification", "price": "~$8,500", "value": "6 months",
        "included": "Six months of live one-to-one support alongside your certification.",
        "cta_label": "Book your consultation"},
    "healing-oasis-tools": {"slug": "healing-oasis-tools", "n": 7,
        "title": "Healing Oasis Tools Installation + Training + Certification",
        "price": "~$14,000", "value": "",
        "included": "Your own Healing Oasis tools installed, full tools training, and ASH certification.",
        "cta_label": "Book your consultation"},
    "hawaii-immersion": {"slug": "hawaii-immersion", "n": 8,
        "title": "Hawaii Island Technology Detox at The Shire", "price": "~$25,000", "value": "1 week",
        "included": "A one-week immersion on Hawaiʻi Island: Healing Oasis package, training, and ASH certification.",
        "cta_label": "Book your consultation"},
    "consultant-package": {"slug": "consultant-package", "n": 9,
        "title": "Complete Consultant Package", "price": "~$50,000", "value": "",
        "included": "Everything, including the software, to run your own Accelerated Self Healing™ practice.",
        "cta_label": "Book your consultation"},
}


def tier_for(slug):
    return TIER_CATALOG.get(slug)


# Goal -> ordered high-ticket track (slugs into TIER_CATALOG). The recommended
# rung is the lowest one the member has not reached; default to the entry rung.
ASCEND_TRACKS = {
    "heal":  ["biofield-analysis"],
    "learn": ["certification", "one-to-one"],
    "build": ["one-to-one", "healing-oasis-tools", "hawaii-immersion", "consultant-package"],
}


def recommend_ascend(goal, reached=()):
    """Recommended TIER_CATALOG slug for a goal + the set of rungs already reached.
    Pure and total: the first rung in the goal's track not in `reached`; if all are
    reached, the track's top rung; an unknown/missing goal falls back to the heal
    track (entry rung biofield-analysis)."""
    track = ASCEND_TRACKS.get((goal or "").strip().lower()) or ASCEND_TRACKS["heal"]
    reached = set(reached or ())
    for slug in track:
        if slug not in reached:
            return slug
    return track[-1]


# ---------------------------------------------------------------------------
# Piece 4b -- the focused page body for each rung, added 2026-09-12.
#
# The per-rung pages already existed at /begin/ascend/<slug> but rendered only
# the catalog row: a title, a price and one sentence, about 600 characters. Glen
# asked for each item to have a real page so links can point straight at it.
#
# Copy adapted from the tier video scripts in the vault at
# "marketing/04 Copy/funnel-videos/". Those are spoken scripts and carry outcome
# claims about other people's conditions; this is written copy for a public page,
# so it keeps Dr. Glen's own documented history, which is biography, and leaves
# third-party outcome claims out. Nothing here diagnoses or promises a result.
# ---------------------------------------------------------------------------
TIER_PAGES = {
    "membership": {
        "lede": 'Free membership gives you a real start: your scan, one remedy revealed, the education library and your journey map. This is the moment you decide you are doing this properly and you want the whole picture, with a guide in the room.',
        "steps": [
            ('Your full Remedy Match report', 'Your Bioenergetic Wellness Scan read through Dr. Glen\u2019s clinical knowledge base, mapping your stress-pattern layers, the remedies matched to them, and how they change over time. This is the automated report, not a consultation.'),
            ('Ingredient and remedy research', 'The research summary, the traditional use, the related forms, and how each one connects to your formulations. Conviction is what makes anyone consistent.'),
            ('Live weekly group coaching', 'Every Wednesday at 3:00 PM Hawaii time, with Dr. Glen. You are not guessing alone, which is the difference between starting and sustaining.'),
            ('Member pricing, and $200 on a Causal Biofield Analysis', 'Member pricing on every formulation, and the personal analysis at $200 instead of $300.'),
            ('Your personal health dashboard', 'Your context, your path and Dr. Glen\u2019s replies, held in one place between sessions.'),
        ],
        "close": 'One hundred dollars for a month, or $1,000 for a full year, which is the best value of the three. A household plan covers everyone connected to your household, each with their own private profile. Cancel from your portal. Stripe shows the exact price and renewal terms before you pay.',
    },
    "biofield-analysis": {
        "lede": 'You have read enough to know the body has its own intelligence, and that treating a symptom often leaves the cause quietly running underneath. What you do not have yet is a clear way to hear what your body is asking for right now.',
        "steps": [
            ('The Causal Biofield Analysis', 'Dr. Glen personally reviews your patterns at a deeper causal level. This is the paid analysis with him. It is not the free ten-second Bioenergetic Wellness Scan, and it is not the automated Remedy Match report that comes with membership.'),
            ('A program designed for you', 'A Functional Formulations program built from what your own analysis showed, rather than a stack assembled for somebody else.'),
            ('A consultation with Dr. Glen', 'He walks you through what the analysis found, answers your questions, and makes sure you leave knowing what to do first.'),
        ],
        "close": 'Valued at $1,000. Three hundred if you are not yet a member, which includes your first month of individual membership, and two hundred if you already are. It is the first step where Dr. Glen looks at your own case himself, and it starts from your body\u2019s own signals rather than from general information.',
        # Glen's own words, 2026-09-12, on why the rate is where it is and why it
        # will move. Kept as a separate block so it reads as a note from him rather
        # than as part of the offer, and so it can be lifted out in one edit when
        # the platform is finished and the rate goes back.
        "note": 'A thousand dollars has been the full investment for this, and it is well below a functional medicine lab workup. You get your program started in days, not weeks. I expect it to be a thousand again. Once the new platform is finished we are scaling deliberately, so we can reach more people, and my time shifts back to educating the public while we run serial production launches of the formulations and train practitioners in the system. That is the point where the rate has to go back. For a short while, and while I am still building, we can keep the investment down.',
    },
    "certification": {
        "lede": 'If you are a practitioner, a coach or a serious student, you already know the body has innate intelligence. The question is how to read its signals well enough to help. That is what this training is built around.',
        "steps": [
            ('Acknowledge', 'Some cases need more leverage than a single body system can give. You learn a framework that holds the body, the brain and whole-system factors together.'),
            ('Assess', 'Establish real baselines and find the actual causal stresses, rather than managing symptoms as they surface.'),
            ('Activate', 'Apply the foundational protocols, and teach the people you serve to take part in their own healing.'),
            ('Accelerate', 'Targeted modules for specific challenges, so you can meet each person where they actually are.'),
            ('Adapt', 'Fold the method into the work you already do, track what happens, and build a practice on documented outcomes.')
        ],
        "close": 'Dr. Glen was told in training that he would be blind by fifty. He spent eight years finding the root cause instead. This is the method that came out of that, taught in full.',
    },
    "one-to-one": {
        "lede": 'You have tried the programs and followed the protocols, and the deepest layer still feels untouched. This is six months of working with Dr. Glen directly, not through a portal of recorded modules.',
        "steps": [
            ('You work together, live', 'Six months of one to one sessions. Each one reads what your terrain is doing now, and adjusts from there.'),
            ('Your sequence, not a template', 'No two people arrive at the same next step. The path reveals itself as you walk it, and your plan moves with you.'),
            ('Certification included', 'You leave with the professional training as well as the personal experience, so you can carry the method to your own clients.')
        ],
        "close": 'Book a consultation first. It is a conversation about where you are, not a pitch, and the two of you decide together whether this is your next step.',
    },
    "healing-oasis-tools": {
        "lede": 'The body heals faster when its environment gives it the right resources, material and energetic. Botanicals and nutrition are half of it. The other half is having the tools on hand.',
        "steps": [
            ('The tools, installed', 'Healing water, selected frequencies of light, and other supportive waveforms, set up to work together rather than as separate gadgets.'),
            ('Full training on them', 'You learn what each one is for, when to reach for it, and how they combine.'),
            ('Certification alongside', 'The Accelerated Self Healing method itself, so the tools sit inside a framework rather than standing alone.')
        ],
        "close": "This is for a practitioner building a premium practice, or someone building a dedicated space at home. Dr. Glen's work on the body's energy field was cited by James Oschman in Energy Medicine: The Scientific Basis.",
    },
    "hawaii-immersion": {
        "lede": "One week on Hawai'i Island, where the trade winds come through the rainforest and the air is about as clean as it gets. Phones off. For the first time in a long time, your nervous system remembers what quiet feels like.",
        "steps": [
            ('A real technology detox', 'Electromagnetic noise, artificial urgency and digital overstimulation removed, deliberately, for a week. Not a weekend that does not quite stick.'),
            ('The Healing Oasis package', 'The tools, in the environment they were designed for.'),
            ('Training and certification', 'The method taught on site, while your body has the conditions to use it.')
        ],
        "close": 'Most of us have spent years adding more. More testing, more information, more treatments. A body held in chronic stress is not waiting for more input. This is where Dr. Glen went to restore his own health after he was disabled.',
    },
    "consultant-package": {
        "lede": 'The bottleneck for most practitioners is not knowledge or commitment. It is the absence of a complete system that handles every layer of the work, so the practice gets assembled from a tool here and a methodology there.',
        "steps": [
            ('The full methodology', 'Accelerated Self Healing, taught and installed, not handed over as a course.'),
            ('The clinical tools and the analysis technology', 'Biofield Analysis and the Healing Oasis tools, in place and working.'),
            ('Functional Formulations', 'The formulation line your clients will actually take.'),
            ('Certification for you and your team', 'So the method is carried by the practice, not by one person.'),
            ('The software', 'The system that runs it, installed into your business.')
        ],
        "close": 'Conventional training maps how lost health sorts into diagnostic categories. What it leaves out is one coherent picture connecting the terrain, the biofield, the epigenetic layer and how a given person actually responds. That is what this is built to deliver.',
    },
}
