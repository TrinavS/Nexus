import sqlite3
from datetime import datetime

from flask import Blueprint, abort, current_app, request

from ..db import get_db
from .agents import RUNNING, active_agent_ids

workspace_bp = Blueprint("workspace", __name__, url_prefix="/api")

MINUTES_SAVED_PER_TASK = 10   # a stated estimate, shown as such in the UI


@workspace_bp.get("/me")
def me():
    """The signed-in person. Fixed until login exists (see CURRENT_USER)."""
    name = current_app.config["CURRENT_USER"]
    return {"name": name, "initials": "".join(w[0] for w in name.split()[:2]).upper(), "role": "Workspace admin"}


@workspace_bp.get("/integrations")
def list_integrations():
    rows = get_db().execute("SELECT * FROM integrations ORDER BY connected DESC, id").fetchall()
    return {
        "integrations": [
            {
                "id": r["id"],
                "name": r["name"],
                "desc": r["description"],
                "brand": r["brand"],
                "icon": r["icon"],
                "status": r["status"],
                "connected": bool(r["connected"]),
                "usedBy": r["used_by"],
            }
            for r in rows
        ]
    }


def _knowledge(r):
    return {"id": r["id"], "name": r["name"], "status": r["status"], "desc": r["description"], "icon": r["icon"],
            "content": r["content"]}


@workspace_bp.get("/knowledge")
def list_knowledge():
    rows = get_db().execute("SELECT * FROM knowledge_sources ORDER BY id").fetchall()
    return {"sources": [_knowledge(r) for r in rows]}


@workspace_bp.post("/knowledge")
def add_knowledge():
    body = request.get_json(silent=True) or {}
    name, content = str(body.get("name") or "").strip(), str(body.get("content") or "").strip()
    if not name or len(name) > 80:
        abort(400, "Give the source a name (80 characters or fewer).")
    if not content or len(content) > 4000:
        abort(400, "Add the policy or guidance text (up to 4,000 characters).")
    summary = content[:100] + ("…" if len(content) > 100 else "")
    db = get_db()
    try:
        cur = db.execute(
            "INSERT INTO knowledge_sources (name, status, description, icon, content) VALUES (?,?,?,?,?)",
            (name, f"Approved · Added {datetime.now().strftime('%b')} {datetime.now().day}", summary, "file", content),
        )
    except sqlite3.IntegrityError:
        abort(409, f"There is already a source called “{name}”.")
    db.commit()
    return _knowledge(db.execute("SELECT * FROM knowledge_sources WHERE id = ?", (cur.lastrowid,)).fetchone()), 201


@workspace_bp.delete("/knowledge/<int:source_id>")
def delete_knowledge(source_id):
    db = get_db()
    if not db.execute("DELETE FROM knowledge_sources WHERE id = ?", (source_id,)).rowcount:
        abort(404, "Source not found")
    db.commit()
    return {"deleted": source_id}


@workspace_bp.get("/dashboard/stats")
def dashboard_stats():
    """Everything here is counted from real rows; nothing is a stored or invented number."""
    db = get_db()
    one = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    month_start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    completed = one("SELECT COUNT(*) FROM tasks WHERE status = 'Completed' AND started_at >= ?", month_start)
    return {
        "activeAgents": len(active_agent_ids(db)),
        "totalAgents": one("SELECT COUNT(*) FROM agents"),
        "tasksCompleted": completed,
        "totalTasks": one("SELECT COUNT(*) FROM tasks"),
        "openTasks": one(f"SELECT COUNT(*) FROM tasks WHERE status IN {RUNNING}"),
        "pendingApprovals": one("SELECT COUNT(*) FROM approvals WHERE status = 'pending'"),
        "timeSavedMinutes": completed * MINUTES_SAVED_PER_TASK,
        "minutesPerTask": MINUTES_SAVED_PER_TASK,
    }
