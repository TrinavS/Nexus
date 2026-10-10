import hmac
import json
import secrets

from flask import Blueprint, abort, current_app, request

from .. import billing
from ..db import get_db
from ..timefmt import day_label, now_iso
from ..workflows.engine import WorkflowError, start_run, validate_nodes
from ..workflows.templates import TEMPLATES, template_nodes
from .tasks import serialize_task

workflows_bp = Blueprint("workflows", __name__, url_prefix="/api/workflows")

STATUSES = ("Draft", "Active")
BUSY = "('In Progress', 'Awaiting approval')"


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
        out["webhookToken"] = r["webhook_token"]
    return out


def _name(value, default=None):
    name = str(value if value is not None else default or "").strip()
    if not name or len(name) > 80:
        abort(400, "The workflow name must be 1 to 80 characters.")
    return name


def _next_id(db):
    n = (db.execute("SELECT MAX(CAST(SUBSTR(id, 4) AS INTEGER)) FROM workflows").fetchone()[0] or 0) + 1
    return f"WF-{n}"


def _insert(db, name, description, nodes, agent="Sales Agent"):
    wid = _next_id(db)
    db.execute(
        "INSERT INTO workflows (id, name, description, status, agent, nodes_json, updated_by, updated_at, webhook_token) VALUES (?,?,?,?,?,?,?,?,?)",
        (wid, name, description, "Draft", agent, json.dumps(nodes), current_app.config["CURRENT_USER"], now_iso(), secrets.token_urlsafe(24)),
    )
    db.commit()
    return wid


def _payload(body):
    payload = {k: str(body.get(k) or "").strip() for k in ("company", "from", "message")}
    if not payload["company"] or not payload["message"]:
        abort(400, "A company and a message are required to run the workflow.")
    if len(payload["company"]) > 80 or len(payload["from"]) > 120 or len(payload["message"]) > 1000:
        abort(400, "That input is too long.")
    return payload


@workflows_bp.get("/templates")
def list_templates():
    return {"templates": [{"id": k, "name": v["name"], "description": v["description"], "steps": len(v["nodes"]),
                           "types": [n["type"] for n in v["nodes"]]} for k, v in TEMPLATES.items()]}


@workflows_bp.get("/")
def list_workflows():
    db = get_db()
    stats = {r["workflow_id"]: r for r in db.execute(
        "SELECT workflow_id, COUNT(*) AS runs, SUM(status = 'Awaiting approval') AS awaiting, MAX(started_at) AS last "
        "FROM tasks WHERE workflow_id IS NOT NULL GROUP BY workflow_id")}
    out = []
    for r in db.execute("SELECT * FROM workflows ORDER BY CAST(SUBSTR(id, 4) AS INTEGER)"):
        s = stats.get(r["id"])
        out.append({**_serialize(r, False), "steps": len(json.loads(r["nodes_json"])), "runs": s["runs"] if s else 0,
                    "awaiting": (s["awaiting"] or 0) if s else 0, "lastRun": day_label(s["last"]) if s else None})
    return {"workflows": out}


@workflows_bp.post("/")
def create_workflow():
    body = request.get_json(silent=True) or {}
    template = body.get("template", "blank")
    if template not in TEMPLATES:
        abort(400, f"Unknown template. Choose one of: {', '.join(TEMPLATES)}.")
    name = _name(body.get("name"), TEMPLATES[template]["name"])
    billing.enforce(get_db(), "workflows")
    wid = _insert(get_db(), name, TEMPLATES[template]["description"], template_nodes(template))
    return _serialize(_get(wid)), 201


@workflows_bp.get("/<workflow_id>")
def get_workflow(workflow_id):
    return _serialize(_get(workflow_id))


@workflows_bp.put("/<workflow_id>")
def save_workflow(workflow_id):
    row = _get(workflow_id)
    body = request.get_json(silent=True) or {}
    name = _name(body.get("name", row["name"]))
    description = str(body.get("description", row["description"]) or "").strip()
    if len(description) > 300:
        abort(400, "The description must be 300 characters or fewer.")
    status = body.get("status", row["status"])
    if status not in STATUSES:
        abort(400, "Status must be Draft or Active.")
    try:
        nodes = validate_nodes(body["nodes"]) if "nodes" in body else json.loads(row["nodes_json"])
    except WorkflowError as e:
        abort(400, str(e))
    db = get_db()
    db.execute("UPDATE workflows SET name = ?, description = ?, status = ?, nodes_json = ?, updated_by = ?, updated_at = ? WHERE id = ?",
               (name, description, status, json.dumps(nodes), current_app.config["CURRENT_USER"], now_iso(), workflow_id))
    db.commit()
    return _serialize(_get(workflow_id))


@workflows_bp.delete("/<workflow_id>")
def delete_workflow(workflow_id):
    _get(workflow_id)
    db = get_db()
    busy = db.execute(f"SELECT COUNT(*) FROM tasks WHERE workflow_id = ? AND status IN {BUSY}", (workflow_id,)).fetchone()[0]
    if busy:
        abort(409, f"{busy} run{'s are' if busy != 1 else ' is'} still in progress or waiting for approval. Finish or reject {'them' if busy != 1 else 'it'} first.")
    db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))   # past runs stay in Tasks and the audit trail
    db.commit()
    return {"deleted": workflow_id}


@workflows_bp.post("/<workflow_id>/duplicate")
def duplicate_workflow(workflow_id):
    row = _get(workflow_id)
    billing.enforce(get_db(), "workflows")
    name = f"{row['name'][:72]} (copy)"
    wid = _insert(get_db(), name, row["description"], json.loads(row["nodes_json"]), row["agent"])
    return _serialize(_get(wid)), 201


@workflows_bp.post("/<workflow_id>/runs")
def run_workflow(workflow_id):
    """A test run from the UI. Works for Draft workflows too."""
    row = _get(workflow_id)
    billing.enforce(get_db(), "tasks")
    task_id = start_run(get_db(), current_app._get_current_object(), row, json.loads(row["nodes_json"]),
                        _payload(request.get_json(silent=True) or {}), current_app.config["CURRENT_USER"])
    return {"taskId": task_id}, 201


@workflows_bp.get("/<workflow_id>/runs")
def list_runs(workflow_id):
    _get(workflow_id)
    limit = min(request.args.get("limit", 20, type=int), 100)
    rows = get_db().execute(
        "SELECT t.*, COALESCE(a.name, 'Nexus Agent') AS agent FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id "
        "WHERE t.workflow_id = ? ORDER BY t.started_at DESC, t.id DESC LIMIT ?", (workflow_id, limit)).fetchall()
    return {"runs": [serialize_task(r) for r in rows]}


@workflows_bp.post("/<workflow_id>/trigger")
def trigger_workflow(workflow_id):
    """Entry point for other systems: only Active workflows, and only with the workflow's secret token."""
    row = _get(workflow_id)
    token = request.headers.get("X-Webhook-Token", "")
    if not token or not hmac.compare_digest(token, row["webhook_token"]):
        abort(401, "Missing or invalid X-Webhook-Token.")
    if row["status"] != "Active":
        abort(409, "This workflow is a Draft. Activate it to accept triggers.")
    billing.enforce(get_db(), "tasks")
    task_id = start_run(get_db(), current_app._get_current_object(), row, json.loads(row["nodes_json"]),
                        _payload(request.get_json(silent=True) or {}), "Webhook")
    return {"taskId": task_id}, 202


@workflows_bp.post("/<workflow_id>/rotate-token")
def rotate_token(workflow_id):
    _get(workflow_id)
    db = get_db()
    token = secrets.token_urlsafe(24)
    db.execute("UPDATE workflows SET webhook_token = ? WHERE id = ?", (token, workflow_id))
    db.commit()
    return {"webhookToken": token}
