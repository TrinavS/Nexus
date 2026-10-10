def next_task_id(db):
    number = (db.execute("SELECT MAX(CAST(SUBSTR(id, 5) AS INTEGER)) FROM tasks").fetchone()[0] or 2041) + 1
    return f"NXS-{number}"
