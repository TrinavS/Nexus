from flask import Blueprint, abort

from ..db import get_db
from ..timefmt import ago

agents_bp = Blueprint("agents", __name__, url_prefix="/api/agents")


def serialize_agent(r):
    return {
        "id": r["id"],
        "name": r["name"],
        "type": r["type"],
        "status": r["status"],
        "icon": r["icon"],
        "color": r["color"],
        "last": ago(r["last_active"]),
        "tasks": r["tasks_count"],
    }


@agents_bp.get("/")
def list_agents():
    rows = get_db().execute("SELECT * FROM agents ORDER BY id").fetchall()
    return {"agents": [serialize_agent(r) for r in rows]}


@agents_bp.get("/<int:agent_id>")
def get_agent(agent_id):
    row = get_db().execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
    if row is None:
        abort(404, "Agent not found")
    return serialize_agent(row)
