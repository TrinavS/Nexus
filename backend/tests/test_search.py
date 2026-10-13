"""The top-bar search finds records across the workspace and respects what a role may read.

Run:  venv/bin/python -m unittest backend.tests.test_search
"""
import os
import tempfile
import unittest

from backend.app import create_app
from backend.src import search


class GlobalSearch(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), "AI_PROVIDER": "ollama", "OLLAMA_HOST": "http://127.0.0.1:9",
                               "OLLAMA_TIMEOUT": 1, "BILLING_ENFORCE": False, "AUTH_REQUIRED": False, "WORKFLOW_SCHEDULER": False})
        self.c = self.app.test_client()
        for name, company in (("Harshit Rao", "Zenith Tools"), ("Priya Shah", "Acme Labs"), ("Anand Harsh", "Harsh & Sons")):
            res = self.c.post("/api/crm/contacts", json={"name": name, "company": company, "email": name.split()[0].lower() + "@example.com"})
            self.assertEqual(res.status_code, 201, res.get_data(as_text=True))

    def tearDown(self):
        self.dir.cleanup()

    def groups(self, q):
        res = self.c.get("/api/search/", query_string={"q": q})
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        return {g["kind"]: g for g in res.get_json()["groups"]}

    def test_finds_a_contact_by_the_start_of_the_name(self):
        contacts = self.groups("harsh")["contact"]["items"]
        self.assertEqual(contacts[0]["title"], "Harshit Rao")          # name starts with it: ranked first
        self.assertEqual({i["title"] for i in contacts}, {"Harshit Rao", "Anand Harsh"})
        self.assertEqual(contacts[0]["subtitle"], "Zenith Tools")

    def test_finds_by_company_and_email(self):
        self.assertEqual([i["title"] for i in self.groups("acme")["contact"]["items"]], ["Priya Shah"])
        self.assertEqual([i["title"] for i in self.groups("priya@exam")["contact"]["items"]], ["Priya Shah"])

    def test_too_short_or_no_match_is_empty_not_an_error(self):
        self.assertEqual(self.c.get("/api/search/?q=h").get_json()["groups"], [])
        self.assertEqual(self.c.get("/api/search/?q=zzzzzz").get_json()["total"], 0)

    def test_percent_and_underscore_are_searched_literally(self):
        self.assertEqual(self.groups("%"), {})                        # not "match everything"
        self.assertEqual(self.groups("_arshit"), {})

    def test_a_role_only_gets_the_areas_it_may_read(self):
        with self.app.app_context():
            from backend.src.db import get_db
            db = get_db()
            self.assertIn("contact", [g["kind"] for g in search.search(db, "harshit", {"crm.read"})["groups"]])
            self.assertEqual(search.search(db, "harshit", {"orders.read"})["groups"], [])
            self.assertEqual(search.search(db, "harshit", set())["groups"], [])


if __name__ == "__main__":
    unittest.main()
