from flask import Blueprint, current_app

from .. import connectors, settings
from ..ai.ollama import status
from ..ai.tools import TOOLS
from ..db import get_db
from ..security.permissions import CHAT_TOOLS, MODULE_OF, READ_TOOLS
from ..workflows.tools import WF_TOOLS  # noqa: F401  (workflow-only building blocks are not assistant capabilities)

ai_bp = Blueprint("ai", __name__, url_prefix="/api/ai")


@ai_bp.get("/status")
def ai_status():
    """Is Ollama reachable and is the configured model pulled?"""
    return status(current_app.config["OLLAMA_HOST"], current_app.config["OLLAMA_MODEL"])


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
    order = ["CRM", "Billing", "Marketing", "Webinars", "Inbox", "Inventory", "Approvals", "Calendar", "Procurement", "Team tasks", "General"]
    rank = {m: i for i, m in enumerate(order)}   # a module not listed sorts last instead of crashing the endpoint
    out.sort(key=lambda c: (rank.get(c["module"], len(order)), c["kind"] != "read", c["tool"]))
    return {"capabilities": out}
