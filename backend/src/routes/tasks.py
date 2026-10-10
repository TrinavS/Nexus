from flask import Blueprint, abort, request

from ..db import get_db
from ..timefmt import clock_seconds, day_label

tasks_bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")

_SELECT = "SELECT t.*, a.name AS agent FROM tasks t JOIN agents a ON a.id = t.agent_id"


def serialize_task(r):
    return {
        "id": r["id"],
        "name": r["name"],
        "agent": r["agent"],
        "by": r["created_by"],
        "status": r["status"],
        "started": day_label(r["started_at"]),
        "updated": day_label(r["updated_at"]),
    }


@tasks_bp.get("/")
def list_tasks():
    sql, args = _SELECT + " WHERE 1=1", []
    if status := request.args.get("status"):
        sql += " AND t.status = ?"
        args.append(status)
    if q := request.args.get("q", "").strip():
        sql += " AND (t.name LIKE ? OR a.name LIKE ? OR t.created_by LIKE ?)"
        args += [f"%{q}%"] * 3
    sql += " ORDER BY t.started_at DESC"
    if limit := request.args.get("limit", type=int):
        sql += " LIMIT ?"
        args.append(limit)
    rows = get_db().execute(sql, args).fetchall()
    return {"tasks": [serialize_task(r) for r in rows]}


@tasks_bp.get("/<task_id>")
def get_task(task_id):
    db = get_db()
    row = db.execute(_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
    if row is None:
        abort(404, "Task not found")
    steps = db.execute("SELECT * FROM task_steps WHERE task_id = ? ORDER BY position", (task_id,)).fetchall()
    return {
        **serialize_task(row),
        "steps": [
            {
                "state": s["state"],
                "name": s["name"],
                "detail": s["detail"],
                "time": clock_seconds(s["at"]) if s["at"] else ("Waiting" if s["state"] == "live" else "Pending"),
            }
            for s in steps
        ],
    }
