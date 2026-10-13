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
from .evidence import clean as clean_evidence, decode as decode_evidence, display_fields, encode as encode_evidence

SAFE_RETRY_TOOLS = {
    "get_invoice", "search_leads", "search_vendors", "summarize_approvals", "query_crm", "query_billing",
    "query_marketing", "query_webinars", "query_inbox", "answer_question", "respond",
}


def start_task(app, task_id):
    """Plan (unless the task already has a plan, e.g. a workflow run) and execute."""
    _spawn(app, task_id, "plan")


def begin_task(app, task_id, actor, text):
    """Record that the task was created, then plan it, all in the background, so the request that created it can answer at once
    (each database query can cost a network round trip, and the person is waiting on that answer)."""
    def go():
        try:
            db = connect(app.config["DATABASE_PATH"])
            try:
                audit.log(db, actor, "Nexus", "Task created", text[:80], "Success", text[:200], "send", task_id, "system")
            finally:
                db.close()
        except Exception:
            app.logger.exception("Could not record the creation of %s", task_id)
        _run(app, task_id, "plan")
    threading.Thread(target=go, daemon=True, name=f"task-{task_id}").start()


def recover_orphans(app, started_at):
    """A restart (deploy, crash, dev reload) kills the background threads that were running tasks, which would leave them 'In Progress' forever.
    At startup, take every such task that nothing in this process has touched: one still being planned is planned again; one part-way
    through is marked Failed with what finished kept, so it can be retried from the failed step. Claiming a task is atomic, so two processes can't both do it."""
    db = connect(app.config["DATABASE_PATH"])
    try:
        for t in db.execute("SELECT id, plan_json, updated_at FROM tasks WHERE status = 'In Progress' AND updated_at < ?", (started_at,)).fetchall():
            claimed = db.execute("UPDATE tasks SET updated_at = ? WHERE id = ? AND status = 'In Progress' AND updated_at = ?", (now_iso(), t["id"], t["updated_at"])).rowcount
            db.commit()
            if not claimed:
                continue
            if t["plan_json"] is None:
                start_task(app, t["id"])
            else:
                _fail(db, t["id"], "The server restarted while this task was running. Steps that finished were kept; retry it to continue from the failed step.")
    except Exception:
        app.logger.exception("Could not recover interrupted tasks")
    finally:
        db.close()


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
                if not _plan(db, app, task_id):
                    return
            if _task(db, task_id)["status"] == "Awaiting review":
                return                      # a person looks at the plan first and starts it from the Command Center
            _execute(db, app, task_id, 0)
        elif mode == "exec":
            _execute(db, app, task_id, 0)
        elif mode == "retry":
            _execute(db, app, task_id, start, recover_running=True)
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


def _say(db, task_id, content, evidence=None):
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at, evidence_json) VALUES (?,?,?,?,?)",
               (task_id, "agent", content, now_iso(), encode_evidence(evidence or [])))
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
    action_rows = db.execute("SELECT a.* FROM agent_actions a WHERE a.task_id = ? AND a.plan_hash = ? "
                             "AND NOT EXISTS (SELECT 1 FROM task_steps s WHERE s.task_id=a.task_id AND s.plan_index=a.step_index AND s.state='skipped')",
                             (task_id, task["plan_hash"])).fetchall() if task["plan_hash"] else []
    done = control.report_text(control.executions(db, task_id, task["plan_hash"]), action_rows) if task["plan_hash"] else ""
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
    replies = db.execute("SELECT role, content FROM task_messages WHERE task_id = ? AND role = 'user' ORDER BY id", (task_id,)).fetchall()
    transcript = "\n".join(f"User: {r['content']}" for r in replies)
    plan, source = make_plan(transcript or task["request"], _history(db, task))
    missing = _missing_inputs(db, plan)
    if missing:
        _await_input(db, task_id, missing)
        return False
    install_plan(db, task_id, plan, source)
    return True


_REQUIRED = {
    "get_invoice": ("invoice_id",), "issue_refund": ("invoice_id", "amount"),
    "create_invoice": ("customer", "amount"), "send_discount_offer": ("customer", "discount_pct"),
    "create_event": ("title", "when"), "create_team_task": ("title",),
    "create_contact": ("name",), "create_campaign_draft": ("query",),
    "create_webinar_draft": ("query",),
}


def _missing_inputs(db, plan):
    missing = []
    for step in plan["steps"]:
        tool, args = step["tool"], step["args"]
        absent = [key for key in _REQUIRED.get(tool, ()) if args.get(key) in (None, "", 0)]
        if tool in ("issue_refund", "create_invoice") and args.get("amount") is not None and args["amount"] <= 0:
            absent.append("a positive amount")
        if tool == "send_discount_offer" and args.get("discount_pct") is not None and not 0 < args["discount_pct"] <= 100:
            absent.append("a discount percentage greater than 0 and at most 100")
        if tool in ("get_invoice", "issue_refund"):
            number = str(args.get("invoice_id") or "").upper()
            if number and not db.execute("SELECT 1 FROM customer_invoices WHERE number = ?", (number,)).fetchone():
                absent.append("an invoice recorded in workspace billing")
        if tool in ("create_invoice", "send_discount_offer") and args.get("customer"):
            term = str(args["customer"]).strip()
            matches = db.execute("SELECT id FROM contacts WHERE name = ? COLLATE NOCASE OR company = ? COLLATE NOCASE", (term, term)).fetchall()
            if len(matches) != 1:
                absent.append("one exact, unambiguous CRM customer match")
        if absent:
            missing.append(f"{step['name']}: " + ", ".join(dict.fromkeys(absent)))
    return missing


def _await_input(db, task_id, missing):
    task = _task(db, task_id)
    agent = _agent_of(task)
    db.execute("UPDATE tasks SET status = 'Awaiting input', plan_json = NULL, ctx_json = NULL, updated_at = ? WHERE id = ?", (now_iso(), task_id))
    db.commit()
    _say(db, task_id, "**Awaiting input**\nI have not made any changes. Please provide or clarify: " + "; ".join(missing) + ".")
    _audit(db, task_id, agent, agent, "Requested clarification", task["name"], "Awaiting input", "; ".join(missing), "help", "action")
    if not plan.get("workflow_id"):
        version, h = control.save_version(db, task_id, plan, task["created_by"], "planned")
        control.initialize_actions(db, task_id, plan, version, h)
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
        key = None if plan.get("workflow_id") else control.action_id(task_id, control.plan_hash(plan), i)
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, action_id, state, name, detail) VALUES (?,?,?,?,?,?,?)",
                   (task_id, i, i, key, "pending", s["name"], s["detail"]))
    db.commit()

    n = len(plan["steps"])
    if intro:
        _say(db, task_id, intro)
    elif not _chat_only(plan):
        steps = "\n".join(f"{i}. {s['name']}" for i, s in enumerate(plan["steps"], 1))
        guessed = str(source).startswith("rule-based fallback")      # the model didn't answer, so simple keyword rules read the request
        warning = "\n\n**Heads up:** the AI model didn’t answer, so I read your request with simple rules. Check this plan matches what you asked before approving anything." if guessed else ""
        _say(db, task_id, f"I’ve assigned this to the **{agent}** and planned {n} "
                          f"step{'s' if n != 1 else ''}:\n{steps}\nSensitive actions will pause for your approval.{warning}")
    _audit(db, task_id, agent, agent, "Plan created", plan["title"], "Success", f"{n} step{'s' if n != 1 else ''} · planned by {source}", "spark")
    for note in plan.get("notes", []):
        _audit(db, task_id, "Policy", agent, "Plan adjusted", plan["title"], "Review", note, "shield")


def _chat_only(plan):
    return all(s["tool"] in CHAT_TOOLS or s["tool"] in READ_TOOLS for s in plan["steps"])   # answering, not acting: the answer is the output


def _execute(db, app, task_id, start, recover_running=False):
    task = _task(db, task_id)
    agent = _agent_of(task)
    plan = json.loads(task["plan_json"])
    ctx = json.loads(task["ctx_json"] or "{}")
    ctx.setdefault("approved", [])
    ctx["task_id"] = task_id   # lets tools record what they did against CRM contacts
    ctx["agent"] = agent
    ctx["request_text"] = task["request"]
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

        action_key = control.action_id(task_id, h, i) if governed else None
        if action_key:
            ctx["action_id"] = action_key
            prior = db.execute("SELECT * FROM agent_actions WHERE action_id = ?", (action_key,)).fetchone()
            step_row = db.execute("SELECT id, attempt FROM task_steps WHERE task_id = ? AND plan_index = ? ORDER BY id DESC LIMIT 1", (task_id, i)).fetchone()
            if prior and prior["status"] == "succeeded":
                db.execute("UPDATE task_steps SET state='done', detail=?, at=?, finished_at=? WHERE id=?",
                           (prior["result"] or prior["detail"], now_iso(), prior["finished_at"] or now_iso(), step_row["id"]))
                db.commit()
                continue
            if prior and prior["status"] == "running":
                if not recover_running:
                    return  # another executor owns the atomic action claim
                vstatus, vdetail = control.verify(db, s["tool"], s.get("args", {}), ctx, task_id)
                if vstatus == "verified":
                    result = prior["result"] or "Recovered the saved result from the prior attempt."
                    control.finish_action(db, action_key, "succeeded", vstatus, vdetail, result)
                    control.record(db, task, plan, version, h, i, "completed", vstatus, f"Recovered after interruption: {vdetail}", result, None, authorised, prior["started_at"] or now_iso(), action_key)
                    db.execute("UPDATE task_steps SET state='done', detail=?, at=?, finished_at=? WHERE id=?",
                               (result + f" ✓ Verified: {vdetail}", now_iso(), now_iso(), step_row["id"]))
                    _audit(db, task_id, agent, agent, "Recovered verified action", s["name"], "Success", f"Attempt {prior['attempts']} · existing saved record verified · {vdetail}", _tool(s["tool"]).icon, audit.tool_category(s["tool"]))
                    _save_ctx(db, task_id, ctx)
                    continue
                action_state = "failed" if vstatus == "failed" else "unverified"
                detail = (f"The saved result does not match the plan. {vdetail}" if vstatus == "failed" else
                          f"Execution was interrupted and its outcome is uncertain. {vdetail or 'The expected saved record could not be confirmed.'}")
                control.finish_action(db, action_key, action_state, vstatus, detail, prior["result"])
                control.record(db, task, plan, version, h, i, action_state, vstatus, detail, prior["result"], None, authorised, prior["started_at"] or now_iso(), action_key)
                db.execute("UPDATE task_steps SET state=?, detail=?, at=?, finished_at=?, retry_safe=0 WHERE id=?",
                           (action_state, detail, now_iso(), now_iso(), step_row["id"]))
                _save_ctx(db, task_id, ctx)
                return _fail(db, task_id, f"“{s['name']}” needs review. {detail}", (s["name"], step_row["attempt"]))
            if prior and prior["status"] == "unverified":
                detail = prior["detail"] or "The prior attempt could not be verified; it was not repeated."
                db.execute("UPDATE task_steps SET state='unverified', detail=?, at=?, finished_at=?, retry_safe=0 WHERE id=?",
                           (detail, now_iso(), now_iso(), step_row["id"]))
                db.commit()
                return _fail(db, task_id, f"“{s['name']}” needs review. {detail}", (s["name"], step_row["attempt"]))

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
        action_attempt = row["attempt"]
        if action_key:
            claim = control.claim_action(db, action_key, task_id, version, h, i, s, retry_safe=s["tool"] in SAFE_RETRY_TOOLS)
            if claim["state"] == "succeeded":
                existing = claim["row"]
                db.execute("UPDATE task_steps SET state='done', detail=?, at=?, finished_at=? WHERE id=?",
                           (existing["result"] or existing["detail"], now_iso(), existing["finished_at"] or now_iso(), row["id"]))
                db.commit()
                continue
            if claim["state"] != "claimed":
                if claim["state"] == "running":
                    return
                failed_row = claim.get("row")
                detail = failed_row["detail"] if failed_row else ""
                message = detail or f"This action is {claim['state']} and cannot be repeated safely."
                db.execute("UPDATE task_steps SET state=?, detail=?, at=?, finished_at=? WHERE id=?",
                           ("unverified" if claim["state"] == "unverified" else "failed", message, now_iso(), now_iso(), row["id"]))
                db.commit()
                return _fail(db, task_id, message, (s["name"], row["attempt"]))
            action_attempt = claim["attempt"]
            control.record(db, task, plan, version, h, i, "running", "not_applicable", f"Attempt {action_attempt} claimed for execution.", "", None, authorised, started, action_key)
        time.sleep(app.config["STEP_DELAY"])

        try:
            with app.app_context():
                result = _tool(s["tool"]).fn(s["args"], ctx, db)
        except Exception as e:
            message = getattr(e, "description", None) or str(e)   # an HTTPException's `str` includes "402 Payment Required:"
            finished = now_iso()
            state = "unverified" if governed and control.kind_of(s["tool"]) == "write" else "failed"
            if governed:
                control.finish_action(db, action_key, state, "unverified" if state == "unverified" else "not_applicable", message)
                control.record(db, task, plan, version, h, i, state, "unverified" if state == "unverified" else "not_applicable", message, "", None, authorised, started, action_key)
            db.execute("UPDATE task_steps SET state = ?, detail = ?, at = ?, finished_at = ?, retry_safe = ? WHERE id = ?",
                       (state, message, finished, finished, int(state == "failed" and s["tool"] in SAFE_RETRY_TOOLS), row["id"]))
            _save_ctx(db, task_id, ctx)
            return _fail(db, task_id, f"“{s['name']}” failed: {message}", (s["name"], row["attempt"]))

        finished = now_iso()
        evidence = _step_evidence(db, s["tool"], s["args"], ctx)
        trace, outcome, note = "", "Success", ""
        _save_ctx(db, task_id, ctx)  # preserve tool outputs before verification so a resumed step has its dependencies
        if governed:      # read the saved records back before claiming success
            vstatus, vdetail = control.verify(db, s["tool"], s["args"], ctx, task_id)
            apr = db.execute("SELECT id FROM approvals WHERE task_id = ? AND step_index = ? AND status = 'approved' ORDER BY requested_at DESC LIMIT 1", (task_id, i)).fetchone()
            must_verify = control.kind_of(s["tool"]) == "write"
            if must_verify and vstatus != "verified":
                detail = vdetail or "No postcondition verifier is defined for this write action."
                control.finish_action(db, action_key, "unverified", vstatus, detail, result)
                control.record(db, task, plan, version, h, i, "unverified", vstatus, detail, result, apr["id"] if apr else None, authorised, started, action_key)
                db.execute("UPDATE task_steps SET state='unverified', detail=?, at=?, finished_at=?, retry_safe=0 WHERE id=?",
                           (f"{result} ⚠ Not verified: {detail}", finished, finished, row["id"]))
                _audit(db, task_id, agent, agent, s["name"], task["name"], "Unverified", f"Attempt {action_attempt} · the write ran, but was not reported successful: {detail}", _tool(s["tool"]).icon, audit.tool_category(s["tool"]))
                return _fail(db, task_id, f"“{s['name']}” ran, but its saved result could not be verified. {detail}", (s["name"], row["attempt"]))
            action_status = "failed" if vstatus == "failed" else "succeeded"
            execution_status = "failed" if vstatus == "failed" else "completed"
            control.finish_action(db, action_key, action_status, vstatus, vdetail, result)
            control.record(db, task, plan, version, h, i, execution_status, vstatus, vdetail, result, apr["id"] if apr else None, authorised, started, action_key)
            trace = f" · plan v{version} #{h[:8]}" + (f" · approved as {apr['id']}" if apr else "") + (f" · {vstatus.replace('_', ' ')}" if vstatus != "not_applicable" else "")
            if vstatus == "failed":
                db.execute("UPDATE task_steps SET state = 'failed', detail = ?, at = ?, finished_at = ?, retry_safe = 0, evidence_json = ? WHERE id = ?",
                  
                           (f"{result} The saved record does not match: {vdetail}", finished, finished, encode_evidence(evidence), row["id"]))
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
    task = _task(db, task_id)
    if task and not task["workflow_id"] and task["plan_hash"]:
        unresolved = db.execute(
            "SELECT a.step_index, a.status, a.detail FROM agent_actions a "
            "WHERE a.task_id = ? AND a.plan_hash = ? AND a.status != 'succeeded' "
            "AND NOT EXISTS (SELECT 1 FROM task_steps s WHERE s.task_id=a.task_id AND s.plan_index=a.step_index AND s.state='skipped') LIMIT 1",
            (task_id, task["plan_hash"]),
        ).fetchone()
        if unresolved:
            return _fail(db, task_id, f"Step {unresolved['step_index'] + 1} is {unresolved['status']} and has no verified result. {unresolved['detail']}")
    done = db.execute("SELECT plan_index, name, detail, evidence_json FROM task_steps WHERE task_id = ? AND state = 'done' AND plan_index IS NOT NULL ORDER BY position",
                      (task_id,)).fetchall()
    evidence = clean_evidence([item for r in done for item in decode_evidence(r["evidence_json"])])
    if _chat_only(plan):  # a conversation: the answer itself is the output
        output = "\n".join(r["detail"] for r in done if r["detail"])
        reply = output
    else:
        current_hash = db.execute("SELECT plan_hash FROM tasks WHERE id = ?", (task_id,)).fetchone()[0]
        rows = control.executions(db, task_id, current_hash)
        action_rows = db.execute("SELECT a.* FROM agent_actions a WHERE a.task_id = ? AND a.plan_hash = ? "
                                 "AND NOT EXISTS (SELECT 1 FROM task_steps s WHERE s.task_id=a.task_id AND s.plan_index=a.step_index AND s.state='skipped')",
                                 (task_id, current_hash)).fetchall()
        report = control.report(rows, action_rows)
        grouped = control.report_text(rows, action_rows)
        reported_steps = {x["step"] for category in ("completed", "successful", "unverified", "failed", "incomplete") for x in report[category]}
        others = [r for r in done if r["plan_index"] not in reported_steps]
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
    _say(db, task_id, reply, evidence)


def _step_evidence(db, tool, args, ctx):
    explicit = clean_evidence(ctx.pop("step_evidence", []))
    if explicit:
        return explicit
    if tool in ("query_crm", "search_leads"):
        records = ctx.get("found_contacts", []) or ctx.get("leads", [])
        ids = [int(r["id"]) for r in records if str(r.get("id", "")).isdigit()][:100]
        if not ids: return []
        rows = db.execute(f"SELECT id, name, company, stage, owner, email, last_contacted_at FROM contacts WHERE id IN ({','.join('?' * len(ids))}) ORDER BY id", ids).fetchall()
        return [display_fields("crm_contact", r["id"], f"{r['name']} · {r['company']}",
                               {k: r[k] for k in ("stage", "owner", "email", "last_contacted_at")}) for r in rows]
    if tool == "create_contact" and ctx.get("contact_id"):
        row = db.execute("SELECT id, name, company, email, phone, stage FROM contacts WHERE id = ?", (ctx["contact_id"],)).fetchone()
        if row: return [display_fields("crm_contact", row["id"], f"{row['name']} · {row['company']}", {k: row[k] for k in ("email", "phone", "stage")})]
    if tool == "send_discount_offer" and args.get("customer"):
        term = str(args["customer"]).strip()
        rows = db.execute("SELECT id, name, company, stage, annual_price FROM contacts WHERE name = ? COLLATE NOCASE OR company = ? COLLATE NOCASE", (term, term)).fetchall()
        return [display_fields("crm_contact", r["id"], f"{r['name']} · {r['company']}", {"stage": r["stage"], "annualPrice": r["annual_price"]}) for r in rows]
    if tool == "create_invoice" and ctx.get("created_invoice"):
        row = db.execute("SELECT id, number, customer, amount_cents, status FROM customer_invoices WHERE number = ?", (ctx["created_invoice"]["id"],)).fetchone()
        if row: return [display_fields("billing_invoice", row["id"], row["number"], {"customer": row["customer"], "amount": row["amount_cents"] / 100, "status": row["status"]})]
    if tool == "create_team_task" and ctx.get("team_task_id"):
        row = db.execute("SELECT id, title, description, priority, due_at, status FROM team_tasks WHERE id = ?", (ctx["team_task_id"],)).fetchone()
        if row: return [display_fields("team_task", row["id"], row["title"], {k: row[k] for k in ("description", "priority", "due_at", "status")})]
    if tool in ("get_invoice", "query_billing", "issue_refund"):
        number = args.get("invoice_id") or ctx.get("invoice", {}).get("id")
        term = str(args.get("query") or "").strip()
        sql = "SELECT id, number, customer, amount_cents, status, created_at FROM customer_invoices"
        if number:
            rows = db.execute(sql + " WHERE number = ?", (number,)).fetchall()
        elif tool == "query_billing" and term:
            rows = db.execute(sql + " WHERE customer LIKE ? OR number LIKE ? ORDER BY id DESC", (f"%{term}%", f"%{term}%")).fetchall()
        else:
            rows = db.execute(sql + " ORDER BY id DESC LIMIT 20").fetchall()
        evidence = [display_fields("billing_invoice", r["id"], r["number"], {"customer": r["customer"], "amount": r["amount_cents"] / 100, "status": r["status"], "createdAt": r["created_at"]}) for r in rows]
        if tool == "query_billing":
            from .. import billing
            state = billing.state(db)
            evidence.append(display_fields("billing_account", "workspace-subscription", "Workspace billing account",
                                           {"plan": billing.PLANS[state["plan"]]["name"], "status": state["status"], "periodEnd": state["periodEnd"]}))
            own = db.execute("SELECT id, number, amount_cents, status FROM invoices ORDER BY id DESC LIMIT 3").fetchall()
            evidence.extend(display_fields("subscription_invoice", r["id"], r["number"], {"amount": r["amount_cents"] / 100, "status": r["status"]}) for r in own)
        return evidence
    specs = {
        "query_marketing": ("SELECT id, name, goal, status FROM campaigns ORDER BY id DESC LIMIT 20", "campaign", "name", {"goal": "goal", "status": "status"}),
        "query_webinars": ("SELECT id, title, status, start_at, capacity FROM webinars ORDER BY id DESC LIMIT 20", "webinar", "title", {"status": "status", "startAt": "start_at", "capacity": "capacity"}),
        "query_inbox": ("SELECT id, customer_name, channel, status, priority, intent, last_message_at FROM conversations WHERE status != 'resolved' ORDER BY id DESC LIMIT 20", "inbox_conversation", "customer_name", {"channel": "channel", "status": "status", "priority": "priority", "intent": "intent", "lastMessageAt": "last_message_at"}),
        "summarize_approvals": ("SELECT id, risk, amount, description FROM approvals WHERE status = 'pending' ORDER BY requested_at", "approval", "id", {"risk": "risk", "amount": "amount", "description": "description"}),
    }
    if tool in specs:
        sql, typ, label, fields = specs[tool]
        found_key = {"query_marketing": "found_campaigns", "query_webinars": "found_webinars", "query_inbox": "found_conversations"}.get(tool)
        ids = [int(r["id"]) for r in ctx.get(found_key, []) if str(r.get("id", "")).isdigit()] if found_key else []
        if ids:
            base = sql.split(" ORDER BY", 1)[0]
            joiner = " AND " if " WHERE " in base.upper() else " WHERE "
            rows = db.execute(f"{base}{joiner}id IN ({','.join('?' * len(ids))})", ids).fetchall()
        else:
            rows = db.execute(sql).fetchall() if not found_key else []
        return [display_fields(typ, r["id"], r[label], {out: r[src] for out, src in fields.items()}) for r in rows]
    if tool == "create_campaign_draft" and ctx.get("campaign_id"):
        row = db.execute("SELECT id, name, goal FROM campaigns WHERE id = ?", (ctx["campaign_id"],)).fetchone()
        if row: return [display_fields("campaign", row["id"], row["name"], {"goal": row["goal"]})]
    if tool == "create_webinar_draft" and ctx.get("webinar_id"):
        row = db.execute("SELECT id, title, description FROM webinars WHERE id = ?", (ctx["webinar_id"],)).fetchone()
        if row: return [display_fields("webinar", row["id"], row["title"], {"description": row["description"]})]
    return []


def retry_task(app, task_id, by):
    """Resume at a failed step, or reconcile a stale running action before deciding to repeat it."""
    db = connect(app.config["DATABASE_PATH"])
    start = None
    attempt = None
    try:
        task = _task(db, task_id)
        if task is None:
            raise LookupError("Task not found")
        if task["status"] not in ("Failed", "In Progress"):
            raise ValueError("Only a failed or interrupted task can be recovered.")
        if task["workflow_id"]:
            raise ValueError("Workflow runs use their workflow retry controls.")
        if not task["plan_json"]:
            raise ValueError("This task has no saved plan to resume.")
        failed = db.execute("SELECT s.* FROM task_steps s WHERE s.task_id = ? AND s.plan_index IS NOT NULL "
                            "AND s.id = (SELECT MAX(n.id) FROM task_steps n WHERE n.task_id=s.task_id AND n.plan_index=s.plan_index) "
                            "AND s.state IN ('failed','unverified','live','pending') ORDER BY s.plan_index LIMIT 1", (task_id,)).fetchone()
        if failed is None:
            raise ValueError("There is no incomplete plan step to recover.")
        plan = json.loads(task["plan_json"])
        start = failed["plan_index"]
        step = plan["steps"][start]
        if failed["state"] == "unverified":
            raise ValueError("The previous attempt has an uncertain outcome. Reconcile its saved record before starting a new task; it will not be repeated automatically.")
        if failed["state"] in ("live", "pending"):
            action = db.execute("SELECT * FROM agent_actions WHERE action_id = ?", (failed["action_id"],)).fetchone() if failed["action_id"] else None
            expected = "running" if failed["state"] == "live" else "pending"
            if task["status"] != "In Progress" or not action or action["status"] != expected or not control.action_stale(action):
                raise ValueError("This action is still running or has no recoverable execution record.")
        elif not failed["retry_safe"] and step["tool"] not in SAFE_RETRY_TOOLS:
            raise ValueError("This step may have changed business data. Review its trace, then start a fresh task if another attempt is appropriate.")
        now = now_iso()
        if task["status"] == "Failed" and not db.execute("UPDATE tasks SET status = 'In Progress', updated_at = ? WHERE id = ? AND status = 'Failed'", (now, task_id)).rowcount:
            raise ValueError("The task changed state. Refresh and try again.")
        attempt = failed["attempt"] + 1
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, action_id, state, name, detail, attempt) VALUES (?,?,?,?,?,?,?,?)",
                   (task_id, failed["position"], start, failed["action_id"], "pending", failed["name"], f"Recovery attempt {attempt}", attempt))
        db.commit()
        label = "reconciling" if failed["state"] == "live" else "resuming" if failed["state"] == "pending" else "retrying"
        _say(db, task_id, f"**{label.capitalize()} step {start + 1}** · {failed['name']} (attempt {attempt}). Earlier completed steps were left as-is.")
        _audit(db, task_id, by, _agent_of(task), "Task step recovery started", failed["name"], "Started", f"Attempt {attempt} · {label} from the incomplete step", "refresh", "action")
    finally:
        db.close()
    _spawn(app, task_id, "retry", start=start)
    return {"ok": True, "attempt": attempt, "step": start}
