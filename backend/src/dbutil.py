"""Small helpers for talking to a database that is a network hop away."""


def scalars(db, queries):
    """Run several single-value queries in ONE statement (one round trip) and return their values in order.

    `queries` is a list of (sql, params) where each sql selects one value, e.g. ("SELECT COUNT(*) FROM tasks WHERE status = ?", ("Open",)).
    Over a remote database each separate query costs a full network round trip (hundreds of ms), so a page that needs ten counts asks once.
    """
    sql = "SELECT " + ", ".join(f"({q})" for q, _ in queries)
    args = [a for _, params in queries for a in params]
    return list(db.execute(sql, args).fetchone())
