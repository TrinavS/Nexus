import csv
import io
from flask import Blueprint, Response, abort, current_app, request

from .. import inventory, billing
from ..db import get_db
from ..timefmt import day_label

inventory_bp = Blueprint("inventory", __name__, url_prefix="/api/inventory")


def _body():
    return request.get_json(silent=True) or {}


@inventory_bp.get("/summary")
def summary():
    return inventory.get_dashboard_summary(get_db())


# --- Products ---
@inventory_bp.get("/products")
def list_products():
    q = request.args.get("q", "").strip()
    category = request.args.get("category")
    status = request.args.get("status", "active")
    low_stock = request.args.get("lowStock") == "true"
    limit = min(request.args.get("limit", 100, type=int), 500)
    offset = max(request.args.get("offset", 0, type=int), 0)
    filters = {}
    if q:
        filters["q"] = q
    if category:
        filters["category"] = category
    if status and status != "all":
        filters["status"] = status
    if low_stock:
        filters["low_stock"] = True
    return inventory.list_products(get_db(), filters, limit, offset)


@inventory_bp.post("/products")
def create_product():
    b = _body()
    required = ["sku", "name"]
    for field in required:
        if not b.get(field):
            abort(400, f"{field} is required")
    if len(b["sku"]) > 40:
        abort(400, "SKU must be 40 characters or fewer")
    if len(b["name"]) > 120:
        abort(400, "Name must be 120 characters or fewer")
    if get_db().execute("SELECT 1 FROM products WHERE sku = ?", (b["sku"].strip(),)).fetchone():
        abort(409, "A product with this SKU already exists")
    billing.enforce(get_db(), "contacts")
    return inventory.create_product(get_db(), {
        "sku": b["sku"].strip().upper(),
        "name": b["name"].strip(),
        "description": b.get("description", "").strip(),
        "category": b.get("category", "").strip(),
        "unitCost": float(b.get("unitCost", 0)),
        "salePrice": float(b.get("salePrice", 0)),
        "reorderPoint": int(b.get("reorderPoint", 10)),
        "reorderQty": int(b.get("reorderQty", 50)),
        "supplierId": b.get("supplierId"),
        "status": b.get("status", "active"),
    }, current_app.config["CURRENT_USER"]), 201


@inventory_bp.get("/products/<int:product_id>")
def get_product(product_id):
    product = inventory.get_product(get_db(), product_id)
    if not product:
        abort(404, "Product not found")
    movements = inventory.get_stock_movements(get_db(), product_id, limit=20)
    product["recentMovements"] = movements["movements"]
    return product


@inventory_bp.put("/products/<int:product_id>")
def update_product(product_id):
    b = _body()
    product = inventory.update_product(get_db(), product_id, b, current_app.config["CURRENT_USER"])
    if not product:
        abort(404, "Product not found")
    return product


@inventory_bp.delete("/products/<int:product_id>")
def delete_product(product_id):
    if inventory.delete_product(get_db(), product_id, current_app.config["CURRENT_USER"]):
        return {"deleted": product_id}
    abort(404, "Product not found")


# --- Stock Levels ---
@inventory_bp.get("/stock")
def stock_levels():
    q = request.args.get("q", "").strip()
    low_stock = request.args.get("lowStock") == "true"
    db = get_db()
    where, args = ["p.status = 'active'"], []
    if q:
        where.append("(p.sku LIKE ? OR p.name LIKE ?)")
        args += [f"%{q}%"] * 2
    if low_stock:
        where.append("sl.quantity_available <= p.reorder_point")
    clause = " WHERE " + " AND ".join(where)
    rows = db.execute(f"""
        SELECT p.*, sl.quantity_on_hand, sl.quantity_reserved, sl.quantity_available, sl.last_counted_at
        FROM products p
        JOIN stock_levels sl ON sl.product_id = p.id
        {clause}
        ORDER BY p.name
    """, args).fetchall()
    return {"stock": [inventory.serialize_product(r, r) for r in rows]}


@inventory_bp.post("/stock/<int:product_id>/adjust")
def adjust_stock(product_id):
    b = _body()
    delta = b.get("delta")
    reason = b.get("reason", "").strip()
    reference_id = b.get("referenceId")
    reference_type = b.get("referenceType")
    unit_cost = b.get("unitCost")
    if delta is None or delta == 0:
        abort(400, "Delta must be a non-zero number")
    if not reason:
        abort(400, "Reason is required")
    try:
        result = inventory.adjust_stock(get_db(), product_id, int(delta), reason, reference_id, reference_type, unit_cost)
        return result
    except ValueError as e:
        abort(400, str(e))


# --- Stock Movements ---
@inventory_bp.get("/movements")
def stock_movements():
    product_id = request.args.get("productId", type=int)
    limit = min(request.args.get("limit", 100, type=int), 500)
    offset = max(request.args.get("offset", 0, type=int), 0)
    return inventory.get_stock_movements(get_db(), product_id, limit, offset)


@inventory_bp.get("/movements/export")
def export_movements():
    product_id = request.args.get("productId", type=int)
    movements = inventory.get_stock_movements(get_db(), product_id, limit=5000)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Date", "Product", "SKU", "Type", "Quantity", "Reason", "Reference", "Unit Cost", "Created By"])
    for m in movements["movements"]:
        prod = m.get("product", {})
        w.writerow([
            day_label(m["created"]).split(",")[0],
            prod.get("name", ""),
            prod.get("sku", ""),
            m["type"],
            m["quantity"],
            m["reason"],
            f'{m.get("referenceType", "")}:{m.get("referenceId", "")}' if m.get("referenceId") else "",
            m.get("unitCost") or "",
            m["createdBy"],
        ])
    filename = f"stock-movements-{product_id}.csv" if product_id else "stock-movements.csv"
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# --- Low Stock ---
@inventory_bp.get("/low-stock")
def low_stock():
    return {"products": inventory.get_low_stock(get_db())}


# --- Suppliers ---
@inventory_bp.get("/suppliers")
def list_suppliers():
    status = request.args.get("status", "active")
    db = get_db()
    where = "status = ?" if status != "all" else "1=1"
    rows = db.execute(f"SELECT * FROM suppliers WHERE {where} ORDER BY name", (status,) if status != "all" else ()).fetchall()
    return {"suppliers": [inventory.serialize_supplier(r) for r in rows]}


@inventory_bp.post("/suppliers")
def create_supplier():
    b = _body()
    if not b.get("name") or not b["name"].strip():
        abort(400, "Supplier name is required")
    return inventory.create_supplier(get_db(), {
        "name": b["name"].strip(),
        "contactName": b.get("contactName", "").strip(),
        "email": b.get("email", "").strip(),
        "phone": b.get("phone", "").strip(),
        "address": b.get("address", "").strip(),
        "leadTimeDays": int(b.get("leadTimeDays", 7)),
        "paymentTerms": b.get("paymentTerms", "Net 30"),
        "status": b.get("status", "active"),
        "notes": b.get("notes", "").strip(),
    }, current_app.config["CURRENT_USER"]), 201


@inventory_bp.get("/suppliers/<int:supplier_id>")
def get_supplier(supplier_id):
    row = get_db().execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if not row:
        abort(404, "Supplier not found")
    return inventory.serialize_supplier(row)


@inventory_bp.put("/suppliers/<int:supplier_id>")
def update_supplier(supplier_id):
    b = _body()
    supplier = inventory.update_supplier(get_db(), supplier_id, b, current_app.config["CURRENT_USER"])
    if not supplier:
        abort(404, "Supplier not found")
    return supplier


@inventory_bp.delete("/suppliers/<int:supplier_id>")
def delete_supplier(supplier_id):
    if inventory.delete_supplier(get_db(), supplier_id, current_app.config["CURRENT_USER"]):
        return {"deleted": supplier_id}
    abort(404, "Supplier not found")


# --- Purchase Orders ---
@inventory_bp.get("/purchase-orders")
def list_purchase_orders():
    status = request.args.get("status")
    supplier_id = request.args.get("supplierId", type=int)
    limit = min(request.args.get("limit", 100, type=int), 500)
    offset = max(request.args.get("offset", 0, type=int), 0)
    return inventory.list_purchase_orders(get_db(), status, supplier_id, limit, offset)


@inventory_bp.post("/purchase-orders")
def create_purchase_order():
    b = _body()
    supplier_id = b.get("supplierId")
    items = b.get("items", [])
    notes = b.get("notes", "").strip()
    if not supplier_id:
        abort(400, "Supplier is required")
    if not items:
        abort(400, "At least one item is required")
    for i, item in enumerate(items):
        if not item.get("productId") or not item.get("quantity") or not item.get("unitCost"):
            abort(400, f"Item {i+1}: productId, quantity, and unitCost are required")
    return inventory.create_purchase_order(get_db(), supplier_id, items, notes, current_app.config["CURRENT_USER"]), 201


@inventory_bp.get("/purchase-orders/<int:po_id>")
def get_purchase_order(po_id):
    po = inventory.get_purchase_order(get_db(), po_id)
    if not po:
        abort(404, "Purchase order not found")
    return po


@inventory_bp.post("/purchase-orders/<int:po_id>/receive")
def receive_purchase_order(po_id):
    b = _body()
    receipts = b.get("receipts", [])
    if not receipts:
        abort(400, "At least one receipt line is required")
    try:
        return inventory.receive_purchase_order(get_db(), po_id, receipts, current_app.config["CURRENT_USER"])
    except ValueError as e:
        abort(400, str(e))


# --- Reservations ---
@inventory_bp.post("/reservations")
def create_reservation():
    b = _body()
    product_id = b.get("productId")
    order_id = b.get("orderId")
    order_type = b.get("orderType", "sale")
    quantity = b.get("quantity")
    expires_hours = b.get("expiresHours", 48)
    if not product_id or not order_id or not quantity:
        abort(400, "productId, orderId, and quantity are required")
    try:
        res_id = inventory.reserve_stock(get_db(), product_id, order_id, order_type, int(quantity), int(expires_hours))
        return {"reservationId": res_id}
    except ValueError as e:
        abort(400, str(e))


@inventory_bp.post("/reservations/<int:reservation_id>/release")
def release_reservation(reservation_id):
    try:
        inventory.release_reservation(get_db(), reservation_id, current_app.config["CURRENT_USER"])
        return {"released": reservation_id}
    except ValueError as e:
        abort(400, str(e))


@inventory_bp.post("/reservations/fulfill")
def fulfill_reservation():
    b = _body()
    order_id = b.get("orderId")
    order_type = b.get("orderType", "sale")
    if not order_id:
        abort(400, "orderId is required")
    count = inventory.fulfill_reservation(get_db(), order_id, order_type, current_app.config["CURRENT_USER"])
    return {"fulfilled": count}


# --- AI Reorder Suggestions ---
@inventory_bp.get("/ai/reorder-suggestions")
def reorder_suggestions():
    return inventory.suggest_reorders(get_db())


# --- Categories ---
@inventory_bp.get("/categories")
def categories():
    rows = get_db().execute("SELECT DISTINCT category FROM products WHERE category != '' ORDER BY category").fetchall()
    return {"categories": [r["category"] for r in rows]}