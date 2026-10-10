"""Business events other modules announce (a contact was created, a message arrived...). Workflows can be triggered by them.

`emit` never raises: a broken workflow must not break the module that announced the event.
"""
from flask import current_app, has_app_context

# key -> label, module, and the fields a workflow can use as {{trigger.<field>}} (with a sample for test runs)
CATALOG = {
    "contact.created": {"label": "A contact is created", "module": "CRM", "fields": {
        "contact_id": ["Contact id", 1], "name": ["Name", "Jane Doe"], "company": ["Company", "Acme Corp"], "email": ["Email", "jane@acme.example"],
        "phone": ["Phone", ""], "stage": ["Stage", "New lead"], "source": ["Source", "Manual"], "owner": ["Owner", ""]}},
    "contact.stage_changed": {"label": "A contact moves to a new pipeline stage", "module": "CRM", "fields": {
        "contact_id": ["Contact id", 1], "name": ["Name", "Jane Doe"], "company": ["Company", "Acme Corp"], "email": ["Email", "jane@acme.example"],
        "from_stage": ["Previous stage", "Qualified"], "stage": ["New stage", "Negotiation"], "owner": ["Owner", ""]}},
    "conversation.received": {"label": "A customer message arrives in the Inbox", "module": "Inbox", "fields": {
        "conversation_id": ["Conversation id", 1], "channel": ["Channel", "email"], "customer_name": ["Customer", "Sam Stranger"], "handle": ["Handle", "sam@example.org"],
        "subject": ["Subject", "Help"], "message": ["Message", "Our dashboard is down, urgent!"], "intent": ["Intent", "support_issue"],
        "priority": ["Priority", "urgent"], "sentiment": ["Sentiment", "negative"], "contact_id": ["CRM contact id", ""], "company": ["Company", ""],
        "new_conversation": ["Is a new conversation", "yes"], "assignee": ["Assignee", ""]}},
    "webinar.registered": {"label": "Someone registers for a webinar", "module": "Webinars", "fields": {
        "webinar_id": ["Webinar id", 1], "webinar_title": ["Webinar", "Reporting masterclass"], "name": ["Name", "Ada Lovelace"], "email": ["Email", "ada@example.org"],
        "company": ["Company", ""], "status": ["Status", "registered"], "contact_id": ["CRM contact id", ""]}},
    "invoice.created": {"label": "An invoice is issued", "module": "Billing", "fields": {
        "number": ["Invoice number", "INV-3001"], "customer": ["Customer", "Northstar Studio"], "amount": ["Amount", 750], "contact_id": ["CRM contact id", ""]}},
    "order.placed": {"label": "An order is placed", "module": "Orders", "fields": {
        "number": ["Order number", "NS-2049"], "customer": ["Customer", "Taylor Brooks"], "email": ["Email", "taylor@example.com"], "total": ["Total", 96],
        "payment": ["Payment", "Pending"], "source": ["Sales channel", "Online store"], "contact_id": ["CRM contact id", ""]}},
    "approval.decided": {"label": "An approval is decided", "module": "Approvals", "fields": {
        "approval_id": ["Approval id", "APR-1050"], "status": ["Decision", "approved"], "agent": ["Requested by", "Sales Agent"],
        "description": ["What it was for", "Send emails"], "decided_by": ["Decided by", "Sarah Chen"]}},
}


def sample(event):
    return {k: v[1] for k, v in CATALOG[event]["fields"].items()}


def emit(db, name, payload):
    if name not in CATALOG or not has_app_context():
        return
    app = current_app._get_current_object()
    if not app.config.get("WORKFLOW_EVENTS", True):
        return
    try:
        from .automation import engine
        engine.fire_event(app, db, name, payload)
    except Exception:   # an automation problem is never the emitting module's problem
        pass
