"""Evidence-based detection and recovery actions for neglected CRM leads."""
import json
import re
from .db import IntegrityError
from datetime import datetime, timedelta

from . import audit
from .crm import PIPELINE
from .team import create_task
from .timefmt import now_iso

DEFAULT_STAGE_DAYS = {
    "New lead": 7,
    "Qualified": 14,
    "Demo scheduled": 10,
    "Proposal sent": 7,
    "Negotiation": 7,
}
DEFAULT_RULES = {"stageDays": DEFAULT_STAGE_DAYS, "highAfterDays": 14, "urgentAfterDays": 30}
OPEN_TASK_STATUSES = ("todo", "in_progress", "in_review")
STATE_STATUSES = ("reviewed", "dismissed", "resolved")
_SOURCE_LABELS = {"email": "CRM email", "inquiry": "CRM inquiry"}


class RecoveryError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _parse_time(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _rules(db):
    row = db.execute("SELECT * FROM forgotten_lead_rules WHERE id=1").fetchone()
    if row is None:
        db.execute(
            "INSERT INTO forgotten_lead_rules (id, stage_days_json, high_after_days, urgent_after_days, updated_by, updated_at) VALUES (1,?,?,?,?,?)",
            (json.dumps(DEFAULT_STAGE_DAYS), 14, 30, "System defaults", now_iso()),
        )
        db.commit()
        return dict(DEFAULT_RULES)
    try:
        stage_days = json.loads(row["stage_days_json"])
    except (TypeError, json.JSONDecodeError):
        stage_days = {}
    return {
        "stageDays": {stage: int(stage_days.get(stage, DEFAULT_STAGE_DAYS[stage])) for stage in PIPELINE},
        "highAfterDays": int(row["high_after_days"]),
        "urgentAfterDays": int(row["urgent_after_days"]),
        "updatedBy": row["updated_by"],
        "updatedAt": row["updated_at"],
    }


def get_rules(db):
    return _rules(db)


def update_rules(db, body, actor):
    current = _rules(db)
    raw_stage_days = body.get("stageDays", current["stageDays"])
    if not isinstance(raw_stage_days, dict):
        raise RecoveryError("Stage inactivity limits must be provided as an object.")
    stage_days = {}
    for stage in PIPELINE:
        value = raw_stage_days.get(stage, current["stageDays"][stage])
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
            raise RecoveryError(f"The inactivity limit for {stage} must be 1–365 days.")
        stage_days[stage] = value
    high = body.get("highAfterDays", current["highAfterDays"])
    urgent = body.get("urgentAfterDays", current["urgentAfterDays"])
    if any(isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365 for value in (high, urgent)):
        raise RecoveryError("Priority age thresholds must be whole days from 1 to 365.")
    if urgent <= high:
        raise RecoveryError("The urgent threshold must be greater than the high threshold.")
    now = now_iso()
    db.execute(
        "INSERT INTO forgotten_lead_rules (id, stage_days_json, high_after_days, urgent_after_days, updated_by, updated_at) VALUES (1,?,?,?,?,?) "
        "ON CONFLICT(id) DO UPDATE SET stage_days_json=excluded.stage_days_json, high_after_days=excluded.high_after_days, "
        "urgent_after_days=excluded.urgent_after_days, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
        (json.dumps(stage_days), high, urgent, actor, now),
    )
    db.commit()
    audit.log(db, actor, "Lead recovery", "Detection rules updated", "Forgotten lead detector", "Success",
              f"Stage inactivity limits: {stage_days}; high at {high} days; urgent at {urgent} days", "settings", None, "action")
    return get_rules(db)


def _evidence_maps(db):
    activity = {}
    for row in db.execute(
        "SELECT contact_id, kind, MAX(created_at) AS at FROM crm_activities "
        "WHERE kind IN ('email','inquiry') GROUP BY contact_id, kind"
    ):
        activity.setdefault(row["contact_id"], []).append((row["at"], _SOURCE_LABELS.get(row["kind"], "CRM activity")))
    for row in db.execute(
        "SELECT contact_id, MAX(last_message_at) AS at FROM conversations WHERE contact_id IS NOT NULL GROUP BY contact_id"
    ):
        activity.setdefault(row["contact_id"], []).append((row["at"], "linked inbox conversation"))
    open_conversations = {row["contact_id"]: row["n"] for row in db.execute(
        "SELECT contact_id, COUNT(*) AS n FROM conversations WHERE contact_id IS NOT NULL AND status != 'resolved' GROUP BY contact_id"
    )}

    tasks = db.execute(
        "SELECT t.id, t.title, t.description, t.status, t.due_at, t.assignee_id, t.contact_id, m.name AS assignee_name "
        "FROM team_tasks t LEFT JOIN team_members m ON m.id=t.assignee_id WHERE t.status IN (?,?,?) ORDER BY t.due_at, t.id",
        OPEN_TASK_STATUSES,
    ).fetchall()
    unique_names = {row["name"].casefold() for row in db.execute(
        "SELECT MIN(name) AS name FROM contacts GROUP BY name COLLATE NOCASE HAVING COUNT(*)=1"
    )}
    unique_companies = {row["company"].casefold() for row in db.execute(
        "SELECT MIN(company) AS company FROM contacts WHERE company != '' GROUP BY company COLLATE NOCASE HAVING COUNT(*)=1"
    )}
    return activity, open_conversations, tasks, unique_names, unique_companies


def _task_matches_contact(task, contact, unique_names, unique_companies):
    if task["contact_id"] == contact["id"]:
        return True
    text = f"{task['title']}\n{task['description']}".casefold()
    email = (contact["email"] or "").strip().casefold()
    if email and email in text:
        return True
    name = (contact["name"] or "").strip()
    if name and name.casefold() in unique_names and re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.IGNORECASE):
        return True
    company = (contact["company"] or "").strip()
    if company and company.casefold() in unique_companies:
        return re.search(r"(?<!\w)" + re.escape(company) + r"(?!\w)", text, re.IGNORECASE) is not None
    return False


def _evaluate(db, contact, rules, activities, open_conversations, open_tasks, unique_names, unique_companies, now):
    recorded = []
    if contact["last_contacted_at"]:
        recorded.append((contact["last_contacted_at"], "CRM last-contacted record"))
    recorded.extend(activities.get(contact["id"], []))
    recorded = [(at, source, _parse_time(at)) for at, source in recorded if _parse_time(at)]
    created = _parse_time(contact["created_at"])
    latest = max(recorded, key=lambda item: item[2]) if recorded else None
    anchor = latest[2] if latest else created
    days = max(0, (now - anchor).days) if anchor else None
    interaction_at, source = (latest[0], latest[1]) if latest else (None, "")
    lead_age = max(0, (now - created).days) if created else None
    linked_tasks = [task for task in open_tasks if _task_matches_contact(task, contact, unique_names, unique_companies)]
    task_evidence = [{"id": task["id"], "title": task["title"], "status": task["status"], "dueAt": task["due_at"],
                      "assignee": task["assignee_name"]} for task in linked_tasks]
    base = {
        "contactId": contact["id"], "name": contact["name"], "company": contact["company"], "email": contact["email"],
        "phone": contact["phone"], "owner": contact["owner"], "stage": contact["stage"], "source": contact["source"],
        "createdAt": contact["created_at"], "lastInteractionAt": interaction_at, "lastInteractionSource": source or None,
        "inactiveDays": days, "leadAgeDays": lead_age, "openTasks": task_evidence,
        "openConversationCount": open_conversations.get(contact["id"], 0),
    }
    if contact["stage"] not in PIPELINE:
        return {**base, "eligible": False, "exclusionReason": f"The CRM stage is {contact['stage']}, which is closed or outside the active sales pipeline."}
    if contact["active_conversation"] or open_conversations.get(contact["id"], 0):
        return {**base, "eligible": False, "exclusionReason": "The CRM record has an active conversation; follow-up is already in progress."}
    if linked_tasks:
        return {**base, "eligible": False, "exclusionReason": "An open team task already references this lead."}
    threshold = rules["stageDays"][contact["stage"]]
    if days is None:
        return {**base, "eligible": False, "exclusionReason": "There is no valid interaction or lead-created timestamp to calculate inactivity."}
    if days < threshold:
        return {**base, "eligible": False, "exclusionReason": f"This lead has been inactive for {days} days; the {contact['stage']} rule flags at {threshold} days."}

    late_stage = contact["stage"] in ("Proposal sent", "Negotiation")
    priority = "urgent" if days >= rules["urgentAfterDays"] else "high" if (days >= rules["highAfterDays"] or late_stage) else "medium"
    action_by_stage = {
        "New lead": "Send a first follow-up using the email or phone on file.",
        "Qualified": "Reconnect to confirm current needs and agree on a next step.",
        "Demo scheduled": "Follow up on the demo and confirm the next step.",
        "Proposal sent": "Ask whether the proposal needs clarification or revision.",
        "Negotiation": "Reconnect to address remaining questions and agree on a decision timeline.",
    }
    if not contact["email"] and not contact["phone"]:
        next_action = "Verify or add contact details before outreach; no email or phone is recorded."
    else:
        next_action = action_by_stage[contact["stage"]]
    reasons = []
    if latest:
        reasons.append(f"Last recorded interaction: {latest[1]} on {latest[0][:10]} ({days} inactive days).")
    else:
        reasons.append(f"No CRM email, inquiry, or linked inbox interaction is recorded; lead added {lead_age} days ago ({contact['created_at'][:10]}).")
    reasons.append(f"Stage is {contact['stage']}; the configured inactivity limit for this stage is {threshold} days.")
    reasons.append("No open team task linked to this lead was found.")
    if not contact["owner"]:
        reasons.append("No owner is recorded in the CRM.")
    if not contact["email"] and not contact["phone"]:
        reasons.append("Neither an email address nor a phone number is recorded.")
    if priority == "urgent":
        reasons.append(f"Priority is Urgent: {days} inactive days meets the configured {rules['urgentAfterDays']}-day urgent threshold.")
    elif priority == "high" and days >= rules["highAfterDays"]:
        reasons.append(f"Priority is High: {days} inactive days meets the configured {rules['highAfterDays']}-day high threshold.")
    elif priority == "high":
        reasons.append(f"Priority is High because {contact['stage']} is a late-stage opportunity and its inactivity rule was met.")
    else:
        reasons.append(f"Priority is Medium: inactivity is below the configured {rules['highAfterDays']}-day high threshold.")
    return {**base, "eligible": True, "status": "open", "priority": priority, "stageThresholdDays": threshold,
            "reasons": reasons, "nextAction": next_action}


def queue(db, filters=None):
    filters = filters or {}
    rules = _rules(db)
    activities, open_conversations, open_tasks, unique_names, unique_companies = _evidence_maps(db)
    now = datetime.now()
    states = {row["contact_id"]: dict(row) for row in db.execute("SELECT * FROM forgotten_lead_states")}
    contacts = db.execute("SELECT * FROM contacts ORDER BY updated_at DESC, id DESC").fetchall()
    leads = []
    counts = {"open": 0, "reviewed": 0, "dismissed": 0, "resolved": 0}
    for contact in contacts:
        item = _evaluate(db, contact, rules, activities, open_conversations, open_tasks, unique_names, unique_companies, now)
        state = states.get(contact["id"])
        status = state["status"] if state else "open"
        if item["eligible"]:
            counts[status] = counts.get(status, 0) + 1
        elif state:
            counts[status] = counts.get(status, 0) + 1
        item["status"] = status
        item["stateUpdatedAt"] = state["updated_at"] if state else None
        item["stateUpdatedBy"] = state["updated_by"] if state else None
        item["stateNote"] = state["note"] if state else ""
        if not item["eligible"] and not state:
            continue
        leads.append(item)

    status_filter = filters.get("status", "open")
    if status_filter == "all":
        leads = [lead for lead in leads if lead["eligible"] or lead["status"] != "open"]
    elif status_filter in ("open", *STATE_STATUSES):
        leads = [lead for lead in leads if lead["status"] == status_filter and (lead["eligible"] or status_filter != "open")]
    else:
        raise RecoveryError("Choose a valid recovery status filter.")

    owner = filters.get("owner", "all")
    stage = filters.get("stage", "all")
    priority = filters.get("priority", "all")
    min_days = filters.get("minDays", "all")
    if owner != "all":
        leads = [lead for lead in leads if (lead["owner"] or "Unassigned") == owner]
    if stage != "all":
        leads = [lead for lead in leads if lead["stage"] == stage]
    if priority != "all":
        leads = [lead for lead in leads if lead.get("priority") == priority]
    if min_days != "all":
        try:
            threshold = int(min_days)
        except (TypeError, ValueError):
            raise RecoveryError("Inactivity filter must be a whole number of days.") from None
        if threshold < 0 or threshold > 3650:
            raise RecoveryError("Inactivity filter must be from 0 to 3,650 days.")
        leads = [lead for lead in leads if (lead.get("inactiveDays") or 0) >= threshold]
    leads.sort(key=lambda lead: ({"urgent": 0, "high": 1, "medium": 2}.get(lead.get("priority"), 3), -(lead.get("inactiveDays") or 0), lead["name"].casefold()))
    owners = sorted({(contact["owner"] or "Unassigned") for contact in contacts}, key=str.casefold)
    return {"leads": leads, "counts": counts, "rules": rules, "owners": owners, "generatedAt": now.isoformat(timespec="seconds")}


def set_status(db, contact_id, status, actor, note=""):
    if status not in (*STATE_STATUSES, "open"):
        raise RecoveryError("Choose reviewed, dismissed, resolved, or open.")
    contact = db.execute("SELECT id, name, company FROM contacts WHERE id=?", (contact_id,)).fetchone()
    if not contact:
        raise RecoveryError("CRM contact not found.", 404)
    note = str(note or "").strip()
    if len(note) > 500:
        raise RecoveryError("Recovery note must be 500 characters or fewer.")
    if status == "open":
        db.execute("DELETE FROM forgotten_lead_states WHERE contact_id=?", (contact_id,))
        label = "Lead returned to recovery queue"
    else:
        db.execute(
            "INSERT INTO forgotten_lead_states (contact_id, status, updated_by, updated_at, note) VALUES (?,?,?,?,?) "
            "ON CONFLICT(contact_id) DO UPDATE SET status=excluded.status, updated_by=excluded.updated_by, updated_at=excluded.updated_at, note=excluded.note",
            (contact_id, status, actor, now_iso(), note),
        )
        label = f"Lead marked {status}"
    db.commit()
    audit.log(db, actor, "Lead recovery", label, f"{contact['name']} · {contact['company']}", "Success", note or "", "users", None, "action")
    return {"contactId": contact_id, "status": status}


def create_followup_task(db, contact_id, actor):
    contact = db.execute("SELECT * FROM contacts WHERE id=?", (contact_id,)).fetchone()
    if not contact:
        raise RecoveryError("CRM contact not found.", 404)
    rules = _rules(db)
    activities, open_conversations, open_tasks, unique_names, unique_companies = _evidence_maps(db)
    evidence = _evaluate(db, contact, rules, activities, open_conversations, open_tasks, unique_names, unique_companies, datetime.now())
    if not evidence["eligible"]:
        raise RecoveryError(evidence.get("exclusionReason") or "This lead no longer needs a recovery task.", 409)
    member = db.execute("SELECT id FROM team_members WHERE name=? COLLATE NOCASE AND active=1", (contact["owner"],)).fetchone() if contact["owner"] else None
    priority = {"urgent": "urgent", "high": "high", "medium": "medium"}[evidence["priority"]]
    title = f"Follow up with {contact['name']} · {contact['company']}"[:160]
    proof = "\n".join(f"• {reason}" for reason in evidence["reasons"])
    description = f"Recommended next action: {evidence['nextAction']}\n\nDetection evidence:\n{proof}"
    due = (datetime.now() + timedelta(days=1)).isoformat(timespec="minutes")
    try:
        task_id = create_task(db, title=title, description=description, priority=priority, due_at=due,
                              assignee=member["id"] if member else None, created_by=actor,
                              source="Forgotten lead recovery", contact_id=contact_id)
    except ValueError as exc:
        raise RecoveryError(str(exc)) from None
    except IntegrityError:
        raise RecoveryError("An open recovery task was just created for this lead.", 409) from None
    set_status(db, contact_id, "reviewed", actor, "Follow-up task created from the recovery queue.")
    return {"taskId": task_id, "contactId": contact_id, "status": "reviewed"}
