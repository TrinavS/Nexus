import hmac
import json
import secrets

from flask import Blueprint, abort, current_app, request

from .. import billing, events as event_catalog
from ..automation import ai_builder, catalog, definition, engine as automation
from ..automation import templates as automation_templates
from ..db import get_db
from ..ai.evidence import decode as decode_evidence, display_fields, encode as encode_evidence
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


def _is_automation(r):
    """The original inquiry workflows store a list of nodes; the automation engine stores a definition object."""
    return r["nodes_json"].lstrip().startswith("{")


def _serialize(r, with_nodes=True):
    out = {
        "id": r["id"], "name": r["name"], "description": r["description"], "status": r["status"], "kind": "automation" if _is_automation(r) else "inquiry",
        "agent": r["agent"], "updatedBy": r["updated_by"], "updated": day_label(r["updated_at"]),
        "evidence": decode_evidence(r["evidence_json"]),
    }
    if with_nodes:
        body = json.loads(r["nodes_json"])
        if _is_automation(r):
            out["definition"] = body
            out["nextRun"] = day_label(r["next_run_at"]) if r["next_run_at"] else None
        else:
            out["nodes"] = body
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


def definition_trigger(row):
    return json.loads(row["nodes_json"])["trigger"]["type"]


@workflows_bp.get("/templates")
def list_templates():
    old = [{"id": k, "kind": "inquiry", "name": v["name"], "description": v["description"], "steps": len(v["nodes"]), "types": [n["type"] for n in v["nodes"]]}
           for k, v in TEMPLATES.items()]
    new = []
    for k, v in automation_templates.TEMPLATES.items():
        d = v["definition"]
        new.append({"id": k, "kind": "automation", "name": v["name"], "description": v["description"], "steps": definition.count_steps(d["steps"]),
                    "trigger": definition.describe_trigger(d["trigger"]), "modules": definition.modules_used(d)})
    return {"templates": new + old}


@workflows_bp.get("/")
def list_workflows():
    db = get_db()
    stats = {r["workflow_id"]: r for r in db.execute(
        "SELECT workflow_id, COUNT(*) AS runs, SUM(status = 'Awaiting approval') AS awaiting, MAX(started_at) AS last "
        "FROM tasks WHERE workflow_id IS NOT NULL GROUP BY workflow_id")}
    auto = {r["workflow_id"]: r for r in db.execute(
        "SELECT workflow_id, COUNT(*) AS runs, SUM(status IN ('waiting', 'queued', 'running')) AS active, SUM(status = 'failed') AS failed, MAX(started_at) AS last "
        "FROM workflow_runs GROUP BY workflow_id")}
    out = []
    for r in db.execute("SELECT * FROM workflows ORDER BY CAST(SUBSTR(id, 4) AS INTEGER)"):
        body = json.loads(r["nodes_json"])
        if _is_automation(r):
            a = auto.get(r["id"])
            out.append({**_serialize(r, False), "steps": definition.count_steps(body["steps"]), "trigger": definition.describe_trigger(body["trigger"]),
                        "triggerType": body["trigger"]["type"], "modules": definition.modules_used(body), "runs": a["runs"] if a else 0, "awaiting": 0,
                        "inProgress": (a["active"] or 0) if a else 0, "failed": (a["failed"] or 0) if a else 0, "lastRun": day_label(a["last"]) if a else None,
                        "nextRun": day_label(r["next_run_at"]) if r["next_run_at"] else None})
        else:
            s = stats.get(r["id"])
            out.append({**_serialize(r, False), "steps": len(body), "runs": s["runs"] if s else 0,
                        "awaiting": (s["awaiting"] or 0) if s else 0, "lastRun": day_label(s["last"]) if s else None})
    return {"workflows": out}


@workflows_bp.post("/")
def create_workflow():
    body = request.get_json(silent=True) or {}
    template = body.get("template", "blank")
    db = get_db()
    if isinstance(body.get("definition"), dict):          # from the AI builder (or a copy): validated like a hand-built one
        try:
            d = definition.validate(body["definition"])
        except definition.DefinitionError as e:
            abort(400, str(e))
        name = _name(body.get("name"), "New automation")
        billing.enforce(db, "workflows")
        wid = _insert(db, name, str(body.get("description") or "").strip()[:300], d)
        prompt = str(body.get("sourcePrompt") or "").strip()[:1500]
        if prompt:
            evidence = [display_fields("automation_catalog", "v1", "Approved automation catalog", {"actions": len(catalog.ACTIONS), "events": len(event_catalog.CATALOG)}),
                        {"sourceType": "user_instruction", "sourceId": wid, "sourceName": "Automation request", "excerpt": prompt}]
            db.execute("UPDATE workflows SET evidence_json = ? WHERE id = ?", (encode_evidence(evidence), wid))
            db.commit()
        automation.sync_triggers(db, wid)
        return _serialize(_get(wid)), 201
    if template in automation_templates.TEMPLATES:
        t = automation_templates.get(template)
        name = _name(body.get("name"), t["name"])
        billing.enforce(db, "workflows")
        wid = _insert(db, name, t["description"], definition.validate(t["definition"]))
        automation.sync_triggers(db, wid)
        return _serialize(_get(wid)), 201
    if template not in TEMPLATES:
        abort(400, f"Unknown template. Choose one of: {', '.join([*automation_templates.TEMPLATES, *TEMPLATES])}.")
    name = _name(body.get("name"), TEMPLATES[template]["name"])
    billing.enforce(db, "workflows")
    wid = _insert(db, name, TEMPLATES[template]["description"], template_nodes(template))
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
    auto = _is_automation(row)
    try:
        if auto:
            nodes = definition.validate(body["definition"]) if "definition" in body else json.loads(row["nodes_json"])
        else:
            nodes = validate_nodes(body["nodes"]) if "nodes" in body else json.loads(row["nodes_json"])
    except (WorkflowError, definition.DefinitionError) as e:
        abort(400, str(e))
    db = get_db()
    db.execute("UPDATE workflows SET name = ?, description = ?, status = ?, nodes_json = ?, updated_by = ?, updated_at = ? WHERE id = ?",
               (name, description, status, json.dumps(nodes), current_app.config["CURRENT_USER"], now_iso(), workflow_id))
    db.commit()
    if auto:
        if status != "Active" and row["status"] == "Active":
            db.execute("UPDATE workflows SET next_run_at = NULL WHERE id = ?", (workflow_id,))
            db.commit()
        automation.sync_triggers(db, workflow_id)
    return _serialize(_get(workflow_id))


@workflows_bp.delete("/<workflow_id>")
def delete_workflow(workflow_id):
    row = _get(workflow_id)
    db = get_db()
    if _is_automation(row):        # waiting runs are cancelled (and their approvals closed); finished runs stay in the history
        automation.cancel_all(db, workflow_id, current_app.config["CURRENT_USER"])
        busy = db.execute("SELECT COUNT(*) FROM workflow_runs WHERE workflow_id = ? AND status = 'running'", (workflow_id,)).fetchone()[0]
        if busy:
            abort(409, "A run is executing right now. Try again in a moment.")
        db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))
        db.commit()
        return {"deleted": workflow_id}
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
    if _is_automation(row):
        automation.sync_triggers(get_db(), wid)
    return _serialize(_get(wid)), 201


@workflows_bp.post("/<workflow_id>/runs")
def run_workflow(workflow_id):
    """A test run from the UI. Works for Draft workflows too."""
    row = _get(workflow_id)
    billing.enforce(get_db(), "tasks")
    if _is_automation(row):
        try:
            payload = automation.clean_payload((request.get_json(silent=True) or {}).get("payload"))
        except definition.DefinitionError as e:
            abort(400, str(e))
        run_id = automation.start_run(current_app._get_current_object(), get_db(), row, "manual", payload, current_app.config["CURRENT_USER"], "Test run")
        return {"runId": run_id}, 201
    task_id = start_run(get_db(), current_app._get_current_object(), row, json.loads(row["nodes_json"]),
                        _payload(request.get_json(silent=True) or {}), current_app.config["CURRENT_USER"])
    return {"taskId": task_id}, 201


@workflows_bp.get("/<workflow_id>/runs")
def list_runs(workflow_id):
    row = _get(workflow_id)
    limit = min(request.args.get("limit", 20, type=int), 100)
    if _is_automation(row):
        rows = get_db().execute("SELECT * FROM workflow_runs WHERE workflow_id = ? ORDER BY id DESC LIMIT ?", (workflow_id, limit)).fetchall()
        return {"runs": [automation.serialize_run(r) for r in rows]}
    rows = get_db().execute(
        "SELECT t.*, COALESCE(a.name, 'Nexus Agent') AS agent, "
        "(SELECT COUNT(DISTINCT s.plan_index) FROM task_steps s WHERE s.task_id = t.id AND s.plan_index IS NOT NULL) AS total_steps, "
        "(SELECT COUNT(DISTINCT s.plan_index) FROM task_steps s WHERE s.task_id = t.id AND s.plan_index IS NOT NULL AND s.state IN ('done', 'skipped')) AS done_steps "
        "FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id "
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
    if _is_automation(row):
        if definition_trigger(row) != "webhook":
            abort(409, "This automation isn't started by a webhook. Change its trigger to “Webhook” first.")
        try:
            payload = automation.clean_payload(request.get_json(silent=True) or {})
        except definition.DefinitionError as e:
            abort(400, str(e))
        run_id = automation.start_run(current_app._get_current_object(), get_db(), row, "webhook", payload, "Webhook", "Webhook request")
        return {"runId": run_id}, 202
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


# --- automations: catalog, AI drafting, execution logs, test clock -----------------------------------------

@workflows_bp.get("/catalog")
def get_catalog():
    """Everything the builder offers: events (and their fields), actions (and their settings and outputs), comparisons."""
    return {
        "events": [{"id": k, "label": v["label"], "module": v["module"], "fields": [{"key": f, "label": lab, "sample": smp} for f, (lab, smp) in v["fields"].items()]}
                   for k, v in event_catalog.CATALOG.items()],
        "actions": [{"id": a.id, "module": a.module, "label": a.label, "description": a.description, "params": a.params,
                     "outputs": [{"key": k, "label": lab} for k, lab in a.outputs], "approval": bool(a.policy_tool), "connector": a.connector}
                    for a in catalog.ACTIONS.values()],
        "ops": [{"id": k, "label": v, "needsValue": k not in catalog.NO_RIGHT} for k, v in catalog.OPS.items()],
        "stages": list(catalog.STAGE_OPTIONS), "days": list(definition.DAYS), "simulate": current_app.config.get("WORKFLOW_SIMULATE", True),
    }


@workflows_bp.post("/ai-draft")
def ai_draft():
    """Describe an automation in words; get a draft to review. Nothing is created or activated."""
    try:
        prompt = str((request.get_json(silent=True) or {}).get("prompt") or "")
        out = ai_builder.draft(prompt)
    except definition.DefinitionError as e:
        abort(400, str(e))
    out["triggerLabel"] = definition.describe_trigger(out["definition"]["trigger"])
    out["evidence"] = [display_fields("automation_catalog", "v1", "Approved automation catalog", {"actions": len(catalog.ACTIONS), "events": len(event_catalog.CATALOG)}),
                       {"sourceType": "user_instruction", "sourceId": "draft-request", "sourceName": "Automation request", "excerpt": prompt.strip()[:1200]}]
    return out


@workflows_bp.get("/runs")
def all_runs():
    """The execution log across every automation."""
    db = get_db()
    where, args = [], []
    if status := request.args.get("status"):
        where.append("status = ?")
        args.append(status)
    if wf := request.args.get("workflow"):
        where.append("workflow_id = ?")
        args.append(wf)
    limit = min(request.args.get("limit", 50, type=int), 200)
    rows = db.execute(f"SELECT * FROM workflow_runs{' WHERE ' + ' AND '.join(where) if where else ''} ORDER BY id DESC LIMIT ?", [*args, limit]).fetchall()
    counts = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM workflow_runs GROUP BY status")}
    return {"runs": [automation.serialize_run(r) for r in rows], "counts": counts}


@workflows_bp.get("/runs/<int:run_id>")
def get_run(run_id):
    try:
        return automation.run_detail(get_db(), run_id)
    except LookupError as e:
        abort(404, str(e))


@workflows_bp.post("/runs/<int:run_id>/cancel")
def cancel_run(run_id):
    try:
        automation.cancel_run(get_db(), run_id, current_app.config["CURRENT_USER"])
    except LookupError as e:
        abort(404, str(e))
    except ValueError as e:
        abort(409, str(e))
    return automation.run_detail(get_db(), run_id)


@workflows_bp.post("/runs/<int:run_id>/retry")
def retry_run(run_id):
    try:
        automation.retry_run(current_app._get_current_object(), get_db(), run_id, current_app.config["CURRENT_USER"])
    except LookupError as e:
        abort(404, str(e))
    except ValueError as e:
        abort(409, str(e))
    return automation.run_detail(get_db(), run_id)


@workflows_bp.post("/tick")
def tick():
    """Process whatever is due now (the background scheduler does this every few seconds)."""
    return automation.tick(current_app._get_current_object())


@workflows_bp.post("/simulate/advance")
def advance_clock():
    if not current_app.config.get("WORKFLOW_SIMULATE", True):
        abort(404, "Not found")
    minutes = (request.get_json(silent=True) or {}).get("minutes", 60)
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 43200:
        abort(400, "Minutes must be a whole number from 1 to 43,200 (30 days).")
    r = automation.advance_clock(current_app._get_current_object(), minutes)
    return {**r, "message": f"Moved {minutes} minutes closer: {r['started']} scheduled run{'s' if r['started'] != 1 else ''} started, {r['resumed']} waiting run{'s' if r['resumed'] != 1 else ''} resumed."}
