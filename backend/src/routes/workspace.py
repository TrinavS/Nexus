from ..db import IntegrityError
from datetime import datetime

from flask import Blueprint, abort, current_app, request
from ..auth import current as current_user, user_name
from ..dbutil import scalars

from .. import audit, settings as ws
from ..db import get_db
from .agents import RUNNING, active_agent_ids

workspace_bp = Blueprint("workspace", __name__, url_prefix="/api")



@workspace_bp.get("/me")
def me():
    """The signed-in person, their access role, and what that role allows. (With AUTH_REQUIRED off: CURRENT_USER as Owner.)"""
    u = current_user()
    name = u["name"]
    return {"name": name, "initials": "".join(w[0] for w in name.split()[:2]).upper(), "email": u["email"],
            "role": u["role"], "roleKey": u["roleKey"], "permissions": sorted(u["permissions"]),
            "pending": u["roleKey"] == "pending", "demo": bool(u.get("demo")), "authRequired": bool(current_app.config.get("AUTH_REQUIRED"))}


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
                "status": r["status"] if r["connected"] or not r["used_by"] else "Switched off",
                "connected": bool(r["connected"]),
                "available": bool(r["used_by"]),     # a connector nothing uses yet (Slack) can't be switched on
                "usedBy": r["used_by"],
            }
            for r in rows
        ]
    }


@workspace_bp.put("/integrations/<int:integration_id>")
def switch_integration(integration_id):
    """Turn a connector on or off. While it is off, the agent tools that rely on it refuse to run."""
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("connected"), bool):
        abort(400, "Say whether it should be connected (true or false).")
    db = get_db()
    row = db.execute("SELECT * FROM integrations WHERE id = ?", (integration_id,)).fetchone()
    if row is None:
        abort(404, "Integration not found")
    if not row["used_by"]:
        abort(409, f"{row['name']} isn't available yet.")
    if bool(row["connected"]) != body["connected"]:
        db.execute("UPDATE integrations SET connected = ? WHERE id = ?", (int(body["connected"]), integration_id))
        db.commit()
        audit.log(db, user_name(), "Integrations", "Integration switched " + ("on" if body["connected"] else "off"), row["name"], "Success",
                  f"Used by: {row['used_by']}", "plug", None, "system")
    return next(i for i in list_integrations()["integrations"] if i["id"] == integration_id)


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
    except IntegrityError:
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
    month_start = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="seconds")
    completed, total_agents, total_tasks, open_tasks, pending, team_pending, unread = scalars(db, [   # one round trip, not seven
        ("SELECT COUNT(*) FROM tasks WHERE status = 'Completed' AND started_at >= ?", (month_start,)),
        ("SELECT COUNT(*) FROM agents", ()),
        ("SELECT COUNT(*) FROM tasks", ()),
        (f"SELECT COUNT(*) FROM tasks WHERE status IN {RUNNING}", ()),
        ("SELECT COUNT(*) FROM approvals WHERE status = 'pending'", ()),
        ("SELECT COUNT(*) FROM team_task_approvals WHERE status = 'pending'", ()),
        ("SELECT COUNT(*) FROM conversations WHERE unread > 0 AND status != 'resolved'", ()),
    ])
    minutes = ws.get_all(db)["minutes_saved_per_task"]
    return {
        "activeAgents": len(active_agent_ids(db)),
        "totalAgents": total_agents,
        "tasksCompleted": completed,
        "totalTasks": total_tasks,
        "openTasks": open_tasks,
        "pendingApprovals": pending,
        "pendingTeamApprovals": team_pending,
        "unreadConversations": unread,
        "timeSavedMinutes": completed * minutes,
        "minutesPerTask": minutes,
    }
