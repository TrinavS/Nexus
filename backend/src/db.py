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
    workflow_id TEXT,                            -- set when the task is a run of a workflow
    plan_version INTEGER NOT NULL DEFAULT 1,     -- which version of the plan is current (editing a plan makes a new version)
    plan_hash   TEXT                             -- fingerprint of the current plan; approvals are bound to it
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
    at       TEXT,
    attempt  INTEGER NOT NULL DEFAULT 1,
    retry_safe INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    finished_at TEXT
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
    campaign_id  INTEGER,                             -- set when the thing awaiting approval is a marketing campaign
    run_id       INTEGER,                             -- set when it is a step of an automation run
    plan_hash    TEXT,                                -- the exact plan version this approval was requested for
    plan_version INTEGER,
    step_index   INTEGER                              -- which step of the plan it covers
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
    category TEXT NOT NULL DEFAULT 'system',   -- approval | data | action | system
    previous_hash TEXT NOT NULL DEFAULT '',
    event_hash TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts);
CREATE INDEX IF NOT EXISTS idx_audit_task ON audit_log(task_id);

-- The audit trail is append-only: the database refuses edits and deletes, whatever the app does.
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_validate_insert BEFORE INSERT ON audit_log
WHEN NEW.event_hash = '' OR length(NEW.event_hash) != 64
  OR NEW.previous_hash != COALESCE((SELECT event_hash FROM audit_log ORDER BY id DESC LIMIT 1), '')
  OR NEW.id != COALESCE((SELECT MAX(id) + 1 FROM audit_log), 1)
BEGIN SELECT RAISE(ABORT, 'audit_log insert must extend the event hash chain'); END;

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

CREATE TABLE IF NOT EXISTS stage_history (             -- every time a contact enters a pipeline stage (from_stage is NULL for the stage they were created in)
    id         INTEGER PRIMARY KEY,
    contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    from_stage TEXT,
    to_stage   TEXT NOT NULL,
    at         TEXT NOT NULL,
    by         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_stage_history_contact ON stage_history(contact_id, id);
CREATE INDEX IF NOT EXISTS idx_stage_history_to ON stage_history(to_stage, at);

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
    completed_at TEXT,
    origin_task_id TEXT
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
    ended_at     TEXT,
    origin_task_id TEXT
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

CREATE TABLE IF NOT EXISTS customer_invoices (         -- invoices the workspace issues to ITS customers (not Nexus's own subscription invoices)
    id           INTEGER PRIMARY KEY,
    number       TEXT NOT NULL UNIQUE,
    customer     TEXT NOT NULL,
    contact_id   INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
    amount_cents INTEGER NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'issued',       -- issued | refunded
    created_by   TEXT NOT NULL,
    created_at   TEXT NOT NULL,
    task_id      TEXT
);

CREATE TABLE IF NOT EXISTS workflow_runs (             -- one execution of an automation (the original inquiry workflows keep using `tasks`)
    id           INTEGER PRIMARY KEY,
    workflow_id  TEXT NOT NULL,                        -- no FK: the history outlives a deleted workflow
    workflow_name TEXT NOT NULL,
    status       TEXT NOT NULL,                        -- queued | running | waiting | completed | failed | cancelled | rejected
    waiting_for  TEXT NOT NULL DEFAULT '',             -- delay | retry | approval, while status = waiting
    trigger_type TEXT NOT NULL,                        -- manual | webhook | schedule | event
    trigger_label TEXT NOT NULL DEFAULT '',
    trigger_json TEXT NOT NULL,
    ctx_json     TEXT NOT NULL,
    program_json TEXT NOT NULL,                        -- the compiled steps as they were when the run began
    settings_json TEXT NOT NULL,
    pc           INTEGER NOT NULL DEFAULT 0,
    attempt      INTEGER NOT NULL DEFAULT 0,           -- tries made so far at the current step
    resume_at    TEXT,
    depth        INTEGER NOT NULL DEFAULT 0,           -- how many automations deep this run is (guards against loops)
    created_by   TEXT NOT NULL,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    error        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_wruns_wf ON workflow_runs(workflow_id, id);
CREATE INDEX IF NOT EXISTS idx_wruns_due ON workflow_runs(status, resume_at);

CREATE TABLE IF NOT EXISTS workflow_run_steps (        -- the execution log
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER NOT NULL REFERENCES workflow_runs(id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,
    step_id      TEXT NOT NULL,
    name         TEXT NOT NULL,
    kind         TEXT NOT NULL,                        -- action | condition | delay | approval
    state        TEXT NOT NULL,                        -- done | failed | waiting | retrying | skipped
    detail       TEXT NOT NULL DEFAULT '',
    attempt      INTEGER NOT NULL DEFAULT 1,
    started_at   TEXT NOT NULL,
    finished_at  TEXT
);
CREATE INDEX IF NOT EXISTS idx_wrsteps ON workflow_run_steps(run_id, seq);

CREATE TABLE IF NOT EXISTS workflow_emails (           -- emails sent by automations (simulated; they count toward the plan's email allowance)
    id           INTEGER PRIMARY KEY,
    run_id       INTEGER,
    to_email     TEXT NOT NULL,
    subject      TEXT NOT NULL,
    body         TEXT NOT NULL,
    contact_id   INTEGER REFERENCES contacts(id) ON DELETE SET NULL,
    sent_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id           INTEGER PRIMARY KEY,
    level        TEXT NOT NULL DEFAULT 'info',         -- info | warning | critical
    title        TEXT NOT NULL,
    body         TEXT NOT NULL DEFAULT '',
    link         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL,
    read_at      TEXT
);

CREATE TABLE IF NOT EXISTS team_members (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email      TEXT NOT NULL DEFAULT '',
    role       TEXT NOT NULL DEFAULT 'Team member',
    active     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'todo',
    priority    TEXT NOT NULL DEFAULT 'medium',
    due_at      TEXT,
    assignee_id INTEGER REFERENCES team_members(id) ON DELETE SET NULL,
    created_by  TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'Manual',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    completed_at TEXT,
    contact_id  INTEGER REFERENCES contacts(id) ON DELETE SET NULL     -- the CRM contact this task is about, if any
);
CREATE INDEX IF NOT EXISTS idx_team_tasks_status ON team_tasks(status, due_at);
CREATE INDEX IF NOT EXISTS idx_team_tasks_assignee ON team_tasks(assignee_id, status);

CREATE TABLE IF NOT EXISTS team_task_comments (
    id         INTEGER PRIMARY KEY,
    task_id    INTEGER NOT NULL REFERENCES team_tasks(id) ON DELETE CASCADE,
    author     TEXT NOT NULL,
    member_id  INTEGER REFERENCES team_members(id) ON DELETE SET NULL,
    body       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_team_task_comments ON team_task_comments(task_id, id);

CREATE TABLE IF NOT EXISTS team_task_approvals (
    id           INTEGER PRIMARY KEY,
    task_id      INTEGER NOT NULL REFERENCES team_tasks(id) ON DELETE CASCADE,
    status       TEXT NOT NULL DEFAULT 'pending',
    requested_by TEXT NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    requested_at TEXT NOT NULL,
    decided_by   TEXT,
    decided_at   TEXT,
    decision_note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_team_task_approvals ON team_task_approvals(status, requested_at);

CREATE TABLE IF NOT EXISTS action_plans (              -- every version of every plan an agent proposed (the history is never edited)
    id         INTEGER PRIMARY KEY,
    task_id    TEXT NOT NULL,
    version    INTEGER NOT NULL,
    hash       TEXT NOT NULL,
    plan_json  TEXT NOT NULL,
    reason     TEXT NOT NULL DEFAULT '',              -- planned | edited
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (task_id, version)
);

CREATE TABLE IF NOT EXISTS action_executions (         -- what actually happened, step by step, tied to the plan version and approval it ran under
    id          INTEGER PRIMARY KEY,
    task_id     TEXT NOT NULL,
    plan_version INTEGER NOT NULL,
    plan_hash   TEXT NOT NULL,
    step_index  INTEGER NOT NULL,
    tool        TEXT NOT NULL,
    title       TEXT NOT NULL,
    args_json   TEXT NOT NULL,
    status      TEXT NOT NULL,                        -- completed | failed | blocked
    verification TEXT NOT NULL,                       -- verified | unverified | failed | not_applicable
    verification_detail TEXT NOT NULL DEFAULT '',
    result      TEXT NOT NULL DEFAULT '',
    approval_id TEXT,
    executed_by TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_exec_task ON action_executions(task_id, id);
CREATE INDEX IF NOT EXISTS idx_exec_tool ON action_executions(tool, finished_at);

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
    webhook_token TEXT NOT NULL DEFAULT '',    -- secret an external system sends to trigger an Active workflow
    trigger_kind TEXT,                         -- automations: manual | webhook | schedule | event (NULL for the original inquiry workflows)
    trigger_event TEXT,
    next_run_at TEXT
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

-- Store catalogue + recorded sales (the Orders page and the predictive demand forecast).
-- Kept apart from the inventory `products` catalogue above, which tracks cost, reorder points and stock levels.
CREATE TABLE IF NOT EXISTS store_products (
    id       INTEGER PRIMARY KEY,
    sku      TEXT NOT NULL UNIQUE,
    name     TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    price    REAL NOT NULL DEFAULT 0,
    stock    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS orders (               -- recorded sales used by the predictive analytics demand forecast
    id          INTEGER PRIMARY KEY,
    number      TEXT NOT NULL UNIQUE,
    customer    TEXT NOT NULL,
    email       TEXT NOT NULL DEFAULT '',
    source      TEXT NOT NULL DEFAULT 'Online store',
    status      TEXT NOT NULL DEFAULT 'New',
    payment     TEXT NOT NULL DEFAULT 'Pending',  -- Paid | Pending | Refunded
    campaign_id INTEGER,
    created_at  TEXT NOT NULL,
    assignee    TEXT NOT NULL DEFAULT '',          -- who is fulfilling it
    billing_synced INTEGER NOT NULL DEFAULT 0,
    shipment_json TEXT,                            -- {carrier, tracking, stage, updated} once a label exists
    campaign_name TEXT NOT NULL DEFAULT '',
    is_sample   INTEGER NOT NULL DEFAULT 0,        -- the example orders the Orders page shows until you remove them
    contact_id  INTEGER REFERENCES contacts(id) ON DELETE SET NULL   -- the CRM contact who bought
);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);

CREATE TABLE IF NOT EXISTS order_items (
    id       INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    sku      TEXT NOT NULL,
    qty      INTEGER NOT NULL DEFAULT 1,
    price    REAL NOT NULL DEFAULT 0,
    name     TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_order_items_sku ON order_items(sku);

CREATE TABLE IF NOT EXISTS order_notifications (     -- updates sent to customers about their orders
    id       INTEGER PRIMARY KEY,
    order_number TEXT NOT NULL,
    customer TEXT NOT NULL,
    type     TEXT NOT NULL,
    channel  TEXT NOT NULL DEFAULT 'Email',
    label    TEXT NOT NULL DEFAULT '',             -- the time as the page showed it
    status   TEXT NOT NULL DEFAULT 'Delivered',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nba_recommendations (       -- next-best-action suggestions. Nothing here runs until a person approves it.
    id          INTEGER PRIMARY KEY,
    contact_id  INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    action      TEXT NOT NULL,                         -- create_task | prepare_followup_email | schedule_reminder
    status      TEXT NOT NULL DEFAULT 'pending',       -- pending | approved | rejected | superseded
    title       TEXT NOT NULL,
    reasons_json  TEXT NOT NULL DEFAULT '[]',          -- why, in plain words
    evidence_json TEXT NOT NULL DEFAULT '[]',          -- the business records the reasons rest on
    task_title  TEXT NOT NULL DEFAULT '',              -- for task and reminder actions: what would be created (editable until approved)
    task_description TEXT NOT NULL DEFAULT '',
    task_priority TEXT NOT NULL DEFAULT 'medium',
    task_due_at TEXT,
    created_at  TEXT NOT NULL,
    decided_by  TEXT,
    decided_at  TEXT,
    decision_note TEXT NOT NULL DEFAULT '',
    result_json TEXT NOT NULL DEFAULT '{}'             -- what approving it did: the task id, or the saved draft id
);
CREATE INDEX IF NOT EXISTS idx_nba_contact ON nba_recommendations(contact_id, id);
CREATE INDEX IF NOT EXISTS idx_nba_status ON nba_recommendations(status, contact_id);

CREATE TABLE IF NOT EXISTS nba_drafts (                -- every version of every draft (edits and regenerations add rows; nothing is overwritten)
    id          INTEGER PRIMARY KEY,
    recommendation_id INTEGER NOT NULL REFERENCES nba_recommendations(id) ON DELETE CASCADE,
    contact_id  INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
    version     INTEGER NOT NULL,
    subject     TEXT NOT NULL,
    body        TEXT NOT NULL,
    author      TEXT NOT NULL,                         -- the model name, 'built-in template', or the person who edited it
    kind        TEXT NOT NULL,                         -- model | template | user
    instruction TEXT NOT NULL DEFAULT '',              -- what the person asked for when regenerating
    warnings_json TEXT NOT NULL DEFAULT '[]',          -- things the draft says that no record supports
    saved       INTEGER NOT NULL DEFAULT 0,            -- 1 once approved and filed on the contact
    delivery    TEXT NOT NULL DEFAULT 'not_sent',      -- not_sent: nothing in Nexus sends these emails
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nba_drafts ON nba_drafts(recommendation_id, version);
CREATE INDEX IF NOT EXISTS idx_nba_drafts_contact ON nba_drafts(contact_id, saved);
CREATE INDEX IF NOT EXISTS idx_team_tasks_contact ON team_tasks(contact_id, status);

"""


# Columns added after the first release: (table, column, definition). Applied to existing databases on startup.
MIGRATIONS = [
    ("audit_log", "task_id", "TEXT"),
    ("audit_log", "category", "TEXT NOT NULL DEFAULT 'system'"),
    ("audit_log", "previous_hash", "TEXT NOT NULL DEFAULT ''"),
    ("audit_log", "event_hash", "TEXT NOT NULL DEFAULT ''"),
    ("knowledge_sources", "content", "TEXT NOT NULL DEFAULT ''"),
    ("tasks", "workflow_id", "TEXT"),
    ("integrations", "used_by", "TEXT NOT NULL DEFAULT ''"),
    ("workflows", "webhook_token", "TEXT NOT NULL DEFAULT ''"),
    ("contacts", "marketing_opt_out", "INTEGER NOT NULL DEFAULT 0"),
    ("approvals", "campaign_id", "INTEGER"),
    ("approvals", "run_id", "INTEGER"),
    ("approvals", "plan_hash", "TEXT"),
    ("approvals", "plan_version", "INTEGER"),
    ("approvals", "step_index", "INTEGER"),
    ("tasks", "plan_version", "INTEGER NOT NULL DEFAULT 1"),
    ("tasks", "plan_hash", "TEXT"),
    ("orders", "assignee", "TEXT NOT NULL DEFAULT ''"),
    ("orders", "billing_synced", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "shipment_json", "TEXT"),
    ("orders", "campaign_name", "TEXT NOT NULL DEFAULT ''"),
    ("orders", "is_sample", "INTEGER NOT NULL DEFAULT 0"),
    ("orders", "contact_id", "INTEGER"),
    ("order_items", "name", "TEXT NOT NULL DEFAULT ''"),
    ("workflows", "trigger_kind", "TEXT"),      # automations: manual | webhook | schedule | event (NULL for the original inquiry workflows)
    ("workflows", "trigger_event", "TEXT"),
    ("workflows", "next_run_at", "TEXT"),
    ("task_steps", "attempt", "INTEGER NOT NULL DEFAULT 1"),
    ("task_steps", "retry_safe", "INTEGER NOT NULL DEFAULT 0"),
    ("task_steps", "started_at", "TEXT"),
    ("task_steps", "finished_at", "TEXT"),
    ("team_tasks", "contact_id", "INTEGER"),
    ("campaigns", "origin_task_id", "TEXT"),
    ("webinars", "origin_task_id", "TEXT"),
]


def _move_legacy_catalogue(db):
    """The storefront catalogue used to be called `products`; that name now belongs to Inventory. Move an old database's rows across."""
    cols = [r["name"] for r in db.execute("PRAGMA table_info(products)")]
    if not cols or "sale_price" in cols:
        return
    if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'store_products'").fetchone():
        raise RuntimeError("Both a legacy `products` catalogue and `store_products` exist; resolve this by hand before starting.")
    db.execute("DROP INDEX IF EXISTS idx_products_sku")        # these names are reused by the Inventory table
    db.execute("DROP INDEX IF EXISTS idx_products_category")
    db.execute("ALTER TABLE products RENAME TO store_products")
    db.commit()


def migrate(db):
    _move_legacy_catalogue(db)
    audit_columns = [r["name"] for r in db.execute("PRAGMA table_info(audit_log)")]
    backfill_audit_hashes = bool(audit_columns) and "event_hash" not in audit_columns
    for table, column, definition in MIGRATIONS:
        cols = [r["name"] for r in db.execute(f"PRAGMA table_info({table})")]
        if cols and column not in cols:  # empty `cols` means a fresh database; SCHEMA will create it
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    if backfill_audit_hashes:
        from .audit import event_hash

        # Existing rows are immutable after migration. Temporarily remove only the update guard
        # while assigning their first chain, then restore it even if a row cannot be migrated.
        db.execute("DROP TRIGGER IF EXISTS audit_no_update")
        try:
            previous = ""
            rows = db.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
            for row in rows:
                digest = event_hash(row, previous)
                db.execute("UPDATE audit_log SET previous_hash = ?, event_hash = ? WHERE id = ?",
                           (previous, digest, row["id"]))
                previous = digest
        finally:
            db.execute("CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log "
                       "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END")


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
    from .seed import (backfill_crm, backfill_inbox, backfill_knowledge, backfill_order_data, backfill_stage_history,
                       backfill_webhook_tokens, backfill_workflows, seed_if_empty, backfill_inventory)

    path = Path(app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        db.execute("PRAGMA journal_mode = WAL")
        migrate(db)
        db.executescript(SCHEMA)
        seed_if_empty(db, app.config["SEED_DEMO_DATA"])
        now = __import__("datetime").datetime.now().isoformat(timespec="seconds")
        current_user = app.config.get("CURRENT_USER", "Workspace admin")
        team_defaults = [
            (current_user, "", "Workspace admin"),
            ("Maya Patel", "maya@nexus.local", "Operations"),
            ("James Wilson", "james@nexus.local", "Sales"),
            ("Ava Thompson", "ava@nexus.local", "Fulfilment"),
        ]
        db.executemany(
            "INSERT OR IGNORE INTO team_members (name, email, role, created_at) VALUES (?,?,?,?)",
            [(name, email, role, now) for name, email, role in team_defaults],
        )
        backfill_knowledge(db)
        backfill_crm(db)
        backfill_order_data(db, app.config["SEED_DEMO_DATA"])
        ensure_subscription(db)
        backfill_workflows(db)
        backfill_webhook_tokens(db)
        backfill_inbox(db)
        backfill_inventory(db)
        backfill_stage_history(db)
        db.commit()
