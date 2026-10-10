"""Webinar management: scheduling, public registration, reminders, attendance and follow-up.

Everything an attendee receives (confirmations, reminders, follow-ups) is a SIMULATED email: it is recorded, shown on the
contact's CRM timeline and counted toward the plan's email allowance, but nothing leaves this workspace. Reminders are due
by the clock, and there is no scheduler, so they are sent whenever the webinar API is used (see `process_due`).
"""
import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta

from . import audit, billing, crm, events, marketing
from .ai import llm
from .ai.ollama import OllamaError
from .timefmt import day_label, now_iso  # noqa: F401

STATUSES = ("draft", "scheduled", "live", "completed", "cancelled")
SEAT_STATUSES = ("registered", "attended", "no_show")     # statuses that occupy a seat
REGISTRANT_STATUSES = ("registered", "waitlisted", "attended", "no_show", "cancelled")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
JOIN_BASE = "https://meet.nexus.example"                  # simulated meeting service


class WebinarError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _dt(iso):
    return datetime.fromisoformat(iso)


# --- basics -------------------------------------------------------------------------------------

def get(db, webinar_id):
    row = db.execute("SELECT * FROM webinars WHERE id = ?", (webinar_id,)).fetchone()
    if row is None:
        raise WebinarError("Webinar not found", 404)
    return row


def by_slug(db, slug):
    row = db.execute("SELECT * FROM webinars WHERE slug = ?", (slug,)).fetchone()
    if row is None:
        raise WebinarError("Webinar not found", 404)
    return row


def join_link(w):
    return f"{JOIN_BASE}/{w['slug']}"


def public_link(w, public_url):
    return f"{public_url.rstrip('/')}/w/{w['slug']}"


def _slug(db, title):
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "webinar"
    while True:
        slug = f"{base}-{secrets.token_hex(2)}"
        if not db.execute("SELECT 1 FROM webinars WHERE slug = ?", (slug,)).fetchone():
            return slug


def parse_start(value):
    try:
        dt = datetime.fromisoformat(str(value).strip())
    except ValueError:
        raise WebinarError("Choose a valid date and time for the webinar.") from None
    return _iso(dt.replace(tzinfo=None, microsecond=0))


def attendee_cap(db):
    return billing.PLANS[billing.effective_plan(db)]["limits"]["webinar_attendees"]


def _clean(db, body, partial):
    out = {}
    for key, limit, label in (("title", 120, "The title"), ("description", 2000, "The description"), ("agenda", 2000, "The agenda"), ("host", 80, "The host name")):
        if key in body or not partial:
            value = str(body.get(key) or "").strip()
            if len(value) > limit:
                raise WebinarError(f"{label} must be {limit} characters or fewer.")
            if key == "title" and not value:
                raise WebinarError("Give the webinar a title.")
            out[key] = value
    if "startAt" in body or not partial:
        out["start_at"] = parse_start(body.get("startAt"))
    if "durationMin" in body or not partial:
        d = body.get("durationMin", 45)
        if isinstance(d, bool) or not isinstance(d, int) or not 15 <= d <= 480:
            raise WebinarError("The duration must be a whole number of minutes from 15 to 480.")
        out["duration_min"] = d
    if "capacity" in body or not partial:
        cap, plan_cap = body.get("capacity", 100), attendee_cap(db)
        if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
            raise WebinarError("Capacity must be a whole number of at least 1.")
        if cap > plan_cap:
            billing.fail(402, f"Your {billing.PLANS[billing.effective_plan(db)]['name']} plan allows up to {plan_cap:,} attendees per webinar. Lower the capacity or upgrade on the Billing page.")
        out["capacity"] = cap
    return out


# --- drafting -----------------------------------------------------------------------------------

def draft_copy(db, topic):
    """A description and agenda for the registration page. Written by the model, with a plain fallback."""
    guide = "\n\n".join(f"{r['name']}:\n{r['content']}" for r in db.execute(
        "SELECT name, content FROM knowledge_sources WHERE name IN ('Brand voice guide', 'Sales playbook')") if r["content"])
    schema = {"type": "object", "properties": {"description": {"type": "string"}, "agenda": {"type": "string"}}, "required": ["description", "agenda"]}
    try:
        out = llm.chat_json(
            [
                {"role": "system", "content": "You write webinar registration page copy. Follow this guidance exactly:\n\n" + guide},
                {"role": "user", "content": f"Webinar topic: {topic}\nWrite a description (under 70 words, plain and specific, no hype) and an agenda of 3 to 5 short lines, "
                                            "one per line, each starting with '- '. Do not invent speaker names, statistics or customer names."},
            ],
            schema,
        )
        description, agenda = str(out.get("description", "")).strip(), str(out.get("agenda", "")).strip()
        if not description or not agenda or len(description) > 1500 or len(agenda) > 1500:
            raise OllamaError("unusable copy")
        return description, agenda, llm.model_name()
    except OllamaError:
        return (f"A practical session on {topic}. We cover what it is, how teams use it, and what to do next. Bring your questions.",
                f"- Welcome and why {topic} matters\n- A walkthrough with examples\n- Live questions and answers", "built-in template")


# --- lifecycle ----------------------------------------------------------------------------------

def create(db, body, user, origin_task_id=None, action_id=None):
    values = _clean(db, body, partial=False)
    billing.enforce(db, "webinars")
    if action_id:
        existing = db.execute("SELECT id FROM webinars WHERE action_id = ?", (action_id,)).fetchone()
        if existing:
            return existing["id"]
    now = now_iso()
    cur = db.execute(
        "INSERT INTO webinars (slug, title, description, agenda, host, start_at, duration_min, capacity, created_by, created_at, updated_at, origin_task_id, action_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (_slug(db, values["title"]), values["title"], values["description"], values["agenda"], values["host"] or user, values["start_at"],
         values["duration_min"], values["capacity"], user, now, now, origin_task_id, action_id))
    db.commit()
    audit.log(db, user, "Webinars", "Webinar created", values["title"], "Success", f"{day_label(values['start_at'])} · up to {values['capacity']} attendees", "calendar", None, "action")
    return cur.lastrowid


def update(db, w, body, user):
    if w["status"] in ("completed", "cancelled"):
        raise WebinarError(f"A {w['status']} webinar can't be edited.", 409)
    values = _clean(db, body, partial=True)
    if not values:
        raise WebinarError("Nothing to update.")
    if "capacity" in values and values["capacity"] < _seats(db, w["id"]):
        raise WebinarError(f"{_seats(db, w['id'])} people already hold a seat, so the capacity can't go below that.", 409)
    values["updated_at"] = now_iso()
    db.execute(f"UPDATE webinars SET {', '.join(f'{k} = ?' for k in values)} WHERE id = ?", [*values.values(), w["id"]])
    db.commit()
    if "capacity" in values or "start_at" in values:
        promote_waitlist(db, get(db, w["id"]))


def _transition(db, w, allowed, new, field, action, user, detail=""):
    if w["status"] not in allowed:
        raise WebinarError(f"You can't {action} a webinar that is {w['status']}.", 409)
    now = now_iso()
    sets = {"status": new, "updated_at": now}
    if field:
        sets[field] = now
    db.execute(f"UPDATE webinars SET {', '.join(f'{k} = ?' for k in sets)} WHERE id = ?", [*sets.values(), w["id"]])
    db.commit()
    audit.log(db, user, "Webinars", f"Webinar {new if new != 'scheduled' else 'published'}", w["title"], "Success", detail, "calendar", None, "action")


def publish(db, w, user):
    if w["status"] != "draft":
        raise WebinarError(f"This webinar is already {w['status']}.", 409)
    if _dt(w["start_at"]) <= datetime.now():
        raise WebinarError("The start time has already passed. Pick a time in the future before publishing.")
    if not w["description"].strip():
        raise WebinarError("Add a description so people know what they are signing up for.")
    _transition(db, w, ("draft",), "scheduled", "published_at", "publish", user, "Registration is open.")


def start(db, w, user):
    _transition(db, w, ("scheduled",), "live", "started_at", "start", user, "Doors are open.")


def end(db, w, user):
    """Finish the webinar: unmarked registrants become no-shows, and follow-up emails go out."""
    _transition(db, w, ("live",), "completed", "ended_at", "end", user)
    fresh = get(db, w["id"])
    db.execute("UPDATE webinar_registrants SET status = 'no_show' WHERE webinar_id = ? AND status = 'registered'", (w["id"],))
    db.commit()
    for r in db.execute("SELECT * FROM webinar_registrants WHERE webinar_id = ? AND status IN ('attended', 'no_show')", (w["id"],)).fetchall():
        kind = "thanks" if r["status"] == "attended" else "missed"
        contact = db.execute("SELECT marketing_opt_out FROM contacts WHERE id = ?", (r["contact_id"],)).fetchone() if r["contact_id"] else None
        if contact is not None and contact["marketing_opt_out"]:
            continue    # follow-ups are marketing, so an unsubscribed contact doesn't get them
        _send(db, fresh, r, kind)
        if r["contact_id"]:
            crm.log_activity(db, r["contact_id"], "webinar", f"{'Attended' if kind == 'thanks' else 'Missed'} the webinar “{w['title']}”"
                             + (f" ({r['minutes_attended']} min)" if r["minutes_attended"] else ""), author="Webinars")


def cancel(db, w, user):
    _transition(db, w, ("draft", "scheduled", "live"), "cancelled", None, "cancel", user, "Registrants were told.")
    fresh = get(db, w["id"])
    for r in db.execute("SELECT * FROM webinar_registrants WHERE webinar_id = ? AND status IN ('registered', 'waitlisted')", (w["id"],)).fetchall():
        _send(db, fresh, r, "cancelled")


def delete(db, w, user):
    if w["status"] not in ("draft", "cancelled"):
        raise WebinarError("Only a draft or cancelled webinar can be deleted. A completed one is kept for its results.", 409)
    db.execute("DELETE FROM webinars WHERE id = ?", (w["id"],))
    db.commit()
    audit.log(db, user, "Webinars", "Webinar deleted", w["title"], "Success", "", "calendar", None, "action")


# --- registration -------------------------------------------------------------------------------

def _seats(db, webinar_id):
    marks = ",".join("?" * len(SEAT_STATUSES))
    return db.execute(f"SELECT COUNT(*) FROM webinar_registrants WHERE webinar_id = ? AND status IN ({marks})", (webinar_id, *SEAT_STATUSES)).fetchone()[0]


def register(db, w, name, email, company="", source="Registration page", question=""):
    """Sign someone up. Returns (registrant row, outcome) where outcome is registered | waitlisted | already."""
    if w["status"] not in ("scheduled", "live"):
        raise WebinarError("Registration isn't open for this webinar.", 409)
    name, email, company, question = name.strip(), email.strip(), company.strip(), question.strip()
    if not name or len(name) > 80:
        raise WebinarError("Enter your name (80 characters or fewer).")
    if not _EMAIL.match(email) or len(email) > 120:
        raise WebinarError("That email address doesn't look right.")
    if len(company) > 80 or len(question) > 500:
        raise WebinarError("Company must be 80 characters or fewer, and a question 500 or fewer.")

    existing = db.execute("SELECT * FROM webinar_registrants WHERE webinar_id = ? AND email = ? COLLATE NOCASE", (w["id"], email)).fetchone()
    if existing is not None and existing["status"] != "cancelled":
        return existing, "already"

    status = "registered" if _seats(db, w["id"]) < w["capacity"] else "waitlisted"
    contact_id = _link_contact(db, w, name, email, company)
    now = now_iso()
    if existing is not None:   # coming back after cancelling
        db.execute("UPDATE webinar_registrants SET status = ?, name = ?, company = ?, question = ?, contact_id = ?, registered_at = ? WHERE id = ?",
                   (status, name, company, question, contact_id, now, existing["id"]))
        rid = existing["id"]
        db.execute("DELETE FROM webinar_emails WHERE registrant_id = ?", (rid,))   # a fresh sign-up gets a fresh set of emails
    else:
        rid = db.execute(
            "INSERT INTO webinar_registrants (webinar_id, contact_id, name, email, company, status, source, question, registered_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (w["id"], contact_id, name, email, company, status, source, question, now)).lastrowid
    db.commit()
    row = db.execute("SELECT * FROM webinar_registrants WHERE id = ?", (rid,)).fetchone()
    _send(db, w, row, "confirmation" if status == "registered" else "waitlist")
    if contact_id:
        crm.log_activity(db, contact_id, "webinar", f"{'Registered for' if status == 'registered' else 'Joined the waitlist for'} the webinar “{w['title']}”", author="Webinars")
    audit.log(db, name, "Webinars", "Webinar registration" if status == "registered" else "Webinar waitlist", w["title"], "Success", f"{email} · {source}", "users", None, "data")
    events.emit(db, "webinar.registered", {"webinar_id": w["id"], "webinar_title": w["title"], "name": name, "email": email, "company": company,
                                           "status": status, "contact_id": contact_id or ""})
    return row, status


def _link_contact(db, w, name, email, company):
    """Attach the person to the CRM: an existing contact with that email, or a new lead."""
    row = db.execute("SELECT id FROM contacts WHERE email = ? COLLATE NOCASE LIMIT 1", (email,)).fetchone()
    if row:
        return row["id"]
    return crm.add_lead(db, company or "Unknown company", name, email, source=f"Webinar: {w['title']}"[:60])


def set_registrant_status(db, w, registrant, status, minutes=None):
    if status not in REGISTRANT_STATUSES or status == "waitlisted":
        raise WebinarError("Status must be registered, attended, no_show or cancelled.")
    if status in ("attended", "no_show") and w["status"] not in ("live", "completed"):
        raise WebinarError("Attendance can only be recorded once the webinar is live.", 409)
    if registrant["status"] == "waitlisted" and status in ("attended", "no_show"):
        raise WebinarError("This person is on the waitlist and has no seat.", 409)
    if minutes is not None and (isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 <= minutes <= w["duration_min"] * 2):
        raise WebinarError("Minutes attended must be a whole number, no more than twice the webinar's length.")
    now = now_iso()
    attended_at = now if status == "attended" else None
    mins = (minutes if minutes is not None else w["duration_min"]) if status == "attended" else None
    db.execute("UPDATE webinar_registrants SET status = ?, attended_at = ?, minutes_attended = ? WHERE id = ?", (status, attended_at, mins, registrant["id"]))
    db.commit()
    if status == "cancelled":
        promote_waitlist(db, w)


def promote_waitlist(db, w):
    """Give free seats to the people waiting, in the order they signed up."""
    if w["status"] not in ("scheduled", "live"):
        return 0
    promoted = 0
    while _seats(db, w["id"]) < w["capacity"]:
        nxt = db.execute("SELECT * FROM webinar_registrants WHERE webinar_id = ? AND status = 'waitlisted' ORDER BY registered_at, id LIMIT 1", (w["id"],)).fetchone()
        if nxt is None:
            break
        db.execute("UPDATE webinar_registrants SET status = 'registered' WHERE id = ?", (nxt["id"],))
        db.commit()
        _send(db, w, nxt, "promoted")
        promoted += 1
    return promoted


# --- emails (simulated) -------------------------------------------------------------------------

def _when(w):
    dt = _dt(w["start_at"])
    return f"{dt.strftime('%A')}, {dt.strftime('%b')} {dt.day} at {dt.strftime('%I:%M %p').lstrip('0')} ({w['duration_min']} min)"


def _compose(w, r, kind):
    first = (r["name"].split() or [""])[0]
    link, when = join_link(w), _when(w)
    sign = "\n\nThe Nexus team"
    table = {
        "confirmation": (f"You're registered: {w['title']}", f"Hi {first},\n\nYou're in. {w['title']} is on {when}.\n\nJoin here: {link}{sign}"),
        "waitlist": (f"You're on the waitlist: {w['title']}", f"Hi {first},\n\nThe webinar is full for now. You're on the waitlist, and we'll email you the moment a seat opens up.{sign}"),
        "promoted": (f"A seat opened up: {w['title']}", f"Hi {first},\n\nGood news: a seat opened up and you're registered for {w['title']} on {when}.\n\nJoin here: {link}{sign}"),
        "reminder_1d": (f"Tomorrow: {w['title']}", f"Hi {first},\n\nA reminder that {w['title']} is on {when}.\n\nJoin here: {link}{sign}"),
        "reminder_1h": (f"Starting in an hour: {w['title']}", f"Hi {first},\n\n{w['title']} starts in about an hour ({when}).\n\nJoin here: {link}{sign}"),
        "thanks": (f"Thanks for joining: {w['title']}", f"Hi {first},\n\nThank you for joining {w['title']}. Here is the recording: {JOIN_BASE}/recording/{w['slug']}\n\nReply with any questions.{sign}"),
        "missed": (f"Sorry we missed you: {w['title']}", f"Hi {first},\n\nWe missed you at {w['title']}. The recording is here when you have time: {JOIN_BASE}/recording/{w['slug']}{sign}"),
        "cancelled": (f"Cancelled: {w['title']}", f"Hi {first},\n\nWe're sorry, but {w['title']} has been cancelled. We'll be in touch if it is rescheduled.{sign}"),
    }
    return table[kind]


def _send(db, w, r, kind):
    subject, body = _compose(w, r, kind)
    db.execute("INSERT INTO webinar_emails (webinar_id, registrant_id, kind, subject, body, sent_at) VALUES (?,?,?,?,?,?)", (w["id"], r["id"], kind, subject, body, now_iso()))
    db.commit()
    if r["contact_id"]:
        crm.log_activity(db, r["contact_id"], "email", f"Webinar email: “{subject}” (demo mode)", author="Webinars")
        crm.touch_contacted(db, r["contact_id"])


def process_due(db):
    """Send the reminders whose time has come. Safe to call as often as you like: each registrant gets each reminder once."""
    now, sent = datetime.now(), 0
    for w in db.execute("SELECT * FROM webinars WHERE status = 'scheduled'").fetchall():
        remaining = _dt(w["start_at"]) - now
        if remaining <= timedelta(0):
            continue
        kind = "reminder_1h" if remaining <= timedelta(hours=1) else "reminder_1d" if remaining <= timedelta(days=1) else None
        if kind is None:
            continue
        for r in db.execute("SELECT * FROM webinar_registrants WHERE webinar_id = ? AND status = 'registered'", (w["id"],)).fetchall():
            if not db.execute("SELECT 1 FROM webinar_emails WHERE registrant_id = ? AND kind = ?", (r["id"], kind)).fetchone():
                _send(db, w, r, kind)
                sent += 1
    return sent


def advance_days(db, days):
    """Test clock: move every scheduled webinar `days` closer, then send whatever reminders are now due."""
    for w in db.execute("SELECT id, start_at FROM webinars WHERE status = 'scheduled'").fetchall():
        db.execute("UPDATE webinars SET start_at = ? WHERE id = ?", (_iso(_dt(w["start_at"]) - timedelta(days=days)), w["id"]))
    db.commit()
    return process_due(db)


def simulate_attendance(db, w):
    """Demo helper: mark roughly two thirds of the registered people as attended. Deterministic, so repeatable."""
    if w["status"] != "live":
        raise WebinarError("Start the webinar first.", 409)
    marked = 0
    for r in db.execute("SELECT * FROM webinar_registrants WHERE webinar_id = ? AND status = 'registered'", (w["id"],)).fetchall():
        roll = int(hashlib.sha256(f"{w['id']}:{r['id']}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        if roll < 0.66:
            minutes = max(5, round(w["duration_min"] * (0.4 + 0.6 * ((roll * 7) % 1))))
            set_registrant_status(db, w, r, "attended", minutes)
            marked += 1
    return marked


# --- results ------------------------------------------------------------------------------------

def stats(db, w):
    counts = {s: 0 for s in REGISTRANT_STATUSES}
    counts.update({r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM webinar_registrants WHERE webinar_id = ? GROUP BY status", (w["id"],))})
    signed_up = counts["registered"] + counts["attended"] + counts["no_show"]
    finished = w["status"] == "completed"
    by_source = [{"source": r["source"], "count": r["n"]} for r in db.execute(
        "SELECT source, COUNT(*) AS n FROM webinar_registrants WHERE webinar_id = ? AND status != 'cancelled' GROUP BY source ORDER BY n DESC", (w["id"],))]
    days = []
    for i in range(13, -1, -1):
        d = (datetime.now() - timedelta(days=i)).date()
        n = db.execute("SELECT COUNT(*) FROM webinar_registrants WHERE webinar_id = ? AND substr(registered_at, 1, 10) = ? AND status != 'cancelled'", (w["id"], d.isoformat())).fetchone()[0]
        days.append({"date": f"{d.strftime('%b')} {d.day}", "count": n})
    emails = {r["kind"]: r["n"] for r in db.execute("SELECT kind, COUNT(*) AS n FROM webinar_emails WHERE webinar_id = ? GROUP BY kind", (w["id"],))}
    minutes = db.execute("SELECT AVG(minutes_attended) FROM webinar_registrants WHERE webinar_id = ? AND status = 'attended'", (w["id"],)).fetchone()[0]
    return {
        "signedUp": signed_up, "waitlisted": counts["waitlisted"], "cancelled": counts["cancelled"], "attended": counts["attended"], "noShow": counts["no_show"],
        "seatsLeft": max(0, w["capacity"] - signed_up), "attendanceRate": round(100 * counts["attended"] / signed_up, 1) if finished and signed_up else None,
        "avgMinutes": round(minutes) if minutes is not None else None, "bySource": by_source, "byDay": days, "emails": emails,
        "questions": db.execute("SELECT COUNT(*) FROM webinar_registrants WHERE webinar_id = ? AND question != ''", (w["id"],)).fetchone()[0],
    }


# --- calendar file & invitations ----------------------------------------------------------------

def _ics_escape(text):
    return text.replace("\\", "\\\\").replace(";", "\;").replace(",", "\\,").replace("\n", "\\n")


def ics(w, public_url):
    """An iCalendar file for 'Add to calendar'. Times are floating (no zone), matching how the workspace stores them."""
    start = _dt(w["start_at"])
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Nexus//Webinars//EN", "BEGIN:VEVENT",
        f"UID:webinar-{w['id']}-{w['slug']}@nexus.example", f"DTSTAMP:{datetime.now().strftime('%Y%m%dT%H%M%S')}",
        f"DTSTART:{start.strftime('%Y%m%dT%H%M%S')}", f"DURATION:PT{w['duration_min']}M",
        f"SUMMARY:{_ics_escape(w['title'])}", f"DESCRIPTION:{_ics_escape(w['description'] + chr(10) + chr(10) + 'Join: ' + join_link(w))}",
        f"URL:{public_link(w, public_url)}", "END:VEVENT", "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


def invite_campaign(db, w, audience, user, public_url):
    """Turn 'invite my contacts' into a Marketing campaign draft, so approval, opt-outs and limits all apply."""
    aud = marketing.validate_audience(audience if audience is not None else marketing.default_audience())
    when = _when(w)
    body = (f"Hi {{first_name}},\n\nWe're running a free webinar: {w['title']}.\n\n{w['description']}\n\nWhen: {when}\n"
            f"Save your seat: {public_link(w, public_url)}\n\nThe Nexus team")
    steps = marketing.validate_steps([{"subject": f"You're invited: {w['title']}", "body": body[:2000], "delayDays": 0}])
    return marketing.create(db, f"Invite: {w['title']}"[:80], f"Fill seats for the webinar “{w['title']}”"[:300], steps, aud, user)
