from flask import Blueprint, abort, current_app, request

from .. import audit, inventory, orders
from ..db import get_db

orders_bp = Blueprint("orders", __name__, url_prefix="/api/orders")


@orders_bp.get("/state")
def get_state():
    """Everything the Orders page shows. `empty` means nothing was ever saved here, so the page may upload what it has."""
    return orders.read(get_db())


@orders_bp.post("/sync")
def sync():
    """Save what one person changed. Changes are merged field by field with whatever others saved; the reply carries the merged state."""
    db = get_db()
    before = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    try:
        out = orders.sync(db, request.get_json(silent=True) or {}, current_app.config["CURRENT_USER"])
        inventory.reconcile_catalog_stock(db, current_app.config["CURRENT_USER"])
    except orders.OrdersError as e:
        abort(e.status, str(e))
    after = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    if after != before:
        audit.log(db, current_app.config["CURRENT_USER"], "Orders", "Orders changed", "Orders", "Success", f"{before} → {after} orders", "file", None, "data")
    out["state"] = orders.read(db)
    return out


@orders_bp.delete("/sample")
def delete_sample():
    """Remove the example orders the page starts with. Orders you added yourself are never touched."""
    db = get_db()
    n = orders.remove_samples(db)
    if n:
        audit.log(db, current_app.config["CURRENT_USER"], "Orders", "Sample orders removed", "Orders", "Success", f"{n} sample orders removed", "trash", None, "data")
    return {"removed": n, **orders.read(db)}
