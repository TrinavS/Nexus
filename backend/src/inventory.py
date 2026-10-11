"""Location-level stock balances, adjustment ledger, transfers, and low-stock alerts."""
import math
import re
import secrets

from . import audit
from .timefmt import ago, now_iso

DEFAULT_LOCATIONS = (
    ("MAIN", "Main Warehouse", ""),
    ("EAST", "East Distribution Center", ""),
)
REASONS = ("Received", "Damaged", "Return", "Cycle count", "Other")
MAX_QUANTITY = 1_000_000


class InventoryError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _text(value, label, limit, required=False):
    value = str(value or "").strip()
    if required and not value:
        raise InventoryError(f"{label} is required.")
    if len(value) > limit:
        raise InventoryError(f"{label} must be {limit} characters or fewer.")
    return value


def _integer(value, label, low=0, high=MAX_QUANTITY):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise InventoryError(f"{label} must be a whole number from {low} to {high}.")
    return value


def _locations(db, active_only=True):
    where = " WHERE active = 1" if active_only else ""
    return db.execute(f"SELECT * FROM inventory_locations{where} ORDER BY id").fetchall()


def _alert(db, product_id, location_id):
    balance = db.execute(
        "SELECT b.quantity, b.reorder_point, p.name, p.sku, l.name AS location_name "
        "FROM inventory_balances b JOIN products p ON p.id=b.product_id "
        "JOIN inventory_locations l ON l.id=b.location_id WHERE b.product_id=? AND b.location_id=?",
        (product_id, location_id),
    ).fetchone()
    if not balance:
        return
    active = int(balance["reorder_point"] > 0 and balance["quantity"] <= balance["reorder_point"])
    previous = db.execute("SELECT active FROM inventory_alerts WHERE product_id=? AND location_id=?", (product_id, location_id)).fetchone()
    was_active = bool(previous["active"]) if previous else False
    now = now_iso()
    db.execute(
        "INSERT INTO inventory_alerts (product_id, location_id, active, updated_at) VALUES (?,?,?,?) "
        "ON CONFLICT(product_id, location_id) DO UPDATE SET active=excluded.active, updated_at=excluded.updated_at",
        (product_id, location_id, active, now),
    )
    if active and not was_active:
        db.execute(
            "INSERT INTO notifications (level, title, body, link, created_at) VALUES (?,?,?,?,?)",
            ("warning", "Low stock: " + balance["name"],
             f"{balance['sku']} has {balance['quantity']} units at {balance['location_name']} (reorder at {balance['reorder_point']}).",
             "/inventory", now),
        )


def _nothing_to_backfill(db):
    """True when every default warehouse exists and every product has a balance at every warehouse."""
    have = {r[0] for r in db.execute("SELECT code FROM inventory_locations")}
    if not {code for code, _, _ in DEFAULT_LOCATIONS} <= have:
        return False
    missing = db.execute(
        "SELECT 1 FROM products p CROSS JOIN inventory_locations l LEFT JOIN inventory_balances b "
        "ON b.product_id = p.id AND b.location_id = l.id WHERE b.product_id IS NULL LIMIT 1").fetchone()
    return missing is None


def ensure(db, commit=True):
    """Create starter warehouses and backfill balances while preserving existing catalog totals."""
    now = now_iso()
    if _nothing_to_backfill(db):      # the common case, and every request runs this: one query instead of several per product
        return
    db.executemany(
        "INSERT OR IGNORE INTO inventory_locations (code, name, address, created_at) VALUES (?,?,?,?)",
        [(code, name, address, now) for code, name, address in DEFAULT_LOCATIONS],
    )
    locations = _locations(db)
    main = next((row for row in locations if row["code"] == "MAIN"), locations[0] if locations else None)
    others = [row for row in locations if main and row["id"] != main["id"]]

    for product in db.execute("SELECT * FROM products ORDER BY id").fetchall():
        existing = {r["location_id"] for r in db.execute("SELECT location_id FROM inventory_balances WHERE product_id=?", (product["id"],))}
        if not existing:
            total = int(product["stock"])
            main_qty = math.ceil(total * 0.75) if others else total
            allocations = [(main, main_qty)] if main else []
            remainder = total - main_qty
            if others:
                each, extra = divmod(remainder, len(others))
                allocations.extend((location, each + (1 if i < extra else 0)) for i, location in enumerate(others))
            for location, quantity in allocations:
                db.execute(
                    "INSERT OR IGNORE INTO inventory_balances (product_id, location_id, quantity, reorder_point, updated_at) VALUES (?,?,?,?,?)",
                    (product["id"], location["id"], quantity, 5, now),
                )
        else:
            for location in locations:
                if location["id"] not in existing:
                    db.execute(
                        "INSERT OR IGNORE INTO inventory_balances (product_id, location_id, quantity, reorder_point, updated_at) VALUES (?,?,0,0,?)",
                        (product["id"], location["id"], now),
                    )
        for location_id, in db.execute("SELECT location_id FROM inventory_balances WHERE product_id=?", (product["id"],)).fetchall():
            _alert(db, product["id"], location_id)
    if commit:
        db.commit()


def _record(db, product, location, delta, quantity_after, reason, actor, reference="", note="", transfer_id=""):
    db.execute(
        "INSERT INTO inventory_movements (sku, product_name, location_id, location_name, delta, quantity_after, reason, reference, note, transfer_id, actor, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (product["sku"], product["name"], location["id"], location["name"], delta, quantity_after,
         reason, reference, note, transfer_id, actor, now_iso()),
    )


def _product(db, sku):
    product = db.execute("SELECT * FROM products WHERE sku=? COLLATE NOCASE", (str(sku or "").strip(),)).fetchone()
    if product is None:
        raise InventoryError("Product not found.", 404)
    return product


def _location(db, location_id):
    if isinstance(location_id, bool):
        raise InventoryError("Choose an active warehouse location.")
    try:
        location_id = int(location_id)
    except (TypeError, ValueError):
        raise InventoryError("Choose an active warehouse location.") from None
    location = db.execute("SELECT * FROM inventory_locations WHERE id=? AND active=1", (location_id,)).fetchone()
    if location is None:
        raise InventoryError("Warehouse location not found.", 404)
    return location


def _balance(db, product_id, location_id):
    row = db.execute("SELECT * FROM inventory_balances WHERE product_id=? AND location_id=?", (product_id, location_id)).fetchone()
    if row is None:
        raise InventoryError("This product is not tracked at that location.", 404)
    return row


def _set_total(db, product_id):
    db.execute(
        "UPDATE products SET stock=(SELECT COALESCE(SUM(quantity),0) FROM inventory_balances WHERE product_id=?) WHERE id=?",
        (product_id, product_id),
    )


def summary(db):
    ensure(db)
    locations = _locations(db)
    totals = db.execute("SELECT COALESCE(SUM(stock),0) AS units, COUNT(*) AS skus FROM products").fetchone()
    low = db.execute(
        "SELECT COUNT(*) FROM inventory_alerts WHERE active=1"
    ).fetchone()[0]
    alerts = db.execute(
        "SELECT p.sku, p.name AS product, l.id AS locationId, l.name AS location, b.quantity, b.reorder_point AS reorderPoint "
        "FROM inventory_alerts a JOIN products p ON p.id=a.product_id JOIN inventory_locations l ON l.id=a.location_id "
        "JOIN inventory_balances b ON b.product_id=a.product_id AND b.location_id=a.location_id "
        "WHERE a.active=1 ORDER BY b.quantity, p.name, l.name LIMIT 100"
    ).fetchall()
    recent = db.execute("SELECT * FROM inventory_movements ORDER BY id DESC LIMIT 8").fetchall()
    return {
        "totalUnits": totals["units"], "trackedSkus": totals["skus"], "lowStockCount": low,
        "locationCount": len(locations), "locations": [_location_data(row) for row in locations],
        "alerts": [dict(row) for row in alerts], "recentMovements": [_movement_data(row) for row in recent],
    }


def _location_data(row):
    return {"id": row["id"], "code": row["code"], "name": row["name"], "address": row["address"], "active": bool(row["active"])}


def stock(db, search="", location_id=None, low_only=False):
    ensure(db)
    where, args = ["l.active=1"], []
    if location_id not in (None, "", "all"):
        location = _location(db, location_id)
        where.append("l.id=?")
        args.append(location["id"])
    if search:
        term = f"%{search.strip()}%"
        where.append("(p.sku LIKE ? OR p.name LIKE ? OR p.category LIKE ? OR l.name LIKE ?)")
        args.extend([term] * 4)
    if low_only:
        where.append("b.reorder_point > 0 AND b.quantity <= b.reorder_point")
    rows = db.execute(
        "SELECT p.sku, p.name AS product, p.category, p.price, p.stock AS totalStock, l.id AS locationId, l.name AS location, "
        "b.quantity, b.reorder_point AS reorderPoint, b.updated_at AS updatedAt, "
        "CASE WHEN b.reorder_point > 0 AND b.quantity <= b.reorder_point THEN 1 ELSE 0 END AS low "
        "FROM inventory_balances b JOIN products p ON p.id=b.product_id JOIN inventory_locations l ON l.id=b.location_id WHERE "
        + " AND ".join(where) + " ORDER BY p.name COLLATE NOCASE, l.name COLLATE NOCASE", args,
    ).fetchall()
    return [{**dict(row), "low": bool(row["low"]), "updatedAgo": ago(row["updatedAt"])} for row in rows]


def movements(db, limit=100, sku="", location_id=None):
    ensure(db)
    limit = max(1, min(int(limit), 500))
    where, args = [], []
    if sku:
        where.append("sku=? COLLATE NOCASE")
        args.append(sku.strip())
    if location_id not in (None, "", "all"):
        location = _location(db, location_id)
        where.append("location_id=?")
        args.append(location["id"])
    clause = " WHERE " + " AND ".join(where) if where else ""
    rows = db.execute(f"SELECT * FROM inventory_movements{clause} ORDER BY id DESC LIMIT ?", [*args, limit]).fetchall()
    return [_movement_data(row) for row in rows]


def _movement_data(row):
    return {
        "id": row["id"], "sku": row["sku"], "product": row["product_name"], "locationId": row["location_id"],
        "location": row["location_name"], "delta": row["delta"], "quantityAfter": row["quantity_after"],
        "reason": row["reason"], "reference": row["reference"], "note": row["note"], "transferId": row["transfer_id"],
        "actor": row["actor"], "createdAt": row["created_at"], "ago": ago(row["created_at"]),
    }


def create_location(db, body, actor):
    name = _text(body.get("name"), "Location name", 80, True)
    code = _text(body.get("code"), "Location code", 16, True).upper()
    address = _text(body.get("address"), "Address", 200)
    if not re.fullmatch(r"[A-Z0-9_-]+", code):
        raise InventoryError("Use letters, numbers, hyphens, or underscores for the location code.")
    ensure(db)
    try:
        db.execute("BEGIN IMMEDIATE")
        cur = db.execute("INSERT INTO inventory_locations (code, name, address, created_at) VALUES (?,?,?,?)", (code, name, address, now_iso()))
        location_id = cur.lastrowid
        db.execute(
            "INSERT INTO inventory_balances (product_id, location_id, quantity, reorder_point, updated_at) "
            "SELECT id, ?, 0, 0, ? FROM products", (location_id, now_iso()),
        )
        db.commit()
    except Exception as exc:
        db.rollback()
        if "UNIQUE constraint failed" in str(exc):
            raise InventoryError("A warehouse with that name or code already exists.", 409) from None
        raise
    audit.log(db, actor, "Inventory", "Warehouse location added", name, "Success", f"Location code {code}", "inventory", None, "action")
    return _location_data(db.execute("SELECT * FROM inventory_locations WHERE id=?", (location_id,)).fetchone())


def adjust(db, body, actor):
    sku = _text(body.get("sku"), "SKU", 40, True).upper()
    product = _product(db, sku)
    location = _location(db, body.get("locationId"))
    delta = body.get("quantityChange")
    if isinstance(delta, bool) or not isinstance(delta, int) or delta == 0 or abs(delta) > MAX_QUANTITY:
        raise InventoryError(f"Quantity change must be a non-zero whole number (up to {MAX_QUANTITY} units).")
    reason = _text(body.get("reason"), "Reason", 40, True)
    if reason not in REASONS:
        raise InventoryError("Choose a valid stock adjustment reason.")
    reference = _text(body.get("reference"), "Reference", 80)
    note = _text(body.get("note"), "Note", 400)
    ensure(db)
    try:
        db.execute("BEGIN IMMEDIATE")
        product, location = _product(db, sku), _location(db, location["id"])
        balance = _balance(db, product["id"], location["id"])
        quantity = balance["quantity"] + delta
        if quantity < 0:
            raise InventoryError(f"There are only {balance['quantity']} units available at {location['name']}.", 409)
        db.execute("UPDATE inventory_balances SET quantity=?, updated_at=? WHERE product_id=? AND location_id=?", (quantity, now_iso(), product["id"], location["id"]))
        _record(db, product, location, delta, quantity, reason, actor, reference, note)
        _set_total(db, product["id"])
        _alert(db, product["id"], location["id"])
        from .orders import _bump
        _bump(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    audit.log(db, actor, "Inventory", "Stock adjusted", f"{product['name']} · {location['name']}", "Success",
              f"{delta:+d} units · {reason}" + (f" · {reference}" if reference else ""), "inventory", None, "action")
    return {"sku": sku, "locationId": location["id"], "quantity": quantity, "totalStock": db.execute("SELECT stock FROM products WHERE id=?", (product["id"],)).fetchone()[0]}


def transfer(db, body, actor):
    sku = _text(body.get("sku"), "SKU", 40, True).upper()
    product = _product(db, sku)
    source = _location(db, body.get("fromLocationId"))
    target = _location(db, body.get("toLocationId"))
    quantity = _integer(body.get("quantity"), "Transfer quantity", 1)
    reference = _text(body.get("reference"), "Reference", 80)
    note = _text(body.get("note"), "Note", 400)
    if source["id"] == target["id"]:
        raise InventoryError("Choose two different warehouse locations.")
    ensure(db)
    transfer_id = "TR-" + secrets.token_hex(5).upper()
    try:
        db.execute("BEGIN IMMEDIATE")
        product, source, target = _product(db, sku), _location(db, source["id"]), _location(db, target["id"])
        from_balance, to_balance = _balance(db, product["id"], source["id"]), _balance(db, product["id"], target["id"])
        if from_balance["quantity"] < quantity:
            raise InventoryError(f"Only {from_balance['quantity']} units are available at {source['name']}.", 409)
        source_after, target_after = from_balance["quantity"] - quantity, to_balance["quantity"] + quantity
        now = now_iso()
        db.execute("UPDATE inventory_balances SET quantity=?, updated_at=? WHERE product_id=? AND location_id=?", (source_after, now, product["id"], source["id"]))
        db.execute("UPDATE inventory_balances SET quantity=?, updated_at=? WHERE product_id=? AND location_id=?", (target_after, now, product["id"], target["id"]))
        transfer_note = note or f"Transfer {source['name']} → {target['name']}"
        _record(db, product, source, -quantity, source_after, "Transfer out", actor, reference, transfer_note, transfer_id)
        _record(db, product, target, quantity, target_after, "Transfer in", actor, reference, transfer_note, transfer_id)
        _alert(db, product["id"], source["id"])
        _alert(db, product["id"], target["id"])
        db.commit()
    except Exception:
        db.rollback()
        raise
    audit.log(db, actor, "Inventory", "Stock transferred", f"{product['name']} · {source['name']} → {target['name']}", "Success",
              f"{quantity} units · {transfer_id}" + (f" · {reference}" if reference else ""), "inventory", None, "action")
    return {"transferId": transfer_id, "sku": sku, "quantity": quantity, "from": source["name"], "to": target["name"]}


def set_reorder_point(db, sku, location_id, value, actor):
    product = _product(db, _text(sku, "SKU", 40, True).upper())
    location = _location(db, location_id)
    threshold = _integer(value, "Reorder point")
    ensure(db)
    db.execute("UPDATE inventory_balances SET reorder_point=?, updated_at=? WHERE product_id=? AND location_id=?",
               (threshold, now_iso(), product["id"], location["id"]))
    _alert(db, product["id"], location["id"])
    db.commit()
    audit.log(db, actor, "Inventory", "Reorder point changed", f"{product['name']} · {location['name']}", "Success",
              f"Alert threshold set to {threshold} units", "inventory", None, "action")
    return {"sku": product["sku"], "locationId": location["id"], "reorderPoint": threshold}


def reconcile_catalog_stock(db, actor):
    """Translate legacy product-stock edits from Orders into location movements."""
    ensure(db)
    main = db.execute("SELECT * FROM inventory_locations WHERE code='MAIN' AND active=1").fetchone()
    changes = []
    for product in db.execute("SELECT * FROM products ORDER BY id").fetchall():
        balances = db.execute(
            "SELECT b.*, l.* FROM inventory_balances b JOIN inventory_locations l ON l.id=b.location_id "
            "WHERE b.product_id=? AND l.active=1 ORDER BY CASE WHEN l.code='MAIN' THEN 0 ELSE 1 END, l.id", (product["id"],)
        ).fetchall()
        total = sum(row["quantity"] for row in balances)
        delta = int(product["stock"]) - total
        if delta == 0:
            continue
        remaining = delta
        if delta > 0:
            location = next((row for row in balances if row["code"] == "MAIN"), main)
            row = next(row for row in balances if row["location_id"] == location["id"])
            after = row["quantity"] + delta
            db.execute("UPDATE inventory_balances SET quantity=?, updated_at=? WHERE product_id=? AND location_id=?", (after, now_iso(), product["id"], location["id"]))
            _record(db, product, location, delta, after, "Catalog stock change", actor, note="Stock set from Orders product catalog")
            _alert(db, product["id"], location["id"])
        else:
            for row in balances:
                take = min(row["quantity"], abs(remaining))
                if not take:
                    continue
                after = row["quantity"] - take
                db.execute("UPDATE inventory_balances SET quantity=?, updated_at=? WHERE product_id=? AND location_id=?", (after, now_iso(), product["id"], row["location_id"]))
                _record(db, product, row, -take, after, "Catalog stock change", actor, note="Stock set from Orders product catalog")
                _alert(db, product["id"], row["location_id"])
                remaining += take
                if remaining == 0:
                    break
        _set_total(db, product["id"])
        changes.append(f"{product['sku']} {delta:+d}")
    db.commit()
    if changes:
        audit.log(db, actor, "Inventory", "Catalog stock synchronized", "Orders product catalog", "Success", ", ".join(changes[:20]), "inventory", None, "action")
    return changes
