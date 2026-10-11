from flask import Blueprint, abort, current_app, request
from ..auth import role_key, user_name

from ..db import get_db
from ..timefmt import day_label
from ..workflows.approvals import ApprovalError, decide

approvals_bp = Blueprint("approvals", __name__, url_prefix="/api/approvals")


def serialize_approval(r):
    return {
        "id": r["id"],
        "taskId": r["task_id"],
        "campaignId": r["campaign_id"],
        "person": r["person"],
        "initials": r["initials"],
        "agent": r["agent"],
        "desc": r["description"],
        "amount": r["amount"],
        "requested": day_label(r["requested_at"]),
        "risk": r["risk"],
        "context": r["context"],
        "status": r["status"],
        "decidedAt": day_label(r["decided_at"]) if r["decided_at"] else None,
        "decidedBy": r["decided_by"],
        "note": r["decision_note"],
        "planVersion": r["plan_version"],
        "planHash": r["plan_hash"],
        "stepIndex": r["step_index"],
        # false when the plan was changed after this was requested: it can't be approved any more
        "planCurrent": (r["current_hash"] == r["plan_hash"]) if "current_hash" in r.keys() and r["plan_hash"] else True,
    }


@approvals_bp.get("/")
def list_approvals():
    db = get_db()
    status = request.args.get("status")
    if status and status not in ("pending", "approved", "rejected"):
        abort(400, "status must be pending, approved or rejected")
    sql, args = "SELECT a.*, t.plan_hash AS current_hash FROM approvals a LEFT JOIN tasks t ON t.id = a.task_id", []
    if status:
        sql += " WHERE a.status = ?"
        args.append(status)
    order = "decided_at" if status in ("approved", "rejected") else "requested_at"
    rows = db.execute(f"{sql} ORDER BY {order} DESC", args).fetchall()
    counts = {"pending": 0, "approved": 0, "rejected": 0}
    counts.update({r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM approvals GROUP BY status")})
    return {"approvals": [serialize_approval(r) for r in rows], "counts": counts}


def _decide(approval_id, approve):
    row = get_db().execute("SELECT person FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if row and current_app.config.get("AUTH_REQUIRED") and row["person"] == user_name() and role_key() != "owner":
        abort(403, "You can't decide your own request. Another approver has to.")      # owners may, and the audit trail flags it
    note = str((request.get_json(silent=True) or {}).get("note") or "").strip()[:300]
    try:
        row = decide(get_db(), current_app._get_current_object(), approval_id, approve, user_name(), note,
                     str((request.get_json(silent=True) or {}).get("planHash") or "") or None)
    except ApprovalError as e:
        abort(e.status, str(e))
    return serialize_approval(row)


@approvals_bp.post("/<approval_id>/approve")
def approve(approval_id):
    return _decide(approval_id, True)


@approvals_bp.post("/<approval_id>/reject")
def reject(approval_id):
    return _decide(approval_id, False)
