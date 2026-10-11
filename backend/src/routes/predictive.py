"""Predictive analytics API: lead scores, churn risk, forecasts, and deterministic insights."""
from flask import Blueprint, abort, request

from .. import predictive
from ..db import get_db

predictive_bp = Blueprint("predictive", __name__, url_prefix="/api/predictive")

def _int_arg(name, default, lo, hi):
    value = request.args.get(name, default, type=int)
    if value is None or not lo <= value <= hi:
        abort(400, f"{name} must be between {lo} and {hi}.")
    return value


@predictive_bp.get("/overview")
def overview():
    return predictive.overview(get_db())


@predictive_bp.get("/leads")
def leads():
    return {"leads": predictive.lead_scores(get_db(), _int_arg("limit", 25, 1, 200))}


@predictive_bp.get("/churn")
def churn():
    return {"accounts": predictive.churn_risks(get_db(), _int_arg("limit", 25, 1, 200))}


@predictive_bp.get("/forecast")
def forecast():
    db = get_db()
    return {
        "sales": predictive.sales_forecast(db, _int_arg("days", 90, 30, 365)),
        "demand": predictive.demand_forecast(db, _int_arg("months", 3, 1, 12)),
    }


@predictive_bp.get("/anomalies")
def anomalies():
    return {"anomalies": predictive.anomalies(get_db(), _int_arg("window", 30, 7, 180))}


def _fallback(snapshot):
    hot = snapshot["hotLeads"]
    risk = snapshot["atRiskAccounts"]
    anomalies = snapshot["anomalies"]
    recommendations = []
    if hot:
        recommendations.append(f"Work the {len(hot)} highest-scoring leads first; the top lead scores {hot[0]['score']}.")
    if risk:
        high = [a for a in risk if a["band"] == "high"]
        recommendations.append(f"Reach out to {len(high) or len(risk)} at-risk accounts before renewal.")
    if anomalies:
        recommendations.append(f"Review the {len(anomalies)} unusual activity spikes flagged this period.")
    if not recommendations:
        recommendations.append("Add leads, priced accounts and order history to make these predictions sharper.")
    summary = (
        f"{len(hot)} prioritised leads, {len(risk)} accounts to watch and {len(anomalies)} anomalies were found. "
        "Scores are statistical estimates over the workspace's own records, not guarantees."
    )
    return {"summary": summary, "recommendations": recommendations[:4], "generatedBy": "Built-in predictive rules"}


@predictive_bp.post("/insights")
def insights():
    db = get_db()
    snapshot = {
        "hotLeads": [{"score": l["score"], "stage": l["stage"]} for l in predictive.lead_scores(db, 5)],
        "atRiskAccounts": [{"risk": c["risk"], "band": c["band"]} for c in predictive.churn_risks(db, 5)],
        "anomalies": [{"metric": a["metric"], "direction": a["direction"], "severity": a["severity"]}
                      for a in predictive.anomalies(db, 30)[:5]],
    }
    return _fallback(snapshot)
