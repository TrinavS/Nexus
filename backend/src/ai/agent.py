"""Runs a task in a background thread: plan -> execute steps -> pause for approval -> finish.

State lives in the database (plan_json, ctx_json, task_steps), so a paused task can be resumed
later by `resume_task` without anything held in memory.
"""
import json
import threading
import time
from datetime import datetime, timedelta

from .. import audit, connectors, control, settings
from ..db import connect
from ..security.permissions import AGENT_TOOLS, CHAT_TOOLS, GATE_TOOLS, READ_TOOLS, check
from ..timefmt import now_iso
from .planner import make_plan
from ..workflows.tools import WF_TOOLS
from .tools import TOOLS

SAFE_RETRY_TOOLS = {
    "get_invoice", "search_leads", "search_vendors", "summarize_approvals", "query_crm", "query_billing",
    "query_marketing", "query_webinars", "query_inbox", "answer_question", "respond",
}


def start_task(app, task_id):
    """Plan (unless the task already has a plan, e.g. a workflow run) and execute."""
    _spawn(app, task_id, "plan")


def execute_plan(app, task_id):
    """A person reviewed the plan and said go: run it from the first step."""
    _spawn(app, task_id, "exec")


def resume_task(app, task_id, approved, decided_by="a manager"):
    """Continue after a human decision on the pending approval step."""
    _spawn(app, task_id, "resume", approved=approved, decided_by=decided_by)


def _spawn(app, task_id, mode, **kw):
    threading.Thread(target=_run, args=(app, task_id, mode), kwargs=kw, daemon=True, name=f"task-{task_id}").start()


def _run(app, task_id, mode, approved=True, decided_by="", start=0):
    db = connect(app.config["DATABASE_PATH"])
    try:
        if mode == "plan":
            if _task(db, task_id)["plan_json"] is None:
                _plan(db, app, task_id)
            if _task(db, task_id)["status"] == "Awaiting review":
                return                      # a person looks at the plan first and starts it from the Command Center
            _execute(db, app, task_id, 0)
        elif mode == "exec":
            _execute(db, app, task_id, 0)
        elif mode == "retry":
            _execute(db, app, task_id, start)
        else:
            _resume(db, app, task_id, approved, decided_by)
    except Exception as e:  # last resort: never leave a task spinning forever
        _fail(db, task_id, f"Unexpected error: {e}")
    finally:
        db.close()


# --- helpers --------------------------------------------------------------------------------

def _agent_of(task):
    """The agent running this task: the plan's choice (covers Nexus Agent, which has no row in `agents`)."""
    if task["plan_json"]:
        return json.loads(task["plan_json"])["agent"]
    return task["agent_name"] or "Nexus Agent"


def _tool(name):
    return TOOLS.get(name) or WF_TOOLS[name]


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


def _audit(db, task_id, actor, agent, action, target, result, detail, icon="check", category="system"):
    audit.log(db, actor, agent, action, target, result, detail, icon, task_id, category)


def _fail(db, task_id, message, failure=None):
    task = _task(db, task_id)
    agent = _agent_of(task)
    now = now_iso()
    if failure is None:
        live = db.execute("SELECT name, attempt FROM task_steps WHERE task_id = ? AND state = 'live' AND plan_index IS NOT NULL ORDER BY id DESC LIMIT 1", (task_id,)).fetchone()
        if live:
            failure = (live["name"], live["attempt"])
    db.execute("UPDATE task_steps SET state = 'failed', at = ?, finished_at = ? WHERE task_id = ? AND state = 'live'", (now, now, task_id))
    _status(db, task_id, "Failed")
    done = control.report_text(control.executions(db, task_id, task["plan_hash"])) if task["plan_hash"] else ""
    _say(db, task_id, f"**I couldn’t finish this task.**\n{message}" + (f"\n\nWhat happened before it stopped:\n{done}" if done else ""))
    if failure:
        _audit(db, task_id, agent, agent, "Task step failed", failure[0], "Failed",
               f"Attempt {failure[1]} · initiated by {task['created_by']} · {message}", "file", "action")
    else:
        _audit(db, task_id, agent, agent, "Task failed", task["name"], "Failed",
               f"Initiated by {task['created_by']} · {message}", "file")


def _save_ctx(db, task_id, ctx):
    db.execute("UPDATE tasks SET ctx_json = ? WHERE id = ?", (json.dumps(ctx), task_id))
    db.commit()


# --- phases ---------------------------------------------------------------------------------

def _plan(db, app, task_id):
    task = _task(db, task_id)
    plan, source = make_plan(task["request"], _history(db, task))
    install_plan(db, task_id, plan, source)
    if not plan.get("workflow_id"):
        version, h = control.save_version(db, task_id, plan, task["created_by"], "planned")
        _audit(db, task_id, "Control plane", plan["agent"], "Plan recorded", plan["title"], "Success", f"plan v{version} #{h[:8]} · {len(plan['steps'])} step(s) · {sum(1 for x in plan['steps'] if control.kind_of(x['tool']) == 'write')} change(s) proposed", "file", "system")
        if control.needs_review(db, _task(db, task_id), plan):
            pre = control.preflight(db, plan, task_id)
            _status(db, task_id, "Awaiting review")
            blocked = f" {pre['blockedCount']} step{'s' if pre['blockedCount'] != 1 else ' is'} did not pass the safety checks, so it can't run until that is fixed or the step is removed." if pre["blockedCount"] else ""
            approvals = f" {len(pre['approvalsNeeded'])} step{'s' if len(pre['approvalsNeeded']) != 1 else ''} will also need a manager's approval." if pre["approvalsNeeded"] else ""
            _say(db, task_id, f"**Review the plan before anything runs.** Nothing has been changed yet.{blocked}{approvals}")
            _audit(db, task_id, "Control plane", _agent_of(_task(db, task_id)), "Plan awaiting review", plan["title"], "Pending",
                   f"plan v{version} #{h[:8]} · {pre['writes']} change{'s' if pre['writes'] != 1 else ''} proposed", "shield", "approval")


def _history(db, task):
    """The last few requests and answers from the same person (within the hour), so a follow-up like 'invoice them' has something to refer to."""
    since = (datetime.fromisoformat(task["started_at"]) - timedelta(hours=1)).isoformat(timespec="seconds")
    rows = db.execute("SELECT request, output FROM tasks WHERE created_by = ? AND id != ? AND started_at >= ? AND started_at <= ? AND output != '' "
                      "ORDER BY started_at DESC LIMIT 3", (task["created_by"], task["id"], since, task["started_at"])).fetchall()
    return "\n".join(f"User: {r['request'][:200]}\nAssistant: {r['output'][:500]}" for r in reversed(rows))


def install_plan(db, task_id, plan, source, ctx=None, intro=None):
    """Store a validated plan on the task and lay out its steps (also used by the workflow engine)."""
    agent = plan["agent"]
    row = db.execute("SELECT id FROM agents WHERE name = ?", (agent,)).fetchone()
    agent_id = row["id"] if row else None  # Nexus Agent is general-purpose and has no card on the Agents page

    db.execute("UPDATE tasks SET agent_id = ?, name = ?, plan_json = ?, ctx_json = ?, updated_at = ? WHERE id = ?",
               (agent_id, plan["title"], json.dumps(plan), json.dumps(ctx or {"approved": []}), now_iso(), task_id))
    for i, s in enumerate(plan["steps"]):
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, state, name, detail) VALUES (?,?,?,?,?,?)",
                   (task_id, i, i, "pending", s["name"], s["detail"]))
    db.commit()

    n = len(plan["steps"])
    if intro:
        _say(db, task_id, intro)
    elif not _chat_only(plan):
        steps = "\n".join(f"{i}. {s['name']}" for i, s in enumerate(plan["steps"], 1))
        _say(db, task_id, f"I’ve assigned this to the **{agent}** and planned {n} "
                          f"step{'s' if n != 1 else ''}:\n{steps}\nSensitive actions will pause for your approval.")
    _audit(db, task_id, agent, agent, "Plan created", plan["title"], "Success", f"{n} step{'s' if n != 1 else ''} · planned by {source}", "spark")
    for note in plan.get("notes", []):
        _audit(db, task_id, "Policy", agent, "Plan adjusted", plan["title"], "Review", note, "shield")


def _chat_only(plan):
    return all(s["tool"] in CHAT_TOOLS or s["tool"] in READ_TOOLS for s in plan["steps"])   # answering, not acting: the answer is the output


def _execute(db, app, task_id, start):
    task = _task(db, task_id)
    agent = _agent_of(task)
    plan = json.loads(task["plan_json"])
    ctx = json.loads(task["ctx_json"] or "{}")
    ctx.setdefault("approved", [])
    ctx["task_id"] = task_id   # lets tools record what they did against CRM contacts
    ctx["agent"] = agent
    steps = plan["steps"]

    # Workflow runs use the fixed workflow building blocks; everything else is limited to the agent's own tools.
    allowed = set(WF_TOOLS) if plan.get("workflow_id") else AGENT_TOOLS[agent]
    governed = not plan.get("workflow_id")          # workflow runs follow a design someone already reviewed; everything else goes through the control plane
    version, h = task["plan_version"], task["plan_hash"] or control.plan_hash(plan)
    if governed and task["plan_hash"] and control.plan_hash(plan) != task["plan_hash"]:
        _audit(db, task_id, "Control plane", agent, "Execution blocked", task["name"], "Blocked", f"The stored plan does not match plan v{version} #{task['plan_hash'][:8]}", "shield", "approval")
        return _fail(db, task_id, "The plan changed after it was reviewed, so it was not run. Review the plan again.")
    authorised = ctx.get("authorised_by") or task["created_by"]

    for i in range(start, len(steps)):
        s = steps[i]
        if i in ctx.get("skipped", []):
            continue

        if s["tool"] not in allowed:
            row = db.execute("SELECT id, attempt FROM task_steps WHERE task_id = ? AND plan_index = ? ORDER BY id DESC LIMIT 1", (task_id, i)).fetchone()
            message = f"{agent} is not allowed to use {s['tool']}."
            now = now_iso()
            db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ?, finished_at = ? WHERE id = ?",
                       (message, now, now, row["id"]))
            db.commit()
            return _fail(db, task_id, message, (s["name"], row["attempt"]))

        off = connectors.switched_off(db, s["tool"])
        if off:  # don't ask a manager to approve something that can't run
            reason = connectors.off_message(off)
            now = now_iso()
            row = db.execute("SELECT id, attempt FROM task_steps WHERE task_id = ? AND plan_index = ? ORDER BY id DESC LIMIT 1", (task_id, i)).fetchone()
            db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ?, finished_at = ?, retry_safe = 1 WHERE id = ?",
                       (reason, now, now, row["id"]))
            db.commit()
            return _fail(db, task_id, f"“{s['name']}” can't run. {reason}", (s["name"], row["attempt"]))

        if governed:       # checked again now: duplicates, data and connectors may have changed since the preview
            pre = control.check_step(db, plan, i, task_id)
            if pre["blocked"]:
                why = " ".join(c["message"] for c in pre["checks"] if c["status"] == "block")
                row = db.execute("SELECT id, attempt FROM task_steps WHERE task_id = ? AND plan_index = ? ORDER BY id DESC LIMIT 1", (task_id, i)).fetchone()
                now = now_iso()
                db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ?, finished_at = ?, retry_safe = 1 WHERE id = ?", (why, now, now, row["id"]))
                control.record(db, task, plan, version, h, i, "blocked", "not_applicable", why, "", None, authorised, now)
                _audit(db, task_id, "Control plane", agent, "Action blocked", s["name"], "Blocked", f"plan v{version} #{h[:8]} · {why}", "shield", "approval")
                return _fail(db, task_id, f"“{s['name']}” was blocked by a safety check before it ran. {why}", (s["name"], row["attempt"]))

        if i not in ctx["approved"]:
            decision = control.approval_rule(db, s["tool"], s["args"], ctx) if governed else check(s["tool"], s["args"], ctx, settings.policy(db))
            if decision:
                return _request_approval(db, task, i, s, decision, ctx)

        row = db.execute("SELECT id, attempt FROM task_steps WHERE task_id = ? AND plan_index = ? ORDER BY id DESC LIMIT 1", (task_id, i)).fetchone()
        started = now_iso()
        db.execute("UPDATE task_steps SET state = 'live', started_at = ?, at = ?, retry_safe = 0 WHERE id = ?", (started, started, row["id"]))
        db.commit()
        time.sleep(app.config["STEP_DELAY"])

        try:
            with app.app_context():
                result = _tool(s["tool"]).fn(s["args"], ctx, db)
        except Exception as e:
            message = getattr(e, "description", None) or str(e)   # an HTTPException's `str` includes "402 Payment Required:"
            finished = now_iso()
            if governed:
                control.record(db, task, plan, version, h, i, "failed", "not_applicable", message, "", None, authorised, started)
            db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ?, finished_at = ?, retry_safe = ? WHERE id = ?",
                       (message, finished, finished, int(s["tool"] in SAFE_RETRY_TOOLS), row["id"]))
            _save_ctx(db, task_id, ctx)
            return _fail(db, task_id, f"“{s['name']}” failed: {message}", (s["name"], row["attempt"]))

        finished = now_iso()
        trace, outcome, note = "", "Success", ""
        if governed:      # read the saved records back before claiming success
            vstatus, vdetail = control.verify(db, s["tool"], s["args"], ctx, task_id)
            apr = db.execute("SELECT id FROM approvals WHERE task_id = ? AND step_index = ? AND status = 'approved' ORDER BY requested_at DESC LIMIT 1", (task_id, i)).fetchone()
            control.record(db, task, plan, version, h, i, "completed", vstatus, vdetail, result, apr["id"] if apr else None, authorised, started)
            trace = f" · plan v{version} #{h[:8]}" + (f" · approved as {apr['id']}" if apr else "") + (f" · {vstatus.replace('_', ' ')}" if vstatus != "not_applicable" else "")
            if vstatus == "failed":
                db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ?, finished_at = ?, retry_safe = 0 WHERE id = ?",
                           (f"{result} The saved record does not match: {vdetail}", finished, finished, row["id"]))
                _audit(db, task_id, agent, agent, s["name"], task["name"], "Failed", f"Attempt {row['attempt']} · ran, but verification failed: {vdetail}{trace}", _tool(s["tool"]).icon, audit.tool_category(s["tool"]))
                _save_ctx(db, task_id, ctx)
                return _fail(db, task_id, f"“{s['name']}” ran, but the saved record doesn't match what was planned: {vdetail}", (s["name"], row["attempt"]))
            if vstatus == "unverified":
                outcome, note = "Unverified", f" ⚠ Not verified: {vdetail}"
            elif vstatus == "verified":
                note = f" ✓ Verified: {vdetail}"
        db.execute("UPDATE task_steps SET state = 'done', detail = ?, at = ?, finished_at = ? WHERE id = ?", (result + note, finished, finished, row["id"]))
        _audit(db, task_id, agent, agent, s["name"], task["name"], outcome,
               f"Attempt {row['attempt']} · initiated by {task['created_by']} · {result}{trace}",
               _tool(s["tool"]).icon, audit.tool_category(s["tool"]))

        # A condition step can skip the next N steps; the skip is remembered so a resumed run honours it.
        for j in range(i + 1, min(i + 1 + ctx.pop("skip_next", 0), len(steps))):
            ctx.setdefault("skipped", []).append(j)
            db.execute("UPDATE task_steps SET state = 'skipped', detail = 'Skipped · condition not met' WHERE task_id = ? AND plan_index = ?",
                       (task_id, j))
        _save_ctx(db, task_id, ctx)

    _finish(db, task_id, agent, plan)


def _request_approval(db, task, index, step, decision, ctx):
    tid, agent = task["id"], _agent_of(task)
    if step["tool"] in GATE_TOOLS:  # the step is the approval point itself: pause it in place
        db.execute("UPDATE task_steps SET state = 'live', detail = ? WHERE task_id = ? AND plan_index = ?", (decision.reason, tid, index))
    else:
        row = db.execute("SELECT position FROM task_steps WHERE task_id = ? AND plan_index = ? ORDER BY id DESC LIMIT 1", (tid, index)).fetchone()
        db.execute("UPDATE task_steps SET position = position + 1 WHERE task_id = ? AND position >= ?", (tid, row["position"]))
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, state, name, detail) VALUES (?,?,?,?,?,?)",
                   (tid, row["position"], None, "live", "Human approval", decision.reason))

    number = (db.execute("SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) FROM approvals").fetchone()[0] or 1047) + 1
    person = task["created_by"]
    initials = "".join(w[0] for w in person.split()[:2]).upper()
    plan = json.loads(task["plan_json"])
    h = task["plan_hash"]            # None for workflow runs: they follow their workflow design, not a reviewed plan
    outline = "\n".join(f"{n}. {x['name']}" + (f" ← this step" if n - 1 == index else "") for n, x in enumerate(plan["steps"], 1))
    db.execute(
        "INSERT INTO approvals (id, task_id, person, initials, agent, description, amount, risk, context, requested_at, plan_hash, plan_version, step_index) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f"APR-{number}", tid, person, initials, agent, decision.description, decision.amount, decision.risk,
         (f"{decision.context}\n\nThis approval covers plan v{task['plan_version']} (#{h[:8]}):\n{outline}\nIf the plan changes, this approval no longer applies." if h else decision.context),
         now_iso(), h, task["plan_version"] if h else None, index),
    )
    ctx["awaiting"] = index
    _save_ctx(db, tid, ctx)
    _status(db, tid, "Awaiting approval")
    _say(db, tid, f"**Approval required**\n{decision.reason}. “{step['name']}” will not run until a manager approves it.")
    _audit(db, tid, person, agent, "Requested approval", step["name"], "Pending", decision.reason, "shield", "approval")


def _resume(db, app, task_id, approved, decided_by):
    task = _task(db, task_id)
    agent = _agent_of(task)
    ctx = json.loads(task["ctx_json"] or "{}")
    index = ctx.pop("awaiting", None)
    if index is None:
        return
    appr = db.execute("SELECT * FROM approvals WHERE task_id = ? AND step_index = ? ORDER BY requested_at DESC, id DESC LIMIT 1", (task_id, index)).fetchone()
    if approved and appr and appr["plan_hash"] and task["plan_json"] and appr["plan_hash"] != control.plan_hash(json.loads(task["plan_json"])):
        # the plan was changed after this approval was given: it does not cover what would now run
        db.execute("UPDATE task_steps SET state = 'failed', detail = 'Approval no longer applies: the plan changed', at = ? WHERE task_id = ? AND plan_index IS NULL AND state = 'live'", (now_iso(), task_id))
        _save_ctx(db, task_id, ctx)
        _status(db, task_id, "Awaiting review")
        _say(db, task_id, "**Not run.** The plan changed after it was approved, so that approval no longer applies. Review the plan and approve it again.")
        _audit(db, task_id, "Control plane", agent, "Execution blocked", task["name"], "Blocked", f"approval {appr['id']} was for plan v{appr['plan_version']} #{appr['plan_hash'][:8]}, which is no longer the current plan", "shield", "approval")
        return
    verdict = "Approved" if approved else "Rejected"
    ctx["decided_by"] = decided_by
    db.execute("UPDATE task_steps SET state = 'done', detail = ?, at = ? WHERE task_id = ? AND plan_index IS NULL AND state = 'live'",
               (f"{verdict} by {decided_by}", now_iso(), task_id))

    if not approved:
        # a gate step (workflow approval node) is itself the live step
        db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ? WHERE task_id = ? AND plan_index = ? AND state = 'live'",
                   (f"Rejected by {decided_by}", now_iso(), task_id, index))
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
    if _chat_only(plan):  # a conversation: the answer itself is the output
        output = "\n".join(r["detail"] for r in done if r["detail"])
        reply = output
    else:
        rows = control.executions(db, task_id, db.execute("SELECT plan_hash FROM tasks WHERE id = ?", (task_id,)).fetchone()[0])
        grouped = control.report_text(rows)
        others = [r for r in done if r["name"] not in {x["title"] for x in rows if control.kind_of(x["tool"]) == "write"}]
        extra = "\n".join(f"• {r['name']}: {r['detail']}" if r["detail"] else f"• {r['name']}" for r in others)
        if grouped:
            output = grouped + (("\n\n**Also done**\n" + extra) if extra else "")
            reply = ("**Done.**\n" if "Done, but could not be verified" not in grouped else "**Done, with something to check.**\n") + output
        else:
            output = "\n".join(f"• {r['name']}: {r['detail']}" if r["detail"] else f"• {r['name']}" for r in done)
            reply = "**Done.**\n" + output
    db.execute("UPDATE tasks SET output = ? WHERE id = ?", (output, task_id))
    db.execute("UPDATE agents SET tasks_count = tasks_count + 1, last_active = ? WHERE name = ?", (now_iso(), agent))
    _status(db, task_id, "Completed")
    _say(db, task_id, reply)


def retry_task(app, task_id, by):
    """Retry only the failed step, and only when repeating it is known to be safe."""
    db = connect(app.config["DATABASE_PATH"])
    start = None
    attempt = None
    try:
        task = _task(db, task_id)
        if task is None:
            raise LookupError("Task not found")
        if task["status"] != "Failed":
            raise ValueError("Only a failed task can be retried.")
        if task["workflow_id"]:
            raise ValueError("Workflow runs use their workflow retry controls.")
        if not task["plan_json"]:
            raise ValueError("This task has no saved plan to resume.")
        failed = db.execute("SELECT * FROM task_steps WHERE task_id = ? AND state = 'failed' AND plan_index IS NOT NULL "
                            "ORDER BY id DESC LIMIT 1", (task_id,)).fetchone()
        if failed is None:
            raise ValueError("There is no failed plan step to retry.")
        plan = json.loads(task["plan_json"])
        start = failed["plan_index"]
        step = plan["steps"][start]
        if not failed["retry_safe"] and step["tool"] not in SAFE_RETRY_TOOLS:
            raise ValueError("This step may have changed business data. Review its trace, then start a fresh task if another attempt is appropriate.")
        now = now_iso()
        if not db.execute("UPDATE tasks SET status = 'In Progress', updated_at = ? WHERE id = ? AND status = 'Failed'", (now, task_id)).rowcount:
            raise ValueError("The task changed state. Refresh and try again.")
        attempt = failed["attempt"] + 1
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, state, name, detail, attempt) VALUES (?,?,?,?,?,?,?)",
                   (task_id, failed["position"], start, "pending", failed["name"], f"Retry attempt {attempt}", attempt))
        db.commit()
        _say(db, task_id, f"**Retrying step {start + 1}** · {failed['name']} (attempt {attempt}). Earlier completed steps were left as-is.")
        _audit(db, task_id, by, _agent_of(task), "Task step retried", failed["name"], "Started", f"Attempt {attempt} · restarted at the failed step", "refresh", "action")
    finally:
        db.close()
    _spawn(app, task_id, "retry", start=start)
    return {"ok": True, "attempt": attempt, "step": start}
