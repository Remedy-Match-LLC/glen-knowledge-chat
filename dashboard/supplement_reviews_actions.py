"""Console actions for the free product review feature: confirm / reject a draft.
Confirm promotes ai_draft -> confirmed (the review becomes visible on the client's
portal); reject moves it to the rejected side-state. Mirrors reviews_actions.py."""
from dashboard.actions import register_action, Action, LOW_WRITE, get_action
from dashboard.rbac import OWNER, OPS
from dashboard import supplement_reviews as _sr


def _name(actor):
    a = actor or {}
    return a.get("name") or a.get("email") or "console"


def _exec_confirm(params, ctx):
    rid = int(params.get("id") or 0)
    if not rid:
        raise ValueError("id required")
    cx = ctx["cx"]
    _sr.init_table(cx)
    before = (_sr.get(cx, rid) or {}).get("status")
    res = _sr.set_status(cx, rid, "confirmed", by=_name(ctx.get("actor")))
    # Glen, 2026-09-09: confirming should email the client. Only on the actual
    # transition, so pressing Confirm twice does not mail the same person twice.
    # notify_confirmed never raises, so a mail problem cannot undo the confirm.
    notified = {"sent": False, "reason": "no-transition"}
    if res["status"] == "confirmed" and before != "confirmed":
        from dashboard import supplement_review_notify as _srn
        notified = _srn.notify_confirmed(cx, rid)
    elif res["status"] == "confirmed":
        # A notice skipped under GHL_OFF stays owed: pressing Confirm again sends it
        # once a path is open. Only those skips; any other repeat press sends nothing.
        from dashboard import supplement_review_notify as _srn
        if _srn.resend_pending(cx, rid):
            notified = _srn.notify_confirmed(cx, rid)
    return {"id": rid, "status": res["status"], "notified": notified}


def _exec_reject(params, ctx):
    rid = int(params.get("id") or 0)
    if not rid:
        raise ValueError("id required")
    cx = ctx["cx"]
    _sr.init_table(cx)
    res = _sr.set_status(cx, rid, "rejected", by=_name(ctx.get("actor")))
    return {"id": rid, "status": res["status"]}


def register():
    if get_action("product_review.confirm"):
        return
    register_action(Action(key="product_review.confirm", module="product_review",
        title="Confirm product review",
        description="Publish a free product review to the client's portal.",
        risk_tier=LOW_WRITE, permission=(OWNER, OPS), executor=_exec_confirm))
    register_action(Action(key="product_review.reject", module="product_review",
        title="Reject product review",
        description="Reject a submitted product review so it never shows on the portal.",
        risk_tier=LOW_WRITE, permission=(OWNER, OPS), executor=_exec_reject))
