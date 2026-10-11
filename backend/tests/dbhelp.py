"""Open the database a test's app is using, whichever it is (a SQLite file, or a scratch PostgreSQL schema under NEXUS_TEST_PG)."""
import os
import sqlite3

from backend.src import pg

ON_POSTGRES = bool(os.environ.get("NEXUS_TEST_PG"))
DatabaseError = (sqlite3.DatabaseError, pg.psycopg.Error)


def connect(path):
    if ON_POSTGRES:
        return pg.connect(os.environ["NEXUS_TEST_PG"], pg.schema_for(path))
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    return db
