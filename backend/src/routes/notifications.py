from flask import Blueprint, abort, request

from .. import notify
from ..db import get_db
from ..timefmt import now_iso

notifications_bp = Blueprint("notifications", __name__, url_prefix="/api/notifications")


@notifications_bp.get("/")
def list_notifications():
    db = get_db()
    rows = db.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (min(request.args.get("limit", 20, type=int), 100),)).fetchall()
    return {"notifications": [notify.serialize(r) for r in rows], "unread": db.execute("SELECT COUNT(*) FROM notifications WHERE read_at IS NULL").fetchone()[0]}


@notifications_bp.post("/<int:nid>/read")
def read_one(nid):
    db = get_db()
    if not db.execute("UPDATE notifications SET read_at = COALESCE(read_at, ?) WHERE id = ?", (now_iso(), nid)).rowcount:
        abort(404, "Notification not found")
    db.commit()
    return {"ok": True}


@notifications_bp.post("/read-all")
def read_all():
    db = get_db()
    db.execute("UPDATE notifications SET read_at = ? WHERE read_at IS NULL", (now_iso(),))
    db.commit()
    return {"ok": True}
