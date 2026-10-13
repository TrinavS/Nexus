"""Subscription billing for the workspace: plans, trials, proration, renewals, invoices, usage limits.

Payments are simulated (Stripe test mode). The server only ever sees a *test card id*, never a card number.
One subscription row per workspace; it is the natural thing to hang off a company once companies exist.
"""
import json
from datetime import datetime, timedelta

from flask import abort, current_app
from werkzeug.exceptions import HTTPException

from . import audit
from .dbutil import scalars
from .timefmt import day_label, now_iso

PLANS = {
    "free": {
        "name": "Free", "tagline": "Try Nexus with a small workload",
        "price": {"month": 0, "year": 0},
        "limits": {"tasks": 50, "workflows": 2, "contacts": 50, "emails": 100, "webinars": 1, "webinar_attendees": 25},
        "features": ["All agents and connectors", "Human approvals and audit log", "Community support"],
    },
    "pro": {
        "name": "Pro", "tagline": "For teams automating daily work",
        "price": {"month": 4900, "year": 49000},          # cents; the yearly price is two months free
        "limits": {"tasks": 1000, "workflows": 10, "contacts": 1000, "emails": 5000, "webinars": 10, "webinar_attendees": 500},
        "features": ["Everything in Free", "Marketing automation", "Webinars with registration pages", "Webhook triggers", "CSV audit export", "Email support"],
    },
    "business": {
        "name": "Business", "tagline": "For high-volume operations",
        "price": {"month": 19900, "year": 199000},
        "limits": {"tasks": 10000, "workflows": None, "contacts": None, "emails": 50000, "webinars": None, "webinar_attendees": 5000},   # None = unlimited
        "features": ["Everything in Pro", "Unlimited workflows and contacts", "Priority support"],
    },
}
ORDER = ("free", "pro", "business")
INTERVAL_DAYS = {"month": 30, "year": 365}
TRIAL_DAYS = 14
GRACE_DAYS = 7           # how long a failed payment keeps paid limits before the workspace falls back to Free
RENEWAL_LOOP_CAP = 12

TEST_CARDS = {
    "visa_ok": {"label": "Visa ending 4242", "brand": "Visa", "last4": "4242", "outcome": "ok", "hint": "Payments succeed"},
    "mc_ok": {"label": "Mastercard ending 4444", "brand": "Mastercard", "last4": "4444", "outcome": "ok", "hint": "Payments succeed"},
    "declined": {"label": "Visa ending 0002", "brand": "Visa", "last4": "0002", "outcome": "declined", "hint": "Always declined"},
    "insufficient": {"label": "Visa ending 9995", "brand": "Visa", "last4": "9995", "outcome": "insufficient_funds", "hint": "Insufficient funds"},
}
_FAILURES = {"declined": "Your card was declined.", "insufficient_funds": "Your card has insufficient funds."}


class PaymentRequired(HTTPException):
    """402: werkzeug has no built-in class for it, so abort(402) would raise a LookupError."""
    code = 402
    description = "Payment required."


def fail(status, message):
    """Abort the request with a JSON error; 402 included."""
    if status == 402:
        raise PaymentRequired(message)
    abort(status, message)


class BillingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _iso(dt):
    return dt.isoformat(timespec="seconds")


def _dt(iso):
    return datetime.fromisoformat(iso)


def money(cents):
    return f"₹{cents / 100:,.2f}"


# --- subscription row -----------------------------------------------------------------------

def ensure_subscription(db):
    if db.execute("SELECT 1 FROM subscription WHERE id = 1").fetchone():
        return
    now = datetime.now()
    db.execute(
        "INSERT INTO subscription (id, plan, interval, status, period_start, period_end, updated_at) VALUES (1,'free','month','active',?,?,?)",
        (_iso(now), _iso(now + timedelta(days=30)), _iso(now)),
    )
    db.commit()


def sub(db):
    return db.execute("SELECT * FROM subscription WHERE id = 1").fetchone()


def _set(db, **fields):
    fields["updated_at"] = now_iso()
    db.execute(f"UPDATE subscription SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = 1", list(fields.values()))
    db.commit()


def _log(db, action, detail, result="Success"):
    audit.log(db, "Billing", "Billing", action, PLANS[sub(db)["plan"]]["name"] + " plan", result, detail, "rupee", None, "system")


def price(plan, interval):
    return PLANS[plan]["price"][interval]


def payment_method(row):
    return json.loads(row["payment_method"]) if row["payment_method"] else None


# --- money movement -------------------------------------------------------------------------

def charge(db, cents):
    """Simulated card payment. Returns (ok, reason)."""
    pm = payment_method(sub(db))
    if pm is None:
        return False, "No payment method on file."
    outcome = TEST_CARDS[pm["cardId"]]["outcome"]
    return (True, "") if outcome == "ok" else (False, _FAILURES[outcome])


def make_invoice(db, lines, status, plan, interval, start, end, reason=""):
    year = datetime.now().year
    seq = db.execute("SELECT COUNT(*) FROM invoices").fetchone()[0] + 1
    number = f"NXB-{year}-{seq:04d}"
    total = sum(line["amountCents"] for line in lines)
    now = now_iso()
    db.execute(
        "INSERT INTO invoices (number, created_at, period_start, period_end, plan, interval, lines_json, amount_cents, status, paid_at, failure_reason) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (number, now, start, end, plan, interval, json.dumps(lines), total, status, now if status == "paid" else None, reason),
    )
    db.commit()
    return number


def _period_label(start, end):
    return f"{_dt(start).strftime('%b')} {_dt(start).day} – {_dt(end).strftime('%b')} {_dt(end).day}"


# --- plan changes ---------------------------------------------------------------------------

def decide_change(db, plan, interval):
    """What would happen if the workspace moved to (plan, interval)? Nothing is changed here."""
    if plan not in PLANS or interval not in INTERVAL_DAYS:
        raise BillingError("Choose a valid plan and billing interval.")
    s = sub(db)
    now = datetime.now()
    cur_plan, cur_interval = s["plan"], s["interval"]
    pending = bool(s["pending_plan"]) or bool(s["cancel_at_period_end"])
    if (plan, interval) == (cur_plan, cur_interval):
        if pending:
            return {"kind": "resume", "amount": 0, "lines": [], "message": "Keep your current plan. The scheduled change is cancelled."}
        raise BillingError("You're already on this plan.")

    cur_price, tgt_price = price(cur_plan, cur_interval), price(plan, interval)
    end = _dt(s["period_end"])
    start = _dt(s["period_start"])
    frac = max(0.0, min(1.0, (end - now).total_seconds() / max(1.0, (end - start).total_seconds())))
    name = PLANS[plan]["name"]
    label = "monthly" if interval == "month" else "yearly"

    if plan == "free":
        return {"kind": "to_free", "amount": 0, "lines": [], "effective": s["period_end"],
                "message": f"Your plan ends on {day_label(s['period_end']).split(',')[0]} and you move to Free. Nothing is refunded; you keep {PLANS[cur_plan]['name']} until then."}

    if cur_plan == "free":
        if not s["trial_used"]:
            trial_end = _iso(now + timedelta(days=TRIAL_DAYS))
            return {"kind": "trial", "amount": 0, "lines": [], "trialEnd": trial_end, "effective": _iso(now),
                    "message": f"Start a {TRIAL_DAYS}-day free trial of {name}. You're charged {money(tgt_price)} on {day_label(trial_end).split(',')[0]} unless you change plans first."}
        lines = [{"description": f"{name} plan ({label})", "amountCents": tgt_price}]
        return {"kind": "charge_now", "amount": tgt_price, "lines": lines, "effective": _iso(now),
                "message": f"Subscribe to {name} ({label}). You're charged {money(tgt_price)} now."}

    if s["status"] == "trialing":
        return {"kind": "switch_trial", "amount": 0, "lines": [], "effective": _iso(now),
                "message": f"Switch your trial to {name} ({label}). Nothing is charged until the trial ends."}

    if tgt_price > cur_price:
        if interval != cur_interval:   # a new billing cycle starts now; unused time on the old plan is credited
            credit = round(cur_price * frac)
            lines = [{"description": f"Unused time on {PLANS[cur_plan]['name']}", "amountCents": -credit},
                     {"description": f"{name} plan ({label})", "amountCents": tgt_price}]
        else:                          # same cycle: pay the difference for the rest of it
            lines = [{"description": f"Upgrade to {name} for the rest of this period", "amountCents": round((tgt_price - cur_price) * frac)}]
        amount = sum(line["amountCents"] for line in lines)
        return {"kind": "upgrade_now", "amount": amount, "lines": lines, "effective": _iso(now),
                "message": f"Upgrade to {name} ({label}) now. You're charged {money(amount)} today."}

    return {"kind": "scheduled", "amount": 0, "lines": [], "effective": s["period_end"],
            "message": f"Switch to {name} ({label}) on {day_label(s['period_end']).split(',')[0]}. You keep your current plan until then."}


def apply_change(db, plan, interval):
    d = decide_change(db, plan, interval)
    kind, now = d["kind"], datetime.now()
    s = sub(db)

    if d["amount"] > 0 or kind == "trial":
        if payment_method(s) is None:
            raise BillingError("Add a payment method first.", 402)
    if d["amount"] > 0:
        ok, reason = charge(db, d["amount"])
        if not ok:
            _log(db, "Payment failed", f"Upgrade to {PLANS[plan]['name']} was not completed: {reason}", "Failed")
            raise BillingError(f"{reason} Your plan was not changed.", 402)

    days = INTERVAL_DAYS[interval]
    if kind == "resume":
        _set(db, cancel_at_period_end=0, pending_plan=None, pending_interval=None)
    elif kind == "to_free":
        _set(db, cancel_at_period_end=1, pending_plan=None, pending_interval=None)
    elif kind == "scheduled":
        _set(db, pending_plan=plan, pending_interval=interval, cancel_at_period_end=0)
    elif kind == "trial":
        _set(db, plan=plan, interval=interval, status="trialing", trial_used=1, trial_end=d["trialEnd"], period_start=_iso(now),
             period_end=d["trialEnd"], cancel_at_period_end=0, pending_plan=None, pending_interval=None)
    elif kind == "switch_trial":
        _set(db, plan=plan, interval=interval, pending_plan=None, pending_interval=None, cancel_at_period_end=0)
    else:  # charge_now / upgrade_now
        fields = dict(plan=plan, interval=interval, status="active", cancel_at_period_end=0, pending_plan=None, pending_interval=None)
        if kind == "charge_now" or interval != s["interval"]:
            fields.update(period_start=_iso(now), period_end=_iso(now + timedelta(days=days)))
        _set(db, **fields)
        fresh = sub(db)
        make_invoice(db, d["lines"], "paid", plan, interval, fresh["period_start"], fresh["period_end"])
    _log(db, "Plan changed" if kind not in ("resume",) else "Cancellation reversed", d["message"])
    return d


# --- renewals -------------------------------------------------------------------------------

def _renew(db, s):
    """The current period has ended: apply scheduled changes, charge for the next one, roll the dates."""
    start = _dt(s["period_end"])
    plan, interval = s["plan"], s["interval"]
    fields = {"pending_plan": None, "pending_interval": None, "trial_end": None}

    if s["cancel_at_period_end"]:
        plan, interval = "free", "month"
        fields.update(cancel_at_period_end=0)
    elif s["pending_plan"]:
        plan, interval = s["pending_plan"], s["pending_interval"]
    end = start + timedelta(days=INTERVAL_DAYS[interval])
    fields.update(plan=plan, interval=interval, period_start=_iso(start), period_end=_iso(end))

    if plan == "free":
        fields.update(status="active", past_due_since=None)
        _set(db, **fields)
        if s["plan"] != "free":
            _log(db, "Subscription ended", f"Moved to the Free plan at the end of the {PLANS[s['plan']]['name']} period.")
        return

    amount = price(plan, interval)
    lines = [{"description": f"{PLANS[plan]['name']} plan ({'monthly' if interval == 'month' else 'yearly'}) · {_period_label(_iso(start), _iso(end))}", "amountCents": amount}]
    ok, reason = charge(db, amount)
    if ok:
        fields.update(status="active", past_due_since=None)
        _set(db, **fields)
        make_invoice(db, lines, "paid", plan, interval, _iso(start), _iso(end))
        _log(db, "Subscription renewed", f"{money(amount)} charged for {PLANS[plan]['name']}.")
    else:
        fields.update(status="past_due", past_due_since=s["past_due_since"] or now_iso())
        _set(db, **fields)
        make_invoice(db, lines, "failed", plan, interval, _iso(start), _iso(end), reason)
        _log(db, "Payment failed", f"Renewal of {money(amount)} failed: {reason} Update your payment method.", "Failed")


def process_due(db):
    """Catch up on any renewals whose time has come (there is no scheduler, so this runs on demand). Returns the up-to-date subscription row."""
    s = None
    for _ in range(RENEWAL_LOOP_CAP):
        s = sub(db)
        if datetime.now() < _dt(s["period_end"]):
            break
        _renew(db, s)
    return s


def retry_failed_payments(db):
    """After a card update (or a manual retry): pay any failed invoices; if none are left the subscription is active again."""
    paid = 0
    for inv in db.execute("SELECT * FROM invoices WHERE status = 'failed' ORDER BY id").fetchall():
        ok, reason = charge(db, inv["amount_cents"])
        if not ok:
            db.execute("UPDATE invoices SET failure_reason = ? WHERE id = ?", (reason, inv["id"]))
            db.commit()
            return paid, reason
        db.execute("UPDATE invoices SET status = 'paid', paid_at = ?, failure_reason = '' WHERE id = ?", (now_iso(), inv["id"]))
        db.commit()
        paid += 1
    if db.execute("SELECT COUNT(*) FROM invoices WHERE status = 'failed'").fetchone()[0] == 0 and sub(db)["status"] == "past_due":
        _set(db, status="active", past_due_since=None)
        _log(db, "Payment recovered", f"{paid} outstanding invoice(s) paid. The subscription is active again.")
    return paid, ""


def set_payment_method(db, card_id):
    if card_id not in TEST_CARDS:
        raise BillingError("Choose one of the test cards.")
    c = TEST_CARDS[card_id]
    pm = {"cardId": card_id, "brand": c["brand"], "last4": c["last4"], "exp": f"12/{datetime.now().year + 4}"}
    _set(db, payment_method=json.dumps(pm))
    _log(db, "Payment method updated", f"{c['brand']} ending {c['last4']}.")
    return retry_failed_payments(db)


# --- limits & usage -------------------------------------------------------------------------

def effective_plan(db, s=None):
    s = s if s is not None else sub(db)
    if s["status"] == "past_due" and s["past_due_since"] and datetime.now() - _dt(s["past_due_since"]) > timedelta(days=GRACE_DAYS):
        return "free"   # the grace period is over
    return s["plan"]


def usage(db, s=None):
    s = s if s is not None else sub(db)
    plan = effective_plan(db, s)
    limits = PLANS[plan]["limits"]
    p = (s["period_start"],)
    tasks, runs, workflows, contacts, marketing, webinar_mail, workflow_mail, replies, webinars = scalars(db, [      # one round trip, not nine
        ("SELECT COUNT(*) FROM tasks WHERE started_at >= ?", p),
        ("SELECT COUNT(*) FROM workflow_runs WHERE started_at >= ?", p),
        ("SELECT COUNT(*) FROM workflows", ()),
        ("SELECT COUNT(*) FROM contacts", ()),
        ("SELECT COUNT(*) FROM marketing_messages WHERE sent_at >= ?", p),
        ("SELECT COUNT(*) FROM webinar_emails WHERE sent_at >= ?", p),
        ("SELECT COUNT(*) FROM workflow_emails WHERE sent_at >= ?", p),
        ("SELECT COUNT(*) FROM conversation_messages m JOIN conversations c ON c.id = m.conversation_id "
         "WHERE m.direction = 'outbound' AND c.channel = 'email' AND m.created_at >= ?", p),
        ("SELECT COUNT(*) FROM webinars WHERE created_at >= ?", p),
    ])
    used = {"tasks": tasks + runs, "workflows": workflows, "contacts": contacts, "emails": marketing + webinar_mail + workflow_mail + replies, "webinars": webinars}
    return {k: {"used": used[k], "limit": limits[k]} for k in used}


def check_amount(db, kind, amount):
    """Abort with 402 if adding `amount` of `kind` would pass the plan limit (used for a whole campaign's emails)."""
    if not current_app.config.get("BILLING_ENFORCE", True):
        return
    process_due(db)
    u = usage(db)[kind]
    if u["limit"] is not None and u["used"] + amount > u["limit"]:
        noun, when = _NOUN[kind]
        plan = PLANS[effective_plan(db)]["name"]
        left = max(0, u["limit"] - u["used"])
        fail(402, f"This would send {amount} {noun}s but the {plan} plan has {left} left {when}. Upgrade on the Billing page or narrow the audience.")


def enforce(db, kind):
    """The call sites use this: a no-op when limits are switched off (BILLING_ENFORCE=0)."""
    if current_app.config.get("BILLING_ENFORCE", True):
        check_quota(db, kind)


_NOUN = {"tasks": ("task", "this billing period"), "workflows": ("workflow", ""), "contacts": ("contact", ""), "emails": ("email", "this billing period"), "webinars": ("webinar", "this billing period")}


def check_quota(db, kind):
    """Abort with 402 if adding one more `kind` would exceed the plan. Call before creating it."""
    s = process_due(db)       # one read of the subscription for the whole check: each read is a trip to the database
    u = usage(db, s)[kind]
    if u["limit"] is not None and u["used"] >= u["limit"]:
        noun, when = _NOUN[kind]
        plan = PLANS[effective_plan(db)]["name"]
        extra = " Your payment is overdue, so Free limits apply." if effective_plan(db) != sub(db)["plan"] else ""
        fail(402, f"You've used all {u['limit']} {noun}s on the {plan} plan {when}.".replace("  ", " ").replace(" .", ".") + f" Upgrade on the Billing page to add more.{extra}")


# --- serialisation --------------------------------------------------------------------------

def state(db):
    process_due(db)
    s = sub(db)
    now = datetime.now()
    pending = None
    if s["cancel_at_period_end"]:
        pending = {"plan": "free", "interval": "month", "cancel": True}
    elif s["pending_plan"]:
        pending = {"plan": s["pending_plan"], "interval": s["pending_interval"], "cancel": False}

    upcoming = None
    nxt_plan, nxt_interval = (pending["plan"], pending["interval"]) if pending else (s["plan"], s["interval"])
    if nxt_plan != "free":
        upcoming = {"amountCents": price(nxt_plan, nxt_interval), "date": day_label(s["period_end"]).split(",")[0],
                    "description": f"{PLANS[nxt_plan]['name']} plan ({'monthly' if nxt_interval == 'month' else 'yearly'})"}

    grace_ends = None
    if s["status"] == "past_due" and s["past_due_since"]:
        grace_ends = day_label(_iso(_dt(s["past_due_since"]) + timedelta(days=GRACE_DAYS))).split(",")[0]
    return {
        "plan": s["plan"], "effectivePlan": effective_plan(db), "interval": s["interval"], "status": s["status"],
        "periodStart": day_label(s["period_start"]).split(",")[0], "periodEnd": day_label(s["period_end"]).split(",")[0],
        "daysLeft": max(0, (_dt(s["period_end"]) - now).days), "trialEnd": day_label(s["trial_end"]).split(",")[0] if s["trial_end"] else None,
        "trialUsed": bool(s["trial_used"]), "cancelAtPeriodEnd": bool(s["cancel_at_period_end"]), "pending": pending,
        "paymentMethod": payment_method(s), "upcoming": upcoming, "graceEnds": grace_ends,
        "failedInvoices": db.execute("SELECT COUNT(*) FROM invoices WHERE status = 'failed'").fetchone()[0],
        "usage": usage(db),
    }
