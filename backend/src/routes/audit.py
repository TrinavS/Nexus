import csv
import io
from datetime import datetime, timedelta

from flask import Blueprint, Response, abort, request

from ..audit import CATEGORIES, verify
from ..db import get_db
from ..timefmt import clock_seconds, log_stamp

audit_bp = Blueprint("audit", __name__, url_prefix="/api/audit")

_SINCE_DAYS = {"today": 0, "7d": 7, "30d": 30}
_MAX_LIMIT = 500


def _filters():
    """Build a WHERE clause from the query string (shared by the list and the CSV export)."""
    where, args = [], []
    for param, column in (("agent", "a.agent"), ("actor", "a.actor"), ("result", "a.result"), ("task", "a.task_id")):
        if value := request.args.get(param):
            where.append(f"{column} = ?")
            args.append(value)
    if category := request.args.get("category"):
        if category not in CATEGORIES:
            abort(400, f"category must be one of: {', '.join(CATEGORIES)}")
        where.append("a.category = ?")
        args.append(category)
    if since := request.args.get("since"):
        if since not in _SINCE_DAYS:
            abort(400, f"since must be one of: {', '.join(_SINCE_DAYS)}")
        start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=_SINCE_DAYS[since])
        where.append("a.ts >= ?")
        args.append(start.isoformat(timespec="seconds"))
    if q := request.args.get("q", "").strip():
        where.append("(a.actor LIKE ? OR a.agent LIKE ? OR a.action LIKE ? OR a.target LIKE ? OR a.detail LIKE ?)")
        args += [f"%{q}%"] * 5
    return (" WHERE " + " AND ".join(where)) if where else "", args


_FROM = "FROM audit_log a LEFT JOIN tasks t ON t.id = a.task_id"


def _serialize(r):
    return {
        "id": r["id"],
        "ts": r["ts"],
        "time": clock_seconds(r["ts"]),
        "stamp": log_stamp(r["ts"]),
        "actor": r["actor"],
        "agent": r["agent"],
        "action": r["action"],
        "target": r["target"],
        "result": r["result"],
        "detail": r["detail"],
        "icon": r["icon"],
        "category": r["category"],
        "taskId": r["task_id"],
        "taskName": r["task_name"],
        "previousHash": r["previous_hash"],
        "eventHash": r["event_hash"],
    }


@audit_bp.get("/")
def list_audit():
    where, args = _filters()
    order = "ASC" if request.args.get("order") == "asc" else "DESC"
    limit = min(request.args.get("limit", 50, type=int), _MAX_LIMIT)
    offset = max(request.args.get("offset", 0, type=int), 0)
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) {_FROM}{where}", args).fetchone()[0]
    rows = db.execute(
        f"SELECT a.*, t.name AS task_name {_FROM}{where} ORDER BY a.ts {order}, a.id {order} LIMIT ? OFFSET ?",
        [*args, limit, offset],
    ).fetchall()
    return {"events": [_serialize(r) for r in rows], "total": total}


@audit_bp.get("/integrity")
def audit_integrity():
    return verify(get_db())


@audit_bp.get("/filters")
def filter_options():
    """Values for the Activity page dropdowns, taken from what is actually in the log."""
    db = get_db()
    distinct = lambda col: [r[0] for r in db.execute(f"SELECT DISTINCT {col} FROM audit_log ORDER BY {col}")]  # noqa: E731
    return {
        "agents": distinct("agent"),
        "actors": distinct("actor"),
        "results": distinct("result"),
        "categories": [{"id": k, "label": v} for k, v in CATEGORIES.items()],
    }


@audit_bp.get("/export")
def export_csv():
    where, args = _filters()
    rows = get_db().execute(f"SELECT a.*, t.name AS task_name {_FROM}{where} ORDER BY a.ts DESC, a.id DESC", args).fetchall()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["event_id", "timestamp", "actor", "agent", "action", "resource", "outcome", "detail", "category", "task_id", "previous_hash", "event_hash"])
    for r in rows:
        # Prefix cells that a spreadsheet would treat as formulas (CSV injection).
        cells = [r["id"], r["ts"], r["actor"], r["agent"], r["action"], r["target"], r["result"], r["detail"],
                 r["category"], r["task_id"] or "", r["previous_hash"], r["event_hash"]]
        w.writerow([("'" + c) if isinstance(c, str) and c[:1] in "=+-@" else c for c in cells])
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="nexus-audit-{stamp}.csv"'})
