"""Human decisions on paused actions."""
from .. import audit, events, marketing
from ..ai.agent import resume_task
from ..timefmt import now_iso


class ApprovalError(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


def decide(db, app, approval_id, approve, decided_by, note="", plan_hash=None):
    """Record the decision exactly once, audit it, and let the paused task continue (or stop)."""
    approval = db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if approval is None:
        raise ApprovalError("Approval not found", 404)

    # An approval covers one exact plan version. If the plan moved on, or the reviewer looked at a different version, nothing is decided.
    if approval["task_id"] and approval["plan_hash"] and approval["status"] == "pending":
        current = db.execute("SELECT plan_hash FROM tasks WHERE id = ?", (approval["task_id"],)).fetchone()
        if current and current["plan_hash"] != approval["plan_hash"]:
            db.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = 'System', decision_note = 'The plan changed after this approval was requested' WHERE id = ? AND status = 'pending'", (now_iso(), approval_id))
            db.commit()
            raise ApprovalError("The plan changed after this approval was requested, so it no longer applies. Review the updated plan, which will ask again if needed.", 409)
        if plan_hash and plan_hash != approval["plan_hash"]:
            raise ApprovalError("You are looking at a different version of the plan than this request covers. Refresh and review it again.", 409)

    # Atomic: only one caller can flip pending -> decided, so a double click can't run the task twice.
    status = "approved" if approve else "rejected"
    changed = db.execute(
        "UPDATE approvals SET status = ?, decided_at = ?, decided_by = ?, decision_note = ? WHERE id = ? AND status = 'pending'",
        (status, now_iso(), decided_by, note, approval_id),
    ).rowcount
    if not changed:
        raise ApprovalError(f"This request was already {approval['status']}.", 409)

    task = db.execute("SELECT name FROM tasks WHERE id = ?", (approval["task_id"],)).fetchone() if approval["task_id"] else None
    if approval["campaign_id"]:
        task = db.execute("SELECT name FROM campaigns WHERE id = ?", (approval["campaign_id"],)).fetchone()
    verdict = "Approved" if approve else "Rejected"
    detail = f"{verdict} by {decided_by}"
    if decided_by == approval["person"]:
        detail += " (self-approved: requester and reviewer are the same person)"
    if note:
        detail += f" · “{note}”"
    if approval["plan_hash"]:
        detail += f" · plan v{approval['plan_version']} #{approval['plan_hash'][:8]}"
    audit.log(db, decided_by, approval["agent"], f"Approval {status}", task["name"] if task else approval_id,
              "Success" if approve else "Rejected", detail, "shield", approval["task_id"], "approval")

    if approval["task_id"]:
        resume_task(app, approval["task_id"], approve, decided_by)
    if approval["run_id"]:
        from ..automation import engine
        engine.resume_after_approval(app, approval["run_id"], approve, decided_by, note)
    origin = db.execute("SELECT workflow_id, depth FROM workflow_runs WHERE id = ?", (approval["run_id"],)).fetchone() if approval["run_id"] else None
    events.emit(db, "approval.decided", {"approval_id": approval_id, "status": status, "agent": approval["agent"], "decided_by": decided_by,
                                         "description": approval["description"], "_origin": dict(origin) if origin else None})
    if approval["campaign_id"]:
        marketing.on_decision(db, approval["campaign_id"], approve, decided_by, note)
    return db.execute("SELECT * FROM approvals WHERE id = ?", (approval_id,)).fetchone()
