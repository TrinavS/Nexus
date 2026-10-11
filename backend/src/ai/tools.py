"""Mock business tools. Nothing here touches a real CRM, payment provider or mailbox.

Each tool is fn(args, ctx, db) -> str. `ctx` is a JSON-serializable dict that carries data
between steps (leads found -> drafts written -> emails sent).
"""
import random
import re
from dataclasses import dataclass

from datetime import datetime, timedelta

from flask import current_app
from ..auth import user_name

from .. import billing, crm, inventory, events, marketing, webinars, team as team_tasks
from ..timefmt import ago, day_label, now_iso
from .evidence import display_fields, entry, knowledge_evidence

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
    "New lead": "Our CRM currently lists your opportunity as New lead.",
    "Qualified": "Our CRM currently lists your opportunity as Qualified.",
    "Demo scheduled": "Our CRM currently lists your opportunity as Demo scheduled.",
    "Proposal sent": "Our CRM currently lists your opportunity as Proposal sent.",
    "Negotiation": "Our CRM currently lists your opportunity as Negotiation.",
}
def _write_template(db):
    """Safe template wording; merge values are filled from the CRM rows."""
    return "Next steps for {company}", "Hi {first_name},\n\n{stage_line} Would you be available for a short conversation this week?\n\nThe Nexus team"


@tool("draft_emails", "mail", "Bulk follow-up drafts for the leads found by search_leads. Only for lead follow-up campaigns, never for a single account or offer")
def draft_emails(args, ctx, db):
    if "leads" not in ctx:
        search_leads(args, ctx, db)
    subject, body = _write_template(db)
    source = "built-in safe template"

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


def _stored_invoice(db, number):
    return db.execute("SELECT * FROM customer_invoices WHERE number = ?", (str(number or "").upper(),)).fetchone()


@tool("get_invoice", "file", "Look up an invoice. args: invoice_id")
def get_invoice(args, ctx, db):
    number = str(args.get("invoice_id", "")).upper()
    row = _stored_invoice(db, number)
    if row:
        ctx["invoice"] = {"id": row["number"], "customer": row["customer"], "amount": row["amount_cents"] / 100, "status": row["status"].capitalize(),
                          "note": f"Issued by {row['created_by']} on {day_label(row['created_at'])}."}
        return f"{row['number']} · {row['customer']} · ₹{row['amount_cents'] / 100:,.2f} · {row['status'].capitalize()}"
    raise ValueError(f"Invoice {args.get('invoice_id') or '(none given)'} was not found in billing.")


@tool("issue_refund", "rupee", "Refund an invoice in Stripe test mode. args: invoice_id, amount. SENSITIVE above ₹1,000")
def issue_refund(args, ctx, db):
    amount = args.get("amount") or ctx.get("invoice", {}).get("amount")
    if not amount or amount <= 0:
        raise ValueError("A positive refund amount is required.")
    row = _stored_invoice(db, args.get("invoice_id") or ctx.get("invoice", {}).get("id"))
    if row is None:
        raise ValueError("The invoice was not found in workspace billing records; no refund was issued.")
    if row["status"] == "refunded":
        raise ValueError(f"{row['number']} has already been refunded.")
    if round(amount * 100) > row["amount_cents"]:
        raise ValueError(f"{row['number']} was for ₹{row['amount_cents'] / 100:,.2f}, so ₹{amount:,.2f} can't be refunded.")
    db.execute("UPDATE customer_invoices SET status = 'refunded' WHERE id = ?", (row["id"],))
    db.commit()
    if row["contact_id"]:
        crm.log_activity(db, row["contact_id"], "note", f"Refund of ₹{amount:,.2f} issued on {row['number']} (Stripe test mode)", ctx.get("task_id"), "Nexus")
    return f"Refund of ₹{amount:,.2f} issued in Stripe test mode"


@tool("create_invoice", "rupee", "Create an invoice for a customer and save it in Billing. args: customer, amount. SENSITIVE above ₹5,000")
def create_invoice(args, ctx, db):
    customer = str(args.get("customer") or "").strip()
    amount = args.get("amount")
    if not customer or not amount:
        raise ValueError("An invoice needs a customer and an amount.")
    if amount <= 0 or amount > 100_000_000:
        raise ValueError("The invoice amount must be more than ₹0 and no more than ₹100,000,000.")
    action_id = ctx.get("action_id")
    existing = db.execute("SELECT * FROM customer_invoices WHERE action_id = ?", (action_id,)).fetchone() if action_id else None
    if existing:
        ctx["created_invoice"] = {"id": existing["number"], "customer": existing["customer"], "amount": existing["amount_cents"] / 100}
        return f"{existing['number']} created for {existing['customer']} · ₹{existing['amount_cents'] / 100:,.2f}"
    last = db.execute("SELECT MAX(CAST(SUBSTR(number, 5) AS INTEGER)) FROM customer_invoices").fetchone()[0] or 3000
    number = f"INV-{last + 1}"
    contact = crm.find_by_company(db, customer) or db.execute("SELECT * FROM contacts WHERE name = ? COLLATE NOCASE LIMIT 1", (customer,)).fetchone()
    db.execute("INSERT INTO customer_invoices (number, customer, contact_id, amount_cents, created_by, created_at, task_id, action_id) VALUES (?,?,?,?,?,?,?,?)",
               (number, customer, contact["id"] if contact else None, round(amount * 100), ctx.get("actor") or user_name(), now_iso(), ctx.get("task_id"), action_id))
    db.commit()
    events.emit(db, "invoice.created", {"number": number, "customer": customer, "amount": amount, "contact_id": contact["id"] if contact else ""})
    if contact:
        crm.log_activity(db, contact["id"], "note", f"Invoice {number} issued for ₹{amount:,.2f}", ctx.get("task_id"), "Nexus")
    ctx["created_invoice"] = {"id": number, "customer": customer, "amount": amount}
    return f"{number} created for {customer} · ₹{amount:,.2f}" + (" · linked to their CRM record" if contact else " · no matching CRM contact")


@tool("send_discount_offer", "mail", "Prepare and send a discounted renewal/sales offer to ONE account in a single step. args: customer, discount_pct. SENSITIVE above 15%")
def send_discount_offer(args, ctx, db):
    contact = crm.find_by_company(db, str(args.get("customer") or ""))
    if contact is not None:     # the offer shows up on their CRM timeline like any other email
        crm.log_activity(db, contact["id"], "email", f"Discount offer ({args.get('discount_pct', 0):g}% off) sent (demo mode)", ctx.get("task_id"))
        crm.touch_contacted(db, contact["id"])
    pct = args.get("discount_pct")
    if not isinstance(pct, (int, float)) or not 0 < pct <= 100:
        raise ValueError("A discount percentage greater than 0 and at most 100 is required.")
    return f"Offer for {args.get('customer')} at {args.get('discount_pct'):g}% off was reviewed in demo mode; no external message was sent."


@tool("create_event", "calendar", "Create a calendar event. args: title, when")
def create_event(args, ctx, db):
    raise ValueError("Calendar event creation is not connected to a persistent calendar in this workspace; no event was created.")


@tool("create_team_task", "tasks", "Create an internal follow-up task for the human team. args: title, description, priority, due_at, assignee (active team member name). Use when an agent identifies work a person should own; task creation sends an in-app notification.")
def create_team_task(args, ctx, db):
    title = str(args.get("title") or "").strip()
    if not title:
        raise ValueError("A team task needs a clear title.")
    agent = ctx.get("agent", "Nexus Agent")
    task_id = team_tasks.create_task(
        db, title=title, description=args.get("description", ""), priority=args.get("priority", "medium"),
        due_at=args.get("due_at"), assignee=args.get("assignee"),
        created_by=user_name(), source=f"AI agent · {agent}",
        action_id=ctx.get("action_id"),
    )
    ctx["team_task_id"] = task_id
    return f"Team task #{task_id} created for {args.get('assignee') or 'the team'} · {args.get('priority', 'medium')} priority"


@tool("search_vendors", "search", "Find suppliers. args: query")
def search_vendors(args, ctx, db):
    ctx["vendors"] = [{"name": n, "item": i, "price": p, "lead_time": t} for n, i, p, t in VENDORS]
    from .evidence import display_fields
    ctx["step_evidence"] = [display_fields("approved_catalog_item", name, "Built-in supplier demo catalog",
                                           {"supplier": name, "item": item, "price": price, "leadTime": lead})
                            for name, item, price, lead in VENDORS]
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
    found = knowledge_evidence(db, question)
    ctx["step_evidence"] = found
    if not found:
        return "I couldn't find evidence for that in the Knowledge Base. What source or detail should I check?"
    return "\n".join(f"From “{item['sourceName']}”: {item['excerpt']}" for item in found)


@tool("create_campaign_draft", "mail", "Draft a marketing email campaign for a goal. Only a draft: a manager must still approve the launch. args: query (the goal), title (campaign name), stage (audience: a pipeline stage)")
def create_campaign_draft(args, ctx, db):
    goal = str(args.get("query") or args.get("message") or "").strip()[:300]
    if not goal:
        raise ValueError("Say what the campaign should achieve.")
    name = str(args.get("title") or goal).strip()[:80]
    steps, by = marketing.draft_steps(db, goal, 3)
    aud = marketing.default_audience()
    stage = args.get("stage")
    if stage:
        if not crm.match_stage(stage):
            raise ValueError(f"“{stage}” isn't a pipeline stage. Use one of: {', '.join(crm.STAGES)}.")
        aud["stages"] = [crm.match_stage(stage)]
    campaign_id = marketing.create(db, name, goal, steps, aud, "Sales Agent", origin_task_id=ctx.get("task_id"), action_id=ctx.get("action_id"))
    from .evidence import encode, display_fields
    db.execute("UPDATE campaigns SET evidence_json = ? WHERE id = ?", (encode([display_fields("campaign_brief", campaign_id, name, {"goal": goal, "audienceStages": aud["stages"]})]), campaign_id))
    db.commit()
    ctx["campaign_id"] = campaign_id
    campaign = marketing.get(db, campaign_id)
    ctx["campaign_snapshot"] = {key: campaign[key] for key in ("name", "goal", "audience_json", "steps_json")}
    who = f" for contacts in “{aud['stages'][0]}”" if stage else ""
    return f"Draft “{name}” created{who} with {len(steps)} emails ({by}). Review it and launch it on the Marketing page; launching needs a manager’s approval."


@tool("create_webinar_draft", "calendar", "Draft a webinar (title, description, agenda) a week from now. Only a draft: a person publishes it. args: query (the topic), title")
def create_webinar_draft(args, ctx, db):
    topic = str(args.get("query") or args.get("message") or "").strip()[:200]
    if not topic:
        raise ValueError("Say what the webinar should be about.")
    title = str(args.get("title") or topic).strip()[:120]
    description, agenda, by = webinars.draft_copy(db, topic)
    start = (datetime.now() + timedelta(days=7)).replace(hour=10, minute=0, second=0, microsecond=0)
    wid = webinars.create(db, {"title": title, "description": description, "agenda": agenda, "startAt": start.isoformat(),
                               "durationMin": 45, "capacity": min(100, webinars.attendee_cap(db))}, "Sales Agent", origin_task_id=ctx.get("task_id"), action_id=ctx.get("action_id"))
    from .evidence import encode, display_fields
    db.execute("UPDATE webinars SET evidence_json = ? WHERE id = ?", (encode([display_fields("webinar_brief", wid, title, {"topic": topic})]), wid))
    db.commit()
    ctx["webinar_id"] = wid
    webinar = webinars.get(db, wid)
    ctx["webinar_snapshot"] = {key: webinar[key] for key in ("title", "description", "agenda", "host", "start_at", "duration_min", "capacity")}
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


# --- contacts ----------------------------------------------------------------------------------

@tool("create_contact", "users", "Add a person to the CRM as a lead. args: name, company, email, phone, stage")
def create_contact(args, ctx, db):
    name, company = str(args.get("name") or "").strip(), str(args.get("company") or "").strip() or "Not provided"
    email, phone = str(args.get("email") or "").strip(), str(args.get("phone") or "").strip()
    if not name:
        raise ValueError("A contact needs a name.")
    if len(name) > 80 or len(company) > 80 or len(phone) > 40 or len(email) > 120:
        raise ValueError("One of the contact's details is too long.")
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise ValueError("That email address doesn't look right.")
    stage = crm.match_stage(args.get("stage")) if args.get("stage") else "New lead"
    if stage is None:
        raise ValueError(f"“{args.get('stage')}” isn't a pipeline stage. Use one of: {', '.join(crm.STAGES)}.")
    dup = (db.execute("SELECT * FROM contacts WHERE email = ? COLLATE NOCASE", (email,)).fetchone() if email else None) or \
        db.execute("SELECT * FROM contacts WHERE name = ? COLLATE NOCASE AND company = ? COLLATE NOCASE", (name, company)).fetchone()
    if dup:
        raise ValueError(f"{dup['name']} ({dup['company']}) is already in the CRM, so nobody was added.")
    billing.enforce(db, "contacts")
    user = user_name()
    cid = crm.add_contact(db, name, company, email, phone, stage, user, "Nexus Agent" if not ctx.get("actor") else f"Automation: {ctx['actor']}"[:60], action_id=ctx.get("action_id"))
    crm.log_activity(db, cid, "created", f"Added to the CRM as {stage.lower()} by " + (f"the automation “{ctx['actor']}”" if ctx.get("actor") else "the Nexus agent"), ctx.get("task_id"), "Nexus")
    ctx["contact_id"] = cid
    return f"{name} · {company} added to the CRM as {stage.lower()} · owner {user}"


# --- reading data across the modules --------------------------------------------------------------
# These only read. They return plain facts counted from the database, so an answer can't contain an invented number.

_GENERIC = {"lead", "leads", "contact", "contacts", "customer", "customers", "crm", "all", "everyone", "everything", "pipeline", "deals", "deal", "people", "prospects"}


def _term(args):
    t = str(args.get("query") or "").strip()
    return "" if t.lower() in _GENERIC or crm.match_stage(t) else t[:80]     # a stage name in `query` is a filter, not a person


def _money(cents):
    return f"₹{cents / 100:,.2f}"


_WORKSPACE_SEARCH = {
    "crm": (
        "SELECT c.id, c.name, c.company, c.email, c.phone, c.stage, c.plan, c.annual_price, c.owner, c.source, c.last_contacted_at "
        "FROM contacts c",
        ("c.name", "c.company", "c.email", "c.phone", "c.stage", "c.owner", "c.plan", "c.source"),
        "crm_contact", "name", ("company", "email", "phone", "stage", "plan", "annual_price", "owner", "source", "last_contacted_at"),
    ),
    "billing": (
        "SELECT i.id, i.number, i.customer, i.amount_cents, i.description, i.status, i.created_at FROM customer_invoices i",
        ("i.number", "i.customer", "i.description", "i.status"),
        "billing_invoice", "number", ("customer", "amount_cents", "description", "status", "created_at"),
    ),
    "marketing": (
        "SELECT c.id, c.name, c.goal, c.status, c.created_at FROM campaigns c",
        ("c.name", "c.goal", "c.status"),
        "campaign", "name", ("goal", "status", "created_at"),
    ),
    "webinars": (
        "SELECT w.id, w.title, w.description, w.status, w.start_at, w.duration_min, w.capacity FROM webinars w",
        ("w.title", "w.description", "w.status"),
        "webinar", "title", ("description", "status", "start_at", "duration_min", "capacity"),
    ),
    "inbox": (
        "SELECT c.id, c.customer_name, c.channel, c.subject, c.status, c.priority, c.intent, c.sentiment, c.assignee, c.summary, c.last_message_at, c.contact_id "
        "FROM conversations c",
        ("c.customer_name", "c.channel", "c.subject", "c.status", "c.priority", "c.intent", "c.summary"),
        "inbox_conversation", "customer_name", ("channel", "subject", "status", "priority", "intent", "sentiment", "assignee", "summary", "last_message_at", "contact_id"),
    ),
    "inventory": (
        "SELECT p.id, p.sku, p.name, p.category, p.price, COALESCE(SUM(b.quantity), MAX(p.stock)) AS quantity_on_hand, "
        "COALESCE(SUM(b.reorder_point), 0) AS reorder_point FROM products p "
        "LEFT JOIN inventory_balances b ON b.product_id = p.id",
        ("p.sku", "p.name", "p.category"),
        "inventory_product", "sku", ("name", "category", "price", "quantity_on_hand", "reorder_point"),
    ),
    "orders": (
        "SELECT o.id, o.number, o.customer, o.status, o.payment, o.created_at, o.assignee, o.campaign_name, o.contact_id FROM orders o",
        ("o.number", "o.customer", "o.status", "o.payment", "o.assignee", "o.campaign_name"),
        "order", "number", ("customer", "status", "payment", "created_at", "assignee", "campaign_name", "contact_id"),
    ),
    "team_tasks": (
        "SELECT t.id, t.title, t.description, t.status, t.priority, t.due_at, m.name AS assignee, t.contact_id, t.created_at "
        "FROM team_tasks t LEFT JOIN team_members m ON m.id = t.assignee_id",
        ("t.title", "t.description", "t.status", "t.priority", "m.name"),
        "team_task", "title", ("description", "status", "priority", "due_at", "assignee", "contact_id", "created_at"),
    ),
    "agent_tasks": (
        "SELECT t.id, t.name, t.request, t.status, t.output, t.created_by, t.started_at, t.updated_at, a.name AS agent "
        "FROM tasks t LEFT JOIN agents a ON a.id = t.agent_id",
        ("t.id", "t.name", "t.request", "t.status", "t.output", "t.created_by", "a.name"),
        "agent_task", "id", ("name", "request", "status", "output", "created_by", "started_at", "updated_at", "agent"),
    ),
    "automations": (
        "SELECT w.id, w.name, w.description, w.status, w.agent, w.trigger_kind, w.trigger_event, w.next_run_at, w.updated_at "
        "FROM workflows w",
        ("w.name", "w.description", "w.status", "w.agent", "w.trigger_kind", "w.trigger_event"),
        "automation", "name", ("description", "status", "agent", "trigger_kind", "trigger_event", "next_run_at", "updated_at"),
    ),
    "knowledge": (
        "SELECT k.id, k.name, k.status, k.description, k.content FROM knowledge_sources k",
        ("k.name", "k.description", "k.content"),
        "knowledge_base", "name", ("status", "description"),
    ),
    "approvals": (
        "SELECT a.id, a.person, a.agent, a.description, a.amount, a.risk, a.status, a.requested_at FROM approvals a",
        ("a.id", "a.person", "a.agent", "a.description", "a.amount", "a.risk", "a.status"),
        "approval", "id", ("person", "agent", "description", "amount", "risk", "status", "requested_at"),
    ),
}


@tool("query_workspace", "database", "Search saved workspace business records in a named module or across modules. Read only; supported modules: all, CRM, billing, marketing, webinars, inbox, inventory, orders, team_tasks, agent_tasks, automations, knowledge, approvals. args: module, query, limit (max 20). Uses safe allowlisted fields, never arbitrary SQL.")
def query_workspace(args, ctx, db):
    """Read a bounded set of workspace business records from the configured database."""
    module = str(args.get("module") or "").strip().lower().replace(" ", "_")
    aliases = {"team tasks": "team_tasks", "team-task": "team_tasks", "leads": "crm", "contacts": "crm", "customer": "crm", "customers": "crm"}
    module = aliases.get(module, module)
    if module not in (*_WORKSPACE_SEARCH.keys(), "all"):
        raise ValueError("Choose a supported workspace module: " + ", ".join(_WORKSPACE_SEARCH) + ", or all.")
    term = str(args.get("query") or "").strip()[:120]
    if module == "all" and not term:
        raise ValueError("Add a search term when searching across all workspace modules, or choose one module to browse.")
    try:
        limit = int(args.get("limit", 10))
    except (TypeError, ValueError):
        limit = 10
    limit = max(1, min(limit, 20))
    modules = list(_WORKSPACE_SEARCH) if module == "all" else [module]
    evidence, summaries = [], []
    base_quota, extra = divmod(limit, len(modules))
    for module_index, current in enumerate(modules):
        remaining = limit if module != "all" else base_quota + (module_index < extra)
        if remaining <= 0:
            continue
        select_from, columns, source_type, label, output_fields = _WORKSPACE_SEARCH[current]
        where, params = [], []
        if current == "knowledge":
            where.append("LOWER(k.status) LIKE 'approved%'")
        if current == "approvals":
            where.append("a.status = 'pending'")
        if term:
            where.append("(" + " OR ".join(f"LOWER({col}) LIKE LOWER(?)" for col in columns) + ")")
            params.extend([f"%{term}%"] * len(columns))
        grouped = current == "inventory"
        sql = select_from + (" WHERE " + " AND ".join(where) if where else "")
        if grouped:
            sql += " GROUP BY p.id"
        sort_col = {"crm": "c.updated_at", "billing": "i.id", "marketing": "c.id", "webinars": "w.id",
                    "inbox": "c.last_message_at", "inventory": "p.id", "orders": "o.id", "team_tasks": "t.id",
                    "agent_tasks": "t.updated_at", "automations": "w.updated_at", "knowledge": "k.id",
                    "approvals": "a.requested_at"}[current]
        rows = db.execute(sql + f" ORDER BY {sort_col} DESC LIMIT ?", [*params, remaining]).fetchall()
        for row in rows:
            row_id = str(row["id"])
            name = str(row[label])
            fields = {key: row[key] for key in output_fields if row[key] is not None}
            if current == "billing":
                fields["amount"] = row["amount_cents"] / 100
                fields.pop("amount_cents", None)
            excerpt = str(row["content"] or "")[:1200] if current == "knowledge" else None
            evidence.append(display_fields(source_type, row_id, name, fields) if excerpt is None else
                            entry(source_type, row_id, name, excerpt=excerpt, fields=fields))
            if current == "crm":
                summaries.append(f"CRM · {name} · {row['company']} · {row['stage']} · owner {row['owner'] or 'none'}")
            elif current == "billing":
                summaries.append(f"Billing · {name} · {row['customer']} · ₹{row['amount_cents'] / 100:,.2f} · {row['status']}")
            elif current == "knowledge":
                summaries.append(f"Knowledge · {name} · approved source excerpt attached")
            else:
                summaries.append(f"{current.replace('_', ' ').title()} · {name} · " + " · ".join(f"{k.replace('_', ' ')} {row[k]}" for k in output_fields if k in row.keys() and row[k] is not None))
        if rows:
            summaries.append(f"{current.replace('_', ' ').title()}: {len(rows)} record(s)")
    ctx["step_evidence"] = evidence
    if not evidence:
        scope = "the approved knowledge sources" if module == "knowledge" else ("pending approvals" if module == "approvals" else f"the {module} records")
        return f"No matching records were found in {scope}."
    return "\n".join(summaries)


@tool("query_crm", "users", "Read CRM data: how many contacts, by stage, pipeline value, or the status of one person or company. args: query (a name or company), stage, days (added in the last N days)")
def query_crm(args, ctx, db):
    where, params, desc = [], [], []
    if not args.get("stage") and crm.match_stage(args.get("query")):
        args = {**args, "stage": args["query"]}
    if args.get("stage"):
        stage = crm.match_stage(args["stage"])
        if stage is None:
            raise ValueError(f"“{args['stage']}” isn't a pipeline stage. Use one of: {', '.join(crm.STAGES)}.")
        where.append("stage = ?")
        params.append(stage)
        desc.append(f"in “{stage}”")
    term = _term(args)
    if term:
        where.append("(name LIKE ? OR company LIKE ? OR email LIKE ? OR owner LIKE ?)")
        params += [f"%{term}%"] * 4
        desc.append(f"matching “{term}”")
    if args.get("days"):
        where.append("created_at >= ?")
        params.append(crm.days_ago_iso(int(args["days"])))
        desc.append(f"added in the last {int(args['days'])} days")
    rows = db.execute("SELECT * FROM contacts" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY updated_at DESC", params).fetchall()
    label = " ".join(desc)
    if not rows:
        return f"No contacts {label}.".replace("  ", " ")
    ctx["found_contacts"] = [{"id": r["id"], "name": r["name"], "company": r["company"], "stage": r["stage"]} for r in rows[:50]]
    lines = [f"{len(rows)} contact{'s' if len(rows) != 1 else ''} {label}.".replace(" .", ".")]
    if term and len(rows) <= 3:
        for r in rows:
            open_conv = db.execute("SELECT COUNT(*) FROM conversations WHERE contact_id = ? AND status != 'resolved'", (r["id"],)).fetchone()[0]
            last = db.execute("SELECT summary, created_at FROM crm_activities WHERE contact_id = ? ORDER BY created_at DESC, id DESC LIMIT 1", (r["id"],)).fetchone()
            lines.append(f"{r['name']} · {r['company']} · {r['stage']} · owner {r['owner'] or 'none'}"
                         + (f" · {r['plan'] or 'plan'} {'₹' + format(r['annual_price'], ',.0f') + '/yr' if r['annual_price'] else ''}" if r["annual_price"] else "")
                         + f" · last contacted {ago(r['last_contacted_at']) if r['last_contacted_at'] else 'never'}"
                         + (f" · {open_conv} open conversation{'s' if open_conv != 1 else ''}" if open_conv else "")
                         + (f" · latest: {last['summary'][:90]}" if last else ""))
    else:
        by = {}
        for r in rows:
            by[r["stage"]] = by.get(r["stage"], 0) + 1
        lines.append("By stage: " + ", ".join(f"{s} {by[s]}" for s in crm.STAGES if s in by))
        open_value = sum(r["annual_price"] or 0 for r in rows if r["stage"] in crm.PIPELINE)
        if open_value:
            lines.append(f"Open pipeline value (contacts with a price): ₹{open_value:,.0f}/yr")
        shown = rows[:8]
        lines.append("; ".join(f"{r['name']} ({r['company']}, {r['stage']})" for r in shown) + (f"; and {len(rows) - 8} more" if len(rows) > 8 else ""))
    return "\n".join(lines)


@tool("query_billing", "rupee", "Read billing data: the Nexus plan and usage, invoices the workspace has issued to customers, their totals. args: query (a customer name)")
def query_billing(args, ctx, db):
    st = billing.state(db)
    plan = billing.PLANS[st["plan"]]["name"]
    lines = [f"{plan} plan · {st['status'].replace('_', ' ')} · current period ends {st['periodEnd']}"]
    names = {"tasks": "tasks", "workflows": "workflows", "contacts": "contacts", "emails": "emails", "webinars": "webinars"}
    lines.append("Usage: " + ", ".join(f"{names[k]} {v['used']}/{v['limit'] if v['limit'] is not None else '∞'}" for k, v in st["usage"].items() if k in names))
    term = _term(args)
    sql, params = "SELECT * FROM customer_invoices", []
    if term:
        sql += " WHERE customer LIKE ? OR number LIKE ?"
        params = [f"%{term}%"] * 2
    inv = db.execute(sql + " ORDER BY id DESC", params).fetchall()
    if inv:
        total = sum(r["amount_cents"] for r in inv if r["status"] == "issued")
        lines.append(f"{len(inv)} customer invoice{'s' if len(inv) != 1 else ''}{' for “' + term + '”' if term else ''}: {_money(total)} issued, "
                     f"{sum(1 for r in inv if r['status'] == 'refunded')} refunded")
        lines.append("; ".join(f"{r['number']} {r['customer']} {_money(r['amount_cents'])} ({r['status']})" for r in inv[:5]))
    else:
        lines.append("No customer invoices" + (f" matching “{term}”" if term else " have been issued yet") + ".")
    own = db.execute("SELECT * FROM invoices ORDER BY id DESC LIMIT 3").fetchall()
    if own and not term:
        lines.append("Nexus subscription invoices: " + "; ".join(f"{r['number']} {_money(r['amount_cents'])} ({r['status']})" for r in own))
    ctx["billing_checked"] = True
    return "\n".join(lines)


@tool("query_marketing", "mail", "Read marketing data: campaigns, their status, sends and open rates. args: query (a campaign name), status")
def query_marketing(args, ctx, db):
    sql, params = "SELECT * FROM campaigns", []
    where = []
    if args.get("status"):
        where.append("status = ?")
        params.append(str(args["status"]).lower().replace(" ", "_"))
    term = _term(args)
    if term:
        where.append("(name LIKE ? OR goal LIKE ?)")
        params += [f"%{term}%"] * 2
    rows = db.execute(sql + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC", params).fetchall()
    if not rows:
        return "No campaigns match." if where else "There are no campaigns yet."
    ctx["found_campaigns"] = [{"id": r["id"], "name": r["name"]} for r in rows[:20]]
    lines = [f"{len(rows)} campaign{'s' if len(rows) != 1 else ''}."]
    for r in rows[:6]:
        s = marketing.stats(db, r["id"])
        lines.append(f"{r['name']} · {r['status'].replace('_', ' ')} · {s['enrolled']} recipients · {s['sent']} sent"
                     + (f" · {s['openRate']}% opened (simulated)" if s["openRate"] is not None else ""))
    if len(rows) > 6:
        lines.append(f"and {len(rows) - 6} more")
    return "\n".join(lines)


@tool("query_webinars", "calendar", "Read webinar data: upcoming and past webinars, registrations and attendance. args: query (a title), status")
def query_webinars(args, ctx, db):
    sql, params, where = "SELECT * FROM webinars", [], []
    if args.get("status"):
        where.append("status = ?")
        params.append(str(args["status"]).lower())
    term = _term(args)
    if term:
        where.append("title LIKE ?")
        params.append(f"%{term}%")
    rows = db.execute(sql + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY start_at DESC", params).fetchall()
    if not rows:
        return "No webinars match." if where else "There are no webinars yet."
    ctx["found_webinars"] = [{"id": r["id"], "title": r["title"]} for r in rows[:20]]
    lines = [f"{len(rows)} webinar{'s' if len(rows) != 1 else ''}."]
    for w in rows[:6]:
        s = webinars.stats(db, w)
        lines.append(f"{w['title']} · {w['status']} · {day_label(w['start_at'])} · {s['signedUp']}/{w['capacity']} registered"
                     + (f" · {s['waitlisted']} waitlisted" if s["waitlisted"] else "")
                     + (f" · {s['attendanceRate']}% attended" if s["attendanceRate"] is not None else ""))
    return "\n".join(lines)


@tool("query_inbox", "chat", "Read inbox data: open customer conversations, unassigned and urgent ones. args: query (a customer name)")
def query_inbox(args, ctx, db):
    term = _term(args)
    where, params = "status != 'resolved'", []
    if term:
        where += " AND (customer_name LIKE ? OR handle LIKE ?)"
        params = [f"%{term}%"] * 2
    rows = db.execute(f"SELECT * FROM conversations WHERE {where} ORDER BY CASE priority WHEN 'urgent' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, last_message_at DESC", params).fetchall()
    if not rows:
        return "No open conversations" + (f" matching “{term}”" if term else "") + "."
    ctx["found_conversations"] = [{"id": r["id"], "customer_name": r["customer_name"]} for r in rows[:20]]
    unassigned = sum(1 for r in rows if not r["assignee"])
    urgent = [r for r in rows if r["priority"] in ("urgent", "high")]
    lines = [f"{len(rows)} open conversation{'s' if len(rows) != 1 else ''} · {unassigned} unassigned · {len(urgent)} high priority"]
    lines.append("; ".join(f"{r['customer_name']} ({r['channel']}, {r['priority']}, {r['intent'].replace('_', ' ')}, {r['assignee'] or 'unassigned'})" for r in rows[:6]))
    return "\n".join(lines)


@tool("respond", "spark", "Reply to greetings and small talk, or politely decline anything outside Nexus's scope. args: message")
def respond(args, ctx, db):
    request = str(ctx.get("request_text") or "").strip().lower()
    if re.match(r"^(hi|hello|hey|good morning|good afternoon|good evening)\b", request):
        return "Hello! What would you like me to look up or do?"
    return "I can't verify that from the available workspace records. Tell me which record or source to check, and I'll look it up."
