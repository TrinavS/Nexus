from flask import Blueprint, current_app

from .. import connectors, settings
from ..ai import llm
from ..ai.tools import TOOLS
from ..db import get_db
from ..security.permissions import CHAT_TOOLS, MODULE_OF, READ_TOOLS
from ..workflows.tools import WF_TOOLS  # noqa: F401  (workflow-only building blocks are not assistant capabilities)

ai_bp = Blueprint("ai", __name__, url_prefix="/api/ai")


@ai_bp.get("/status")
def ai_status():
    """Report AI provider status and confirm the configured workspace database is reachable."""
    result = llm.status()
    config = current_app.config
    db_info = {"backend": config.get("DB_BACKEND", "sqlite"), "schema": config.get("DB_SCHEMA") or None,
               "provider": "sqlite" if config.get("DB_BACKEND") != "postgres" else "postgresql",
               "connected": False, "workspaceReadAccess": False}
    if config.get("DB_BACKEND") == "postgres" and "supabase" in (config.get("DATABASE_URL") or "").lower():
        db_info["provider"] = "supabase"
    try:
        db = get_db()
        db.execute("SELECT 1").fetchone()
        readable_tables = ("contacts", "customer_invoices", "campaigns", "webinars", "conversations", "products",
                           "orders", "team_tasks", "tasks", "workflows", "knowledge_sources", "approvals")
        for table in readable_tables:  # fixed allowlist; don't reflect user or model input into SQL identifiers
            db.execute(f"SELECT 1 FROM {table} LIMIT 0").fetchall()
        db_info.update(connected=True, workspaceReadAccess=True,
                       readableModules=["CRM", "billing", "marketing", "webinars", "inbox", "inventory", "orders",
                                        "team tasks", "agent tasks", "automations", "approved knowledge", "pending approvals"])
    except Exception:
        db_info["error"] = "The configured workspace database could not be reached."
    result["workspaceDatabase"] = db_info
    return result


def _approval_rule(tool, p):
    """When this tool pauses for a person, in words, using the limits currently set in Settings."""
    return {
        "send_emails": "Always needs manager approval",
        "issue_refund": f"Needs approval above ₹{p['refund_review_threshold']:,}",
        "send_discount_offer": f"Needs approval above {p['discount_limit_pct']:g}% off",
        "create_invoice": f"Needs approval above ₹{p['invoice_review_threshold']:,}",
        "create_campaign_draft": "Only drafts. Launching the campaign needs manager approval",
        "create_webinar_draft": "Only drafts. A person publishes it",
    }.get(tool)


@ai_bp.get("/capabilities")
def capabilities():
    """What the assistant can do right now: every tool, where it works, whether it only reads, and when it asks first."""
    db = get_db()
    policy = settings.policy(db)
    out = []
    for name, t in TOOLS.items():
        if name in CHAT_TOOLS:
            continue
        off = connectors.switched_off(db, name)
        out.append({
            "tool": name, "module": MODULE_OF.get(name, "General"), "kind": "read" if name in READ_TOOLS else "action",
            "description": t.doc.split(". ")[0].split(" args:")[0].rstrip("."),
            "approval": _approval_rule(name, policy),
            "available": off is None, "unavailableReason": connectors.off_message(off) if off else "",
        })
    order = ["CRM", "Billing", "Marketing", "Webinars", "Inbox", "Inventory", "Approvals", "Calendar", "Procurement", "Team tasks", "Workspace", "General"]
    rank = {m: i for i, m in enumerate(order)}   # a module not listed sorts last instead of crashing the endpoint
    out.sort(key=lambda c: (rank.get(c["module"], len(order)), c["kind"] != "read", c["tool"]))
    return {"capabilities": out}
