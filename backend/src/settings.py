"""Workspace settings stored in the database: the name, the approval limits, and the time-saved estimate.

Defaults live here (the one place), and anything an admin changes is stored in the `settings` table.
"""
import json

from . import audit
from .timefmt import now_iso

# key: (default, minimum, maximum, integer?)
NUMERIC = {
    "refund_review_threshold": (1000, 0, 1_000_000, False),
    "refund_high_risk_threshold": (5000, 0, 10_000_000, False),
    "discount_limit_pct": (15, 0, 100, False),
    "invoice_review_threshold": (5000, 0, 10_000_000, False),
    "minutes_saved_per_task": (10, 1, 240, True),
}
DEFAULTS = {"workspace_name": "Nexus workspace", **{k: v[0] for k, v in NUMERIC.items()}}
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
    before = get_all(db)
    for key, value in clean.items():
        db.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
    db.commit()
    for key, value in clean.items():
        if before[key] != value:
            audit.log(db, user, "Settings", "Setting changed", key.replace("_", " "), "Success", f"{before[key]} → {value}", "settings", None, "system")
    return get_all(db)
