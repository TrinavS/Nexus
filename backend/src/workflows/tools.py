"""The fixed set of building blocks a workflow node can run. Workflow authors configure these;
they can't introduce new capabilities (the planner never sees them either)."""
import json
import re
from dataclasses import dataclass

from .. import crm

WF_TOOLS = {}


@dataclass
class WfTool:
    name: str
    icon: str
    fn: object


def wf_tool(name, icon):
    def wrap(fn):
        WF_TOOLS[name] = WfTool(name, icon, fn)
        return fn
    return wrap


_PCT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per\s*cent)", re.I)
_OPS = {">": lambda a, b: a > b, ">=": lambda a, b: a >= b, "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, "==": lambda a, b: a == b}


def requested_discount(message):
    """The discount a customer asks for, read from their own words by plain code.

    Deliberately NOT taken from the model: the customer's message is untrusted text, and the number
    that decides whether a manager must review the reply must not be something it can talk the model into.
    """
    found = [float(m) for m in _PCT.findall(message or "")]
    return min(max(found), 100.0) if found else 0.0


@wf_tool("wf_trigger", "mail")
def wf_trigger(args, ctx, db):
    inp = ctx.get("input") or {}
    if not inp.get("company") or not inp.get("message"):
        raise ValueError("The trigger needs a company and a message.")
    who = inp.get("from") or inp["company"]
    return f"Inquiry from {who}: “{inp['message'][:70]}{'…' if len(inp['message']) > 70 else ''}”"


@wf_tool("lookup_customer", "search")
def lookup_customer(args, ctx, db):
    inp = ctx["input"]
    row = crm.find_by_company(db, inp["company"])
    created = row is None
    if created:  # someone new wrote in: they become a lead in the CRM
        email = inp.get("from", "") if "@" in inp.get("from", "") else ""
        guess = (inp.get("from") or "").split("@")[0].replace(".", " ").title() if email else ""
        cid = crm.add_lead(db, inp["company"], guess, email, source="Workflow inquiry")
        row = db.execute("SELECT * FROM contacts WHERE id = ?", (cid,)).fetchone()
    crm.log_activity(db, row["id"], "inquiry", f"Inquiry received: “{inp['message'][:120]}”", ctx.get("task_id"))
    price = row["annual_price"]
    ctx["customer"] = {"id": row["id"], "company": row["company"], "contact": row["name"], "plan": row["plan"] or None,
                       "annual_price": int(price) if price is not None else None, "owner": row["owner"] or None, "stage": row["stage"]}
    ctx.setdefault("facts", {})["annual_price"] = ctx["customer"]["annual_price"]
    if created:
        return f"No CRM record for {inp['company']} · added as a new lead"
    if row["plan"] and price is not None:
        return f"{row['company']} · {row['plan']} plan · ${int(price):,}/yr · owner {row['owner'] or 'unassigned'}"
    return f"{row['company']} · {row['stage']} · owner {row['owner'] or 'unassigned'} · no plan on record"


@wf_tool("qualify_and_draft", "spark")
def qualify_and_draft(args, ctx, db):
    inp, customer = ctx["input"], ctx.get("customer")
    discount = requested_discount(inp["message"])
    ctx.setdefault("facts", {})["discount_pct"] = discount
    contact = (customer or {}).get("contact") or (inp.get("from") or "there").split("@")[0].split()[0].title()
    first = contact.split()[0]

    intent = "pricing" if discount or "price" in inp["message"].lower() else "other"
    subject = f"Re: your inquiry, {inp['company']}"
    body = (f"Hi {first},\n\nThanks for reaching out. "
            + (f"We noted your request for {discount:g}% off. A teammate will review it and confirm next steps." if discount
               else "A teammate will review your message and follow up with the details.")
            + "\n\nThe Nexus team")

    ctx["facts"]["intent"] = intent
    ctx["reply"] = {"to": inp.get("from") or contact, "subject": subject, "body": body}
    return f"Classified by workspace rules as {intent} · {discount:g}% discount requested · deterministic reply template; manager review required before sending"


@wf_tool("evaluate_condition", "filter")
def evaluate_condition(args, ctx, db):
    field, op, value, skip = args["field"], args["op"], args["value"], int(args.get("skip", 1))
    actual = ctx.get("facts", {}).get(field)
    shown = lambda v: f"{v:g}" if isinstance(v, (int, float)) else str(v)  # noqa: E731
    if actual is None:  # unknown -> fail safe: send it down the reviewed path
        met = True
        text = f"{field} is unknown → treated as met (fail-safe)"
    else:
        met = _OPS[op](actual, value)
        text = f"{field} {shown(actual)} {op} {shown(value)} → {'condition met' if met else 'condition not met'}"
    if not met:
        ctx["skip_next"] = skip
    return text


@wf_tool("manager_review", "shield")
def manager_review(args, ctx, db):
    """Runs only after a manager approved (the executor pauses on it first)."""
    ctx["reviewed"] = True
    return f"Approved by {ctx.get('decided_by', 'a manager')}"


@wf_tool("send_reply", "send")
def send_reply(args, ctx, db):
    reply = ctx.get("reply")
    if not reply:
        raise ValueError("There is no reply to send.")
    customer = ctx.get("customer")
    if customer:
        crm.log_activity(db, customer["id"], "email", f"Replied to their inquiry: “{reply['subject']}” (demo mode)", ctx.get("task_id"))
        crm.touch_contacted(db, customer["id"])
    return f"Reviewed reply “{reply['subject']}” recorded for {reply['to']} (demo mode · nothing left this workspace)"
