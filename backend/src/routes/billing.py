import json
from datetime import datetime

from flask import Blueprint, abort, current_app, request

from .. import billing
from ..db import get_db
from ..timefmt import day_label, now_iso

billing_bp = Blueprint("billing", __name__, url_prefix="/api/billing")


def _run(fn, *args):
    try:
        return fn(*args)
    except billing.BillingError as e:
        billing.fail(e.status, str(e))


def _body():
    return request.get_json(silent=True) or {}


def _invoice(r, with_lines=False):
    out = {
        "number": r["number"], "date": day_label(r["created_at"]).split(",")[0], "status": r["status"],
        "plan": billing.PLANS[r["plan"]]["name"], "interval": r["interval"], "amountCents": r["amount_cents"],
        "period": billing._period_label(r["period_start"], r["period_end"]), "failureReason": r["failure_reason"],
        "description": json.loads(r["lines_json"])[0]["description"],
    }
    if with_lines:
        out["lines"] = json.loads(r["lines_json"])
        out["paidAt"] = day_label(r["paid_at"]) if r["paid_at"] else None
    return out


@billing_bp.get("/plans")
def plans():
    return {"plans": [{"id": k, **{f: v[f] for f in ("name", "tagline", "price", "limits", "features")}} for k, v in billing.PLANS.items()
                      if k in billing.ORDER], "trialDays": billing.TRIAL_DAYS, "graceDays": billing.GRACE_DAYS}


@billing_bp.get("/test-cards")
def test_cards():
    return {"cards": [{"id": k, **v} for k, v in billing.TEST_CARDS.items()]}


@billing_bp.get("")
def get_billing():
    return billing.state(get_db())


@billing_bp.post("/preview")
def preview():
    b = _body()
    db = get_db()
    billing.process_due(db)
    d = _run(billing.decide_change, db, b.get("plan"), b.get("interval", "month"))
    return {k: d[k] for k in ("kind", "amount", "lines", "message")} | {"needsCard": (d["amount"] > 0 or d["kind"] == "trial") and billing.payment_method(billing.sub(db)) is None}


@billing_bp.post("/subscribe")
def subscribe():
    b = _body()
    db = get_db()
    billing.process_due(db)
    d = _run(billing.apply_change, db, b.get("plan"), b.get("interval", "month"))
    return {"message": d["message"], "billing": billing.state(db)}


@billing_bp.post("/resume")
def resume():
    db = get_db()
    s = billing.sub(db)
    d = _run(billing.apply_change, db, s["plan"], s["interval"])
    return {"message": d["message"], "billing": billing.state(db)}


@billing_bp.post("/payment-method")
def payment_method():
    db = get_db()
    billing.process_due(db)
    paid, failure = _run(billing.set_payment_method, db, _body().get("cardId"))
    message = "Payment method saved."
    if paid:
        message += f" {paid} outstanding invoice{'s' if paid != 1 else ''} paid."
    if failure:
        message += f" Retrying the failed payment didn't work: {failure}"
    return {"message": message, "billing": billing.state(db)}


@billing_bp.post("/retry-payment")
def retry_payment():
    db = get_db()
    paid, failure = billing.retry_failed_payments(db)
    if failure:
        billing.fail(402, f"The payment failed again: {failure}")
    return {"message": f"{paid} invoice{'s' if paid != 1 else ''} paid." if paid else "Nothing to pay.", "billing": billing.state(db)}


@billing_bp.get("/invoices")
def invoices():
    rows = get_db().execute("SELECT * FROM invoices ORDER BY id DESC").fetchall()
    return {"invoices": [_invoice(r) for r in rows]}


@billing_bp.get("/customer-invoices")
def customer_invoices():
    """Invoices this workspace has issued to its own customers (created by hand or by the assistant)."""
    db = get_db()
    rows = db.execute("SELECT * FROM customer_invoices ORDER BY id DESC LIMIT 100").fetchall()
    return {"invoices": [{"number": r["number"], "customer": r["customer"], "amountCents": r["amount_cents"], "status": r["status"], "createdBy": r["created_by"],
                          "created": day_label(r["created_at"]), "taskId": r["task_id"], "contactId": r["contact_id"]} for r in rows],
            "totalCents": sum(r["amount_cents"] for r in rows if r["status"] == "issued")}


@billing_bp.get("/invoices/<number>")
def invoice(number):
    row = get_db().execute("SELECT * FROM invoices WHERE number = ?", (number,)).fetchone()
    if row is None:
        abort(404, "Invoice not found")
    return _invoice(row, with_lines=True)


@billing_bp.post("/simulate/renewal")
def simulate_renewal():
    """Test clock: end the current period right now, so the renewal (or trial end) happens immediately."""
    if not current_app.config["BILLING_SIMULATE"]:
        abort(404, "Not found")
    db = get_db()
    before = billing.sub(db)["status"]
    billing._set(db, period_end=now_iso())
    billing.process_due(db)
    return {"message": "Trial ended." if before == "trialing" else "Billing period renewed.", "billing": billing.state(db)}
