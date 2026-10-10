"""Approval policy and per-agent tool access.

These rules are plain code on purpose: the model plans the work, but it can't talk its way
past a policy check.
"""
from dataclasses import dataclass
from html import escape

REFUND_REVIEW_THRESHOLD = 1000   # refunds above this need a manager
DISCOUNT_LIMIT_PCT = 15          # discounts above this need a manager
INVOICE_REVIEW_THRESHOLD = 5000

# Tools that only talk; any agent may use them. A plan made of nothing else goes to the general-purpose Nexus Agent.
CHAT_TOOLS = {"respond", "answer_question"}

AGENT_TOOLS = {
    "Sales Agent": {"search_leads", "draft_emails", "send_emails", "send_discount_offer", "create_campaign_draft"} | CHAT_TOOLS,
    "Finance Agent": {"get_invoice", "issue_refund", "create_invoice", "summarize_approvals"} | CHAT_TOOLS,
    "Procurement Agent": {"search_vendors"} | CHAT_TOOLS,
    "Scheduling Agent": {"create_event"} | CHAT_TOOLS,
    "Nexus Agent": set(CHAT_TOOLS),
}


# Tools that are themselves the approval point: the step pauses in place instead of adding a "Human approval" step.
GATE_TOOLS = {"manager_review"}


@dataclass
class Decision:
    risk: str          # Low | Medium | High
    reason: str        # shown on the timeline
    description: str   # HTML-safe sentence for the approval card
    amount: str
    context: str


def _money(v):
    return f"${v:,.2f}"


def check(tool, args, ctx):
    """Return a Decision if this step needs human approval, else None."""
    if tool == "send_emails":
        n = len(ctx.get("drafts", []))
        return Decision(
            "Medium",
            "External email needs manager review before sending",
            f"Send <strong>{n} personalized follow-up emails</strong> to leads.",
            f"{n} emails",
            "Drafts were prepared from CRM records; leads with an active conversation were excluded. "
            + (f"Sample to {ctx['drafts'][0]['to']}: “{ctx['drafts'][0]['subject']}” — {ctx['drafts'][0]['body']}" if ctx.get("drafts") else ""),
        )

    if tool == "issue_refund":
        amount = args.get("amount") or ctx.get("invoice", {}).get("amount") or 0
        if amount > REFUND_REVIEW_THRESHOLD:
            invoice = args.get("invoice_id") or ctx.get("invoice", {}).get("id", "the invoice")
            customer = ctx.get("invoice", {}).get("customer", "the customer")
            return Decision(
                "High" if amount > 5000 else "Medium",
                f"Refund exceeds the {_money(REFUND_REVIEW_THRESHOLD)} review threshold",
                f"Issue a refund to <strong>{escape(str(customer))}</strong> on invoice {escape(str(invoice))}.",
                _money(amount),
                ctx.get("invoice", {}).get("note", "Amount is above the automatic refund limit."),
            )

    if tool == "send_discount_offer":
        pct = args.get("discount_pct") or 0
        if pct > DISCOUNT_LIMIT_PCT:
            account = escape(str(args.get("customer") or "the account"))
            return Decision(
                "High",
                f"Discount exceeds the configured {DISCOUNT_LIMIT_PCT}% limit",
                f"Send a discounted offer to <strong>{account}</strong> at {pct:g}% below list price.",
                f"{pct:g}% off",
                f"Discount exceeds the configured {DISCOUNT_LIMIT_PCT}% limit.",
            )

    if tool in ("manager_review", "send_reply"):
        facts = ctx.get("facts", {})
        pct = facts.get("discount_pct") or 0
        # manager_review always pauses. send_reply is a backstop: even if a workflow was edited to drop the
        # review node, a discount over the limit can't be sent unless a manager has reviewed this run.
        if tool == "manager_review" or (pct > DISCOUNT_LIMIT_PCT and not ctx.get("reviewed")):
            company = escape(str(ctx.get("input", {}).get("company", "the customer")))
            price = facts.get("annual_price")
            reply = ctx.get("reply") or {}
            reason = (f"Discount exceeds the configured {DISCOUNT_LIMIT_PCT}% limit" if pct > DISCOUNT_LIMIT_PCT
                      else args.get("reason") or "Manager review requested by this workflow")
            if tool == "send_reply":
                reason += " and no manager has reviewed this reply"
            return Decision(
                "High" if pct > DISCOUNT_LIMIT_PCT else "Medium",
                reason,
                f"Send a reply to <strong>{company}</strong>" + (f" that discusses a {pct:g}% discount." if pct else "."),
                f"${price:,} / yr" if price else (f"{pct:g}% off" if pct else "Reply"),
                f"{reason}.\n\nDraft: “{reply.get('subject', '')}”\n{reply.get('body', '')}",
            )

    if tool == "create_invoice":
        amount = args.get("amount") or 0
        if amount > INVOICE_REVIEW_THRESHOLD:
            customer = escape(str(args.get("customer") or "the customer"))
            return Decision(
                "Medium",
                f"Invoice exceeds {_money(INVOICE_REVIEW_THRESHOLD)}",
                f"Create an invoice for <strong>{customer}</strong>.",
                _money(amount),
                "Large invoices are reviewed before they are issued.",
            )
    return None
