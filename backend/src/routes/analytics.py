import csv
import io

from flask import Blueprint, Response, abort, request

from .. import analytics, trajectory
from ..db import get_db

from ..ai import llm
from ..ai.ollama import OllamaError

analytics_bp = Blueprint("analytics", __name__, url_prefix="/api/analytics")

_FIELDS = {
    "revenue": "paid order revenue",
    "mrr": "monthly recurring revenue",
    "arr": "annual recurring revenue",
    "churnRate": "CRM account churn rate",
    "churnedCustomers": "lost customers",
    "campaigns": "marketing campaigns",
    "attributedOrders": "campaign-attributed orders",
    "emailsSent": "marketing emails sent",
    "emailOpenRate": "email open rate",
    "emailClickRate": "email click rate",
    "customers": "CRM customers",
    "pipelineValue": "sales pipeline value",
    "registrations": "webinar registrations",
    "attended": "webinar attendees",
    "attendanceRate": "webinar attendance rate",
    "averageLtv": "average realized customer lifetime value",
    "repeatCustomerRate": "repeat customer rate",
}

_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "recommendations": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "recommendations"],
}


def _fallback(metrics):
    revenue = metrics.get("revenue", 0)
    customers = metrics.get("customers", 0)
    campaigns = metrics.get("campaigns", 0)
    recommendations = []
    if campaigns and not metrics.get("attributedOrders", 0):
        recommendations.append("Add campaign attribution to checkout orders so campaign activity can be tied to purchases.")
    if metrics.get("churnedCustomers", 0):
        recommendations.append("Review CRM accounts marked Lost and follow up on accounts with recent recurring revenue.")
    if customers and metrics.get("repeatCustomerRate", 0) < 25:
        recommendations.append("Build a post-purchase retention sequence and compare repeat purchase rates over time.")
    if metrics.get("emailsSent", 0) and metrics.get("emailOpenRate", 0) < 25:
        recommendations.append("Test campaign subject lines and audience segments to improve email opens.")
    if metrics.get("registrations", 0) and metrics.get("attendanceRate", 0) < 50:
        recommendations.append("Review reminder timing and follow-up for webinar registrants who did not attend.")
    if not recommendations:
        recommendations.append("Keep tracking paid orders, CRM plan changes and campaign attribution to strengthen trend comparisons.")
    summary = (
        "Recorded paid order revenue is USD " + format(revenue, ",.2f") +
        ". The workspace has " + str(int(customers)) + " CRM customers and " +
        str(int(campaigns)) + " marketing campaigns."
    )
    return {"summary": summary, "recommendations": recommendations[:5], "generatedBy": "Built-in analytics rules"}


@analytics_bp.post("/report")
def report():
    body = request.get_json(silent=True) or {}
    raw = body.get("metrics")
    if not isinstance(raw, dict):
        abort(400, "Send an aggregate metrics object.")

    metrics = {}
    for key in _FIELDS:
        value = raw.get(key, 0)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or abs(value) > 1_000_000_000_000:
            abort(400, f"Metric {key} must be a finite number within the supported range.")
        metrics[key] = float(value)
    if any(value != value or abs(value) == float("inf") for value in metrics.values()):
        abort(400, "Metrics must contain finite numbers.")

    fallback = _fallback(metrics)
    snapshot = {label: round(metrics[key], 2) for key, label in _FIELDS.items()}
    try:
        result = llm.chat_json([
            {
                "role": "system",
                "content": (
                    "You are a business intelligence analyst. Use only the aggregate numeric metrics supplied. "
                    "Do not claim causation or invent missing data. State limitations when a metric is a proxy. "
                    "Return one concise executive summary and 2 to 4 specific, practical recommendations. "
                    "Do not include personal data."
                ),
            },
            {"role": "user", "content": str(snapshot)},
        ], _SCHEMA)
        summary = " ".join(str(result.get("summary") or "").split())
        raw_recommendations = result.get("recommendations")
        if not isinstance(raw_recommendations, list):
            raise OllamaError("The report recommendations were not a list.")
        recommendations = [
            " ".join(item.split()) for item in raw_recommendations
            if isinstance(item, str) and str(item).strip()
        ][:4]
        if not summary or len(summary) > 700 or not recommendations or any(len(item) > 300 for item in recommendations):
            raise OllamaError("The report output was incomplete.")
        return {"summary": summary, "recommendations": recommendations, "generatedBy": llm.model_name()}
    except (OllamaError, AttributeError, TypeError, ValueError):
        return fallback


def _days():
    raw = request.args.get("days", "30")
    days = int(raw) if raw.isdigit() else 0
    if days not in analytics.PERIODS:
        abort(400, f"days must be one of: {', '.join(map(str, analytics.PERIODS))}.")
    return days


@analytics_bp.get("/overview")
def overview():
    """Cross-module performance for the last 7, 30 or 90 days, each compared with the period before."""
    return analytics.report(get_db(), _days())


@analytics_bp.get("/export")
def export():
    r = analytics.report(get_db(), _days())
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["section", "metric", f"last {r['days']} days", "previous period"])
    for row in analytics.csv_rows(r):
        w.writerow([("'" + c) if isinstance(c, str) and c and c[0] in "=+-@" else c for c in row])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="nexus-analytics-{r["days"]}d.csv"'})


@analytics_bp.get("/trajectory")
def revenue_pipeline_trajectory():
    """Month-by-month revenue and open-pipeline value, plus the existing forecast for the next 90 days."""
    raw = request.args.get("months", "6")
    if raw not in map(str, trajectory.MONTH_CHOICES):
        abort(400, f"months must be one of: {', '.join(map(str, trajectory.MONTH_CHOICES))}.")
    return trajectory.trajectory(get_db(), int(raw))
