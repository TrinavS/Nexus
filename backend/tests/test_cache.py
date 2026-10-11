"""The short-lived response cache (used when the database is remote).
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import unittest
from unittest import mock

from backend.app import create_app
from backend.src import cache
from backend.tests.test_rbac import CFG, token


class Cache(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG, "AUTH_REQUIRED": False, "RESPONSE_CACHE": True})
        self.c = self.app.test_client()
        cache.clear()

    def tearDown(self):
        cache.clear()
        self.dir.cleanup()

    def test_a_repeated_read_is_served_without_touching_the_database(self):
        first = self.c.get("/api/crm/summary").get_json()
        with mock.patch("backend.src.routes.crm.scalars", side_effect=AssertionError("hit the database")):
            self.assertEqual(self.c.get("/api/crm/summary").get_json(), first)

    def test_any_write_empties_the_cache_so_your_own_change_shows_at_once(self):
        before = self.c.get("/api/crm/summary").get_json()["total"]
        self.assertEqual(self.c.post("/api/crm/contacts", json={"name": "Zed", "company": "Zed Co", "stage": "New lead"}).status_code, 201)
        self.assertEqual(self.c.get("/api/crm/summary").get_json()["total"], before + 1)

    def test_answers_are_never_shared_between_people(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "r.db"), **CFG, "RESPONSE_CACHE": True})
        c = app.test_client()
        owner = {"Authorization": "Bearer " + token("s1", "o@x.test", "Olive Owner")}
        pending = {"Authorization": "Bearer " + token("s2", "p@x.test", "Pat Pending")}
        self.assertEqual(c.get("/api/me", headers=owner).get_json()["roleKey"], "owner")
        self.assertEqual(c.get("/api/me", headers=pending).get_json()["roleKey"], "pending")      # not Olive's cached answer
        self.assertEqual(c.get("/api/crm/summary", headers=owner).status_code, 200)
        self.assertEqual(c.get("/api/crm/summary", headers=pending).status_code, 403)             # permissions are checked before the cache

    def test_only_listed_reads_are_cached_and_errors_are_not(self):
        self.assertEqual(cache.lifetime("/api/tasks/NXS-1"), 0)                 # live task progress is never cached
        self.assertEqual(cache.lifetime("/api/audit/"), 0)
        self.assertGreater(cache.lifetime("/api/dashboard/stats"), 0)
        self.assertEqual(self.c.get("/api/crm/contacts/99999").status_code, 404)
        self.assertEqual(self.c.get("/api/crm/contacts/99999").status_code, 404)

    def test_off_means_off(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "o.db"), **CFG, "AUTH_REQUIRED": False, "RESPONSE_CACHE": False})
        c = app.test_client()
        c.get("/api/crm/summary")
        c.post("/api/crm/contacts", json={"name": "A", "company": "B", "stage": "New lead"})
        self.assertEqual(c.get("/api/crm/summary").get_json()["total"], 13)


if __name__ == "__main__":
    unittest.main()
