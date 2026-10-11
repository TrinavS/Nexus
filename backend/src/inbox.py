"""The omnichannel inbox: one place for customer conversations from email, WhatsApp, website chat and social messaging.

How it fits together
- Messages arrive through a webhook (`/api/public/inbox/<token>/messages`), which is what a channel provider would call.
  The "simulate an incoming message" control on the Inbox page calls the same code. Replies are SIMULATED: they are recorded,
  shown in the thread and on the CRM timeline, and email replies count toward the plan's email allowance, but nothing leaves
  this workspace.
- A person gets one thread per channel (email address, phone number or social handle). A new message in a resolved thread
  reopens it, so the history stays in one place.
- Each message is matched to a CRM contact (email, phone, or an earlier thread from the same handle). A contact in a
  conversation is flagged `active_conversation`, so follow-up campaigns leave them alone until the conversation is resolved.
- Triage (intent, sentiment, tags, priority) runs on every inbound message by rules straight away, then the model refines it
  in the background. Things a person set by hand are never overwritten.
"""
import json
import re
import threading

from flask import current_app

from . import audit, billing, connectors, crm, email_transport, events, inbox_ai
from .db import connect
from .timefmt import ago, day_label, now_iso

CHANNELS = {"email": "Email", "whatsapp": "WhatsApp", "webchat": "Website chat", "instagram": "Instagram", "messenger": "Messenger"}
STATUSES = ("open", "pending", "resolved")
LIMITS = {"name": 80, "subject": 150, "handle": 120, "body": 4000, "company": 80, "assignee": 60, "tag": 24}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
EDITABLE_BY_HAND = ("priority", "intent", "tags")


class InboxError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# --- helpers ----------------------------------------------------------------------------------

def _digits(s):
    return re.sub(r"\D", "", s or "")


def normalize_handle(channel, handle):
    handle = (handle or "").strip()
    if channel == "email":
        if not _EMAIL.match(handle):
            raise InboxError("That email address doesn't look right.")
        return handle.lower()
    if channel == "whatsapp":
        d = _digits(handle)
        if not 7 <= len(d) <= 15:
            raise InboxError("A WhatsApp number needs 7 to 15 digits.")
        return "+" + d
    if not handle:
        raise InboxError("Say who the message is from (a handle or visitor id).")
    return handle.lower() if channel in ("instagram", "messenger") else handle


def get(db, conv_id):
    row = db.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone()
    if row is None:
        raise InboxError("Conversation not found", 404)
    return row


def messages_of(db, conv_id):
    return db.execute("SELECT * FROM conversation_messages WHERE conversation_id = ? ORDER BY id", (conv_id,)).fetchall()


def contact_of(db, conv):
    return db.execute("SELECT * FROM contacts WHERE id = ?", (conv["contact_id"],)).fetchone() if conv["contact_id"] else None


def locked(conv):
    return set(json.loads(conv["locked_json"] or "[]"))


def _add_message(db, conv_id, direction, author, body, ai_drafted=0, evidence=None):
    from .ai.evidence import encode
    cur = db.execute("INSERT INTO conversation_messages (conversation_id, direction, author, body, ai_drafted, created_at, evidence_json) VALUES (?,?,?,?,?,?,?)",
                     (conv_id, direction, author, body, ai_drafted, now_iso(), encode(evidence or [])))
    return cur.lastrowid


def _channel_check(db, channel):
    paused = current_app.config.get("INBOX_PAUSED_CHANNELS", {"whatsapp", "messenger"})
    if channel in paused:
        label = {"whatsapp": "WhatsApp", "messenger": "Facebook Messenger"}.get(channel, CHANNELS[channel])
        raise InboxError(f"{label} integration is paused.", 409)
    need = connectors.CHANNEL_REQUIRES[channel]
    if connectors.is_off(db, need):
        raise InboxError(connectors.off_message(need), 409)


def channel_paused(db, channel):
    """Whether the channel is paused by policy or switched off in Integrations."""
    paused = current_app.config.get("INBOX_PAUSED_CHANNELS", {"whatsapp", "messenger"})
    return channel in paused or connectors.is_off(db, connectors.CHANNEL_REQUIRES[channel])


def team(db, user):
    """People who can be assigned a conversation: whoever is signed in, CRM owners, and anyone already assigned."""
    names = {user}
    names.update(r[0] for r in db.execute("SELECT DISTINCT owner FROM contacts WHERE owner != ''"))
    names.update(r[0] for r in db.execute("SELECT DISTINCT assignee FROM conversations WHERE assignee != ''"))
    return sorted(n for n in names if n)


# --- matching a conversation to the CRM -------------------------------------------------------

def match_contact(db, channel, handle, email="", phone=""):
    """Returns (contact row or None, how it matched). Never guesses by name."""
    email = (email or (handle if channel == "email" else "")).strip().lower()
    if email and "@" in email:
        row = db.execute("SELECT * FROM contacts WHERE email = ? COLLATE NOCASE ORDER BY updated_at DESC LIMIT 1", (email,)).fetchone()
        if row:
            return row, "email"
    wanted = _digits(phone or (handle if channel == "whatsapp" else ""))[-10:]
    if len(wanted) >= 7:
        for row in db.execute("SELECT * FROM contacts WHERE phone != '' ORDER BY updated_at DESC"):
            if _digits(row["phone"])[-10:] == wanted:
                return row, "phone"
    return None, ""


def _room_for_contact(db):
    """An inbound message must never be refused, so a lead is only created while the plan has room."""
    if not current_app.config.get("BILLING_ENFORCE", True):
        return True
    u = billing.usage(db)["contacts"]
    return u["limit"] is None or u["used"] < u["limit"]


def create_lead(db, conv, user, company=""):
    """Add the person in this conversation to the CRM as a new lead and link the thread to them."""
    if conv["contact_id"]:
        raise InboxError("This conversation is already linked to a CRM contact.", 409)
    billing.enforce(db, "contacts")
    email = conv["handle"] if conv["channel"] == "email" else ""
    cid = crm.add_lead(db, company or "Not provided", conv["customer_name"], email, CHANNELS[conv["channel"]], user)
    if conv["channel"] == "whatsapp":
        db.execute("UPDATE contacts SET phone = ? WHERE id = ?", (conv["handle"], cid))
    _link(db, conv, cid, user, f"Added to the CRM as a new lead from {CHANNELS[conv['channel']]}")
    audit.log(db, user, "Inbox", "Lead created from conversation", f"{conv['customer_name']}", "Success", f"{CHANNELS[conv['channel']]} · {conv['handle']}", "users", None, "data")
    return cid


def _link(db, conv, contact_id, user, note):
    contact = db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    db.execute("UPDATE conversations SET contact_id = ?, updated_at = ? WHERE id = ?", (contact_id, now_iso(), conv["id"]))
    # Earlier threads from the same person on other channels are not merged, but they all point to one contact.
    if conv["status"] != "resolved":
        db.execute("UPDATE contacts SET active_conversation = 1, updated_at = ? WHERE id = ?", (now_iso(), contact_id))
    if not conv["assignee"] and contact["owner"]:
        db.execute("UPDATE conversations SET assignee = ? WHERE id = ?", (contact["owner"], conv["id"]))
    crm.log_activity(db, contact_id, "inquiry", f"{CHANNELS[conv['channel']]} conversation: {note}", author=user)
    db.commit()


def link_contact(db, conv, contact_id, user):
    contact = db.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
    if contact is None:
        raise InboxError("Contact not found", 404)
    if conv["contact_id"] == contact_id:
        return
    _link(db, conv, contact_id, user, "linked to this contact")
    _add_message(db, conv["id"], "note", "Nexus", f"Linked to {contact['name']} ({contact['company']}) in the CRM by {user}.")
    db.commit()
    audit.log(db, user, "Inbox", "Conversation linked to contact", f"{contact['name']} · {contact['company']}", "Success", f"{CHANNELS[conv['channel']]} · {conv['handle']}", "users", None, "data")


def unlink_contact(db, conv, user):
    if not conv["contact_id"]:
        return
    old = contact_of(db, conv)
    db.execute("UPDATE conversations SET contact_id = NULL, updated_at = ? WHERE id = ?", (now_iso(), conv["id"]))
    _add_message(db, conv["id"], "note", "Nexus", f"Unlinked from {old['name']} by {user}.")
    db.commit()
    _release_contact(db, old["id"])
    audit.log(db, user, "Inbox", "Conversation unlinked from contact", f"{old['name']} · {old['company']}", "Success", "", "users", None, "data")


def _release_contact(db, contact_id):
    """Clear the contact's 'active conversation' flag when none of their threads are still open."""
    if not db.execute("SELECT 1 FROM conversations WHERE contact_id = ? AND status != 'resolved'", (contact_id,)).fetchone():
        db.execute("UPDATE contacts SET active_conversation = 0 WHERE id = ?", (contact_id,))
        db.commit()


# --- receiving --------------------------------------------------------------------------------

def _clean_text(value, key, required=False, label=None):
    value = str(value or "").strip()
    if required and not value:
        raise InboxError(f"{label or key.capitalize()} is required.")
    if len(value) > LIMITS[key]:
        raise InboxError(f"{label or key.capitalize()} must be {LIMITS[key]:,} characters or fewer.")
    return value


def receive(db, channel, handle, name, body, subject="", email="", phone="", company="", user="Nexus", app=None):
    """Store an inbound message. Returns (conversation id, created, matched-by)."""
    if channel not in CHANNELS:
        raise InboxError(f"Channel must be one of: {', '.join(CHANNELS)}.")
    body = _clean_text(body, "body", True, "The message")
    name = _clean_text(name, "name")
    subject = _clean_text(subject, "subject")
    company = _clean_text(company, "company")
    email, phone = _clean_text(email, "handle"), _clean_text(phone, "handle")
    handle = normalize_handle(channel, _clean_text(handle, "handle", True, "The sender"))
    _channel_check(db, channel)

    conv = db.execute("SELECT * FROM conversations WHERE channel = ? AND handle = ? ORDER BY id DESC LIMIT 1", (channel, handle)).fetchone()
    created = conv is None
    now = now_iso()
    if created:
        cur = db.execute(
            "INSERT INTO conversations (channel, handle, subject, customer_name, created_at, updated_at, last_message_at) VALUES (?,?,?,?,?,?,?)",
            (channel, handle, subject, name or handle, now, now, now))
        conv = get(db, cur.lastrowid)
    reopened = not created and conv["status"] == "resolved"
    _add_message(db, conv["id"], "inbound", conv["customer_name"], body)
    db.execute("UPDATE conversations SET unread = unread + 1, status = 'open', resolved_at = NULL, last_message_at = ?, updated_at = ?, "
               "subject = CASE WHEN subject = '' THEN ? ELSE subject END WHERE id = ?", (now, now, subject, conv["id"]))
    db.commit()
    conv = get(db, conv["id"])

    how = ""
    if not conv["contact_id"]:
        contact, how = match_contact(db, channel, handle, email, phone)
        if contact:
            _link(db, conv, contact["id"], "Nexus", "matched automatically by " + how)
            conv = get(db, conv["id"])
    elif created or reopened:
        how = "earlier thread"
        db.execute("UPDATE contacts SET active_conversation = 1, updated_at = ? WHERE id = ?", (now, conv["contact_id"]))
        crm.log_activity(db, conv["contact_id"], "inquiry", f"New {CHANNELS[channel]} message: “{inbox_ai._snippet(body, 100)}”", author="Nexus")

    triage_now(db, conv["id"], use_llm=False)
    conv = get(db, conv["id"])
    if not conv["contact_id"] and conv["intent"] == "sales_inquiry" and _room_for_contact(db):
        cid = crm.add_lead(db, company or "Not provided", conv["customer_name"], email or (handle if channel == "email" else ""), CHANNELS[channel], "")
        if channel == "whatsapp" or phone:
            db.execute("UPDATE contacts SET phone = ? WHERE id = ?", (phone or handle, cid))
        _link(db, conv, cid, "Nexus", "new lead created from a sales inquiry")
        _add_message(db, conv["id"], "note", "Nexus", "Looks like a sales inquiry from someone not in the CRM, so a new lead was created.")
        db.commit()
        audit.log(db, "Nexus", "Inbox", "Lead created from conversation", conv["customer_name"], "Success", f"{CHANNELS[channel]} · sales inquiry", "users", None, "data")
        how = "new lead"

    conv = get(db, conv["id"])
    contact = contact_of(db, conv)
    events.emit(db, "conversation.received", {
        "conversation_id": conv["id"], "channel": conv["channel"], "customer_name": conv["customer_name"], "handle": conv["handle"], "subject": conv["subject"],
        "message": body, "intent": conv["intent"], "priority": conv["priority"], "sentiment": conv["sentiment"], "contact_id": conv["contact_id"] or "",
        "company": contact["company"] if contact else "", "new_conversation": "yes" if created else "no", "assignee": conv["assignee"]})
    return conv["id"], created, how


# --- triage -----------------------------------------------------------------------------------

def triage_now(db, conv_id, use_llm=True, force=False):
    """Run triage and save it. People's own edits are kept unless `force` (an explicit re-run)."""
    conv = get(db, conv_id)
    result = inbox_ai.triage(conv, messages_of(db, conv_id), contact_of(db, conv), use_llm=use_llm)
    fixed = set() if force else locked(conv)
    sets = {"sentiment": result["sentiment"], "summary": result["summary"], "analysed_by": result["by"], "updated_at": now_iso()}
    for key, col, value in (("intent", "intent", result["intent"]), ("priority", "priority", result["priority"]), ("tags", "tags_json", json.dumps(result["tags"]))):
        if key not in fixed:
            sets[col] = value
    if force:
        sets["locked_json"] = "[]"
    from .ai.evidence import display_fields, encode
    evidence = [display_fields("inbox_conversation", conv["id"], f"{conv['customer_name']} · {CHANNELS[conv['channel']]}",
                               {"subject": conv["subject"], "intent": result["intent"], "priority": result["priority"]})]
    last = db.execute("SELECT id, body FROM conversation_messages WHERE conversation_id = ? AND direction = 'inbound' ORDER BY id DESC LIMIT 1", (conv_id,)).fetchone()
    if last:
        evidence.append({"sourceType": "inbox_message", "sourceId": str(last["id"]), "sourceName": f"Latest message from {conv['customer_name']}", "excerpt": last["body"][:1200]})
    contact = contact_of(db, conv)
    if contact:
        evidence.append(display_fields("crm_contact", contact["id"], f"{contact['name']} · {contact['company']}", {"stage": contact["stage"], "company": contact["company"]}))
    sets["evidence_json"] = encode(evidence)
    db.execute(f"UPDATE conversations SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", [*sets.values(), conv_id])
    db.commit()


def refine_async(app, conv_id):
    """Compatibility hook; triage now uses deterministic workspace rules only."""
    def run():
        db = connect(app.config["DATABASE_PATH"])
        try:
            with app.app_context():
                triage_now(db, conv_id, use_llm=False)
        except Exception:   # a failed refinement leaves the rule-based triage in place
            pass
        finally:
            db.close()
    threading.Thread(target=run, daemon=True, name=f"inbox-triage-{conv_id}").start()


# --- acting on a conversation -----------------------------------------------------------------

def reply(db, conv, body, user, ai_drafted=False, evidence=None):
    body = _clean_text(body, "body", True, "The reply")
    if conv["status"] == "resolved":
        raise InboxError("This conversation is resolved. Reopen it to reply.", 409)
    _channel_check(db, conv["channel"])
    delivery = "simulated send"
    if conv["channel"] == "email":
        billing.enforce(db, "emails")
        try:
            email_transport.send(current_app.config, conv["handle"], "Re: " + (conv["subject"] or "Your message"), body)
        except (email_transport.SMTPConfigurationError, email_transport.SMTPDeliveryError) as exc:
            audit.log(db, user, "Inbox", "Email reply failed", f"{conv['customer_name']} · Email", "Failed", str(exc), "mail", None, "action")
            raise InboxError(str(exc), 503) from None
        delivery = "accepted by SMTP"
    now = now_iso()
    _add_message(db, conv["id"], "outbound", user, body, 1 if ai_drafted else 0, evidence if ai_drafted else None)
    db.execute("UPDATE conversations SET status = 'pending', unread = 0, last_message_at = ?, updated_at = ?, "
               "first_response_at = COALESCE(first_response_at, ?), assignee = CASE WHEN assignee = '' THEN ? ELSE assignee END WHERE id = ?",
               (now, now, now, user, conv["id"]))
    db.commit()
    if conv["contact_id"]:
        crm.touch_contacted(db, conv["contact_id"])
        crm.log_activity(db, conv["contact_id"], "email", f"Replied on {CHANNELS[conv['channel']]}: “{inbox_ai._snippet(body, 100)}”", author=user)
    audit.log(db, user, "Inbox", "Reply sent", f"{conv['customer_name']} · {CHANNELS[conv['channel']]}", "Success",
              ("AI-assisted draft reviewed and sent by a person" if ai_drafted else "Written by a person") + f" · {delivery}", "mail", None, "action")


def add_note(db, conv, body, user):
    body = _clean_text(body, "body", True, "The note")
    _add_message(db, conv["id"], "note", user, body)
    db.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now_iso(), conv["id"]))
    db.commit()


def assign(db, conv, assignee, user):
    assignee = _clean_text(assignee, "assignee")
    if assignee == conv["assignee"]:
        return
    db.execute("UPDATE conversations SET assignee = ?, updated_at = ? WHERE id = ?", (assignee, now_iso(), conv["id"]))
    _add_message(db, conv["id"], "note", "Nexus", f"Assigned to {assignee} by {user}." if assignee else f"Unassigned by {user}.")
    db.commit()
    audit.log(db, user, "Inbox", "Conversation assigned" if assignee else "Conversation unassigned", f"{conv['customer_name']} · {CHANNELS[conv['channel']]}",
              "Success", f"{conv['assignee'] or 'Nobody'} → {assignee or 'Nobody'}", "users", None, "action")


def set_status(db, conv, status, user):
    if status not in STATUSES:
        raise InboxError(f"Status must be one of: {', '.join(STATUSES)}.")
    if status == conv["status"]:
        return
    now = now_iso()
    db.execute("UPDATE conversations SET status = ?, updated_at = ?, resolved_at = ? WHERE id = ?", (status, now, now if status == "resolved" else None, conv["id"]))
    db.commit()
    if conv["contact_id"]:
        if status == "resolved":
            _release_contact(db, conv["contact_id"])
            crm.log_activity(db, conv["contact_id"], "inquiry", f"{CHANNELS[conv['channel']]} conversation resolved", author=user)
        elif conv["status"] == "resolved":
            db.execute("UPDATE contacts SET active_conversation = 1 WHERE id = ?", (conv["contact_id"],))
            db.commit()
    audit.log(db, user, "Inbox", f"Conversation {status}", f"{conv['customer_name']} · {CHANNELS[conv['channel']]}", "Success", f"{conv['status']} → {status}", "check", None, "action")


def edit_triage(db, conv, fields, user):
    """A person overrides the AI's priority, intent or tags. Automatic triage leaves those fields alone from then on."""
    sets, pinned = {}, locked(conv)
    if "priority" in fields:
        if fields["priority"] not in inbox_ai.PRIORITIES:
            raise InboxError(f"Priority must be one of: {', '.join(inbox_ai.PRIORITIES)}.")
        sets["priority"] = fields["priority"]
        pinned.add("priority")
    if "intent" in fields:
        if fields["intent"] not in inbox_ai.INTENTS:
            raise InboxError(f"Intent must be one of: {', '.join(inbox_ai.INTENTS)}.")
        sets["intent"] = fields["intent"]
        pinned.add("intent")
    if "tags" in fields:
        if not isinstance(fields["tags"], list):
            raise InboxError("Tags must be a list.")
        sets["tags_json"] = json.dumps(inbox_ai.clean_tags(fields["tags"]))
        pinned.add("tags")
    if not sets:
        return
    sets.update(locked_json=json.dumps(sorted(pinned)), updated_at=now_iso())
    db.execute(f"UPDATE conversations SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", [*sets.values(), conv["id"]])
    db.commit()
    audit.log(db, user, "Inbox", "Triage edited", f"{conv['customer_name']} · {CHANNELS[conv['channel']]}", "Success",
              ", ".join(f"{k.replace('_json', '')} set by hand" for k in sets if k not in ("locked_json", "updated_at")), "check", None, "action")


def mark_read(db, conv_id):
    db.execute("UPDATE conversations SET unread = 0 WHERE id = ?", (conv_id,))
    db.commit()


# --- reading ----------------------------------------------------------------------------------

def _preview(db, conv_id):
    m = db.execute("SELECT direction, body FROM conversation_messages WHERE conversation_id = ? AND direction != 'note' ORDER BY id DESC LIMIT 1", (conv_id,)).fetchone()
    return {"text": inbox_ai._snippet(m["body"], 90), "direction": m["direction"]} if m else {"text": "", "direction": "inbound"}


def _contact_brief(c):
    return {"id": c["id"], "name": c["name"], "company": c["company"], "stage": c["stage"]}


def serialize(db, c):
    from .ai.evidence import decode
    contact = contact_of(db, c)
    return {
        "id": c["id"], "channel": c["channel"], "channelLabel": CHANNELS[c["channel"]], "handle": c["handle"], "subject": c["subject"],
        "customerName": c["customer_name"], "status": c["status"], "priority": c["priority"], "intent": c["intent"], "intentLabel": inbox_ai.INTENTS[c["intent"]],
        "sentiment": c["sentiment"], "tags": json.loads(c["tags_json"]), "assignee": c["assignee"], "summary": c["summary"], "analysedBy": c["analysed_by"],
        "unread": c["unread"], "preview": _preview(db, c["id"]), "lastActivity": ago(c["last_message_at"]), "lastMessageAt": c["last_message_at"],
        "contact": _contact_brief(contact) if contact else None,
        "lockedFields": sorted(locked(c)),
        "evidence": decode(c["evidence_json"]) if "evidence_json" in c.keys() else [],
    }


def detail(db, conv):
    contact = contact_of(db, conv)
    out = serialize(db, conv)
    out["created"] = day_label(conv["created_at"])
    from .ai.evidence import decode
    out["messages"] = [{"id": m["id"], "direction": m["direction"], "author": m["author"], "body": m["body"], "aiDrafted": bool(m["ai_drafted"]),
                        "evidence": decode(m["evidence_json"]), "when": day_label(m["created_at"]), "ago": ago(m["created_at"])} for m in messages_of(db, conv["id"])]
    out["firstResponseMinutes"] = _minutes(conv["created_at"], conv["first_response_at"])
    history, timeline = [], []
    if contact:
        out["contact"] = {**_contact_brief(contact), "email": contact["email"], "phone": contact["phone"], "owner": contact["owner"], "plan": contact["plan"],
                          "annualPrice": contact["annual_price"], "marketingOptOut": bool(contact["marketing_opt_out"])}
        for h in db.execute("SELECT * FROM conversations WHERE contact_id = ? AND id != ? ORDER BY last_message_at DESC LIMIT 10", (contact["id"], conv["id"])):
            history.append({"id": h["id"], "channel": h["channel"], "channelLabel": CHANNELS[h["channel"]], "status": h["status"], "intentLabel": inbox_ai.INTENTS[h["intent"]],
                            "preview": _preview(db, h["id"])["text"], "lastActivity": ago(h["last_message_at"])})
        timeline = [{"kind": a["kind"], "summary": a["summary"], "author": a["author"], "ago": ago(a["created_at"])}
                    for a in db.execute("SELECT * FROM crm_activities WHERE contact_id = ? ORDER BY created_at DESC, id DESC LIMIT 6", (contact["id"],))]
    out["history"], out["crmTimeline"] = history, timeline
    return out


def _minutes(start, end):
    if not end:
        return None
    from datetime import datetime
    return max(0, round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds() / 60))


def conversations_for_contact(db, contact_id, limit=10):
    return [{"id": c["id"], "channelLabel": CHANNELS[c["channel"]], "status": c["status"], "intentLabel": inbox_ai.INTENTS[c["intent"]],
             "preview": _preview(db, c["id"])["text"], "lastActivity": ago(c["last_message_at"])}
            for c in db.execute("SELECT * FROM conversations WHERE contact_id = ? ORDER BY last_message_at DESC LIMIT ?", (contact_id, limit))]
