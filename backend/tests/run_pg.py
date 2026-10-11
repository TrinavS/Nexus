"""Run the whole test suite against PostgreSQL instead of SQLite.

    NEXUS_TEST_PG=postgresql://user@127.0.0.1:5433/scratch venv/bin/python -m backend.tests.run_pg [unittest args]

Each app under test gets its own throwaway schema (t_<hash>) in that scratch database. NEVER point NEXUS_TEST_PG at Supabase
or any database whose data you care about: leftover t_* schemas are dropped at the start of every run.
"""
import os
import sys
import unittest

from backend.src import pg


def main():
    url = os.environ.get("NEXUS_TEST_PG")
    if not url:
        sys.exit("Set NEXUS_TEST_PG to a scratch PostgreSQL database URL.")
    if "supabase" in url:
        sys.exit("Refusing to run tests against Supabase.")
    pg.drop_test_schemas(url)
    suite = unittest.defaultTestLoader.discover("backend/tests", top_level_dir=".")
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    pg.drop_test_schemas(url)
    sys.exit(not result.wasSuccessful())


if __name__ == "__main__":
    main()
