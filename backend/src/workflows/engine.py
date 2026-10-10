"""Workflow definitions -> runnable tasks.

A workflow is an ordered list of nodes. Running one compiles it into a task plan and hands it to the
same executor that runs agent tasks, so a run gets the task timeline, approvals and audit trail for free.
"""
import math

from .. import audit
from ..ai.agent import install_plan, start_task
from ..ids import next_task_id
from ..timefmt import now_iso

NODE_TYPES = ("trigger", "retrieval", "agent", "condition", "approval", "action")
CONDITION_FIELDS = ("discount_pct", "annual_price", "intent")
CONDITION_OPS = (">", ">=", "<", "<=", "==")
INTENTS = ("pricing", "renewal", "support", "other")
MAX_NODES = 12


class WorkflowError(ValueError):
    pass


def _text(value, label, limit, required=False):
    value = str(value if value is not None else "").strip()
    if required and not value:
        raise WorkflowError(f"{label} can't be empty.")
    if len(value) > limit:
        raise WorkflowError(f"{label} must be {limit} characters or fewer.")
    return value


def validate_nodes(nodes):
    """Return a cleaned copy of `nodes` or raise WorkflowError with a message fit to show the user."""
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= MAX_NODES:
        raise WorkflowError(f"A workflow needs between 2 and {MAX_NODES} steps.")
    cleaned, seen = [], set()
    for i, n in enumerate(nodes):
        if not isinstance(n, dict) or n.get("type") not in NODE_TYPES:
            raise WorkflowError(f"Step {i + 1} has an unknown type.")
        node_id = _text(n.get("id") or f"n{i + 1}", "Step id", 40, required=True)
        if node_id in seen:
            raise WorkflowError(f"Step id “{node_id}” is used twice.")
        seen.add(node_id)
        cfg = n.get("config") if isinstance(n.get("config"), dict) else {}
        kind = n["type"]
        clean_cfg = {}
        if kind == "retrieval":
            if cfg.get("source", "crm") != "crm":
                raise WorkflowError("Only the CRM data source is available.")
            clean_cfg = {"source": "crm"}
        elif kind == "agent":
            clean_cfg = {"instructions": _text(cfg.get("instructions"), "Instructions", 1000)}
        elif kind == "condition":
            value = cfg.get("value")
            skip = cfg.get("skip", 1)
            if cfg.get("field") not in CONDITION_FIELDS or cfg.get("op") not in CONDITION_OPS:
                raise WorkflowError("The condition needs a known field and comparison.")
            if cfg["field"] == "intent":
                if cfg["op"] != "==" or value not in INTENTS:
                    raise WorkflowError(f"An intent condition must be “is” one of: {', '.join(INTENTS)}.")
            elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise WorkflowError("The condition value must be a number.")
            if isinstance(skip, bool) or not isinstance(skip, int) or not 1 <= skip <= len(nodes) - i - 1:
                raise WorkflowError("The condition must skip at least one of the steps after it.")
            clean_cfg = {"field": cfg["field"], "op": cfg["op"], "value": value, "skip": skip}
        elif kind == "approval":
            clean_cfg = {"required": bool(cfg.get("required", True)), "note": _text(cfg.get("note"), "Approval note", 200)}
        cleaned.append({
            "id": node_id, "type": kind,
            "name": _text(n.get("name"), "Step name", 80, required=True),
            "detail": _text(n.get("detail"), "Step description", 160),
            "config": clean_cfg,
        })
    if cleaned[0]["type"] != "trigger" or sum(n["type"] == "trigger" for n in cleaned) != 1:
        raise WorkflowError("A workflow must start with exactly one trigger.")

    # Ordering rules: later steps read what earlier ones produced.
    seen_types = []
    for n in cleaned:
        if n["type"] == "action" and "agent" not in seen_types:
            raise WorkflowError(f"“{n['name']}” sends a reply, so an AI step must come before it to write one.")
        if n["type"] == "condition":
            if "agent" not in seen_types:
                raise WorkflowError(f"“{n['name']}” reads what the AI step found, so it must come after one.")
            if n["config"]["field"] == "annual_price" and "retrieval" not in seen_types:
                raise WorkflowError(f"“{n['name']}” uses the customer's price, so a CRM lookup must come before it.")
        seen_types.append(n["type"])
    return cleaned


def compile_plan(workflow, nodes, company):
    steps, source = [], []   # source[i] = index of the node that produced steps[i]
    for idx, n in enumerate(nodes):
        cfg, kind = n["config"], n["type"]
        step = {"name": n["name"], "detail": n["detail"]}
        if kind == "trigger":
            step.update(tool="wf_trigger", args={})
        elif kind == "retrieval":
            step.update(tool="lookup_customer", args={"source": cfg["source"]})
        elif kind == "agent":
            step.update(tool="qualify_and_draft", args={"instructions": cfg["instructions"]})
        elif kind == "condition":
            step.update(tool="evaluate_condition", args={k: cfg[k] for k in ("field", "op", "value")} | {"skip": cfg["skip"]})
        elif kind == "approval":
            if not cfg["required"]:   # approval switched off: no step. The send-time policy check still applies.
                continue
            step.update(tool="manager_review", args={"reason": cfg["note"] or n["detail"]})
        else:
            step.update(tool="send_reply", args={})
        steps.append(step)
        source.append(idx)

    # `skip` counts nodes; if some of them compiled to nothing, translate it into a count of steps.
    for pos, step in enumerate(steps):
        if step["tool"] == "evaluate_condition":
            first, skip = source[pos] + 1, step["args"]["skip"]
            step["args"]["skip"] = sum(first <= s < first + skip for s in source[pos + 1:])

    return {"title": f"{workflow['name']} · {company}", "agent": workflow["agent"], "summary": workflow["description"],
            "notes": [], "workflow_id": workflow["id"], "steps": steps}


def start_run(db, app, workflow, nodes, payload, user):
    """Create the task for one run and start executing it. Returns the task id."""
    plan = compile_plan(workflow, nodes, payload["company"])
    task_id, now = next_task_id(db), now_iso()
    agent_row = db.execute("SELECT id FROM agents WHERE name = ?", (workflow["agent"],)).fetchone()
    db.execute(
        "INSERT INTO tasks (id, name, agent_id, created_by, status, started_at, updated_at, request, workflow_id) VALUES (?,?,?,?,?,?,?,?,?)",
        (task_id, plan["title"], agent_row["id"] if agent_row else None, user, "In Progress", now, now, payload["message"], workflow["id"]),
    )
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
               (task_id, "user", f"Inbound inquiry from {payload['company']}: {payload['message']}", now))
    db.commit()
    audit.log(db, user, "Nexus", "Workflow triggered", workflow["name"], "Success", f"{payload['company']}: {payload['message'][:150]}", "bolt", task_id, "system")
    install_plan(
        db, task_id, plan, "workflow engine",
        ctx={"approved": [], "input": payload},
        intro=f"Running the workflow **{workflow['name']}** ({len(plan['steps'])} steps). Anything over the discount limit pauses for a manager.",
    )
    start_task(app, task_id)
    return task_id
