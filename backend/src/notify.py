"""In-app notifications (the bell in the top bar). Used by workflows to tell people when something needs attention."""
from .timefmt import ago, now_iso

LEVELS = ("info", "warning", "critical")


def create(db, title, body="", level="info", link=""):
    cur = db.execute("INSERT INTO notifications (level, title, body, link, created_at) VALUES (?,?,?,?,?)",
                     (level if level in LEVELS else "info", title[:120], body[:600], link[:200], now_iso()))
    db.commit()
    return cur.lastrowid


def serialize(r):
    return {"id": r["id"], "level": r["level"], "title": r["title"], "body": r["body"], "link": r["link"], "ago": ago(r["created_at"]), "read": bool(r["read_at"])}
