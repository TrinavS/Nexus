from flask import Blueprint, request

from ..db import get_db
from ..timefmt import clock_seconds, log_stamp

audit_bp = Blueprint("audit", __name__, url_prefix="/api/audit")


@audit_bp.get("/")
def list_audit():
    sql, args = "SELECT * FROM audit_log WHERE 1=1", []
    if result := request.args.get("result"):
        sql += " AND result = ?"
        args.append(result)
    if q := request.args.get("q", "").strip():
        sql += " AND (actor LIKE ? OR agent LIKE ? OR action LIKE ? OR target LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY ts DESC"
    if limit := request.args.get("limit", type=int):
        sql += " LIMIT ?"
        args.append(limit)
    rows = get_db().execute(sql, args).fetchall()
    return {
        "events": [
            {
                "id": r["id"],
                "ts": r["ts"],
                "time": clock_seconds(r["ts"]),
                "stamp": log_stamp(r["ts"]),
                "actor": r["actor"],
                "agent": r["agent"],
                "action": r["action"],
                "target": r["target"],
                "result": r["result"],
                "detail": r["detail"],
                "icon": r["icon"],
            }
            for r in rows
        ]
    }
