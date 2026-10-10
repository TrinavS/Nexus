from flask import Blueprint, abort

from ..db import get_db
from ..timefmt import ago

agents_bp = Blueprint("agents", __name__, url_prefix="/api/agents")

RUNNING = "('In Progress', 'Awaiting approval', 'Awaiting review')"


def active_agent_ids(db):
    """Agents that currently have unfinished work. 'Active' is derived from tasks, never stored."""
    return {r[0] for r in db.execute(f"SELECT DISTINCT agent_id FROM tasks WHERE status IN {RUNNING} AND agent_id IS NOT NULL")}


def _success_rates(db):
    rates = {}
    for r in db.execute("SELECT agent_id, SUM(status = 'Completed') AS ok, SUM(status = 'Failed') AS bad FROM tasks "
                        "WHERE agent_id IS NOT NULL GROUP BY agent_id"):
        finished = (r["ok"] or 0) + (r["bad"] or 0)
        rates[r["agent_id"]] = round(100 * (r["ok"] or 0) / finished, 1) if finished else None
    return rates


def serialize_agent(r, active, rates):
    return {
        "id": r["id"],
        "name": r["name"],
        "type": r["type"],
        "status": "Active" if r["id"] in active else "Idle",
        "icon": r["icon"],
        "color": r["color"],
        "last": ago(r["last_active"]) if r["last_active"] else "Never",
        "tasks": r["tasks_count"],
        "successRate": rates.get(r["id"]),   # None until the agent has finished a task
    }


@agents_bp.get("/")
def list_agents():
    db = get_db()
    active, rates = active_agent_ids(db), _success_rates(db)
    return {"agents": [serialize_agent(r, active, rates) for r in db.execute("SELECT * FROM agents ORDER BY id")]}


@agents_bp.get("/<int:agent_id>")
def get_agent(agent_id):
    db = get_db()
    row = db.execute("SELECT * FROM agents WHERE id = ?", (agent_id,)).fetchone()
    if row is None:
        abort(404, "Agent not found")
    return serialize_agent(row, active_agent_ids(db), _success_rates(db))
