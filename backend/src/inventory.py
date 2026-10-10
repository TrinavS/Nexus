"""Inventory management: products, stock levels, movements, suppliers, purchase orders, reservations."""
from datetime import datetime, timedelta

from . import audit
from .timefmt import now_iso


def serialize_product(r, stock=None):
    """Convert product row to API format with optional stock info."""
    out = {
        "id": r["id"],
        "sku": r["sku"],
        "name": r["name"],
        "description": r["description"],
        "category": r["category"],
        "unitCost": r["unit_cost"],
        "salePrice": r["sale_price"],
        "reorderPoint": r["reorder_point"],
        "reorderQty": r["reorder_qty"],
        "supplierId": r["supplier_id"],
        "status": r["status"],
        "created": r["created_at"],
        "updated": r["updated_at"],
    }
    if stock:
        out.update({
            "quantityOnHand": stock["quantity_on_hand"],
            "quantityReserved": stock["quantity_reserved"],
            "quantityAvailable": stock["quantity_available"],
            "lastCounted": stock["last_counted_at"] if "last_counted_at" in stock.keys() else None,
            "isLowStock": stock["quantity_available"] <= r["reorder_point"],
        })
    return out


def serialize_supplier(r):
    return {
        "id": r["id"],
        "name": r["name"],
        "contactName": r["contact_name"],
        "email": r["email"],
        "phone": r["phone"],
        "address": r["address"],
        "leadTimeDays": r["lead_time_days"],
        "paymentTerms": r["payment_terms"],
        "status": r["status"],
        "notes": r["notes"],
        "created": r["created_at"],
        "updated": r["updated_at"],
    }


def serialize_po(r, items=None):
    out = {
        "id": r["id"],
        "poNumber": r["po_number"],
        "supplierId": r["supplier_id"],
        "status": r["status"],
        "expectedDate": r["expected_date"],
        "receivedDate": r["received_date"],
        "totalAmount": r["total_amount"],
        "notes": r["notes"],
        "createdBy": r["created_by"],
        "created": r["created_at"],
        "updated": r["updated_at"],
    }
    if items:
        out["items"] = items
    return out


def serialize_po_item(r, product=None):
    out = {
        "id": r["id"],
        "poId": r["po_id"],
        "productId": r["product_id"],
        "quantityOrdered": r["quantity_ordered"],
        "quantityReceived": r["quantity_received"],
        "unitCost": r["unit_cost"],
        "receivedAt": r["received_at"],
    }
    if product:
        out["product"] = {"id": product["id"], "sku": product["sku"], "name": product["name"]}
    return out


def serialize_movement(r, product=None):
    out = {
        "id": r["id"],
        "productId": r["product_id"],
        "type": r["type"],
        "quantity": r["quantity"],
        "reason": r["reason"],
        "referenceId": r["reference_id"],
        "referenceType": r["reference_type"],
        "unitCost": r["unit_cost"],
        "createdBy": r["created_by"],
        "created": r["created_at"],
    }
    if product:
        out["product"] = {"id": product["id"], "sku": product["sku"], "name": product["name"]}
    return out


def serialize_reservation(r, product=None):
    out = {
        "id": r["id"],
        "productId": r["product_id"],
        "orderId": r["order_id"],
        "orderType": r["order_type"],
        "quantity": r["quantity"],
        "status": r["status"],
        "expiresAt": r["expires_at"],
        "created": r["created_at"],
        "releasedAt": r["released_at"],
    }
    if product:
        out["product"] = {"id": product["id"], "sku": product["sku"], "name": product["name"]}
    return out


_PRODUCT_UPDATE_FIELDS = {
    "name": "name", "description": "description", "category": "category",
    "unitCost": "unit_cost", "salePrice": "sale_price", "reorderPoint": "reorder_point",
    "reorderQty": "reorder_qty", "supplierId": "supplier_id", "status": "status",
}

_SUPPLIER_UPDATE_FIELDS = {
    "name": "name", "contactName": "contact_name", "email": "email", "phone": "phone",
    "address": "address", "leadTimeDays": "lead_time_days", "paymentTerms": "payment_terms",
    "status": "status", "notes": "notes",
}


def _change_fields(data, mapping):
    """Map incoming camelCase payload keys to database columns, accepting snake_case too."""
    columns = set(mapping.values())
    return {mapping[k]: v for k, v in data.items() if k in mapping} | {k: v for k, v in data.items() if k in columns}


def _user():
    from flask import current_app
    return current_app.config["CURRENT_USER"]


def _record(db, action, target, detail, icon="box", category="action"):
    audit.log(db, _user(), "Inventory", action, target, "Success", detail, icon, None, category)


def get_product(db, product_id):
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        return None
    stock = db.execute("SELECT * FROM stock_levels WHERE product_id = ?", (product_id,)).fetchone()
    return serialize_product(row, stock)


def get_product_by_sku(db, sku):
    row = db.execute("SELECT * FROM products WHERE sku = ?", (sku,)).fetchone()
    if row is None:
        return None
    stock = db.execute("SELECT * FROM stock_levels WHERE product_id = ?", (row["id"],)).fetchone()
    return serialize_product(row, stock)


def list_products(db, filters=None, limit=100, offset=0):
    """List products with optional filters: q (search), category, status, low_stock."""
    where, args = [], []
    if filters:
        if q := filters.get("q", "").strip():
            where.append("(sku LIKE ? OR name LIKE ? OR description LIKE ?)")
            args += [f"%{q}%"] * 3
        if category := filters.get("category"):
            where.append("category = ?")
            args.append(category)
        if status := filters.get("status"):
            where.append("status = ?")
            args.append(status)
        if filters.get("low_stock"):
            where.append("""
                id IN (
                    SELECT product_id FROM stock_levels
                    JOIN products ON products.id = stock_levels.product_id
                    WHERE quantity_available <= reorder_point
                )
            """)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(f"SELECT COUNT(*) FROM products{clause}", args).fetchone()[0]
    rows = db.execute(
        f"SELECT * FROM products{clause} ORDER BY name LIMIT ? OFFSET ?",
        [*args, limit, offset]
    ).fetchall()
    
    product_ids = [r["id"] for r in rows]
    stock_map = {}
    if product_ids:
        marks = ",".join("?" * len(product_ids))
        stock_rows = db.execute(
            f"SELECT * FROM stock_levels WHERE product_id IN ({marks})", product_ids
        ).fetchall()
        stock_map = {r["product_id"]: r for r in stock_rows}
    
    products = [serialize_product(r, stock_map.get(r["id"])) for r in rows]
    return {"products": products, "total": total}


def create_product(db, data, user):
    now = now_iso()
    cur = db.execute(
        "INSERT INTO products (sku, name, description, category, unit_cost, sale_price, "
        "reorder_point, reorder_qty, supplier_id, status, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (data["sku"], data["name"], data.get("description", ""), data.get("category", ""),
         data.get("unitCost", 0), data.get("salePrice", 0), data.get("reorderPoint", 10),
         data.get("reorderQty", 50), data.get("supplierId"), data.get("status", "active"), now, now)
    )
    product_id = cur.lastrowid
    db.execute(
        "INSERT INTO stock_levels (product_id, quantity_on_hand, quantity_reserved, quantity_available, updated_at) "
        "VALUES (?,0,0,0,?)",
        (product_id, now)
    )
    db.commit()
    _record(db, "Product created", data["sku"], f"{data['name']} · {data.get('category', '')}")
    return get_product(db, product_id)


def update_product(db, product_id, data, user):
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        return None
    now = now_iso()
    fields = _change_fields(data, _PRODUCT_UPDATE_FIELDS)
    if not fields:
        return get_product(db, product_id)
    fields["updated_at"] = now
    cols = ", ".join(f"{k} = ?" for k in fields)
    db.execute(f"UPDATE products SET {cols} WHERE id = ?", [*fields.values(), product_id])
    db.commit()
    _record(db, "Product updated", row["sku"], f"Updated: {', '.join(fields.keys())}")
    return get_product(db, product_id)


def delete_product(db, product_id, user):
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        return False
    now = now_iso()
    db.execute("UPDATE products SET status = 'discontinued', updated_at = ? WHERE id = ?", (now, product_id))
    db.commit()
    _record(db, "Product discontinued", row["sku"], f"{row['name']} marked as discontinued")
    return True


def adjust_stock(db, product_id, delta, reason, reference_id=None, reference_type=None, unit_cost=None, user=None):
    """Core stock adjustment: updates stock_levels and logs movement."""
    if user is None:
        user = _user()
    
    now = now_iso()
    stock = db.execute("SELECT * FROM stock_levels WHERE product_id = ?", (product_id,)).fetchone()
    if stock is None:
        db.execute(
            "INSERT INTO stock_levels (product_id, quantity_on_hand, quantity_reserved, quantity_available, updated_at) "
            "VALUES (?,?,?,?,?)",
            (product_id, max(0, delta), 0, max(0, delta), now)
        )
        new_on_hand = max(0, delta)
        new_available = max(0, delta)
    else:
        new_on_hand = max(0, stock["quantity_on_hand"] + delta)
        new_available = max(0, new_on_hand - stock["quantity_reserved"])
        db.execute(
            "UPDATE stock_levels SET quantity_on_hand = ?, quantity_available = ?, updated_at = ? WHERE product_id = ?",
            (new_on_hand, new_available, now, product_id)
        )
    
    product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    
    db.execute(
        "INSERT INTO stock_movements (product_id, type, quantity, reason, reference_id, reference_type, unit_cost, created_by, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        (product_id, "in" if delta > 0 else "out" if delta < 0 else "adjustment",
         abs(delta), reason, reference_id, reference_type, unit_cost, user, now)
    )
    db.commit()
    
    is_low = new_available <= (product["reorder_point"] if product else 10)
    _record(db, f"Stock {'' if delta > 0 else 'reduction' if delta < 0 else 'adjustment'}",
            product["sku"] if product else str(product_id),
            f"{'Added' if delta > 0 else 'Removed' if delta < 0 else 'Adjusted'} {abs(delta)} units. "
            f"New on hand: {new_on_hand}, Available: {new_available}. Reason: {reason}",
            "box" if delta > 0 else "archive" if delta < 0 else "edit",
            "action")
    
    if is_low and product:
        _record(db, "Low stock alert", product["sku"],
                f"{product['name']} is at or below reorder point ({new_available} available, reorder at {product['reorder_point']})",
                "alert", "data")
    
    return {"quantityOnHand": new_on_hand, "quantityAvailable": new_available, "isLowStock": is_low}


def reserve_stock(db, product_id, order_id, order_type, quantity, expires_hours=48, user=None):
    if user is None:
        user = _user()
    
    stock = db.execute("SELECT * FROM stock_levels WHERE product_id = ?", (product_id,)).fetchone()
    if not stock or stock["quantity_available"] < quantity:
        raise ValueError(f"Insufficient stock available. Requested: {quantity}, Available: {stock['quantity_available'] if stock else 0}")
    
    now = now_iso()
    expires_at = (datetime.now() + timedelta(hours=expires_hours)).isoformat(timespec="seconds")
    
    db.execute(
        "UPDATE stock_levels SET quantity_reserved = quantity_reserved + ?, quantity_available = quantity_available - ?, updated_at = ? WHERE product_id = ?",
        (quantity, quantity, now, product_id)
    )
    
    cur = db.execute(
        "INSERT INTO inventory_reservations (product_id, order_id, order_type, quantity, status, expires_at, created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (product_id, order_id, order_type, quantity, "active", expires_at, now)
    )
    db.commit()
    
    _record(db, "Inventory reserved", order_id,
            f"Reserved {quantity} units for {order_type} order {order_id}", "lock", "action")
    
    return cur.lastrowid


def release_reservation(db, reservation_id, user=None):
    if user is None:
        user = _user()
    
    now = now_iso()
    res = db.execute("SELECT * FROM inventory_reservations WHERE id = ?", (reservation_id,)).fetchone()
    if not res or res["status"] != "active":
        raise ValueError("Reservation not found or already released")
    
    db.execute(
        "UPDATE stock_levels SET quantity_reserved = quantity_reserved - ?, quantity_available = quantity_available + ?, updated_at = ? WHERE product_id = ?",
        (res["quantity"], res["quantity"], now, res["product_id"])
    )
    db.execute(
        "UPDATE inventory_reservations SET status = 'released', released_at = ? WHERE id = ?",
        (now, reservation_id)
    )
    db.commit()
    
    _record(db, "Reservation released", res["order_id"],
            f"Released {res['quantity']} units for {res['order_type']} order {res['order_id']}", "unlock", "action")
    
    return True


def fulfill_reservation(db, order_id, order_type, user=None):
    if user is None:
        user = _user()
    
    now = now_iso()
    reservations = db.execute(
        "SELECT * FROM inventory_reservations WHERE order_id = ? AND order_type = ? AND status = 'active'",
        (order_id, order_type)
    ).fetchall()
    
    for res in reservations:
        db.execute(
            "UPDATE stock_levels SET quantity_reserved = quantity_reserved - ?, updated_at = ? WHERE product_id = ?",
            (res["quantity"], now, res["product_id"])
        )
        db.execute(
            "UPDATE inventory_reservations SET status = 'fulfilled', released_at = ? WHERE id = ?",
            (now, res["id"])
        )
    
    db.commit()
    
    if reservations:
        _record(db, "Order fulfilled", order_id,
                f"Fulfilled {len(reservations)} reservations for {order_type} order {order_id}", "check", "action")
    
    return len(reservations)


def get_low_stock(db):
    rows = db.execute("""
        SELECT p.*, s.quantity_on_hand, s.quantity_reserved, s.quantity_available, s.last_counted_at
        FROM products p
        JOIN stock_levels s ON s.product_id = p.id
        WHERE p.status = 'active' AND s.quantity_available <= p.reorder_point
        ORDER BY s.quantity_available ASC
    """).fetchall()
    return [serialize_product(r, r) for r in rows]


def get_stock_movements(db, product_id=None, limit=100, offset=0):
    where, args = [], []
    if product_id:
        where.append("product_id = ?")
        args.append(product_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(f"SELECT COUNT(*) FROM stock_movements{clause}", args).fetchone()[0]
    rows = db.execute(
        f"SELECT * FROM stock_movements{clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        [*args, limit, offset]
    ).fetchall()
    
    product_ids = list(set(r["product_id"] for r in rows))
    product_map = {}
    if product_ids:
        marks = ",".join("?" * len(product_ids))
        products = db.execute(f"SELECT id, sku, name FROM products WHERE id IN ({marks})", product_ids).fetchall()
        product_map = {p["id"]: p for p in products}
    
    return {"movements": [serialize_movement(r, product_map.get(r["product_id"])) for r in rows], "total": total}


def create_supplier(db, data, user):
    now = now_iso()
    cur = db.execute(
        "INSERT INTO suppliers (name, contact_name, email, phone, address, lead_time_days, payment_terms, status, notes, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (data["name"], data.get("contactName", ""), data.get("email", ""), data.get("phone", ""),
         data.get("address", ""), data.get("leadTimeDays", 7), data.get("paymentTerms", "Net 30"),
         data.get("status", "active"), data.get("notes", ""), now, now)
    )
    db.commit()
    _record(db, "Supplier created", data["name"], f"Lead time: {data.get('leadTimeDays', 7)} days")
    return serialize_supplier(db.execute("SELECT * FROM suppliers WHERE id = ?", (cur.lastrowid,)).fetchone())


def update_supplier(db, supplier_id, data, user):
    row = db.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if not row:
        return None
    now = now_iso()
    fields = _change_fields(data, _SUPPLIER_UPDATE_FIELDS)
    if not fields:
        return serialize_supplier(row)
    fields["updated_at"] = now
    cols = ", ".join(f"{k} = ?" for k in fields)
    db.execute(f"UPDATE suppliers SET {cols} WHERE id = ?", [*fields.values(), supplier_id])
    db.commit()
    _record(db, "Supplier updated", row["name"], f"Updated: {', '.join(fields.keys())}")
    return serialize_supplier(db.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone())


def delete_supplier(db, supplier_id, user):
    row = db.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
    if not row:
        return False
    db.execute("UPDATE suppliers SET status = 'inactive', updated_at = ? WHERE id = ?", (now_iso(), supplier_id))
    db.commit()
    _record(db, "Supplier deactivated", row["name"], "")
    return True


def create_purchase_order(db, supplier_id, items, notes, user):
    """items: list of line items, accepting camelCase (productId/unitCost) or snake_case (product_id/unit_cost)."""
    now = now_iso()
    year = datetime.now().year
    seq = db.execute("SELECT COUNT(*) FROM purchase_orders").fetchone()[0] + 1
    po_number = f"PO-{year}-{seq:04d}"

    def line(item):
        product_id = item.get("product_id", item.get("productId"))
        unit_cost = item.get("unit_cost", item.get("unitCost"))
        return product_id, item.get("quantity"), unit_cost

    lines = [line(item) for item in items]
    total = sum(quantity * unit_cost for _, quantity, unit_cost in lines)

    cur = db.execute(
        "INSERT INTO purchase_orders (po_number, supplier_id, status, total_amount, notes, created_by, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (po_number, supplier_id, "draft", total, notes, user, now, now)
    )
    po_id = cur.lastrowid

    for product_id, quantity, unit_cost in lines:
        db.execute(
            "INSERT INTO purchase_order_items (po_id, product_id, quantity_ordered, unit_cost) VALUES (?,?,?,?)",
            (po_id, product_id, quantity, unit_cost)
        )

    db.commit()
    _record(db, "Purchase order created", po_number,
            f"Supplier ID: {supplier_id} · {len(lines)} items · ${total:,.2f}", "file", "action")
    return get_purchase_order(db, po_id)


def get_purchase_order(db, po_id):
    po = db.execute("SELECT * FROM purchase_orders WHERE id = ?", (po_id,)).fetchone()
    if not po:
        return None
    items = db.execute("SELECT * FROM purchase_order_items WHERE po_id = ?", (po_id,)).fetchall()
    product_ids = [i["product_id"] for i in items]
    product_map = {}
    if product_ids:
        marks = ",".join("?" * len(product_ids))
        products = db.execute(f"SELECT id, sku, name FROM products WHERE id IN ({marks})", product_ids).fetchall()
        product_map = {p["id"]: p for p in products}
    serialized_items = [serialize_po_item(i, product_map.get(i["product_id"])) for i in items]
    return serialize_po(po, serialized_items)


def list_purchase_orders(db, status=None, supplier_id=None, limit=100, offset=0):
    where, args = [], []
    if status:
        where.append("status = ?")
        args.append(status)
    if supplier_id:
        where.append("supplier_id = ?")
        args.append(supplier_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    total = db.execute(f"SELECT COUNT(*) FROM purchase_orders{clause}", args).fetchone()[0]
    rows = db.execute(
        f"SELECT * FROM purchase_orders{clause} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        [*args, limit, offset]
    ).fetchall()
    return {"purchaseOrders": [serialize_po(r) for r in rows], "total": total}


def receive_purchase_order(db, po_id, receipts, user):
    """receipts: list of line receipts, accepting camelCase (productId/quantity) or snake_case (product_id/quantity_received)."""
    now = now_iso()
    po = db.execute("SELECT * FROM purchase_orders WHERE id = ?", (po_id,)).fetchone()
    if not po:
        raise ValueError("Purchase order not found")
    if po["status"] in ("received", "cancelled"):
        raise ValueError(f"Cannot receive a {po['status']} purchase order")

    items = db.execute("SELECT * FROM purchase_order_items WHERE po_id = ?", (po_id,)).fetchall()
    item_map = {i["product_id"]: i for i in items}

    def line(receipt):
        product_id = receipt.get("product_id", receipt.get("productId"))
        qty = receipt.get("quantity_received", receipt.get("quantity"))
        return product_id, qty

    lines = [line(receipt) for receipt in receipts]

    total_received_value = 0
    for product_id, qty_received in lines:
        item = item_map.get(product_id)
        if not item:
            continue
        new_received = min(item["quantity_received"] + qty_received, item["quantity_ordered"])
        db.execute(
            "UPDATE purchase_order_items SET quantity_received = ?, received_at = ? WHERE id = ?",
            (new_received, now, item["id"])
        )
        adjust_stock(db, product_id, qty_received, "purchase", po["po_number"], "purchase_order", item["unit_cost"], user)
        total_received_value += qty_received * item["unit_cost"]

    all_received = all(item_map[pid]["quantity_ordered"] <= item_map[pid]["quantity_received"] + sum(
        q for p, q in lines if p == pid) for pid in item_map)
    partially_received = any(q > 0 for _, q in lines)

    new_status = "received" if all_received else "partially_received" if partially_received else po["status"]
    received_date = now if new_status == "received" else po["received_date"]

    db.execute(
        "UPDATE purchase_orders SET status = ?, received_date = ?, updated_at = ? WHERE id = ?",
        (new_status, received_date, now, po_id)
    )
    db.commit()

    _record(db, "Purchase order received", po["po_number"],
            f"Received {len(lines)} line items · ${total_received_value:,.2f}", "inbox", "action")

    return get_purchase_order(db, po_id)


def suggest_reorders(db):
    """AI-ready: compute suggested PO quantities per supplier based on velocity and lead time."""
    low_stock = get_low_stock(db)
    if not low_stock:
        return {"suggestions": [], "message": "No products below reorder point"}
    
    supplier_groups = {}
    for product in low_stock:
        supplier_id = product.get("supplierId")
        if not supplier_id:
            continue
        supplier = db.execute("SELECT * FROM suppliers WHERE id = ?", (supplier_id,)).fetchone()
        if not supplier:
            continue
        key = supplier_id
        if key not in supplier_groups:
            supplier_groups[key] = {"supplier": serialize_supplier(supplier), "items": []}
        
        suggested_qty = max(product["reorderQty"], product["reorderPoint"] * 2 - product["quantityAvailable"])
        supplier_groups[key]["items"].append({
            "productId": product["id"],
            "sku": product["sku"],
            "name": product["name"],
            "currentStock": product["quantityAvailable"],
            "reorderPoint": product["reorderPoint"],
            "suggestedQty": suggested_qty,
            "estimatedCost": round(suggested_qty * product["unitCost"], 2),
            "leadTimeDays": supplier["lead_time_days"],
        })
    
    suggestions = list(supplier_groups.values())
    for s in suggestions:
        s["totalEstimatedCost"] = round(sum(i["estimatedCost"] for i in s["items"]), 2)
    
    return {"suggestions": suggestions, "message": f"Generated {len(suggestions)} supplier recommendations"}


def get_dashboard_summary(db):
    """Summary stats for inventory dashboard."""
    total_products = db.execute("SELECT COUNT(*) FROM products WHERE status = 'active'").fetchone()[0]
    low_stock_count = db.execute("""
        SELECT COUNT(*) FROM products p
        JOIN stock_levels s ON s.product_id = p.id
        WHERE p.status = 'active' AND s.quantity_available <= p.reorder_point
    """).fetchone()[0]
    pending_pos = db.execute("SELECT COUNT(*) FROM purchase_orders WHERE status IN ('draft', 'ordered', 'partially_received')").fetchone()[0]
    stock_value = db.execute("""
        SELECT COALESCE(SUM(s.quantity_on_hand * p.unit_cost), 0)
        FROM products p JOIN stock_levels s ON s.product_id = p.id
        WHERE p.status = 'active'
    """).fetchone()[0]
    active_reservations = db.execute("SELECT COUNT(*) FROM inventory_reservations WHERE status = 'active'").fetchone()[0]
    
    return {
        "totalProducts": total_products,
        "lowStockCount": low_stock_count,
        "pendingPurchaseOrders": pending_pos,
        "stockValue": round(stock_value, 2),
        "activeReservations": active_reservations,
    }