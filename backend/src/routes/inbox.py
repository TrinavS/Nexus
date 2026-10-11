import hmac
import json
import secrets

from flask import Blueprint, abort, current_app, request
from ..auth import user_name

from .. import billing, email_transport, inbox, inbox_ai
from ..db import get_db
from ..ai.evidence import display_fields
from .webinars import _rate_limit

inbox_bp = Blueprint("inbox", __name__, url_prefix="/api/inbox")
inbox_public_bp = Blueprint("public_inbox", __name__, url_prefix="/api/public/inbox")


def _user():
    return user_name()


def _body():
    return request.get_json(silent=True) or {}


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except inbox.InboxError as e:
        billing.fail(e.status, str(e))


def _conv(conv_id):
    return _run(inbox.get, get_db(), conv_id)


def _detail(conv_id):
    db = get_db()
    return inbox.detail(db, inbox.get(db, conv_id))


def _conversation_evidence(db, conv):
    last = db.execute("SELECT id, body FROM conversation_messages WHERE conversation_id = ? AND direction = 'inbound' ORDER BY id DESC LIMIT 1", (conv["id"],)).fetchone()
    items = [display_fields("inbox_conversation", conv["id"], f"{conv['customer_name']} · {inbox.CHANNELS[conv['channel']]}",
                            {"subject": conv["subject"], "intent": conv["intent"], "priority": conv["priority"]})]
    if last:
        items.append({"sourceType": "inbox_message", "sourceId": str(last["id"]), "sourceName": f"Latest message from {conv['customer_name']}", "excerpt": last["body"][:1200]})
    contact = inbox.contact_of(db, conv)
    if contact:
        items.append(display_fields("crm_contact", contact["id"], f"{contact['name']} · {contact['company']}", {"stage": contact["stage"], "company": contact["company"]}))
    return items


def _token(db):
    return db.execute("SELECT value FROM meta WHERE key = 'inbox_webhook_token'").fetchone()[0]


def _email_status(db):
    state = email_transport.status(current_app.config)
    state["smtpConfigured"] = state["configured"]
    state["channelEnabled"] = not inbox.channel_paused(db, "email")
    if not state["channelEnabled"]:
        state["configured"] = False
        state["message"] += " The Email connector is switched off; turn it on in Integrations before sending."
    return state


def _incoming(b, user, db):
    conv_id, created, how = _run(inbox.receive, db, str(b.get("channel") or ""), str(b.get("from") or ""), str(b.get("name") or ""), str(b.get("message") or ""),
                                 str(b.get("subject") or ""), str(b.get("email") or ""), str(b.get("phone") or ""), str(b.get("company") or ""), user, current_app._get_current_object())
    return {"conversationId": conv_id, "newConversation": created, "matchedBy": how}


# --- the inbox --------------------------------------------------------------------------------

@inbox_bp.get("/summary")
def summary():
    db = get_db()
    user = _user()
    one = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    live = "status != 'resolved'"
    times = [inbox._minutes(r["created_at"], r["first_response_at"]) for r in db.execute(
        "SELECT created_at, first_response_at FROM conversations WHERE first_response_at IS NOT NULL ORDER BY id DESC LIMIT 50")]
    return {
        "open": one(f"SELECT COUNT(*) FROM conversations WHERE {live}"),
        "unassigned": one(f"SELECT COUNT(*) FROM conversations WHERE {live} AND assignee = ''"),
        "mine": one(f"SELECT COUNT(*) FROM conversations WHERE {live} AND assignee = ?", user),
        "urgent": one(f"SELECT COUNT(*) FROM conversations WHERE {live} AND priority IN ('urgent', 'high')"),
        "unread": one("SELECT COUNT(*) FROM conversations WHERE unread > 0"),
        "resolved": one("SELECT COUNT(*) FROM conversations WHERE status = 'resolved'"),
        "byChannel": {c: one(f"SELECT COUNT(*) FROM conversations WHERE {live} AND channel = ?", c) for c in inbox.CHANNELS},
        "avgFirstResponseMin": round(sum(times) / len(times)) if times else None,
        "channels": [{"id": k, "label": v, "paused": inbox.channel_paused(db, k)} for k, v in inbox.CHANNELS.items()],
        "intents": [{"id": k, "label": v} for k, v in inbox_ai.INTENTS.items()],
        "team": inbox.team(db, user),
        "me": user,
        "simulated": current_app.config.get("INBOX_SIMULATE", True),
        "emailTransport": _email_status(db),
    }


@inbox_bp.get("/conversations")
def list_conversations():
    db, user = get_db(), _user()
    where, args = [], []
    status = request.args.get("status", "active")
    if status == "active":
        where.append("c.status != 'resolved'")
    elif status in inbox.STATUSES:
        where.append("c.status = ?")
        args.append(status)
    for key, col in (("channel", "c.channel"), ("priority", "c.priority"), ("intent", "c.intent")):
        if v := request.args.get(key):
            where.append(f"{col} = ?")
            args.append(v)
    if a := request.args.get("assignee"):
        if a == "unassigned":
            where.append("c.assignee = ''")
        else:
            where.append("c.assignee = ?")
            args.append(user if a == "me" else a)
    if q := request.args.get("q", "").strip():
        where.append("(c.customer_name LIKE ? OR c.handle LIKE ? OR c.subject LIKE ? OR EXISTS "
                     "(SELECT 1 FROM conversation_messages m WHERE m.conversation_id = c.id AND m.direction != 'note' AND m.body LIKE ?))")
        args += [f"%{q}%"] * 4
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    limit = min(request.args.get("limit", 100, type=int), 300)
    rows = db.execute(f"SELECT c.* FROM conversations c{clause} ORDER BY c.last_message_at DESC, c.id DESC LIMIT ?", [*args, limit]).fetchall()
    return {"conversations": [inbox.serialize(db, r) for r in rows]}


@inbox_bp.get("/conversations/<int:conv_id>")
def get_conversation(conv_id):
    _conv(conv_id)
    return _detail(conv_id)


@inbox_bp.post("/conversations/<int:conv_id>/read")
def read(conv_id):
    _conv(conv_id)
    inbox.mark_read(get_db(), conv_id)
    return {"ok": True}


@inbox_bp.patch("/conversations/<int:conv_id>")
def update(conv_id):
    db, user, b = get_db(), _user(), _body()
    conv = _conv(conv_id)
    if not any(k in b for k in ("assignee", "status", "priority", "intent", "tags")):
        abort(400, "Nothing to update.")
    if "assignee" in b:
        _run(inbox.assign, db, conv, str(b["assignee"] or ""), user)
    if "status" in b:
        _run(inbox.set_status, db, _conv(conv_id), str(b["status"]), user)
    triage = {k: b[k] for k in inbox.EDITABLE_BY_HAND if k in b}
    if triage:
        _run(inbox.edit_triage, db, _conv(conv_id), triage, user)
    return _detail(conv_id)


@inbox_bp.post("/conversations/<int:conv_id>/reply")
def reply(conv_id):
    b = _body()
    db, conv = get_db(), _conv(conv_id)
    ai_drafted = bool(b.get("aiDrafted"))
    if ai_drafted and b.get("humanReviewed") is not True:
        abort(400, "Confirm that a person reviewed the AI-assisted reply before sending it.")
    _run(inbox.reply, db, conv, str(b.get("body") or ""), _user(), ai_drafted, _conversation_evidence(db, conv) if ai_drafted else None)
    return _detail(conv_id), 201


@inbox_bp.post("/conversations/<int:conv_id>/notes")
def note(conv_id):
    _run(inbox.add_note, get_db(), _conv(conv_id), str(_body().get("body") or ""), _user())
    return _detail(conv_id), 201


@inbox_bp.post("/conversations/<int:conv_id>/draft")
def draft(conv_id):
    """A safe, deterministic reply template for a person to review. Nothing is sent."""
    db = get_db()
    conv = _conv(conv_id)
    text, by = inbox_ai.draft_reply(db, conv, inbox.messages_of(db, conv_id), inbox.contact_of(db, conv))
    evidence = _conversation_evidence(db, conv)
    db.execute("UPDATE conversations SET evidence_json = ? WHERE id = ?", (json.dumps(evidence, ensure_ascii=False), conv_id))
    db.commit()
    return {"draft": text, "by": by, "evidence": evidence, "requiresReview": True}


@inbox_bp.post("/conversations/<int:conv_id>/analyze")
def analyze(conv_id):
    """Re-run deterministic triage now. This explicit request replaces prior hand-set triage fields."""
    db = get_db()
    _conv(conv_id)
    inbox.triage_now(db, conv_id, use_llm=True, force=True)
    return _detail(conv_id)


@inbox_bp.put("/conversations/<int:conv_id>/contact")
def link_contact(conv_id):
    cid = _body().get("contactId")
    if isinstance(cid, bool) or not isinstance(cid, int):
        abort(400, "Pick a contact to link.")
    _run(inbox.link_contact, get_db(), _conv(conv_id), cid, _user())
    return _detail(conv_id)


@inbox_bp.delete("/conversations/<int:conv_id>/contact")
def unlink_contact(conv_id):
    _run(inbox.unlink_contact, get_db(), _conv(conv_id), _user())
    return _detail(conv_id)


@inbox_bp.post("/conversations/<int:conv_id>/lead")
def lead(conv_id):
    _run(inbox.create_lead, get_db(), _conv(conv_id), _user(), str(_body().get("company") or "").strip()[:80])
    return _detail(conv_id), 201


@inbox_bp.post("/simulate")
def simulate():
    """The 'try an incoming message' control: runs exactly what the webhook runs."""
    if not current_app.config.get("INBOX_SIMULATE", True):
        abort(404, "Not found")
    return _incoming(_body(), _user(), get_db()), 201


# --- connecting a channel ---------------------------------------------------------------------

@inbox_bp.get("/setup")
def setup():
    db = get_db()
    base = current_app.config["PUBLIC_URL"].rstrip("/")
    available = [key for key in inbox.CHANNELS if not inbox.channel_paused(db, key)]
    return {
        "webhookUrl": f"{base}/api/public/inbox/{_token(db)}/messages",
        "emailTransport": _email_status(db),
        "pausedChannels": [key for key in inbox.CHANNELS if inbox.channel_paused(db, key)],
        "fields": [{"name": "channel", "note": ", ".join(available) + " (paused channels are rejected)", "required": True},
                   {"name": "from", "note": "the sender's email address, phone number, handle or visitor id", "required": True},
                   {"name": "message", "note": "the text, up to 4,000 characters", "required": True},
                   {"name": "name", "note": "the sender's name", "required": False}, {"name": "subject", "note": "email subject", "required": False},
                   {"name": "email", "note": "helps match a CRM contact when the channel has no email", "required": False},
                   {"name": "phone", "note": "helps match a CRM contact", "required": False}, {"name": "company", "note": "used if a new lead is created", "required": False}],
    }


@inbox_bp.post("/setup/rotate")
def rotate():
    db = get_db()
    db.execute("UPDATE meta SET value = ? WHERE key = 'inbox_webhook_token'", (secrets.token_urlsafe(24),))
    db.commit()
    return setup()


@inbox_public_bp.post("/<token>/messages")
def webhook(token):
    """What a channel provider calls when a customer writes in. The secret in the URL is the only credential."""
    _rate_limit()
    db = get_db()
    if not hmac.compare_digest(token, _token(db)):
        abort(404, "Not found")
    return _incoming(_body(), "Nexus", db), 201
