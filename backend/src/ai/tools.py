"""Mock business tools. Nothing here touches a real CRM, payment provider or mailbox.

Each tool is fn(args, ctx, db) -> str. `ctx` is a JSON-serializable dict that carries data
between steps (leads found -> drafts written -> emails sent).
"""
import random
from dataclasses import dataclass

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

LEADS = [
    # name, company, stage, active_conversation
    ("Priya Nair", "Juniper Labs", "Proposal sent", False),
    ("Tom Becker", "Becker & Sons", "Demo scheduled", False),
    ("Lena Fischer", "Northstar Studio", "Negotiation", True),
    ("Marco Rossi", "Rossi Logistics", "New lead", False),
    ("Aisha Khan", "Khan Retail", "Qualified", False),
    ("Daniel Park", "Parkline Systems", "Proposal sent", True),
    ("Sofia Alvarez", "Alvarez Foods", "Demo scheduled", False),
    ("Chris Walker", "Walker Analytics", "New lead", False),
    ("Mei Tanaka", "Tanaka Design", "Qualified", False),
    ("Oliver Grant", "Grant Freight", "Negotiation", True),
    ("Hannah Cole", "Cole Fitness", "Proposal sent", False),
    ("Yusuf Demir", "Demir Textiles", "New lead", False),
]

INVOICES = {
    "INV-2084": {"id": "INV-2084", "customer": "Northstar Studio", "amount": 2480.00, "status": "Paid (duplicate charge)",
                 "note": "Two charges matched to the same invoice. Customer account verified in the demo CRM."},
    "INV-2071": {"id": "INV-2071", "customer": "Juniper Labs", "amount": 640.00, "status": "Paid", "note": "Single payment on record."},
}

VENDORS = [
    ("PackRight Supplies", "Eco corrugated boxes", "$0.42 / unit", "5 days"),
    ("GreenWrap Co.", "Recycled mailers", "$0.31 / unit", "7 days"),
    ("BoxHub", "Custom-printed cartons", "$0.58 / unit", "10 days"),
]


# --- tools -----------------------------------------------------------------------------------

@tool("search_leads", "users", "Search the CRM for recent leads. args: days")
def search_leads(args, ctx, db):
    eligible = [l for l in LEADS if not l[3]]
    ctx["leads"] = [{"name": n, "company": c, "stage": s} for n, c, s, _ in eligible]
    return f"{len(LEADS)} records matched · {len(LEADS) - len(eligible)} excluded by active-conversation rule"


@tool("draft_emails", "mail", "Bulk follow-up drafts for the leads found by search_leads. Only for lead follow-up campaigns, never for a single account or offer")
def draft_emails(args, ctx, db):
    if "leads" not in ctx:
        search_leads(args, ctx, db)
    openers = {
        "New lead": "Thanks for your interest in Nexus",
        "Qualified": "Great speaking with you about your goals",
        "Demo scheduled": "Looking forward to our upcoming demo",
        "Proposal sent": "Following up on the proposal we shared",
        "Negotiation": "Happy to work through any open questions",
    }
    ctx["drafts"] = [
        {
            "to": l["name"],
            "subject": f"Next steps for {l['company']}",
            "body": f"Hi {l['name'].split()[0]}, {openers.get(l['stage'], 'Following up')} — would you have time this week to talk about {l['company']}?",
        }
        for l in ctx["leads"]
    ]
    return f"Personalized drafts prepared for {len(ctx['drafts'])} leads · not sent"


@tool("send_emails", "send", "Send the drafts made by draft_emails to leads. Only after draft_emails. SENSITIVE: requires approval")
def send_emails(args, ctx, db):
    n = len(ctx.get("drafts", []))
    if not n:
        raise ValueError("There are no drafts to send.")
    return f"{n} emails queued in demo mode · nothing left this workspace"


@tool("get_invoice", "file", "Look up an invoice. args: invoice_id")
def get_invoice(args, ctx, db):
    inv = INVOICES.get(str(args.get("invoice_id", "")).upper())
    if inv is None:
        raise ValueError(f"Invoice {args.get('invoice_id') or '(none given)'} was not found in the demo billing system.")
    ctx["invoice"] = inv
    return f"{inv['id']} · {inv['customer']} · ${inv['amount']:,.2f} · {inv['status']}"


@tool("issue_refund", "dollar", "Refund an invoice in Stripe test mode. args: invoice_id, amount. SENSITIVE above $1,000")
def issue_refund(args, ctx, db):
    amount = args.get("amount") or ctx.get("invoice", {}).get("amount")
    if not amount:
        raise ValueError("No refund amount was given.")
    return f"Refund of ${amount:,.2f} issued in Stripe test mode"


@tool("create_invoice", "dollar", "Create an invoice. args: customer, amount")
def create_invoice(args, ctx, db):
    if not args.get("customer") or not args.get("amount"):
        raise ValueError("An invoice needs a customer and an amount.")
    number = f"INV-{random.randint(3000, 3999)}"
    ctx["created_invoice"] = {"id": number, "customer": args["customer"], "amount": args["amount"]}
    return f"{number} created for {args['customer']} · ${args['amount']:,.2f} (demo billing)"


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


@tool("respond", "spark", "Reply with a short message when no business action is needed. args: message")
def respond(args, ctx, db):
    return args.get("message") or "Done."
