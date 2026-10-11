"""Runs automations: starts runs (by hand, webhook, schedule or event), executes their steps, and handles waiting.

A run is a row in `workflow_runs` plus a log in `workflow_run_steps`. Everything needed to continue is in the database, so a run that is
waiting (a delay, a retry, an approval) is just a row with a wake-up time: nothing is held in memory, and a restart loses nothing.
Several processes may run this at once (the dev reloader starts two); every transition is a conditional UPDATE, so each is done once.
"""
import contextvars
import json
import re
import threading
import time
from datetime import datetime, timedelta
from html import escape

from flask import current_app

from .. import audit, billing, connectors, events, notify, settings
from ..db import connect
from ..security.permissions import check
from ..timefmt import ago, day_label, now_iso
from . import catalog, definition
from .catalog import StepError, StopRun, Transient

MAX_DEPTH = 3                 # an automation started by an automation started by an automation...
MAX_RUNS_PER_MINUTE = 30      # per workflow, for event triggers: a runaway loop stops itself
TERMINAL = ("completed", "failed", "cancelled", "rejected")
_origin = contextvars.ContextVar("workflow_origin", default=None)    # (workflow id, depth) of the run executing on this thread


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _now():
    return datetime.now()


# --- starting runs ---------------------------------------------------------------------------------

def clean_payload(obj):
    """What a person or a webhook sends in as the trigger data: a small JSON object."""
    if obj is None:
        return {}
    if not isinstance(obj, dict):
        raise definition.DefinitionError("The trigger data must be a JSON object.")

    def walk(v, depth):
        if depth > 3:
            raise definition.DefinitionError("The trigger data is nested too deeply.")
        if isinstance(v, dict):
            return {str(k)[:60]: walk(x, depth + 1) for k, x in list(v.items())[:50]}
        if isinstance(v, list):
            return [walk(x, depth + 1) for x in v[:50]]
        if v is None or isinstance(v, (bool, int, float)):
            return v
        return str(v)[:2000]
    out = walk(obj, 0)
    if len(json.dumps(out)) > 8000:
        raise definition.DefinitionError("The trigger data is too large (8 KB at most).")
    return out


def _definition(wf):
    return json.loads(wf["nodes_json"])


def start_run(app, db, wf, trigger_type, payload, user, label="", depth=0):
    """Create a run and dispatch it. Returns the run id."""
    d = _definition(wf)
    program = definition.compile_program(d["steps"])
    now = now_iso()
    cur = db.execute(
        "INSERT INTO workflow_runs (workflow_id, workflow_name, status, trigger_type, trigger_label, trigger_json, ctx_json, program_json, settings_json, depth, created_by, started_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (wf["id"], wf["name"], "queued", trigger_type, label[:120], json.dumps(payload), "{}", json.dumps(program), json.dumps(d["settings"]), depth, user, now))
    run_id = cur.lastrowid
    ctx = {"trigger": payload, "steps": {}, "run": {"id": run_id, "workflow": wf["name"], "workflow_id": wf["id"], "started": now}, "approved_pcs": []}
    db.execute("UPDATE workflow_runs SET ctx_json = ? WHERE id = ?", (json.dumps(ctx), run_id))
    db.commit()
    audit.log(db, user, "Workflows", "Automation started", wf["name"], "Success", f"{trigger_type}" + (f" · {label}" if label else ""), "bolt", None, "system")
    dispatch(app, run_id)
    return run_id


def dispatch(app, run_id):
    if app.config.get("WORKFLOW_SYNC"):
        advance(app, run_id)
    else:
        threading.Thread(target=advance, args=(app, run_id), daemon=True, name=f"workflow-run-{run_id}").start()


def _quota_ok(app, db, wf):
    """Runs started by a schedule or an event can't be refused with an error, so a full plan skips them and tells someone."""
    if not app.config.get("BILLING_ENFORCE", True):
        return True
    try:
        with app.app_context():
            billing.check_quota(db, "tasks")
        return True
    except Exception as e:
        notify.create(db, f"Automation skipped: {wf['name']}", getattr(e, "description", None) or str(e), "warning", f"/billing")
        return False


def fire_event(app, db, name, payload):
    """An event happened somewhere in Nexus: start every Active automation that listens for it."""
    origin = payload.pop("_origin", None) or None
    if origin is None:
        cur = _origin.get()
        origin = {"workflow_id": cur[0], "depth": cur[1]} if cur else None
    depth = (origin["depth"] + 1) if origin else 0
    if depth > MAX_DEPTH:
        return
    for wf in db.execute("SELECT * FROM workflows WHERE status = 'Active' AND trigger_kind = 'event' AND trigger_event = ?", (name,)).fetchall():
        if origin and origin["workflow_id"] == wf["id"]:
            continue                                                        # an automation never triggers itself
        trig = _definition(wf)["trigger"]
        data = {k: ("" if v is None else v) for k, v in payload.items()}
        if not all(_rule_ok(r, {"trigger": data}) for r in trig.get("filters", [])):
            continue
        recent = db.execute("SELECT COUNT(*) FROM workflow_runs WHERE workflow_id = ? AND started_at >= ?", (wf["id"], _iso(_now() - timedelta(minutes=1)))).fetchone()[0]
        if recent >= MAX_RUNS_PER_MINUTE:
            continue
        if not _quota_ok(app, db, wf):
            continue
        start_run(app, db, wf, "event", data, "Event", definition.describe_trigger(trig), depth)


# --- evaluating --------------------------------------------------------------------------------------

def _rule_ok(rule, ctx):
    left = definition.render(rule["left"], ctx)
    if rule.get("failSafe") and str(left).strip() == "":
        return True                      # unknown: take the reviewed path
    return catalog.compare(left, rule["op"], definition.render(rule["right"], ctx))


def _classify(e):
    """(retryable, message)"""
    msg = getattr(e, "description", None) or str(e) or e.__class__.__name__
    if isinstance(e, Transient):
        return True, msg
    if isinstance(e, StepError) or isinstance(e, (ValueError, KeyError, TypeError)) or hasattr(e, "description") or hasattr(e, "status"):
        return False, msg
    return True, msg


# --- executing ---------------------------------------------------------------------------------------

def _log(db, run_id, step_id, name, kind, state, detail="", attempt=1, done=True):
    seq = (db.execute("SELECT COALESCE(MAX(seq), 0) FROM workflow_run_steps WHERE run_id = ?", (run_id,)).fetchone()[0]) + 1
    now = now_iso()
    cur = db.execute("INSERT INTO workflow_run_steps (run_id, seq, step_id, name, kind, state, detail, attempt, started_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (run_id, seq, step_id, name[:80], kind, state, detail[:1500], attempt, now, now if done else None))
    db.commit()
    return cur.lastrowid


def _close_waiting(db, run_id, state="done", detail=None):
    db.execute("UPDATE workflow_run_steps SET state = ?, detail = COALESCE(?, detail), finished_at = ? WHERE run_id = ? AND state = 'waiting'",
               (state, detail, now_iso(), run_id))
    db.commit()


def _save(db, run_id, pc, ctx, attempt=0):
    db.execute("UPDATE workflow_runs SET pc = ?, ctx_json = ?, attempt = ? WHERE id = ?", (pc, json.dumps(ctx, default=str), attempt, run_id))
    db.commit()


def _wait(db, run_id, pc, ctx, why, resume_at, attempt=0):
    db.execute("UPDATE workflow_runs SET status = 'waiting', waiting_for = ?, resume_at = ?, pc = ?, ctx_json = ?, attempt = ? WHERE id = ?",
               (why, resume_at, pc, json.dumps(ctx, default=str), attempt, run_id))
    db.commit()


def advance(app, run_id):
    db = connect(app.config["DATABASE_PATH"])
    try:
        if not db.execute("UPDATE workflow_runs SET status = 'running', waiting_for = '' WHERE id = ? AND status = 'queued'", (run_id,)).rowcount:
            return
        db.commit()
        run = db.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
        token = _origin.set((run["workflow_id"], run["depth"]))
        try:
            with app.app_context():
                _loop(db, app, run)
        finally:
            _origin.reset(token)
    except Exception as e:   # never leave a run spinning
        try:
            _fail(db, run_id, "the engine", f"Unexpected error: {e}")
        except Exception:
            pass
    finally:
        db.close()


def _loop(db, app, run):
    run_id = run["id"]
    program = json.loads(run["program_json"])
    ctx = json.loads(run["ctx_json"])
    settings_ = json.loads(run["settings_json"])
    pc, attempt = run["pc"], run["attempt"]
    _close_waiting(db, run_id)                     # a delay or approval that was waiting has now ended

    while pc < len(program):
        ins = program[pc]
        op = ins["op"]
        if op == "jump":
            pc = ins["to"]
            continue
        if op == "branch":
            met = all if ins["match"] == "all" else any
            result = met(_rule_ok(r, ctx) for r in ins["rules"])
            _log(db, run_id, ins["id"], ins["name"], "condition", "done", "Condition met: running the “then” steps" if result else "Condition not met: running the “else” steps")
            pc = pc + 1 if result else ins["else"]
            _save(db, run_id, pc, ctx)
            continue
        if op == "delay":
            minutes = ins["amount"] * definition.UNITS[ins["unit"]]
            until = _iso(_now() + timedelta(minutes=minutes))
            _log(db, run_id, ins["id"], ins["name"], "delay", "waiting", f"Waiting {ins['amount']} {ins['unit']}: continues {day_label(until)}", done=False)
            _wait(db, run_id, pc + 1, ctx, "delay", until)
            return
        if op == "approval":
            _log(db, run_id, ins["id"], ins["name"], "approval", "waiting", ins.get("note") or "Waiting for a manager's decision", done=False)
            _ask_approval(db, run, ins["name"], ins.get("note") or "A manager must approve before this automation continues.", "Medium", "Approval", ctx, pc + 1, False)
            return
        # an action
        act = catalog.ACTIONS[ins["action"]]
        params = {k: definition.render(v, ctx) for k, v in ins["params"].items()}
        if act.policy_tool and pc not in ctx.get("approved_pcs", []):
            args = {k: _as_number(v) for k, v in params.items()}
            policy_ctx = {"facts": {}, "input": {}}
            if ins["action"] == "email.send":
                policy_ctx["external_message"] = {"to": params.get("to"), "subject": params.get("subject"), "body": params.get("body")}
            elif ins["action"] == "inbox.reply":
                conv = db.execute("SELECT customer_name FROM conversations WHERE id = ?", (params.get("conversation"),)).fetchone()
                policy_ctx["external_message"] = {"to": conv["customer_name"] if conv else "the customer", "body": params.get("message")}
            decision = check(act.policy_tool, args, policy_ctx, settings.policy(db))
            if decision:
                _log(db, run_id, ins["id"], ins["name"], "action", "waiting", f"Needs approval: {decision.reason}", done=False)
                _ask_approval(db, run, ins["name"], decision.description, decision.risk, decision.amount, ctx, pc, True, decision.context)
                return
        try:
            need = act.connector if act.connector and connectors.is_off(db, act.connector) else None
            if need:
                raise Transient(connectors.off_message(need))
            out = act.handler(db, params, ctx)
        except StopRun as s:
            _log(db, run_id, ins["id"], ins["name"], "action", "done", f"Stopped: {s}")
            _finish(db, run, "completed", ctx, f"Stopped at “{ins['name']}”: {s}")
            return
        except Exception as e:
            retryable, msg = _classify(e)
            retry = ins.get("retry") or settings_["retry"]
            attempt += 1
            if retryable and attempt <= retry["max"]:
                wait = retry["backoffMinutes"] * (2 ** (attempt - 1))
                until = _iso(_now() + timedelta(minutes=wait))
                _log(db, run_id, ins["id"], ins["name"], "action", "retrying", f"Attempt {attempt} failed: {msg}. Trying again in {wait} min.", attempt)
                _wait(db, run_id, pc, ctx, "retry", until, attempt)
                return
            _log(db, run_id, ins["id"], ins["name"], "action", "failed", msg + (f" (after {attempt} attempt{'s' if attempt != 1 else ''})" if attempt > 1 else ""), attempt)
            if ins.get("onError") == "continue":
                ctx["steps"][ins["id"]] = {"error": msg}
                pc, attempt = pc + 1, 0
                _save(db, run_id, pc, ctx)
                continue
            _save(db, run_id, pc, ctx, attempt)
            _fail(db, run_id, ins["name"], msg)
            return
        ctx["steps"][ins["id"]] = {k: v for k, v in out.items() if k != "summary"}
        _log(db, run_id, ins["id"], ins["name"], "action", "done", out.get("summary", ""), attempt + 1)
        pc, attempt = pc + 1, 0
        _save(db, run_id, pc, ctx)
    _finish(db, run, "completed", ctx)


def _as_number(v):
    try:
        return float(str(v).replace(",", "").replace("$", ""))
    except ValueError:
        return v


def _finish(db, run, status, ctx, note=""):
    now = now_iso()
    db.execute("UPDATE workflow_runs SET status = ?, waiting_for = '', resume_at = NULL, finished_at = ?, ctx_json = ?, error = ? WHERE id = ?",
               (status, now, json.dumps(ctx, default=str), note if status != "completed" else "", run["id"]))
    db.commit()
    audit.log(db, run["created_by"], "Workflows", "Automation completed", run["workflow_name"], "Success", note or f"Run #{run['id']}", "check", None, "system")


def _fail(db, run_id, step, message):
    run = db.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None or run["status"] in TERMINAL:
        return
    db.execute("UPDATE workflow_runs SET status = 'failed', waiting_for = '', resume_at = NULL, finished_at = ?, error = ? WHERE id = ?",
               (now_iso(), f"“{step}” failed: {message}"[:600], run_id))
    db.commit()
    audit.log(db, run["created_by"], "Workflows", "Automation failed", run["workflow_name"], "Failed", f"“{step}”: {message}"[:400], "file", None, "system")
    cfg = json.loads(run["settings_json"])["notifyOnFailure"]
    link = f"/workflows?wf={run['workflow_id']}&run={run_id}"
    if cfg.get("inApp", True):
        notify.create(db, f"Automation failed: {run['workflow_name']}", f"Step “{step}” failed: {message}", "critical", link)
    if cfg.get("email"):       # a simulated email, recorded like any other
        db.execute("INSERT INTO workflow_emails (run_id, to_email, subject, body, sent_at) VALUES (?,?,?,?,?)",
                   (run_id, cfg["email"], f"Automation failed: {run['workflow_name']}", f"Step “{step}” failed: {message}\n\nOpen the run: {link}", now_iso()))
        db.commit()


# --- approvals ---------------------------------------------------------------------------------------

def _ask_approval(db, run, step_name, description, risk, amount, ctx, resume_pc, gate, context=""):
    number = (db.execute("SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) FROM approvals").fetchone()[0] or 1047) + 1
    person = run["created_by"]
    initials = "".join(w[0] for w in person.split()[:2]).upper() or "WF"
    trig = json.dumps(ctx.get("trigger", {}))[:300]
    db.execute("INSERT INTO approvals (id, task_id, person, initials, agent, description, amount, risk, context, requested_at, run_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
               (f"APR-{number}", None, person, initials, "Workflows", f"{description} <em>(automation “{escape(run['workflow_name'])}”, step “{escape(step_name)}”)</em>"
                if gate else f"Continue the automation <strong>{escape(run['workflow_name'])}</strong> past “{escape(step_name)}”. {escape(description)}",
                amount, risk, context or f"Run #{run['id']} started by {person}. Trigger data: {trig}", now_iso(), run["id"]))
    ctx["awaiting"] = {"pc": resume_pc, "gate": gate}
    db.execute("UPDATE workflow_runs SET status = 'waiting', waiting_for = 'approval', resume_at = NULL, pc = ?, ctx_json = ? WHERE id = ?",
               (resume_pc, json.dumps(ctx, default=str), run["id"]))
    db.commit()
    audit.log(db, person, "Workflows", "Requested approval", f"{run['workflow_name']} · {step_name}", "Pending", description[:200], "shield", None, "approval")


def resume_after_approval(app, run_id, approved, by, note=""):
    db = connect(app.config["DATABASE_PATH"])
    try:
        run = db.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None or run["status"] != "waiting" or run["waiting_for"] != "approval":
            return
        ctx = json.loads(run["ctx_json"])
        waiting = ctx.pop("awaiting", {"pc": run["pc"], "gate": False})
        if not approved:
            _close_waiting(db, run_id, "failed", f"Rejected by {by}" + (f": {note}" if note else ""))
            _finish(db, run, "rejected", ctx, f"Rejected by {by}")
            return
        _close_waiting(db, run_id, "done", f"Approved by {by}")
        if waiting["gate"]:
            ctx.setdefault("approved_pcs", []).append(waiting["pc"])
        else:
            ctx["reviewed"] = True
        db.execute("UPDATE workflow_runs SET status = 'queued', waiting_for = '', ctx_json = ?, pc = ? WHERE id = ? AND status = 'waiting'",
                   (json.dumps(ctx, default=str), waiting["pc"], run_id))
        db.commit()
    finally:
        db.close()
    dispatch(app, run_id)


# --- managing runs -------------------------------------------------------------------------------------

def cancel_run(db, run_id, by):
    run = db.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise LookupError("Run not found")
    if run["status"] not in ("queued", "waiting"):
        raise ValueError(f"A {run['status']} run can't be cancelled.")
    if not db.execute("UPDATE workflow_runs SET status = 'cancelled', waiting_for = '', resume_at = NULL, finished_at = ?, error = ? WHERE id = ? AND status IN ('queued', 'waiting')",
                      (now_iso(), f"Cancelled by {by}", run_id)).rowcount:
        raise ValueError("The run just changed state. Try again.")
    _close_waiting(db, run_id, "failed", f"Cancelled by {by}")
    db.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = ?, decision_note = 'Run cancelled' WHERE run_id = ? AND status = 'pending'", (now_iso(), by, run_id))
    db.commit()
    audit.log(db, by, "Workflows", "Automation cancelled", run["workflow_name"], "Success", f"Run #{run_id}", "file", None, "system")


def retry_run(app, db, run_id, by):
    """Run a failed run again from the step that failed."""
    run = db.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise LookupError("Run not found")
    if run["status"] != "failed":
        raise ValueError("Only a failed run can be retried.")
    if not db.execute("UPDATE workflow_runs SET status = 'queued', attempt = 0, error = '', finished_at = NULL WHERE id = ? AND status = 'failed'", (run_id,)).rowcount:
        raise ValueError("The run just changed state. Try again.")
    db.commit()
    audit.log(db, by, "Workflows", "Automation retried", run["workflow_name"], "Success", f"Run #{run_id} from the failed step", "refresh", None, "system")
    dispatch(app, run_id)


def cancel_all(db, workflow_id, by):
    n = 0
    for r in db.execute("SELECT id FROM workflow_runs WHERE workflow_id = ? AND status IN ('queued', 'waiting')", (workflow_id,)).fetchall():
        try:
            cancel_run(db, r["id"], by)
            n += 1
        except ValueError:
            pass
    return n


# --- schedules and wake-ups ------------------------------------------------------------------------------

def sync_triggers(db, workflow_id):
    """Keep the lookup columns in step with the saved definition and status (what event / schedule to watch for)."""
    wf = db.execute("SELECT * FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
    d = _definition(wf)
    if not isinstance(d, dict):
        return
    trig = d["trigger"]
    nxt = None
    if wf["status"] == "Active" and trig["type"] == "schedule":
        keep = wf["next_run_at"] if wf["next_run_at"] and wf["trigger_kind"] == "schedule" else None
        nxt = keep or _iso(definition.next_run(trig, _now()))
        if keep and definition.next_run(trig, _now()) < datetime.fromisoformat(keep):
            nxt = _iso(definition.next_run(trig, _now()))      # the schedule was changed to something sooner
    db.execute("UPDATE workflows SET trigger_kind = ?, trigger_event = ?, next_run_at = ? WHERE id = ?", (trig["type"], trig.get("event"), nxt, workflow_id))
    db.commit()


def tick(app, now=None):
    """Start schedules that are due and wake runs whose delay or retry time has come. Safe to call from anywhere, any number of times."""
    now = now or _now()
    stamp = _iso(now)
    db = connect(app.config["DATABASE_PATH"])
    started = resumed = 0
    try:
        for wf in db.execute("SELECT * FROM workflows WHERE status = 'Active' AND trigger_kind = 'schedule' AND next_run_at IS NOT NULL AND next_run_at <= ?", (stamp,)).fetchall():
            trig = _definition(wf)["trigger"]
            if db.execute("UPDATE workflows SET next_run_at = ? WHERE id = ? AND next_run_at = ?", (_iso(definition.next_run(trig, now)), wf["id"], wf["next_run_at"])).rowcount:
                db.commit()
                if _quota_ok(app, db, wf):
                    start_run(app, db, wf, "schedule", {"scheduled_for": wf["next_run_at"], "fired_at": stamp}, "Scheduler", definition.describe_trigger(trig))
                    started += 1
        for r in db.execute("SELECT id FROM workflow_runs WHERE status = 'waiting' AND waiting_for IN ('delay', 'retry') AND resume_at <= ?", (stamp,)).fetchall():
            if db.execute("UPDATE workflow_runs SET status = 'queued', waiting_for = '' WHERE id = ? AND status = 'waiting' AND waiting_for IN ('delay', 'retry') AND resume_at <= ?",
                          (r["id"], stamp)).rowcount:
                db.commit()
                dispatch(app, r["id"])
                resumed += 1
    finally:
        db.close()
    return {"started": started, "resumed": resumed}


def advance_clock(app, minutes):
    """Test control: move every pending wake-up and schedule `minutes` closer, then process what became due."""
    db = connect(app.config["DATABASE_PATH"])
    try:
        for r in db.execute("SELECT id, resume_at FROM workflow_runs WHERE status = 'waiting' AND resume_at IS NOT NULL").fetchall():
            db.execute("UPDATE workflow_runs SET resume_at = ? WHERE id = ?", (_iso(datetime.fromisoformat(r["resume_at"]) - timedelta(minutes=minutes)), r["id"]))
        for w in db.execute("SELECT id, next_run_at FROM workflows WHERE next_run_at IS NOT NULL").fetchall():
            db.execute("UPDATE workflows SET next_run_at = ? WHERE id = ?", (_iso(datetime.fromisoformat(w["next_run_at"]) - timedelta(minutes=minutes)), w["id"]))
        db.commit()
    finally:
        db.close()
    return tick(app)


def recover(app):
    """After a restart: runs that were mid-step go back in the queue."""
    db = connect(app.config["DATABASE_PATH"])
    try:
        db.execute("UPDATE workflow_runs SET status = 'queued' WHERE status = 'running'")
        db.commit()
        ids = [r["id"] for r in db.execute("SELECT id FROM workflow_runs WHERE status = 'queued'").fetchall()]
    finally:
        db.close()
    for i in ids:
        dispatch(app, i)


def start_scheduler(app, every=15):
    def loop():
        time.sleep(2)
        try:
            recover(app)
        except Exception:
            pass
        while True:
            try:
                tick(app)
            except Exception:
                pass
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="workflow-scheduler").start()


# --- serialising ------------------------------------------------------------------------------------------

def _duration(run):
    if not run["finished_at"]:
        return None
    return max(0, int((datetime.fromisoformat(run["finished_at"]) - datetime.fromisoformat(run["started_at"])).total_seconds()))


def serialize_run(r):
    return {"id": r["id"], "workflowId": r["workflow_id"], "workflowName": r["workflow_name"], "status": r["status"], "waitingFor": r["waiting_for"],
            "trigger": r["trigger_type"], "triggerLabel": r["trigger_label"], "started": day_label(r["started_at"]), "startedAgo": ago(r["started_at"]),
            "finished": day_label(r["finished_at"]) if r["finished_at"] else None, "durationSec": _duration(r), "error": r["error"],
            "resumeAt": day_label(r["resume_at"]) if r["resume_at"] else None, "createdBy": r["created_by"]}


def run_detail(db, run_id):
    r = db.execute("SELECT * FROM workflow_runs WHERE id = ?", (run_id,)).fetchone()
    if r is None:
        raise LookupError("Run not found")
    steps = db.execute("SELECT * FROM workflow_run_steps WHERE run_id = ? ORDER BY seq", (run_id,)).fetchall()
    approval = db.execute("SELECT id, status FROM approvals WHERE run_id = ? ORDER BY requested_at DESC LIMIT 1", (run_id,)).fetchone()
    ctx = json.loads(r["ctx_json"])
    return {**serialize_run(r), "payload": json.loads(r["trigger_json"]), "outputs": ctx.get("steps", {}),
            "approvalId": approval["id"] if approval and approval["status"] == "pending" else None,
            "steps": [{"id": s["id"], "stepId": s["step_id"], "name": s["name"], "kind": s["kind"], "state": s["state"], "detail": s["detail"], "attempt": s["attempt"],
                       "at": day_label(s["started_at"])} for s in steps]}
