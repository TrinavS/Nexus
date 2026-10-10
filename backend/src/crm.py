"""The workspace CRM: contacts, a sales pipeline, and a timeline per contact.

Agents and workflows read and write through these helpers, so what they do shows up in the CRM tab.
"""
from datetime import datetime, timedelta

from . import events
from .timefmt import ago, day_label, now_iso

STAGES = ("New lead", "Qualified", "Demo scheduled", "Proposal sent", "Negotiation", "Customer", "Lost")
PIPELINE = STAGES[:5]            # the open stages: people we are still working to win
RECENT_DAYS = 7                  # "last week's leads", and "contacted this week"


def days_ago_iso(days):
    return (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")


def serialize(r):
    return {
        "id": r["id"], "name": r["name"], "company": r["company"], "email": r["email"], "phone": r["phone"],
        "stage": r["stage"], "plan": r["plan"], "annualPrice": r["annual_price"], "owner": r["owner"],
        "activeConversation": bool(r["active_conversation"]), "marketingOptOut": bool(r["marketing_opt_out"]), "source": r["source"], "isSample": bool(r["is_sample"]),
        "created": day_label(r["created_at"]),
        "lastContacted": ago(r["last_contacted_at"]) if r["last_contacted_at"] else "Never",
    }


def find_by_company(db, company):
    """Best match for a company name: prefer a record that has a plan and price, then the most recently touched."""
    return db.execute(
        "SELECT * FROM contacts WHERE company = ? COLLATE NOCASE ORDER BY (annual_price IS NOT NULL) DESC, updated_at DESC LIMIT 1",
        (company.strip(),),
    ).fetchone()


def log_activity(db, contact_id, kind, summary, task_id=None, author="Nexus"):
    db.execute(
        "INSERT INTO crm_activities (contact_id, kind, summary, task_id, author, created_at) VALUES (?,?,?,?,?,?)",
        (contact_id, kind, summary, task_id, author, now_iso()),
    )
    db.commit()


def touch_contacted(db, contact_id):
    now = now_iso()
    db.execute("UPDATE contacts SET last_contacted_at = ?, updated_at = ? WHERE id = ?", (now, now, contact_id))
    db.commit()


def add_lead(db, company, name="", email="", source="Manual", owner=""):
    now = now_iso()
    cur = db.execute(
        "INSERT INTO contacts (name, company, email, stage, owner, source, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (name or "Unknown contact", company.strip(), email, "New lead", owner, source, now, now),
    )
    db.commit()
    record_stage(db, cur.lastrowid, None, "New lead", owner or "System")
    announce_created(db, cur.lastrowid)
    return cur.lastrowid


def add_contact(db, name, company, email="", phone="", stage="New lead", owner="", source="Manual", action_id=None):
    if action_id:
        existing = db.execute("SELECT id FROM contacts WHERE action_id = ?", (action_id,)).fetchone()
        if existing:
            return existing["id"]
    now = now_iso()
    cur = db.execute(
        "INSERT INTO contacts (name, company, email, phone, stage, owner, source, created_at, updated_at, action_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (name, company, email, phone, stage, owner, source, now, now, action_id),
    )
    db.commit()
    record_stage(db, cur.lastrowid, None, stage, owner or "System")
    announce_created(db, cur.lastrowid)
    return cur.lastrowid


def record_stage(db, contact_id, from_stage, to_stage, by=""):
    """Remember that a contact entered a stage (analytics reads conversion and time-in-stage from this)."""
    db.execute("INSERT INTO stage_history (contact_id, from_stage, to_stage, at, by) VALUES (?,?,?,?,?)", (contact_id, from_stage, to_stage, now_iso(), by))
    db.commit()


def set_stage(db, contact_id, from_stage, to_stage, author, why=""):
    """Move a contact to a stage everywhere it needs recording: the row, the history, the timeline and the workflow event."""
    db.execute("UPDATE contacts SET stage = ?, updated_at = ? WHERE id = ?", (to_stage, now_iso(), contact_id))
    db.commit()
    record_stage(db, contact_id, from_stage, to_stage, author)
    log_activity(db, contact_id, "stage", f"Stage: {from_stage} → {to_stage}" + (f" ({why})" if why else ""), author=author)
    r = db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    events.emit(db, "contact.stage_changed", {"contact_id": contact_id, "name": r["name"], "company": r["company"], "email": r["email"], "from_stage": from_stage, "stage": to_stage, "owner": r["owner"]})


def announce_created(db, contact_id):
    """Tell the workflow engine a contact now exists."""
    r = db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    events.emit(db, "contact.created", {"contact_id": r["id"], "name": r["name"], "company": r["company"], "email": r["email"], "phone": r["phone"],
                                        "stage": r["stage"], "source": r["source"], "owner": r["owner"]})


def match_stage(text):
    """A stage name from loose text ('proposal sent', 'negotiation'), or None."""
    text = (text or "").strip().lower()
    return next((s for s in STAGES if s.lower() == text), None)
