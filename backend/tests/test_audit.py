"""Audit trail. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app
from backend.tests import dbhelp


class Audit(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, "OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "SEED_DEMO_DATA": True})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def events(self, qs=""):
        return self.c.get("/api/audit/?" + qs).get_json()

    def test_filters(self):
        self.assertEqual(self.events()["total"], 9)
        self.assertEqual({e["agent"] for e in self.events("agent=Finance Agent")["events"]}, {"Finance Agent"})
        self.assertEqual(self.events("result=Failed")["total"], 1)
        self.assertEqual({e["category"] for e in self.events("category=approval")["events"]}, {"approval"})
        self.assertEqual(self.events("task=NXS-2048")["total"], 4)
        self.assertEqual(self.events("q=INV-2084")["total"], 3)
        self.assertEqual(self.events("since=today")["total"], 7)       # two events are from yesterday
        self.assertEqual(self.events("since=30d")["total"], 9)

    def test_paging_and_order(self):
        page = self.events("limit=3&offset=3")
        self.assertEqual((len(page["events"]), page["total"]), (3, 9))
        asc = self.events("task=NXS-2048&order=asc")["events"]
        self.assertEqual(asc[0]["action"], "Task created")
        self.assertEqual(asc[-1]["action"], "Requested approval")
        self.assertEqual(asc[0]["taskName"], "Follow up with last week’s leads")

    def test_bad_filter_values_are_rejected(self):
        self.assertEqual(self.c.get("/api/audit/?category=nope").status_code, 400)
        self.assertEqual(self.c.get("/api/audit/?since=yesterday").status_code, 400)

    def test_filter_options(self):
        o = self.c.get("/api/audit/filters").get_json()
        self.assertIn("Finance Agent", o["agents"])
        self.assertIn("Sarah Chen", o["actors"])
        self.assertEqual({c["id"] for c in o["categories"]}, {"approval", "data", "action", "system"})

    def test_csv_export_respects_filters(self):
        r = self.c.get("/api/audit/export?result=Failed")
        self.assertEqual(r.mimetype, "text/csv")
        self.assertIn("attachment", r.headers["Content-Disposition"])
        lines = r.get_data(as_text=True).strip().splitlines()
        self.assertEqual(len(lines), 2)                               # header + the one failed event
        self.assertIn("Vendor directory timed out", lines[1])

    def test_database_refuses_edits_and_deletes(self):
        db = dbhelp.connect(self.path)
        with self.assertRaisesRegex(dbhelp.DatabaseError, "append-only"):
            db.execute("UPDATE audit_log SET result = 'Success'")
        with self.assertRaisesRegex(dbhelp.DatabaseError, "append-only"):
            db.execute("DELETE FROM audit_log")
        db.close()

    def test_full_task_leaves_a_linked_trail(self):
        tid = self.c.post("/api/tasks/", json={"text": "Send follow-up emails to last week's leads"}).get_json()["id"]
        end = time.time() + 10
        while time.time() < end and self.c.get(f"/api/tasks/{tid}").get_json()["status"] != "Awaiting approval":
            time.sleep(0.05)
        approval = [a for a in self.c.get("/api/approvals/?status=pending").get_json()["approvals"] if a["taskId"] == tid][0]
        self.c.post(f"/api/approvals/{approval['id']}/approve", json={"note": "ok"})
        while time.time() < end and self.c.get(f"/api/tasks/{tid}").get_json()["status"] != "Completed":
            time.sleep(0.05)

        trail = self.events(f"task={tid}&order=asc")["events"]
        actions = [e["action"] for e in trail]
        self.assertEqual(actions[0], "Task created")
        self.assertEqual(actions[1], "Plan created")
        self.assertIn("Requested approval", actions)
        self.assertIn("Approval approved", actions)
        self.assertEqual(actions[-1], "Sending emails")
        self.assertEqual({e["taskId"] for e in trail}, {tid})
        cats = {e["action"]: e["category"] for e in trail}
        self.assertEqual((cats["Checking CRM"], cats["Sending emails"], cats["Approval approved"]), ("data", "action", "approval"))


if __name__ == "__main__":
    unittest.main()
