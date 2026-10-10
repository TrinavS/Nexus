from flask import Blueprint, request

from ..db import get_db
from ..timefmt import day_label

approvals_bp = Blueprint("approvals", __name__, url_prefix="/api/approvals")


def serialize_approval(r):
    return {
        "id": r["id"],
        "taskId": r["task_id"],
        "person": r["person"],
        "initials": r["initials"],
        "agent": r["agent"],
        "desc": r["description"],
        "amount": r["amount"],
        "requested": day_label(r["requested_at"]),
        "risk": r["risk"],
        "context": r["context"],
        "status": r["status"],
    }


@approvals_bp.get("/")
def list_approvals():
    status = request.args.get("status")
    sql, args = "SELECT * FROM approvals", []
    if status:
        sql += " WHERE status = ?"
        args.append(status)
    rows = get_db().execute(sql + " ORDER BY requested_at DESC", args).fetchall()
    return {"approvals": [serialize_approval(r) for r in rows]}
