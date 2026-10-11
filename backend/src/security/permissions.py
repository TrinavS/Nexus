"""Approval policy and per-agent tool access.

These rules are plain code on purpose: the model plans the work, but it can't talk its way
past a policy check.
"""
from dataclasses import dataclass
from html import escape

# The numbers (refund and discount limits...) are workspace settings stored in the database; see settings.py.
# `check` receives them as `policy`; these fallbacks only apply when it is called without one.
DEFAULT_POLICY = {"refund_review_threshold": 1000, "refund_high_risk_threshold": 5000, "discount_limit_pct": 15, "invoice_review_threshold": 5000, "po_review_threshold": 5000, "stock_adjustment_threshold": 100}

# Tools that only talk; any agent may use them. A plan made of nothing else goes to the general-purpose Nexus Agent.
CHAT_TOOLS = {"respond", "answer_question"}
# Read-only lookups across the modules. Every agent may use them: they change nothing.
READ_TOOLS = {"query_crm", "query_billing", "query_marketing", "query_webinars", "query_inbox", "query_workspace"}
# Where each tool's work lands, for the capabilities list (a tool not listed here is a Sales/Finance/... specialist action).
MODULE_OF = {
    "query_crm": "CRM", "search_leads": "CRM", "create_contact": "CRM", "draft_emails": "CRM", "send_emails": "CRM", "send_discount_offer": "CRM",
    "query_billing": "Billing", "get_invoice": "Billing", "issue_refund": "Billing", "create_invoice": "Billing", "summarize_approvals": "Approvals",
    "query_marketing": "Marketing", "create_campaign_draft": "Marketing",
    "query_webinars": "Webinars", "create_webinar_draft": "Webinars", "check_stock": "Inventory", "reserve_inventory": "Inventory",
    "query_inbox": "Inbox", "create_event": "Calendar", "search_vendors": "Procurement",
    "create_team_task": "Team tasks", "query_workspace": "Workspace",
}

_SPECIALISTS = {
    "Sales Agent": {"search_leads", "create_contact", "draft_emails", "send_emails", "send_discount_offer", "create_campaign_draft", "create_webinar_draft", "create_team_task"},
    "Finance Agent": {"get_invoice", "issue_refund", "create_invoice", "summarize_approvals", "check_stock", "create_team_task"},
    "Procurement Agent": {"search_vendors", "check_stock", "list_low_stock", "adjust_stock", "create_purchase_order", "receive_purchase_order", "suggest_reorders", "create_team_task"},
    "Scheduling Agent": {"create_event", "create_team_task"},
}
AGENT_TOOLS = {a: tools | READ_TOOLS | CHAT_TOOLS for a, tools in _SPECIALISTS.items()}
# The Nexus Agent is the cross-module assistant: it can use every tool, so one plan can span CRM, billing, marketing and webinars.
AGENT_TOOLS["Nexus Agent"] = set().union(*AGENT_TOOLS.values())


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
    return f"₹{v:,.2f}"


def check(tool, args, ctx, policy=None):
    """Return a Decision if this step needs human approval, else None."""
    policy = policy or DEFAULT_POLICY
    refund_limit, refund_high = policy["refund_review_threshold"], policy["refund_high_risk_threshold"]
    discount_limit, invoice_limit = policy["discount_limit_pct"], policy["invoice_review_threshold"]
    if tool == "send_emails":
        n = len(ctx.get("drafts", []))
        if ctx.get("external_message"):
            msg = ctx["external_message"]
            return Decision("Medium", "Customer-facing message requires manager review",
                            f"Send a customer-facing message to <strong>{escape(str(msg.get('to') or 'the customer'))}</strong>.",
                            "External message", f"Subject: {escape(str(msg.get('subject') or ''))}\nDraft: {escape(str(msg.get('body') or '')[:1000])}")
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
        if amount > refund_limit:
            invoice = args.get("invoice_id") or ctx.get("invoice", {}).get("id", "the invoice")
            customer = ctx.get("invoice", {}).get("customer", "the customer")
            return Decision(
                "High" if amount > refund_high else "Medium",
                f"Refund exceeds the {_money(refund_limit)} review threshold",
                f"Issue a refund to <strong>{escape(str(customer))}</strong> on invoice {escape(str(invoice))}.",
                _money(amount),
                ctx.get("invoice", {}).get("note", "Amount is above the automatic refund limit."),
            )

    if tool == "send_discount_offer":
        pct = args.get("discount_pct") or 0
        account = escape(str(args.get("customer") or "the account"))
        reason = (f"Discount exceeds the configured {discount_limit:g}% limit; " if pct > discount_limit else "") + "AI-prepared customer-facing offer requires manager review."
        return Decision(
            "High" if pct > discount_limit else "Medium", reason,
            f"Review the proposed {pct:g}% offer for <strong>{account}</strong>.",
            f"{pct:g}% off", reason + " The current demo tool does not send an external message.",
        )

    if tool in ("manager_review", "send_reply"):
        facts = ctx.get("facts", {})
        pct = facts.get("discount_pct") or 0
        # manager_review always pauses. send_reply is a backstop: even if a workflow was edited to drop the
        # review node, a discount over the limit can't be sent unless a manager has reviewed this run.
        if tool == "manager_review" or (tool == "send_reply" and not ctx.get("reviewed")):
            company = escape(str(ctx.get("input", {}).get("company", "the customer")))
            price = facts.get("annual_price")
            reply = ctx.get("reply") or {}
            reason = (f"Discount exceeds the configured {discount_limit:g}% limit" if pct > discount_limit
                      else args.get("reason") or "Manager review requested by this workflow")
            if tool == "send_reply":
                reason += " and no manager has reviewed this reply"
            return Decision(
                "High" if pct > discount_limit else "Medium",
                reason,
                f"Send a reply to <strong>{company}</strong>" + (f" that discusses a {pct:g}% discount." if pct else "."),
                f"₹{price:,} / yr" if price else (f"{pct:g}% off" if pct else "Reply"),
                f"{reason}.\n\nDraft: “{reply.get('subject', '')}”\n{reply.get('body', '')}",
            )

    if tool == "create_invoice":
        amount = args.get("amount") or 0
        if amount > invoice_limit:
            customer = escape(str(args.get("customer") or "the customer"))
            return Decision(
                "Medium",
                f"Invoice exceeds {_money(invoice_limit)}",
                f"Create an invoice for <strong>{customer}</strong>.",
                _money(amount),
                "Large invoices are reviewed before they are issued.",
            )

    if tool == "create_purchase_order":
        items = args.get("items", [])
        total = sum((item.get("quantity", 0) or 0) * (item.get("unit_cost", item.get("unitCost", 0)) or 0) for item in items)
        if total > policy["po_review_threshold"]:
            supplier = ctx.get("supplier_name") or f"supplier {args.get('supplier_id') or args.get('supplierId')}"
            return Decision(
                "High" if total > policy["po_review_threshold"] * 2 else "Medium",
                f"Purchase order exceeds {_money(policy['po_review_threshold'])} review threshold",
                f"Create a purchase order for <strong>{escape(str(supplier))}</strong> with {len(items)} line items.",
                _money(total),
                f"Total: {_money(total)}. Large orders require manager approval.",
            )

    if tool == "adjust_stock":
        signed = int(args.get("delta") or 0)
        if abs(signed) > policy["stock_adjustment_threshold"]:
            sku = args.get("sku") or ctx.get("product", {}).get("sku", "the product")
            return Decision(
                "Medium",
                f"Stock adjustment exceeds {policy['stock_adjustment_threshold']} units",
                f"Adjust stock for <strong>{escape(str(sku))}</strong> by {signed:+d} units.",
                f"{abs(signed)} units",
                f"Reason: {args.get('reason', 'Manual adjustment')}. Large adjustments are reviewed.",
            )
    return None
