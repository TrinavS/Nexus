import json

from flask import Blueprint, abort, current_app, request

from ..db import get_db
from ..timefmt import day_label, now_iso
from ..workflows.engine import WorkflowError, start_run, validate_nodes
from .tasks import serialize_task

workflows_bp = Blueprint("workflows", __name__, url_prefix="/api/workflows")


def _get(workflow_id):
    row = get_db().execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
    if row is None:
        abort(404, "Workflow not found")
    return row


def _serialize(r, with_nodes=True):
    out = {
        "id": r["id"], "name": r["name"], "description": r["description"], "status": r["status"],
        "agent": r["agent"], "updatedBy": r["updated_by"], "updated": day_label(r["updated_at"]),
    }
    if with_nodes:
        out["nodes"] = json.loads(r["nodes_json"])
    return out


@workflows_bp.get("/")
def list_workflows():
    rows = get_db().execute("SELECT * FROM workflows ORDER BY id").fetchall()
    return {"workflows": [{**_serialize(r, False), "steps": len(json.loads(r["nodes_json"]))} for r in rows]}


@workflows_bp.get("/<workflow_id>")
def get_workflow(workflow_id):
    return _serialize(_get(workflow_id))


@workflows_bp.put("/<workflow_id>")
def save_workflow(workflow_id):
    row = _get(workflow_id)
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", row["name"])).strip()
    if not name or len(name) > 80:
        abort(400, "The workflow name must be 1 to 80 characters.")
    try:
        nodes = validate_nodes(body["nodes"]) if "nodes" in body else json.loads(row["nodes_json"])
    except WorkflowError as e:
        abort(400, str(e))
    db = get_db()
    db.execute("UPDATE workflows SET name = ?, nodes_json = ?, updated_by = ?, updated_at = ? WHERE id = ?",
               (name, json.dumps(nodes), current_app.config["CURRENT_USER"], now_iso(), workflow_id))
    db.commit()
    return _serialize(_get(workflow_id))


@workflows_bp.post("/<workflow_id>/runs")
def run_workflow(workflow_id):
    row = _get(workflow_id)
    body = request.get_json(silent=True) or {}
    payload = {k: str(body.get(k) or "").strip() for k in ("company", "from", "message")}
    if not payload["company"] or not payload["message"]:
        abort(400, "A company and a message are required to run the workflow.")
    if len(payload["company"]) > 80 or len(payload["from"]) > 120 or len(payload["message"]) > 1000:
        abort(400, "That input is too long.")
    task_id = start_run(get_db(), current_app._get_current_object(), row, json.loads(row["nodes_json"]), payload,
                        current_app.config["CURRENT_USER"])
    return {"taskId": task_id}, 201


@workflows_bp.get("/<workflow_id>/runs")
def list_runs(workflow_id):
    _get(workflow_id)
    rows = get_db().execute(
        "SELECT t.*, COALESCE(a.name, 'Nexus Agent') AS agent FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id "
        "WHERE t.workflow_id = ? ORDER BY t.started_at DESC LIMIT 10", (workflow_id,)).fetchall()
    return {"runs": [serialize_task(r) for r in rows]}
