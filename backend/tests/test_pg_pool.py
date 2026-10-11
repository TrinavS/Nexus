"""The PostgreSQL connection pool survives the server dropping connections (needs NEXUS_TEST_PG; skipped on SQLite).
Run: NEXUS_TEST_PG=postgresql://user@127.0.0.1:5433/scratch venv/bin/python -m unittest backend.tests.test_pg_pool"""
import os
import tempfile
import threading
import unittest

import psycopg

from backend.app import create_app
from backend.src import pg

URL = os.environ.get("NEXUS_TEST_PG", "")
CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "OLLAMA_WARMUP": False}


@unittest.skipUnless(URL, "needs a scratch PostgreSQL (NEXUS_TEST_PG)")
class Pool(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "p.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def kill_every_other_connection(self):
        with psycopg.connect(URL, autocommit=True) as k:
            k.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid()")

    def available(self):
        return pg._pool(URL, pg.schema_for(self.path)).in_use()

    def test_requests_recover_after_the_server_drops_every_connection(self):
        self.assertEqual(self.c.get("/api/crm/summary").status_code, 200)
        before = self.available()                             # other tests' background threads may still hold a connection
        self.kill_every_other_connection()
        for _ in range(25):                                   # more requests than the pool has connections: a leak would exhaust it
            self.assertEqual(self.c.get("/api/crm/summary").status_code, 200)
        self.assertLessEqual(self.available(), before)

    def test_concurrent_requests_all_get_a_connection_back(self):
        codes = []

        def hit():
            codes.append(self.app.test_client().get("/api/crm/summary").status_code)
        before = self.available()
        self.kill_every_other_connection()
        threads = [threading.Thread(target=hit) for _ in range(30)]
        [t.start() for t in threads]
        [t.join(60) for t in threads]
        self.assertEqual(codes, [200] * 30)
        self.assertLessEqual(self.available(), before)


if __name__ == "__main__":
    unittest.main()
