import re

from flask import Blueprint, abort, current_app, request
from ..auth import user_name

from .. import audit, billing, crm, events, inbox, marketing, orders as order_store
from ..db import get_db
from ..dbutil import scalars
from ..timefmt import ago, day_label, now_iso

crm_bp = Blueprint("crm", __name__, url_prefix="/api/crm")

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LIMITS = {"name": 80, "company": 80, "email": 120, "phone": 40, "plan": 40, "owner": 60}


def _user():
    return user_name()


def _record(db, action, target, detail):
    audit.log(db, _user(), "CRM", action, target, "Success", detail, "users", None, "data")


def _get(contact_id):
    row = get_db().execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    if row is None:
        abort(404, "Contact not found")
    return row


def _clean(body, partial):
    """Validated column values from a request body. With partial=True only the keys that were sent."""
    out = {}
    for key, limit in _LIMITS.items():
        if key not in body and partial:
            continue
        value = str(body.get(key) or "").strip()
        if len(value) > limit:
            abort(400, f"{key.capitalize()} must be {limit} characters or fewer.")
        if key in ("name", "company") and not value:
            abort(400, f"{key.capitalize()} is required.")
        if key == "email" and value and not _EMAIL.match(value):
            abort(400, "That email address doesn't look right.")
        out[key] = value
    if "stage" in body or not partial:
        stage = body.get("stage", "New lead")
        if stage not in crm.STAGES:
            abort(400, f"Stage must be one of: {', '.join(crm.STAGES)}.")
        out["stage"] = stage
    if "annualPrice" in body:
        price = body["annualPrice"]
        if price in (None, ""):
            out["annual_price"] = None
        elif isinstance(price, bool) or not isinstance(price, (int, float)) or price < 0 or price > 100_000_000:
            abort(400, "Annual price must be a positive number.")
        else:
            out["annual_price"] = float(price)
    if "activeConversation" in body:
        out["active_conversation"] = 1 if body["activeConversation"] else 0
    if "marketingOptOut" in body:
        out["marketing_opt_out"] = 1 if body["marketingOptOut"] else 0
    return out


@crm_bp.get("/stages")
def stages():
    return {"stages": list(crm.STAGES), "pipeline": list(crm.PIPELINE)}


@crm_bp.get("/summary")
def summary():
    db = get_db()
    week = crm.days_ago_iso(crm.RECENT_DAYS)
    by_stage = {s: 0 for s in crm.STAGES}
    by_stage.update({r["stage"]: r["n"] for r in db.execute("SELECT stage, COUNT(*) AS n FROM contacts GROUP BY stage")})
    marks = ",".join("?" * len(crm.PIPELINE))
    active, added, pipeline, samples = scalars(db, [                       # one round trip for the four counts
        ("SELECT COUNT(*) FROM contacts WHERE active_conversation = 1", ()),
        ("SELECT COUNT(*) FROM contacts WHERE created_at >= ?", (week,)),
        (f"SELECT COALESCE(SUM(annual_price), 0) FROM contacts WHERE stage IN ({marks})", tuple(crm.PIPELINE)),
        ("SELECT COUNT(*) FROM contacts WHERE is_sample = 1", ()),
    ])
    return {
        "total": sum(by_stage.values()),
        "byStage": by_stage,
        "activeConversations": active,
        "addedThisWeek": added,
        "pipelineValue": pipeline,
        "samples": samples,
    }


@crm_bp.get("/contacts")
def list_contacts():
    where, args = [], []
    if stage := request.args.get("stage"):
        where.append("stage = ?")
        args.append(stage)
    if q := request.args.get("q", "").strip():
        where.append("(name LIKE ? OR company LIKE ? OR email LIKE ? OR owner LIKE ?)")
        args += [f"%{q}%"] * 4
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    limit = min(request.args.get("limit", 100, type=int), 500)
    offset = max(request.args.get("offset", 0, type=int), 0)
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) FROM contacts{clause}", args).fetchone()[0]
    rows = db.execute(f"SELECT * FROM contacts{clause} ORDER BY updated_at DESC, id DESC LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
    return {"contacts": [crm.serialize(r) for r in rows], "total": total}


@crm_bp.post("/contacts")
def create_contact():
    body = request.get_json(silent=True) or {}
    values = _clean(body, partial=False)
    billing.enforce(get_db(), "contacts")
    values.setdefault("annual_price", None)
    values.setdefault("active_conversation", 0)
    values["owner"] = values.get("owner") or _user()
    now = now_iso()
    db = get_db()
    cur = db.execute(
        "INSERT INTO contacts (name, company, email, phone, stage, plan, annual_price, owner, active_conversation, source, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (values["name"], values["company"], values["email"], values["phone"], values["stage"], values["plan"], values["annual_price"],
         values["owner"], values["active_conversation"], "Manual", now, now),
    )
    db.commit()
    crm.record_stage(db, cur.lastrowid, None, values["stage"], _user())
    crm.log_activity(db, cur.lastrowid, "created", f"Added to the CRM as {values['stage'].lower()}", author=_user())
    _record(db, "Contact added", f"{values['name']} · {values['company']}", f"Stage: {values['stage']}")
    crm.announce_created(db, cur.lastrowid)
    return crm.serialize(_get(cur.lastrowid)), 201


@crm_bp.get("/contacts/<int:contact_id>")
def get_contact(contact_id):
    row = _get(contact_id)
    db = get_db()
    acts = db.execute("SELECT * FROM crm_activities WHERE contact_id = ? ORDER BY created_at DESC, id DESC LIMIT 100", (contact_id,)).fetchall()
    tasks = db.execute(
        "SELECT DISTINCT t.id, t.name, t.status, t.started_at FROM crm_activities a JOIN tasks t ON t.id = a.task_id "
        "WHERE a.contact_id = ? ORDER BY t.started_at DESC", (contact_id,)).fetchall()
    team_tasks = db.execute(
        "SELECT t.id, t.title, t.status, t.due_at, t.priority, m.name AS assignee FROM team_tasks t "
        "LEFT JOIN team_members m ON m.id=t.assignee_id WHERE t.contact_id=? ORDER BY t.created_at DESC LIMIT 25", (contact_id,)
    ).fetchall()
    return {
        **crm.serialize(row),
        "activities": [{"id": a["id"], "kind": a["kind"], "summary": a["summary"], "taskId": a["task_id"], "author": a["author"],
                        "when": day_label(a["created_at"]), "ago": ago(a["created_at"])} for a in acts],
        "tasks": [{"id": t["id"], "name": t["name"], "status": t["status"], "started": day_label(t["started_at"])} for t in tasks],
        "teamTasks": [{"id": t["id"], "title": t["title"], "status": t["status"], "dueAt": t["due_at"], "priority": t["priority"], "assignee": t["assignee"]} for t in team_tasks],
        "conversations": inbox.conversations_for_contact(db, contact_id),
        "orders": order_store.orders_of_contact(db, contact_id),
        # Notes get their own list, so they stay findable however much else happens on the timeline.
        "notes": [{"id": n["id"], "body": n["summary"], "author": n["author"], "when": day_label(n["created_at"]), "ago": ago(n["created_at"])}
                  for n in db.execute("SELECT * FROM crm_activities WHERE contact_id = ? AND kind = 'note' ORDER BY created_at DESC, id DESC LIMIT 200", (contact_id,))],
    }


@crm_bp.put("/contacts/<int:contact_id>")
def update_contact(contact_id):
    row = _get(contact_id)
    values = _clean(request.get_json(silent=True) or {}, partial=True)
    if not values:
        abort(400, "Nothing to update.")
    db = get_db()
    values["updated_at"] = now_iso()
    cols = ", ".join(f"{k} = ?" for k in values)
    db.execute(f"UPDATE contacts SET {cols} WHERE id = ?", [*values.values(), contact_id])
    db.commit()
    if "marketing_opt_out" in values and values["marketing_opt_out"] != row["marketing_opt_out"]:
        if values["marketing_opt_out"]:
            marketing.opt_out(db, contact_id, "set in the CRM")   # also stops any sequence in progress
        else:
            crm.log_activity(db, contact_id, "stage", "Resubscribed to marketing email (set in the CRM)", author=_user())
        _record(db, "Marketing consent changed", f"{row['name']} · {row['company']}",
                "Unsubscribed" if values["marketing_opt_out"] else "Resubscribed")
    if "stage" in values and values["stage"] != row["stage"]:
        crm.record_stage(db, contact_id, row["stage"], values["stage"], _user())
        crm.log_activity(db, contact_id, "stage", f"Stage: {row['stage']} → {values['stage']}", author=_user())
        _record(db, "Contact stage changed", f"{row['name']} · {row['company']}", f"{row['stage']} → {values['stage']}")
        events.emit(db, "contact.stage_changed", {"contact_id": contact_id, "name": row["name"], "company": row["company"], "email": row["email"],
                                                  "from_stage": row["stage"], "stage": values["stage"], "owner": row["owner"]})
    return crm.serialize(_get(contact_id))


@crm_bp.delete("/contacts/<int:contact_id>")
def delete_contact(contact_id):
    row = _get(contact_id)
    db = get_db()
    db.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))   # their timeline goes with them
    db.commit()
    _record(db, "Contact deleted", f"{row['name']} · {row['company']}", "Removed from the CRM")
    return {"deleted": contact_id}


@crm_bp.post("/contacts/<int:contact_id>/notes")
def add_note(contact_id):
    _get(contact_id)
    text = str((request.get_json(silent=True) or {}).get("body") or "").strip()
    if not text or len(text) > 1000:
        abort(400, "A note needs 1 to 1,000 characters.")
    db = get_db()
    crm.log_activity(db, contact_id, "note", text, author=_user())
    db.execute("UPDATE contacts SET updated_at = ? WHERE id = ?", (now_iso(), contact_id))
    db.commit()
    return get_contact(contact_id), 201


@crm_bp.delete("/contacts/<int:contact_id>/notes/<int:note_id>")
def delete_note(contact_id, note_id):
    row = _get(contact_id)
    db = get_db()
    if not db.execute("DELETE FROM crm_activities WHERE id = ? AND contact_id = ? AND kind = 'note'", (note_id, contact_id)).rowcount:
        abort(404, "Note not found")
    db.commit()
    _record(db, "Note deleted", f"{row['name']} · {row['company']}", "A note was removed from the contact")
    return get_contact(contact_id)


@crm_bp.delete("/sample")
def remove_sample():
    """Remove the sample contacts (and their timelines). Contacts you added yourself are never touched."""
    db = get_db()
    removed = db.execute("DELETE FROM contacts WHERE is_sample = 1").rowcount
    db.commit()
    if removed:
        _record(db, "Sample data removed", "CRM", f"{removed} sample contacts removed")
    return {"removed": removed}
