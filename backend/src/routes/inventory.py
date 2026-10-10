from flask import Blueprint, abort, current_app, request

from .. import inventory
from ..db import get_db

inventory_bp = Blueprint("inventory", __name__, url_prefix="/api/inventory")


def _run(action, *args):
    try:
        return action(*args)
    except inventory.InventoryError as exc:
        abort(exc.status, str(exc))


@inventory_bp.get("/summary")
def get_summary():
    return inventory.summary(get_db())


@inventory_bp.get("/stock")
def get_stock():
    return inventory.stock(get_db(), request.args.get("q", ""), request.args.get("location"), request.args.get("low") == "1")


@inventory_bp.get("/movements")
def get_movements():
    return _run(inventory.movements, get_db(), request.args.get("limit", 100), request.args.get("sku", ""), request.args.get("location"))


@inventory_bp.post("/locations")
def add_location():
    return _run(inventory.create_location, get_db(), request.get_json(silent=True) or {}, current_app.config["CURRENT_USER"]), 201


@inventory_bp.post("/adjustments")
def adjust_stock():
    return _run(inventory.adjust, get_db(), request.get_json(silent=True) or {}, current_app.config["CURRENT_USER"])


@inventory_bp.post("/transfers")
def transfer_stock():
    return _run(inventory.transfer, get_db(), request.get_json(silent=True) or {}, current_app.config["CURRENT_USER"])


@inventory_bp.patch("/balances/<sku>/reorder-point")
def update_reorder_point(sku):
    body = request.get_json(silent=True) or {}
    return _run(inventory.set_reorder_point, get_db(), sku, body.get("locationId"), body.get("reorderPoint"), current_app.config["CURRENT_USER"])
