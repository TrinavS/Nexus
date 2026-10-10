"""Single place that writes the audit trail (the table itself is append-only, see db.SCHEMA)."""
from .timefmt import now_iso

# What an event is about; powers the "All actions" filter on the Activity page.
CATEGORIES = {"approval": "Approval", "data": "Data access", "action": "Action", "system": "Planning & tasks"}
DATA_TOOLS = {"search_leads", "get_invoice", "search_vendors", "summarize_approvals", "lookup_customer",
              "query_crm", "query_billing", "query_marketing", "query_webinars", "query_inbox"}
OTHER = {"wf_trigger": "system", "evaluate_condition": "system", "manager_review": "approval"}


def tool_category(tool):
    return OTHER.get(tool) or ("data" if tool in DATA_TOOLS else "action")


def log(db, actor, agent, action, target, result, detail="", icon="check", task_id=None, category="system"):
    db.execute(
        "INSERT INTO audit_log (ts, actor, agent, action, target, result, detail, icon, task_id, category) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (now_iso(), actor, agent, action, target, result, detail, icon, task_id, category),
    )
    db.commit()
