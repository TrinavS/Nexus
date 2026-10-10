"""Workspace settings stored in the database: the name, the approval limits, and the time-saved estimate.

Defaults live here (the one place), and anything an admin changes is stored in the `settings` table.
"""
import json
import os

from . import audit
from .timefmt import now_iso

# key: (default, minimum, maximum, integer?)
NUMERIC = {
    "refund_review_threshold": (1000, 0, 1_000_000, False),
    "refund_high_risk_threshold": (5000, 0, 10_000_000, False),
    "discount_limit_pct": (15, 0, 100, False),
    "invoice_review_threshold": (5000, 0, 10_000_000, False),
    "minutes_saved_per_task": (10, 1, 240, True),
    "nba_stale_days_late": (5, 1, 90, True),         # next-best-action: days of silence before a Proposal sent / Negotiation lead is neglected
    "nba_stale_days_early": (10, 1, 90, True),       # ...and before any earlier-stage lead is
}
PLAN_REVIEW_MODES = ("writes", "always", "off")
# Actions that change records. An admin can require approval for any of them, or switch an action off for the AI altogether.
WRITE_TOOLS = ("create_contact", "create_invoice", "issue_refund", "send_emails", "send_discount_offer", "create_campaign_draft", "create_webinar_draft", "create_event", "create_team_task")
DEFAULTS = {"workspace_name": "Nexus workspace", **{k: v[0] for k, v in NUMERIC.items()},
            "plan_review": os.getenv("PLAN_REVIEW", "writes"), "sensitive_tools": [], "blocked_tools": []}
POLICY_KEYS = ("refund_review_threshold", "refund_high_risk_threshold", "discount_limit_pct", "invoice_review_threshold")


class SettingsError(ValueError):
    pass


def get_all(db):
    values = dict(DEFAULTS)
    for r in db.execute("SELECT key, value FROM settings"):
        if r["key"] in values:
            values[r["key"]] = json.loads(r["value"])
    return values


def policy(db):
    values = get_all(db)
    return {k: values[k] for k in POLICY_KEYS}


def validate(updates):
    if not isinstance(updates, dict) or not updates:
        raise SettingsError("Nothing to update.")
    clean = {}
    for key, value in updates.items():
        if key == "workspace_name":
            name = str(value or "").strip()
            if not 1 <= len(name) <= 60:
                raise SettingsError("The workspace name must be 1 to 60 characters.")
            clean[key] = name
        elif key == "plan_review":
            if value not in PLAN_REVIEW_MODES:
                raise SettingsError(f"Plan review must be one of: {', '.join(PLAN_REVIEW_MODES)}.")
            clean[key] = value
        elif key in ("sensitive_tools", "blocked_tools"):
            if not isinstance(value, list) or any(t not in WRITE_TOOLS for t in value):
                raise SettingsError(f"{key.replace('_', ' ').capitalize()} must be a list of known actions.")
            clean[key] = sorted(set(value))
        elif key in NUMERIC:
            _, lo, hi, integer = NUMERIC[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
                raise SettingsError(f"{key.replace('_', ' ').capitalize()} must be a number from {lo:,} to {hi:,}.")
            if integer and int(value) != value:
                raise SettingsError(f"{key.replace('_', ' ').capitalize()} must be a whole number.")
            clean[key] = int(value) if integer or float(value).is_integer() else float(value)
        else:
            raise SettingsError(f"Unknown setting “{key}”.")
    return clean


def set_many(db, updates, user):
    clean = validate(updates)
    merged = {**get_all(db), **clean}
    if merged["refund_high_risk_threshold"] < merged["refund_review_threshold"]:
        raise SettingsError("The high-risk refund amount can't be below the refund review amount.")
    if set(merged["sensitive_tools"]) & set(merged["blocked_tools"]):
        raise SettingsError("An action can't be both blocked and set to need approval. Blocked actions never run.")
    before = get_all(db)
    for key, value in clean.items():
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
    db.commit()
    for key, value in clean.items():
        if before[key] != value:
            audit.log(db, user, "Settings", "Setting changed", key.replace("_", " "), "Success", f"{before[key]} → {value}", "settings", None, "system")
    return get_all(db)
