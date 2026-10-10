"""Single place that writes the audit trail (the table itself is append-only, see db.SCHEMA)."""
import hashlib
import json

from .timefmt import now_iso

# What an event is about; powers the "All actions" filter on the Activity page.
CATEGORIES = {"approval": "Approval", "data": "Data access", "action": "Action", "system": "Planning & tasks"}
DATA_TOOLS = {"search_leads", "get_invoice", "search_vendors", "summarize_approvals", "lookup_customer",
              "query_crm", "query_billing", "query_marketing", "query_webinars", "query_inbox"}
OTHER = {"wf_trigger": "system", "evaluate_condition": "system", "manager_review": "approval"}
HASH_FIELDS = ("id", "ts", "actor", "agent", "action", "target", "result", "detail", "icon", "task_id", "category")


def event_hash(event, previous_hash):
    """Return a stable SHA-256 digest that binds an event to the preceding event."""
    payload = {
        "previous_hash": previous_hash,
        "event": [event[key] for key in HASH_FIELDS],
    }
    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify(db):
    """Check every event and link in the local tamper-evident audit chain."""
    rows = db.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
    previous = ""
    first_invalid = None
    for row in rows:
        expected = event_hash(row, previous)
        if first_invalid is None and (row["previous_hash"] != previous or row["event_hash"] != expected):
            first_invalid = row["id"]
        previous = expected
    return {
        "valid": first_invalid is None,
        "checkedEvents": len(rows),
        "firstInvalidId": first_invalid,
        "algorithm": "SHA-256",
        "headHash": rows[-1]["event_hash"] if rows else None,
    }


def tool_category(tool):
    return OTHER.get(tool) or ("data" if tool in DATA_TOOLS else "action")


def log(db, actor, agent, action, target, result, detail="", icon="check", task_id=None, category="system", ts=None):
    owns_transaction = not db.in_transaction
    if owns_transaction:
        db.execute("BEGIN IMMEDIATE")
    try:
        previous = db.execute("SELECT id, event_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
        previous_hash = previous["event_hash"] if previous else ""
        if previous and not previous_hash:
            raise RuntimeError("The audit chain has an unhashed event; refusing to append until the log is repaired.")
        values = {
            "id": (previous["id"] + 1) if previous else 1,
            "ts": ts or now_iso(), "actor": str(actor), "agent": str(agent), "action": str(action),
            "target": str(target), "result": str(result), "detail": str(detail or ""), "icon": str(icon),
            "task_id": task_id, "category": str(category),
        }
        digest = event_hash(values, previous_hash)
        db.execute(
            "INSERT INTO audit_log (id, ts, actor, agent, action, target, result, detail, icon, task_id, category, previous_hash, event_hash) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (values["id"], values["ts"], values["actor"], values["agent"], values["action"], values["target"], values["result"],
             values["detail"], values["icon"], values["task_id"], values["category"], previous_hash, digest),
        )
    except Exception:
        if owns_transaction:
            db.rollback()
        raise
    db.commit()
