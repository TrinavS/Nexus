"""Revenue and lead-pipeline trajectory: what happened month by month, and what the existing forecast expects next.

Everything here is read from the workspace's own records and reuses predictive.sales_forecast for the outlook, so the
chart can never disagree with the forecast shown elsewhere. Past pipeline figures are rebuilt from `stage_history`
(which stage each contact was in at each month-end); deal values are the contact's *current* annual price, because the
CRM does not keep price history.
"""
from collections import defaultdict
from datetime import datetime, timedelta

from . import predictive as p

MONTH_CHOICES = (3, 6)
FORECAST_PERIODS = (30, 60, 90)


def _month_end(key, now):
    """End of a calendar month as an ISO string; the current month ends 'now'."""
    y, m = int(key[:4]), int(key[5:7])
    if (y, m) == (now.year, now.month):
        return now.isoformat(timespec="seconds")
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    return (datetime(ny, nm, 1) - timedelta(seconds=1)).isoformat(timespec="seconds")


def _revenue_by_month(db):
    invoices, orders = defaultdict(float), defaultdict(float)
    for r in db.execute("SELECT created_at, amount_cents FROM customer_invoices WHERE status = 'issued'"):
        invoices[(r["created_at"] or "")[:7]] += r["amount_cents"] / 100.0
    for r in db.execute("SELECT o.created_at, SUM(i.price * i.qty) AS total FROM orders o JOIN order_items i ON i.order_id = o.id "
                        "WHERE o.payment = 'Paid' GROUP BY o.id"):
        orders[(r["created_at"] or "")[:7]] += r["total"] or 0.0
    return invoices, orders


def _pipeline_at(contacts, history, when, current):
    """(count, value, weighted value) of open leads at a moment, from each contact's stage history. `current` uses today's stages as stored."""
    count, value, weighted = 0, 0.0, 0.0
    for c in contacts:
        if current:
            stage = c["stage"]
        else:
            if c["created_at"] > when:
                continue
            stage = c["stage"] if c["id"] not in history else None
            for at, to_stage in history.get(c["id"], ()):
                if at <= when:
                    stage = to_stage
                else:
                    break
        if stage in p.LEAD_STAGES:
            price = c["annual_price"] or 0.0
            count += 1
            value += price
            weighted += price * p.STAGE_WIN_PROB[stage]
    return count, round(value), round(weighted)


def _pct(now_value, before):
    return round((now_value - before) / before * 100) if before else None


def _money(v):
    return f"₹{v:,.0f}"


def trajectory(db, months=6):
    now = datetime.now()
    keys = p._month_keys(months)
    invoices, orders = _revenue_by_month(db)

    contacts = db.execute("SELECT id, stage, annual_price, created_at FROM contacts").fetchall()
    history = defaultdict(list)
    for r in db.execute("SELECT contact_id, at, to_stage FROM stage_history ORDER BY contact_id, id"):
        history[r["contact_id"]].append((r["at"], r["to_stage"]))
    added, won = defaultdict(int), defaultdict(int)
    for r in db.execute("SELECT at, from_stage, to_stage FROM stage_history"):
        key = (r["at"] or "")[:7]
        if r["from_stage"] is None and r["to_stage"] in p.LEAD_STAGES:
            added[key] += 1
        elif r["from_stage"] is not None and r["to_stage"] == "Customer":
            won[key] += 1

    rows = []
    for i, key in enumerate(keys):
        current = i == len(keys) - 1
        count, value, weighted = _pipeline_at(contacts, history, _month_end(key, now), current)
        inv, orde = round(invoices[key], 2), round(orders[key], 2)
        rows.append({"key": key, "label": p._month_label(key)[:3] + (" (so far)" if current else ""), "month": p._month_label(key), "partial": current,
                     "invoices": inv, "orders": orde, "revenue": round(inv + orde, 2),
                     "pipelineCount": count, "pipelineValue": value, "pipelineWeighted": weighted,
                     "newLeads": added[key], "won": won[key]})

    fc = p.sales_forecast(db, 90)
    outlook, prev = [], {"expected": 0, "low": 0, "high": 0, "baseline": 0, "fromPipeline": 0}
    for b in fc["buckets"]:
        outlook.append({"label": "Next 30 days" if b["days"] == 30 else f"Days {b['days'] - 29}–{b['days']}", "days": b["days"],
                        **{k: b[k] - prev[k] for k in prev}})
        prev = {k: b[k] for k in prev}

    complete = [r for r in rows if not r["partial"]]
    summary = []
    if complete and (complete[-1]["revenue"] or len(complete) > 1 and complete[-2]["revenue"]):
        last, before = complete[-1], complete[-2] if len(complete) > 1 else None
        change = _pct(last["revenue"], before["revenue"]) if before else None
        tail = "" if change is None else (f", {'up' if change > 0 else 'down'} {abs(change)}% on {before['month'][:3]}" if change else f", the same as {before['month'][:3]}")
        summary.append(f"Revenue was {_money(last['revenue'])} in {last['month'][:3]}{tail}.")
    elif not any(r["revenue"] for r in rows):
        summary.append("No revenue has been recorded in this period yet.")
    exp, low, high = sum(o["expected"] for o in outlook), sum(o["low"] for o in outlook), sum(o["high"] for o in outlook)
    pipe = sum(o["fromPipeline"] for o in outlook)
    summary.append(f"The next 90 days are expected to bring about {_money(exp)} (range {_money(low)}–{_money(high)}), of which {_money(pipe)} depends on open deals closing.")
    today, month_ago = rows[-1], rows[-2] if len(rows) > 1 else None
    line = f"Open pipeline is {_money(today['pipelineValue'])} across {today['pipelineCount']} lead{'s' if today['pipelineCount'] != 1 else ''}"
    if month_ago and (month_ago["pipelineValue"] or today["pipelineValue"]):
        change = _pct(today["pipelineValue"], month_ago["pipelineValue"])
        line += (".") if change is None and not today["pipelineValue"] else \
            (", up from nothing a month ago." if change is None else
             ", unchanged from a month ago." if change == 0 else f", {'up' if change > 0 else 'down'} {abs(change)}% on a month ago.")
    else:
        line += "."
    summary.append(line)
    if complete and (complete[-1]["newLeads"] or complete[-1]["won"]):
        summary.append(f"In {complete[-1]['month'][:3]}: {complete[-1]['newLeads']} new lead{'s' if complete[-1]['newLeads'] != 1 else ''} and {complete[-1]['won']} won.")

    return {
        "months": months, "history": rows, "outlook": outlook, "summary": summary, "today": rows[-1]["label"],
        "assumptions": [
            "Revenue is issued customer invoices plus paid orders (refunded invoices and orders are excluded).",
            "The outlook reuses the sales forecast: the trailing 90-day run-rate plus open deals weighted by stage win probability, with a ±25% range. Periods are 30-day blocks from today, not calendar months.",
            "Past pipeline is rebuilt from each contact's stage history. Deal values are today's annual prices, and leads without a price count but add no value.",
            "Weighted pipeline multiplies each deal by its stage's win probability (5% New lead to 70% Negotiation).",
        ],
    }
