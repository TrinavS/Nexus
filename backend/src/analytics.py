"""Cross-module performance metrics, counted from the database for a chosen period and compared with the period before it.

Lead conversion (CRM), subscription (Nexus's own billing and the invoices you issue), campaign success (marketing), workflow outcomes
(automations, inquiry workflows, agent tasks, approvals), plus the inbox and webinars. Nothing here is stored or estimated: every number is a
COUNT or SUM over real rows, so an empty workspace shows zeros rather than made-up figures. Email opens and clicks are simulated by the
marketing module and are labelled as such.
"""
from datetime import datetime, timedelta

from . import billing, crm, settings
from .timefmt import day_label

PERIODS = (7, 30, 90)
STAGE_ARROW = "→"


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _pct(n, d):
    return round(100 * n / d, 1) if d else None


def _delta(cur, prev, points=False):
    """{value, previous, change}: change is a percentage (or percentage points for rates); None when there is nothing to compare."""
    if cur is None:
        return {"value": None, "previous": prev, "change": None}
    if prev is None:
        return {"value": cur, "previous": None, "change": None}
    if points:
        return {"value": cur, "previous": prev, "change": round(cur - prev, 1)}
    if prev == 0:
        return {"value": cur, "previous": prev, "change": None if cur == 0 else 100.0}
    return {"value": cur, "previous": prev, "change": round(100 * (cur - prev) / prev, 1)}


class Window:
    def __init__(self, db, days):
        self.db, self.days = db, days
        now = datetime.now()
        self.end = _iso(now + timedelta(seconds=1))      # exclusive upper bound: whatever happened this very second counts
        self.start = _iso(now - timedelta(days=days))
        self.prev_start = _iso(now - timedelta(days=2 * days))
        self.today = now.date()

    def one(self, sql, *a):
        return self.db.execute(sql, a).fetchone()[0] or 0

    def both(self, sql_template, *extra):
        """Run a query with {lo} and {hi} bounds for this period and the one before; returns (current, previous)."""
        # Both periods in ONE statement (two scalar subqueries): over a remote database each query is a network round trip.
        q = sql_template.format(lo="?", hi="?")
        row = self.db.execute(f"SELECT ({q}), ({q})", (*extra, self.start, self.end, *extra, self.prev_start, self.start)).fetchone()
        return row[0] or 0, row[1] or 0

    def day_list(self):
        return [self.today - timedelta(days=i) for i in range(self.days - 1, -1, -1)]

    def series_sum(self, table, column, value, where="", args=()):
        """Like series(), but adds up `value` for each day instead of counting rows (one query, not one per day)."""
        sums = {r["d"]: r["n"] for r in self.db.execute(
            f"SELECT substr({column}, 1, 10) AS d, COALESCE(SUM({value}), 0) AS n FROM {table} WHERE {column} >= ? AND {column} <= ? {where} GROUP BY d",
            (self.start, self.end, *args))}
        return [{"date": d.isoformat(), "label": f"{d.strftime('%b')} {d.day}", "value": sums.get(d.isoformat(), 0)} for d in self.day_list()]

    def series(self, table, column, where="", args=()):
        """One count per day over the period, zero-filled."""
        counts = {r["d"]: r["n"] for r in self.db.execute(
            f"SELECT substr({column}, 1, 10) AS d, COUNT(*) AS n FROM {table} WHERE {column} >= ? AND {column} <= ? {where} GROUP BY d",
            (self.start, self.end, *args))}
        out = []
        for i in range(self.days - 1, -1, -1):
            d = self.today - timedelta(days=i)
            out.append({"date": d.isoformat(), "label": f"{d.strftime('%b')} {d.day}", "value": counts.get(d.isoformat(), 0)})
        return out


# --- sections ---------------------------------------------------------------------------------------

def leads(w):
    db = w.db
    new_cur, new_prev = w.both("SELECT COUNT(*) FROM contacts WHERE is_sample = 0 AND created_at >= {lo} AND created_at < {hi}")
    # Won / lost = a contact entered that stage during the period (stage_history records every entry, including the stage someone was created in).
    def moved(stage, lo, hi):
        return {r[0] for r in db.execute("SELECT DISTINCT h.contact_id FROM stage_history h JOIN contacts c ON c.id = h.contact_id "
                                         "WHERE c.is_sample = 0 AND h.to_stage = ? AND h.at >= ? AND h.at < ?", (stage, lo, hi))}
    won, won_prev = moved("Customer", w.start, w.end), moved("Customer", w.prev_start, w.start)
    lost, lost_prev = moved("Lost", w.start, w.end), moved("Lost", w.prev_start, w.start)

    cohort = db.execute("SELECT stage FROM contacts WHERE is_sample = 0 AND created_at >= ? AND created_at < ?", (w.start, w.end)).fetchall()
    cohort_prev = db.execute("SELECT stage FROM contacts WHERE is_sample = 0 AND created_at >= ? AND created_at < ?", (w.prev_start, w.start)).fetchall()
    rate = _pct(sum(1 for r in cohort if r["stage"] == "Customer"), len(cohort))
    rate_prev = _pct(sum(1 for r in cohort_prev if r["stage"] == "Customer"), len(cohort_prev))

    days_to_win = []
    for cid in won:
        c = db.execute("SELECT created_at FROM contacts WHERE id = ?", (cid,)).fetchone()
        at = db.execute("SELECT MIN(at) FROM stage_history WHERE contact_id = ? AND to_stage = 'Customer'", (cid,)).fetchone()[0]
        if c and at:
            days_to_win.append(max(0, (datetime.fromisoformat(at) - datetime.fromisoformat(c["created_at"])).days))

    by_stage = {s: 0 for s in crm.STAGES}
    by_stage.update({r["stage"]: r["n"] for r in db.execute("SELECT stage, COUNT(*) AS n FROM contacts WHERE is_sample = 0 GROUP BY stage")})
    transitions = {}
    for r in db.execute("SELECT h.from_stage, h.to_stage FROM stage_history h JOIN contacts c ON c.id = h.contact_id "
                        "WHERE c.is_sample = 0 AND h.from_stage IS NOT NULL AND h.at >= ? AND h.at < ?", (w.start, w.end)):
        key = f"{r['from_stage']} {STAGE_ARROW} {r['to_stage']}"
        transitions[key] = transitions.get(key, 0) + 1

    # How many people entered each stage in the period, and how long people stayed in a stage before leaving it.
    entered = {s: len(moved(s, w.start, w.end)) for s in crm.STAGES}
    base = entered["New lead"]
    stay = {s: [] for s in crm.STAGES}
    for c in db.execute("SELECT DISTINCT h.contact_id FROM stage_history h JOIN contacts c ON c.id = h.contact_id WHERE c.is_sample = 0 AND h.from_stage IS NOT NULL AND h.at >= ? AND h.at < ?",
                        (w.start, w.end)).fetchall():
        entry = {}
        for h in db.execute("SELECT from_stage, to_stage, at FROM stage_history WHERE contact_id = ? ORDER BY id", (c[0],)):
            if h["from_stage"] in entry and h["at"] >= w.start:
                stay[h["from_stage"]].append((datetime.fromisoformat(h["at"]) - datetime.fromisoformat(entry[h["from_stage"]])).total_seconds() / 86400)
            entry[h["to_stage"]] = h["at"]
    stages = [{"stage": s, "entered": entered[s], "ofNewLeads": min(100.0, _pct(entered[s], base)) if base and s != "New lead" else None,
               "avgDaysInStage": round(sum(stay[s]) / len(stay[s]), 1) if stay[s] else None} for s in crm.STAGES]

    sources = []
    for r in db.execute("SELECT source, COUNT(*) AS n, SUM(stage = 'Customer') AS won FROM contacts WHERE is_sample = 0 AND created_at >= ? AND created_at < ? GROUP BY source ORDER BY n DESC LIMIT 8", (w.start, w.end)):
        sources.append({"source": r["source"] or "Unknown", "leads": r["n"], "won": r["won"] or 0, "rate": _pct(r["won"] or 0, r["n"])})
    open_value = w.one(f"SELECT COALESCE(SUM(annual_price), 0) FROM contacts WHERE is_sample = 0 AND stage IN ({','.join('?' * len(crm.PIPELINE))})", *crm.PIPELINE)
    return {
        "newLeads": _delta(new_cur, new_prev), "won": _delta(len(won), len(won_prev)), "lost": _delta(len(lost), len(lost_prev)),
        "conversionRate": _delta(rate, rate_prev, points=True), "cohortSize": len(cohort),
        "avgDaysToWin": round(sum(days_to_win) / len(days_to_win), 1) if days_to_win else None,
        "funnel": [{"stage": s, "count": by_stage[s]} for s in crm.STAGES], "stages": stages, "pipelineValue": open_value,
        "moves": sorted(({"move": k, "count": v} for k, v in transitions.items()), key=lambda x: -x["count"])[:6],
        "sources": sources, "series": w.series("contacts", "created_at", "AND is_sample = 0"), "samples": w.one("SELECT COUNT(*) FROM contacts WHERE is_sample = 1"),
    }


def subscription(w):
    db = w.db
    s = billing.sub(db)
    plan = billing.PLANS[s["plan"]]
    cents = billing.price(s["plan"], s["interval"])
    mrr = cents // 12 if s["interval"] == "year" else cents
    paid, paid_prev = w.both("SELECT COALESCE(SUM(amount_cents), 0) FROM invoices WHERE status = 'paid' AND created_at >= {lo} AND created_at < {hi}")
    failed, failed_prev = w.both("SELECT COUNT(*) FROM invoices WHERE status = 'failed' AND created_at >= {lo} AND created_at < {hi}")
    issued, issued_prev = w.both("SELECT COALESCE(SUM(amount_cents), 0) FROM customer_invoices WHERE status = 'issued' AND created_at >= {lo} AND created_at < {hi}")
    n_issued, n_issued_prev = w.both("SELECT COUNT(*) FROM customer_invoices WHERE created_at >= {lo} AND created_at < {hi}")
    refunded, refunded_prev = w.both("SELECT COALESCE(SUM(amount_cents), 0) FROM customer_invoices WHERE status = 'refunded' AND created_at >= {lo} AND created_at < {hi}")
    usage = billing.usage(db)
    return {
        "plan": plan["name"], "status": s["status"], "interval": s["interval"], "mrrCents": mrr, "arrCents": mrr * 12,
        "periodEnds": day_label(s["period_end"]).split(",")[0], "cancelAtPeriodEnd": bool(s["cancel_at_period_end"]),
        "paid": _delta(paid, paid_prev), "failedPayments": _delta(failed, failed_prev),
        "issued": _delta(issued, issued_prev), "invoicesIssued": _delta(n_issued, n_issued_prev), "refunded": _delta(refunded, refunded_prev),
        "usage": [{"key": k, "used": v["used"], "limit": v["limit"], "pct": _pct(v["used"], v["limit"]) if v["limit"] else None} for k, v in usage.items()],
        "issuedSeries": [{**p, "value": round(p["value"] / 100)} for p in w.series_sum("customer_invoices", "created_at", "amount_cents", "AND status = 'issued'")],
    }


def campaigns(w):
    db = w.db
    def totals(lo, hi):
        r = db.execute("SELECT COUNT(*) AS sent, COUNT(opened_at) AS opened, COUNT(clicked_at) AS clicked, COUNT(unsubscribed_at) AS unsub FROM marketing_messages WHERE sent_at >= ? AND sent_at < ?", (lo, hi)).fetchone()
        return r
    cur, prev = totals(w.start, w.end), totals(w.prev_start, w.start)
    rows = []
    for c in db.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall():
        r = db.execute("SELECT COUNT(*) AS sent, COUNT(opened_at) AS opened, COUNT(clicked_at) AS clicked, COUNT(unsubscribed_at) AS unsub FROM marketing_messages WHERE campaign_id = ? AND sent_at >= ? AND sent_at < ?",
                       (c["id"], w.start, w.end)).fetchone()
        enrolled = db.execute("SELECT COUNT(*) FROM enrollments WHERE campaign_id = ?", (c["id"],)).fetchone()[0]
        if r["sent"] or c["status"] in ("running", "paused", "pending_approval"):
            rows.append({"id": c["id"], "name": c["name"], "status": c["status"], "recipients": enrolled, "sent": r["sent"],
                         "openRate": _pct(r["opened"], r["sent"]), "clickRate": _pct(r["clicked"], r["sent"]), "unsubscribed": r["unsub"]})
    rows.sort(key=lambda x: (x["clickRate"] is None, -(x["clickRate"] or 0), -x["sent"]))
    status = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM campaigns GROUP BY status")}
    return {
        "sent": _delta(cur["sent"], prev["sent"]),
        "openRate": _delta(_pct(cur["opened"], cur["sent"]), _pct(prev["opened"], prev["sent"]), points=True),
        "clickRate": _delta(_pct(cur["clicked"], cur["sent"]), _pct(prev["clicked"], prev["sent"]), points=True),
        "unsubscribeRate": _delta(_pct(cur["unsub"], cur["sent"]), _pct(prev["unsub"], prev["sent"]), points=True),
        "byStatus": status, "rows": rows[:8], "series": w.series("marketing_messages", "sent_at"),
        "simulated": True,       # opens, clicks and unsubscribes come from the marketing module's simulation
    }


def workflows(w):
    db = w.db
    done = ("completed", "failed", "cancelled", "rejected")
    def tally(lo, hi):
        rows = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM workflow_runs WHERE started_at >= ? AND started_at < ? GROUP BY status", (lo, hi))}
        legacy = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM tasks WHERE workflow_id IS NOT NULL AND started_at >= ? AND started_at < ? GROUP BY status", (lo, hi))}
        completed = rows.get("completed", 0) + legacy.get("Completed", 0)
        failed = rows.get("failed", 0) + legacy.get("Failed", 0)
        stopped = rows.get("cancelled", 0) + rows.get("rejected", 0) + legacy.get("Rejected", 0)
        waiting = rows.get("waiting", 0) + rows.get("queued", 0) + rows.get("running", 0) + legacy.get("Awaiting approval", 0) + legacy.get("In Progress", 0)
        return {"runs": sum(rows.values()) + sum(legacy.values()), "completed": completed, "failed": failed, "stopped": stopped, "waiting": waiting}
    cur, prev = tally(w.start, w.end), tally(w.prev_start, w.start)
    def rate(t):
        finished = t["completed"] + t["failed"] + t["stopped"]
        return _pct(t["completed"], finished)
    retries = w.one("SELECT COUNT(*) FROM workflow_run_steps WHERE state = 'retrying' AND started_at >= ? AND started_at < ?", w.start, w.end)
    durations = [max(0, (datetime.fromisoformat(r["finished_at"]) - datetime.fromisoformat(r["started_at"])).total_seconds()) for r in db.execute(
        "SELECT started_at, finished_at FROM workflow_runs WHERE status = 'completed' AND finished_at IS NOT NULL AND started_at >= ? AND started_at < ?", (w.start, w.end))]
    per = []
    for wf in db.execute("SELECT id, name, status FROM workflows ORDER BY CAST(SUBSTR(id, 4) AS INTEGER)").fetchall():
        r = {x["status"]: x["n"] for x in db.execute("SELECT status, COUNT(*) AS n FROM workflow_runs WHERE workflow_id = ? AND started_at >= ? AND started_at < ? GROUP BY status", (wf["id"], w.start, w.end))}
        t = {x["status"]: x["n"] for x in db.execute("SELECT status, COUNT(*) AS n FROM tasks WHERE workflow_id = ? AND started_at >= ? AND started_at < ? GROUP BY status", (wf["id"], w.start, w.end))}
        ok, bad = r.get("completed", 0) + t.get("Completed", 0), r.get("failed", 0) + t.get("Failed", 0)
        total = sum(r.values()) + sum(t.values())
        if total:
            per.append({"id": wf["id"], "name": wf["name"], "status": wf["status"], "runs": total, "completed": ok, "failed": bad, "successRate": _pct(ok, ok + bad + r.get("cancelled", 0) + r.get("rejected", 0) + t.get("Rejected", 0))})
    per.sort(key=lambda x: -x["runs"])
    failing = db.execute("SELECT name, COUNT(*) AS n FROM workflow_run_steps WHERE state = 'failed' AND kind = 'action' AND started_at >= ? AND started_at < ? GROUP BY name ORDER BY n DESC LIMIT 3", (w.start, w.end)).fetchall()

    # Agent tasks and approvals: the other half of "what did automation do"
    t_cur = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM tasks WHERE workflow_id IS NULL AND started_at >= ? AND started_at < ? GROUP BY status", (w.start, w.end))}
    t_prev = {r["status"]: r["n"] for r in db.execute("SELECT status, COUNT(*) AS n FROM tasks WHERE workflow_id IS NULL AND started_at >= ? AND started_at < ? GROUP BY status", (w.prev_start, w.start))}
    minutes = settings.get_all(db)["minutes_saved_per_task"]
    approvals = db.execute("SELECT status, requested_at, decided_at FROM approvals WHERE requested_at >= ? AND requested_at < ?", (w.start, w.end)).fetchall()
    decided = [a for a in approvals if a["decided_at"]]
    waits = [(datetime.fromisoformat(a["decided_at"]) - datetime.fromisoformat(a["requested_at"])).total_seconds() / 60 for a in decided]
    ok_runs = cur["completed"] + t_cur.get("Completed", 0)
    ok_prev = prev["completed"] + t_prev.get("Completed", 0)
    return {
        "runs": _delta(cur["runs"], prev["runs"]), "successRate": _delta(rate(cur), rate(prev), points=True),
        "completed": cur["completed"], "failed": _delta(cur["failed"], prev["failed"]), "stopped": cur["stopped"], "waiting": cur["waiting"],
        "retries": retries, "avgDurationSec": round(sum(durations) / len(durations)) if durations else None,
        "byWorkflow": per[:8], "failingSteps": [{"step": r["name"], "count": r["n"]} for r in failing],
        "completedSeries": w.series("workflow_runs", "started_at", "AND status = 'completed'"), "failedSeries": w.series("workflow_runs", "started_at", "AND status = 'failed'"),
        "tasks": {"total": _delta(sum(t_cur.values()), sum(t_prev.values())), "completed": t_cur.get("Completed", 0), "failed": t_cur.get("Failed", 0),
                  "awaiting": t_cur.get("Awaiting approval", 0), "rejected": t_cur.get("Rejected", 0)},
        "approvals": {"requested": len(approvals), "approved": sum(1 for a in decided if a["status"] == "approved"), "rejected": sum(1 for a in decided if a["status"] == "rejected"),
                      "pending": sum(1 for a in approvals if a["status"] == "pending"), "avgMinutes": round(sum(waits) / len(waits)) if waits else None},
        "hoursSaved": _delta(round(ok_runs * minutes / 60, 1), round(ok_prev * minutes / 60, 1)), "minutesPerTask": minutes,
    }


def inbox(w):
    db = w.db
    new_cur, new_prev = w.both("SELECT COUNT(*) FROM conversations WHERE created_at >= {lo} AND created_at < {hi}")
    res_cur, res_prev = w.both("SELECT COUNT(*) FROM conversations WHERE resolved_at >= {lo} AND resolved_at < {hi}")
    times = [(datetime.fromisoformat(r["first_response_at"]) - datetime.fromisoformat(r["created_at"])).total_seconds() / 60 for r in db.execute(
        "SELECT created_at, first_response_at FROM conversations WHERE first_response_at IS NOT NULL AND created_at >= ? AND created_at < ?", (w.start, w.end))]
    prev_times = [(datetime.fromisoformat(r["first_response_at"]) - datetime.fromisoformat(r["created_at"])).total_seconds() / 60 for r in db.execute(
        "SELECT created_at, first_response_at FROM conversations WHERE first_response_at IS NOT NULL AND created_at >= ? AND created_at < ?", (w.prev_start, w.start))]
    avg = lambda xs: round(sum(xs) / len(xs)) if xs else None   # noqa: E731
    by_channel = [{"label": r["channel"].title(), "count": r["n"]} for r in db.execute("SELECT channel, COUNT(*) AS n FROM conversations WHERE created_at >= ? AND created_at < ? GROUP BY channel ORDER BY n DESC", (w.start, w.end))]
    by_intent = [{"label": r["intent"].replace("_", " ").capitalize(), "count": r["n"]} for r in db.execute("SELECT intent, COUNT(*) AS n FROM conversations WHERE created_at >= ? AND created_at < ? GROUP BY intent ORDER BY n DESC LIMIT 6", (w.start, w.end))]
    return {"conversations": _delta(new_cur, new_prev), "resolved": _delta(res_cur, res_prev), "firstResponseMin": _delta(avg(times), avg(prev_times)),
            "openNow": w.one("SELECT COUNT(*) FROM conversations WHERE status != 'resolved'"), "urgentOpen": w.one("SELECT COUNT(*) FROM conversations WHERE status != 'resolved' AND priority IN ('urgent', 'high')"),
            "byChannel": by_channel, "byIntent": by_intent, "series": w.series("conversations", "created_at")}


def orders(w):
    """Orders saved by the Orders page. The example orders the page starts with are left out."""
    db = w.db
    def fetch(lo, hi):
        return db.execute("SELECT o.id, o.payment, o.source, o.campaign_id, substr(o.created_at, 1, 10) AS day, SUM(oi.qty * oi.price) AS total FROM orders o JOIN order_items oi ON oi.order_id = o.id "
                          "WHERE o.is_sample = 0 AND o.created_at >= ? AND o.created_at < ? GROUP BY o.id", (lo, hi)).fetchall()
    cur, prev = fetch(w.start, w.end), fetch(w.prev_start, w.start)
    paid = lambda rows: [r for r in rows if r["payment"] == "Paid"]   # noqa: E731
    total = lambda rows: round(sum(r["total"] for r in rows), 2)       # noqa: E731
    by_source = {}
    for r in paid(cur):
        by_source[r["source"]] = by_source.get(r["source"], 0) + r["total"]
    attributed = [r for r in paid(cur) if r["campaign_id"]]
    by_day = {}
    for r in paid(cur):
        by_day[r["day"]] = by_day.get(r["day"], 0) + r["total"]
    return {
        "revenue": _delta(round(total(paid(cur))), round(total(paid(prev)))), "orders": _delta(len(cur), len(prev)),
        "avgOrder": round(total(paid(cur)) / len(paid(cur))) if paid(cur) else None,
        "refunded": round(total([r for r in cur if r["payment"] == "Refunded"])), "pending": round(total([r for r in cur if r["payment"] == "Pending"])),
        "sources": [{"label": k, "value": round(v)} for k, v in sorted(by_source.items(), key=lambda x: -x[1])],
        "attributedRevenue": round(total(attributed)), "attributedOrders": len(attributed),
        "series": [{"date": d.isoformat(), "label": f"{d.strftime('%b')} {d.day}", "value": round(by_day.get(d.isoformat(), 0))} for d in w.day_list()],
        "samples": w.one("SELECT COUNT(*) FROM orders WHERE is_sample = 1"), "recorded": w.one("SELECT COUNT(*) FROM orders WHERE is_sample = 0"),
    }


def webinars(w):
    db = w.db
    reg_cur, reg_prev = w.both("SELECT COUNT(*) FROM webinar_registrants WHERE status IN ('registered', 'attended', 'no_show') AND registered_at >= {lo} AND registered_at < {hi}")
    def attendance(lo, hi):
        r = db.execute("SELECT COUNT(*) AS signed, SUM(r.status = 'attended') AS att FROM webinar_registrants r JOIN webinars w ON w.id = r.webinar_id "
                       "WHERE w.status = 'completed' AND w.start_at >= ? AND w.start_at < ? AND r.status IN ('attended', 'no_show')", (lo, hi)).fetchone()
        return _pct(r["att"] or 0, r["signed"])
    return {"registrations": _delta(reg_cur, reg_prev), "attendanceRate": _delta(attendance(w.start, w.end), attendance(w.prev_start, w.start), points=True),
            "held": w.one("SELECT COUNT(*) FROM webinars WHERE status = 'completed' AND start_at >= ? AND start_at < ?", w.start, w.end),
            "upcoming": w.one("SELECT COUNT(*) FROM webinars WHERE status IN ('scheduled', 'live')"), "series": w.series("webinar_registrants", "registered_at", "AND status != 'cancelled'")}


# --- insights ---------------------------------------------------------------------------------------

def insights(r):
    """Plain-language observations drawn only from the numbers above."""
    out = []
    L, S, C, W, I = r["leads"], r["subscription"], r["campaigns"], r["workflows"], r["inbox"]
    if L["newLeads"]["value"]:
        top = L["sources"][0] if L["sources"] else None
        out.append({"tone": "info", "text": f"{L['newLeads']['value']} new lead{'s' if L['newLeads']['value'] != 1 else ''} in the last {r['days']} days"
                    + (f", most from “{top['source']}” ({top['leads']})." if top else "."), "link": "/crm"})
    if L["conversionRate"]["value"] is not None and L["cohortSize"] >= 5 and L["conversionRate"]["value"] == 0:
        out.append({"tone": "warn", "text": f"None of the {L['cohortSize']} leads from this period have become customers yet.", "link": "/crm"})
    if L["won"]["value"]:
        out.append({"tone": "good", "text": f"{L['won']['value']} deal{'s' if L['won']['value'] != 1 else ''} won" + (f", on average {L['avgDaysToWin']:g} days after the lead was created." if L["avgDaysToWin"] is not None else "."), "link": "/crm"})
    if S["failedPayments"]["value"]:
        out.append({"tone": "bad", "text": f"{S['failedPayments']['value']} failed payment{'s' if S['failedPayments']['value'] != 1 else ''} on your Nexus subscription. Update the card to avoid losing paid limits.", "link": "/billing"})
    near = [u for u in S["usage"] if u["pct"] is not None and u["pct"] >= 80]
    if near:
        out.append({"tone": "warn", "text": "Close to a plan limit: " + ", ".join(f"{u['key']} ({u['used']}/{u['limit']})" for u in near) + ".", "link": "/billing"})
    if C["sent"]["value"] and C["unsubscribeRate"]["value"] and C["unsubscribeRate"]["value"] >= 2:
        out.append({"tone": "warn", "text": f"{C['unsubscribeRate']['value']}% of campaign emails led to an unsubscribe. Consider narrowing the audience.", "link": "/marketing"})
    if W["failed"]["value"]:
        step = W["failingSteps"][0] if W["failingSteps"] else None
        out.append({"tone": "bad", "text": f"{W['failed']['value']} automation run{'s' if W['failed']['value'] != 1 else ''} failed" + (f", most often at “{step['step']}”." if step else "."), "link": "/workflows?view=log"})
    elif W["runs"]["value"] and W["successRate"]["value"] is not None:
        out.append({"tone": "good", "text": f"{W['successRate']['value']:g}% of finished workflow runs succeeded.", "link": "/workflows?view=log"})
    if W["approvals"]["pending"]:
        out.append({"tone": "warn", "text": f"{W['approvals']['pending']} approval{'s are' if W['approvals']['pending'] != 1 else ' is'} still waiting for a decision.", "link": "/approvals"})
    if I["urgentOpen"]:
        out.append({"tone": "warn", "text": f"{I['urgentOpen']} high-priority conversation{'s' if I['urgentOpen'] != 1 else ''} still open in the Inbox.", "link": "/inbox"})
    return out[:7]


SECTIONS = (("leads", leads), ("subscription", subscription), ("campaigns", campaigns), ("workflows", workflows),
            ("inbox", inbox), ("webinars", webinars), ("orders", orders))


def report(db, days):
    w = Window(db, days)
    out = {"days": days, "generatedAt": w.end, "from": day_label(w.start).split(",")[0], "to": "today"}
    if hasattr(db, "clone"):
        # A remote database: the sections are independent, so ask for them side by side and wait for the slowest, not the sum.
        from concurrent.futures import ThreadPoolExecutor

        def run(item):
            name, fn = item
            try:
                conn = db.clone()
            except Exception:                      # no spare connection right now: the caller runs this one itself
                return name, None
            try:
                return name, fn(Window(conn, days))
            finally:
                conn.close()
        with ThreadPoolExecutor(max_workers=3) as pool:     # the request itself holds one connection; leave the rest for other requests
            done = dict(pool.map(run, SECTIONS))
        out.update({name: (value if value is not None else dict(SECTIONS)[name](w)) for name, value in done.items()})
    else:
        out.update({name: fn(w) for name, fn in SECTIONS})
    out["insights"] = insights(out)
    return out


def csv_rows(r):
    """A flat list of (section, metric, this period, previous period) for export."""
    def d(section, name, x, fmt=lambda v: v):
        return (section, name, "" if x["value"] is None else fmt(x["value"]), "" if x["previous"] is None else fmt(x["previous"]))
    O = r["orders"]
    L, S, C, W, I, V = r["leads"], r["subscription"], r["campaigns"], r["workflows"], r["inbox"], r["webinars"]
    cents = lambda v: round(v / 100, 2)   # noqa: E731
    return [
        d("Leads", "New leads", L["newLeads"]), d("Leads", "Deals won", L["won"]), d("Leads", "Deals lost", L["lost"]), d("Leads", "Lead to customer rate (%)", L["conversionRate"]),
        ("Leads", "Average days to win", L["avgDaysToWin"] if L["avgDaysToWin"] is not None else "", ""), ("Leads", "Open pipeline value (₹/yr)", L["pipelineValue"], ""),
        ("Subscription", "Plan", S["plan"], ""), ("Subscription", "MRR (₹)", cents(S["mrrCents"]), ""), ("Subscription", "ARR (₹)", cents(S["arrCents"]), ""),
        d("Subscription", "Nexus subscription payments (₹)", S["paid"], cents), d("Subscription", "Failed payments", S["failedPayments"]),
        d("Subscription", "Invoices you issued (₹)", S["issued"], cents), d("Subscription", "Invoices you issued (count)", S["invoicesIssued"]), d("Subscription", "Refunded (₹)", S["refunded"], cents),
        d("Campaigns", "Emails sent", C["sent"]), d("Campaigns", "Open rate (%, simulated)", C["openRate"]), d("Campaigns", "Click rate (%, simulated)", C["clickRate"]), d("Campaigns", "Unsubscribe rate (%, simulated)", C["unsubscribeRate"]),
        d("Workflows", "Runs", W["runs"]), d("Workflows", "Success rate (%)", W["successRate"]), d("Workflows", "Failed runs", W["failed"]),
        ("Workflows", "Retries", W["retries"], ""), d("Workflows", "Agent tasks", W["tasks"]["total"]), d("Workflows", "Hours saved (estimate)", W["hoursSaved"]),
        ("Approvals", "Requested", W["approvals"]["requested"], ""), ("Approvals", "Approved", W["approvals"]["approved"], ""), ("Approvals", "Rejected", W["approvals"]["rejected"], ""),
        d("Inbox", "New conversations", I["conversations"]), d("Inbox", "Resolved", I["resolved"]), d("Inbox", "First reply (minutes)", I["firstResponseMin"]),
        d("Orders", "Paid revenue (₹)", O["revenue"]), d("Orders", "Orders", O["orders"]), ("Orders", "Revenue from campaigns (₹)", O["attributedRevenue"], ""),
        ("Orders", "Refunded (₹)", O["refunded"], ""), ("Orders", "Pending payment (₹)", O["pending"], ""),
        d("Webinars", "Registrations", V["registrations"]), d("Webinars", "Attendance rate (%)", V["attendanceRate"]),
    ]
