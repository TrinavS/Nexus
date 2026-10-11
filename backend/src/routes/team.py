from datetime import date, datetime, timedelta
from ..db import IntegrityError

from flask import Blueprint, abort, current_app, request
from ..auth import user_name

from .. import notify, rbac
from ..db import get_db
from ..team import PRIORITIES, STATUSES, create_task, mentioned_members, resolve_assignee
from ..timefmt import ago, now_iso

team_bp = Blueprint("team", __name__, url_prefix="/api/team")


def _body():
    return request.get_json(silent=True) or {}


def _user():
    return user_name()


def _member_data(row):
    return {
        "id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"],
        "active": bool(row["active"]), "initials": "".join(part[0] for part in row["name"].split()[:2]).upper(),
        "openTasks": row["open_tasks"], "overdueTasks": row["overdue_tasks"], "completedTasks": row["completed_tasks"],
        "roleKey": row["role_key"], "accessRole": rbac.ROLES.get(row["role_key"], rbac.ROLES["pending"])["label"], "signedUp": bool(row["auth_user_id"]),
    }


def _members(db):
    return db.execute(
        "SELECT m.*, "
        "COALESCE(SUM(CASE WHEN t.status IN ('todo','in_progress','in_review') THEN 1 ELSE 0 END), 0) AS open_tasks, "
        "COALESCE(SUM(CASE WHEN t.status IN ('todo','in_progress','in_review') AND t.due_at < ? THEN 1 ELSE 0 END), 0) AS overdue_tasks, "
        "COALESCE(SUM(CASE WHEN t.status = 'done' THEN 1 ELSE 0 END), 0) AS completed_tasks "
        "FROM team_members m LEFT JOIN team_tasks t ON t.assignee_id = m.id "
        "GROUP BY m.id ORDER BY m.active DESC, m.name COLLATE NOCASE", (now_iso(),)
    ).fetchall()


def _task_query():
    db = get_db()
    where, args = [], []
    status = request.args.get("status")
    if status and status != "all":
        if status not in STATUSES:
            abort(400, "Choose a valid task status.")
        where.append("t.status = ?")
        args.append(status)
    priority = request.args.get("priority")
    if priority and priority != "all":
        if priority not in PRIORITIES:
            abort(400, "Choose a valid priority.")
        where.append("t.priority = ?")
        args.append(priority)
    assignee = request.args.get("assignee")
    if assignee and assignee != "all":
        if assignee == "unassigned":
            where.append("t.assignee_id IS NULL")
        else:
            where.append("t.assignee_id = ?")
            args.append(assignee)
    if q := request.args.get("q", "").strip():
        where.append("(t.title LIKE ? OR t.description LIKE ? OR t.created_by LIKE ? OR t.source LIKE ? OR m.name LIKE ?)")
        args.extend([f"%{q}%"] * 5)
    clause = " WHERE " + " AND ".join(where) if where else ""
    return db.execute(
        "SELECT t.*, m.name AS assignee_name, "
        "(SELECT COUNT(*) FROM team_task_comments c WHERE c.task_id = t.id) AS comments_count, "
        "(SELECT a.status FROM team_task_approvals a WHERE a.task_id = t.id ORDER BY a.id DESC LIMIT 1) AS approval_status "
        "FROM team_tasks t LEFT JOIN team_members m ON m.id = t.assignee_id" + clause +
        " ORDER BY CASE t.priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 WHEN 'medium' THEN 2 ELSE 3 END, "
        "CASE WHEN t.due_at IS NULL THEN 1 ELSE 0 END, t.due_at, t.updated_at DESC LIMIT 500", args
    ).fetchall()


def _task_data(row):
    assignee = None
    if row["assignee_id"]:
        assignee = {"id": row["assignee_id"], "name": row["assignee_name"],
                    "initials": "".join(part[0] for part in (row["assignee_name"] or "").split()[:2]).upper()}
    return {
        "id": row["id"], "title": row["title"], "description": row["description"], "status": row["status"],
        "priority": row["priority"], "dueAt": row["due_at"], "assignee": assignee, "createdBy": row["created_by"],
        "contactId": row["contact_id"],
        "source": row["source"], "createdAt": row["created_at"], "updatedAt": row["updated_at"],
        "completedAt": row["completed_at"], "commentsCount": row["comments_count"], "approvalStatus": row["approval_status"],
    }


def _task(task_id):
    db = get_db()
    row = db.execute(
        "SELECT t.*, m.name AS assignee_name, "
        "(SELECT COUNT(*) FROM team_task_comments c WHERE c.task_id = t.id) AS comments_count, "
        "(SELECT a.status FROM team_task_approvals a WHERE a.task_id = t.id ORDER BY a.id DESC LIMIT 1) AS approval_status "
        "FROM team_tasks t LEFT JOIN team_members m ON m.id = t.assignee_id WHERE t.id = ?", (task_id,)
    ).fetchone()
    if row is None:
        abort(404, "Team task not found.")
    comments = db.execute("SELECT id, author, body, created_at FROM team_task_comments WHERE task_id = ? ORDER BY id", (task_id,)).fetchall()
    approvals = db.execute("SELECT * FROM team_task_approvals WHERE task_id = ? ORDER BY id DESC", (task_id,)).fetchall()
    result = _task_data(row)
    result["comments"] = [{"id": c["id"], "author": c["author"], "body": c["body"], "createdAt": c["created_at"], "ago": ago(c["created_at"])} for c in comments]
    result["approvals"] = [{"id": a["id"], "status": a["status"], "requestedBy": a["requested_by"], "note": a["note"],
                            "requestedAt": a["requested_at"], "decidedBy": a["decided_by"], "decidedAt": a["decided_at"],
                            "decisionNote": a["decision_note"]} for a in approvals]
    result["pendingApproval"] = next((a for a in result["approvals"] if a["status"] == "pending"), None)
    return result


@team_bp.get("/dashboard")
def dashboard():
    db = get_db()
    one = lambda sql, *args: db.execute(sql, args).fetchone()[0]  # noqa: E731
    today = date.today()
    week_start = today - timedelta(days=6)
    start = week_start.isoformat()
    today_text = today.isoformat()
    weekly_rows = db.execute(
        "SELECT substr(completed_at, 1, 10) AS day, COUNT(*) AS count FROM team_tasks "
        "WHERE status = 'done' AND completed_at >= ? GROUP BY day", (start,)
    ).fetchall()
    completed_by_day = {r["day"]: r["count"] for r in weekly_rows}
    completion = [{"date": (week_start + timedelta(days=i)).isoformat(),
                   "label": (week_start + timedelta(days=i)).strftime("%a"),
                   "count": completed_by_day.get((week_start + timedelta(days=i)).isoformat(), 0)} for i in range(7)]
    total = one("SELECT COUNT(*) FROM team_tasks")
    done = one("SELECT COUNT(*) FROM team_tasks WHERE status = 'done'")
    return {
        "activeMembers": one("SELECT COUNT(*) FROM team_members WHERE active = 1"),
        "openTasks": one("SELECT COUNT(*) FROM team_tasks WHERE status IN ('todo','in_progress','in_review')"),
        "overdueTasks": one("SELECT COUNT(*) FROM team_tasks WHERE status != 'done' AND due_at < ?", now_iso()),
        "pendingApprovals": one("SELECT COUNT(*) FROM team_task_approvals WHERE status = 'pending'"),
        "completedThisWeek": one("SELECT COUNT(*) FROM team_tasks WHERE status = 'done' AND completed_at >= ?", start),
        "completionRate": round(done * 100 / total) if total else 0,
        "members": [_member_data(r) for r in _members(db)],
        "completion": completion,
        "today": today_text,
    }


@team_bp.get("/members")
def list_members():
    return {"members": [_member_data(r) for r in _members(get_db())]}


@team_bp.post("/members")
def add_member():
    db, body = get_db(), _body()
    name = str(body.get("name") or "").strip()
    email = str(body.get("email") or "").strip()
    role = str(body.get("role") or "Team member").strip()
    if not name or len(name) > 100:
        abort(400, "Add a name under 100 characters.")
    if len(email) > 180 or (email and ("@" not in email or " " in email)):
        abort(400, "Enter a valid email address.")
    if not role or len(role) > 80:
        abort(400, "Add a role under 80 characters.")
    try:
        cur = db.execute("INSERT INTO team_members (name, email, role, created_at) VALUES (?,?,?,?)", (name, email, role, now_iso()))
        db.commit()
    except IntegrityError:
        abort(409, "That team member already exists.")
    return {"member": {"id": cur.lastrowid, "name": name, "email": email, "role": role, "active": True}}, 201


@team_bp.patch("/members/<int:member_id>")
def update_member(member_id):
    db, body = get_db(), _body()
    row = db.execute("SELECT * FROM team_members WHERE id = ?", (member_id,)).fetchone()
    if row is None:
        abort(404, "Team member not found.")
    name = str(body.get("name", row["name"]) or "").strip()
    email = str(body.get("email", row["email"]) or "").strip()
    role = str(body.get("role", row["role"]) or "").strip()
    active = int(bool(body.get("active", row["active"])))
    if not name or len(name) > 100 or not role or len(role) > 80:
        abort(400, "Add a valid name and role.")
    if len(email) > 180 or (email and ("@" not in email or " " in email)):
        abort(400, "Enter a valid email address.")
    try:
        db.execute("UPDATE team_members SET name = ?, email = ?, role = ?, active = ? WHERE id = ?", (name, email, role, active, member_id))
        db.commit()
    except IntegrityError:
        abort(409, "That team member already exists.")
    return {"member": {"id": member_id, "name": name, "email": email, "role": role, "active": bool(active)}}


@team_bp.get("/tasks")
def list_tasks():
    return {"tasks": [_task_data(row) for row in _task_query()]}


@team_bp.post("/tasks")
def add_task():
    body = _body()
    try:
        task_id = create_task(get_db(), title=body.get("title"), description=body.get("description"), priority=body.get("priority"),
                              due_at=body.get("dueAt"), assignee=body.get("assigneeId"), created_by=_user(), source="Manual",
                              contact_id=body.get("contactId"))
    except ValueError as e:
        abort(400, str(e))
    return _task(task_id), 201


@team_bp.get("/tasks/<int:task_id>")
def get_task(task_id):
    return _task(task_id)


@team_bp.patch("/tasks/<int:task_id>")
def update_task(task_id):
    db, body = get_db(), _body()
    current = db.execute("SELECT * FROM team_tasks WHERE id = ?", (task_id,)).fetchone()
    if current is None:
        abort(404, "Team task not found.")
    allowed = {"title", "description", "status", "priority", "dueAt", "assigneeId"}
    if not allowed.intersection(body):
        abort(400, "Nothing to update.")
    title = str(body.get("title", current["title"]) or "").strip()
    description = str(body.get("description", current["description"]) or "").strip()
    status = str(body.get("status", current["status"]) or "")
    priority = str(body.get("priority", current["priority"]) or "").lower()
    due_at = body.get("dueAt", current["due_at"])
    assignee_value = body.get("assigneeId", current["assignee_id"])
    if not title or len(title) > 160 or len(description) > 4000:
        abort(400, "Add a title under 160 characters and a description under 4,000 characters.")
    if status not in STATUSES:
        abort(400, "Choose a valid task status.")
    if priority not in PRIORITIES:
        abort(400, "Choose a valid priority.")
    try:
        assignee_id = resolve_assignee(db, assignee_value)
        if due_at:
            due_at = datetime.fromisoformat(str(due_at)).isoformat(timespec="minutes")
        else:
            due_at = None
    except ValueError:
        abort(400, "Choose a valid due date and active assignee.")
    completed_at = current["completed_at"]
    if status == "done" and current["status"] != "done":
        completed_at = now_iso()
    elif status != "done":
        completed_at = None
    try:
        db.execute("UPDATE team_tasks SET title = ?, description = ?, status = ?, priority = ?, due_at = ?, assignee_id = ?, "
                   "updated_at = ?, completed_at = ? WHERE id = ?",
                   (title, description, status, priority, due_at, assignee_id, now_iso(), completed_at, task_id))
    except IntegrityError:
        abort(409, "An open recovery follow-up task already exists for this lead.")
    db.commit()
    if assignee_id and assignee_id != current["assignee_id"]:
        member = db.execute("SELECT name FROM team_members WHERE id = ?", (assignee_id,)).fetchone()
        notify.create(db, "Task assigned to " + member["name"], title, "info", f"/team?task={task_id}")
    if status != current["status"]:
        notify.create(db, "Task status updated", f"{title} · {status.replace('_', ' ').title()}", "info", f"/team?task={task_id}")
    return _task(task_id)


@team_bp.post("/tasks/<int:task_id>/comments")
def add_comment(task_id):
    db, body = get_db(), _body()
    task = db.execute("SELECT title FROM team_tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        abort(404, "Team task not found.")
    text = str(body.get("body") or "").strip()
    if not text:
        abort(400, "Write a comment first.")
    if len(text) > 2000:
        abort(400, "Keep comments under 2,000 characters.")
    author = _user()
    author_row = db.execute("SELECT id FROM team_members WHERE name = ? COLLATE NOCASE", (author,)).fetchone()
    db.execute("INSERT INTO team_task_comments (task_id, author, member_id, body, created_at) VALUES (?,?,?,?,?)",
               (task_id, author, author_row["id"] if author_row else None, text, now_iso()))
    db.execute("UPDATE team_tasks SET updated_at = ? WHERE id = ?", (now_iso(), task_id))
    db.commit()
    for member in mentioned_members(db, text):
        if author.casefold() != member["name"].casefold():
            notify.create(db, "You were mentioned by " + author, f"@{member['name']} · {text[:180]}", "info", f"/team?task={task_id}")
    return _task(task_id), 201


@team_bp.post("/tasks/<int:task_id>/approval")
def request_task_approval(task_id):
    db, body = get_db(), _body()
    task = db.execute("SELECT * FROM team_tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        abort(404, "Team task not found.")
    if task["status"] == "done":
        abort(400, "Completed tasks do not need approval.")
    if db.execute("SELECT 1 FROM team_task_approvals WHERE task_id = ? AND status = 'pending'", (task_id,)).fetchone():
        abort(409, "This task is already waiting for approval.")
    note = str(body.get("note") or "").strip()
    if len(note) > 600:
        abort(400, "Keep the approval note under 600 characters.")
    user, now = _user(), now_iso()
    db.execute("INSERT INTO team_task_approvals (task_id, status, requested_by, note, requested_at) VALUES (?, 'pending', ?, ?, ?)",
               (task_id, user, note, now))
    db.execute("UPDATE team_tasks SET status = 'in_review', updated_at = ? WHERE id = ?", (now, task_id))
    db.commit()
    notify.create(db, "Task waiting for approval", task["title"], "warning", f"/team?task={task_id}")
    return _task(task_id), 201


@team_bp.get("/approvals")
def list_approvals():
    db = get_db()
    status = request.args.get("status", "pending")
    if status not in ("pending", "approved", "rejected", "all"):
        abort(400, "Choose pending, approved, rejected, or all approvals.")
    where, args = ("", []) if status == "all" else (" WHERE a.status = ?", [status])
    rows = db.execute(
        "SELECT a.*, t.title, t.priority, t.status AS task_status, m.name AS assignee_name "
        "FROM team_task_approvals a JOIN team_tasks t ON t.id = a.task_id "
        "LEFT JOIN team_members m ON m.id = t.assignee_id" + where + " ORDER BY a.requested_at DESC LIMIT 300", args
    ).fetchall()
    return {"approvals": [{
        "id": r["id"], "taskId": r["task_id"], "title": r["title"], "priority": r["priority"],
        "taskStatus": r["task_status"], "assignee": r["assignee_name"], "status": r["status"],
        "requestedBy": r["requested_by"], "note": r["note"], "requestedAt": r["requested_at"],
        "decidedBy": r["decided_by"], "decidedAt": r["decided_at"], "decisionNote": r["decision_note"],
    } for r in rows], "counts": {s: db.execute("SELECT COUNT(*) FROM team_task_approvals WHERE status = ?", (s,)).fetchone()[0]
                                  for s in ("pending", "approved", "rejected")}}


@team_bp.post("/approvals/<int:approval_id>/<decision>")
def decide_approval(approval_id, decision):
    if decision not in ("approve", "reject"):
        abort(404, "Choose approve or reject.")
    db, body = get_db(), _body()
    approval = db.execute("SELECT a.*, t.title FROM team_task_approvals a JOIN team_tasks t ON t.id = a.task_id WHERE a.id = ?", (approval_id,)).fetchone()
    if approval is None:
        abort(404, "Task approval not found.")
    if approval["status"] != "pending":
        abort(409, "This approval has already been decided.")
    note = str(body.get("note") or "").strip()
    if len(note) > 600:
        abort(400, "Keep the decision note under 600 characters.")
    now, status = now_iso(), "approved" if decision == "approve" else "rejected"
    task_status = "done" if decision == "approve" else "in_progress"
    db.execute("UPDATE team_task_approvals SET status = ?, decided_by = ?, decided_at = ?, decision_note = ? WHERE id = ?",
               (status, _user(), now, note, approval_id))
    db.execute("UPDATE team_tasks SET status = ?, updated_at = ?, completed_at = ? WHERE id = ?",
               (task_status, now, now if decision == "approve" else None, approval["task_id"]))
    db.commit()
    notify.create(db, "Task approval " + status, approval["title"], "info", f"/team?task={approval['task_id']}")
    return {"ok": True, "status": status, "task": _task(approval["task_id"])}
