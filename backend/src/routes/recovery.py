from flask import Blueprint, abort, current_app, request

from .. import forgotten_leads
from ..db import get_db

recovery_bp = Blueprint("recovery", __name__, url_prefix="/api/recovery")


def _call(action, *args):
    try:
        return action(*args)
    except forgotten_leads.RecoveryError as exc:
        abort(exc.status, str(exc))


@recovery_bp.get("/queue")
def get_queue():
    filters = {key: request.args.get(key, default) for key, default in {
        "status": "open", "owner": "all", "stage": "all", "priority": "all", "minDays": "all",
    }.items()}
    return _call(forgotten_leads.queue, get_db(), filters)


@recovery_bp.get("/rules")
def get_rules():
    return forgotten_leads.get_rules(get_db())


@recovery_bp.patch("/rules")
def update_rules():
    return _call(forgotten_leads.update_rules, get_db(), request.get_json(silent=True) or {}, current_app.config["CURRENT_USER"])


@recovery_bp.post("/<int:contact_id>/status")
def update_status(contact_id):
    body = request.get_json(silent=True) or {}
    return _call(forgotten_leads.set_status, get_db(), contact_id, body.get("status"), current_app.config["CURRENT_USER"], body.get("note", ""))


@recovery_bp.post("/<int:contact_id>/task")
def create_recovery_task(contact_id):
    return _call(forgotten_leads.create_followup_task, get_db(), contact_id, current_app.config["CURRENT_USER"]), 201
