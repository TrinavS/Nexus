"""One-off: create Nexus's tables in their own schema of the database named by DATABASE_URL, and copy the local SQLite data in.

    venv/bin/python -m backend.tools.supabase_setup [--schema nexus] [--source backend/data/nexus.db] [--no-copy]

Purely additive: it creates a schema (default `nexus`) and the tables inside it. It never drops or alters anything, and it
never touches the other schemas (`public`, `auth`, ...). A table that already has rows is left as it is, so it is safe to re-run.
Afterwards set DB_BACKEND=postgres and DB_SCHEMA=nexus in .env.
"""
import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path

import psycopg

from .. import src  # noqa: F401  (loads .env through config)
from ..src import db as nexus_db, pg
from ..src.config import ROOT_DIR


def fk_order(source, tables):
    """Tables sorted so a table comes after the ones it references."""
    deps = {t: {r[2] for r in source.execute(f"PRAGMA foreign_key_list({t})")} & set(tables) - {t} for t in tables}
    out, seen = [], set()

    def visit(t):
        if t not in seen:
            seen.add(t)
            for d in sorted(deps[t]):
                visit(d)
            out.append(t)
    for t in tables:
        visit(t)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--schema", default="nexus")
    ap.add_argument("--source", default=str(ROOT_DIR / "backend" / "data" / "nexus.db"))
    ap.add_argument("--no-copy", action="store_true")
    args = ap.parse_args()
    url = os.environ.get("DATABASE_URL", "")
    if not url:
        sys.exit("DATABASE_URL is not set (put it in .env).")
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", args.schema) or args.schema in ("public", "auth", "storage", "extensions"):
        sys.exit("Choose a new schema name (lowercase letters, digits, underscores), not a built-in one.")
    tables = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", nexus_db.SCHEMA)
    print("Target:", re.sub(r"://[^@]*@", "://***@", url), "· schema:", args.schema)

    with psycopg.connect(url, autocommit=True, connect_timeout=20) as c:
        c.execute(f'CREATE SCHEMA IF NOT EXISTS "{args.schema}"')
        c.execute(f'SET search_path TO "{args.schema}"')
        c.execute(pg.translate_schema(nexus_db.SCHEMA))
        made = [r[0] for r in c.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (args.schema,))]
        print(f"1. Schema ready: {len(set(made) & set(tables))}/{len(tables)} tables, audit-log triggers installed")
        if args.no_copy:
            return
        src_path = Path(args.source)
        if not src_path.exists():
            print(f"2. No source database at {src_path}; tables stay empty (the app seeds them on first start).")
            return
        source = sqlite3.connect(src_path)
        have = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        total = 0
        for t in fk_order(source, [t for t in tables if t in have]):
            if c.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone():
                print(f"   {t}: already has rows, left alone")
                continue
            scols = [r[1] for r in source.execute(f"PRAGMA table_info({t})")]
            pcols = {r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=%s AND table_name=%s", (args.schema, t))}
            cols = [x for x in scols if x in pcols]
            rows = source.execute(f'SELECT {", ".join(cols)} FROM {t}' + (" ORDER BY id" if "id" in cols else "")).fetchall()
            if not rows:
                continue
            ph = ", ".join(["%s"] * len(cols))
            ident = " OVERRIDING SYSTEM VALUE" if "id" in cols and c.execute("SELECT is_identity FROM information_schema.columns WHERE table_schema=%s AND table_name=%s AND column_name='id'", (args.schema, t)).fetchone()[0] == "YES" else ""
            with c.cursor() as cur:
                cur.executemany(f'INSERT INTO "{t}" ({", ".join(cols)}){ident} VALUES ({ph})', rows)
            id_type = c.execute("SELECT data_type FROM information_schema.columns WHERE table_schema=%s AND table_name=%s AND column_name='id'", (args.schema, t)).fetchone()
            if id_type and id_type[0] == "integer":          # tasks, workflows... use text ids and have no counter
                c.execute(f"SELECT setval(pg_get_serial_sequence('\"{args.schema}\".\"{t}\"', 'id'), (SELECT COALESCE(MAX(id), 1) FROM \"{t}\"), (SELECT COUNT(*) > 0 FROM \"{t}\"))")
            total += len(rows)
            print(f"   {t}: {len(rows)} rows")
        print(f"2. Copied {total} rows from {src_path.name}")


if __name__ == "__main__":
    main()
