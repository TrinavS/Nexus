"""Workspace-wide search for the top bar: one box that finds people, conversations, orders, tasks, campaigns and more.

Areas the person may not see (their role lacks the read permission) are left out of the query entirely. All areas are searched in one
statement, because with a remote database every separate query costs a network round trip.
"""

MIN_LENGTH = 2
PER_GROUP = 5            # results shown per area
FETCH_PER_GROUP = 12     # rows pulled per area, so ranking has something to choose from

# (kind, heading, permission, table, ref, title, subtitle, meta, sort column, columns searched)
# `ref` is what a page needs to open the thing; the frontend turns kind + ref into a link.
_AREAS = [
    ("contact", "Contacts", "crm.read", "contacts", "id", "name", "company", "stage", "updated_at", ("name", "company", "email", "phone")),
    ("conversation", "Conversations", "inbox.read", "conversations", "id", "customer_name", "subject", "channel", "updated_at", ("customer_name", "subject", "handle")),
    ("order", "Orders", "orders.read", "orders", "number", "customer", "email", "status", "created_at", ("number", "customer", "email")),
    ("task", "AI tasks", "tasks.read", "tasks", "id", "name", "id", "status", "updated_at", ("id", "name")),
    ("campaign", "Campaigns", "marketing.read", "campaigns", "id", "name", "goal", "status", "updated_at", ("name", "goal")),
    ("webinar", "Webinars", "webinars.read", "webinars", "id", "title", "host", "status", "updated_at", ("title", "host")),
    ("workflow", "Workflows", "workflows.read", "workflows", "id", "name", "description", "status", "updated_at", ("name", "description")),
    ("invoice", "Invoices", "billing.read", "customer_invoices", "number", "customer", "number", "status", "created_at", ("number", "customer")),
    ("team_task", "Team tasks", "team.read", "team_tasks", "id", "title", "description", "status", "updated_at", ("title", "description")),
    ("product", "Products", "inventory.read", "products", "sku", "name", "sku", "category", "name", ("name", "sku")),
]


def _escape(text):
    """So a typed % or _ is searched for literally instead of acting as a wildcard."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _rank(title, q):
    """Lower is better: the title starts with the text, then a word in it does, then it appears somewhere."""
    t, q = (title or "").lower(), q.lower()
    if t.startswith(q):
        return 0
    if f" {q}" in t:
        return 1
    return 2


def _area_sql(index, area):
    kind, _label, _perm, table, ref, title, sub, meta, ts, columns = area
    where = " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in columns)
    return (f"SELECT * FROM (SELECT '{kind}' AS kind, CAST({ref} AS TEXT) AS ref, CAST({title} AS TEXT) AS title, CAST({sub} AS TEXT) AS sub, "
            f"CAST({meta} AS TEXT) AS meta, CAST({ts} AS TEXT) AS ts FROM {table} WHERE {where} ORDER BY {ts} DESC LIMIT {FETCH_PER_GROUP}) a{index}")


def search(db, q, permissions):
    q = (q or "").strip()[:80]
    allowed = [a for a in _AREAS if a[2] in permissions]
    if len(q) < MIN_LENGTH or not allowed:
        return {"query": q, "groups": [], "total": 0}

    like = f"%{_escape(q)}%"
    sql = " UNION ALL ".join(_area_sql(i, a) for i, a in enumerate(allowed))
    params = [like for a in allowed for _ in a[9]]
    rows = db.execute(sql, params).fetchall()

    by_kind = {}
    for r in rows:
        by_kind.setdefault(r["kind"], []).append({"ref": r["ref"], "title": r["title"] or "", "subtitle": r["sub"] or "", "meta": r["meta"] or "", "ts": r["ts"] or ""})
    groups, total = [], 0
    for kind, label, *_ in allowed:
        items = by_kind.get(kind)
        if not items:
            continue
        items.sort(key=lambda i: i["ts"], reverse=True)             # newest first ...
        items.sort(key=lambda i: _rank(i["title"], q))              # ... then best match first (the sort is stable, so ties stay newest-first)
        total += len(items)
        groups.append({"kind": kind, "label": label, "more": max(0, len(items) - PER_GROUP),
                       "items": [{k: v for k, v in i.items() if k != "ts"} for i in items[:PER_GROUP]]})
    return {"query": q, "groups": groups, "total": total}
