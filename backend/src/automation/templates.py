"""Ready-made automations. Each is a plain definition the person can edit after creating it."""
import copy

_S = {"retry": {"max": 2, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": True, "email": ""}}


def _a(id, action, name, params, **extra):
    return {"id": id, "type": "action", "action": action, "name": name, "params": params, **extra}


TEMPLATES = {
    "welcome_lead": {
        "name": "Welcome new leads",
        "description": "When a contact with an email address is added to the CRM, an AI writes a short welcome, it is emailed, and a note goes on their timeline.",
        "definition": {
            "trigger": {"type": "event", "event": "contact.created", "filters": [{"left": "{{trigger.email}}", "op": "is_not_empty", "right": ""}]},
            "steps": [
                _a("write", "ai.generate_text", "Write the welcome", {"prompt": "Write a friendly welcome email of about 60 words to {{trigger.name}} at {{trigger.company}}, who just became a lead. Sign off as The Nexus team."}),
                _a("email", "email.send", "Email the welcome", {"to": "{{trigger.email}}", "subject": "Welcome, {{trigger.name}}", "body": "{{steps.write.text}}", "kind": "marketing"}),
                _a("note", "crm.add_note", "Note it on the timeline", {"contact": "{{trigger.contact_id}}", "note": "Welcome email sent automatically."}),
            ], "settings": _S},
    },
    "urgent_escalation": {
        "name": "Escalate urgent messages",
        "description": "When an urgent customer message arrives in the Inbox, alert the team and leave an internal note. A second branch records it on the CRM timeline when the customer is known.",
        "definition": {
            "trigger": {"type": "event", "event": "conversation.received", "filters": [{"left": "{{trigger.priority}}", "op": "==", "right": "urgent"}]},
            "steps": [
                _a("alert", "notify.send", "Alert the team", {"title": "Urgent: {{trigger.customer_name}} on {{trigger.channel}}", "message": "{{trigger.message}}", "level": "critical"}),
                _a("note", "inbox.add_note", "Mark it in the conversation", {"conversation": "{{trigger.conversation_id}}", "note": "Escalated automatically because it was triaged as urgent."}),
                {"id": "known", "type": "condition", "name": "Is the customer in the CRM?", "match": "all",
                 "rules": [{"left": "{{trigger.contact_id}}", "op": "is_not_empty", "right": ""}],
                 "then": [_a("crmnote", "crm.add_note", "Add it to their timeline", {"contact": "{{trigger.contact_id}}", "note": "Urgent message received: {{trigger.message}}"})],
                 "else": []},
            ], "settings": _S},
    },
    "negotiation_alert": {
        "name": "Deal reached Negotiation",
        "description": "When a contact moves to Negotiation, an AI drafts a short prep checklist, saves it as a note, and the team is told.",
        "definition": {
            "trigger": {"type": "event", "event": "contact.stage_changed", "filters": [{"left": "{{trigger.stage}}", "op": "==", "right": "Negotiation"}]},
            "steps": [
                _a("prep", "ai.generate_text", "Draft a prep checklist", {"prompt": "Write a 4-point checklist for preparing to negotiate with {{trigger.name}} of {{trigger.company}}. Be concrete and brief."}),
                _a("note", "crm.add_note", "Save the checklist", {"contact": "{{trigger.contact_id}}", "note": "{{steps.prep.text}}"}),
                _a("tell", "notify.send", "Tell the team", {"title": "{{trigger.company}} reached Negotiation", "message": "Owner: {{trigger.owner}}. A prep checklist is on their timeline.", "level": "info"}),
            ], "settings": _S},
    },
    "invoice_reminder": {
        "name": "Invoice reminder after 3 days",
        "description": "Three days after an invoice is issued, look the customer up. If they are in the CRM with an email, send a reminder; otherwise tell the team to follow up by hand.",
        "definition": {
            "trigger": {"type": "event", "event": "invoice.created", "filters": []},
            "steps": [
                {"id": "wait", "type": "delay", "name": "Wait 3 days", "amount": 3, "unit": "days"},
                _a("find", "crm.find_contact", "Find the customer", {"company": "{{trigger.customer}}"}),
                {"id": "has", "type": "condition", "name": "Do we have their email?", "match": "all",
                 "rules": [{"left": "{{steps.find.email}}", "op": "is_not_empty", "right": ""}],
                  "then": [_a("remind", "email.send", "Send the reminder", {"to": "{{steps.find.email}}", "subject": "Invoice {{trigger.number}}", "body": "Hi {{steps.find.name}},\n\nA quick reminder about invoice {{trigger.number}} for ₹{{trigger.amount}}. Let us know if you have any questions.\n\nThe Nexus team", "kind": "transactional"})],
                 "else": [_a("manual", "notify.send", "Ask the team to follow up", {"title": "Follow up on {{trigger.number}}", "message": "No email on record for {{trigger.customer}}.", "level": "warning"})]},
            ], "settings": _S},
    },
    "webinar_signup": {
        "name": "Qualify webinar sign-ups",
        "description": "When someone registers for a webinar, check the CRM. A brand-new lead is moved to Qualified; everyone gets a note about the webinar.",
        "definition": {
            "trigger": {"type": "event", "event": "webinar.registered", "filters": [{"left": "{{trigger.status}}", "op": "==", "right": "registered"}]},
            "steps": [
                _a("find", "crm.find_contact", "Look them up", {"email": "{{trigger.email}}"}),
                {"id": "isnew", "type": "condition", "name": "Still a new lead?", "match": "all",
                 "rules": [{"left": "{{steps.find.stage}}", "op": "==", "right": "New lead"}],
                 "then": [_a("move", "crm.update_stage", "Move to Qualified", {"contact": "{{steps.find.contact_id}}", "stage": "Qualified"})], "else": []},
                _a("note", "crm.add_note", "Note the sign-up", {"contact": "{{trigger.contact_id}}", "note": "Registered for “{{trigger.webinar_title}}”."}, onError="continue"),
            ], "settings": _S},
    },
    "daily_digest": {
        "name": "Daily business digest",
        "description": "Every morning, gather the numbers from the CRM, billing, marketing, webinars and the inbox and post them to the notification bell.",
        "definition": {
            "trigger": {"type": "schedule", "frequency": "daily", "time": "09:00"},
            "steps": [
                _a("digest", "reports.digest", "Gather the numbers", {}),
                _a("post", "notify.send", "Post the digest", {"title": "Daily business digest", "message": "{{steps.digest.text}}", "level": "info"}),
            ], "settings": _S},
    },
    "rejected_alert": {
        "name": "Tell me when something is rejected",
        "description": "When an approval is rejected, put a notification in the bell so the requester can see why it stopped.",
        "definition": {
            "trigger": {"type": "event", "event": "approval.decided", "filters": [{"left": "{{trigger.status}}", "op": "==", "right": "rejected"}]},
            "steps": [_a("tell", "notify.send", "Notify the team", {"title": "Rejected: {{trigger.approval_id}}", "message": "{{trigger.decided_by}} rejected a request from {{trigger.agent}}.", "level": "warning"})],
            "settings": _S},
    },
    "blank_automation": {
        "name": "Blank automation",
        "description": "A manual trigger and one notification. Change the trigger and add the steps you need.",
        "definition": {"trigger": {"type": "manual"}, "steps": [_a("tell", "notify.send", "Send a notification", {"title": "Hello from an automation", "message": "", "level": "info"})], "settings": _S},
    },
}


def get(template_id):
    return copy.deepcopy(TEMPLATES[template_id])
