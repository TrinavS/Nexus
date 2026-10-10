"""Orders and the product catalog, saved on the server.

The Orders page works on orders, products and customer notifications, and saves only what each person CHANGED. Every change carries the
version of the order it started from (`base`), and the server merges field by field:
  - a field only you changed is applied, a field only someone else changed is kept, a field both changed keeps theirs (and you are told);
  - two people editing different orders, or different fields of one order, never lose anything.
Orders are linked to the CRM: the buyer is matched by email (or added as a contact), and what happens to the order is written on their timeline.
"""
import json
import re
from datetime import datetime

from . import audit, billing, crm, events
from .timefmt import now_iso

STATUSES = ("New", "Processing", "Ready to ship", "Shipped", "Delivered", "Cancelled")
PAYMENTS = ("Paid", "Pending", "Refunded")
MAX_ORDERS, MAX_PRODUCTS, MAX_NOTIFICATIONS, MAX_ITEMS = 2000, 500, 200, 50
ORDER_FIELDS = ("customer", "email", "date", "status", "payment", "billingSynced", "assignee", "source", "campaignId", "campaignName", "items", "shipment", "sample")
PRODUCT_FIELDS = ("name", "category", "price", "stock")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
OPEN_STAGES = ("New lead", "Qualified", "Demo scheduled", "Proposal sent", "Negotiation")


class OrdersError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def version(db):
    r = db.execute("SELECT value FROM meta WHERE key = 'orders_version'").fetchone()
    return int(r[0]) if r else 0


def _bump(db):
    v = version(db) + 1
    db.execute("INSERT INTO meta (key, value) VALUES ('orders_version', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(v),))
    return v


def _meta(db, key, default=""):
    r = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return r[0] if r else default


def _set_meta(db, key, value):
    db.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def _text(v, label, limit, required=False):
    v = str(v if v is not None else "").strip()
    if required and not v:
        raise OrdersError(f"{label} is required.")
    if len(v) > limit:
        raise OrdersError(f"{label} must be {limit} characters or fewer.")
    return v


def _num(v, label, lo, hi, integer=False):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not lo <= v <= hi or (integer and int(v) != v):
        raise OrdersError(f"{label} must be {'a whole ' if integer else 'a '}number from {lo:g} to {hi:g}.")
    return int(v) if integer else float(v)


def canon(v):
    """A value in a form that compares equal whether it came from the page, the database or JSON (48 and 48.0 are the same price)."""
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, dict):
        return {k: canon(x) for k, x in v.items()}
    if isinstance(v, list):
        return [canon(x) for x in v]
    return v


# --- reading -----------------------------------------------------------------------------------

def _order_dict(o, items):
    return {"id": o["number"], "customer": o["customer"], "email": o["email"], "date": o["created_at"][:10], "status": o["status"], "payment": o["payment"],
            "billingSynced": bool(o["billing_synced"]), "assignee": o["assignee"], "source": o["source"], "campaignId": o["campaign_id"], "campaignName": o["campaign_name"],
            "items": items, "shipment": json.loads(o["shipment_json"]) if o["shipment_json"] else None, "sample": bool(o["is_sample"]), "contactId": o["contact_id"]}


def _items_of(db, order_id):
    return [{"sku": r["sku"], "name": r["name"], "qty": r["qty"], "price": r["price"]} for r in db.execute(
        "SELECT oi.sku, oi.qty, oi.price, COALESCE(NULLIF(oi.name, ''), p.name, oi.sku) AS name FROM order_items oi LEFT JOIN store_products p ON p.sku = oi.sku WHERE oi.order_id = ? ORDER BY oi.id", (order_id,))]


def read(db):
    """The whole document in the shape the Orders page uses."""
    items = {}
    for r in db.execute("SELECT oi.order_id, oi.sku, oi.qty, oi.price, COALESCE(NULLIF(oi.name, ''), p.name, oi.sku) AS name FROM order_items oi LEFT JOIN store_products p ON p.sku = oi.sku ORDER BY oi.id"):
        items.setdefault(r["order_id"], []).append({"sku": r["sku"], "name": r["name"], "qty": r["qty"], "price": r["price"]})
    orders = [_order_dict(o, items.get(o["id"], [])) for o in db.execute("SELECT * FROM orders ORDER BY created_at DESC, id DESC")]
    products = [{"sku": p["sku"], "name": p["name"], "category": p["category"], "price": p["price"], "stock": p["stock"]} for p in db.execute("SELECT * FROM store_products ORDER BY sku")]
    notes = [{"order": n["order_number"], "customer": n["customer"], "type": n["type"], "channel": n["channel"], "time": n["label"], "status": n["status"]}
             for n in db.execute("SELECT * FROM order_notifications ORDER BY id DESC LIMIT ?", (MAX_NOTIFICATIONS,))]
    return {"orders": orders, "products": products, "notifications": notes, "lastSync": _meta(db, "orders_last_sync"), "version": version(db),
            "empty": not orders and _meta(db, "orders_imported") == ""}


def orders_of_contact(db, contact_id):
    rows = db.execute("SELECT o.id, o.number, o.status, o.payment, substr(o.created_at, 1, 10) AS day, COALESCE(SUM(oi.qty * oi.price), 0) AS total FROM orders o "
                      "LEFT JOIN order_items oi ON oi.order_id = o.id WHERE o.contact_id = ? GROUP BY o.id ORDER BY o.created_at DESC, o.id DESC LIMIT 50", (contact_id,)).fetchall()
    return [{"number": r["number"], "date": r["day"], "status": r["status"], "payment": r["payment"], "total": round(r["total"], 2)} for r in rows]


# --- validating -----------------------------------------------------------------------------------

def clean_order(o):
    if not isinstance(o, dict):
        raise OrdersError("An order is not valid.")
    number = _text(o.get("id"), "An order number", 30, True)
    email = _text(o.get("email"), f"{number}'s email", 120)
    if email and not _EMAIL.match(email):
        raise OrdersError(f"{number}'s email address doesn't look right.")
    if o.get("status") not in STATUSES:
        raise OrdersError(f"{number}'s status must be one of: {', '.join(STATUSES)}.")
    if o.get("payment") not in PAYMENTS:
        raise OrdersError(f"{number}'s payment must be one of: {', '.join(PAYMENTS)}.")
    date = str(o.get("date") or "")
    try:
        if not _DATE.match(date):
            raise ValueError
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise OrdersError(f"{number} needs a date like 2026-10-31.")
    lines = o.get("items")
    if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_ITEMS:
        raise OrdersError(f"{number} needs between 1 and {MAX_ITEMS} items.")
    items = [{"sku": _text(i.get("sku") if isinstance(i, dict) else None, f"{number}'s item SKU", 30, True), "name": _text(i.get("name"), f"{number}'s item name", 80),
              "qty": _num(i.get("qty"), f"{number}'s quantity", 1, 100_000, True), "price": _num(i.get("price"), f"{number}'s price", 0, 10_000_000)} for i in lines]
    ship = o.get("shipment")
    if ship is not None:
        if not isinstance(ship, dict):
            raise OrdersError(f"{number}'s shipment is not valid.")
        ship = {k: _text(ship.get(k), f"{number}'s shipment {k}", 60) for k in ("carrier", "tracking", "stage", "updated")}
    camp = o.get("campaignId")
    if camp is not None and (isinstance(camp, bool) or not isinstance(camp, int)):
        raise OrdersError(f"{number}'s campaign is not valid.")
    return {"id": number, "customer": _text(o.get("customer"), f"{number}'s customer", 80, True), "email": email, "date": date, "status": o["status"], "payment": o["payment"],
            "billingSynced": bool(o.get("billingSynced")), "assignee": _text(o.get("assignee"), f"{number}'s owner", 60), "source": _text(o.get("source") or "Online store", f"{number}'s source", 40),
            "campaignId": camp, "campaignName": _text(o.get("campaignName"), "A campaign name", 80), "items": items, "shipment": ship, "sample": bool(o.get("sample"))}


def clean_product(p):
    if not isinstance(p, dict):
        raise OrdersError("A product is not valid.")
    sku = _text(p.get("sku"), "A product's SKU", 30, True).upper()
    return {"sku": sku, "name": _text(p.get("name"), f"{sku}'s name", 80, True), "category": _text(p.get("category"), f"{sku}'s category", 40),
            "price": _num(p.get("price"), f"{sku}'s price", 0, 10_000_000), "stock": _num(p.get("stock"), f"{sku}'s stock", 0, 10_000_000, True)}


# --- merging ---------------------------------------------------------------------------------------

def merge(base, mine, theirs, fields):
    """Three-way merge of one record. Returns (merged, fields where both sides changed it differently)."""
    out, clashes = dict(theirs), []
    for f in fields:
        b, m, t = canon(base.get(f)), canon(mine.get(f)), canon(theirs.get(f))
        if m == b:
            continue                                  # I didn't touch it: keep whatever is there now
        if t == b or t == m:
            out[f] = mine.get(f)                      # only I changed it (or we agree)
        else:
            clashes.append(f)                         # both of us changed it: theirs stays
    return out, clashes


def _next_number(db, taken):
    nums = [int(re.sub(r"\D", "", n) or 0) for (n,) in db.execute("SELECT number FROM orders")] + [int(re.sub(r"\D", "", n) or 0) for n in taken]
    return "NS-" + str(max([2048] + nums) + 1)


def _write_order(db, o, existing_row, user):
    """Store one cleaned order (insert or update) and keep the CRM in step. Returns the row id."""
    prev = _order_dict(existing_row, _items_of(db, existing_row["id"])) if existing_row else None
    created = existing_row["created_at"] if existing_row and existing_row["created_at"][:10] == o["date"] else (now_iso() if o["date"] == datetime.now().strftime("%Y-%m-%d") else o["date"] + "T12:00:00")
    cols = (o["customer"], o["email"], o["source"], o["status"], o["payment"], o["campaignId"], created, o["assignee"], 1 if o["billingSynced"] else 0,
            json.dumps(o["shipment"]) if o["shipment"] else None, o["campaignName"], 1 if o["sample"] else 0)
    if existing_row:
        oid = existing_row["id"]
        db.execute("UPDATE orders SET customer=?, email=?, source=?, status=?, payment=?, campaign_id=?, created_at=?, assignee=?, billing_synced=?, shipment_json=?, campaign_name=?, is_sample=? WHERE id=?", (*cols, oid))
        db.execute("DELETE FROM order_items WHERE order_id = ?", (oid,))
    else:
        oid = db.execute("INSERT INTO orders (customer, email, source, status, payment, campaign_id, created_at, assignee, billing_synced, shipment_json, campaign_name, is_sample, number) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (*cols, o["id"])).lastrowid
    db.executemany("INSERT INTO order_items (order_id, sku, qty, price, name) VALUES (?,?,?,?,?)", [(oid, i["sku"], i["qty"], i["price"], i["name"]) for i in o["items"]])
    _link_crm(db, oid, o, prev, user)
    return oid


# --- the CRM link ----------------------------------------------------------------------------------

def total_of(o):
    return round(sum(i["qty"] * i["price"] for i in o["items"]), 2)


def _link_crm(db, order_id, o, prev, user):
    """Match the buyer to a CRM contact (by email), or add them, and write what happens to the order on their timeline."""
    if o["sample"]:
        return
    row = db.execute("SELECT contact_id FROM orders WHERE id = ?", (order_id,)).fetchone()
    cid = row["contact_id"]
    if cid is None and o["email"]:
        found = db.execute("SELECT id FROM contacts WHERE email = ? COLLATE NOCASE ORDER BY updated_at DESC LIMIT 1", (o["email"],)).fetchone()
        if found:
            cid = found["id"]
        elif _room_for_contact(db):
            cid = crm.add_contact(db, o["customer"], o["customer"], o["email"], "", "Customer" if o["payment"] == "Paid" else "New lead", "", f"Order {o['id']}"[:60])
            crm.log_activity(db, cid, "created", f"Added from order {o['id']}", None, "Orders")
        if cid:
            db.execute("UPDATE orders SET contact_id = ? WHERE id = ?", (cid, order_id))
    if not cid:
        return
    money = f"${total_of(o):,.2f}"
    if prev is None:
        crm.log_activity(db, cid, "note", f"Order {o['id']} placed · {money} · {o['payment'].lower()} · via {o['source']}", None, "Orders")
        events.emit(db, "order.placed", {"number": o["id"], "customer": o["customer"], "email": o["email"], "total": total_of(o), "payment": o["payment"], "source": o["source"], "contact_id": cid})
    else:
        if prev["payment"] != o["payment"]:
            crm.log_activity(db, cid, "note", f"Order {o['id']} payment: {prev['payment']} → {o['payment']} ({money})", None, "Orders")
        if prev["status"] != o["status"]:
            crm.log_activity(db, cid, "note", f"Order {o['id']} is now {o['status'].lower()}", None, "Orders")
    if o["payment"] == "Paid" and (prev is None or prev["payment"] != "Paid"):
        c = db.execute("SELECT stage FROM contacts WHERE id = ?", (cid,)).fetchone()
        if c and c["stage"] in OPEN_STAGES:
            crm.set_stage(db, cid, c["stage"], "Customer", "Orders", f"Paid order {o['id']}")
    db.commit()


def _room_for_contact(db):
    from flask import current_app
    if not current_app.config.get("BILLING_ENFORCE", True):
        return True
    u = billing.usage(db)["contacts"]
    return u["limit"] is None or u["used"] < u["limit"]


# --- syncing ----------------------------------------------------------------------------------------

def sync(db, payload, user):
    """Apply one person's changes. Returns {state, conflicts, renamed, applied}."""
    if not isinstance(payload, dict):
        raise OrdersError("Send the changes you made.")
    order_changes, product_changes, notes = payload.get("orders") or [], payload.get("products") or [], payload.get("notifications") or []
    if not all(isinstance(x, list) for x in (order_changes, product_changes, notes)) or len(order_changes) > MAX_ORDERS or len(product_changes) > MAX_PRODUCTS:
        raise OrdersError("Send the changes as lists (up to 2,000 orders and 500 products).")

    conflicts, renamed, applied = [], {}, 0
    current = {r["number"]: r for r in db.execute("SELECT * FROM orders")}
    taken = set(current)

    for ch in order_changes:
        if not isinstance(ch, dict):
            raise OrdersError("A change is not valid.")
        base, mine = ch.get("base"), ch.get("mine")
        key = (base or mine or {}).get("id") if isinstance(base or mine, dict) else None
        if not key:
            raise OrdersError("Each change needs the order it is about.")
        row = current.get(key)
        theirs = _order_dict(row, _items_of(db, row["id"])) if row else None
        if base is None and mine is not None:                                               # a new order
            mine = clean_order(mine)
            if theirs is not None:
                if canon({f: theirs[f] for f in ORDER_FIELDS}) == canon({f: mine[f] for f in ORDER_FIELDS}):
                    continue                                                                  # the same order arrived twice
                new = _next_number(db, taken)                                                 # someone else took that number
                renamed[key] = new
                mine["id"], row = new, None
            taken.add(mine["id"])
            _write_order(db, mine, row, user)
            applied += 1
        elif mine is None:                                                                    # a deletion
            if theirs is None:
                continue
            if canon({f: theirs[f] for f in ORDER_FIELDS}) == canon({f: base.get(f) for f in ORDER_FIELDS}):
                db.execute("DELETE FROM orders WHERE id = ?", (row["id"],))
                applied += 1
            else:
                conflicts.append({"kind": "order", "id": key, "fields": ["deleted"], "note": f"{key} was changed by someone else, so it was not deleted."})
        else:                                                                                 # an edit
            if theirs is None:
                conflicts.append({"kind": "order", "id": key, "fields": ["removed"], "note": f"{key} was removed by someone else."})
                continue
            merged, clashes = merge(base, clean_order({**mine, "id": key}), theirs, ORDER_FIELDS)
            if clashes:
                conflicts.append({"kind": "order", "id": key, "fields": clashes, "note": f"{key}: someone else changed {', '.join(clashes)} too, so their value was kept."})
            if canon({f: merged[f] for f in ORDER_FIELDS}) != canon({f: theirs[f] for f in ORDER_FIELDS}):
                _write_order(db, clean_order({**merged, "id": key}), row, user)
                applied += 1

    skus = {r["sku"]: r for r in db.execute("SELECT * FROM store_products")}
    for ch in product_changes:
        if not isinstance(ch, dict):
            raise OrdersError("A change is not valid.")
        base, mine = ch.get("base"), ch.get("mine")
        key = str((base or mine or {}).get("sku", "")).upper() if isinstance(base or mine, dict) else ""
        if not key:
            raise OrdersError("Each product change needs a SKU.")
        row = skus.get(key)
        theirs = {"sku": key, "name": row["name"], "category": row["category"], "price": row["price"], "stock": row["stock"]} if row else None
        if mine is None:
            if theirs and canon({f: theirs[f] for f in PRODUCT_FIELDS}) == canon({f: (base or {}).get(f) for f in PRODUCT_FIELDS}):
                db.execute("DELETE FROM store_products WHERE sku = ?", (key,))
                applied += 1
            elif theirs:
                conflicts.append({"kind": "product", "id": key, "fields": ["deleted"], "note": f"{key} was changed by someone else, so it was not deleted."})
            continue
        mine = clean_product(mine)
        if base is None or theirs is None:
            if theirs is None and base is None:
                db.execute("INSERT INTO store_products (sku, name, category, price, stock) VALUES (?,?,?,?,?)", (key, mine["name"], mine["category"], mine["price"], mine["stock"]))
                applied += 1
            elif theirs is None:
                conflicts.append({"kind": "product", "id": key, "fields": ["removed"], "note": f"{key} was removed by someone else."})
            continue
        merged, clashes = merge(base, mine, theirs, PRODUCT_FIELDS)
        if clashes:
            conflicts.append({"kind": "product", "id": key, "fields": clashes, "note": f"{key}: someone else changed {', '.join(clashes)} too, so their value was kept."})
        if canon({f: merged[f] for f in PRODUCT_FIELDS}) != canon({f: theirs[f] for f in PRODUCT_FIELDS}):
            db.execute("UPDATE store_products SET name=?, category=?, price=?, stock=? WHERE sku=?", (merged["name"], merged["category"], merged["price"], merged["stock"], key))
            applied += 1

    known = {(n["order_number"], n["type"], n["label"]) for n in db.execute("SELECT order_number, type, label FROM order_notifications")}
    for n in reversed(notes[:MAX_NOTIFICATIONS]):                       # the page lists newest first; store oldest first so ids keep their order
        if not isinstance(n, dict):
            raise OrdersError("A notification is not valid.")
        c = {"order": _text(n.get("order"), "A notification's order", 30), "customer": _text(n.get("customer"), "A notification's customer", 80), "type": _text(n.get("type"), "A notification's type", 60),
             "channel": _text(n.get("channel") or "Email", "A notification's channel", 20), "time": _text(n.get("time"), "A notification's time", 40), "status": _text(n.get("status") or "Delivered", "A notification's status", 20)}
        if (c["order"], c["type"], c["time"]) not in known:
            db.execute("INSERT INTO order_notifications (order_number, customer, type, channel, label, status, created_at) VALUES (?,?,?,?,?,?,?)",
                       (c["order"], c["customer"], c["type"], c["channel"], c["time"], c["status"], now_iso()))
            applied += 1
    db.execute("DELETE FROM order_notifications WHERE id NOT IN (SELECT id FROM order_notifications ORDER BY id DESC LIMIT ?)", (MAX_NOTIFICATIONS,))
    last = _text(payload.get("lastSync"), "The last sync time", 40)
    if last and last != _meta(db, "orders_last_sync"):
        _set_meta(db, "orders_last_sync", last)
        applied += 1
    _set_meta(db, "orders_imported", "1")
    if applied:
        _bump(db)
    db.commit()
    return {"state": read(db), "conflicts": conflicts, "renamed": renamed, "applied": applied}


def remove_samples(db):
    n = db.execute("DELETE FROM orders WHERE is_sample = 1").rowcount
    if n:
        _bump(db)
    _set_meta(db, "orders_imported", "1")
    db.commit()
    return n
