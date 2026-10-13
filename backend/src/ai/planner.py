"""Turn a request into a validated plan: Ollama first, rule-based fallback if it is unavailable."""
import re

from .. import crm
from ..security.permissions import AGENT_TOOLS, CHAT_TOOLS, READ_TOOLS
from . import llm
from .ollama import OllamaBadOutput, OllamaError
from .prompts import planner_system_prompt
from .tools import TOOLS

MAX_STEPS = 6
_ARG_TYPES = {
    "query": "string", "days": "number", "invoice_id": "string", "amount": "number", "customer": "string",
    "discount_pct": "number", "title": "string", "when": "string", "message": "string",
    "stage": "string", "name": "string", "company": "string", "email": "string", "phone": "string", "status": "string",
    "description": "string", "priority": "string", "due_at": "string", "assignee": "string",
    "module": "string", "limit": "number",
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


_SPECIALIST_TOOLS = {a: t for a, t in AGENT_TOOLS.items() if a != "Nexus Agent"}


class PlanError(Exception):
    pass


_REMOVAL = re.compile(r"\b(remove|delete|erase|discard|archive|get rid of|drop)\b")
_COMPLEX = re.compile(r"\b(and|then|also|after|invoice|campaign|webinar|follow[- ]?up|email them|send|refund|discount)\b", re.I)


def _quick_plan(text):
    """Requests simple enough that the rules read them exactly: adding one person to the CRM. Anything with extra asks goes to the model."""
    if len(text) > 200 or _COMPLEX.search(text.replace("and Co", "")):
        return None
    plan = fallback_plan(text)
    step = plan["steps"][0]
    if plan["agent"] == "Nexus Agent" and len(plan["steps"]) == 1 and step["tool"] == "create_contact" and step["args"].get("name"):
        return plan
    return None


def make_plan(text, history=""):
    """Returns (plan, source). `source` says who produced it, for the audit log.

    A malformed model reply gets one retry with the problem spelled out; an unreachable model goes
    straight to the rule-based fallback.
    """
    quick = _quick_plan(text)
    if quick:    # a plain "add X as a lead" is parsed exactly by the rules; asking the model adds seconds and a chance to fail
        return validate_plan(quick, text), "rule-based (fast path)"
    system = planner_system_prompt()
    if history:   # earlier requests in this conversation, so "send them an invoice" can be resolved
        system += "\n\nRecent conversation, oldest first (use it only to resolve words like 'them', 'that campaign', 'the same customer'):\n" + history
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]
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
    return validate_plan(fallback_plan(text, history), text), f"rule-based fallback ({problem})"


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
            if k == "stage":                       # a model may invent a stage; only real pipeline stages get through
                v = crm.match_stage(str(v))
                if v is None:
                    continue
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

    _fill_missing_args(steps, text)
    steps = _drop_idle_reads(steps, text)
    needed = {s["tool"] for s in steps} - CHAT_TOOLS - READ_TOOLS
    agent = raw.get("agent")
    notes = []
    if not needed:  # talking only: the general-purpose agent handles it
        agent = "Nexus Agent"
    elif agent not in AGENT_TOOLS or not needed <= AGENT_TOOLS[agent] or (agent == "Nexus Agent" and len({a for a, t in _SPECIALIST_TOOLS.items() if needed & t}) <= 1):
        covering = [a for a, t in _SPECIALIST_TOOLS.items() if needed <= t | READ_TOOLS | CHAT_TOOLS]
        if covering:
            if agent in AGENT_TOOLS and agent != "Nexus Agent":
                notes.append(f"{agent} can't use all planned tools; reassigned to {covering[0]}")
            agent = covering[0]
        else:  # the work spans several specialists: the cross-module Nexus Agent runs it
            agent = "Nexus Agent"
    if not steps:
        raise PlanError("no steps left after permission check")

    title = str(raw.get("title") or text)[:80]
    return {"title": title, "agent": agent, "summary": str(raw.get("summary") or "")[:300], "steps": steps[:MAX_STEPS], "notes": notes}


_ASKS_TO_LOOK = re.compile(r"\b(check|look|find|show|list|see|how many|who|which|what|review|first|then|compare|count|status)\b")


def _drop_idle_reads(steps, text):
    """A read step before an action does nothing unless the person asked to look (no action consumes what a read found), so models' padding is removed."""
    acts = [s for s in steps if s["tool"] not in READ_TOOLS and s["tool"] not in CHAT_TOOLS]
    if acts and len(acts) < len(steps) and not _ASKS_TO_LOOK.search(text.lower()):
        kept = [s for s in steps if s["tool"] not in READ_TOOLS]
        return kept or steps
    return steps


_FILLABLE = {"create_invoice", "create_contact", "issue_refund", "get_invoice", "send_discount_offer"}


def _fill_missing_args(steps, text):
    """Models sometimes drop details the request plainly contains (an amount, a name). Fill only what is missing, from the request text itself."""
    if not any(s["tool"] in _FILLABLE for s in steps):
        return
    try:
        mine = {}
        for fb in fallback_plan(text)["steps"]:
            mine.setdefault(fb["tool"], fb["args"])
    except Exception:
        return
    for s in steps:
        for k, v in mine.get(s["tool"], {}).items() if s["tool"] in _FILLABLE else ():
            s["args"].setdefault(k, v)


# --- fallback -------------------------------------------------------------------------------

def _num(text, pattern):
    m = re.search(pattern, text, re.I)
    return float(m.group(1).replace(",", "")) if m else None


def _sku(text):
    m = re.search(r"\b([A-Z]{2,4}-\d{3})\b", text, re.I)
    return m.group(1).upper() if m else None


def _sku(text):
    m = re.search(r"\b([A-Z]{2,4}-\d{3})\b", text, re.I)
    return m.group(1).upper() if m else None



# --- cross-module requests (reading data, creating contacts, combining modules) ---------------------

_QUERY_START = re.compile(r"^(how many|how much|how is|how are|show|list|what|which|who|any|give me|tell me|find|get|count|summari[sz]e|do we|are there|is there|check|status)\b")
_ACTION_WORDS = ("follow up", "follow-up", "send ", "email them", "draft", "create", "add ", "schedule", "launch", "refund", "write", "set up", "plan a")
_MODULES = [  # first match wins
    ("query_inbox", ("inbox", "conversation", "messages", "unread", "whatsapp", "support ticket")),
    ("query_webinars", ("webinar", "registrant", "attendee")),
    ("query_marketing", ("campaign", "newsletter", "open rate", "marketing")),
    ("query_billing", ("billing", "invoice", "subscription", "usage", "revenue", "payment", "our plan")),
    ("query_crm", ("contact", "lead", "customer", "pipeline", "crm", "deal", "prospect", "people")),
    ("query_workspace", ("order", "orders", "inventory", "sku", "product", "team task", "assigned task", "my tasks", "agent task", "automation", "approval", "approvals", "knowledge base", "document", "documents")),
]
_NAME = r"([A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*)*)"


_NOT_A_NAME = {"crm", "nexus", "lead", "contact", "new", "a", "an", "the"}


def _contact_name(text):
    """The person being added: after 'lead/contact (named)' ("add a lead named Jane Doe"), or straight after the verb ("add Ravi Kumar from Zenith as a lead")."""
    for pattern in (r"(?:contact|lead)\s+(?:called |named )?" + _NAME, r"\b(?i:add|create|save|register)\s+(?i:an?\s+)?(?i:new\s+)?(?i:crm\s+)?(?i:contact\s+|lead\s+)?(?i:called\s+|named\s+)?" + _NAME):
        m = re.search(pattern, text)
        if m and m.group(1).lower() not in _NOT_A_NAME and not crm.match_stage(m.group(1)):
            return m.group(1)
    return None


def _days(t):
    m = re.search(r"(?:last|past)\s+(\d+)\s+days?", t)
    if m:
        return int(m.group(1))
    return 7 if re.search(r"this week|last week|past week", t) else 30 if "this month" in t else 1 if "today" in t else None


def _stage(t):
    return next((s for s in crm.STAGES if s.lower() in t), None)


def _subject(text):
    """The name or company a question is about: quoted text, or capitalised words after about/for/at/from/with."""
    q = re.search(r"[\"“]([^\"”]+)[\"”]", text)
    if q:
        return q.group(1)[:80]
    m = re.search(r"\b(?:about|for|at|from|with|on|of)\s+" + _NAME, text)
    return m.group(1) if m and m.group(1).lower() not in ("crm", "nexus") else None


def _module_plan(text, t, invoice_id, amount, customer):
    def step(label, detail, tool, **args):
        return {"name": label, "detail": detail, "tool": tool, "args": {k: v for k, v in args.items() if v not in (None, "")}}

    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    phone = re.search(r"\+?\d[\d\s().-]{7,}\d", text)
    stage = _stage(t)

    # add a person to the CRM (optionally followed by an invoice for them)
    if (re.search(r"\b(add|create|new|save|register)\b.*\b(contact|lead)\b", t) or re.search(r"\b(add|save|register)\b.*\b(to|in|into)\s+(the\s+)?crm\b", t)) and "campaign" not in t:
        name = _contact_name(text)
        c = re.search(r"\b(?:at|from|of|company)\s+" + _NAME, text)
        company = c.group(1) if c else None
        if name and company and name.endswith(company):
            name = name[: -len(company)].strip() or None
        steps = [step("Add the contact", "Create the CRM record", "create_contact", name=name, company=company, email=email.group(0) if email else None,
                      phone=phone.group(0).strip() if phone else None, stage=_stage(t))]
        if "invoice" in t and amount is not None:
            steps.append(step("Create the invoice", "Issue it and link it to the CRM record", "create_invoice", customer=company or name, amount=amount))
        return {"title": f"Add contact · {name or 'new'}", "agent": "Nexus Agent", "steps": steps}

    # read data
    if (_QUERY_START.match(t) or t.rstrip().endswith("?")) and not any(w in t for w in _ACTION_WORDS):
        if invoice_id:
            return {"title": f"Look up {invoice_id}", "agent": "Finance Agent",
                    "steps": [step("Retrieve invoice details", f"Read {invoice_id} from billing", "get_invoice", invoice_id=invoice_id)]}
        for tool, words in _MODULES:
            if any(w in t for w in words):
                subject = _subject(text)
                args = {"query": subject}
                if tool == "query_workspace":
                    args["module"] = next((module for words, module in (
                        (("order", "orders"), "orders"), (("inventory", "sku", "product"), "inventory"),
                        (("team task", "assigned task", "my tasks"), "team_tasks"), (("approval", "approvals"), "approvals"),
                        (("agent task",), "agent_tasks"), (("automation",), "automations"),
                        (("knowledge base", "document", "documents"), "knowledge")) if any(word in t for word in words)), "all")
                if tool == "query_crm":
                    args.update(stage=stage, days=_days(t))
                if tool in ("query_marketing", "query_webinars"):
                    args["status"] = next((w for w in ("running", "draft", "paused", "completed", "cancelled", "scheduled", "live") if w in t), None)
                label = tool[len("query_"):].replace("crm", "CRM").capitalize()
                return {"title": text[:60], "agent": "Nexus Agent",
                        "steps": [step(f"Read {label} data", "Count it straight from the workspace", tool, **args)]}

    # read, then act on what was found (a stage's contacts -> a campaign for them)
    if stage and any(w in t for w in ("campaign", "newsletter", "drip")) and any(w in t for w in ("create", "draft", "write", "start")):
        return {"title": f"Campaign for “{stage}”", "agent": "Nexus Agent", "steps": [
            step("Check who is in the stage", f"Count contacts in “{stage}”", "query_crm", stage=stage),
            step("Draft the campaign", "Write the emails for a manager to review", "create_campaign_draft", query=text[:300], stage=stage)]}
    return None


def fallback_plan(text, history=""):
    t = text.lower()
    inv = re.search(r"inv-\d+", t)
    invoice_id = inv.group(0).upper() if inv else None
    sku = _sku(text)
    amount = _num(text, r"₹\s?([\d,]+(?:\.\d+)?)")
    customer = None
    m = re.search(r"(?:for|to)\s+([A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*)*)", text)
    if m:
        customer = m.group(1)
    if not customer:      # "Send Juniper Labs a 22% discount", "Offer Acme a 10% renewal discount"
        m = re.search(r"\b(?i:offer|send|give)\s+([A-Z][\w&'.-]*(?:\s+[A-Z][\w&'.-]*)*)\s+(?:an?\s+|the\s+)?\d", text)
        if m:
            customer = m.group(1)

    def step(name, detail, tool, **args):
        return {"name": name, "detail": detail, "tool": tool, "args": args}

    if re.match(r"(hi|hello|hey|good (morning|afternoon|evening)|thanks|thank you)\b", t):
        return {"title": "Greeting", "agent": "Nexus Agent",
                "steps": [step("Reply", "Say hello", "respond", message="Hello! I can follow up with leads, handle refunds and invoices, schedule meetings, find suppliers, check stock, or answer questions about company policy. What would you like to do?")]}
    if _REMOVAL.search(t):     # no tool removes anything; guessing a different action here would be worse than saying so
        return {"title": "Can't remove records", "agent": "Nexus Agent",
                "steps": [step("Explain", "Removing is not something the agent does", "respond",
                               message="I can't delete or remove records, so nothing was changed. To remove a CRM contact, open it in the CRM and use Delete contact on its Details & notes tab.")]}
    plan = _module_plan(text, t, invoice_id, amount, customer)
    if plan:
        return plan
    if re.search(r"\b(create|make|add|assign)\b.*\b(task|follow[- ]?up)\b", t):
        quoted = re.search(r"[\"“]([^\"”]+)[\"”]", text)
        priority = next((p for p in ("urgent", "high", "low") if re.search(rf"\b{p}\b", t)), "medium")
        return {"title": "Create a team task", "agent": "Nexus Agent", "steps": [
            step("Create team task", "Add an internal task for the human team", "create_team_task",
                 title=(quoted.group(1) if quoted else text[:120]), priority=priority)]}
    if not invoice_id and (t.rstrip().endswith("?") or re.match(r"(what|how|when|why|who|which|does|do|is|are|can|should)\b", t)):
        return {"title": text[:60], "agent": "Nexus Agent",
                "steps": [step("Look up the answer", "Search the Knowledge Base", "answer_question", query=text)]}
    if "refund" in t:
        steps = [step("Retrieve invoice details", f"Read {invoice_id or 'the invoice'} from billing", "get_invoice", invoice_id=invoice_id),
                 step("Issue refund", "Refund through Stripe test mode", "issue_refund", invoice_id=invoice_id, **({"amount": amount} if amount else {}))]
        return {"title": f"Refund request · {invoice_id or 'invoice'}", "agent": "Finance Agent", "steps": steps}
    if "invoice" in t and ("generate" in t or "create" in t or "send" in t) and amount is not None:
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
    if any(w in t for w in ("follow up", "follow-up", "followup", "reach out", "nurture", "email")):     # asking for outreach, not merely mentioning a lead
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
