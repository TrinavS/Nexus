"""Predictive analytics: lead scoring, churn risk, sales and demand forecasts, and anomaly detection.

Every model here is deterministic and dependency-free: small, explainable statistics over the workspace's
own records. The routes in routes/predictive.py expose these functions, and the tests in
tests/test_predictive.py exercise them directly.
"""
import math
from collections import defaultdict
from datetime import datetime, timedelta

from .timefmt import ago


# ---------------------------------------------------------------------------
# Statistical helpers (pure functions; unit-tested directly)
# ---------------------------------------------------------------------------

def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def median(xs):
    xs = sorted(xs)
    n = len(xs)
    if not n:
        return 0.0
    m = n // 2
    return float(xs[m]) if n % 2 else (xs[m - 1] + xs[m]) / 2.0


def stdev(xs):
    xs = list(xs)
    if len(xs) < 2:
        return 0.0
    mu = mean(xs)
    return math.sqrt(sum((x - mu) ** 2 for x in xs) / len(xs))


def mad(xs):
    xs = list(xs)
    if not xs:
        return 0.0
    med = median(xs)
    return median([abs(x - med) for x in xs])


def zscore(value, mu, sd):
    return 0.0 if sd == 0 else (value - mu) / sd


def robust_z(value, xs):
    """Median/MAD z-score, falling back to the classic z-score when the MAD is zero.

    Returns (z, centre) where centre is the robust median used as the expected value.
    """
    med = median(xs)
    spread = mad(xs)
    if spread:
        return 0.6745 * (value - med) / spread, med
    return zscore(value, mean(xs), stdev(xs)), med


def iqr_bounds(xs, k=1.5):
    """Tukey fences, or None when there are too few points to be meaningful."""
    xs = sorted(xs)
    n = len(xs)
    if n < 4:
        return None
    q1 = median(xs[: n // 2])
    q3 = median(xs[(n + 1) // 2:])
    iqr = q3 - q1
    return q1 - k * iqr, q3 + k * iqr


def moving_average(xs, window=3):
    xs = list(xs)
    out = []
    for i in range(len(xs)):
        lo = max(0, i - window + 1)
        out.append(mean(xs[lo:i + 1]))
    return out


def linear_trend(ys):
    """Least-squares (slope, intercept) over x = 0..n-1."""
    ys = list(ys)
    n = len(ys)
    if n < 2:
        return 0.0, (ys[0] if ys else 0.0)
    xs = list(range(n))
    mx, my = mean(xs), mean(ys)
    denom = sum((x - mx) ** 2 for x in xs)
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom if denom else 0.0
    return slope, my - slope * mx


def clamp(value, lo=0.0, hi=1.0):
    return max(lo, min(hi, value))


def safe_div(a, b):
    return a / b if b else 0.0


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _parse(iso):
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


def _days_since(iso, now=None):
    dt = _parse(iso)
    if dt is None:
        return None
    return max(0.0, ((now or datetime.now()) - dt).total_seconds() / 86400.0)


def _day_keys(days):
    today = datetime.now().date()
    return [(today - timedelta(days=days - 1 - i)).isoformat() for i in range(days)]


def _month_keys(months):
    now = datetime.now().replace(day=1)
    keys = []
    for i in range(months - 1, -1, -1):
        y, m = now.year, now.month - i
        while m <= 0:
            m += 12
            y -= 1
        keys.append(f"{y:04d}-{m:02d}")
    return keys


def _future_month_keys(months):
    now = datetime.now()
    y, m = now.year, now.month
    keys = []
    for _ in range(months):
        m += 1
        if m > 12:
            m, y = 1, y + 1
        keys.append(f"{y:04d}-{m:02d}")
    return keys


def _month_label(key):
    return datetime.strptime(key, "%Y-%m").strftime("%b %Y")


# ---------------------------------------------------------------------------
# Lead scoring
# ---------------------------------------------------------------------------

LEAD_STAGES = ("New lead", "Qualified", "Demo scheduled", "Proposal sent", "Negotiation")
STAGE_WIN_PROB = {"New lead": 0.05, "Qualified": 0.15, "Demo scheduled": 0.30, "Proposal sent": 0.50, "Negotiation": 0.70}
SOURCE_QUALITY = {
    "Referral": 1.0, "Webinar": 0.8, "Demo": 0.8, "Inbound": 0.7, "Website": 0.7,
    "Workflow inquiry": 0.7, "Sample data": 0.5, "Manual": 0.4, "Import": 0.3,
}
_LEAD_WEIGHTS = {"Pipeline stage": 35, "Plan value": 15, "Engagement": 20, "Contact recency": 15, "Lead source": 10, "Activity history": 5}


def _lead_action(stage):
    return {
        "New lead": "Qualify and schedule an intro call",
        "Qualified": "Book a product demo",
        "Demo scheduled": "Confirm the demo and send an agenda",
        "Proposal sent": "Follow up on the proposal and offer a call",
        "Negotiation": "Send a tailored contract and agree next steps",
    }.get(stage, "Keep nurturing")


def lead_scores(db, limit=25):
    """Score every open-stage lead 0-100 from stored engagement, recency, source and stage signals."""
    rows = db.execute(
        f"SELECT * FROM contacts WHERE stage IN ({','.join('?' * len(LEAD_STAGES))}) ORDER BY id",
        LEAD_STAGES,
    ).fetchall()
    ids = [r["id"] for r in rows]
    if not ids:
        return []
    ph = ",".join("?" * len(ids))

    messages = defaultdict(lambda: {"opened": 0, "clicked": 0})
    for m in db.execute(f"SELECT contact_id, opened_at, clicked_at FROM marketing_messages WHERE contact_id IN ({ph})", ids):
        entry = messages[m["contact_id"]]
        entry["opened"] += 1 if m["opened_at"] else 0
        entry["clicked"] += 1 if m["clicked_at"] else 0

    activities = defaultdict(int)
    for a in db.execute(f"SELECT contact_id, COUNT(*) AS n FROM crm_activities WHERE contact_id IN ({ph}) GROUP BY contact_id", ids):
        activities[a["contact_id"]] = a["n"]

    max_prob = max(STAGE_WIN_PROB.values())
    results = []
    for r in rows:
        m = messages[r["id"]]
        since = _days_since(r["last_contacted_at"])
        components = {
            "Pipeline stage": safe_div(STAGE_WIN_PROB.get(r["stage"], 0.0), max_prob),
            "Plan value": 1.0 if (r["annual_price"] or 0) > 0 else (0.4 if r["plan"] else 0.0),
            "Engagement": clamp((m["opened"] * 0.6 + m["clicked"] * 1.6 + (1.2 if r["active_conversation"] else 0.0)) / 4.0),
            "Contact recency": 0.85 if r["active_conversation"] else (clamp(1.0 - since / 30.0) if since is not None else 0.0),
            "Lead source": SOURCE_QUALITY.get(r["source"], 0.5),
            "Activity history": clamp(activities[r["id"]] / 6.0),
        }
        score = round(sum(_LEAD_WEIGHTS[k] * v for k, v in components.items()))
        drivers = sorted(
            ({"label": k, "points": round(_LEAD_WEIGHTS[k] * (v - 0.5))} for k, v in components.items()),
            key=lambda d: abs(d["points"]), reverse=True,
        )[:3]
        results.append({
            "id": r["id"], "name": r["name"], "company": r["company"], "stage": r["stage"],
            "plan": r["plan"], "annualPrice": r["annual_price"], "owner": r["owner"], "source": r["source"],
            "lastContacted": ago(r["last_contacted_at"]) if r["last_contacted_at"] else "Never",
            "score": score, "grade": "A" if score >= 75 else "B" if score >= 50 else "C",
            "drivers": drivers, "action": _lead_action(r["stage"]),
        })
    results.sort(key=lambda c: c["score"], reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# Churn risk
# ---------------------------------------------------------------------------

CHURN_STAGES = ("Proposal sent", "Negotiation", "Customer")
_CHURN_WEIGHTS = {"No recent contact": 35, "Negative sentiment": 20, "Marketing opt-out": 15, "Refund history": 15, "Stalled deal": 15}


def _churn_action(drivers):
    label = drivers[0]["label"] if drivers else ""
    return {
        "No recent contact": "Schedule a check-in with the account owner",
        "Negative sentiment": "Escalate to support and review the conversation",
        "Marketing opt-out": "Reach out personally, outside marketing email",
        "Refund history": "Review billing and confirm the account is healthy",
        "Stalled deal": "Re-engage with one concrete next step",
    }.get(label, "Review the account and confirm the next step")


def churn_risks(db, limit=25):
    """Risk 0-100 that a committed (priced) account quietly lapses."""
    rows = db.execute(
        f"SELECT * FROM contacts WHERE annual_price > 0 AND stage IN ({','.join('?' * len(CHURN_STAGES))})",
        CHURN_STAGES,
    ).fetchall()
    ids = [r["id"] for r in rows]
    if not ids:
        return []
    ph = ",".join("?" * len(ids))

    convos = defaultdict(lambda: {"total": 0, "negative": 0})
    for c in db.execute(f"SELECT contact_id, sentiment FROM conversations WHERE contact_id IN ({ph})", ids):
        entry = convos[c["contact_id"]]
        entry["total"] += 1
        entry["negative"] += 1 if c["sentiment"] == "negative" else 0

    refunds = defaultdict(int)
    for inv in db.execute(f"SELECT contact_id, status FROM customer_invoices WHERE contact_id IN ({ph})", ids):
        if inv["status"] == "refunded":
            refunds[inv["contact_id"]] += 1

    last_activity = {}
    for a in db.execute(f"SELECT contact_id, MAX(created_at) AS mx FROM crm_activities WHERE contact_id IN ({ph}) GROUP BY contact_id", ids):
        last_activity[a["contact_id"]] = a["mx"]

    results = []
    for r in rows:
        since = _days_since(r["last_contacted_at"] or r["updated_at"])
        cv = convos[r["id"]]
        last = _days_since(last_activity.get(r["id"]))
        components = {
            "No recent contact": clamp(since / 60.0) if since is not None else 1.0,
            "Negative sentiment": clamp(safe_div(cv["negative"], cv["total"]) * 1.5) if cv["total"] else 0.0,
            "Marketing opt-out": 1.0 if r["marketing_opt_out"] else 0.0,
            "Refund history": clamp(refunds[r["id"]]),
            "Stalled deal": 1.0 if last is None or last > 30 else 0.0,
        }
        risk = round(sum(_CHURN_WEIGHTS[k] * v for k, v in components.items()))
        drivers = sorted(
            ({"label": k, "points": round(_CHURN_WEIGHTS[k] * v)} for k, v in components.items()),
            key=lambda d: d["points"], reverse=True,
        )
        drivers = [d for d in drivers if d["points"] > 0][:3] or [drivers[0]]
        results.append({
            "id": r["id"], "name": r["name"], "company": r["company"], "stage": r["stage"],
            "plan": r["plan"], "annualPrice": r["annual_price"], "owner": r["owner"],
            "lastContacted": ago(r["last_contacted_at"]) if r["last_contacted_at"] else "Never",
            "risk": risk, "band": "high" if risk >= 60 else "medium" if risk >= 35 else "low",
            "drivers": drivers, "action": _churn_action(drivers),
        })
    results.sort(key=lambda c: c["risk"], reverse=True)
    return results[:limit]


# ---------------------------------------------------------------------------
# Sales forecast
# ---------------------------------------------------------------------------

_CLOSE_WINDOW = {"New lead": 90, "Qualified": 60, "Demo scheduled": 45, "Proposal sent": 30, "Negotiation": 15}


def _invoice_monthly(db, months):
    keys = _month_keys(months)
    totals = {k: 0.0 for k in keys}
    for row in db.execute("SELECT created_at, amount_cents FROM customer_invoices WHERE status = 'issued'"):
        key = (row["created_at"] or "")[:7]
        if key in totals:
            totals[key] += row["amount_cents"] / 100.0
    return [{"month": _month_label(k), "revenue": round(totals[k], 2)} for k in keys]


def sales_forecast(db, days=90):
    """Blend the weighted sales pipeline with the workspace's revenue run-rate into 30/60/90-day totals."""
    open_rows = db.execute(
        f"SELECT * FROM contacts WHERE stage IN ({','.join('?' * len(LEAD_STAGES))})", LEAD_STAGES).fetchall()
    priced = [r["annual_price"] for r in open_rows if (r["annual_price"] or 0) > 0]
    avg_deal = mean(priced) or 2500.0

    by_stage = {s: {"stage": s, "count": 0, "value": 0.0, "weighted": 0.0} for s in LEAD_STAGES}
    weighted_pipeline = 0.0
    bucket_weighted = {30: 0.0, 60: 0.0, 90: 0.0}
    for r in open_rows:
        value = (r["annual_price"] or 0) or avg_deal
        expected = value * STAGE_WIN_PROB.get(r["stage"], 0.0)
        weighted_pipeline += expected
        stage = by_stage[r["stage"]]
        stage["count"] += 1
        stage["value"] += value
        stage["weighted"] += expected
        window = _CLOSE_WINDOW.get(r["stage"], days)
        for k in (30, 60, 90):
            if window <= k:
                bucket_weighted[k] += expected

    cutoff = (datetime.now() - timedelta(days=90)).isoformat(timespec="seconds")
    run = db.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) AS s FROM customer_invoices WHERE status = 'issued' AND created_at >= ?",
        (cutoff,),
    ).fetchone()
    run_rate_monthly = (run["s"] / 100.0) / 3.0

    monthly = _invoice_monthly(db, 6)
    slope, _ = linear_trend([m["revenue"] for m in monthly])

    buckets = []
    for k in (30, 60, 90):
        months = k / 30.0
        base = max(0.0, run_rate_monthly * months + slope * 0.5 * months)
        expected = base + bucket_weighted[k]
        buckets.append({
            "label": f"Next {k} days", "days": k,
            "expected": round(expected), "low": round(expected * 0.75), "high": round(expected * 1.25),
            "baseline": round(base), "fromPipeline": round(bucket_weighted[k]),   # what the expected figure is made of
        })

    customers = db.execute("SELECT COUNT(*) AS n FROM contacts WHERE stage = 'Customer'").fetchone()["n"]
    return {
        "horizonDays": days,
        "buckets": buckets,
        "weightedPipeline": round(weighted_pipeline),
        "averageDealValue": round(avg_deal),
        "runRateMonthly": round(run_rate_monthly),
        "monthlyHistory": monthly,
        "pipelineByStage": [by_stage[s] for s in LEAD_STAGES],
        "customers": customers,
        "assumptions": [
            "Pipeline is weighted by calibrated stage win probabilities (5% to 70%).",
            "Run-rate is issued customer invoices over the trailing 90 days.",
            "Expected deals are counted in the period their stage typically closes.",
            "Low and high bands are +/-25% around the expected figure.",
        ],
    }


# ---------------------------------------------------------------------------
# Demand forecast
# ---------------------------------------------------------------------------

def demand_forecast(db, months=3, history=12):
    """Forecast unit demand per product from order history (moving average + damped trend)."""
    products = db.execute("SELECT * FROM store_products ORDER BY sku").fetchall()
    mkeys = _month_keys(history)
    units = {p["sku"]: {k: 0 for k in mkeys} for p in products}
    for row in db.execute("SELECT oi.sku AS sku, oi.qty AS qty, o.created_at AS created_at "
                          "FROM order_items oi JOIN orders o ON o.id = oi.order_id"):
        key = (row["created_at"] or "")[:7]
        if row["sku"] in units and key in units[row["sku"]]:
            units[row["sku"]][key] += row["qty"]

    future_keys = _future_month_keys(months)
    total_forecast = [0.0] * months
    rows = []
    for p in products:
        series = [units[p["sku"]][k] for k in mkeys]
        level = mean(series[-3:]) if series else 0.0
        slope, _ = linear_trend(series)
        fc = [max(0.0, round(level + slope * (i + 1) * 0.5, 1)) for i in range(months)]
        for i, v in enumerate(fc):
            total_forecast[i] += v
        stock = p["stock"] or 0
        daily = level / 30.0
        days_cover = round(safe_div(stock, daily)) if daily else None
        reorder_point = round(level * 1.5, 1)          # one month of lead time plus 50% safety stock
        risk = "high" if (days_cover is not None and days_cover < 15) or fc[0] > stock else \
            "medium" if stock < reorder_point else "low"
        rows.append({
            "sku": p["sku"], "name": p["name"], "category": p["category"], "price": p["price"], "stock": stock,
            "avgMonthly": round(level, 1), "forecast": [round(v, 1) for v in fc],
            "reorderPoint": reorder_point, "daysOfCover": days_cover, "risk": risk,
            "history": series,
        })
    rows.sort(key=lambda r: {"high": 0, "medium": 1, "low": 2}[r["risk"]])
    return {
        "months": [{"month": _month_label(k), "units": round(total_forecast[i], 1)} for i, k in enumerate(future_keys)],
        "products": rows,
        "totalForecast": round(sum(total_forecast), 1),
        "hasHistory": any(any(v for v in r["history"]) for r in rows),
        "assumptions": [
            "Per-product demand is a 3-month moving average plus a damped linear trend.",
            "Days of cover = on-hand stock / average daily demand.",
            "Reorder point assumes one month of lead time plus 50% safety stock.",
        ],
    }


# ---------------------------------------------------------------------------
# Anomaly detection
# ---------------------------------------------------------------------------

_COUNT_METRICS = (
    ("Orders", "orders", "created_at"),
    ("Customer invoices", "customer_invoices", "created_at"),
    ("Audit events", "audit_log", "ts"),
    ("Tasks started", "tasks", "started_at"),
    ("Marketing emails", "marketing_messages", "sent_at"),
    ("New conversations", "conversations", "created_at"),
)


def _flag_series(label, keys, series):
    flags = []
    if sum(1 for v in series if v) < 4:
        return flags
    bounds = iqr_bounds(series)
    for day, value in zip(keys, series):
        z, centre = robust_z(value, series)
        by_z = abs(z) >= 2.5
        by_fence = bounds is not None and value > 0 and (value < bounds[0] or value > bounds[1])
        if (by_z or by_fence) and value != centre:
            flags.append({
                "metric": label, "date": day,
                "observed": int(value) if float(value).is_integer() else round(value, 2),
                "expected": round(centre, 1), "z": round(z, 2),
                "direction": "spike" if value > centre else "drop",
                "severity": "high" if abs(z) >= 3.5 else "medium",
            })
    return flags


def anomalies(db, window=30):
    """Flag unusual daily activity across the workspace using robust z-scores and IQR fences."""
    keys = _day_keys(window)
    index = {k: i for i, k in enumerate(keys)}
    found = []
    for label, table, column in _COUNT_METRICS:
        series = [0.0] * window
        for r in db.execute(f"SELECT {column} AS t FROM {table} WHERE {column} >= ?", (keys[0],)):
            day = (r["t"] or "")[:10]
            if day in index:
                series[index[day]] += 1
        found.extend(_flag_series(label, keys, series))

    revenue = [0.0] * window
    for r in db.execute("SELECT o.created_at AS t, oi.qty AS qty, oi.price AS price "
                        "FROM order_items oi JOIN orders o ON o.id = oi.order_id WHERE o.created_at >= ?", (keys[0],)):
        day = (r["t"] or "")[:10]
        if day in index:
            revenue[index[day]] += r["qty"] * r["price"]
    found.extend(_flag_series("Order revenue", keys, revenue))

    found.sort(key=lambda a: abs(a["z"]), reverse=True)
    return found


# ---------------------------------------------------------------------------
# Headline summary
# ---------------------------------------------------------------------------

def overview(db):
    leads = lead_scores(db, 500)
    accounts = churn_risks(db, 500)
    found = anomalies(db, 30)
    return {
        "leads": {
            "count": len(leads),
            "average": round(mean([l["score"] for l in leads])) if leads else 0,
            "hot": sum(1 for l in leads if l["grade"] == "A"),
        },
        "churn": {
            "count": len(accounts),
            "average": round(mean([c["risk"] for c in accounts])) if accounts else 0,
            "high": sum(1 for c in accounts if c["band"] == "high"),
        },
        "anomalies": {"count": len(found), "high": sum(1 for a in found if a["severity"] == "high")},
    }
