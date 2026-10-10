"""Integrations that can be switched on or off, and which agent tools depend on them."""

# tool -> the integration it needs. A tool with no entry needs none.
TOOL_REQUIRES = {
    "search_leads": "CRM",
    "lookup_customer": "CRM",
    "query_crm": "CRM",
    "create_contact": "CRM",
    "send_emails": "Email",
    "send_discount_offer": "Email",
    "send_reply": "Email",
    "get_invoice": "Stripe Test Mode",
    "issue_refund": "Stripe Test Mode",
    "create_invoice": "Stripe Test Mode",
    "create_event": "Google Calendar",
}


def is_off(db, name):
    row = db.execute("SELECT connected, used_by FROM integrations WHERE name = ?", (name,)).fetchone()
    return row is not None and not row["connected"]


def switched_off(db, tool):
    """The name of the switched-off integration this tool needs, or None."""
    need = TOOL_REQUIRES.get(tool)
    return need if need and is_off(db, need) else None


def off_message(name):
    return f"The {name} connector is switched off. Turn it on in Integrations, then retry."


# Inbox channel -> the integration that carries it
CHANNEL_REQUIRES = {"email": "Email", "whatsapp": "WhatsApp", "webchat": "Website Chat", "instagram": "Social Messaging", "messenger": "Social Messaging"}
