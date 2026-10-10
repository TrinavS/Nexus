import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    type        TEXT NOT NULL,
    icon        TEXT NOT NULL,
    color       TEXT NOT NULL DEFAULT '',
    last_active TEXT NOT NULL DEFAULT '',   -- '' = has never run a task
    tasks_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS tasks (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    agent_id    INTEGER REFERENCES agents(id),   -- NULL until the planner picks an agent
    created_by  TEXT NOT NULL,
    status      TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    request     TEXT NOT NULL DEFAULT '',        -- the user's original text
    plan_json   TEXT,                            -- validated plan (agent, steps, args)
    ctx_json    TEXT,                            -- data passed between steps; lets a task resume after approval
    output      TEXT NOT NULL DEFAULT '',
    workflow_id TEXT                             -- set when the task is a run of a workflow
);

CREATE TABLE IF NOT EXISTS task_messages (
    id         INTEGER PRIMARY KEY,
    task_id    TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,                    -- user | agent
    content    TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_steps (
    id       INTEGER PRIMARY KEY,
    task_id  TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    plan_index INTEGER,              -- index into the plan; NULL for system steps (e.g. human approval)
    state    TEXT NOT NULL,          -- done | live | pending | failed | skipped
    name     TEXT NOT NULL,
    detail   TEXT NOT NULL DEFAULT '',
    at       TEXT
);

CREATE TABLE IF NOT EXISTS approvals (
    id           TEXT PRIMARY KEY,
    task_id      TEXT REFERENCES tasks(id),
    person       TEXT NOT NULL,
    initials     TEXT NOT NULL,
    agent        TEXT NOT NULL,
    description  TEXT NOT NULL,
    amount       TEXT NOT NULL,
    risk         TEXT NOT NULL,
    context      TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'pending',   -- pending | approved | rejected
    requested_at TEXT NOT NULL,
    decided_at   TEXT,
    decided_by   TEXT,
    decision_note TEXT NOT NULL DEFAULT '',
    campaign_id  INTEGER                              -- set when the thing awaiting approval is a marketing campaign
);

CREATE TABLE IF NOT EXISTS audit_log (
    id      INTEGER PRIMARY KEY,
    ts      TEXT NOT NULL,
    actor   TEXT NOT NULL,
    agent   TEXT NOT NULL,
    action  TEXT NOT NULL,
    target  TEXT NOT NULL,
    result  TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT '',
    icon    TEXT NOT NULL DEFAULT 'check',
    task_id TEXT,                              -- deliberately no FK: the trail must outlive the task
    category TEXT NOT NULL DEFAULT 'system'    -- approval | data | action | system
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS idx_audit_task ON audit_log(task_id);

-- The audit trail is append-only: the database refuses edits and deletes, whatever the app does.
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;

CREATE TABLE IF NOT EXISTS integrations (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    brand       TEXT NOT NULL DEFAULT '',
    icon        TEXT NOT NULL,
    status      TEXT NOT NULL,
    connected   INTEGER NOT NULL DEFAULT 0,
    used_by     TEXT NOT NULL DEFAULT ''          -- which agents/features rely on this connector
);

CREATE TABLE IF NOT EXISTS knowledge_sources (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    status      TEXT NOT NULL,
    description TEXT NOT NULL,
    icon        TEXT NOT NULL,
    content     TEXT NOT NULL DEFAULT ''          -- the approved text agents may answer from
);

CREATE TABLE IF NOT EXISTS contacts (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    company    TEXT NOT NULL,
    email      TEXT NOT NULL DEFAULT '',
    phone      TEXT NOT NULL DEFAULT '',
    stage      TEXT NOT NULL DEFAULT 'New lead',
    plan       TEXT NOT NULL DEFAULT '',
    annual_price REAL,                                  -- NULL = no plan or price on record
    owner      TEXT NOT NULL DEFAULT '',
    active_conversation INTEGER NOT NULL DEFAULT 0,     -- someone is already talking to them
    source     TEXT NOT NULL DEFAULT 'Manual',
    is_sample  INTEGER NOT NULL DEFAULT 0,              -- part of the removable sample data
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_contacted_at TEXT,
    marketing_opt_out INTEGER NOT NULL DEFAULT 0        -- unsubscribed from marketing email: never sent a campaign
);
CREATE INDEX IF NOT EXISTS idx_contacts_company ON contacts(company COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS crm_activities (
    id         INTEGER PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL,                           -- note | email | inquiry | stage | created
    summary    TEXT NOT NULL,
    task_id    TEXT,                                    -- the task/workflow run that did it, if any
    author     TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_crm_activities_contact ON crm_activities(contact_id);

CREATE TABLE IF NOT EXISTS campaigns (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    goal         TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'draft',   -- draft | pending_approval | running | paused | completed | cancelled
    audience_json TEXT NOT NULL,
    steps_json   TEXT NOT NULL,                   -- [{subject, body, delayDays}]
    snapshot_json TEXT,                           -- contact ids chosen when the campaign was submitted for approval
    approval_id  TEXT,
    review_note  TEXT NOT NULL DEFAULT '',        -- why a manager sent it back
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    launched_at  TEXT,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS enrollments (
    id           INTEGER PRIMARY KEY,
    campaign_id  INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    contact_id   INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'active',  -- active | completed | stopped
    next_step    INTEGER NOT NULL DEFAULT 0,
    next_send_at TEXT,
    stop_reason  TEXT NOT NULL DEFAULT '',
    UNIQUE (campaign_id, contact_id)
);

CREATE TABLE IF NOT EXISTS marketing_messages (
    id           INTEGER PRIMARY KEY,
    campaign_id  INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
    contact_id   INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    step         INTEGER NOT NULL,
    subject      TEXT NOT NULL,
    body         TEXT NOT NULL,
    sent_at      TEXT NOT NULL,
    opened_at    TEXT,                            -- opens, clicks and unsubscribes are simulated (see marketing.py)
    clicked_at   TEXT,
    unsubscribed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_mm_campaign ON marketing_messages(campaign_id);
CREATE INDEX IF NOT EXISTS idx_enroll_due ON enrollments(status, next_send_at);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL                           -- JSON
);

CREATE TABLE IF NOT EXISTS webinars (
    id           INTEGER PRIMARY KEY,
    slug         TEXT NOT NULL UNIQUE,                 -- the public registration link is /w/<slug>
    title        TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    agenda       TEXT NOT NULL DEFAULT '',
    host         TEXT NOT NULL DEFAULT '',
    start_at     TEXT NOT NULL,
    duration_min INTEGER NOT NULL DEFAULT 45,
    capacity     INTEGER NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft',        -- draft | scheduled | live | completed | cancelled
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    published_at TEXT,
    started_at   TEXT,
    ended_at     TEXT
);

CREATE TABLE IF NOT EXISTS webinar_registrants (
    id           INTEGER PRIMARY KEY,
    webinar_id   INTEGER NOT NULL REFERENCES webinars(id) ON DELETE CASCADE,
    contact_id   INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
    name         TEXT NOT NULL,
    email        TEXT NOT NULL,
    company      TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'registered',   -- registered | waitlisted | attended | no_show | cancelled
    source       TEXT NOT NULL DEFAULT 'Registration page',
    question     TEXT NOT NULL DEFAULT '',
    registered_at TEXT NOT NULL,
    attended_at  TEXT,
    minutes_attended INTEGER,
    UNIQUE (webinar_id, email COLLATE NOCASE)
);

CREATE TABLE IF NOT EXISTS webinar_emails (
    id           INTEGER PRIMARY KEY,
    webinar_id   INTEGER NOT NULL REFERENCES webinars(id) ON DELETE CASCADE,
    registrant_id INTEGER REFERENCES webinar_registrants(id) ON DELETE CASCADE,
    kind         TEXT NOT NULL,                        -- confirmation | waitlist | promoted | reminder_1d | reminder_1h | thanks | missed | cancelled
    subject      TEXT NOT NULL,
    body         TEXT NOT NULL,
    sent_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_webinar_emails ON webinar_emails(webinar_id, registrant_id, kind);

CREATE TABLE IF NOT EXISTS conversations (
    id           INTEGER PRIMARY KEY,
    channel      TEXT NOT NULL,                        -- email | whatsapp | webchat | instagram | messenger
    handle       TEXT NOT NULL,                        -- who they are on that channel: email, phone, @name or visitor id (normalised)
    subject      TEXT NOT NULL DEFAULT '',
    contact_id   INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
    customer_name TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'open',         -- open | pending (waiting on the customer) | resolved
    priority     TEXT NOT NULL DEFAULT 'normal',       -- low | normal | high | urgent
    intent       TEXT NOT NULL DEFAULT 'general',
    sentiment    TEXT NOT NULL DEFAULT 'neutral',      -- positive | neutral | negative
    tags_json    TEXT NOT NULL DEFAULT '[]',
    assignee     TEXT NOT NULL DEFAULT '',
    summary      TEXT NOT NULL DEFAULT '',
    analysed_by  TEXT NOT NULL DEFAULT '',             -- the model name, or 'built-in rules'
    locked_json  TEXT NOT NULL DEFAULT '[]',           -- fields a person set by hand (priority, intent, tags): automatic triage leaves them alone
    unread       INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL,
    last_message_at TEXT NOT NULL,
    first_response_at TEXT,
    resolved_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_conv_handle ON conversations(channel, handle);
CREATE INDEX IF NOT EXISTS idx_conv_contact ON conversations(contact_id);

CREATE TABLE IF NOT EXISTS conversation_messages (
    id           INTEGER PRIMARY KEY,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    direction    TEXT NOT NULL,                        -- inbound | outbound | note (internal, never sent)
    author       TEXT NOT NULL,
    body         TEXT NOT NULL,
    ai_drafted   INTEGER NOT NULL DEFAULT 0,           -- an outbound reply that started as an AI draft
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_conv_msgs ON conversation_messages(conversation_id, id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscription (
    id          INTEGER PRIMARY KEY CHECK (id = 1),     -- one subscription per workspace
    plan        TEXT NOT NULL,                          -- free | pro | business
    interval    TEXT NOT NULL,                          -- month | year
    status      TEXT NOT NULL,                          -- active | trialing | past_due
    period_start TEXT NOT NULL,
    period_end  TEXT NOT NULL,
    trial_end   TEXT,
    trial_used  INTEGER NOT NULL DEFAULT 0,
    cancel_at_period_end INTEGER NOT NULL DEFAULT 0,
    pending_plan TEXT,                                  -- a scheduled downgrade
    pending_interval TEXT,
    payment_method TEXT,                                -- JSON: test card brand/last4 only, never a number
    past_due_since TEXT,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invoices (
    id          INTEGER PRIMARY KEY,
    number      TEXT NOT NULL UNIQUE,
    created_at  TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end  TEXT NOT NULL,
    plan        TEXT NOT NULL,
    interval    TEXT NOT NULL,
    lines_json  TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    status      TEXT NOT NULL,                          -- paid | failed
    paid_at     TEXT,
    failure_reason TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS workflows (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'Draft',
    agent       TEXT NOT NULL DEFAULT 'Sales Agent',   -- which agent card a run is attributed to
    nodes_json  TEXT NOT NULL,
    updated_by  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    webhook_token TEXT NOT NULL DEFAULT ''     -- secret an external system sends to trigger an Active workflow
);

-- Inventory: Products & Catalogue
CREATE TABLE IF NOT EXISTS products (
    id              INTEGER PRIMARY KEY,
    sku             TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    category        TEXT NOT NULL DEFAULT '',
    unit_cost       REAL NOT NULL DEFAULT 0,
    sale_price      REAL NOT NULL DEFAULT 0,
    reorder_point   INTEGER NOT NULL DEFAULT 10,
    reorder_qty     INTEGER NOT NULL DEFAULT 50,
    supplier_id     INTEGER REFERENCES suppliers(id),
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_products_sku ON products(sku);
CREATE INDEX IF NOT EXISTS idx_products_category ON products(category);
CREATE INDEX IF NOT EXISTS idx_products_status ON products(status);

-- Inventory: Current stock levels (one row per product)
CREATE TABLE IF NOT EXISTS stock_levels (
    product_id          INTEGER PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE,
    quantity_on_hand    INTEGER NOT NULL DEFAULT 0,
    quantity_reserved   INTEGER NOT NULL DEFAULT 0,
    quantity_available  INTEGER NOT NULL DEFAULT 0,
    last_counted_at     TEXT,
    updated_at          TEXT NOT NULL
);

-- Inventory: Stock movement history (append-only)
CREATE TABLE IF NOT EXISTS stock_movements (
    id                  INTEGER PRIMARY KEY,
    product_id          INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    type                TEXT NOT NULL,
    quantity            INTEGER NOT NULL,
    reason              TEXT NOT NULL,
    reference_id        TEXT,
    reference_type      TEXT,
    unit_cost           REAL,
    created_by          TEXT NOT NULL,
    created_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stock_movements_product ON stock_movements(product_id, created_at);
CREATE INDEX IF NOT EXISTS idx_stock_movements_reference ON stock_movements(reference_id, reference_type);

-- Inventory: Suppliers
CREATE TABLE IF NOT EXISTS suppliers (
    id                  INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    contact_name        TEXT NOT NULL DEFAULT '',
    email               TEXT NOT NULL DEFAULT '',
    phone               TEXT NOT NULL DEFAULT '',
    address             TEXT NOT NULL DEFAULT '',
    lead_time_days      INTEGER NOT NULL DEFAULT 7,
    payment_terms       TEXT NOT NULL DEFAULT 'Net 30',
    status              TEXT NOT NULL DEFAULT 'active',
    notes               TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_suppliers_status ON suppliers(status);

-- Inventory: Purchase Orders
CREATE TABLE IF NOT EXISTS purchase_orders (
    id                  INTEGER PRIMARY KEY,
    po_number           TEXT NOT NULL UNIQUE,
    supplier_id         INTEGER NOT NULL REFERENCES suppliers(id),
    status              TEXT NOT NULL DEFAULT 'draft',
    expected_date       TEXT,
    received_date       TEXT,
    total_amount        REAL NOT NULL DEFAULT 0,
    notes               TEXT NOT NULL DEFAULT '',
    created_by          TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_po_supplier ON purchase_orders(supplier_id, status);
CREATE INDEX IF NOT EXISTS idx_po_status ON purchase_orders(status);

-- Inventory: Purchase Order Items
CREATE TABLE IF NOT EXISTS purchase_order_items (
    id                      INTEGER PRIMARY KEY,
    po_id                   INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    product_id              INTEGER NOT NULL REFERENCES products(id),
    quantity_ordered        INTEGER NOT NULL,
    quantity_received       INTEGER NOT NULL DEFAULT 0,
    unit_cost               REAL NOT NULL,
    received_at             TEXT
);
CREATE INDEX IF NOT EXISTS idx_poi_product ON purchase_order_items(product_id);
CREATE INDEX IF NOT EXISTS idx_poi_po ON purchase_order_items(po_id);

-- Inventory: Inventory Reservations (for sales orders / fulfilment)
CREATE TABLE IF NOT EXISTS inventory_reservations (
    id                  INTEGER PRIMARY KEY,
    product_id          INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    order_id            TEXT NOT NULL,
    order_type          TEXT NOT NULL DEFAULT 'sale',
    quantity            INTEGER NOT NULL,
    status              TEXT NOT NULL DEFAULT 'active',
    expires_at          TEXT,
    created_at          TEXT NOT NULL,
    released_at         TEXT
);
CREATE INDEX IF NOT EXISTS idx_reservations_product ON inventory_reservations(product_id, status);
CREATE INDEX IF NOT EXISTS idx_reservations_order ON inventory_reservations(order_id, order_type);

"""


# Columns added after the first release: (table, column, definition). Applied to existing databases on startup.
MIGRATIONS = [
    ("audit_log", "task_id", "TEXT"),
    ("audit_log", "category", "TEXT NOT NULL DEFAULT 'system'"),
    ("knowledge_sources", "content", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "workflow_id", "TEXT"),
    ("integrations", "used_by", "TEXT NOT NULL DEFAULT ''"),
    ("workflows", "webhook_token", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "marketing_opt_out", "INTEGER NOT NULL DEFAULT 0"),
    ("approvals", "campaign_id", "INTEGER"),
]


def migrate(db):
    for table, column, definition in MIGRATIONS:
        cols = [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]
        if cols and column not in cols:  # empty `cols` means a fresh database; SCHEMA will create it
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def connect(path):
    """Open a connection; also used by the background task runner, which has no request context."""
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def get_db():
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(app):
    """Create tables and seed demo data on first run."""
    from .billing import ensure_subscription
    from .seed import backfill_crm, backfill_inbox, backfill_knowledge, backfill_webhook_tokens, backfill_workflows, seed_if_empty, backfill_inventory

    path = Path(app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        db.execute("PRAGMA journal_mode = WAL")
        migrate(db)
        db.executescript(SCHEMA)
        seed_if_empty(db, app.config["SEED_DEMO_DATA"])
        backfill_knowledge(db)
        backfill_crm(db)
        ensure_subscription(db)
        backfill_workflows(db)
        backfill_webhook_tokens(db)
        backfill_inbox(db)
        backfill_inventory(db)
        db.commit()
