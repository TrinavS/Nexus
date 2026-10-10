"""Runs a task in a background thread: plan -> execute steps -> pause for approval -> finish.

State lives in the database (plan_json, ctx_json, task_steps), so a paused task can be resumed
later by `resume_task` without anything held in memory.
"""
import json
import threading
import time

from ..db import connect
from ..security.permissions import AGENT_TOOLS, check
from ..timefmt import now_iso
from .planner import make_plan
from .tools import TOOLS


def start_task(app, task_id):
    _spawn(app, task_id, "plan")


def resume_task(app, task_id, approved, decided_by="a manager"):
    """Continue after a human decision on the pending approval step."""
    _spawn(app, task_id, "resume", approved=approved, decided_by=decided_by)


def _spawn(app, task_id, mode, **kw):
    threading.Thread(target=_run, args=(app, task_id, mode), kwargs=kw, daemon=True, name=f"task-{task_id}").start()


def _run(app, task_id, mode, approved=True, decided_by=""):
    db = connect(app.config["DATABASE_PATH"])
    try:
        if mode == "plan":
            _plan(db, app, task_id)
            _execute(db, app, task_id, 0)
        else:
            _resume(db, app, task_id, approved, decided_by)
    except Exception as e:  # last resort: never leave a task spinning forever
        _fail(db, task_id, f"Unexpected error: {e}")
    finally:
        db.close()


# --- helpers --------------------------------------------------------------------------------

def _task(db, task_id):
    return db.execute(
        "SELECT t.*, a.name AS agent_name FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id WHERE t.id = ?", (task_id,)
    ).fetchone()


def _say(db, task_id, content):
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)", (task_id, "agent", content, now_iso()))
    db.commit()


def _status(db, task_id, status):
    db.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?", (status, now_iso(), task_id))
    db.commit()


def _audit(db, actor, agent, action, target, result, detail, icon="check"):
    db.execute(
        "INSERT INTO audit_log (ts, actor, agent, action, target, result, detail, icon) VALUES (?,?,?,?,?,?,?,?)",
        (now_iso(), actor, agent, action, target, result, detail, icon),
    )
    db.commit()


def _fail(db, task_id, message):
    task = _task(db, task_id)
    agent = task["agent_name"] or "Nexus Agent"
    db.execute("UPDATE task_steps SET state = 'failed', at = ? WHERE task_id = ? AND state = 'live'", (now_iso(), task_id))
    _status(db, task_id, "Failed")
    _say(db, task_id, f"**I couldn’t finish this task.**\n{message}")
    _audit(db, agent, agent, "Task failed", task["name"], "Failed", message, "file")


def _save_ctx(db, task_id, ctx):
    db.execute("UPDATE tasks SET ctx_json = ? WHERE id = ?", (json.dumps(ctx), task_id))
    db.commit()


# --- phases ---------------------------------------------------------------------------------

def _plan(db, app, task_id):
    task = _task(db, task_id)
    plan, source = make_plan(task["request"], app.config["OLLAMA_HOST"], app.config["OLLAMA_MODEL"], app.config["OLLAMA_TIMEOUT"])
    agent = plan["agent"]
    agent_id = db.execute("SELECT id FROM agents WHERE name = ?", (agent,)).fetchone()["id"]

    db.execute("UPDATE tasks SET agent_id = ?, name = ?, plan_json = ?, ctx_json = ?, updated_at = ? WHERE id = ?",
               (agent_id, plan["title"], json.dumps(plan), json.dumps({"approved": []}), now_iso(), task_id))
    for i, s in enumerate(plan["steps"]):
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, state, name, detail) VALUES (?,?,?,?,?,?)",
                   (task_id, i, i, "pending", s["name"], s["detail"]))
    db.commit()

    steps = "\n".join(f"{i}. {s['name']}" for i, s in enumerate(plan["steps"], 1))
    _say(db, task_id, f"I’ve assigned this to the **{agent}** and planned {len(plan['steps'])} "
                      f"step{'s' if len(plan['steps']) != 1 else ''}:\n{steps}\nSensitive actions will pause for your approval.")
    _audit(db, agent, agent, "Plan created", plan["title"], "Success", f"{len(plan['steps'])} steps · planned by {source}", "spark")
    for note in plan["notes"]:
        _audit(db, "Policy", agent, "Plan adjusted", plan["title"], "Review", note, "shield")


def _execute(db, app, task_id, start):
    task = _task(db, task_id)
    agent = task["agent_name"]
    plan = json.loads(task["plan_json"])
    ctx = json.loads(task["ctx_json"] or "{}")
    ctx.setdefault("approved", [])
    steps = plan["steps"]

    for i in range(start, len(steps)):
        s = steps[i]

        if s["tool"] not in AGENT_TOOLS[agent]:
            return _fail(db, task_id, f"{agent} is not allowed to use {s['tool']}.")

        if i not in ctx["approved"]:
            decision = check(s["tool"], s["args"], ctx)
            if decision:
                return _request_approval(db, task, i, s, decision, ctx)

        row = db.execute("SELECT id FROM task_steps WHERE task_id = ? AND plan_index = ?", (task_id, i)).fetchone()
        db.execute("UPDATE task_steps SET state = 'live' WHERE id = ?", (row["id"],))
        db.commit()
        time.sleep(app.config["STEP_DELAY"])

        try:
            result = TOOLS[s["tool"]].fn(s["args"], ctx, db)
        except Exception as e:
            db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ? WHERE id = ?", (str(e), now_iso(), row["id"]))
            _save_ctx(db, task_id, ctx)
            return _fail(db, task_id, f"“{s['name']}” failed: {e}")

        db.execute("UPDATE task_steps SET state = 'done', detail = ?, at = ? WHERE id = ?", (result, now_iso(), row["id"]))
        _audit(db, agent, agent, s["name"], task["name"], "Success", result, TOOLS[s["tool"]].icon)
        _save_ctx(db, task_id, ctx)

    _finish(db, task_id, agent, plan)


def _request_approval(db, task, index, step, decision, ctx):
    tid, agent = task["id"], task["agent_name"]
    row = db.execute("SELECT position FROM task_steps WHERE task_id = ? AND plan_index = ?", (tid, index)).fetchone()
    db.execute("UPDATE task_steps SET position = position + 1 WHERE task_id = ? AND position >= ?", (tid, row["position"]))
    db.execute("INSERT INTO task_steps (task_id, position, plan_index, state, name, detail) VALUES (?,?,?,?,?,?)",
               (tid, row["position"], None, "live", "Human approval", decision.reason))

    number = (db.execute("SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) FROM approvals").fetchone()[0] or 1047) + 1
    person = task["created_by"]
    initials = "".join(w[0] for w in person.split()[:2]).upper()
    db.execute(
        "INSERT INTO approvals (id, task_id, person, initials, agent, description, amount, risk, context, requested_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (f"APR-{number}", tid, person, initials, agent, decision.description, decision.amount, decision.risk, decision.context, now_iso()),
    )
    ctx["awaiting"] = index
    _save_ctx(db, tid, ctx)
    _status(db, tid, "Awaiting approval")
    _say(db, tid, f"**Approval required**\n{decision.reason}. “{step['name']}” will not run until a manager approves it.")
    _audit(db, person, agent, "Requested approval", step["name"], "Pending", decision.reason, "shield")


def _resume(db, app, task_id, approved, decided_by):
    task = _task(db, task_id)
    agent = task["agent_name"]
    ctx = json.loads(task["ctx_json"] or "{}")
    index = ctx.pop("awaiting", None)
    if index is None:
        return
    verdict = "Approved" if approved else "Rejected"
    db.execute("UPDATE task_steps SET state = 'done', detail = ?, at = ? WHERE task_id = ? AND plan_index IS NULL AND state = 'live'",
               (f"{verdict} by {decided_by}", now_iso(), task_id))
    _audit(db, decided_by, agent, f"Approval {verdict.lower()}", task["name"], "Success" if approved else "Rejected",
           f"{verdict} by {decided_by}", "shield")

    if not approved:
        db.execute("UPDATE task_steps SET state = 'skipped', detail = 'Skipped · request rejected' WHERE task_id = ? AND state = 'pending'", (task_id,))
        _save_ctx(db, task_id, ctx)
        _status(db, task_id, "Rejected")
        _say(db, task_id, f"**Request rejected** by {decided_by}. The remaining steps were skipped and nothing was sent.")
        return

    ctx.setdefault("approved", []).append(index)
    _save_ctx(db, task_id, ctx)
    _status(db, task_id, "In Progress")
    _say(db, task_id, f"**Approved** by {decided_by}. Continuing.")
    _execute(db, app, task_id, index)


def _finish(db, task_id, agent, plan):
    done = db.execute("SELECT name, detail FROM task_steps WHERE task_id = ? AND state = 'done' AND plan_index IS NOT NULL ORDER BY position",
                      (task_id,)).fetchall()
    output = "\n".join(f"• {r['name']}: {r['detail']}" if r["detail"] else f"• {r['name']}" for r in done)
    db.execute("UPDATE tasks SET output = ? WHERE id = ?", (output, task_id))
    db.execute("UPDATE agents SET tasks_count = tasks_count + 1, last_active = ? WHERE name = ?", (now_iso(), agent))
    _status(db, task_id, "Completed")
    _say(db, task_id, "**Done.**\n" + output)
