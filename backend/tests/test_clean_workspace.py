"""A fresh workspace has configuration but no invented activity, and everything shown is derived from real rows.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app


class CleanWorkspace(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), "OLLAMA_HOST": "http://127.0.0.1:9",
                               "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "OLLAMA_WARMUP": False, "SEED_DEMO_DATA": False})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def run_task(self, text, until):
        tid = self.c.post("/api/tasks/", json={"text": text}).get_json()["id"]
        end = time.time() + 10
        while time.time() < end:
            t = self.get(f"/api/tasks/{tid}")
            if t["status"] in until:
                return t
            time.sleep(0.05)
        self.fail(f"stuck at {t['status']}")

    def test_no_invented_activity(self):
        self.assertEqual(self.get("/api/tasks/")["tasks"], [])
        self.assertEqual(self.get("/api/approvals/")["counts"], {"pending": 0, "approved": 0, "rejected": 0})
        self.assertEqual(self.get("/api/audit/")["total"], 0)
        stats = self.get("/api/dashboard/stats")
        self.assertEqual((stats["tasksCompleted"], stats["pendingApprovals"], stats["openTasks"], stats["activeAgents"],
                          stats["timeSavedMinutes"], stats["totalAgents"]), (0, 0, 0, 0, 0, 4))

    def test_agents_start_at_zero(self):
        for a in self.get("/api/agents/")["agents"]:
            self.assertEqual((a["tasks"], a["last"], a["status"], a["successRate"]), (0, "Never", "Idle", None), a["name"])

    def test_configuration_is_still_there(self):
        wf = self.get("/api/workflows/WF-1")
        self.assertEqual((len(wf["nodes"]), wf["updatedBy"]), (6, "Starter template"))
        self.assertEqual(len(self.get("/api/knowledge")["sources"]), 3)
        integrations = {i["name"]: i for i in self.get("/api/integrations")["integrations"]}
        self.assertEqual(integrations["Stripe Test Mode"]["usedBy"], "Finance Agent")
        self.assertIn("Sales Agent", integrations["CRM"]["usedBy"])
        self.assertFalse(integrations["Slack"]["connected"])
        self.assertNotIn("Demo state", " ".join(i["status"] for i in integrations.values()))   # no invented "connected" claims

    def test_me(self):
        me = self.get("/api/me")          # demo mode (sign-in off): the configured person, acting as Owner
        self.assertEqual((me["name"], me["initials"], me["role"], me["roleKey"], me["authRequired"]), ("Sarah Chen", "SC", "Owner", "owner", False))
        self.assertIn("settings.edit", me["permissions"])

    def test_stats_and_agent_status_follow_real_work(self):
        self.run_task("Hello", ("Completed",))
        self.assertEqual(self.get("/api/dashboard/stats")["tasksCompleted"], 1)
        self.assertEqual(self.get("/api/dashboard/stats")["timeSavedMinutes"], 10)

        t = self.run_task("Send follow-up emails to last week's leads", ("Awaiting approval",))
        sales = [a for a in self.get("/api/agents/")["agents"] if a["name"] == "Sales Agent"][0]
        self.assertEqual(sales["status"], "Active")                                   # it has a task waiting on a person
        self.assertEqual(self.get("/api/dashboard/stats")["activeAgents"], 1)
        self.assertEqual(self.get("/api/dashboard/stats")["pendingApprovals"], 1)

        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.c.post(f"/api/approvals/{apr['id']}/approve")
        end = time.time() + 10
        while time.time() < end and self.get(f"/api/tasks/{t['id']}")["status"] != "Completed":
            time.sleep(0.05)
        sales = [a for a in self.get("/api/agents/")["agents"] if a["name"] == "Sales Agent"][0]
        self.assertEqual((sales["status"], sales["tasks"], sales["successRate"]), ("Idle", 1, 100.0))
        self.assertEqual(sales["last"], "Just now")

    def test_failures_lower_the_success_rate(self):
        self.run_task("Refund invoice INV-2071", ("Completed",))
        self.run_task("Refund invoice INV-9999", ("Failed",))
        finance = [a for a in self.get("/api/agents/")["agents"] if a["name"] == "Finance Agent"][0]
        self.assertEqual(finance["successRate"], 50.0)

    def test_knowledge_you_add_is_used_to_answer_questions(self):
        r = self.c.post("/api/knowledge", json={"name": "Shipping policy", "content": "Orders ship within 3 business days. Express orders ship the same day."})
        self.assertEqual(r.status_code, 201)
        source = r.get_json()
        self.assertEqual(self.c.post("/api/knowledge", json={"name": "Shipping policy", "content": "x"}).status_code, 409)
        self.assertEqual(self.c.post("/api/knowledge", json={"name": "", "content": "x"}).status_code, 400)
        self.assertEqual(self.c.post("/api/knowledge", json={"name": "Empty", "content": "  "}).status_code, 400)
        self.assertEqual(self.c.post("/api/knowledge", json={"name": "Big", "content": "x" * 4001}).status_code, 400)

        t = self.run_task("How fast do orders ship?", ("Completed",))             # model offline -> keyword match on the new source
        self.assertIn("Shipping policy", t["output"])
        self.assertIn("3 business days", t["output"])

        self.assertEqual(self.c.delete(f"/api/knowledge/{source['id']}").status_code, 200)
        self.assertEqual(self.c.delete(f"/api/knowledge/{source['id']}").status_code, 404)
        self.assertEqual(len(self.get("/api/knowledge")["sources"]), 3)


if __name__ == "__main__":
    unittest.main()
