"""Demo data mirroring the original frontend/src/data/*.js files."""
import json
from datetime import datetime, timedelta

from .ai.tools import INVOICES


def _at(days_ago, hh, mm, ss=0):
    d = datetime.now().replace(hour=hh, minute=mm, second=ss, microsecond=0) - timedelta(days=days_ago)
    return d.isoformat(timespec="seconds")


def _ago(minutes):
    return (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")


AGENTS = [
    # name, type, status, icon, color, last_active, tasks_count
    ("Sales Agent", "Lead research & follow-up", "Active", "users", "", _ago(2), 1284),
    ("Finance Agent", "Invoices & expense operations", "Active", "dollar", "green", _ago(18), 846),
    ("Procurement Agent", "Vendor sourcing & purchasing", "Idle", "file", "orange", _at(1, 16, 32), 392),
    ("Scheduling Agent", "Calendar & meeting coordination", "Active", "calendar", "blue", _ago(6), 2106),
]

TASKS = [
    # id, name, agent, created_by, status, started
    ("NXS-2048", "Follow up with last week’s leads", "Sales Agent", "Sarah Chen", "In Progress", _at(0, 9, 42)),
    ("NXS-2047", "Prepare Q3 expense summary", "Finance Agent", "Maya Patel", "Completed", _at(0, 9, 18)),
    ("NXS-2046", "Schedule design review", "Scheduling Agent", "James Wilson", "Completed", _at(0, 8, 56)),
    ("NXS-2045", "Refund request · INV-2084", "Finance Agent", "Sarah Chen", "Awaiting approval", _at(0, 8, 41)),
    ("NXS-2044", "Find suppliers for packaging", "Procurement Agent", "Ava Thompson", "Failed", _at(1, 16, 32)),
    ("NXS-2043", "Send renewal reminders", "Sales Agent", "James Wilson", "Completed", _at(1, 15, 9)),
    ("NXS-2042", "Weekly pipeline digest", "Sales Agent", "Maya Patel", "Completed", _at(1, 11, 20)),
]

STEPS = {
    "NXS-2048": [
        ("done", "Checked CRM records", "Salesforce demo workspace searched", _at(0, 9, 42, 6), None),
        ("done", "Reviewed 12 leads", "12 records matched · 3 excluded by rules", _at(0, 9, 42, 8), None),
        ("done", "Drafted 9 emails", "Personalized drafts prepared for 9 leads", _at(0, 9, 42, 14), None),
        ("live", "Requested human approval", "Review required before emails are sent", None, None),
        ("pending", "Sending emails", "Runs only after approval", None, None),
    ],
    # (state, name, detail, at, plan_index) - NXS-2045 is a real paused task: approving APR-1048 runs the refund.
    "NXS-2045": [
        ("done", "Retrieve invoice details", "INV-2084 · Northstar Studio · $2,480.00 · Paid (duplicate charge)", _at(0, 8, 41, 2), 0),
        ("live", "Human approval", "Refund exceeds the $1,000.00 review threshold", None, None),
        ("pending", "Issue refund", "", None, 1),
    ],
    "NXS-2044": [
        ("done", "Supplier search started", "Packaging vendors", _at(1, 16, 32, 5), None),
        ("failed", "Supplier search failed", "Vendor directory timed out", _at(1, 16, 32, 20), None),
    ],
}

PLANS = {
    "NXS-2045": (
        {
            "title": "Refund request · INV-2084",
            "agent": "Finance Agent",
            "summary": "Look up the invoice, then refund it.",
            "notes": [],
            "steps": [
                {"name": "Retrieve invoice details", "detail": "Read INV-2084 from billing", "tool": "get_invoice", "args": {"invoice_id": "INV-2084"}},
                {"name": "Issue refund", "detail": "Refund the duplicate payment", "tool": "issue_refund", "args": {"invoice_id": "INV-2084", "amount": 2480.0}},
            ],
        },
        {"approved": [], "awaiting": 1, "invoice": INVOICES["INV-2084"]},
    ),
}

APPROVALS = [
    # id, task, person, initials, agent, description, amount, requested, risk, context
    (
        "APR-1048", "NXS-2045", "Sarah Chen", "SC", "Finance Agent",
        "Issue a refund to <strong>Northstar Studio</strong> for duplicate payment on invoice INV-2084.",
        "$2,480.00", _at(0, 8, 41), "Medium",
        "Two charges matched to the same invoice. Customer account verified in the demo CRM.",
    ),
    (
        "APR-1045", None, "Maya Patel", "MP", "Sales Agent",
        "Send a discounted annual renewal offer to <strong>Juniper Labs</strong> at 22% below list price.",
        "$8,640 / yr", _at(0, 8, 12), "High",
        "Discount exceeds the configured 15% limit. Draft and account history are available for review.",
    ),
]

AUDIT = [
    # ts, actor, agent, action, target, result, detail, icon, task_id, category
    (_at(0, 9, 42, 0), "Sarah Chen", "Nexus", "Task created", "Follow up with last week’s leads", "Success", "Send follow-up emails to leads from last week.", "send", "NXS-2048", "system"),
    (_at(0, 9, 42, 8), "Sales Agent", "Sales Agent", "Search CRM records", "12 lead profiles", "Success", "Sales Agent searched 12 lead profiles", "users", "NXS-2048", "data"),
    (_at(0, 9, 42, 14), "Sales Agent", "Sales Agent", "Drafted emails", "9 lead records", "Success", "9 personalized drafts prepared · not sent", "mail", "NXS-2048", "action"),
    (_at(0, 9, 42, 15), "Sarah Chen", "Sales Agent", "Requested approval", "Outbound emails", "Pending", "Human review required before email delivery", "shield", "NXS-2048", "approval"),
    (_at(0, 8, 41, 0), "Sarah Chen", "Nexus", "Task created", "Refund request · INV-2084", "Success", "Refund the duplicate payment on INV-2084.", "send", "NXS-2045", "system"),
    (_at(0, 8, 41, 2), "Finance Agent", "Finance Agent", "Read invoice", "INV-2084", "Success", "Finance Agent accessed INV-2084 in demo billing", "file", "NXS-2045", "data"),
    (_at(0, 8, 41, 4), "Finance Agent", "Finance Agent", "Requested approval", "Refund · INV-2084", "Pending", "Refund amount exceeds $1,000 review threshold", "shield", "NXS-2045", "approval"),
    (_at(1, 16, 32, 5), "Ava Thompson", "Nexus", "Task created", "Find suppliers for packaging", "Success", "Find suppliers for packaging.", "send", "NXS-2044", "system"),
    (_at(1, 16, 32, 20), "Procurement Agent", "Procurement Agent", "Supplier search", "Packaging vendors", "Failed", "Vendor directory timed out", "search", "NXS-2044", "data"),
]

INTEGRATIONS = [
    # name, description, brand, icon, status, connected
    ("Google Calendar", "Coordinate team schedules and create events.", "google", "calendar", "Connected · Demo state", 1),
    ("Email", "Draft and organize business email safely.", "", "mail", "Not connected", 0),
    ("Slack", "Send updates to your team channels.", "slack", "users", "Not connected", 0),
    ("CRM", "Read and update customer records.", "", "chart", "Connected · Demo state", 1),
    ("Stripe Test Mode", "Review invoices and prepare refunds in test mode.", "stripe", "dollar", "Test mode · Demo state", 1),
]

KNOWLEDGE = [
    ("Sales playbook", "Approved · Updated Oct 8", "Lead qualification, tone, and follow-up guidelines", "book"),
    ("Refund & returns policy", "Approved · Updated Oct 4", "Eligibility, thresholds, and escalation rules", "shield"),
    ("Brand voice guide", "Approved · Updated Sep 28", "How Nexus drafts clear, helpful customer messages", "file"),
]

MESSAGES = {
    "NXS-2048": [
        ("user", "Send follow-up emails to leads from last week. Personalize the message based on their company and where they are in the pipeline.", _at(0, 9, 42, 0)),
        ("agent", "I found **12 leads added last week** in the demo CRM. I’ll review their records, prepare relevant drafts, and pause for your approval before anything is sent.", _at(0, 9, 42, 5)),
        ("agent", "**Progress update**\n9 lead records are eligible. 3 were excluded because they already have an active conversation. Drafts are ready for review.", _at(0, 9, 42, 15)),
    ],
}

OUTPUTS = {
    "NXS-2048": "9 personalized follow-up drafts are ready for review. 3 records were excluded based on the active conversation policy. Emails will not be sent until approved.",
    "NXS-2045": "Duplicate payment of $2,480.00 found on INV-2084. A refund is prepared and waiting for manager approval.",
}

KNOWLEDGE_CONTENT = {
    "Sales playbook": (
        "Lead qualification: a lead is eligible for follow-up if it was added in the last 7 days and has no active conversation. "
        "Follow-up emails must be personalized by company and pipeline stage, stay under 80 words, and end with one clear question. "
        "Discounts up to 15% off list price can be offered by the Sales Agent. Anything above 15% needs manager approval. "
        "All outbound email is reviewed by a manager before it is sent."
    ),
    "Refund & returns policy": (
        "Refunds up to $1,000 can be issued automatically when the invoice shows a duplicate or failed charge. "
        "Refunds above $1,000 need manager approval before any money moves. Refunds above $5,000 are high risk and are escalated. "
        "Refunds are issued to the original payment method and are processed in Stripe test mode in this workspace. "
        "Invoices over $5,000 are reviewed by a manager before they are issued."
    ),
    "Brand voice guide": (
        "Nexus writes clear, warm and direct customer messages. Use the customer's first name, avoid jargon and exclamation marks, "
        "keep emails short, and never promise outcomes we cannot guarantee. Sign off with 'The Nexus team'."
    ),
}

# Baselines for the dashboard tiles that aren't derived from live rows.
METRICS = {"tasks_completed_month": 2847, "time_saved_hours": 186}


def seed_if_empty(db):
    if db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]:
        return

    db.executemany(
        "INSERT INTO agents (name, type, status, icon, color, last_active, tasks_count) VALUES (?,?,?,?,?,?,?)", AGENTS
    )
    agent_ids = {r["name"]: r["id"] for r in db.execute("SELECT id, name FROM agents")}

    for tid, name, agent, by, status, started in TASKS:
        db.execute(
            "INSERT INTO tasks (id, name, agent_id, created_by, status, started_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (tid, name, agent_ids[agent], by, status, started, started),
        )
    for tid, steps in STEPS.items():
        for pos, (state, name, detail, at, plan_index) in enumerate(steps):
            db.execute(
                "INSERT INTO task_steps (task_id, position, plan_index, state, name, detail, at) VALUES (?,?,?,?,?,?,?)",
                (tid, pos, plan_index, state, name, detail, at),
            )
    for tid, (plan, ctx) in PLANS.items():
        db.execute("UPDATE tasks SET plan_json = ?, ctx_json = ? WHERE id = ?", (json.dumps(plan), json.dumps(ctx), tid))

    for tid, msgs in MESSAGES.items():
        db.executemany("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)", [(tid, *m) for m in msgs])
    for tid, out in OUTPUTS.items():
        db.execute("UPDATE tasks SET output = ? WHERE id = ?", (out, tid))

    db.executemany(
        "INSERT INTO approvals (id, task_id, person, initials, agent, description, amount, requested_at, risk, context) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        APPROVALS,
    )
    db.executemany(
        "INSERT INTO audit_log (ts, actor, agent, action, target, result, detail, icon, task_id, category) VALUES (?,?,?,?,?,?,?,?,?,?)", AUDIT
    )
    db.executemany(
        "INSERT INTO integrations (name, description, brand, icon, status, connected) VALUES (?,?,?,?,?,?)", INTEGRATIONS
    )
    db.executemany("INSERT INTO knowledge_sources (name, status, description, icon) VALUES (?,?,?,?)", KNOWLEDGE)
    db.executemany("INSERT INTO metrics (key, value) VALUES (?,?)", METRICS.items())


def backfill_knowledge(db):
    """Databases created before knowledge content existed get it filled in (never overwrites edits)."""
    for name, content in KNOWLEDGE_CONTENT.items():
        db.execute("UPDATE knowledge_sources SET content = ? WHERE name = ? AND content = ''", (content, name))


WORKFLOW_NODES = [
    {"id": "n1", "type": "trigger", "name": "New customer inquiry", "detail": "When a new email arrives", "config": {}},
    {"id": "n2", "type": "retrieval", "name": "Retrieve CRM details", "detail": "Find matching customer records", "config": {"source": "crm"}},
    {"id": "n3", "type": "agent", "name": "AI qualification", "detail": "Classify intent and draft response",
     "config": {"instructions": "Review the customer message and CRM context. Classify the lead and draft a helpful response. Do not send without approval."}},
    {"id": "n4", "type": "condition", "name": "Discount exceeds 15%?", "detail": "Route higher discounts to a manager",
     "config": {"field": "discount_pct", "op": ">", "value": 15, "skip": 1}},
    {"id": "n5", "type": "approval", "name": "Manager approval", "detail": "Required for discounts over 15%",
     "config": {"required": True, "note": "Discount exceeds the configured 15% limit"}},
    {"id": "n6", "type": "action", "name": "Send response", "detail": "Send approved reply via email", "config": {}},
]


def backfill_workflows(db):
    if db.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]:
        return
    db.execute(
        "INSERT INTO workflows (id, name, description, status, agent, nodes_json, updated_by, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        ("WF-1", "Inbound lead qualification", "Qualify inbound inquiries and route large discounts to a manager.", "Draft",
         "Sales Agent", json.dumps(WORKFLOW_NODES), "Sarah Chen", _at(0, 10, 14)),
    )
