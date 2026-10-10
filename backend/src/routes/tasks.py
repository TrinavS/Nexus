import csv
import io

from flask import Blueprint, Response, abort, current_app, request

from .. import audit, billing
from ..ai.agent import start_task
from ..db import get_db
from ..ids import next_task_id
from ..timefmt import clock_label, clock_seconds, day_label, now_iso

tasks_bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")

_SELECT = "SELECT t.*, COALESCE(a.name, 'Nexus Agent') AS agent FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id"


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
    return {"tasks": [serialize_task(r) for r in _filtered()]}


def _filtered():
    """Tasks matching the query string (shared by the list and the CSV export)."""
    sql, args = _SELECT + " WHERE 1=1", []
    if status := request.args.get("status"):
        sql += " AND t.status = ?"
        args.append(status)
    if agent := request.args.get("agent"):
        sql += " AND COALESCE(a.name, 'Nexus Agent') = ?"
        args.append(agent)
    if q := request.args.get("q", "").strip():
        sql += " AND (t.name LIKE ? OR a.name LIKE ? OR t.created_by LIKE ? OR t.id LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY t.started_at DESC"
    if limit := request.args.get("limit", type=int):
        sql += " LIMIT ?"
        args.append(limit)
    return get_db().execute(sql, args).fetchall()


@tasks_bp.get("/export")
def export_tasks():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["task_id", "name", "agent", "created_by", "status", "started"])
    for r in _filtered():
        t = serialize_task(r)
        # Prefix cells a spreadsheet would treat as formulas (CSV injection).
        w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" else c for c in (t["id"], t["name"], t["agent"], t["by"], t["status"], t["started"])])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": 'attachment; filename="nexus-tasks.csv"'})


@tasks_bp.get("/<task_id>")
def get_task(task_id):
    db = get_db()
    row = db.execute(_SELECT + " WHERE t.id = ?", (task_id,)).fetchone()
    if row is None:
        abort(404, "Task not found")
    steps = db.execute("SELECT * FROM task_steps WHERE task_id = ? ORDER BY position", (task_id,)).fetchall()
    messages = db.execute("SELECT * FROM task_messages WHERE task_id = ? ORDER BY id", (task_id,)).fetchall()
    return {
        **serialize_task(row),
        "request": row["request"],
        "workflowId": row["workflow_id"],
        "output": row["output"],
        "messages": [{"role": m["role"], "content": m["content"], "time": clock_label(m["created_at"])} for m in messages],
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


@tasks_bp.post("/")
def create_task():
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()
    if not text:
        abort(400, "Describe the task to get started.")
    if len(text) > 1000:
        abort(400, "Keep the task under 1,000 characters.")

    db = get_db()
    billing.enforce(db, "tasks")
    task_id, now = next_task_id(db), now_iso()
    db.execute(
        "INSERT INTO tasks (id, name, agent_id, created_by, status, started_at, updated_at, request) VALUES (?,?,?,?,?,?,?,?)",
        (task_id, text if len(text) <= 80 else text[:77] + "…", None, current_app.config["CURRENT_USER"], "In Progress", now, now, text),
    )
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)", (task_id, "user", text, now))
    db.commit()
    audit.log(db, current_app.config["CURRENT_USER"], "Nexus", "Task created", text[:80], "Success", text[:200], "send", task_id, "system")

    start_task(current_app._get_current_object(), task_id)
    return get_task(task_id), 201
