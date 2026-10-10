"""Starting points offered when creating a workflow. Each is a plain list of nodes the user can then edit."""
import copy

LEAD_QUALIFICATION = [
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

TEMPLATES = {
    "lead": {
        "name": "Lead qualification",
        "description": "Qualify an inbound inquiry, then send a reply. Discounts over 15% go to a manager first.",
        "nodes": LEAD_QUALIFICATION,
    },
    "quick": {
        "name": "Quick reply",
        "description": "Look up the customer, draft a reply and send it. No review step (the 15% discount rule still applies).",
        "nodes": [
            {"id": "n1", "type": "trigger", "name": "New inquiry", "detail": "When a customer writes in", "config": {}},
            {"id": "n2", "type": "retrieval", "name": "Look up customer", "detail": "Find the customer's CRM record", "config": {"source": "crm"}},
            {"id": "n3", "type": "agent", "name": "Draft reply", "detail": "Write a short, friendly answer",
             "config": {"instructions": "Answer the customer's question briefly and warmly using the CRM record. Do not discuss discounts."}},
            {"id": "n4", "type": "action", "name": "Send reply", "detail": "Send the reply by email", "config": {}},
        ],
    },
    "strict": {
        "name": "Reviewed reply",
        "description": "Every reply is checked by a manager before it is sent, whatever the customer asks for.",
        "nodes": [
            {"id": "n1", "type": "trigger", "name": "New inquiry", "detail": "When a customer writes in", "config": {}},
            {"id": "n2", "type": "retrieval", "name": "Look up customer", "detail": "Find the customer's CRM record", "config": {"source": "crm"}},
            {"id": "n3", "type": "agent", "name": "Draft reply", "detail": "Write the reply for review",
             "config": {"instructions": "Draft a careful, accurate reply. Do not promise anything the playbook doesn't allow."}},
            {"id": "n4", "type": "approval", "name": "Manager review", "detail": "A manager reads every reply",
             "config": {"required": True, "note": "All replies are reviewed before sending"}},
            {"id": "n5", "type": "action", "name": "Send reply", "detail": "Send the approved reply", "config": {}},
        ],
    },
    "blank": {
        "name": "Blank workflow",
        "description": "Just the essentials: a trigger, an AI draft and a send. Add the steps you need.",
        "nodes": [
            {"id": "n1", "type": "trigger", "name": "Trigger", "detail": "When an inquiry arrives", "config": {}},
            {"id": "n2", "type": "agent", "name": "Draft reply", "detail": "Write a reply", "config": {"instructions": ""}},
            {"id": "n3", "type": "action", "name": "Send reply", "detail": "Send by email", "config": {}},
        ],
    },
}


def template_nodes(template_id):
    return copy.deepcopy(TEMPLATES[template_id]["nodes"])
