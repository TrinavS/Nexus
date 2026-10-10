"""Seed data.

Base data (agents, connectors, knowledge, the starter workflow) is workspace configuration and is always created.
Demo activity (tasks, approvals, audit events) is only created when SEED_DEMO_DATA=1; tests rely on it.
"""
import json
from datetime import datetime, timedelta

import random
import secrets

from .ai.tools import INVOICES
from . import audit
from .workflows.templates import LEAD_QUALIFICATION


def _at(days_ago, hh, mm, ss=0):
    d = datetime.now().replace(hour=hh, minute=mm, second=ss, microsecond=0) - timedelta(days=days_ago)
    return min(d, datetime.now()).isoformat(timespec="seconds")


def _ago(minutes):
    return (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")


AGENTS = [
    # name, type, icon, color
    ("Sales Agent", "Lead research & follow-up", "users", ""),
    ("Finance Agent", "Invoices & expense operations", "dollar", "green"),
    ("Procurement Agent", "Vendor sourcing & purchasing", "file", "orange"),
    ("Scheduling Agent", "Calendar & meeting coordination", "calendar", "blue"),
]

# Only used with demo data: pretend these agents have history.
DEMO_AGENT_STATS = {"Sales Agent": (1284, _ago(2)), "Finance Agent": (846, _ago(18)),
                    "Procurement Agent": (392, _at(1, 16, 32)), "Scheduling Agent": (2106, _ago(6))}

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
    # name, description, brand, icon, status, connected, used_by
    ("CRM", "Contacts, pipeline and notes. Agents and workflows read from it and write back to it.", "", "chart", "Built in · see the CRM tab", 1, "Sales Agent, Workflows"),
    ("Email", "Draft and send business email.", "", "mail", "Demo outbox · nothing is really sent", 1, "Sales Agent, Workflows"),
    ("Stripe Test Mode", "Look up invoices and issue refunds in test mode.", "stripe", "dollar", "Test mode · demo connector", 1, "Finance Agent"),
    ("Google Calendar", "Create events on the team calendar.", "google", "calendar", "Demo calendar · always on", 1, "Scheduling Agent"),
    ("Slack", "Send updates to your team channels.", "slack", "users", "Coming soon", 0, ""),
]

KNOWLEDGE = [
    ("Sales playbook", "Approved · Built-in", "Lead qualification, tone, and follow-up guidelines", "book"),
    ("Refund & returns policy", "Approved · Built-in", "Eligibility, thresholds, and escalation rules", "shield"),
    ("Brand voice guide", "Approved · Built-in", "How Nexus drafts clear, helpful customer messages", "file"),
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

def seed_if_empty(db, demo=False):
    if not db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]:
        db.executemany("INSERT INTO agents (name, type, icon, color, last_active, tasks_count) VALUES (?,?,?,?,'',0)", AGENTS)
        db.executemany(
            "INSERT INTO integrations (name, description, brand, icon, status, connected, used_by) VALUES (?,?,?,?,?,?,?)", INTEGRATIONS
        )
        db.executemany(
            "INSERT INTO knowledge_sources (name, status, description, icon, content) VALUES (?,?,?,?,?)",
            [(n, s, d, i, KNOWLEDGE_CONTENT[n]) for n, s, d, i in KNOWLEDGE],
        )
    if demo and not db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]:
        _seed_demo_activity(db)


def _seed_demo_activity(db):
    for name, (count, last) in DEMO_AGENT_STATS.items():
        db.execute("UPDATE agents SET tasks_count = ?, last_active = ? WHERE name = ?", (count, last, name))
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
    for ts, actor, agent, action, target, result, detail, icon, task_id, category in AUDIT:
        audit.log(db, actor, agent, action, target, result, detail, icon, task_id, category, ts=ts)


def backfill_knowledge(db):
    """Databases created before knowledge content existed get it filled in (never overwrites edits)."""
    for name, content in KNOWLEDGE_CONTENT.items():
        db.execute("UPDATE knowledge_sources SET content = ? WHERE name = ? AND content = ''", (content, name))


def backfill_workflows(db):
    if db.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]:
        return
    db.execute(
        "INSERT INTO workflows (id, name, description, status, agent, nodes_json, updated_by, updated_at, webhook_token) VALUES (?,?,?,?,?,?,?,?,?)",
        ("WF-1", "Inbound lead qualification", "Qualify inbound inquiries and route large discounts to a manager.", "Draft",
         "Sales Agent", json.dumps(LEAD_QUALIFICATION), "Starter template", _ago(0), secrets.token_urlsafe(24)),
    )


CHANNEL_INTEGRATIONS = [
    # name, description, brand, icon, status, connected, used_by
    ("WhatsApp", "Receive and answer WhatsApp messages in the Inbox.", "whatsapp", "mail", "Simulated channel · messages arrive through the inbox webhook", 1, "Inbox"),
    ("Website Chat", "Chat widget messages from your website land in the Inbox.", "", "mail", "Simulated channel · messages arrive through the inbox webhook", 1, "Inbox"),
    ("Social Messaging", "Instagram and Messenger direct messages in the Inbox.", "", "mail", "Simulated channel · messages arrive through the inbox webhook", 1, "Inbox"),
]


def backfill_inbox(db):
    """Channel connectors and the inbox webhook secret, for databases created before the inbox existed."""
    for row in CHANNEL_INTEGRATIONS:
        if not db.execute("SELECT 1 FROM integrations WHERE name = ?", (row[0],)).fetchone():
            db.execute("INSERT INTO integrations (name, description, brand, icon, status, connected, used_by) VALUES (?,?,?,?,?,?,?)", row)
    db.execute("UPDATE integrations SET used_by = used_by || ', Inbox' WHERE name = 'Email' AND used_by NOT LIKE '%Inbox%'")
    db.execute("INSERT OR IGNORE INTO meta (key, value) VALUES ('inbox_webhook_token', ?)", (secrets.token_urlsafe(24),))


def backfill_webhook_tokens(db):
    """Workflows created before webhook triggers existed get a token."""
    for r in db.execute("SELECT id FROM workflows WHERE webhook_token = ''").fetchall():
        db.execute("UPDATE workflows SET webhook_token = ? WHERE id = ?", (secrets.token_urlsafe(24), r["id"]))


# Sample contacts: the people the demos have always used, now real rows. Removable in one click.
SAMPLE_CONTACTS = [
    # name, company, stage, active_conversation, plan, annual_price, owner
    ("Priya Nair", "Juniper Labs", "Proposal sent", 0, "Growth", 8640, "Maya Patel"),
    ("Tom Becker", "Becker & Sons", "Demo scheduled", 0, "", None, "Sarah Chen"),
    ("Lena Fischer", "Northstar Studio", "Negotiation", 1, "Studio", 4800, "Sarah Chen"),
    ("Marco Rossi", "Rossi Logistics", "New lead", 0, "Starter", 1800, "James Wilson"),
    ("Aisha Khan", "Khan Retail", "Qualified", 0, "", None, "Maya Patel"),
    ("Daniel Park", "Parkline Systems", "Proposal sent", 1, "", None, "James Wilson"),
    ("Sofia Alvarez", "Alvarez Foods", "Demo scheduled", 0, "", None, "Sarah Chen"),
    ("Chris Walker", "Walker Analytics", "New lead", 0, "", None, "Maya Patel"),
    ("Mei Tanaka", "Tanaka Design", "Qualified", 0, "", None, "James Wilson"),
    ("Oliver Grant", "Grant Freight", "Negotiation", 1, "", None, "Sarah Chen"),
    ("Hannah Cole", "Cole Fitness", "Proposal sent", 0, "", None, "Maya Patel"),
    ("Yusuf Demir", "Demir Textiles", "New lead", 0, "", None, "James Wilson"),
]


def backfill_crm(db):
    """First run only: create the sample contacts. Removing them later does not bring them back."""
    if db.execute("SELECT 1 FROM meta WHERE key = 'crm_sample_seeded'").fetchone():
        return
    if not db.execute("SELECT COUNT(*) FROM contacts").fetchone()[0]:
        for i, (name, company, stage, active, plan, price, owner) in enumerate(SAMPLE_CONTACTS):
            created = (datetime.now() - timedelta(days=i % 6, hours=i)).isoformat(timespec="seconds")
            contacted = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds") if active else None
            first = name.split()[0].lower()
            slug = company.lower().replace("&", "and").replace(" ", "").replace(".", "")
            db.execute(
                "INSERT INTO contacts (name, company, email, stage, plan, annual_price, owner, active_conversation, source, is_sample, "
                "created_at, updated_at, last_contacted_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (name, company, f"{first}@{slug}.example", stage, plan, price, owner, active, "Sample data", 1, created, created, contacted),
            )
    db.execute("INSERT INTO meta (key, value) VALUES ('crm_sample_seeded', '1')")
    db.execute("UPDATE integrations SET description = ?, status = ? WHERE name = 'CRM'",
               ("Contacts, pipeline and notes. Agents and workflows read from it and write back to it.", "Built in · see the CRM tab"))


# Inventory seed data
INVENTORY_SUPPLIERS = [
    # name, contact_name, email, phone, address, lead_time_days, payment_terms, status, notes
    ("PackRight Supplies", "John Packer", "john@packright.example", "555-0100", "100 Industrial Blvd, Springfield", 5, "Net 30", "active", "Eco corrugated boxes specialist"),
    ("GreenWrap Co.", "Sarah Green", "sarah@greenwrap.example", "555-0200", "200 Recycle Way, Greenfield", 7, "Net 30", "active", "Recycled mailers and sustainable packaging"),
    ("BoxHub", "Mike Boxer", "mike@boxhub.example", "555-0300", "300 Carton Court, Boxville", 10, "Net 45", "active", "Custom-printed cartons and bulk orders"),
    ("OfficePro Distributors", "Lisa Office", "lisa@officepro.example", "555-0400", "400 Supply St, Officetown", 3, "Net 15", "active", "General office supplies and stationery"),
]

INVENTORY_PRODUCTS = [
    # sku, name, description, category, unit_cost, sale_price, reorder_point, reorder_qty, supplier_name, status
    ("BOX-001", "Corrugated Box 12x12x12", "Standard corrugated shipping box", "Packaging", 0.42, 0.85, 50, 200, "PackRight Supplies", "active"),
    ("BOX-002", "Corrugated Box 18x18x24", "Large corrugated shipping box", "Packaging", 0.68, 1.35, 30, 100, "PackRight Supplies", "active"),
    ("MW-001", "Recycled Mailer 6x9", "Eco-friendly poly mailer", "Packaging", 0.31, 0.65, 100, 500, "GreenWrap Co.", "active"),
    ("MW-002", "Recycled Mailer 10x13", "Large eco-friendly poly mailer", "Packaging", 0.45, 0.95, 80, 300, "GreenWrap Co.", "active"),
    ("CTN-001", "Custom Printed Carton 12x12", "Branded carton with logo print", "Packaging", 0.58, 1.50, 20, 100, "BoxHub", "active"),
    ("CTN-002", "Custom Printed Carton 24x18", "Large branded carton", "Packaging", 0.92, 2.25, 15, 50, "BoxHub", "active"),
    ("PEN-001", "Ballpoint Pens (box of 50)", "Standard blue ballpoint pens", "Office Supplies", 8.50, 18.00, 20, 100, "OfficePro Distributors", "active"),
    ("PAD-001", "Legal Pads (dozen)", "Yellow legal writing pads", "Office Supplies", 12.00, 24.00, 15, 60, "OfficePro Distributors", "active"),
    ("TAPE-001", "Packing Tape 2in x 110yd", "Clear packing tape rolls", "Packaging", 1.25, 2.95, 40, 200, "PackRight Supplies", "active"),
    ("LABEL-001", "Shipping Labels 4x6 (roll of 500)", "Thermal shipping labels", "Packaging", 18.00, 35.00, 10, 50, "PackRight Supplies", "active"),
]

INVENTORY_STOCK = [
    # sku, quantity_on_hand, quantity_reserved
    ("BOX-001", 150, 12),
    ("BOX-002", 45, 5),
    ("MW-001", 300, 25),
    ("MW-002", 95, 8),
    ("CTN-001", 8, 2),
    ("CTN-002", 22, 0),
    ("PEN-001", 85, 10),
    ("PAD-001", 40, 5),
    ("TAPE-001", 180, 15),
    ("LABEL-001", 5, 1),
]

INVENTORY_MOVEMENTS = [
    # product_sku, type, quantity, reason, reference_id, reference_type, unit_cost, created_by, created_at
    ("BOX-001", "in", 200, "purchase", "PO-2024-001", "purchase_order", 0.42, "Ava Thompson", _at(10, 9, 0)),
    ("BOX-001", "out", 50, "sale", "SO-1001", "sales_order", 0.42, "Sales Agent", _at(5, 14, 0)),
    ("BOX-002", "in", 100, "purchase", "PO-2024-001", "purchase_order", 0.68, "Ava Thompson", _at(10, 9, 0)),
    ("BOX-002", "out", 55, "sale", "SO-1002", "sales_order", 0.68, "Sales Agent", _at(3, 11, 0)),
    ("MW-001", "in", 500, "purchase", "PO-2024-002", "purchase_order", 0.31, "Ava Thompson", _at(8, 10, 0)),
    ("MW-001", "out", 200, "sale", "SO-1003", "sales_order", 0.31, "Sales Agent", _at(2, 16, 0)),
    ("CTN-001", "in", 50, "purchase", "PO-2024-003", "purchase_order", 0.58, "Ava Thompson", _at(12, 9, 0)),
    ("CTN-001", "out", 42, "sale", "SO-1004", "sales_order", 0.58, "Sales Agent", _at(1, 10, 0)),
    ("LABEL-001", "in", 50, "purchase", "PO-2024-004", "purchase_order", 18.00, "Ava Thompson", _at(15, 9, 0)),
    ("LABEL-001", "out", 45, "sale", "SO-1005", "sales_order", 18.00, "Sales Agent", _at(0, 14, 0)),
]


def backfill_inventory(db):
    """Seed inventory with demo suppliers, products, stock, and movements."""
    if db.execute("SELECT 1 FROM meta WHERE key = 'inventory_seeded'").fetchone():
        return
    
    now = datetime.now().isoformat(timespec="seconds")
    
    # Insert suppliers
    supplier_ids = {}
    for name, contact, email, phone, address, lead_time, terms, status, notes in INVENTORY_SUPPLIERS:
        cur = db.execute(
            "INSERT INTO suppliers (name, contact_name, email, phone, address, lead_time_days, payment_terms, status, notes, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (name, contact, email, phone, address, lead_time, terms, status, notes, now, now)
        )
        supplier_ids[name] = cur.lastrowid
    
    # Insert products
    product_ids = {}
    for sku, name, desc, category, unit_cost, sale_price, reorder_point, reorder_qty, supplier_name, status in INVENTORY_PRODUCTS:
        supplier_id = supplier_ids.get(supplier_name)
        cur = db.execute(
            "INSERT INTO products (sku, name, description, category, unit_cost, sale_price, reorder_point, reorder_qty, supplier_id, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (sku, name, desc, category, unit_cost, sale_price, reorder_point, reorder_qty, supplier_id, status, now, now)
        )
        product_ids[sku] = cur.lastrowid
    
    # Insert stock levels
    for sku, on_hand, reserved in INVENTORY_STOCK:
        product_id = product_ids.get(sku)
        if product_id:
            available = on_hand - reserved
            db.execute(
                "INSERT INTO stock_levels (product_id, quantity_on_hand, quantity_reserved, quantity_available, updated_at) "
                "VALUES (?,?,?,?,?)",
                (product_id, on_hand, reserved, available, now)
            )
    
    # Insert stock movements
    for sku, mtype, qty, reason, ref_id, ref_type, unit_cost, created_by, created_at in INVENTORY_MOVEMENTS:
        product_id = product_ids.get(sku)
        if product_id:
            db.execute(
                "INSERT INTO stock_movements (product_id, type, quantity, reason, reference_id, reference_type, unit_cost, created_by, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (product_id, mtype, qty, reason, ref_id, ref_type, unit_cost, created_by, created_at)
            )
    
    db.execute("INSERT INTO meta (key, value) VALUES ('inventory_seeded', '1')")
    db.commit()


# Product catalog used by the predictive demand forecast. Always present; the orders that give it history are demo-only.
PRODUCTS = [
    # sku, name, category, price, stock
    ("ST-01", "Everyday Tote", "Bags", 48, 84),
    ("BT-04", "Studio Bottle", "Drinkware", 36, 12),
    ("AC-12", "Canvas Pouch", "Accessories", 22, 7),
    ("WT-09", "Weekend Cap", "Apparel", 32, 45),
]

_DEMO_SOURCES = ["Online store", "Online store", "Online store", "Wholesale", "Retail"]


def backfill_order_data(db, demo=False):
    """Seed the product catalog on first run; add demo order history only when demo data is enabled."""
    if not db.execute("SELECT COUNT(*) FROM store_products").fetchone()[0]:
        db.executemany("INSERT INTO store_products (sku, name, category, price, stock) VALUES (?,?,?,?,?)", PRODUCTS)
    if not demo or db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]:
        return

    rng = random.Random(20261010)              # deterministic so the demo looks the same on every machine
    skus = [p[0] for p in PRODUCTS]
    prices = {p[0]: p[3] for p in PRODUCTS}
    counter = 2000

    def place(when, seasonal, qty_bump=0):
        nonlocal counter
        counter += 1
        paid = "Paid" if rng.random() < 0.85 else "Pending"
        db.execute(
            "INSERT INTO orders (number, customer, email, source, status, payment, created_at) VALUES (?,?,?,?,?,?,?)",
            (f"NS-{counter}", f"Demo customer {counter}", f"customer{counter}@example.com", rng.choice(_DEMO_SOURCES),
             "Delivered", paid, when.isoformat(timespec="seconds")),
        )
        order_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        for sku in rng.sample(skus, rng.randint(1, min(2, len(skus)))):
            qty = max(1, round(rng.randint(1, 3) * seasonal) + qty_bump)
            db.execute("INSERT INTO order_items (order_id, sku, qty, price) VALUES (?,?,?,?)", (order_id, sku, qty, prices[sku]))

    for days_ago in range(119, -1, -1):
        day = datetime.now() - timedelta(days=days_ago)
        seasonal = 1.0 + 0.35 * ((days_ago % 30) < 10)     # a gentle monthly bump so a trend is visible
        spike = days_ago in (37, 84)                       # two busy days so anomaly detection has something to find
        for _ in range(rng.randint(0, 3) + (12 if spike else 0)):
            when = day.replace(hour=rng.randint(8, 20), minute=rng.randint(0, 59), second=0, microsecond=0)
            place(when, seasonal, qty_bump=6 if spike else 0)


def backfill_stage_history(db):
    """Rebuild each contact's stage history from what the CRM timeline already says (once), so older data counts in analytics."""
    if db.execute("SELECT 1 FROM meta WHERE key = 'stage_history_backfilled'").fetchone():
        return
    for c in db.execute("SELECT id, stage, created_at FROM contacts").fetchall():
        moves = db.execute("SELECT summary, created_at FROM crm_activities WHERE contact_id = ? AND kind = 'stage' AND summary LIKE 'Stage: % → %' ORDER BY created_at, id", (c["id"],)).fetchall()
        parsed = [(m["summary"][7:].split(" → ", 1), m["created_at"]) for m in moves]
        first = parsed[0][0][0] if parsed else c["stage"]
        db.execute("INSERT INTO stage_history (contact_id, from_stage, to_stage, at, by) VALUES (?,?,?,?,?)", (c["id"], None, first, c["created_at"], "Backfill"))
        for (a, b), at in parsed:
            db.execute("INSERT INTO stage_history (contact_id, from_stage, to_stage, at, by) VALUES (?,?,?,?,?)", (c["id"], a, b, at, "Backfill"))
    db.execute("INSERT INTO meta (key, value) VALUES ('stage_history_backfilled', '1')")
