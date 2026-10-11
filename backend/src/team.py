"""Shared helpers for human team tasks and their notifications."""
import re
from .db import IntegrityError

from . import notify
from .timefmt import now_iso

STATUSES = ("todo", "in_progress", "in_review", "done")
PRIORITIES = ("low", "medium", "high", "urgent")


def resolve_assignee(db, value):
    if value in (None, ""):
        return None
    if isinstance(value, bool):
        raise ValueError("Choose an active team member.")
    if isinstance(value, int) or str(value).isdigit():
        row = db.execute("SELECT id FROM team_members WHERE id = ? AND active = 1", (int(value),)).fetchone()
    else:
        row = db.execute("SELECT id FROM team_members WHERE name = ? COLLATE NOCASE AND active = 1", (str(value).strip(),)).fetchone()
    if row is None:
        raise ValueError("That assignee is not an active team member.")
    return row["id"]


def create_task(db, *, title, description="", priority="medium", due_at=None, assignee=None,
                created_by="Workspace admin", source="Manual", contact_id=None, action_id=None):
    title = str(title or "").strip()
    description = str(description or "").strip()
    if not title:
        raise ValueError("Add a task title.")
    if action_id:
        existing = db.execute("SELECT id FROM team_tasks WHERE action_id = ?", (action_id,)).fetchone()
        if existing:
            return existing["id"]
    if len(title) > 160:
        raise ValueError("Keep the task title under 160 characters.")
    if len(description) > 4000:
        raise ValueError("Keep the task description under 4,000 characters.")
    priority = str(priority or "medium").lower()
    if priority not in PRIORITIES:
        raise ValueError("Choose low, medium, high, or urgent priority.")
    if due_at:
        due_at = str(due_at).strip()
        # datetime-local values have no offset; retain the workspace's local wall clock.
        from datetime import datetime
        try:
            due_at = datetime.fromisoformat(due_at).isoformat(timespec="minutes")
        except ValueError:
            raise ValueError("Enter a valid due date and time.") from None
    else:
        due_at = None
    assignee_id = resolve_assignee(db, assignee)
    if contact_id not in (None, ""):
        if isinstance(contact_id, bool) or not str(contact_id).isdigit():
            raise ValueError("Choose a valid CRM contact.")
        contact_id = int(contact_id)
        if not db.execute("SELECT 1 FROM contacts WHERE id=?", (contact_id,)).fetchone():
            raise ValueError("That CRM contact no longer exists.")
    else:
        contact_id = None
    now = now_iso()
    try:
        cur = db.execute(
            "INSERT INTO team_tasks (title, description, status, priority, due_at, assignee_id, contact_id, created_by, source, created_at, updated_at, action_id) "
            "VALUES (?,?, 'todo', ?,?,?,?,?,?,?,?,?)",
            (title, description, priority, due_at, assignee_id, contact_id, str(created_by)[:100], str(source)[:100], now, now, action_id),
        )
    except IntegrityError:
        if action_id:
            db.rollback()
            existing = db.execute("SELECT id FROM team_tasks WHERE action_id = ?", (action_id,)).fetchone()
            if existing:
                return existing["id"]
        raise
    task_id = cur.lastrowid
    db.commit()
    if assignee_id:
        member = db.execute("SELECT name FROM team_members WHERE id = ?", (assignee_id,)).fetchone()
        notify.create(db, "Task assigned to " + member["name"], title, "info", f"/team?task={task_id}")
    if source.startswith("AI agent"):
        notify.create(db, "AI agent created a team task", title, "info", f"/team?task={task_id}")
    return task_id


def mentioned_members(db, body):
    return [r for r in db.execute("SELECT id, name FROM team_members WHERE active = 1")
            if re.search(r"(?<!\w)@" + re.escape(r["name"]) + r"(?!\w)", body, re.I)]
