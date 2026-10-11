import json

from flask import Blueprint, abort, current_app, request
from ..auth import user_name

from .. import billing, crm, marketing
from ..db import get_db
from ..timefmt import ago, day_label
from ..ai.evidence import decode as decode_evidence

marketing_bp = Blueprint("marketing", __name__, url_prefix="/api/marketing")


def _user():
    return user_name()


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except marketing.MarketingError as e:
        billing.fail(e.status, str(e))


def _body():
    return request.get_json(silent=True) or {}


def _campaign(campaign_id):
    db = get_db()
    marketing.process_due(db)
    return _run(marketing.get, db, campaign_id)


def _serialize(row, db, detail=False):
    steps, aud = json.loads(row["steps_json"]), json.loads(row["audience_json"])
    snapshot = json.loads(row["snapshot_json"]) if row["snapshot_json"] else None
    out = {
        "id": row["id"], "name": row["name"], "goal": row["goal"], "status": row["status"], "audience": aud, "steps": steps,
        "reviewNote": row["review_note"], "approvalId": row["approval_id"], "createdBy": row["created_by"],
        "created": day_label(row["created_at"]), "launched": day_label(row["launched_at"]) if row["launched_at"] else None,
        "recipients": len(snapshot) if snapshot is not None else None, "stats": marketing.stats(db, row["id"]),
        "evidence": decode_evidence(row["evidence_json"]),
    }
    if detail:
        eligible, left_out = marketing.audience(db, aud)
        out["audiencePreview"] = _preview(eligible, left_out)
        out["stepStats"] = marketing.step_stats(db, row["id"], len(steps))
        out["messages"] = [
            {"id": m["id"], "contact": m["name"], "company": m["company"], "step": m["step"] + 1, "subject": m["subject"], "ago": ago(m["sent_at"]),
             "opened": bool(m["opened_at"]), "clicked": bool(m["clicked_at"]), "unsubscribed": bool(m["unsubscribed_at"])}
            for m in db.execute("SELECT m.*, c.name, c.company FROM marketing_messages m JOIN contacts c ON c.id = m.contact_id "
                                "WHERE m.campaign_id = ? ORDER BY m.id DESC LIMIT 25", (row["id"],))]
        out["enrollmentStops"] = [{"reason": r["stop_reason"], "count": r["n"]} for r in db.execute(
            "SELECT stop_reason, COUNT(*) AS n FROM enrollments WHERE campaign_id = ? AND status = 'stopped' GROUP BY stop_reason", (row["id"],))]
    return out


def _preview(eligible, left_out):
    return {"count": len(eligible), "leftOut": left_out,
            "sample": [{"name": r["name"], "company": r["company"], "email": r["email"], "stage": r["stage"]} for r in eligible[:5]]}


@marketing_bp.get("/meta")
def meta():
    """The lists the editor offers, so the frontend doesn't keep its own copy."""
    return {"mergeTags": ["{" + t + "}" for t in marketing.ALLOWED_TAGS], "maxEmails": marketing.MAX_STEPS, "maxDelayDays": marketing.MAX_DELAY_DAYS,
            "stages": list(crm.STAGES)}


@marketing_bp.get("/summary")
def summary():
    db = get_db()
    marketing.process_due(db)
    one = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    sent, opened = one("SELECT COUNT(*) FROM marketing_messages"), one("SELECT COUNT(opened_at) FROM marketing_messages")
    clicked = one("SELECT COUNT(clicked_at) FROM marketing_messages")
    emails = billing.usage(db)["emails"]
    return {
        "campaigns": one("SELECT COUNT(*) FROM campaigns"), "running": one("SELECT COUNT(*) FROM campaigns WHERE status = 'running'"),
        "pendingApproval": one("SELECT COUNT(*) FROM campaigns WHERE status = 'pending_approval'"),
        "emailsSentPeriod": emails["used"], "emailLimit": emails["limit"], "emailsSentTotal": sent,
        "openRate": round(100 * opened / sent, 1) if sent else None, "clickRate": round(100 * clicked / sent, 1) if sent else None,
        "optedOut": one("SELECT COUNT(*) FROM contacts WHERE marketing_opt_out = 1"),
        "simulated": current_app.config.get("MARKETING_SIMULATE_ENGAGEMENT", True),
    }


@marketing_bp.get("/campaigns")
def list_campaigns():
    db = get_db()
    marketing.process_due(db)
    rows = db.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall()
    return {"campaigns": [_serialize(r, db) for r in rows]}


@marketing_bp.post("/campaigns")
def create_campaign():
    b, db = _body(), get_db()
    name = str(b.get("name") or "").strip()
    goal = str(b.get("goal") or "").strip()
    if not name or len(name) > 80:
        abort(400, "Give the campaign a name (80 characters or fewer).")
    if len(goal) > 300:
        abort(400, "Keep the goal under 300 characters.")
    aud = _run(marketing.validate_audience, b.get("audience", marketing.default_audience()))
    drafted_by = None
    if b.get("steps") is not None:
        steps = _run(marketing.validate_steps, b["steps"])
    else:
        if not goal:
            abort(400, "Describe the goal so the emails can be written.")
        n = b.get("emails", 3)
        if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= marketing.MAX_STEPS:
            abort(400, f"Choose 1 to {marketing.MAX_STEPS} emails.")
        steps, drafted_by = marketing.draft_steps(db, goal, n)
    cid = marketing.create(db, name, goal, steps, aud, _user())
    return {**_serialize(marketing.get(db, cid), db, detail=True), "draftedBy": drafted_by}, 201


@marketing_bp.get("/campaigns/<int:campaign_id>")
def get_campaign(campaign_id):
    return _serialize(_campaign(campaign_id), get_db(), detail=True)


@marketing_bp.put("/campaigns/<int:campaign_id>")
def update_campaign(campaign_id):
    b, db = _body(), get_db()
    row = _campaign(campaign_id)
    fields = {}
    if "name" in b:
        name = str(b["name"]).strip()
        if not name or len(name) > 80:
            abort(400, "Give the campaign a name (80 characters or fewer).")
        fields["name"] = name
    if "goal" in b:
        if len(str(b["goal"])) > 300:
            abort(400, "Keep the goal under 300 characters.")
        fields["goal"] = str(b["goal"]).strip()
    if "audience" in b:
        fields["audience_json"] = json.dumps(_run(marketing.validate_audience, b["audience"]))
    if "steps" in b:
        fields["steps_json"] = json.dumps(_run(marketing.validate_steps, b["steps"]))
    if not fields:
        abort(400, "Nothing to update.")
    _run(marketing.update, db, row, fields, _user())
    return _serialize(marketing.get(db, campaign_id), db, detail=True)


@marketing_bp.delete("/campaigns/<int:campaign_id>")
def delete_campaign(campaign_id):
    _run(marketing.delete, get_db(), _campaign(campaign_id), _user())
    return {"deleted": campaign_id}


@marketing_bp.post("/campaigns/<int:campaign_id>/launch")
def launch(campaign_id):
    db = get_db()
    approval_id = _run(marketing.launch, db, _campaign(campaign_id), _user())
    return {"approvalId": approval_id, "campaign": _serialize(marketing.get(db, campaign_id), db, detail=True)}


def _transition(campaign_id, action):
    db = get_db()
    _run(marketing.set_status, db, _campaign(campaign_id), action, _user())
    return _serialize(marketing.get(db, campaign_id), db, detail=True)


@marketing_bp.post("/campaigns/<int:campaign_id>/pause")
def pause(campaign_id):
    return _transition(campaign_id, "pause")


@marketing_bp.post("/campaigns/<int:campaign_id>/resume")
def resume(campaign_id):
    return _transition(campaign_id, "resume")


@marketing_bp.post("/campaigns/<int:campaign_id>/cancel")
def cancel(campaign_id):
    return _transition(campaign_id, "cancel")


@marketing_bp.post("/audience/preview")
def audience_preview():
    aud = _run(marketing.validate_audience, _body().get("audience", {}))
    eligible, left_out = marketing.audience(get_db(), aud)
    return _preview(eligible, left_out)


@marketing_bp.post("/ai/draft")
def ai_draft():
    b = _body()
    goal = str(b.get("goal") or "").strip()
    n = b.get("emails", 1)
    if not goal or len(goal) > 300:
        abort(400, "Describe the goal in 1 to 300 characters.")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= marketing.MAX_STEPS:
        abort(400, f"Choose 1 to {marketing.MAX_STEPS} emails.")
    steps, by = marketing.draft_steps(get_db(), goal, n)
    from ..ai.evidence import display_fields
    return {"steps": steps, "draftedBy": by, "evidence": [display_fields("campaign_brief", "draft-request", "Campaign brief", {"goal": goal})]}


@marketing_bp.post("/preview")
def preview_email():
    b, db = _body(), get_db()
    steps = _run(marketing.validate_steps, [{"subject": b.get("subject"), "body": b.get("body"), "delayDays": 0}])
    contact = db.execute("SELECT * FROM contacts ORDER BY id LIMIT 1").fetchone()
    sample = contact if contact is not None else {"name": "Alex Sample", "company": "Sample Co", "owner": "Sarah Chen"}
    return {"subject": marketing.render(steps[0]["subject"], sample), "body": marketing.render(steps[0]["body"], sample) + marketing.UNSUBSCRIBE_FOOTER,
            "contact": sample["name"]}


@marketing_bp.post("/simulate/advance")
def advance():
    if not current_app.config.get("MARKETING_SIMULATE", True):
        abort(404, "Not found")
    days = _body().get("days", 1)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 60:
        abort(400, "Days must be a whole number from 1 to 60.")
    db = get_db()
    sent = marketing.advance_days(db, days)
    return {"message": f"Moved {days} day{'s' if days != 1 else ''} ahead: {sent} email{'s' if sent != 1 else ''} sent."}


@marketing_bp.post("/unsubscribe")
def unsubscribe():
    """What an unsubscribe link ends up calling. Always answers the same way, so it can't be used to probe who is in the CRM."""
    email = str(_body().get("email") or "").strip()
    db = get_db()
    ids = [r["id"] for r in db.execute("SELECT id FROM contacts WHERE email = ? COLLATE NOCASE AND marketing_opt_out = 0", (email,))] if email else []
    for cid in ids:
        marketing.opt_out(db, cid, "unsubscribe link")
    return {"message": "You have been unsubscribed from marketing emails."}
