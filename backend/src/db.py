import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    type        TEXT NOT NULL,
    status      TEXT NOT NULL,
    icon        TEXT NOT NULL,
    color       TEXT NOT NULL DEFAULT '',
    last_active TEXT NOT NULL,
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
    output      TEXT NOT NULL DEFAULT ''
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
    decision_note TEXT NOT NULL DEFAULT ''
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
    icon    TEXT NOT NULL DEFAULT 'check'
);

CREATE TABLE IF NOT EXISTS integrations (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL,
    brand       TEXT NOT NULL DEFAULT '',
    icon        TEXT NOT NULL,
    status      TEXT NOT NULL,
    connected   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS knowledge_sources (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    status      TEXT NOT NULL,
    description TEXT NOT NULL,
    icon        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metrics (
    key   TEXT PRIMARY KEY,
    value REAL NOT NULL
);
"""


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
    from .seed import seed_if_empty

    path = Path(app.config["DATABASE_PATH"])
    path.parent.mkdir(parents=True, exist_ok=True)
    app.teardown_appcontext(close_db)
    with app.app_context():
        db = get_db()
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript(SCHEMA)
        seed_if_empty(db)
        db.commit()
