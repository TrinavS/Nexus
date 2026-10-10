from flask import Blueprint, abort, current_app, request

from .. import control, settings
from ..ai.tools import TOOLS
from ..db import get_db
from ..security.permissions import AGENT_TOOLS, CHAT_TOOLS, MODULE_OF
from ..workflows.tools import WF_TOOLS

settings_bp = Blueprint("settings", __name__, url_prefix="/api/settings")

# Things that always need a person, whatever the numbers above say. Listed so the Settings page can say so.
ALWAYS_REVIEWED = [
    "Sending follow-up emails to leads",
    "Launching a marketing campaign",
    "Any workflow step set to Human approval",
    "Replies that discuss a discount over the limit, even if the workflow has no approval step",
]


@settings_bp.get("")
def get_settings():
    db = get_db()
    values = settings.get_all(db)
    agents = [
        {"agent": agent, "tools": [{"name": t, "description": (TOOLS[t].doc if t in TOOLS else WF_TOOLS[t].name).split(". ")[0].rstrip(".")}
                                   for t in sorted(tools - CHAT_TOOLS)]}
        for agent, tools in AGENT_TOOLS.items()
    ]
    return {
        "values": values,
        "limits": {k: {"min": lo, "max": hi, "integer": integer} for k, (_, lo, hi, integer) in settings.NUMERIC.items()},
        "defaults": settings.DEFAULTS,
        "agentAccess": agents,
        "actionCatalog": [{"tool": t, "title": control.TITLES[t], "description": (TOOLS[t].doc.split(". ")[0].split(" args:")[0]).rstrip("."), "module": MODULE_OF.get(t, "General")}
                          for t in settings.WRITE_TOOLS],
        "alwaysReviewed": ALWAYS_REVIEWED,
        "user": current_app.config["CURRENT_USER"],
    }


@settings_bp.put("")
def update_settings():
    try:
        values = settings.set_many(get_db(), request.get_json(silent=True) or {}, current_app.config["CURRENT_USER"])
    except settings.SettingsError as e:
        abort(400, str(e))
    return {"values": values}
