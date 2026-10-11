import time
from collections import defaultdict, deque

from flask import Blueprint, Response, abort, current_app, request
from ..auth import user_name

from .. import billing, marketing, webinars
from ..db import get_db
from ..timefmt import ago, day_label
from ..ai.evidence import decode as decode_evidence

webinars_bp = Blueprint("webinars", __name__, url_prefix="/api/webinars")
public_bp = Blueprint("public_webinars", __name__, url_prefix="/api/public/webinars")


def _user():
    return user_name()


def _run(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except webinars.WebinarError as e:
        billing.fail(e.status, str(e))
    except (billing.BillingError, marketing.MarketingError) as e:
        billing.fail(e.status, str(e))


def _body():
    return request.get_json(silent=True) or {}


def _w(webinar_id):
    db = get_db()
    webinars.process_due(db)
    return _run(webinars.get, db, webinar_id)


def _serialize(w, db, detail=False):
    pub = current_app.config["PUBLIC_URL"]
    out = {
        "id": w["id"], "slug": w["slug"], "title": w["title"], "description": w["description"], "agenda": w["agenda"], "host": w["host"],
        "startAt": w["start_at"], "start": day_label(w["start_at"]), "durationMin": w["duration_min"], "capacity": w["capacity"], "status": w["status"],
        "createdBy": w["created_by"], "publicUrl": webinars.public_link(w, pub), "joinLink": webinars.join_link(w),
        "stats": webinars.stats(db, w), "startPassed": w["status"] == "scheduled" and w["start_at"] < webinars.now_iso(),
        "evidence": decode_evidence(w["evidence_json"]),
    }
    if detail:
        out["emails"] = [{"id": e["id"], "kind": e["kind"], "to": e["name"], "subject": e["subject"], "ago": ago(e["sent_at"])}
                         for e in db.execute("SELECT e.*, r.name FROM webinar_emails e JOIN webinar_registrants r ON r.id = e.registrant_id "
                                             "WHERE e.webinar_id = ? ORDER BY e.id DESC LIMIT 30", (w["id"],))]
        out["attendeeCap"] = webinars.attendee_cap(db)
    return out


def _registrant(r):
    return {"id": r["id"], "name": r["name"], "email": r["email"], "company": r["company"], "status": r["status"], "source": r["source"],
            "question": r["question"], "registered": day_label(r["registered_at"]), "minutesAttended": r["minutes_attended"], "contactId": r["contact_id"]}


@webinars_bp.get("/summary")
def summary():
    db = get_db()
    webinars.process_due(db)
    one = lambda sql, *a: db.execute(sql, a).fetchone()[0]  # noqa: E731
    done = [webinars.stats(db, w)["attendanceRate"] for w in db.execute("SELECT * FROM webinars WHERE status = 'completed'")]
    done = [d for d in done if d is not None]
    used = billing.usage(db)["webinars"]
    return {
        "total": one("SELECT COUNT(*) FROM webinars"), "upcoming": one("SELECT COUNT(*) FROM webinars WHERE status IN ('scheduled', 'live')"),
        "registrations": one("SELECT COUNT(*) FROM webinar_registrants WHERE status IN ('registered', 'attended', 'no_show')"),
        "attendanceRate": round(sum(done) / len(done), 1) if done else None, "webinarsPeriod": used["used"], "webinarLimit": used["limit"], "attendeeCap": webinars.attendee_cap(db),
        "simulated": current_app.config.get("WEBINAR_SIMULATE", True),
    }


@webinars_bp.get("/")
def list_webinars():
    db = get_db()
    webinars.process_due(db)
    rows = db.execute("SELECT * FROM webinars ORDER BY start_at DESC").fetchall()
    return {"webinars": [_serialize(w, db) for w in rows]}


@webinars_bp.post("/")
def create_webinar():
    b, db = _body(), get_db()
    b = dict(b)
    ai_by = None
    if b.pop("ai", False) and not str(b.get("description") or "").strip():
        title = str(b.get("title") or "").strip()
        if not title:
            abort(400, "Give the webinar a title first.")
        b["description"], b["agenda"], ai_by = webinars.draft_copy(db, title)
    wid = _run(webinars.create, db, b, _user())
    return {**_serialize(webinars.get(db, wid), db, detail=True), "draftedBy": ai_by}, 201


@webinars_bp.get("/<int:webinar_id>")
def get_webinar(webinar_id):
    return _serialize(_w(webinar_id), get_db(), detail=True)


@webinars_bp.put("/<int:webinar_id>")
def update_webinar(webinar_id):
    db = get_db()
    w = _w(webinar_id)
    _run(webinars.update, db, w, _body(), _user())
    return _serialize(webinars.get(db, webinar_id), db, detail=True)


@webinars_bp.delete("/<int:webinar_id>")
def delete_webinar(webinar_id):
    _run(webinars.delete, get_db(), _w(webinar_id), _user())
    return {"deleted": webinar_id}


def _transition(webinar_id, fn):
    db = get_db()
    _run(fn, db, _w(webinar_id), _user())
    return _serialize(webinars.get(db, webinar_id), db, detail=True)


@webinars_bp.post("/<int:webinar_id>/publish")
def publish(webinar_id):
    return _transition(webinar_id, webinars.publish)


@webinars_bp.post("/<int:webinar_id>/start")
def start(webinar_id):
    return _transition(webinar_id, webinars.start)


@webinars_bp.post("/<int:webinar_id>/end")
def end(webinar_id):
    return _transition(webinar_id, webinars.end)


@webinars_bp.post("/<int:webinar_id>/cancel")
def cancel(webinar_id):
    return _transition(webinar_id, webinars.cancel)


@webinars_bp.post("/draft-copy")
def draft_copy():
    topic = str(_body().get("topic") or "").strip()
    if not topic or len(topic) > 200:
        abort(400, "Say what the webinar is about (200 characters or fewer).")
    description, agenda, by = webinars.draft_copy(get_db(), topic)
    from ..ai.evidence import display_fields
    return {"description": description, "agenda": agenda, "draftedBy": by,
            "evidence": [display_fields("webinar_brief", "draft-request", "Webinar topic", {"topic": topic})]}


@webinars_bp.get("/<int:webinar_id>/registrants")
def list_registrants(webinar_id):
    w = _w(webinar_id)
    sql, args = "SELECT * FROM webinar_registrants WHERE webinar_id = ?", [w["id"]]
    if status := request.args.get("status"):
        sql += " AND status = ?"
        args.append(status)
    if q := request.args.get("q", "").strip():
        sql += " AND (name LIKE ? OR email LIKE ? OR company LIKE ?)"
        args += [f"%{q}%"] * 3
    rows = get_db().execute(sql + " ORDER BY registered_at DESC, id DESC", args).fetchall()
    return {"registrants": [_registrant(r) for r in rows]}


@webinars_bp.post("/<int:webinar_id>/registrants")
def add_registrant(webinar_id):
    b, db = _body(), get_db()
    w = _w(webinar_id)
    r, outcome = _run(webinars.register, db, w, str(b.get("name") or ""), str(b.get("email") or ""), str(b.get("company") or ""), "Added manually", str(b.get("question") or ""))
    return {**_registrant(r), "outcome": outcome}, 200 if outcome == "already" else 201


@webinars_bp.put("/<int:webinar_id>/registrants/<int:registrant_id>")
def update_registrant(webinar_id, registrant_id):
    b, db = _body(), get_db()
    w = _w(webinar_id)
    r = db.execute("SELECT * FROM webinar_registrants WHERE id = ? AND webinar_id = ?", (registrant_id, w["id"])).fetchone()
    if r is None:
        abort(404, "Registrant not found")
    _run(webinars.set_registrant_status, db, w, r, b.get("status"), b.get("minutes"))
    return _registrant(db.execute("SELECT * FROM webinar_registrants WHERE id = ?", (registrant_id,)).fetchone())


@webinars_bp.post("/<int:webinar_id>/invite")
def invite(webinar_id):
    db = get_db()
    cid = _run(webinars.invite_campaign, db, _w(webinar_id), _body().get("audience"), _user(), current_app.config["PUBLIC_URL"])
    return {"campaignId": cid}, 201


@webinars_bp.get("/<int:webinar_id>/calendar.ics")
def calendar(webinar_id):
    w = _w(webinar_id)
    return Response(webinars.ics(w, current_app.config["PUBLIC_URL"]), mimetype="text/calendar", headers={"Content-Disposition": f'attachment; filename="{w["slug"]}.ics"'})


@webinars_bp.post("/<int:webinar_id>/simulate-attendance")
def simulate_attendance(webinar_id):
    if not current_app.config.get("WEBINAR_SIMULATE", True):
        abort(404, "Not found")
    n = _run(webinars.simulate_attendance, get_db(), _w(webinar_id))
    return {"message": f"{n} people marked as attended (simulated)."}


@webinars_bp.post("/simulate/advance")
def advance():
    if not current_app.config.get("WEBINAR_SIMULATE", True):
        abort(404, "Not found")
    days = _body().get("days", 1)
    if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 60:
        abort(400, "Days must be a whole number from 1 to 60.")
    sent = webinars.advance_days(get_db(), days)
    return {"message": f"Moved {days} day{'s' if days != 1 else ''} closer: {sent} reminder{'s' if sent != 1 else ''} sent."}


# --- public: what the registration page uses (no sign-in) ----------------------------------------

def _rate_limit():
    """A small per-address limiter on the public form, so it can't be used to flood the registrant list."""
    limit = current_app.config["PUBLIC_RATE_LIMIT_PER_MIN"]
    hits = current_app.extensions.setdefault("public_form_hits", defaultdict(deque))   # per app, not per process
    q, now = hits[request.remote_addr or "?"], time.time()
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= limit:
        abort(429, "Too many sign-ups from this address. Please wait a minute and try again.")
    q.append(now)


def _public_view(w, db):
    seats = webinars._seats(db, w["id"])
    return {
        "slug": w["slug"], "title": w["title"], "description": w["description"], "agenda": w["agenda"], "host": w["host"],
        "start": day_label(w["start_at"]), "startAt": w["start_at"], "durationMin": w["duration_min"], "status": w["status"],
        "spotsLeft": max(0, w["capacity"] - seats), "full": seats >= w["capacity"],
    }


@public_bp.get("/<slug>")
def public_get(slug):
    db = get_db()
    webinars.process_due(db)
    w = _run(webinars.by_slug, db, slug)
    if w["status"] == "draft":
        abort(404, "Webinar not found")     # drafts aren't public
    return _public_view(w, db)


@public_bp.post("/<slug>/register")
def public_register(slug):
    _rate_limit()
    b, db = _body(), get_db()
    w = _run(webinars.by_slug, db, slug)
    if w["status"] == "draft":
        abort(404, "Webinar not found")
    r, outcome = _run(webinars.register, db, w, str(b.get("name") or ""), str(b.get("email") or ""), str(b.get("company") or ""), "Registration page", str(b.get("question") or ""))
    return {"outcome": outcome, "message": {
        "registered": "You're registered. Check your email for the joining link.",
        "waitlisted": "The webinar is full, so you're on the waitlist. We'll email you if a seat opens up.",
        "already": "You're already registered for this webinar.",
    }[outcome]}, 200 if outcome == "already" else 201


@public_bp.get("/<slug>/calendar.ics")
def public_calendar(slug):
    w = _run(webinars.by_slug, get_db(), slug)
    if w["status"] in ("draft", "cancelled"):
        abort(404, "Webinar not found")
    return Response(webinars.ics(w, current_app.config["PUBLIC_URL"]), mimetype="text/calendar", headers={"Content-Disposition": f'attachment; filename="{w["slug"]}.ics"'})
