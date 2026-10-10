"""An automation definition: a trigger, then steps (actions, conditions with then/else branches, delays, approvals) and settings.

    {"trigger": {"type": "event", "event": "contact.created", "filters": [...]},
     "steps":   [{"id": "s1", "type": "action", "name": "...", "action": "email.send", "params": {...}, "retry": {...}, "onError": "stop"},
                 {"id": "s2", "type": "condition", "name": "...", "match": "all", "rules": [{"left": "{{trigger.stage}}", "op": "==", "right": "Lost"}],
                  "then": [...], "else": [...]},
                 {"id": "s3", "type": "delay", "amount": 2, "unit": "days"},
                 {"id": "s4", "type": "approval", "note": "..."}],
     "settings": {"retry": {"max": 2, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": true, "email": ""}}}

`validate` returns a cleaned copy or raises DefinitionError with a message fit to show a person. `compile_program` flattens branches into a list
of instructions with jump targets, which is what a run executes (and what it stores, so editing a workflow never changes a run already under way).
"""
import re
from datetime import datetime, timedelta

from .. import crm, events
from . import catalog

TRIGGER_TYPES = ("manual", "webhook", "schedule", "event")
MAX_STEPS, MAX_DEPTH = 30, 3
UNITS = {"minutes": 1, "hours": 60, "days": 1440}
MAX_DELAY_MINUTES = 30 * 1440
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
TOKEN = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
PATH = re.compile(r"^[a-z_][a-z0-9_]*(\.[a-zA-Z0-9_\-]+)*$")
DEFAULT_SETTINGS = {"retry": {"max": 2, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": True, "email": ""}}


class DefinitionError(ValueError):
    pass


def _text(value, label, limit, required=False):
    value = str(value if value is not None else "").strip()
    if required and not value:
        raise DefinitionError(f"{label} can't be empty.")
    if len(value) > limit:
        raise DefinitionError(f"{label} must be {limit} characters or fewer.")
    return value


def _int(value, label, lo, hi):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value or not lo <= value <= hi:
        raise DefinitionError(f"{label} must be a whole number from {lo} to {hi}.")
    return int(value)


# --- templates ({{trigger.name}}) ------------------------------------------------------------------

def lookup(path, ctx):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return ""
    return "" if cur is None else cur


def show(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def render(text, ctx):
    """Fill {{variables}}. Only reads values out of the run's own data, so a template can't reach anything else."""
    return TOKEN.sub(lambda m: show(lookup(m.group(1), ctx)), str(text))


def _check_refs(text, label, known_steps):
    for path in TOKEN.findall(text):
        root = path.split(".")[0]
        if not PATH.match(path) or root not in catalog.ROOTS:
            raise DefinitionError(f"{label} uses “{{{{{path}}}}}”, which isn't a variable. Variables start with trigger., steps. or run.")
        parts = path.split(".")
        if root == "steps" and (len(parts) < 3 or parts[1] not in known_steps):
            raise DefinitionError(f"{label} uses “{{{{{path}}}}}”, but no earlier step has the id “{parts[1] if len(parts) > 1 else ''}”.")


# --- validation ---------------------------------------------------------------------------------

def validate_trigger(t):
    if not isinstance(t, dict) or t.get("type") not in TRIGGER_TYPES:
        raise DefinitionError(f"The trigger must be one of: {', '.join(TRIGGER_TYPES)}.")
    kind = t["type"]
    out = {"type": kind}
    if kind == "event":
        if t.get("event") not in events.CATALOG:
            raise DefinitionError("Pick an event for the trigger.")
        out["event"] = t["event"]
        out["filters"] = validate_rules(t.get("filters") or [], "A trigger filter", {"trigger"}, set(), root_only="trigger")
    elif kind == "schedule":
        freq = t.get("frequency")
        if freq not in ("interval", "daily", "weekly"):
            raise DefinitionError("A schedule repeats at an interval, daily or weekly.")
        out["frequency"] = freq
        if freq == "interval":
            out["everyMinutes"] = _int(t.get("everyMinutes"), "“Every … minutes”", 5, 10080)
        else:
            if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", str(t.get("time") or "")):
                raise DefinitionError("Give the time of day as HH:MM, for example 09:00.")
            out["time"] = t["time"]
            if freq == "weekly":
                if t.get("day") not in DAYS:
                    raise DefinitionError("Pick a day of the week.")
                out["day"] = t["day"]
    return out


def validate_rules(rules, label, roots, known_steps, root_only=None):
    if not isinstance(rules, list) or len(rules) > 8:
        raise DefinitionError(f"{label} can have up to 8 rules.")
    out = []
    for r in rules:
        if not isinstance(r, dict) or r.get("op") not in catalog.OPS:
            raise DefinitionError(f"{label} needs a known comparison.")
        left = _text(r.get("left"), f"{label}'s left side", 200, required=True)
        right = "" if r["op"] in catalog.NO_RIGHT else _text(r.get("right"), f"{label}'s right side", 200, required=r["op"] not in ("==", "!="))
        if root_only and left and not TOKEN.search(left):
            left = "{{" + root_only + "." + left + "}}" if PATH.match(left) else left     # trigger filters may name just the field
        for side in (left, right):
            _check_refs(side, label, known_steps)
        rule = {"left": left, "op": r["op"], "right": right}
        if r.get("failSafe"):
            rule["failSafe"] = True
        out.append(rule)
    return out


def validate_params(act, params, label, known_steps):
    if not isinstance(params, dict):
        raise DefinitionError(f"{label} has invalid settings.")
    out = {}
    for spec in act.params:
        value = params.get(spec["key"], "")
        value = "" if value is None else value
        if isinstance(value, (dict, list)) or isinstance(value, bool):
            raise DefinitionError(f"{label}: “{spec['label']}” must be text.")
        value = str(value).strip()
        if spec["required"] and not value:
            raise DefinitionError(f"{label}: “{spec['label']}” is required.")
        if len(value) > 4000:
            raise DefinitionError(f"{label}: “{spec['label']}” is too long.")
        _check_refs(value, f"{label}: “{spec['label']}”", known_steps)
        if spec["type"] == "select" and value and not TOKEN.search(value) and spec["options"] and value not in spec["options"]:
            raise DefinitionError(f"{label}: “{spec['label']}” must be one of: {', '.join(o for o in spec['options'] if o)}.")
        if spec["type"] == "number" and value and not TOKEN.search(value):
            try:
                float(value.replace(",", "").replace("₹", ""))
            except ValueError:
                raise DefinitionError(f"{label}: “{spec['label']}” must be a number.")
        out[spec["key"]] = value
    unknown = set(params) - {s["key"] for s in act.params}
    if unknown:
        raise DefinitionError(f"{label} has settings this action doesn't use: {', '.join(sorted(unknown))}.")
    return out


def validate_steps(steps, state, depth=0):
    """`state` = {"ids": set, "count": int, "known": list (ids of steps that come earlier)}."""
    if not isinstance(steps, list):
        raise DefinitionError("Steps must be a list.")
    if depth > MAX_DEPTH:
        raise DefinitionError(f"Conditions can be nested up to {MAX_DEPTH} levels deep.")
    out = []
    for raw in steps:
        state["count"] += 1
        if state["count"] > MAX_STEPS:
            raise DefinitionError(f"An automation can have up to {MAX_STEPS} steps.")
        if not isinstance(raw, dict) or raw.get("type") not in ("action", "condition", "delay", "approval"):
            raise DefinitionError("A step has an unknown type.")
        sid = _text(raw.get("id") or f"s{state['count']}", "Step id", 40, required=True)
        if not re.match(r"^[A-Za-z][A-Za-z0-9_\-]*$", sid):
            raise DefinitionError(f"Step id “{sid}” can only use letters, numbers, - and _.")
        if sid in state["ids"]:
            raise DefinitionError(f"Step id “{sid}” is used twice.")
        state["ids"].add(sid)
        kind = raw["type"]
        known = set(state["known"])
        step = {"id": sid, "type": kind}
        if kind == "action":
            act = catalog.ACTIONS.get(raw.get("action"))
            if act is None:
                raise DefinitionError("A step uses an action that doesn't exist.")
            step["action"] = act.id
            step["name"] = _text(raw.get("name") or act.label, "Step name", 80, required=True)
            step["params"] = validate_params(act, raw.get("params") or {}, f"“{step['name']}”", known)
            r = raw.get("retry")
            if r is not None:
                if not isinstance(r, dict):
                    raise DefinitionError(f"“{step['name']}”: the retry setting is invalid.")
                step["retry"] = {"max": _int(r.get("max"), f"“{step['name']}”: retries", 0, 5), "backoffMinutes": _int(r.get("backoffMinutes", 1), f"“{step['name']}”: minutes between retries", 1, 120)}
            step["onError"] = raw.get("onError", "stop")
            if step["onError"] not in ("stop", "continue"):
                raise DefinitionError(f"“{step['name']}”: on error, either stop or continue.")
            state["known"].append(sid)
        elif kind == "condition":
            step["name"] = _text(raw.get("name") or "Condition", "Step name", 80, required=True)
            step["match"] = raw.get("match", "all")
            if step["match"] not in ("all", "any"):
                raise DefinitionError(f"“{step['name']}”: match all or any of the rules.")
            step["rules"] = validate_rules(raw.get("rules") or [], f"“{step['name']}”", set(catalog.ROOTS), known)
            if not step["rules"]:
                raise DefinitionError(f"“{step['name']}” needs at least one rule.")
            before = list(state["known"])
            step["then"] = validate_steps(raw.get("then") or [], state, depth + 1)
            state["known"] = list(before)
            step["else"] = validate_steps(raw.get("else") or [], state, depth + 1)
            state["known"] = before                      # what a branch produced isn't available after it (it may not have run)
        elif kind == "delay":
            unit = raw.get("unit", "minutes")
            if unit not in UNITS:
                raise DefinitionError("A delay is in minutes, hours or days.")
            amount = _int(raw.get("amount"), "The delay", 1, MAX_DELAY_MINUTES)
            if amount * UNITS[unit] > MAX_DELAY_MINUTES:
                raise DefinitionError("A delay can be at most 30 days.")
            step.update(name=_text(raw.get("name") or f"Wait {amount} {unit}", "Step name", 80, required=True), amount=amount, unit=unit)
        else:
            step["name"] = _text(raw.get("name") or "Manager approval", "Step name", 80, required=True)
            step["note"] = _text(raw.get("note"), "The approval note", 300)
        out.append(step)
    return out


def validate_settings(s):
    s = s if isinstance(s, dict) else {}
    r = s.get("retry") if isinstance(s.get("retry"), dict) else {}
    n = s.get("notifyOnFailure") if isinstance(s.get("notifyOnFailure"), dict) else {}
    email = _text(n.get("email", ""), "The failure email", 120)
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise DefinitionError("The failure notification email doesn't look right.")
    return {"retry": {"max": _int(r.get("max", 2), "Retries", 0, 5), "backoffMinutes": _int(r.get("backoffMinutes", 1), "Minutes between retries", 1, 120)},
            "notifyOnFailure": {"inApp": bool(n.get("inApp", True)), "email": email}}


def validate(d):
    if not isinstance(d, dict):
        raise DefinitionError("The automation is not valid.")
    trigger = validate_trigger(d.get("trigger"))
    steps = validate_steps(d.get("steps") or [], {"ids": set(), "count": 0, "known": []})
    if not steps:
        raise DefinitionError("Add at least one step after the trigger.")
    return {"trigger": trigger, "steps": steps, "settings": validate_settings(d.get("settings"))}


def count_steps(steps):
    return sum(1 + (count_steps(s.get("then", [])) + count_steps(s.get("else", [])) if s["type"] == "condition" else 0) for s in steps)


def modules_used(d):
    mods = []

    def walk(steps):
        for s in steps:
            if s["type"] == "action":
                m = catalog.ACTIONS[s["action"]].module
                if m not in mods:
                    mods.append(m)
            elif s["type"] == "condition":
                walk(s["then"])
                walk(s["else"])
    walk(d["steps"])
    return mods


# --- compiling ----------------------------------------------------------------------------------

def compile_program(steps):
    """Flatten branches: a condition becomes a `branch` that jumps to its else part, and its then part ends in a `jump` past the else part."""
    prog = []

    def emit(steps):
        for s in steps:
            if s["type"] == "condition":
                i = len(prog)
                prog.append({"op": "branch", "id": s["id"], "name": s["name"], "match": s["match"], "rules": s["rules"], "else": None})
                emit(s["then"])
                j = len(prog)
                prog.append({"op": "jump", "to": None})
                prog[i]["else"] = len(prog)
                emit(s["else"])
                prog[j]["to"] = len(prog)
            else:
                prog.append({"op": s["type"], **{k: v for k, v in s.items() if k != "type"}})
    emit(steps)
    return prog


# --- schedules ----------------------------------------------------------------------------------

def next_run(trigger, after):
    """The next time a schedule trigger fires after `after` (a datetime)."""
    if trigger["frequency"] == "interval":
        return after + timedelta(minutes=trigger["everyMinutes"])
    hh, mm = map(int, trigger["time"].split(":"))
    cand = after.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if trigger["frequency"] == "daily":
        return cand if cand > after else cand + timedelta(days=1)
    want = DAYS.index(trigger["day"])
    cand += timedelta(days=(want - cand.weekday()) % 7)
    return cand if cand > after else cand + timedelta(days=7)


def describe_trigger(t):
    if t["type"] == "manual":
        return "Run by hand"
    if t["type"] == "webhook":
        return "A request arrives at the webhook"
    if t["type"] == "event":
        return events.CATALOG[t["event"]]["label"]
    if t["frequency"] == "interval":
        n = t["everyMinutes"]
        return "Every " + (f"{n} minutes" if n % 60 else f"{n // 60} hour{'s' if n // 60 != 1 else ''}")
    return f"Every {'day' if t['frequency'] == 'daily' else {'mon': 'Monday', 'tue': 'Tuesday', 'wed': 'Wednesday', 'thu': 'Thursday', 'fri': 'Friday', 'sat': 'Saturday', 'sun': 'Sunday'}[t['day']]} at {t['time']}"
