from flask import Blueprint

from ..db import get_db

workspace_bp = Blueprint("workspace", __name__, url_prefix="/api")


@workspace_bp.get("/integrations")
def list_integrations():
    rows = get_db().execute("SELECT * FROM integrations ORDER BY id").fetchall()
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
            }
            for r in rows
        ]
    }


@workspace_bp.get("/knowledge")
def list_knowledge():
    rows = get_db().execute("SELECT * FROM knowledge_sources ORDER BY id").fetchall()
    return {
        "sources": [
            {"id": r["id"], "name": r["name"], "status": r["status"], "desc": r["description"], "icon": r["icon"]}
            for r in rows
        ]
    }


@workspace_bp.get("/dashboard/stats")
def dashboard_stats():
    db = get_db()
    one = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
    metrics = {r["key"]: r["value"] for r in db.execute("SELECT * FROM metrics")}
    return {
        "activeAgents": one("SELECT COUNT(*) FROM agents WHERE status = 'Active'"),
        "totalAgents": one("SELECT COUNT(*) FROM agents"),
        "tasksCompleted": int(metrics["tasks_completed_month"]) + one("SELECT COUNT(*) FROM tasks WHERE status = 'Completed'"),
        "openTasks": one("SELECT COUNT(*) FROM tasks WHERE status IN ('In Progress', 'Awaiting approval')"),
        "pendingApprovals": one("SELECT COUNT(*) FROM approvals WHERE status = 'pending'"),
        "timeSavedHours": int(metrics["time_saved_hours"]),
    }
