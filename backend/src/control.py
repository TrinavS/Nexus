"""The AI action control plane.

An agent's command becomes a structured PLAN (steps with tools and arguments). Before anything changes, the plan goes through:

  1. PREFLIGHT   backend checks on every step: the data it needs, whether the agent and the workspace allow it, whether it would duplicate
                 something already done, whether the integration it needs is on, and whether a person must approve it.
  2. PREVIEW     what each step would touch and what should be true afterwards, shown to a person before anything runs.
  3. AUTHORIZE   a person runs the plan; sensitive steps also need approval. An approval is bound to the exact plan version (its hash):
                 change the plan and the old approval no longer counts.
  4. EXECUTE     each step is checked again right before it runs, because the world may have changed since the preview.
  5. VERIFY      after a step, the saved records are read back to confirm the change really happened.

Every execution is recorded against its plan version and approval, and results are reported as verified, unverified or failed.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta
from html import escape

from . import connectors, crm, settings
from .ai.tools import TOOLS
from .security.permissions import AGENT_TOOLS, CHAT_TOOLS, READ_TOOLS, Decision, check
from .settings import WRITE_TOOLS
from .timefmt import now_iso

TITLES = {
    "create_contact": "Add a contact to the CRM", "create_invoice": "Create an invoice", "issue_refund": "Issue a refund", "send_emails": "Send follow-up emails",
    "send_discount_offer": "Send a discounted offer", "create_campaign_draft": "Draft a marketing campaign", "create_webinar_draft": "Draft a webinar",
    "create_event": "Create a calendar event", "search_leads": "Find leads in the CRM", "draft_emails": "Write follow-up email drafts", "get_invoice": "Look up an invoice",
    "search_vendors": "Search suppliers", "summarize_approvals": "Summarise pending approvals", "answer_question": "Answer from the Knowledge Base", "respond": "Reply",
    "query_crm": "Read CRM data", "query_billing": "Read billing data", "query_marketing": "Read marketing data", "query_webinars": "Read webinar data", "query_inbox": "Read inbox data", "create_team_task": "Create a team task",
}
DUPLICATE_WINDOW_MIN = 10
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def kind_of(tool):
    return "write" if tool in WRITE_TOOLS else "read" if tool in READ_TOOLS or tool in CHAT_TOOLS else "prepare"


# --- plans, versions and hashes ------------------------------------------------------------------------

def plan_hash(plan):
    """A fingerprint of what the plan would DO (who runs it, which tools, which arguments). Names and wording don't count."""
    body = {"agent": plan["agent"], "steps": [{"tool": s["tool"], "args": s.get("args", {})} for s in plan["steps"]]}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def action_id(task_id, h, index):
    """Stable ID for one logical plan step; retries and competing runners derive the same key."""
    token = hashlib.sha256(f"{task_id}:{h}:{index}".encode()).hexdigest()
    return "act_" + token[:40]


def initialize_actions(db, task_id, plan, version, h):
    """Persist pending action identities before execution starts."""
    for index, step in enumerate(plan["steps"]):
        key = action_id(task_id, h, index)
        db.execute("UPDATE task_steps SET action_id = ? WHERE task_id = ? AND plan_index = ?", (key, task_id, index))
        db.execute(
            "INSERT OR IGNORE INTO agent_actions (action_id, task_id, plan_version, plan_hash, step_index, tool, args_json, status, updated_at) "
            "VALUES (?,?,?,?,?,?,?,'pending',?)",
            (key, task_id, version, h, index, step["tool"], json.dumps(step.get("args", {}), sort_keys=True), now_iso()),
        )
    db.commit()


def claim_action(db, key, task_id, version, h, index, step, retry_safe=False):
    """Atomically claim an action or return its persisted state to a concurrent runner."""
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute("SELECT * FROM agent_actions WHERE action_id = ?", (key,)).fetchone()
        now = now_iso()
        if row is None:
            db.execute(
                "INSERT INTO agent_actions (action_id, task_id, plan_version, plan_hash, step_index, tool, args_json, status, attempts, started_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,'running',1,?,?)",
                (key, task_id, version, h, index, step["tool"], json.dumps(step.get("args", {}), sort_keys=True), now, now),
            )
            db.commit()
            return {"state": "claimed", "attempt": 1}
        if row["status"] == "pending" or (row["status"] == "failed" and retry_safe):
            attempt = row["attempts"] + 1
            db.execute("UPDATE agent_actions SET status='running', attempts=?, verification='not_applicable', detail='', result='', started_at=?, finished_at=NULL, updated_at=? WHERE action_id=?",
                       (attempt, now, now, key))
            db.commit()
            return {"state": "claimed", "attempt": attempt}
        db.commit()
        return {"state": row["status"], "attempt": row["attempts"], "row": row}
    except Exception:
        db.rollback()
        raise


def finish_action(db, key, status, verification, detail, result=""):
    db.execute("UPDATE agent_actions SET status=?, verification=?, detail=?, result=?, finished_at=?, updated_at=? WHERE action_id=?",
               (status, verification, (detail or "")[:600], (result or "")[:600], now_iso(), now_iso(), key))
    db.commit()


def action_stale(row, minutes=5):
    if not row or not row["updated_at"]:
        return False
    try:
        return (datetime.now() - datetime.fromisoformat(row["updated_at"])).total_seconds() >= minutes * 60
    except (TypeError, ValueError):
        return False


def save_version(db, task_id, plan, user, reason):
    """Record a plan as the task's next version. Returns (version, hash)."""
    h = plan_hash(plan)
    version = (db.execute("SELECT MAX(version) FROM action_plans WHERE task_id = ?", (task_id,)).fetchone()[0] or 0) + 1
    db.execute("INSERT INTO action_plans (task_id, version, hash, plan_json, reason, created_by, created_at) VALUES (?,?,?,?,?,?,?)",
               (task_id, version, h, json.dumps(plan), reason, user, now_iso()))
    db.execute("UPDATE tasks SET plan_version = ?, plan_hash = ? WHERE id = ?", (version, h, task_id))
    db.commit()
    return version, h


def needs_review(db, task, plan, pre=None):
    """Should a person see this plan before it runs?"""
    if task["workflow_id"]:
        return False                                  # a workflow run follows a design someone already reviewed
    mode = settings.get_all(db)["plan_review"]
    if mode == "off":
        return False
    if all(kind_of(s["tool"]) in ("read",) for s in plan["steps"]):
        return False                                  # answering a question changes nothing
    return mode == "always" or any(kind_of(s["tool"]) == "write" for s in plan["steps"])


# --- describing a step: what it touches and what should result -----------------------------------------

def _contact_for(db, args):
    name = str(args.get("customer") or "").strip()
    return crm.find_by_company(db, name) if name else None


def _eligible_leads(db):
    marks = ",".join("?" * len(crm.PIPELINE))
    rows = db.execute(f"SELECT * FROM contacts WHERE stage IN ({marks}) AND created_at >= ? ORDER BY id", (*crm.PIPELINE, crm.days_ago_iso(crm.RECENT_DAYS))).fetchall()
    recent = crm.days_ago_iso(crm.RECENT_DAYS)
    return [r for r in rows if not r["active_conversation"] and not (r["last_contacted_at"] and r["last_contacted_at"] >= recent)]


def _invoice(db, number):
    number = str(number or "").upper()
    row = db.execute("SELECT * FROM customer_invoices WHERE number = ?", (number,)).fetchone()
    if row:
        return {"id": row["number"], "customer": row["customer"], "amount": row["amount_cents"] / 100, "status": row["status"], "stored": True}
    return None                      # invoices exist only as workspace billing records (demo workspaces get theirs from the seed)


def _money(v):
    return f"₹{v:,.2f}"


def describe(db, plan, i):
    """{title, kind, targets: [{type, label, note}], outcome}"""
    s = plan["steps"][i]
    tool, a = s["tool"], s.get("args", {})
    t = {"title": s.get("name") or TITLES.get(tool, tool), "kind": kind_of(tool), "targets": [], "outcome": ""}
    add = lambda typ, label, note="": t["targets"].append({"type": typ, "label": label, "note": note})   # noqa: E731
    if tool == "create_contact":
        add("New CRM contact", f"{a.get('name') or '(no name)'} · {a.get('company') or 'Not provided'}", a.get("email") or "no email")
        t["outcome"] = f"A new {a.get('stage') or 'New lead'} contact exists in the CRM."
    elif tool == "create_invoice":
        c = _contact_for(db, a)
        add("Customer", a.get("customer") or "(no customer)", f"linked to CRM contact {c['name']}" if c else "no matching CRM contact; the invoice is still saved")
        add("New invoice", _money(a["amount"]) if a.get("amount") else "(no amount)", "numbered automatically")
        t["outcome"] = "An invoice for that customer and amount is saved in Billing."
    elif tool in ("issue_refund", "get_invoice"):
        inv = _invoice(db, a.get("invoice_id")) if a.get("invoice_id") else None
        if inv:
            add("Invoice", f"{inv['id']} · {inv['customer']} · {_money(inv['amount'])}", f"currently {inv['status']}")
        else:
            add("Invoice", a.get("invoice_id") or "(not given)", "not found in billing")
        if tool == "issue_refund":
            t["outcome"] = f"{_money(a.get('amount') or (inv or {}).get('amount') or 0)} is refunded in Stripe test mode" + (" and the invoice is marked refunded." if inv and inv["stored"] else ".")
        else:
            t["outcome"] = "Nothing changes; the invoice details are read."
    elif tool == "send_discount_offer":
        c = _contact_for(db, a)
        add("Account", a.get("customer") or "(no account)", f"CRM contact {c['name']}" if c else "not in the CRM")
        t["outcome"] = f"An offer at {a.get('discount_pct', 0):g}% off is sent" + (" and logged on their CRM timeline." if c else " (nothing to log: no CRM record).")
    elif tool == "send_emails":
        n = len(_eligible_leads(db))
        add("Leads", f"up to {n} lead{'s' if n != 1 else ''} from the CRM", "the drafts from the earlier step")
        t["outcome"] = "Each email is sent (simulated) and recorded on the lead's CRM timeline."
    elif tool == "search_leads":
        add("CRM", f"{len(_eligible_leads(db))} lead(s) currently eligible", "added in the last 7 days, not already in conversation")
        t["outcome"] = "Nothing changes; leads are read."
    elif tool == "draft_emails":
        add("Drafts", "one personalised draft per lead", "written, not sent")
        t["outcome"] = "Nothing is sent. Drafts are prepared for the next step."
    elif tool == "create_campaign_draft":
        add("New campaign draft", (a.get("title") or a.get("query") or "(no goal)")[:90], f"audience: {a.get('stage') or 'New lead and Qualified'}")
        t["outcome"] = "A draft campaign exists. Launching it later still needs a manager's approval."
    elif tool == "create_webinar_draft":
        add("New webinar draft", (a.get("title") or a.get("query") or "(no topic)")[:90], "a week from now, unpublished")
        t["outcome"] = "A draft webinar exists. A person publishes it."
    elif tool == "create_event":
        add("Calendar", a.get("title") or "Meeting", a.get("when") or "next available slot")
        t["outcome"] = "The event is added to the (demo) team calendar."
    elif tool == "create_team_task":
        add("Team task", a.get("title") or "(no title)", f"{a.get('priority') or 'medium'} priority · assigned to {a.get('assignee') or 'the team'}")
        t["outcome"] = "A task with these details is saved in the team task list and appears in workload reporting."
    elif tool in READ_TOOLS:
        add(MODULE_NAME.get(tool, "Workspace"), "current data", "")
        t["outcome"] = "Nothing changes; data is read and summarised."
    else:
        t["outcome"] = "Nothing changes."
    return t


MODULE_NAME = {"query_crm": "CRM", "query_billing": "Billing", "query_marketing": "Marketing", "query_webinars": "Webinars", "query_inbox": "Inbox"}


# --- the checks ---------------------------------------------------------------------------------------

def _required(db, plan, i):
    s = plan["steps"][i]
    tool, a = s["tool"], s.get("args", {})
    earlier = {x["tool"] for x in plan["steps"][:i]}
    if tool == "create_contact":
        if not str(a.get("name") or "").strip():
            return "A contact needs a name."
        if a.get("email") and not _EMAIL.match(str(a["email"])):
            return f"“{a['email']}” isn't a valid email address."
        if a.get("stage") and not crm.match_stage(a["stage"]):
            return f"“{a['stage']}” isn't a pipeline stage."
    elif tool == "create_invoice":
        if not str(a.get("customer") or "").strip():
            return "An invoice needs a customer."
        if not a.get("amount") or a["amount"] <= 0:
            return "An invoice needs an amount above ₹0."
        if a["amount"] > 100_000_000:
            return "The invoice amount is too large."
    elif tool in ("issue_refund", "get_invoice"):
        if not a.get("invoice_id") and "get_invoice" not in earlier:
            return "Say which invoice (for example INV-2084)."
        if a.get("amount") is not None and a["amount"] <= 0:
            return "The refund amount must be above ₹0."
    elif tool == "send_discount_offer":
        if not str(a.get("customer") or "").strip():
            return "Say which account the offer is for."
        if not a.get("discount_pct") or not 0 < a["discount_pct"] <= 100:
            return "The discount must be between 1% and 100%."
    elif tool in ("create_campaign_draft", "create_webinar_draft"):
        if not str(a.get("query") or a.get("message") or "").strip():
            return "Say what the campaign should achieve." if tool == "create_campaign_draft" else "Say what the webinar is about."
        if a.get("stage") and not crm.match_stage(a["stage"]):
            return f"“{a['stage']}” isn't a pipeline stage."
    elif tool == "create_event":
        if not str(a.get("title") or "").strip():
            return "The event needs a title."
    elif tool == "create_team_task":
        if not str(a.get("title") or "").strip():
            return "A team task needs a clear title."
        if str(a.get("priority") or "medium").lower() not in ("low", "medium", "high", "urgent"):
            return "Choose low, medium, high, or urgent priority for the team task."
    elif tool == "send_emails" and "draft_emails" not in earlier:
        return "There are no drafts to send: a step that writes the drafts must come first."
    return None


def _permission(db, plan, i):
    tool, agent = plan["steps"][i]["tool"], plan["agent"]
    if tool not in TOOLS:
        return f"“{tool}” is not an action Nexus knows."
    if agent not in AGENT_TOOLS or tool not in AGENT_TOOLS[agent]:
        return f"The {agent} is not allowed to use “{TITLES.get(tool, tool)}”."
    if tool in settings.get_all(db)["blocked_tools"]:
        return f"“{TITLES.get(tool, tool)}” is switched off for AI agents in Settings."
    return None


def _recent_same(db, tool, args, task_id, minutes=DUPLICATE_WINDOW_MIN):
    since = (datetime.now() - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    return db.execute("SELECT task_id FROM action_executions WHERE tool = ? AND args_json = ? AND status = 'completed' AND finished_at >= ? AND task_id != ? LIMIT 1",
                      (tool, json.dumps(args, sort_keys=True), since, task_id or "")).fetchone()


def _duplicate(db, plan, i, task_id):
    s = plan["steps"][i]
    tool, a = s["tool"], s.get("args", {})
    if tool == "create_contact":
        email, name, company = str(a.get("email") or "").strip(), str(a.get("name") or "").strip(), str(a.get("company") or "Not provided").strip()
        row = (db.execute("SELECT name, company FROM contacts WHERE email = ? COLLATE NOCASE", (email,)).fetchone() if email else None) or \
            db.execute("SELECT name, company FROM contacts WHERE name = ? COLLATE NOCASE AND company = ? COLLATE NOCASE", (name, company)).fetchone()
        if row:
            return f"{row['name']} ({row['company']}) is already in the CRM, so nobody would be added."
    elif tool == "issue_refund":
        inv = _invoice(db, a.get("invoice_id"))
        if inv and inv["stored"] and inv["status"] == "refunded":
            return f"{inv['id']} has already been refunded."
        if a.get("invoice_id") and db.execute("SELECT 1 FROM action_executions WHERE tool = 'issue_refund' AND status = 'completed' AND args_json LIKE ? AND task_id != ?",
                                              (f'%"{str(a["invoice_id"]).upper()}"%', task_id or "")).fetchone():
            return f"A refund for {str(a['invoice_id']).upper()} was already issued."
    elif tool == "create_invoice" and a.get("customer") and a.get("amount"):
        since = (datetime.now() - timedelta(minutes=15)).isoformat(timespec="seconds")
        row = db.execute("SELECT number FROM customer_invoices WHERE customer = ? COLLATE NOCASE AND amount_cents = ? AND created_at >= ?", (str(a["customer"]).strip(), round(a["amount"] * 100), since)).fetchone()
        if row:
            return f"{row['number']} for the same customer and amount was created in the last 15 minutes."
    elif tool == "create_campaign_draft" and a.get("title"):
        if db.execute("SELECT 1 FROM campaigns WHERE name = ? COLLATE NOCASE AND status IN ('draft', 'pending_approval', 'running')", (str(a["title"]).strip()[:80],)).fetchone():
            return f"A campaign called “{a['title']}” already exists."
    elif tool == "create_webinar_draft" and a.get("title"):
        if db.execute("SELECT 1 FROM webinars WHERE title = ? COLLATE NOCASE AND status IN ('draft', 'scheduled')", (str(a["title"]).strip()[:120],)).fetchone():
            return f"A webinar called “{a['title']}” already exists."
    if kind_of(tool) == "write" and tool not in ("create_contact", "create_invoice", "issue_refund") and _recent_same(db, tool, a, task_id):
        return f"The same action, with the same details, already ran in the last {DUPLICATE_WINDOW_MIN} minutes."
    return None


def approval_rule(db, tool, args, ctx):
    """The decision (or None) that says whether this step must be approved by a person: configured sensitive actions first, then the limits."""
    if tool in settings.get_all(db)["sensitive_tools"]:
        title = TITLES.get(tool, tool)
        return Decision("Medium", f"“{title}” is set to always need approval", f"Run <strong>{escape(title)}</strong>.", "Always reviewed", "Configured in Settings under AI action controls.")
    return check(tool, args, ctx, settings.policy(db))


def _stub_ctx(db, plan, i):
    a = plan["steps"][i].get("args", {})
    ctx = {}
    inv = _invoice(db, a.get("invoice_id") or next((x.get("args", {}).get("invoice_id") for x in plan["steps"][:i] if x["tool"] == "get_invoice"), None))
    if inv:
        ctx["invoice"] = inv
    if plan["steps"][i]["tool"] == "send_emails":
        leads = _eligible_leads(db)
        ctx["drafts"] = [{"to": f"{len(leads)} leads", "subject": "(written when the plan runs)", "body": ""}] * len(leads)
    return ctx


def check_step(db, plan, i, task_id=None):
    """Everything the backend verifies about one step. `blocked` steps must not run."""
    s = plan["steps"][i]
    tool, a = s["tool"], s.get("args", {})
    out = describe(db, plan, i)
    out.update(index=i, tool=tool, name=s.get("name") or out["title"], detail=s.get("detail", ""), args=a, checks=[], blocked=False, approval=None)

    def add(name, msg, blocking=True, ok_text=""):
        if msg:
            out["checks"].append({"name": name, "status": "block" if blocking else "warn", "message": msg})
            out["blocked"] = out["blocked"] or blocking
        else:
            out["checks"].append({"name": name, "status": "pass", "message": ok_text})
    add("Permission", _permission(db, plan, i), ok_text="The agent is allowed to do this")
    add("Required data", _required(db, plan, i), ok_text="Everything needed is provided" if kind_of(tool) != "read" or a else "Nothing needed")
    off = connectors.switched_off(db, tool)
    add("Integration", connectors.off_message(off) if off else None, ok_text="Needed connectors are on")
    add("Duplicates", _duplicate(db, plan, i, task_id) if kind_of(tool) == "write" else None, ok_text="Not a duplicate of earlier work" if kind_of(tool) == "write" else "Nothing is written")
    if not out["blocked"]:
        d = approval_rule(db, tool, a, _stub_ctx(db, plan, i))
        if d:
            out["approval"] = {"reason": d.reason, "risk": d.risk, "amount": d.amount}
            out["checks"].append({"name": "Approval", "status": "warn", "message": f"Needs a person's approval: {d.reason}."})
        else:
            out["checks"].append({"name": "Approval", "status": "pass", "message": "No approval needed under the current limits" if kind_of(tool) == "write" else "Not needed"})
    return out


def preflight(db, plan, task_id=None):
    steps = [check_step(db, plan, i, task_id) for i in range(len(plan["steps"]))]
    writes = [s for s in steps if s["kind"] == "write"]
    blocked = [s for s in steps if s["blocked"]]
    return {"steps": steps, "canExecute": not blocked, "blockedCount": len(blocked), "writes": len(writes),
            "approvalsNeeded": [s["index"] for s in steps if s["approval"]], "hash": plan_hash(plan)}


# --- verification ---------------------------------------------------------------------------------------

def verify(db, tool, args, ctx, task_id):
    """Read the saved records back. Returns (status, detail): verified | unverified | failed | not_applicable."""
    key = ctx.get("action_id")
    if tool == "create_contact":
        row = db.execute("SELECT * FROM contacts WHERE action_id = ?", (key,)).fetchone() if key else None
        row = row or db.execute("SELECT * FROM contacts WHERE id = ?", (ctx.get("contact_id"),)).fetchone()
        if row is None:
            return "failed", "The contact is not in the CRM."
        ctx["contact_id"] = row["id"]
        if row["name"].lower() != str(args.get("name") or "").strip().lower() or row["company"].lower() != str(args.get("company") or "Not provided").strip().lower():
            return "failed", "The saved contact name or company differs from the plan."
        if args.get("email") and row["email"].lower() != str(args["email"]).strip().lower():
            return "failed", "The saved email differs from the plan."
        if args.get("phone") and row["phone"] != str(args["phone"]).strip():
            return "failed", "The saved phone number differs from the plan."
        if args.get("stage") and row["stage"] != crm.match_stage(args["stage"]):
            return "failed", "The saved lead stage differs from the plan."
        return "verified", f"{row['name']} is in the CRM (contact #{row['id']})."
    if tool == "create_invoice":
        row = db.execute("SELECT * FROM customer_invoices WHERE action_id = ?", (key,)).fetchone() if key else None
        inv = ctx.get("created_invoice") or {}
        row = row or db.execute("SELECT * FROM customer_invoices WHERE number = ?", (inv.get("id"),)).fetchone()
        if row is None:
            return "failed", "The invoice is not in Billing."
        ctx["created_invoice"] = {"id": row["number"], "customer": row["customer"], "amount": row["amount_cents"] / 100}
        if row["amount_cents"] != round(float(args["amount"]) * 100) or row["customer"].lower() != str(args["customer"]).strip().lower():
            return "failed", f"{row['number']} was saved with different details than planned."
        return "verified", f"{row['number']} is saved in Billing for {_money(row['amount_cents'] / 100)}."
    if tool == "issue_refund":
        number = str(args.get("invoice_id") or ctx.get("invoice", {}).get("id") or "").upper()
        row = db.execute("SELECT * FROM customer_invoices WHERE number = ?", (number,)).fetchone()
        if row is None:
            return "unverified", "This invoice is a demo record with no saved refund state, so the refund can't be checked."
        return ("verified", f"{number} is marked refunded.") if row["status"] == "refunded" else ("failed", f"{number} is not marked refunded.")
    if tool == "send_emails":
        n = len(ctx.get("drafts", []))
        got = db.execute("SELECT COUNT(*) FROM crm_activities WHERE task_id = ? AND kind = 'email'", (task_id,)).fetchone()[0]
        return ("verified", f"{got} email{'s' if got != 1 else ''} are recorded on the leads' timelines.") if got >= n and n else ("failed", f"Only {got} of {n} emails were recorded.")
    if tool == "send_discount_offer":
        c = _contact_for(db, args)
        if c is None:
            return "unverified", "The account isn't in the CRM, so there is no record to check."
        row = db.execute("SELECT 1 FROM crm_activities WHERE contact_id = ? AND task_id = ? AND kind = 'email'", (c["id"], task_id)).fetchone()
        return ("verified", f"The offer is logged on {c['name']}'s timeline.") if row else ("failed", "The offer was not logged on the CRM timeline.")
    if tool == "create_campaign_draft":
        row = db.execute("SELECT * FROM campaigns WHERE action_id = ?", (key,)).fetchone() if key else None
        row = row or db.execute("SELECT * FROM campaigns WHERE id = ?", (ctx.get("campaign_id"),)).fetchone()
        if row:
            ctx["campaign_id"] = row["id"]
            expected_name = str(args.get("title") or args.get("query") or args.get("message") or "").strip()[:80]
            expected_goal = str(args.get("query") or args.get("message") or "").strip()[:300]
            if expected_name and row["name"] != expected_name:
                return "failed", "The saved campaign name differs from the plan."
            if row["goal"] != expected_goal:
                return "failed", "The saved campaign goal differs from the plan."
        return ("verified", f"“{row['name']}” exists as a {row['status']} campaign.") if row else ("failed", "The campaign draft is not saved.")
    if tool == "create_webinar_draft":
        row = db.execute("SELECT * FROM webinars WHERE action_id = ?", (key,)).fetchone() if key else None
        row = row or db.execute("SELECT * FROM webinars WHERE id = ?", (ctx.get("webinar_id"),)).fetchone()
        if row:
            ctx["webinar_id"] = row["id"]
            expected_title = str(args.get("title") or args.get("query") or args.get("message") or "").strip()[:120]
            if expected_title and row["title"] != expected_title:
                return "failed", "The saved webinar title differs from the plan."
        return ("verified", f"“{row['title']}” exists as a {row['status']} webinar.") if row else ("failed", "The webinar draft is not saved.")
    if tool == "create_team_task":
        row = db.execute("SELECT * FROM team_tasks WHERE action_id = ?", (key,)).fetchone() if key else None
        if row is None and ctx.get("team_task_id"):
            row = db.execute("SELECT * FROM team_tasks WHERE id = ?", (ctx["team_task_id"],)).fetchone()
        if row is None:
            return "failed", "The team task is not saved."
        ctx["team_task_id"] = row["id"]
        if row["title"].strip().lower() != str(args.get("title") or "").strip().lower():
            return "failed", "The saved task title differs from the plan."
        if row["description"] != str(args.get("description") or "").strip():
            return "failed", "The saved task description differs from the plan."
        if row["priority"] != str(args.get("priority") or "medium").lower():
            return "failed", "The saved task priority differs from the plan."
        expected_due = datetime.fromisoformat(str(args["due_at"]).strip()).isoformat(timespec="minutes") if args.get("due_at") else None
        if row["due_at"] != expected_due:
            return "failed", "The saved task deadline differs from the plan."
        if args.get("assignee"):
            member = db.execute("SELECT name FROM team_members WHERE id = ?", (row["assignee_id"],)).fetchone() if row["assignee_id"] else None
            if not member or member["name"].lower() != str(args["assignee"]).strip().lower():
                return "failed", "The saved task assignee differs from the plan."
        elif row["assignee_id"] is not None:
            return "failed", "The saved task has an unexpected assignee."
        return "verified", f"Task #{row['id']} is saved for the team."
    if tool == "create_event":
        return "unverified", "The demo calendar keeps no record of events, so this can't be checked."
    return "not_applicable", ""


# --- recording and reporting ------------------------------------------------------------------------------

def record(db, task, plan, version, h, index, status, verification, detail, result, approval_id, user, started, action_key=None):
    cur = db.execute(
        "INSERT INTO action_executions (task_id, action_id, plan_version, plan_hash, step_index, tool, title, args_json, status, verification, verification_detail, result, approval_id, executed_by, started_at, finished_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (task["id"], action_key, version, h, index, plan["steps"][index]["tool"], plan["steps"][index].get("name") or TITLES.get(plan["steps"][index]["tool"], ""),
         json.dumps(plan["steps"][index].get("args", {}), sort_keys=True), status, verification, detail[:600], (result or "")[:600], approval_id, user, started, now_iso()))
    db.commit()
    return cur.lastrowid


def executions(db, task_id, h=None):
    sql, args = "SELECT * FROM action_executions WHERE task_id = ?", [task_id]
    if h:
        sql += " AND plan_hash = ?"
        args.append(h)
    return db.execute(sql + " ORDER BY id", args).fetchall()


def report(rows, actions=()):
    """Completed (and verified), unverified and failed actions, kept apart."""
    def field(r, name, fallback=None):
        return r[name] if name in r.keys() else fallback

    def item(r):
        return {"actionId": field(r, "action_id"), "step": r["step_index"], "title": field(r, "title", TITLES.get(r["tool"], r["tool"])), "tool": r["tool"], "result": r["result"], "status": r["status"], "verification": r["verification"], "detail": field(r, "verification_detail", field(r, "detail", "")),
                "approvalId": field(r, "approval_id")}
    latest = {}
    for r in rows:
        latest[r["action_id"] or r["id"]] = r
    for action in actions:
        latest[action["action_id"]] = action
    acts = list(latest.values())
    return {"completed": [item(r) for r in acts if r["status"] in ("completed", "succeeded") and r["verification"] == "verified"],
            "successful": [item(r) for r in acts if r["status"] in ("completed", "succeeded") and r["verification"] == "not_applicable"],
            "unverified": [item(r) for r in acts if r["status"] == "unverified" or (r["status"] == "completed" and r["verification"] == "unverified")],
            "failed": [item(r) for r in acts if r["status"] in ("failed", "blocked") or (r["status"] == "completed" and r["verification"] == "failed")],
            "incomplete": [item(r) for r in acts if r["status"] in ("running", "pending")]}


def report_text(rows, actions=()):
    rep = report(rows, actions)
    lines = []
    if rep["completed"]:
        lines.append(f"**Completed and verified ({len(rep['completed'])})**")
        lines += [f"✓ {x['title']}: {x['result']} Verified: {x['detail']}" if x["result"] else f"✓ {x['title']}: {x['detail']}" for x in rep["completed"]]
    if rep["successful"]:
        lines.append(f"**Completed ({len(rep['successful'])})**")
        lines += [f"✓ {x['title']}: {x['result']}" if x["result"] else f"✓ {x['title']}" for x in rep["successful"]]
    if rep["unverified"]:
        lines.append(f"**Done, but could not be verified ({len(rep['unverified'])})**")
        lines += [f"? {x['title']}: {x['result']} Not verified: {x['detail']}" for x in rep["unverified"]]
    if rep["failed"]:
        lines.append(f"**Failed ({len(rep['failed'])})**")
        lines += [f"✗ {x['title']}: {x['detail'] or x['result']}" for x in rep["failed"]]
    if rep["incomplete"]:
        lines.append(f"**Incomplete ({len(rep['incomplete'])})**")
        lines += [f"… {x['title']}: {x['detail'] or 'Execution did not reach a verified result.'}" for x in rep["incomplete"]]
    return "\n".join(lines)


# --- editing, authorising and viewing plans ---------------------------------------------------------------

class PlanError(Exception):
    def __init__(self, message, status=400, detail=None):
        super().__init__(message)
        self.status, self.detail = status, detail


EDITABLE_STATES = ("Awaiting review", "Awaiting approval")


def _load(db, task_id):
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        raise PlanError("Task not found", 404)
    if task["workflow_id"] or not task["plan_json"]:
        raise PlanError("Only a task planned by an agent has a plan you can review.", 409)
    return task


def edit_plan(db, task_id, body, user):
    """Change step arguments or remove steps. Always makes a NEW plan version, and anything approved for the old one stops counting."""
    from .ai.planner import _clean_args
    task = _load(db, task_id)
    if task["status"] not in EDITABLE_STATES:
        raise PlanError(f"A task that is {task['status'].lower()} can't be edited. Only a plan that hasn't run yet can.", 409)
    plan = json.loads(task["plan_json"])
    edits, remove = body.get("steps") or [], body.get("remove") or []
    if not isinstance(edits, list) or not isinstance(remove, list) or not (edits or remove):
        raise PlanError("Say what to change: step arguments (steps) or steps to remove (remove).")
    n = len(plan["steps"])
    for e in edits:
        if not isinstance(e, dict) or isinstance(e.get("index"), bool) or not isinstance(e.get("index"), int) or not 0 <= e["index"] < n or not isinstance(e.get("args"), dict):
            raise PlanError("Each change needs a step number and its new arguments.")
    if any(isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < n for i in remove):
        raise PlanError("A step to remove doesn't exist.")
    new = json.loads(json.dumps(plan))
    for e in edits:
        step = new["steps"][e["index"]]
        merged = {**step.get("args", {}), **e["args"]}
        step["args"] = _clean_args({k: v for k, v in merged.items() if v not in (None, "")})
    new["steps"] = [s for i, s in enumerate(new["steps"]) if i not in set(remove)]
    if not new["steps"]:
        raise PlanError("A plan needs at least one step. Reject the plan instead of removing everything.")
    if plan_hash(new) == task["plan_hash"]:
        return task
    version, h = save_version(db, task_id, new, user, "edited")
    db.execute("UPDATE tasks SET plan_json = ?, ctx_json = ?, status = 'Awaiting review', updated_at = ? WHERE id = ?", (json.dumps(new), json.dumps({"approved": []}), now_iso(), task_id))
    db.execute("DELETE FROM task_steps WHERE task_id = ?", (task_id,))
    for i, s in enumerate(new["steps"]):
        key = action_id(task_id, h, i)
        db.execute("INSERT INTO task_steps (task_id, position, plan_index, action_id, state, name, detail) VALUES (?,?,?,?,?,?,?)", (task_id, i, i, key, "pending", s["name"], s.get("detail", "")))
    initialize_actions(db, task_id, new, version, h)
    stale = db.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = 'System', decision_note = ? WHERE task_id = ? AND status = 'pending'",
                       (now_iso(), f"The plan was changed by {user} (now v{version}), so this approval request was withdrawn.", task_id)).rowcount
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
               (task_id, "agent", f"**Plan updated to v{version}** by {user}." + (f" {stale} earlier approval request{'s were' if stale != 1 else ' was'} withdrawn." if stale else "") + " Review it again before it runs.", now_iso()))
    db.commit()
    from . import audit
    audit.log(db, user, "Control plane", "Plan edited", task["name"], "Success", f"v{version - 1} → v{version} (#{h[:8]})" + (f" · {stale} approval request(s) withdrawn" if stale else ""), "file", task_id, "approval")
    return db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()


def authorise(db, task_id, seen_hash, user):
    """A person says "run this exact plan". Refused if the plan is not the one they looked at, or does not pass the checks."""
    task = _load(db, task_id)
    if task["status"] != "Awaiting review":
        raise PlanError(f"This plan can't be started: the task is {task['status'].lower()}.", 409)
    if seen_hash != task["plan_hash"]:
        raise PlanError("The plan changed since you opened it. Review the current version.", 409)
    plan = json.loads(task["plan_json"])
    pre = preflight(db, plan, task_id)
    if not pre["canExecute"]:
        bad = [f"{s['name']}: " + " ".join(c['message'] for c in s['checks'] if c['status'] == 'block') for s in pre["steps"] if s["blocked"]]
        raise PlanError("The plan didn't pass the safety checks: " + " ".join(bad), 409, pre)
    ctx = json.loads(task["ctx_json"] or "{}")
    ctx.update({"approved": [], "authorised_by": user, "authorised_hash": task["plan_hash"]})
    db.execute("UPDATE tasks SET status = 'In Progress', ctx_json = ?, updated_at = ? WHERE id = ? AND status = 'Awaiting review'", (json.dumps(ctx), now_iso(), task_id))
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
               (task_id, "agent", f"**Plan v{task['plan_version']} authorised by {user}.** Running it now" + (", and I'll pause at the steps that need a manager's approval." if pre["approvalsNeeded"] else "."), now_iso()))
    db.commit()
    from . import audit
    audit.log(db, user, "Control plane", "Plan authorised", task["name"], "Success", f"plan v{task['plan_version']} #{task['plan_hash'][:8]} · {pre['writes']} change(s) · {len(pre['approvalsNeeded'])} approval(s) expected", "check", task_id, "approval")
    return task


def reject_plan(db, task_id, user, note=""):
    task = _load(db, task_id)
    if task["status"] not in EDITABLE_STATES:
        raise PlanError(f"A task that is {task['status'].lower()} can't be rejected here.", 409)
    db.execute("UPDATE tasks SET status = 'Rejected', updated_at = ? WHERE id = ?", (now_iso(), task_id))
    db.execute("UPDATE task_steps SET state = 'skipped', detail = 'Skipped · plan rejected' WHERE task_id = ? AND state IN ('pending', 'live')", (task_id,))
    db.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = ?, decision_note = 'The plan was rejected' WHERE task_id = ? AND status = 'pending'", (now_iso(), user, task_id))
    db.execute("INSERT INTO task_messages (task_id, role, content, created_at) VALUES (?,?,?,?)", (task_id, "agent", f"**Plan rejected** by {user}. Nothing was changed.", now_iso()))
    db.commit()
    from . import audit
    audit.log(db, user, "Control plane", "Plan rejected", task["name"], "Rejected", f"plan v{task['plan_version']} #{task['plan_hash'][:8] if task['plan_hash'] else ''}" + (f" · “{note}”" if note else ""), "close", task_id, "approval")


def plan_view(db, task):
    """The plan as a person reviews it: steps, targets, expected outcomes, checks, and (once it ran) what happened."""
    if task["workflow_id"] or not task["plan_json"]:
        return None
    plan = json.loads(task["plan_json"])
    live = task["status"] in EDITABLE_STATES
    pre = preflight(db, plan, task["id"]) if live else None
    rows = executions(db, task["id"], task["plan_hash"])
    actions = db.execute("SELECT a.* FROM agent_actions a WHERE a.task_id = ? AND a.plan_hash = ? "
                         "AND NOT EXISTS (SELECT 1 FROM task_steps s WHERE s.task_id = a.task_id AND s.plan_index = a.step_index AND s.state = 'skipped')",
                         (task["id"], task["plan_hash"])).fetchall()
    by_step = {}
    for r in rows:
        by_step[r["step_index"]] = r
    steps = pre["steps"] if pre else [dict(describe(db, plan, i), index=i, tool=s["tool"], name=s.get("name"), detail=s.get("detail", ""), args=s.get("args", {}), checks=[], blocked=False, approval=None)
                                      for i, s in enumerate(plan["steps"])]
    for s in steps:
        r = by_step.get(s["index"])
        state = next((a for a in actions if a["step_index"] == s["index"]), None)
        s["actionId"] = action_id(task["id"], task["plan_hash"], s["index"])
        s["execution"] = ({"actionId": state["action_id"], "status": state["status"], "verification": state["verification"], "detail": state["detail"], "result": state["result"], "attempts": state["attempts"]} if state else
                          {"actionId": r["action_id"], "status": r["status"], "verification": r["verification"], "detail": r["verification_detail"], "result": r["result"], "approvalId": r["approval_id"], "at": r["finished_at"]} if r else None)
    versions = [{"version": v["version"], "hash": v["hash"], "reason": v["reason"], "by": v["created_by"], "at": v["created_at"]}
                for v in db.execute("SELECT * FROM action_plans WHERE task_id = ? ORDER BY version", (task["id"],))]
    return {"version": task["plan_version"], "hash": task["plan_hash"], "agent": plan["agent"], "title": plan["title"], "summary": plan.get("summary", ""), "editable": live,
            "awaitingReview": task["status"] == "Awaiting review", "canExecute": pre["canExecute"] if pre else None, "blockedCount": pre["blockedCount"] if pre else 0,
            "approvalsNeeded": pre["approvalsNeeded"] if pre else [], "steps": steps, "versions": versions, "report": report(rows, actions), "reviewMode": settings.get_all(db)["plan_review"]}


def trace(db, task_id):
    """Everything that can be said about how this task's actions came to happen."""
    task = db.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task is None:
        raise PlanError("Task not found", 404)
    plans = [{"version": p["version"], "hash": p["hash"], "reason": p["reason"], "by": p["created_by"], "at": p["created_at"], "current": p["hash"] == task["plan_hash"],
              "steps": [{"tool": s["tool"], "name": s.get("name"), "args": s.get("args", {})} for s in json.loads(p["plan_json"])["steps"]]}
             for p in db.execute("SELECT * FROM action_plans WHERE task_id = ? ORDER BY version", (task_id,))]
    approvals = [{"id": a["id"], "step": a["step_index"], "planVersion": a["plan_version"], "planHash": a["plan_hash"], "status": a["status"], "requestedAt": a["requested_at"],
                  "decidedAt": a["decided_at"], "decidedBy": a["decided_by"], "note": a["decision_note"], "risk": a["risk"], "amount": a["amount"]}
                 for a in db.execute("SELECT * FROM approvals WHERE task_id = ? ORDER BY requested_at, id", (task_id,))]
    execs = [{"id": r["id"], "actionId": r["action_id"], "step": r["step_index"], "tool": r["tool"], "title": r["title"], "planVersion": r["plan_version"], "planHash": r["plan_hash"], "status": r["status"],
              "verification": r["verification"], "verificationDetail": r["verification_detail"], "result": r["result"], "approvalId": r["approval_id"], "executedBy": r["executed_by"],
              "startedAt": r["started_at"], "finishedAt": r["finished_at"], "args": json.loads(r["args_json"])} for r in executions(db, task_id)]
    actions = [{"actionId": r["action_id"], "step": r["step_index"], "tool": r["tool"], "status": r["status"], "attempts": r["attempts"], "verification": r["verification"], "detail": r["detail"], "result": r["result"], "updatedAt": r["updated_at"]}
               for r in db.execute("SELECT * FROM agent_actions WHERE task_id = ? ORDER BY plan_version, step_index", (task_id,))]
    return {"taskId": task_id, "request": task["request"], "currentVersion": task["plan_version"], "currentHash": task["plan_hash"], "plans": plans, "approvals": approvals, "executions": execs, "actions": actions}
