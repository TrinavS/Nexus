"""Turn a request into a validated plan: Ollama first, rule-based fallback if it is unavailable."""
import re

from ..security.permissions import AGENT_TOOLS, CHAT_TOOLS
from . import llm
from .ollama import OllamaBadOutput, OllamaError
from .prompts import planner_system_prompt
from .tools import TOOLS

MAX_STEPS = 6
_ARG_TYPES = {
    "query": "string", "days": "number", "invoice_id": "string", "amount": "number", "customer": "string",
    "discount_pct": "number", "title": "string", "when": "string", "message": "string",
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "agent": {"type": "string", "enum": list(AGENT_TOOLS)},
        "summary": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "detail": {"type": "string"},
                    "tool": {"type": "string", "enum": list(TOOLS)},
                    "args": {"type": "object", "properties": {k: {"type": v} for k, v in _ARG_TYPES.items()}},
                },
                "required": ["name", "tool"],
            },
        },
    },
    "required": ["title", "agent", "steps"],
}


class PlanError(Exception):
    pass


def make_plan(text):
    """Returns (plan, source). `source` says who produced it, for the audit log.

    A malformed model reply gets one retry with the problem spelled out; an unreachable model goes
    straight to the rule-based fallback.
    """
    messages = [{"role": "system", "content": planner_system_prompt()}, {"role": "user", "content": text}]
    problem = None
    for attempt in range(2):
        try:
            raw = llm.chat_json(messages, PLAN_SCHEMA)
            return validate_plan(raw, text), llm.model_name() + (" (after retry)" if attempt else "")
        except (OllamaBadOutput, PlanError) as e:
            problem = e
            messages = messages + [{"role": "user", "content": f"That reply was not usable ({e}). Reply again with a valid plan only."}]
        except OllamaError as e:  # unreachable
            problem = e
            break
    return validate_plan(fallback_plan(text), text), f"rule-based fallback ({problem})"


def _clean_args(args):
    out = {}
    for k, v in (args or {}).items():
        kind = _ARG_TYPES.get(k)
        if kind == "number":
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                continue
        elif kind == "string" and v not in (None, ""):
            out[k] = str(v)
    return out


def validate_plan(raw, text):
    """Never trust model output: drop unknown tools, enforce per-agent tool access, cap length."""
    if not isinstance(raw, dict):
        raise PlanError("plan is not an object")
    steps = []
    for s in raw.get("steps") or []:
        if isinstance(s, dict) and s.get("tool") in TOOLS:
            steps.append({
                "name": str(s.get("name") or TOOLS[s["tool"]].name.replace("_", " ").capitalize())[:80],
                "detail": str(s.get("detail") or "")[:160],
                "tool": s["tool"],
                "args": _clean_args(s.get("args")),
            })
    if not steps:
        raise PlanError("plan has no usable steps")

    needed = {s["tool"] for s in steps} - CHAT_TOOLS
    agent = raw.get("agent")
    notes = []
    if not needed:  # talking only: the general-purpose agent handles it
        agent = "Nexus Agent"
    elif agent not in AGENT_TOOLS or not needed <= AGENT_TOOLS[agent]:
        covering = [a for a, t in AGENT_TOOLS.items() if a != "Nexus Agent" and needed <= t]
        if covering:
            if agent in AGENT_TOOLS:
                notes.append(f"{agent} can't use all planned tools; reassigned to {covering[0]}")
            agent = covering[0]
        else:  # mixed bag: keep the agent that covers the most steps and drop the rest
            agent = agent if agent in AGENT_TOOLS and agent != "Nexus Agent" else max(
                (a for a in AGENT_TOOLS if a != "Nexus Agent"), key=lambda a: len(needed & AGENT_TOOLS[a]))
            dropped = [s["name"] for s in steps if s["tool"] not in AGENT_TOOLS[agent]]
            steps = [s for s in steps if s["tool"] in AGENT_TOOLS[agent]]
            notes.append(f"Dropped steps {agent} may not run: {', '.join(dropped)}")
    if not steps:
        raise PlanError("no steps left after permission check")

    title = str(raw.get("title") or text)[:80]
    return {"title": title, "agent": agent, "summary": str(raw.get("summary") or "")[:300], "steps": steps[:MAX_STEPS], "notes": notes}


# --- fallback -------------------------------------------------------------------------------

def _num(text, pattern):
    m = re.search(pattern, text, re.I)
    return float(m.group(1).replace(",", "")) if m else None


def _sku(text):
    m = re.search(r"\b([A-Z]{2,4}-\d{3})\b", text, re.I)
    return m.group(1).upper() if m else None


def fallback_plan(text):
    t = text.lower()
    inv = re.search(r"inv-\d+", t)
    invoice_id = inv.group(0).upper() if inv else None
    sku = _sku(text)
    amount = _num(text, r"[₹$]\s?([\d,]+(?:\.\d+)?)")
    customer = None
    m = re.search(r"(?:for|to)\s+([A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*)*)", text)
    if m:
        customer = m.group(1)

    def step(name, detail, tool, **args):
        return {"name": name, "detail": detail, "tool": tool, "args": args}

    if re.match(r"(hi|hello|hey|good (morning|afternoon|evening)|thanks|thank you)\b", t):
        return {"title": "Greeting", "agent": "Nexus Agent",
                "steps": [step("Reply", "Say hello", "respond", message="Hello! I can follow up with leads, handle refunds and invoices, schedule meetings, find suppliers, check stock, or answer questions about company policy. What would you like to do?")]}
    if not invoice_id and (t.rstrip().endswith("?") or re.match(r"(what|how|when|why|who|which|does|do|is|are|can|should)\b", t)):
        return {"title": text[:60], "agent": "Nexus Agent",
                "steps": [step("Look up the answer", "Search the Knowledge Base", "answer_question", query=text)]}
    if "refund" in t:
        steps = [step("Retrieve invoice details", f"Read {invoice_id or 'the invoice'} from billing", "get_invoice", invoice_id=invoice_id),
                 step("Issue refund", "Refund through Stripe test mode", "issue_refund", invoice_id=invoice_id, **({"amount": amount} if amount else {}))]
        return {"title": f"Refund request · {invoice_id or 'invoice'}", "agent": "Finance Agent", "steps": steps}
    if "invoice" in t and ("generate" in t or "create" in t or "send" in t) and amount:
        return {"title": "Create invoice", "agent": "Finance Agent",
                "steps": [step("Create invoice", "Create the invoice in demo billing", "create_invoice", customer=customer, amount=amount)]}
    if "approval" in t:
        return {"title": "Summarize pending approvals", "agent": "Finance Agent",
                "steps": [step("Summarize approvals", "Read approvals waiting for review", "summarize_approvals")]}
    if "discount" in t or "offer" in t:
        pct = _num(text, r"(\d+(?:\.\d+)?)\s*%")
        return {"title": "Discounted offer", "agent": "Sales Agent",
                "steps": [step("Send discounted offer", "Prepare and send the offer", "send_discount_offer", customer=customer, **({"discount_pct": pct} if pct else {}))]}
    if "webinar" in t:
        return {"title": "Webinar draft", "agent": "Sales Agent",
                "steps": [step("Draft the webinar", "Write the title, description and agenda", "create_webinar_draft", query=text[:200])]}
    if any(w in t for w in ("campaign", "newsletter", "drip", "nurture", "re-engage", "reengage", "promotion")):
        return {"title": "Marketing campaign draft", "agent": "Sales Agent",
                "steps": [step("Draft the campaign", "Write the emails for a manager to review", "create_campaign_draft", query=text[:300])]}
    if any(w in t for w in ("lead", "follow up", "follow-up", "email")):
        return {"title": "Follow up with leads", "agent": "Sales Agent", "steps": [
            step("Checking CRM", "Search recent leads in the demo CRM", "search_leads"),
            step("Drafting follow-up emails", "Personalize each draft by company and stage", "draft_emails"),
            step("Sending emails", "Runs only after approval", "send_emails")]}
    if any(w in t for w in ("schedule", "meeting", "calendar")):
        return {"title": "Schedule meeting", "agent": "Scheduling Agent",
                "steps": [step("Create calendar event", "Add the meeting to the team calendar", "create_event", title=text[:60])]}
    if any(w in t for w in ("supplier", "vendor", "procure", "source")):
        return {"title": "Find suppliers", "agent": "Procurement Agent",
                "steps": [step("Search suppliers", "Compare vendors on price and lead time", "search_vendors", query=text[:60])]}
    
    # Inventory fallback patterns
    if any(w in t for w in ("low stock", "reorder", "restock", "stock check", "check stock")):
        steps = [step("List low stock items", "Find products below reorder point", "list_low_stock")]
        if "reorder" in t or "restock" in t:
            steps.append(step("Get reorder suggestions", "AI recommendations per supplier", "suggest_reorders"))
        return {"title": "Check stock & reorder", "agent": "Procurement Agent", "steps": steps}
    if sku and ("stock" in t or "inventory" in t or "available" in t or "on hand" in t):
        return {"title": f"Check stock · {sku}", "agent": "Procurement Agent",
                "steps": [step("Check stock", f"Look up {sku} inventory levels", "check_stock", sku=sku)]}
    if "purchase order" in t or "create po" in t or "new po" in t:
        return {"title": "Create purchase order", "agent": "Procurement Agent",
                "steps": [step("Create purchase order", "Order stock from supplier", "create_purchase_order")]}
    if "receive" in t and ("po" in t or "purchase order" in t):
        return {"title": "Receive purchase order", "agent": "Procurement Agent",
                "steps": [step("Receive PO items", "Update stock from delivery", "receive_purchase_order")]}
    if "reserve" in t or "allocate" in t:
        return {"title": "Reserve inventory", "agent": "Sales Agent",
                "steps": [step("Reserve stock", "Allocate inventory for order", "reserve_inventory")]}
    if "adjust" in t and ("stock" in t or "inventory" in t):
        return {"title": "Adjust stock", "agent": "Procurement Agent",
                "steps": [step("Adjust stock", "Record stock count or write-off", "adjust_stock")]}
    
    return {"title": text[:60], "agent": "Nexus Agent",
            "steps": [step("Reply", "No business action needed", "respond",
                           message="I couldn't map this to an agent action yet. Try describing a lead follow-up, refund, invoice, meeting, supplier search, stock check, or purchase order.")]}
