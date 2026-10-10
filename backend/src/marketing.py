"""Marketing automation: email campaigns (one-off or drip sequences) sent to audiences drawn from the CRM.

How it fits together
- Audience: a filter over CRM contacts. Contacts with no email, who unsubscribed, or who are already in a sales
  conversation are left out.
- Launching a campaign needs a manager's approval (it appears on the Approvals page like any sensitive action).
- Sending is simulated: each email is recorded, shown on the contact's CRM timeline, and counts toward the plan's
  email allowance. Opens, clicks and unsubscribes are SIMULATED from a deterministic hash and are labelled as such
  in the UI. There is no scheduler: due emails are sent whenever the marketing API is used, and the "advance time"
  test control moves the clock forward.
"""
import hashlib
import json
import re
from datetime import datetime, timedelta
from html import escape

from . import audit, billing, connectors, crm
from .ai import llm
from .ai.ollama import OllamaError
from .timefmt import now_iso

ALLOWED_TAGS = ("first_name", "name", "company", "owner")
MAX_STEPS = 5
MAX_DELAY_DAYS = 60
UNSUBSCRIBE_FOOTER = "\n\n—\nYou're getting this because you're in our CRM. To stop these emails, unsubscribe: https://nexus.example/unsubscribe"
EDITABLE = ("draft",)


class MarketingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# --- merge tags & validation ------------------------------------------------------------------

def render(text, contact):
    """Fill merge tags. Only the allowed tags are replaced, so a template can't reach anything else."""
    values = {
        "first_name": (contact["name"].split() or [""])[0],
        "name": contact["name"],
        "company": contact["company"],
        "owner": contact["owner"] or "The Nexus team",
    }
    for tag, value in values.items():
        text = text.replace("{" + tag + "}", value)
    return text


def _check_tags(text, where):
    unknown = sorted(set(re.findall(r"\{(\w+)\}", text)) - set(ALLOWED_TAGS))
    if unknown:
        raise MarketingError(f"{where} uses unknown merge tag{'s' if len(unknown) > 1 else ''} {', '.join('{' + u + '}' for u in unknown)}. "
                             f"Use: {', '.join('{' + t + '}' for t in ALLOWED_TAGS)}.")


def validate_steps(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise MarketingError(f"A campaign needs between 1 and {MAX_STEPS} emails.")
    out = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            raise MarketingError(f"Email {i + 1} is not valid.")
        subject, body = str(s.get("subject") or "").strip(), str(s.get("body") or "").strip()
        delay = s.get("delayDays", 0 if i == 0 else 3)
        if not subject or len(subject) > 120:
            raise MarketingError(f"Email {i + 1} needs a subject of 1 to 120 characters.")
        if not body or len(body) > 2000:
            raise MarketingError(f"Email {i + 1} needs a body of 1 to 2,000 characters.")
        if isinstance(delay, bool) or not isinstance(delay, int) or not 0 <= delay <= MAX_DELAY_DAYS:
            raise MarketingError(f"Email {i + 1}: wait between 0 and {MAX_DELAY_DAYS} days.")
        _check_tags(subject, f"Email {i + 1}'s subject")
        _check_tags(body, f"Email {i + 1}")
        out.append({"subject": subject, "body": body, "delayDays": 0 if i == 0 else delay})
    return out


def validate_audience(a):
    a = a if isinstance(a, dict) else {}
    stages = a.get("stages", [])
    if not isinstance(stages, list) or any(s not in crm.STAGES for s in stages):
        raise MarketingError(f"Stages must be from: {', '.join(crm.STAGES)}.")
    owner = str(a.get("owner") or "").strip()
    if len(owner) > 60:
        raise MarketingError("Owner must be 60 characters or fewer.")
    return {"stages": stages, "owner": owner, "excludeActive": bool(a.get("excludeActive", True))}


# --- audiences --------------------------------------------------------------------------------

def audience(db, a):
    """Returns (eligible contact rows, counts of who was left out and why)."""
    stages = a["stages"] or [s for s in crm.STAGES if s != "Lost"]
    sql, args = f"SELECT * FROM contacts WHERE stage IN ({','.join('?' * len(stages))})", list(stages)
    if a["owner"]:
        sql += " AND owner = ? COLLATE NOCASE"
        args.append(a["owner"])
    rows = db.execute(sql + " ORDER BY id", args).fetchall()
    left_out = {"noEmail": 0, "optedOut": 0, "inConversation": 0}
    eligible = []
    for r in rows:
        if "@" not in (r["email"] or ""):
            left_out["noEmail"] += 1
        elif r["marketing_opt_out"]:
            left_out["optedOut"] += 1
        elif a["excludeActive"] and r["active_conversation"]:
            left_out["inConversation"] += 1
        else:
            eligible.append(r)
    return eligible, left_out


# --- drafting ---------------------------------------------------------------------------------

_DELAYS = [0, 3, 4, 7, 7]
_FALLBACK = [
    ("A quick idea for {company}", "Hi {first_name},\n\nI wanted to share something that could help {company}: {goal}.\n\nWould you be open to a short chat this week?\n\nThe Nexus team"),
    ("Following up: {goal}", "Hi {first_name},\n\nJust following up on my note about {goal}. Happy to answer any questions.\n\nThe Nexus team"),
    ("Last note from me, {first_name}", "Hi {first_name},\n\nThis is my last note on {goal}. If it isn't a priority for {company} right now, no problem. Just let me know.\n\nThe Nexus team"),
]


def _fallback_steps(goal, n):
    steps = []
    for i in range(n):
        subject, body = _FALLBACK[min(i, len(_FALLBACK) - 1)]
        steps.append({"subject": subject.replace("{goal}", goal), "body": body.replace("{goal}", goal), "delayDays": _DELAYS[i]})
    return steps


def draft_steps(db, goal, n):
    """Ask the model for the whole sequence in one call; fall back to plain templates if it is unavailable or sloppy."""
    guide = "\n\n".join(f"{r['name']}:\n{r['content']}" for r in db.execute(
        "SELECT name, content FROM knowledge_sources WHERE name IN ('Brand voice guide', 'Sales playbook')") if r["content"])
    schema = {"type": "object", "properties": {"emails": {"type": "array", "items": {"type": "object", "properties": {
        "subject": {"type": "string"}, "body": {"type": "string"}}, "required": ["subject", "body"]}}}, "required": ["emails"]}
    try:
        out = llm.chat_json(
            [
                {"role": "system", "content": "You write short marketing emails. Follow this guidance exactly:\n\n" + guide},
                {"role": "user", "content": f"Write a sequence of {n} email(s) for this goal: {goal}\n"
                                            "Use these merge tags where natural: {first_name}, {company}. Use no other curly-brace tags. "
                                            "Each body under 90 words, one clear call to action, sign off as in the brand guide. "
                                            "Later emails should be gentler follow-ups, not repeats."},
            ],
            schema,
        )
        emails = out.get("emails", [])[:n]
        if len(emails) != n:
            raise OllamaError("wrong number of emails")
        return validate_steps([{"subject": e.get("subject"), "body": e.get("body"), "delayDays": _DELAYS[i]} for i, e in enumerate(emails)]), llm.model_name()
    except (OllamaError, MarketingError, AttributeError):
        return validate_steps(_fallback_steps(goal, n)), "built-in template"


def default_audience():
    return {"stages": ["New lead", "Qualified"], "owner": "", "excludeActive": True}


# --- campaigns --------------------------------------------------------------------------------

def get(db, campaign_id):
    row = db.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
    if row is None:
        raise MarketingError("Campaign not found", 404)
    return row


def create(db, name, goal, steps, aud, user, origin_task_id=None, action_id=None):
    now = now_iso()
    if action_id:
        existing = db.execute("SELECT id FROM campaigns WHERE action_id = ?", (action_id,)).fetchone()
        if existing:
            return existing["id"]
    cur = db.execute(
        "INSERT INTO campaigns (name, goal, audience_json, steps_json, created_by, created_at, updated_at, origin_task_id, action_id) VALUES (?,?,?,?,?,?,?,?,?)",
        (name, goal, json.dumps(aud), json.dumps(steps), user, now, now, origin_task_id, action_id))
    db.commit()
    audit.log(db, user, "Marketing", "Campaign created", name, "Success", f"{len(steps)} email(s) · goal: {goal[:120]}", "mail", None, "action")
    return cur.lastrowid


def update(db, campaign, fields, user):
    if campaign["status"] not in EDITABLE:
        raise MarketingError("Only a draft can be edited. Pause or cancel a running campaign instead.", 409)
    sets = {**fields, "updated_at": now_iso(), "review_note": ""}
    db.execute(f"UPDATE campaigns SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", [*sets.values(), campaign["id"]])
    db.commit()


def launch(db, campaign, user):
    """Submit for approval. Nothing is sent until a manager approves."""
    if campaign["status"] != "draft":
        raise MarketingError(f"A {campaign['status'].replace('_', ' ')} campaign can't be launched.", 409)
    aud = json.loads(campaign["audience_json"])
    steps = json.loads(campaign["steps_json"])
    if connectors.is_off(db, "Email"):
        raise MarketingError(connectors.off_message("Email"), 409)
    recipients, _ = audience(db, aud)
    if not recipients:
        raise MarketingError("No contacts match this audience, so there is nobody to email. Widen the audience or add contacts in the CRM.")
    billing.check_amount(db, "emails", len(recipients) * len(steps))

    number = (db.execute("SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) FROM approvals").fetchone()[0] or 1047) + 1
    approval_id = f"APR-{number}"
    preview = render(steps[0]["body"], recipients[0])
    context = (f"{len(recipients)} contacts · {len(steps)} email{'s' if len(steps) != 1 else ''} over "
               f"{sum(s['delayDays'] for s in steps)} days. Audience: {', '.join(aud['stages']) or 'all open stages'}.\n\n"
               f"Email 1 to {recipients[0]['name']}: “{render(steps[0]['subject'], recipients[0])}”\n{preview}")
    initials = "".join(w[0] for w in user.split()[:2]).upper()
    db.execute(
        "INSERT INTO approvals (id, task_id, person, initials, agent, description, amount, risk, context, requested_at, campaign_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (approval_id, None, user, initials, "Marketing",
         f"Launch the campaign <strong>{escape(campaign['name'])}</strong> to {len(recipients)} contacts.",
         f"{len(recipients)} contacts", "High" if len(recipients) >= 50 else "Medium", context, now_iso(), campaign["id"]))
    db.execute("UPDATE campaigns SET status = 'pending_approval', approval_id = ?, snapshot_json = ?, updated_at = ?, review_note = '' WHERE id = ?",
               (approval_id, json.dumps([r["id"] for r in recipients]), now_iso(), campaign["id"]))
    db.commit()
    audit.log(db, user, "Marketing", "Campaign submitted for approval", campaign["name"], "Pending",
              f"{len(recipients)} contacts, {len(steps)} email(s)", "shield", None, "approval")
    return approval_id


def on_decision(db, campaign_id, approved, decided_by, note=""):
    """Called by the Approvals flow once a manager decides."""
    c = get(db, campaign_id)
    if c["status"] != "pending_approval":
        return
    if not approved:
        db.execute("UPDATE campaigns SET status = 'draft', review_note = ?, updated_at = ? WHERE id = ?",
                   (note or "A manager sent this back without a note.", now_iso(), campaign_id))
        db.commit()
        return
    now = now_iso()
    for cid in json.loads(c["snapshot_json"] or "[]"):
        db.execute("INSERT OR IGNORE INTO enrollments (campaign_id, contact_id, next_step, next_send_at) VALUES (?,?,0,?)", (campaign_id, cid, now))
    db.execute("UPDATE campaigns SET status = 'running', launched_at = ?, updated_at = ? WHERE id = ?", (now, now, campaign_id))
    db.commit()
    audit.log(db, decided_by, "Marketing", "Campaign launched", c["name"], "Success", f"Approved by {decided_by}", "mail", None, "action")
    process_due(db)


def set_status(db, campaign, action, user):
    s = campaign["status"]
    rules = {"pause": ("running", "paused"), "resume": ("paused", "running"), "cancel": (("running", "paused", "pending_approval"), "cancelled")}
    allowed, new = rules[action]
    if s not in (allowed if isinstance(allowed, tuple) else (allowed,)):
        raise MarketingError(f"You can't {action} a {s.replace('_', ' ')} campaign.", 409)
    now = now_iso()
    fields = ["status = ?", "updated_at = ?"]
    args = [new, now]
    if action == "cancel":
        fields.append("completed_at = ?")
        args.append(now)
        db.execute("UPDATE enrollments SET status = 'stopped', stop_reason = 'Campaign cancelled' WHERE campaign_id = ? AND status = 'active'", (campaign["id"],))
        if s == "pending_approval" and campaign["approval_id"]:   # withdraw the request so it doesn't linger on the Approvals page
            db.execute("UPDATE approvals SET status = 'rejected', decided_at = ?, decided_by = ?, decision_note = 'Campaign cancelled' WHERE id = ? AND status = 'pending'",
                       (now, user, campaign["approval_id"]))
    db.execute(f"UPDATE campaigns SET {', '.join(fields)} WHERE id = ?", [*args, campaign["id"]])
    db.commit()
    audit.log(db, user, "Marketing", f"Campaign {new}", campaign["name"], "Success", f"{action.capitalize()}d by {user}" if action != "cancel" else "Cancelled", "mail", None, "action")
    if action == "resume":
        process_due(db)


def delete(db, campaign, user):
    if campaign["status"] in ("running", "pending_approval"):
        raise MarketingError("Pause or cancel the campaign before deleting it.", 409)
    db.execute("DELETE FROM campaigns WHERE id = ?", (campaign["id"],))
    db.commit()
    audit.log(db, user, "Marketing", "Campaign deleted", campaign["name"], "Success", "", "mail", None, "action")


# --- sending (simulated) ----------------------------------------------------------------------

def _roll(campaign_id, contact_id, step, salt):
    digest = hashlib.sha256(f"{campaign_id}:{contact_id}:{step}:{salt}".encode()).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF


def opt_out(db, contact_id, source):
    db.execute("UPDATE contacts SET marketing_opt_out = 1, updated_at = ? WHERE id = ?", (now_iso(), contact_id))
    db.execute("UPDATE enrollments SET status = 'stopped', stop_reason = 'Unsubscribed' WHERE contact_id = ? AND status = 'active'", (contact_id,))
    db.commit()
    crm.log_activity(db, contact_id, "stage", f"Unsubscribed from marketing email ({source})", author="Nexus")


def process_due(db, simulate_engagement=None):
    """Send every email that is due. Safe to call often; it only acts on running campaigns."""
    from flask import current_app
    if simulate_engagement is None:
        simulate_engagement = current_app.config.get("MARKETING_SIMULATE_ENGAGEMENT", True)
    if connectors.is_off(db, "Email"):
        return 0   # emails wait until the connector is switched back on
    sent_by_campaign = {}
    now = now_iso()
    due = db.execute(
        "SELECT e.*, c.name AS cname, c.steps_json FROM enrollments e JOIN campaigns c ON c.id = e.campaign_id "
        "WHERE e.status = 'active' AND c.status = 'running' AND e.next_send_at <= ? ORDER BY e.next_send_at, e.id", (now,)).fetchall()
    for e in due:
        steps = json.loads(e["steps_json"])
        contact = db.execute("SELECT * FROM contacts WHERE id = ?", (e["contact_id"],)).fetchone()
        reason = None
        if contact is None:
            reason = "Contact deleted"
        elif contact["marketing_opt_out"]:
            reason = "Unsubscribed"
        elif "@" not in (contact["email"] or ""):
            reason = "No email address"
        if reason:
            db.execute("UPDATE enrollments SET status = 'stopped', stop_reason = ? WHERE id = ?", (reason, e["id"]))
            continue

        step = steps[e["next_step"]]
        subject, body = render(step["subject"], contact), render(step["body"], contact) + UNSUBSCRIBE_FOOTER
        sent_at = datetime.now()
        opened = clicked = unsub = None
        if simulate_engagement:
            if _roll(e["campaign_id"], contact["id"], e["next_step"], "open") < 0.46:
                opened = _iso(sent_at + timedelta(hours=2))
                if _roll(e["campaign_id"], contact["id"], e["next_step"], "click") < 0.28:
                    clicked = _iso(sent_at + timedelta(hours=2, minutes=5))
            if _roll(e["campaign_id"], contact["id"], e["next_step"], "unsub") < 0.012:
                unsub = _iso(sent_at + timedelta(hours=3))
        db.execute(
            "INSERT INTO marketing_messages (campaign_id, contact_id, step, subject, body, sent_at, opened_at, clicked_at, unsubscribed_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (e["campaign_id"], contact["id"], e["next_step"], subject, body, _iso(sent_at), opened, clicked, unsub))
        db.commit()
        crm.log_activity(db, contact["id"], "email", f"Campaign “{e['cname']}”, email {e['next_step'] + 1}: “{subject}” (demo mode)", author="Marketing")
        crm.touch_contacted(db, contact["id"])
        sent_by_campaign.setdefault((e["campaign_id"], e["cname"], e["next_step"]), 0)
        sent_by_campaign[(e["campaign_id"], e["cname"], e["next_step"])] += 1

        nxt = e["next_step"] + 1
        if nxt >= len(steps):
            db.execute("UPDATE enrollments SET status = 'completed', next_step = ?, next_send_at = NULL WHERE id = ?", (nxt, e["id"]))
        else:
            db.execute("UPDATE enrollments SET next_step = ?, next_send_at = ? WHERE id = ?",
                       (nxt, _iso(sent_at + timedelta(days=steps[nxt]["delayDays"])), e["id"]))
        if unsub:
            opt_out(db, contact["id"], "link in a campaign email")
        db.commit()

    for (cid, cname, step), n in sent_by_campaign.items():
        audit.log(db, "Marketing", "Marketing", "Campaign emails sent", cname, "Success", f"Email {step + 1}: sent to {n} contact{'s' if n != 1 else ''} (demo mode)", "mail", None, "action")
    _finish_completed(db)
    return sum(sent_by_campaign.values())


def _finish_completed(db):
    for c in db.execute("SELECT id, name FROM campaigns WHERE status = 'running'").fetchall():
        if db.execute("SELECT COUNT(*) FROM enrollments WHERE campaign_id = ? AND status = 'active'", (c["id"],)).fetchone()[0] == 0:
            db.execute("UPDATE campaigns SET status = 'completed', completed_at = ?, updated_at = ? WHERE id = ?", (now_iso(), now_iso(), c["id"]))
            db.commit()
            audit.log(db, "Marketing", "Marketing", "Campaign completed", c["name"], "Success", "Every contact has received the full sequence or was stopped.", "check", None, "action")


def advance_days(db, days):
    """Test clock: make everything scheduled `days` earlier, then send what is now due."""
    for e in db.execute("SELECT id, next_send_at FROM enrollments WHERE status = 'active' AND next_send_at IS NOT NULL").fetchall():
        db.execute("UPDATE enrollments SET next_send_at = ? WHERE id = ?", (_iso(datetime.fromisoformat(e["next_send_at"]) - timedelta(days=int(days))), e["id"]))
    db.commit()
    return process_due(db)


def _iso(dt):
    return dt.isoformat(timespec="seconds")


# --- reporting --------------------------------------------------------------------------------

def stats(db, campaign_id):
    row = db.execute(
        "SELECT COUNT(*) AS sent, COUNT(opened_at) AS opened, COUNT(clicked_at) AS clicked, COUNT(unsubscribed_at) AS unsub "
        "FROM marketing_messages WHERE campaign_id = ?", (campaign_id,)).fetchone()
    enroll = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM enrollments WHERE campaign_id = ? GROUP BY status", (campaign_id,))}
    pct = lambda n, d: round(100 * n / d, 1) if d else None  # noqa: E731
    return {
        "sent": row["sent"], "opened": row["opened"], "clicked": row["clicked"], "unsubscribed": row["unsub"],
        "openRate": pct(row["opened"], row["sent"]), "clickRate": pct(row["clicked"], row["sent"]),
        "enrolled": sum(enroll.values()), "active": enroll.get("active", 0), "completed": enroll.get("completed", 0), "stopped": enroll.get("stopped", 0),
    }


def step_stats(db, campaign_id, n_steps):
    out = []
    for i in range(n_steps):
        r = db.execute("SELECT COUNT(*) AS sent, COUNT(opened_at) AS opened, COUNT(clicked_at) AS clicked FROM marketing_messages WHERE campaign_id = ? AND step = ?",
                       (campaign_id, i)).fetchone()
        out.append({"step": i + 1, "sent": r["sent"], "opened": r["opened"], "clicked": r["clicked"]})
    return out
