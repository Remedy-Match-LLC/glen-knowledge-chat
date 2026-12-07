"""Box numbers on invoice lines (Glen, 2026-12-06).

"When there's more than one box in the shipment, we can track the box number for
each item." A line may carry `box`, a whole number from 1 to 99. It rides inside
items_json like `note`, so there is no schema change.

The invoice shows a Box column only when its lines name two or more different boxes.
A single-box invoice looks exactly as before.
"""

BOX_MAX = 99


def clean_box(value):
    """A box number from 1 to BOX_MAX, or None. Anything else is dropped, never guessed."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not value.is_integer():
            return None
        value = int(value)
    if isinstance(value, str):
        value = value.strip()
        if not value.isdigit():
            return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 1 <= n <= BOX_MAX else None


def boxes_shown(lines):
    """True when the lines name two or more different boxes."""
    seen = {clean_box((l or {}).get("box")) for l in (lines or []) if isinstance(l, dict)}
    seen.discard(None)
    return len(seen) >= 2
