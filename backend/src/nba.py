"""Explainable next-best-action recommendations for CRM contacts.

What to do next is decided by plain code over the workspace's own records (the model never chooses an action), so every
recommendation can say exactly which records it rests on. The model is only used afterwards, to write the email draft
(see nba_draft.py). Nothing here runs an action: a recommendation stays `pending` until a person approves or rejects it.
Approving an email saves the draft on the contact as a *draft*; nothing in Nexus sends it and the contact's
"last contacted" date is not touched.

The checks run in this order and the first that applies wins (the `code` says which):
  closed_stage, open_task, recently_rejected, unanswered_message, active_conversation, draft_waiting,
  recent_contact, then the neglect rules (stale_email / stale_task) and finally due_soon (a reminder) or not_due.
"""
import json
from datetime import datetime, timedelta

from . import audit, crm, nba_draft, settings, team
from .timefmt import ago, day_label, now_iso

AGENT = "Next best action"
ACTIONS = {
    "create_task": "Create a task",
    "prepare_followup_email": "Prepare a follow-up email",
    "schedule_reminder": "Schedule a reminder",
}
LATE_STAGES = ("Proposal sent", "Negotiation")   # deals close to a decision go quiet sooner
MIN_GAP_DAYS = 2             # never suggest another touch within this long of the last one
DRAFT_HOLD_DAYS = 3          # a draft saved this recently is still waiting for a person to send it
REJECT_COOLDOWN_DAYS = 3     # a rejected suggestion is not offered again straight away
REMINDER_LEAD_DAYS = 2       # remind us when the lead is this close to going stale
OPEN_STATUSES = ("todo", "in_progress", "in_review")
DELIVERY_LABELS = {"not_sent": "Saved draft · not sent"}
QUEUE_LIMIT = 25


class NbaError(Exception):
    """A request that can't be honoured. `status` is the HTTP code the route should answer with."""

    def __init__(self, message, status=409, detail=None):
        super().__init__(message)
        self.status = status
        self.detail = detail or {}


def _parse(iso):
    return datetime.fromisoformat(iso) if iso else None


def _days(since, now):
    """Whole calendar days, the same way the app words it (\"8 days ago\"), so what is said and what is counted agree."""
    return max(0, (now.date() - since.date()).days)


def _snippet(text, n=120):
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def threshold_days(db, stage):
    values = settings.get_all(db)
    return values["nba_stale_days_late"] if stage in LATE_STAGES else values["nba_stale_days_early"]


# --- gathering the records ----------------------------------------------------------------------

def _ev(kind, ref, label):
    return {"type": kind, "id": ref, "label": label}


def _conversations(db, contact_id):
    """Each conversation with the contact, with its last real message (internal notes are not messages to or from the customer)."""
    out = []
    for c in db.execute("SELECT * FROM conversations WHERE contact_id = ? ORDER BY last_message_at DESC", (contact_id,)):
        last = db.execute("SELECT * FROM conversation_messages WHERE conversation_id = ? AND direction != 'note' ORDER BY id DESC LIMIT 1", (c["id"],)).fetchone()
        out.append({"row": c, "last": last})
    return out


def _open_tasks(db, contact):
    """Open team tasks linked to the contact, plus unlinked ones whose title names the person or company (so a hand-made task counts too)."""
    marks = ",".join("?" * len(OPEN_STATUSES))
    rows = db.execute(f"SELECT * FROM team_tasks WHERE status IN ({marks}) AND contact_id = ?", (*OPEN_STATUSES, contact["id"])).fetchall()
    seen = {r["id"] for r in rows}
    needles = [n.lower() for n in (contact["name"], contact["company"]) if len(n.strip()) >= 3 and n != "Unknown contact"]
    if needles:
        for r in db.execute(f"SELECT * FROM team_tasks WHERE status IN ({marks}) AND contact_id IS NULL", OPEN_STATUSES):
            text = (r["title"] + " " + r["description"]).lower()
            if r["id"] not in seen and any(n in text for n in needles):
                rows.append(r)
    return rows


def _last_touch(db, contact, convs):
    """The most recent time anyone in the workspace was in touch with them, and what that was."""
    best = None

    def consider(iso, label, evidence):
        nonlocal best
        when = _parse(iso)
        if when and (best is None or when > best[0]):
            best = (when, label, evidence)

    if contact["last_contacted_at"]:
        consider(contact["last_contacted_at"], f"Last contacted {ago(contact['last_contacted_at']).lower()}", _ev("contact", contact["id"], "Contact record · last contacted"))
    row = db.execute("SELECT * FROM crm_activities WHERE contact_id = ? AND kind IN ('email','inquiry') ORDER BY created_at DESC, id DESC LIMIT 1", (contact["id"],)).fetchone()
    if row:
        consider(row["created_at"], f"{'Email sent' if row['kind'] == 'email' else 'Inquiry received'} {ago(row['created_at']).lower()}", _ev("activity", row["id"], row["summary"]))
    for c in convs:
        if c["last"]:
            who = "Their message" if c["last"]["direction"] == "inbound" else "Our reply"
            consider(c["last"]["created_at"], f"{who} on {c['row']['channel']} {ago(c['last']['created_at']).lower()}", _ev("conversation", c["row"]["id"], f"{c['row']['channel']} thread · {c['row']['subject'] or c['row']['customer_name']}"))
    if best is None:
        consider(contact["created_at"], f"Added to the CRM {ago(contact['created_at']).lower()} and nobody has been in touch since", _ev("contact", contact["id"], "Contact record · created"))
    return best


def facts_for(db, contact, convs=None):
    """The verified facts a draft may use. Only what the records contain: nothing is filled in from guesswork."""
    convs = _conversations(db, contact["id"]) if convs is None else convs
    touch = _last_touch(db, contact, convs)
    facts = {"name": contact["name"], "company": contact["company"], "stage": contact["stage"], "plan": contact["plan"] or "",
             "annualPrice": contact["annual_price"], "lastTouch": touch[1]}
    facts["recent"] = [f"{a['kind']}: {_snippet(a['summary'], 140)} ({ago(a['created_at']).lower()})" for a in db.execute(
        "SELECT * FROM crm_activities WHERE contact_id = ? AND kind IN ('email','inquiry','note','stage','webinar') ORDER BY created_at DESC, id DESC LIMIT 4", (contact["id"],))]
    inbound = next((c for c in convs if c["last"] and c["last"]["direction"] == "inbound"), None)
    if inbound:
        facts["lastMessage"] = {"channel": inbound["row"]["channel"], "text": _snippet(inbound["last"]["body"], 200)}
    return facts


# --- the decision -------------------------------------------------------------------------------

def _at(day, hour=10):
    return day.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat(timespec="minutes")


def _result(action, code, title, reasons, evidence, **extra):
    return {"action": action, "code": code, "title": title, "reasons": reasons, "evidence": evidence, "task": None, **extra}


def _no_action(code, reason, evidence, **extra):
    return _result("no_action", code, "No action needed", [reason], evidence, **extra)


def decide(db, contact, now=None):
    """What to do about this contact right now, with the reasons and the records behind them. Pure reading: writes nothing."""
    now = now or datetime.now()
    name, stage = contact["name"], contact["stage"]
    me = _ev("contact", contact["id"], f"{name} · {contact['company']} · {stage}")
    if stage not in crm.PIPELINE:
        return _no_action("closed_stage", f"{name} is marked {stage}; next-best-action only looks at open deals.", [me])

    convs = _conversations(db, contact["id"])
    touch_at, touch_label, touch_ev = _last_touch(db, contact, convs)
    since = _days(touch_at, now)
    limit = threshold_days(db, stage)
    base = {"daysSince": since, "thresholdDays": limit}

    tasks = _open_tasks(db, contact)
    if tasks:
        t = tasks[0]
        due = f", due {day_label(t['due_at'])}" if t["due_at"] else ""
        return _no_action("open_task", f"There is already an open task for {name}: “{t['title']}”{due}. A second one would be a duplicate.",
                          [me, _ev("task", t["id"], t["title"])], **base)

    cutoff = (now - timedelta(days=REJECT_COOLDOWN_DAYS)).isoformat(timespec="seconds")
    rejected = db.execute("SELECT * FROM nba_recommendations WHERE contact_id = ? AND status = 'rejected' AND decided_at >= ? ORDER BY id DESC LIMIT 1", (contact["id"], cutoff)).fetchone()
    if rejected:
        return _no_action("recently_rejected", f"A suggestion for {name} was rejected {ago(rejected['decided_at']).lower()}, so it isn't offered again for {REJECT_COOLDOWN_DAYS} days.",
                          [me, _ev("recommendation", rejected["id"], rejected["title"])], **base)

    waiting = [c for c in convs if c["row"]["status"] != "resolved" and c["last"] and c["last"]["direction"] == "inbound"]
    if waiting:
        c = waiting[0]
        ev = _ev("conversation", c["row"]["id"], f"{c['row']['channel']} thread · {c['row']['subject'] or c['row']['customer_name']}")
        when = ago(c["last"]["created_at"]).lower()
        title = f"Reply to {_first(name)} at {contact['company']}"
        task = {"title": title, "description": f"{name} wrote on {c['row']['channel']} {when} and has not had a reply: “{_snippet(c['last']['body'])}”",
                "priority": "high", "dueAt": (now + timedelta(hours=4)).isoformat(timespec="minutes")}
        return _result("create_task", "unanswered_message", title,
                       [f"{name} wrote on {c['row']['channel']} {when} and nobody has replied yet.", f"They are at the {stage} stage, so a quick answer matters."],
                       [me, ev], task=task, **base)

    if contact["active_conversation"]:
        return _no_action("active_conversation", f"Someone is already talking to {name} (the contact is marked as in an active conversation).", [me, touch_ev], **base)

    hold = (now - timedelta(days=DRAFT_HOLD_DAYS)).isoformat(timespec="seconds")
    held = db.execute("SELECT * FROM nba_recommendations WHERE contact_id = ? AND status = 'approved' AND action = 'prepare_followup_email' AND decided_at >= ? ORDER BY id DESC LIMIT 1", (contact["id"], hold)).fetchone()
    if held:
        return _no_action("draft_waiting", f"A follow-up draft for {name} was saved {ago(held['decided_at']).lower()} and is still waiting to be sent. Another one would be redundant.",
                          [me, _ev("recommendation", held["id"], held["title"])], **base)

    if since < MIN_GAP_DAYS:
        return _no_action("recent_contact", f"{touch_label}. Following up again so soon would be unnecessary.", [me, touch_ev], **base)

    why = [f"{touch_label}.", f"{stage} leads are treated as neglected after {limit} days without contact."]
    if since >= limit:
        why.insert(1, f"That is {since - limit} day{'s' if since - limit != 1 else ''} past the {limit}-day limit for {stage}." if since > limit else f"That reaches the {limit}-day limit for {stage}.")
        if contact["email"] and not contact["marketing_opt_out"]:
            return _result("prepare_followup_email", "stale_email", f"Send a follow-up email to {name}", why[:3], [me, touch_ev], **base)
        if contact["email"]:
            why.append(f"{name} unsubscribed from marketing email, so a call is suggested instead of an email.")
        else:
            why.append(f"There is no email address on record for {name}.")
        if contact["phone"]:
            title, text = f"Call {name} ({contact['company']})", f"Call {name} on {contact['phone']}."
        else:
            title, text = f"Find a way to reach {name} ({contact['company']})", f"There is no phone number or usable email on record for {name}. Find one, then follow up."
        task = {"title": title, "description": text + " " + " ".join(why[:2]), "priority": "high" if stage in LATE_STAGES else "medium",
                "dueAt": _at(now + timedelta(days=1))}
        return _result("create_task", "stale_task", title, why, [me, touch_ev], task=task, **base)

    if limit - since <= REMINDER_LEAD_DAYS:
        due = _parse(_at(touch_at + timedelta(days=limit)))
        if due <= now:
            due = _parse(_at(now + timedelta(days=1)))
        title = f"Check in with {name} ({contact['company']})"
        task = {"title": title, "description": f"{name} will have gone {limit} days without contact on {due.strftime('%b')} {due.day}. Follow up if nobody has been in touch by then.",
                "priority": "medium", "dueAt": due.isoformat(timespec="minutes")}
        return _result("schedule_reminder", "due_soon", title, [f"{touch_label}.",
                       f"{stage} leads go quiet after {limit} days, which is {limit - since} day{'s' if limit - since != 1 else ''} away. A reminder avoids missing it."],
                       [me, touch_ev], task=task, **base)

    return _no_action("not_due", f"{touch_label}. Nothing is due: this stage is only flagged after {limit} days without contact.", [me, touch_ev], **base)


def _first(name):
    return (name or "there").split()[0]


# --- storing and serialising --------------------------------------------------------------------

def _draft_row(db, rec_id):
    return db.execute("SELECT * FROM nba_drafts WHERE recommendation_id = ? ORDER BY version DESC LIMIT 1", (rec_id,)).fetchone()


def serialize_draft(d):
    if d is None:
        return None
    return {"id": d["id"], "version": d["version"], "subject": d["subject"], "body": d["body"], "author": d["author"], "kind": d["kind"],
            "instruction": d["instruction"], "warnings": json.loads(d["warnings_json"]), "saved": bool(d["saved"]), "delivery": d["delivery"],
            "deliveryLabel": DELIVERY_LABELS.get(d["delivery"], "Draft") if d["saved"] else "Draft · not saved yet",
            "sent": d["delivery"] == "sent", "created": day_label(d["created_at"])}


def serialize(db, r):
    contact = db.execute("SELECT name, company FROM contacts WHERE id = ?", (r["contact_id"],)).fetchone()
    draft = _draft_row(db, r["id"]) if r["action"] == "prepare_followup_email" else None
    return {
        "id": r["id"], "contactId": r["contact_id"], "contact": f"{contact['name']} · {contact['company']}" if contact else "",
        "action": r["action"], "actionLabel": ACTIONS[r["action"]], "status": r["status"], "title": r["title"],
        "reasons": json.loads(r["reasons_json"]), "evidence": json.loads(r["evidence_json"]),
        "task": ({"title": r["task_title"], "description": r["task_description"], "priority": r["task_priority"], "dueAt": r["task_due_at"]}
                 if r["action"] != "prepare_followup_email" else None),
        "draft": serialize_draft(draft),
        "draftVersions": db.execute("SELECT COUNT(*) FROM nba_drafts WHERE recommendation_id = ?", (r["id"],)).fetchone()[0] if draft else 0,
        "created": day_label(r["created_at"]), "decidedBy": r["decided_by"], "decided": day_label(r["decided_at"]) if r["decided_at"] else None,
        "decisionNote": r["decision_note"], "result": json.loads(r["result_json"]),
    }


def serialize_decision(d):
    """A suggestion of 'do nothing' is explained but never stored: there is nothing to approve."""
    return {"id": None, "action": "no_action", "actionLabel": "No action needed", "status": "none", "title": d["title"], "reasons": d["reasons"],
            "evidence": d["evidence"], "task": None, "draft": None, "draftVersions": 0, "code": d["code"]}


def _pending(db, contact_id):
    return db.execute("SELECT * FROM nba_recommendations WHERE contact_id = ? AND status = 'pending' ORDER BY id DESC LIMIT 1", (contact_id,)).fetchone()


def _log(db, user, action, rec, result, detail):
    audit.log(db, user, AGENT, action, f"{rec['title']} · rec #{rec['id']}", result, detail, "mail" if rec["action"] == "prepare_followup_email" else "check", None, "action")


def _supersede(db, rec, why):
    db.execute("UPDATE nba_recommendations SET status = 'superseded', decided_by = 'Nexus', decided_at = ?, decision_note = ? WHERE id = ? AND status = 'pending'", (now_iso(), why, rec["id"]))
    db.commit()
    _log(db, "Nexus", "Recommendation superseded", rec, "Superseded", why)


def _store(db, contact, d, user):
    task = d["task"] or {}
    cur = db.execute(
        "INSERT INTO nba_recommendations (contact_id, action, status, title, reasons_json, evidence_json, task_title, task_description, task_priority, task_due_at, created_at) "
        "VALUES (?,?, 'pending', ?,?,?,?,?,?,?,?)",
        (contact["id"], d["action"], d["title"], json.dumps(d["reasons"]), json.dumps(d["evidence"]),
         task.get("title", ""), task.get("description", ""), task.get("priority", "medium"), task.get("dueAt"), now_iso()))
    db.commit()
    rec = db.execute("SELECT * FROM nba_recommendations WHERE id = ?", (cur.lastrowid,)).fetchone()
    _log(db, user, "Recommendation created", rec, "Pending approval", " · ".join(d["reasons"]))
    return rec


def evaluate(db, contact_id, user):
    """The current recommendation for a contact: an existing pending one if it still holds, otherwise a fresh one."""
    contact = db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    if contact is None:
        raise NbaError("Contact not found", 404)
    d = decide(db, contact)
    pending = _pending(db, contact_id)
    if pending and pending["action"] == d["action"]:
        return serialize(db, pending)
    if pending:
        _supersede(db, pending, "No longer applies: " + d["reasons"][0])
    if d["action"] == "no_action":
        return serialize_decision(d)
    return serialize(db, _store(db, contact, d, user))


def queue(db, limit=QUEUE_LIMIT):
    """Open leads that need a follow-up, most neglected first. Reads only: nothing is stored until someone opens a lead."""
    now = datetime.now()
    marks = ",".join("?" * len(crm.PIPELINE))
    out = []
    for c in db.execute(f"SELECT * FROM contacts WHERE stage IN ({marks}) ORDER BY id", crm.PIPELINE):
        d = decide(db, c, now)
        if d["action"] == "no_action":
            continue
        pending = _pending(db, c["id"])
        out.append({"contactId": c["id"], "name": c["name"], "company": c["company"], "stage": c["stage"], "action": d["action"], "actionLabel": ACTIONS[d["action"]],
                    "title": d["title"], "reason": d["reasons"][0], "daysSince": d["daysSince"], "thresholdDays": d["thresholdDays"],
                    "overdueDays": max(0, d["daysSince"] - d["thresholdDays"]), "recommendationId": pending["id"] if pending and pending["action"] == d["action"] else None})
    out.sort(key=lambda r: (r["action"] == "schedule_reminder", -r["overdueDays"], -r["daysSince"]))   # reminders last; then the most overdue
    return out[:limit]


def history(db, contact_id):
    """Every recommendation ever made for the contact, newest first, and the drafts saved against them."""
    recs = db.execute("SELECT * FROM nba_recommendations WHERE contact_id = ? ORDER BY id DESC LIMIT 50", (contact_id,)).fetchall()
    saved = db.execute("SELECT * FROM nba_drafts WHERE contact_id = ? AND saved = 1 ORDER BY id DESC LIMIT 50", (contact_id,)).fetchall()
    return {"recommendations": [serialize(db, r) for r in recs], "savedDrafts": [{**serialize_draft(d), "recommendationId": d["recommendation_id"]} for d in saved]}


def get(db, rec_id):
    r = db.execute("SELECT * FROM nba_recommendations WHERE id = ?", (rec_id,)).fetchone()
    if r is None:
        raise NbaError("Recommendation not found", 404)
    return r


def versions(db, rec_id):
    return [serialize_draft(d) for d in db.execute("SELECT * FROM nba_drafts WHERE recommendation_id = ? ORDER BY version", (rec_id,))]


# --- working on a recommendation ----------------------------------------------------------------

def _require_pending(r):
    if r["status"] != "pending":
        raise NbaError(f"This recommendation was already {r['status']}.", 409)


def _add_draft(db, rec, subject, body, kind, author, warnings, instruction=""):
    n = db.execute("SELECT COALESCE(MAX(version), 0) FROM nba_drafts WHERE recommendation_id = ?", (rec["id"],)).fetchone()[0] + 1
    db.execute("INSERT INTO nba_drafts (recommendation_id, contact_id, version, subject, body, author, kind, instruction, warnings_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
               (rec["id"], rec["contact_id"], n, subject, body, author, kind, instruction, json.dumps(warnings), now_iso()))
    db.commit()
    return _draft_row(db, rec["id"])


def write_draft(db, rec_id, user, instruction=""):
    """Write (or rewrite) the email draft. Each call adds a version; earlier versions stay on record."""
    rec = get(db, rec_id)
    _require_pending(rec)
    if rec["action"] != "prepare_followup_email":
        raise NbaError("Only email recommendations have a draft.", 400)
    contact = db.execute("SELECT * FROM contacts WHERE id = ?", (rec["contact_id"],)).fetchone()
    subject, body, kind, author, warnings, note = nba_draft.generate(db, facts_for(db, contact), json.loads(rec["reasons_json"]), instruction)
    d = _add_draft(db, rec, subject, body, kind, author, warnings, " ".join(str(instruction or "").split())[:nba_draft.MAX_INSTRUCTION])
    first = d["version"] == 1
    _log(db, user, "Draft written" if first else "Draft regenerated", rec, "Draft ready · not sent",
         f"Version {d['version']} by {author}" + (f" · {note}" if note else "") + (f" · asked for: {d['instruction']}" if d["instruction"] else "") +
         (f" · {len(warnings)} warning(s)" if warnings else ""))
    return {**serialize(db, rec), "note": note}


def edit(db, rec_id, body, user):
    """A person's changes. An edited email becomes a new draft version; a task's fields are updated in place."""
    rec = get(db, rec_id)
    _require_pending(rec)
    if rec["action"] == "prepare_followup_email":
        old = _draft_row(db, rec_id)
        subject = " ".join(str(body.get("subject", old["subject"] if old else "")).split())
        text = str(body.get("body", old["body"] if old else "")).strip()
        if not subject or len(subject) > 120:
            raise NbaError("The subject needs 1 to 120 characters.", 400)
        if not text or len(text) > nba_draft.MAX_BODY:
            raise NbaError(f"The email needs 1 to {nba_draft.MAX_BODY:,} characters.", 400)
        if old and subject == old["subject"] and text == old["body"]:
            return serialize(db, rec)
        contact = db.execute("SELECT * FROM contacts WHERE id = ?", (rec["contact_id"],)).fetchone()
        warnings = nba_draft.check(db, facts_for(db, contact), subject, text)
        d = _add_draft(db, rec, subject, text, "user", user, warnings)
        _log(db, user, "Draft edited", rec, "Draft updated · not sent", f"Version {d['version']} by {user}" + (f" · {len(warnings)} warning(s)" if warnings else ""))
        return serialize(db, rec)
    values = {}
    if "title" in body:
        title = str(body["title"] or "").strip()
        if not 1 <= len(title) <= 160:
            raise NbaError("The task title needs 1 to 160 characters.", 400)
        values["task_title"] = title
    if "description" in body:
        text = str(body["description"] or "").strip()
        if len(text) > 4000:
            raise NbaError("Keep the description under 4,000 characters.", 400)
        values["task_description"] = text
    if "priority" in body:
        if body["priority"] not in team.PRIORITIES:
            raise NbaError("Choose low, medium, high, or urgent priority.", 400)
        values["task_priority"] = body["priority"]
    if "dueAt" in body:
        due = str(body["dueAt"] or "").strip()
        try:
            values["task_due_at"] = datetime.fromisoformat(due).isoformat(timespec="minutes") if due else None
        except ValueError:
            raise NbaError("Enter a valid due date and time.", 400) from None
    if not values:
        raise NbaError("Nothing to update.", 400)
    db.execute(f"UPDATE nba_recommendations SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", [*values.values(), rec_id])
    db.commit()
    _log(db, user, "Recommendation edited", rec, "Updated", "Changed: " + ", ".join(k.replace("task_", "") for k in values))
    return serialize(db, get(db, rec_id))


def reject(db, rec_id, note, user):
    """Rejecting runs nothing. The suggestion and its drafts stay on record, unsaved."""
    rec = get(db, rec_id)
    _require_pending(rec)
    note = " ".join(str(note or "").split())[:300]
    db.execute("UPDATE nba_recommendations SET status = 'rejected', decided_by = ?, decided_at = ?, decision_note = ? WHERE id = ?", (user, now_iso(), note, rec_id))
    db.commit()
    _log(db, user, "Recommendation rejected", rec, "Rejected · nothing executed", note or "No reason given")
    return serialize(db, get(db, rec_id))


def approve(db, rec_id, user, acknowledge_warnings=False):
    """Approve and carry out the one thing this recommendation proposes.

    Email: the current draft is filed on the contact as a draft. It is not sent, and the contact is not marked as contacted.
    Task or reminder: a team task is created and linked to the contact. Before either, the checks run again, so a suggestion
    that went stale (someone made the task by hand, or got in touch) is dropped instead of executed.
    """
    rec = get(db, rec_id)
    _require_pending(rec)
    contact = db.execute("SELECT * FROM contacts WHERE id = ?", (rec["contact_id"],)).fetchone()
    now = datetime.now()
    # Re-check against the records as they are now. Pending suggestions are not part of `decide`, so this can't trip on itself.
    d = decide(db, contact, now)
    if d["action"] == "no_action" or d["action"] != rec["action"]:
        why = "No longer needed: " + d["reasons"][0] if d["action"] == "no_action" else "The situation changed, so a different action now applies."
        _supersede(db, rec, why)
        raise NbaError(why + " Nothing was executed.", 409, {"superseded": True, "code": d["code"]})

    if rec["action"] == "prepare_followup_email":
        draft = _draft_row(db, rec_id)
        if draft is None:
            raise NbaError("Write the draft first.", 409)
        warnings = json.loads(draft["warnings_json"])
        if warnings and draft["kind"] != "user":
            raise NbaError("This draft says things no record supports. Edit it or regenerate it before approving.", 409, {"warnings": warnings})
        if warnings and not acknowledge_warnings:
            raise NbaError("This draft still says things no record supports. Fix them, or confirm you have checked them.", 409, {"warnings": warnings, "needsAcknowledgement": True})
        db.execute("UPDATE nba_drafts SET saved = 1 WHERE id = ?", (draft["id"],))
        db.execute("UPDATE nba_recommendations SET status = 'approved', decided_by = ?, decided_at = ?, result_json = ? WHERE id = ?",
                   (user, now_iso(), json.dumps({"draftId": draft["id"], "delivery": "not_sent"}), rec_id))
        db.commit()
        # Filed as a 'draft' activity, deliberately not an 'email' one, and last_contacted_at is left alone.
        crm.log_activity(db, rec["contact_id"], "draft", f"Saved draft email (not sent): {draft['subject']}", author=user)
        _log(db, user, "Draft approved and saved", rec, "Saved · not sent",
             f"Draft v{draft['version']} by {draft['author']} filed on the contact. Nothing was sent" + (" · approver acknowledged warnings" if warnings else ""))
    else:
        assignee = None
        if contact["owner"]:
            try:
                assignee = team.resolve_assignee(db, contact["owner"])
            except ValueError:
                assignee = None
        try:
            task_id = team.create_task(db, title=rec["task_title"], description=rec["task_description"], priority=rec["task_priority"], due_at=rec["task_due_at"],
                                       assignee=assignee, created_by=user, source=f"{AGENT} · rec #{rec_id}", contact_id=rec["contact_id"])
        except ValueError as e:
            raise NbaError(str(e), 400) from None
        db.execute("UPDATE nba_recommendations SET status = 'approved', decided_by = ?, decided_at = ?, result_json = ? WHERE id = ?",
                   (user, now_iso(), json.dumps({"taskId": task_id}), rec_id))
        db.commit()
        crm.log_activity(db, rec["contact_id"], "task", f"{'Reminder' if rec['action'] == 'schedule_reminder' else 'Task'} created: {rec['task_title']}", author=user)
        _log(db, user, "Recommendation approved", rec, "Task created", f"Team task #{task_id}" + (f" due {day_label(rec['task_due_at'])}" if rec["task_due_at"] else ""))
    return serialize(db, get(db, rec_id))
