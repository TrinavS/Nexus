"""End-to-end task flow with Ollama disabled (rule-based planner) and no step delay.

Run:  venv/bin/python -m unittest discover -s backend/tests -t .
"""
import os
import tempfile
import time
import unittest

from backend.app import create_app
from backend.src.ai.agent import resume_task
from backend.src.ai.planner import validate_plan


class TaskFlow(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "DATABASE_PATH": os.path.join(self.dir.name, "t.db"),
            "OLLAMA_HOST": "http://127.0.0.1:9",  # nothing listens here -> fallback planner
            "OLLAMA_TIMEOUT": 1,
            "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "SEED_DEMO_DATA": True,
        })
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def wait(self, task_id, statuses, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            t = self.c.get(f"/api/tasks/{task_id}").get_json()
            if t["status"] in statuses:
                return t
            time.sleep(0.05)
        self.fail(f"task stuck at {t['status']}")

    def create(self, text):
        r = self.c.post("/api/tasks/", json={"text": text})
        self.assertEqual(r.status_code, 201)
        return r.get_json()["id"]

    def test_validation(self):
        self.assertEqual(self.c.post("/api/tasks/", json={"text": "  "}).status_code, 400)
        self.assertEqual(self.c.post("/api/tasks/", json={"text": "x" * 1001}).status_code, 400)

    def test_simple_task_completes(self):
        t = self.wait(self.create("Schedule a team meeting next week"), {"Completed", "Failed"})
        self.assertEqual(t["status"], "Completed")
        self.assertEqual(t["agent"], "Scheduling Agent")
        self.assertTrue(all(s["state"] == "done" for s in t["steps"]))
        self.assertIn("scheduled", t["output"])
        self.assertEqual(t["messages"][0]["role"], "user")

    def test_small_refund_runs_without_approval(self):
        t = self.wait(self.create("Refund invoice INV-2071"), {"Completed", "Failed"})
        self.assertEqual(t["status"], "Completed")
        self.assertIn("₹640.00", t["output"])

    def test_refund_over_threshold_pauses_then_resumes(self):
        tid = self.create("Issue a refund for invoice INV-2084")
        t = self.wait(tid, {"Awaiting approval", "Failed"})
        self.assertEqual(t["status"], "Awaiting approval")
        self.assertEqual([s["state"] for s in t["steps"]], ["done", "live", "pending"])
        self.assertEqual(t["steps"][1]["name"], "Human approval")
        approvals = self.c.get("/api/approvals/?status=pending").get_json()["approvals"]
        mine = [a for a in approvals if a["taskId"] == tid]
        self.assertEqual(len(mine), 1)
        self.assertEqual((mine[0]["amount"], mine[0]["risk"]), ("₹2,480.00", "Medium"))

        resume_task(self.app, tid, True, "Test Manager")
        t = self.wait(tid, {"Completed", "Failed"})
        self.assertEqual(t["status"], "Completed")
        self.assertTrue(all(s["state"] == "done" for s in t["steps"]))
        self.assertIn("Refund of ₹2,480.00", t["output"])

    def test_rejection_skips_remaining_steps(self):
        tid = self.create("Issue a refund for invoice INV-2084")
        self.wait(tid, {"Awaiting approval"})
        resume_task(self.app, tid, False, "Test Manager")
        t = self.wait(tid, {"Rejected"})
        self.assertEqual(t["steps"][-1]["state"], "skipped")
        self.assertNotIn("Refund of", t["output"])

    def test_lead_followup_always_needs_approval_before_sending(self):
        tid = self.create("Send follow-up emails to last week's leads")
        t = self.wait(tid, {"Awaiting approval", "Failed"})
        states = {s["name"]: s["state"] for s in t["steps"]}
        self.assertEqual(states["Sending emails"], "pending")
        self.assertIn("9 leads", t["steps"][1]["detail"])

    def test_unknown_invoice_fails_cleanly(self):
        t = self.wait(self.create("Refund invoice INV-9999"), {"Failed", "Completed"})
        self.assertEqual(t["status"], "Failed")
        self.assertIn("not found", t["messages"][-1]["content"])

    def test_plan_validation_enforces_agent_permissions(self):
        raw = {"title": "x", "agent": "Sales Agent", "steps": [
            {"name": "Look up", "tool": "get_invoice", "args": {"invoice_id": "INV-1"}},
            {"name": "Hack", "tool": "rm_rf", "args": {}}]}
        plan = validate_plan(raw, "x")
        self.assertEqual(plan["agent"], "Finance Agent")          # reassigned: Sales can't read invoices
        self.assertEqual([s["tool"] for s in plan["steps"]], ["get_invoice"])  # unknown tool dropped


if __name__ == "__main__":
    unittest.main()
