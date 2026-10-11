"""Mock business tools. Nothing here touches a real CRM, payment provider or mailbox.

Each tool is fn(args, ctx, db) -> str. `ctx` is a JSON-serializable dict that carries data
between steps (leads found -> drafts written -> emails sent).
"""
import random
import re
from dataclasses import dataclass

from datetime import datetime, timedelta

from .. import crm, inventory, marketing, webinars
from . import llm
from .ollama import OllamaError

TOOLS = {}


@dataclass
class Tool:
    name: str
    icon: str
    doc: str
    fn: object


def tool(name, icon, doc):
    def wrap(fn):
        TOOLS[name] = Tool(name, icon, doc, fn)
        return fn
    return wrap


# --- demo data -------------------------------------------------------------------------------


INVOICES = {
    "INV-2084": {"id": "INV-2084", "customer": "Northstar Studio", "amount": 2480.00, "status": "Paid (duplicate charge)",
                 "note": "Two charges matched to the same invoice. Customer account verified in the demo CRM."},
    "INV-2071": {"id": "INV-2071", "customer": "Juniper Labs", "amount": 640.00, "status": "Paid", "note": "Single payment on record."},
}

VENDORS = [
    ("PackRight Supplies", "Eco corrugated boxes", "₹0.42 / unit", "5 days"),
    ("GreenWrap Co.", "Recycled mailers", "₹0.31 / unit", "7 days"),
    ("BoxHub", "Custom-printed cartons", "₹0.58 / unit", "10 days"),
]


# --- tools -----------------------------------------------------------------------------------

@tool("search_leads", "users", "Search the CRM for recent leads. args: days")
def search_leads(args, ctx, db):
    marks = ",".join("?" * len(crm.PIPELINE))
    rows = db.execute(
        f"SELECT * FROM contacts WHERE stage IN ({marks}) AND created_at >= ? ORDER BY id", (*crm.PIPELINE, crm.days_ago_iso(crm.RECENT_DAYS))
    ).fetchall()
    recent = crm.days_ago_iso(crm.RECENT_DAYS)
    eligible = [r for r in rows if not r["active_conversation"] and not (r["last_contacted_at"] and r["last_contacted_at"] >= recent)]
    if not eligible:
        raise ValueError(
            f"No leads to follow up: {len(rows)} added in the last {crm.RECENT_DAYS} days, all with an active conversation or contacted this week. "
            "Add leads in the CRM tab."
            if rows else f"No leads were added to the CRM in the last {crm.RECENT_DAYS} days. Add leads in the CRM tab."
        )
    ctx["leads"] = [{"id": r["id"], "name": r["name"], "company": r["company"], "stage": r["stage"]} for r in eligible]
    return f"{len(rows)} records matched · {len(rows) - len(eligible)} excluded (active conversation or contacted this week)"


STAGE_LINES = {
    "New lead": "Thanks for your interest in Nexus.",
    "Qualified": "Great speaking with you about your goals.",
    "Demo scheduled": "I'm looking forward to our upcoming demo.",
    "Proposal sent": "I'm following up on the proposal we shared.",
    "Negotiation": "I'm happy to work through any open questions.",
}
_PLACEHOLDERS = ("{first_name}", "{company}", "{stage_line}")


def _knowledge_text(db, *names):
    rows = db.execute(f"SELECT name, content FROM knowledge_sources WHERE name IN ({','.join('?' * len(names))})", names).fetchall()
    return "\n\n".join(f"{r['name']}:\n{r['content']}" for r in rows if r["content"])


def _write_template(db):
    """One model call that writes the email once, with placeholders filled per lead afterwards (fast, and reviewable)."""
    guide = _knowledge_text(db, "Brand voice guide", "Sales playbook")
    schema = {"type": "object", "properties": {"subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["subject", "body"]}
    out = llm.chat_json(
        [
            {"role": "system", "content": "You write short sales follow-up emails. Follow this guidance exactly:\n\n" + guide},
            {"role": "user", "content": "Write one follow-up email template. Use the literal placeholders {first_name}, {company} and "
                                        "{stage_line} (each exactly once; {stage_line} is a sentence about where we are with them). "
                                        "No signature other than the sign-off from the brand guide. Subject may use {company}."},
        ],
        schema,
    )
    subject, body = str(out.get("subject", "")).strip(), str(out.get("body", "")).strip()
    if not subject or not all(p in body for p in _PLACEHOLDERS) or len(body) > 700:
        raise OllamaError("template is missing placeholders or is too long")
    return subject, body


@tool("draft_emails", "mail", "Bulk follow-up drafts for the leads found by search_leads. Only for lead follow-up campaigns, never for a single account or offer")
def draft_emails(args, ctx, db):
    if "leads" not in ctx:
        search_leads(args, ctx, db)
    try:
        subject, body = _write_template(db)
        source = f"written by {llm.model_name()}"
    except OllamaError:
        subject = "Next steps for {company}"
        body = "Hi {first_name}, {stage_line} Would you have time this week to talk about {company}?"
        source = "from the built-in template"

    def fill(text, lead):
        for key, value in (("{first_name}", lead["name"].split()[0]), ("{company}", lead["company"]),
                           ("{stage_line}", STAGE_LINES.get(lead["stage"], "Following up."))):
            text = text.replace(key, value)
        return text

    ctx["drafts"] = [{"contact_id": l["id"], "to": l["name"], "subject": fill(subject, l), "body": fill(body, l)} for l in ctx["leads"]]
    return f"Personalized drafts prepared for {len(ctx['drafts'])} leads ({source}) · not sent"


@tool("send_emails", "send", "Send the drafts made by draft_emails to leads. Only after draft_emails. SENSITIVE: requires approval")
def send_emails(args, ctx, db):
    drafts = ctx.get("drafts", [])
    if not drafts:
        raise ValueError("There are no drafts to send.")
    for d in drafts:  # the email is simulated, but the CRM records it like a real one
        crm.log_activity(db, d["contact_id"], "email", f"Follow-up email sent: “{d['subject']}” (demo mode)", ctx.get("task_id"))
        crm.touch_contacted(db, d["contact_id"])
    return f"{len(drafts)} emails queued in demo mode · nothing left this workspace · logged in the CRM"


@tool("get_invoice", "file", "Look up an invoice. args: invoice_id")
def get_invoice(args, ctx, db):
    inv = INVOICES.get(str(args.get("invoice_id", "")).upper())
    if inv is None:
        raise ValueError(f"Invoice {args.get('invoice_id') or '(none given)'} was not found in the demo billing system.")
    ctx["invoice"] = inv
    return f"{inv['id']} · {inv['customer']} · ₹{inv['amount']:,.2f} · {inv['status']}"


@tool("issue_refund", "dollar", "Refund an invoice in Stripe test mode. args: invoice_id, amount. SENSITIVE above ₹1,000")
def issue_refund(args, ctx, db):
    amount = args.get("amount") or ctx.get("invoice", {}).get("amount")
    if not amount:
        raise ValueError("No refund amount was given.")
    return f"Refund of ₹{amount:,.2f} issued in Stripe test mode"


@tool("create_invoice", "dollar", "Create an invoice. args: customer, amount")
def create_invoice(args, ctx, db):
    if not args.get("customer") or not args.get("amount"):
        raise ValueError("An invoice needs a customer and an amount.")
    number = f"INV-{random.randint(3000, 3999)}"
    ctx["created_invoice"] = {"id": number, "customer": args["customer"], "amount": args["amount"]}
    return f"{number} created for {args['customer']} · ₹{args['amount']:,.2f} (demo billing)"


@tool("send_discount_offer", "mail", "Prepare and send a discounted renewal/sales offer to ONE account in a single step. args: customer, discount_pct. SENSITIVE above 15%")
def send_discount_offer(args, ctx, db):
    return f"Offer at {args.get('discount_pct', 0):g}% off sent to {args.get('customer') or 'the account'} (demo mode)"


@tool("create_event", "calendar", "Create a calendar event. args: title, when")
def create_event(args, ctx, db):
    return f"“{args.get('title') or 'Meeting'}” scheduled for {args.get('when') or 'next available slot'} (demo calendar)"


@tool("search_vendors", "search", "Find suppliers. args: query")
def search_vendors(args, ctx, db):
    ctx["vendors"] = [{"name": n, "item": i, "price": p, "lead_time": t} for n, i, p, t in VENDORS]
    return f"{len(VENDORS)} suppliers found for “{args.get('query') or 'your request'}” · best price {VENDORS[1][0]}"


@tool("summarize_approvals", "shield", "Summarize approvals waiting for review")
def summarize_approvals(args, ctx, db):
    rows = db.execute("SELECT id, risk, amount FROM approvals WHERE status = 'pending' ORDER BY requested_at").fetchall()
    if not rows:
        return "No approvals are waiting for review"
    return f"{len(rows)} waiting: " + ", ".join(f"{r['id']} ({r['risk']} risk, {r['amount']})" for r in rows)


def _best_document(db, question):
    words = set(re.findall(r"[a-z]{4,}", question.lower()))
    best, score = None, 0
    for r in db.execute("SELECT name, content FROM knowledge_sources WHERE content != ''"):
        s = len(words & set(re.findall(r"[a-z]{4,}", (r["name"] + " " + r["content"]).lower())))
        if s > score:
            best, score = r, s
    return best


@tool("answer_question", "book", "Answer a question about company policy, limits or how things are done, using the Knowledge Base. args: query (the question)")
def answer_question(args, ctx, db):
    question = args.get("query") or args.get("message") or ""
    docs = _knowledge_text(db, *[r["name"] for r in db.execute("SELECT name FROM knowledge_sources")])
    try:
        return llm.chat_text(
            [
                {"role": "system", "content": "Answer the question using ONLY the knowledge below, in at most three sentences. "
                                              "If the answer is not in it, say you don't have that information. Do not invent numbers.\n\n" + docs},
                {"role": "user", "content": question},
            ]
        )
    except OllamaError:
        doc = _best_document(db, question)
        if doc is None:
            return "I couldn't find that in the Knowledge Base."
        return f"From “{doc['name']}”: " + " ".join(re.split(r"(?<=\.)\s+", doc["content"])[:2])


@tool("create_campaign_draft", "mail", "Draft a marketing email campaign for a goal. Only a draft: a manager must still approve the launch. args: query (the goal), title (campaign name)")
def create_campaign_draft(args, ctx, db):
    goal = str(args.get("query") or args.get("message") or "").strip()[:300]
    if not goal:
        raise ValueError("Say what the campaign should achieve.")
    name = str(args.get("title") or goal).strip()[:80]
    steps, by = marketing.draft_steps(db, goal, 3)
    campaign_id = marketing.create(db, name, goal, steps, marketing.default_audience(), "Sales Agent")
    ctx["campaign_id"] = campaign_id
    return f"Draft “{name}” created with {len(steps)} emails ({by}). Review it and launch it on the Marketing page; launching needs a manager’s approval."


@tool("create_webinar_draft", "calendar", "Draft a webinar (title, description, agenda) a week from now. Only a draft: a person publishes it. args: query (the topic), title")
def create_webinar_draft(args, ctx, db):
    topic = str(args.get("query") or args.get("message") or "").strip()[:200]
    if not topic:
        raise ValueError("Say what the webinar should be about.")
    title = str(args.get("title") or topic).strip()[:120]
    description, agenda, by = webinars.draft_copy(db, topic)
    start = (datetime.now() + timedelta(days=7)).replace(hour=10, minute=0, second=0, microsecond=0)
    wid = webinars.create(db, {"title": title, "description": description, "agenda": agenda, "startAt": start.isoformat(),
                               "durationMin": 45, "capacity": min(100, webinars.attendee_cap(db))}, "Sales Agent")
    ctx["webinar_id"] = wid
    return f"Draft “{title}” created for {start.strftime('%b')} {start.day} at 10:00 AM ({by}). Review the details and publish it on the Webinars page."


# --- Inventory tools --------------------------------------------------------------------------

@tool("check_stock", "search", "Check current stock for a product by SKU or ID. args: sku (or product_id)")
def check_stock(args, ctx, db):
    sku = args.get("sku")
    product_id = args.get("product_id")
    if sku:
        product = inventory.get_product_by_sku(db, sku.upper())
    elif product_id:
        product = inventory.get_product(db, int(product_id))
    else:
        raise ValueError("Provide sku or product_id")
    if not product:
        raise ValueError("Product not found")
    ctx["product"] = product
    return f"{product['sku']} · {product['name']}: {product['quantityOnHand']} on hand, {product['quantityAvailable']} available (reorder at {product['reorderPoint']})"


@tool("list_low_stock", "alert", "List products at or below their reorder point. args: none")
def list_low_stock(args, ctx, db):
    low = inventory.get_low_stock(db)
    if not low:
        return "No products are below their reorder point."
    ctx["low_stock"] = low
    lines = [f"{p['sku']} · {p['name']}: {p['quantityAvailable']} avail (reorder at {p['reorderPoint']})" for p in low]
    return f"{len(low)} product(s) low on stock:\n" + "\n".join(lines)


@tool("adjust_stock", "edit", "Adjust stock quantity (count, damage, write-off). args: sku, delta (+/- qty), reason. SENSITIVE for large adjustments")
def adjust_stock_tool(args, ctx, db):
    sku = args.get("sku")
    delta = args.get("delta")
    reason = args.get("reason", "Manual adjustment")
    if not sku or delta is None:
        raise ValueError("sku and delta are required")
    product = inventory.get_product_by_sku(db, sku.upper())
    if not product:
        raise ValueError(f"Product {sku} not found")
    result = inventory.adjust_stock(db, product["id"], int(delta), reason)
    return f"Adjusted {sku}: {result['quantityOnHand']} on hand, {result['quantityAvailable']} available ({'+' if delta > 0 else ''}{delta})"


@tool("create_purchase_order", "file", "Create a purchase order for a supplier. args: supplier_id, items[{product_id, quantity, unit_cost}], notes. SENSITIVE if over threshold")
def create_purchase_order_tool(args, ctx, db):
    supplier_id = args.get("supplier_id")
    items = args.get("items", [])
    notes = args.get("notes", "")
    if not supplier_id or not items:
        raise ValueError("supplier_id and items are required")
    for item in items:
        if not item.get("product_id") or not item.get("quantity") or not item.get("unit_cost"):
            raise ValueError("Each item needs product_id, quantity, and unit_cost")
    po = inventory.create_purchase_order(db, int(supplier_id), items, notes, "Procurement Agent")
    ctx["purchase_order"] = po
    return f"Created {po['poNumber']} for supplier {supplier_id} · {len(items)} items · ₹{po['totalAmount']:,.2f}"


@tool("receive_purchase_order", "inbox", "Record received items for a purchase order. args: po_id, receipts[{product_id, quantity_received}]")
def receive_purchase_order_tool(args, ctx, db):
    po_id = args.get("po_id")
    receipts = args.get("receipts", [])
    if not po_id or not receipts:
        raise ValueError("po_id and receipts are required")
    po = inventory.receive_purchase_order(db, int(po_id), receipts, "Procurement Agent")
    return f"Received {len(receipts)} line items on {po['poNumber']} · status: {po['status']}"


@tool("reserve_inventory", "lock", "Reserve stock for a sales order. args: sku, order_id, quantity, order_type (sale/transfer), expires_hours")
def reserve_inventory_tool(args, ctx, db):
    sku = args.get("sku")
    order_id = args.get("order_id")
    quantity = args.get("quantity")
    order_type = args.get("order_type", "sale")
    expires_hours = args.get("expires_hours", 48)
    if not sku or not order_id or not quantity:
        raise ValueError("sku, order_id, and quantity are required")
    product = inventory.get_product_by_sku(db, sku.upper())
    if not product:
        raise ValueError(f"Product {sku} not found")
    res_id = inventory.reserve_stock(db, product["id"], order_id, order_type, int(quantity), int(expires_hours))
    return f"Reserved {quantity} of {sku} for {order_type} order {order_id} (reservation #{res_id})"


@tool("suggest_reorders", "spark", "Get AI reorder suggestions based on stock levels and supplier lead times. args: none")
def suggest_reorders_tool(args, ctx, db):
    result = inventory.suggest_reorders(db)
    ctx["reorder_suggestions"] = result
    if not result["suggestions"]:
        return result["message"]
    lines = []
    for s in result["suggestions"]:
        sup = s["supplier"]
        lines.append(f"{sup['name']} (lead time: {sup['leadTimeDays']}d): ₹{s['totalEstimatedCost']:,.2f} for {len(s['items'])} items")
    return f"{result['message']}:\n" + "\n".join(lines)


@tool("respond", "spark", "Reply to greetings and small talk, or politely decline anything outside Nexus's scope. args: message")
def respond(args, ctx, db):
    return args.get("message") or "Done."
