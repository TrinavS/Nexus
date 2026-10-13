import csv
import io
import json

from flask import Blueprint, Response, abort, current_app, request
from ..auth import user_name

from .. import audit, billing, control, marketing, webinars
from ..ai.agent import SAFE_RETRY_TOOLS, begin_task, execute_plan, retry_task, start_task
from ..db import get_db
from ..ids import next_task_id
from ..timefmt import clock_label, clock_seconds, day_label, now_iso
from ..ai.evidence import decode as decode_evidence

tasks_bp = Blueprint("tasks", __name__, url_prefix="/api/tasks")

_SELECT = ("SELECT t.*, COALESCE(a.name, 'Nexus Agent') AS agent, "
           "(SELECT COUNT(DISTINCT s.plan_index) FROM task_steps s WHERE s.task_id = t.id AND s.plan_index IS NOT NULL) AS total_steps, "
           "(SELECT COUNT(DISTINCT s.plan_index) FROM task_steps s WHERE s.task_id = t.id AND s.plan_index IS NOT NULL AND s.state IN ('done', 'skipped')) AS done_steps "
           "FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id")


def serialize_task(r):
    keys = r.keys()
    total = r["total_steps"] if "total_steps" in keys else 0
    done = r["done_steps"] if "done_steps" in keys else 0
    return {
        "id": r["id"],
        "name": r["name"],
        "agent": r["agent"],
        "by": r["created_by"],
        "status": r["status"],
        "started": day_label(r["started_at"]),
        "updated": day_label(r["updated_at"]),
        "progress": {"done": done, "total": total, "percent": round(done * 100 / total) if total else 0},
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
    steps = db.execute("SELECT * FROM task_steps WHERE task_id = ? ORDER BY position, id", (task_id,)).fetchall()
    messages = db.execute("SELECT * FROM task_messages WHERE task_id = ? ORDER BY id", (task_id,)).fetchall()
    failed = db.execute("SELECT s.* FROM task_steps s WHERE s.task_id = ? AND s.plan_index IS NOT NULL "
                        "AND s.id = (SELECT MAX(n.id) FROM task_steps n WHERE n.task_id=s.task_id AND n.plan_index=s.plan_index) "
                        "AND s.state IN ('failed','unverified','live','pending') ORDER BY s.plan_index LIMIT 1", (task_id,)).fetchone()
    retry_available = False
    action = db.execute("SELECT * FROM agent_actions WHERE action_id = ?", (failed["action_id"],)).fetchone() if failed and failed["action_id"] else None
    if failed and row["plan_json"] and not row["workflow_id"] and failed["state"] == "failed" and row["status"] == "Failed":
        plan = json.loads(row["plan_json"])
        tool = plan["steps"][failed["plan_index"]]["tool"]
        retry_available = bool(failed["retry_safe"] or tool in SAFE_RETRY_TOOLS)
    elif failed and failed["state"] == "live" and row["status"] == "In Progress" and action and control.action_stale(action):
        retry_available = True
    elif failed and failed["state"] == "pending" and row["status"] == "In Progress" and action and action["status"] == "pending" and control.action_stale(action):
        retry_available = True
    return {
        **serialize_task(row),
        "request": row["request"],
        "workflowId": row["workflow_id"],
        "output": row["output"],
        "progress": {"done": row["done_steps"], "total": row["total_steps"],
                     "percent": round(row["done_steps"] * 100 / row["total_steps"]) if row["total_steps"] else 0},
        "retryAvailable": retry_available,
        "plan": control.plan_view(db, row),
        "rollbackOptions": _rollback_options(db, row),
        "messages": [{"role": m["role"], "content": m["content"], "time": clock_label(m["created_at"]), "evidence": decode_evidence(m["evidence_json"])} for m in messages],
        "steps": [
            {
                "id": s["id"],
                "state": s["state"],
                "actionId": s["action_id"],
                "actionStatus": (db.execute("SELECT status FROM agent_actions WHERE action_id = ?", (s["action_id"],)).fetchone() or {"status": None})["status"] if s["action_id"] else None,
                "name": s["name"],
                "detail": s["detail"],
                "attempt": s["attempt"],
                "retrySafe": bool(s["retry_safe"]),
                "startedAt": clock_seconds(s["started_at"]) if s["started_at"] else None,
                "finishedAt": clock_seconds(s["finished_at"]) if s["finished_at"] else None,
                "time": clock_seconds(s["at"]) if s["at"] else ("Waiting" if s["state"] == "live" else "Pending"),
                "evidence": decode_evidence(s["evidence_json"]),
            }
            for s in steps
        ],
    }


@tasks_bp.post("/<task_id>/reply")
def reply_to_task(task_id):
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()
    if not text:
        abort(400, "Provide the requested clarification.")
    if len(text) > 1000:
        abort(400, "Keep the reply under 1,000 characters.")
    db = get_db()
    row = db.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        abort(404, "Task not found")
    if row["status"] != "Awaiting input":
        abort(409, "This task is not waiting for input.")
    now = now_iso()
    if not db.execute("UPDATE tasks SET status = 'In Progress', updated_at = ? WHERE id = ? AND status = 'Awaiting input'", (now, task_id)).rowcount:
        abort(409, "This task is no longer waiting for input.")
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)", (task_id, "user", text, now))
    db.commit()
    audit.log(db, current_app.config["CURRENT_USER"], "Nexus", "Task clarification received", task_id, "Success", text[:200], "send", task_id, "system")
    start_task(current_app._get_current_object(), task_id)
    return get_task(task_id), 202


def _rollback_options(db, task):
    if task["workflow_id"] or task["status"] not in ("Failed", "Completed") or not task["ctx_json"]:
        return []
    ctx = json.loads(task["ctx_json"] or "{}")
    options = []
    if ctx.get("campaign_id"):
        campaign = db.execute("SELECT * FROM campaigns WHERE id = ?", (ctx["campaign_id"],)).fetchone()
        snapshot = ctx.get("campaign_snapshot") or {}
        unchanged = all(key in snapshot and campaign and campaign[key] == snapshot[key]
                        for key in ("name", "goal", "audience_json", "steps_json"))
        if campaign and campaign["origin_task_id"] == task["id"] and campaign["status"] == "draft" and unchanged \
                and not campaign["approval_id"] and not campaign["review_note"] and not campaign["launched_at"]:
            enrollments = db.execute("SELECT COUNT(*) FROM enrollments WHERE campaign_id = ?", (campaign["id"],)).fetchone()[0]
            sends = db.execute("SELECT COUNT(*) FROM marketing_messages WHERE campaign_id = ?", (campaign["id"],)).fetchone()[0]
            if not enrollments and not sends:
                options.append({"type": "campaign", "id": campaign["id"], "title": campaign["name"], "safe": True})
    if ctx.get("webinar_id"):
        webinar = db.execute("SELECT * FROM webinars WHERE id = ?", (ctx["webinar_id"],)).fetchone()
        snapshot = ctx.get("webinar_snapshot") or {}
        unchanged = all(key in snapshot and webinar and webinar[key] == snapshot[key]
                        for key in ("title", "description", "agenda", "host", "start_at", "duration_min", "capacity"))
        if webinar and webinar["origin_task_id"] == task["id"] and webinar["status"] == "draft" and unchanged \
                and not webinar["published_at"] and not webinar["started_at"] and not webinar["ended_at"]:
            attendees = db.execute("SELECT COUNT(*) FROM webinar_registrants WHERE webinar_id = ?", (webinar["id"],)).fetchone()[0]
            emails = db.execute("SELECT COUNT(*) FROM webinar_emails WHERE webinar_id = ?", (webinar["id"],)).fetchone()[0]
            if not attendees and not emails:
                options.append({"type": "webinar", "id": webinar["id"], "title": webinar["title"], "safe": True})
    return options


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
        (task_id, text if len(text) <= 80 else text[:77] + "…", None, user_name(), "In Progress", now, now, text),
    )
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)", (task_id, "user", text, now))
    db.commit()

    begin_task(current_app._get_current_object(), task_id, user_name(), text)     # audit entry + planning continue in the background
    # A brand-new task has no plan, steps or approvals yet, so answer with exactly that: no read-back, and none of get_task's dozen reads.
    row = {"id": task_id, "name": text if len(text) <= 80 else text[:77] + "…", "agent": "Nexus Agent", "created_by": user_name(), "status": "In Progress",
           "started_at": now, "updated_at": now, "total_steps": 0, "done_steps": 0}
    return {**serialize_task(row), "request": text, "workflowId": None, "output": None, "retryAvailable": False, "plan": None, "rollbackOptions": [],
            "messages": [{"role": "user", "content": text, "time": clock_label(now), "evidence": []}], "steps": []}, 201


@tasks_bp.post("/<task_id>/retry")
def retry(task_id):
    try:
        result = retry_task(current_app._get_current_object(), task_id, user_name())
    except LookupError as e:
        abort(404, str(e))
    except ValueError as e:
        task = get_db().execute("SELECT name, agent_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        agent = get_db().execute("SELECT name FROM agents WHERE id = ?", (task["agent_id"],)).fetchone() if task and task["agent_id"] else None
        audit.log(get_db(), user_name(), agent["name"] if agent else "Nexus Agent",
                  "Task retry denied", task["name"] if task else task_id, "Denied", str(e), "shield", task_id, "action")
        abort(409, str(e))
    return result, 202


@tasks_bp.post("/<task_id>/rollback")
def rollback(task_id):
    db = get_db()
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        abort(404, "Task not found")
    options = _rollback_options(db, task)
    if not options:
        audit.log(db, user_name(), "Nexus", "Task rollback denied", task["name"], "Denied",
                  "No unchanged, unpublished drafts from this task were eligible for rollback.", "shield", task_id, "action")
        abort(409, "There are no unchanged, unpublished drafts from this task that can be safely rolled back.")
    user, removed = user_name(), []
    for item in options:
        fresh_task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if not any(current["type"] == item["type"] and current["id"] == item["id"]
                   for current in _rollback_options(db, fresh_task)):
            audit.log(db, user, "Nexus", "Task rollback denied", task["name"], "Denied",
                      f"{item['type']} draft changed while rollback was starting.", "shield", task_id, "action")
            abort(409, "A draft changed while rollback was starting. Refresh the task and review the available actions.")
        if item["type"] == "campaign":
            marketing.delete(db, marketing.get(db, item["id"]), user)
        else:
            webinar = db.execute("SELECT * FROM webinars WHERE id = ?", (item["id"],)).fetchone()
            webinars.delete(db, webinar, user)
        removed.append(f"{item['type']} draft “{item['title']}”")
    ctx = json.loads(task["ctx_json"] or "{}")
    ctx["rolled_back"] = removed
    db.execute("UPDATE tasks SET ctx_json = ?, updated_at = ? WHERE id = ?", (json.dumps(ctx), now_iso(), task_id))
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
               (task_id, "agent", "**Safe rollback complete.**\n" + "\n".join(f"Removed {item}." for item in removed), now_iso()))
    db.commit()
    audit.log(db, user, "Nexus", "Safe rollback completed", task["name"], "Success", "; ".join(removed), "undo", task_id, "action")
    return get_task(task_id)


# --- the control plane: review, change, authorise or reject a plan; trace what happened ------------------------

def _plan_call(fn, *args):
    try:
        return fn(*args)
    except control.PlanError as e:
        if e.detail is not None:
            return {"error": str(e), "preflight": e.detail}, e.status
        abort(e.status, str(e))


@tasks_bp.patch("/<task_id>/plan")
def edit_plan(task_id):
    out = _plan_call(control.edit_plan, get_db(), task_id, request.get_json(silent=True) or {}, user_name())
    return out if isinstance(out, tuple) else get_task(task_id)


@tasks_bp.post("/<task_id>/execute")
def execute(task_id):
    body = request.get_json(silent=True) or {}
    out = _plan_call(control.authorise, get_db(), task_id, str(body.get("planHash") or ""), user_name())
    if isinstance(out, tuple):
        return out
    execute_plan(current_app._get_current_object(), task_id)
    return get_task(task_id), 202


@tasks_bp.post("/<task_id>/reject-plan")
def reject_plan(task_id):
    note = str((request.get_json(silent=True) or {}).get("note") or "").strip()[:300]
    out = _plan_call(control.reject_plan, get_db(), task_id, user_name(), note)
    return out if isinstance(out, tuple) else get_task(task_id)


@tasks_bp.get("/<task_id>/trace")
def get_trace(task_id):
    out = _plan_call(control.trace, get_db(), task_id)
    return out
