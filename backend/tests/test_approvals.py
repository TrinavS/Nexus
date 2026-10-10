"""Approval endpoints. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app


class Approvals(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({
            "DATABASE_PATH": os.path.join(self.dir.name, "t.db"),
            "OLLAMA_HOST": "http://127.0.0.1:9",
            "OLLAMA_TIMEOUT": 1,
            "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "SEED_DEMO_DATA": True,
        })
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def task(self, tid, statuses, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            t = self.c.get(f"/api/tasks/{tid}").get_json()
            if t["status"] in statuses:
                return t
            time.sleep(0.05)
        self.fail(f"{tid} stuck at {t['status']}")

    def counts(self):
        return self.c.get("/api/approvals/").get_json()["counts"]

    def test_seeded_counts_and_validation(self):
        self.assertEqual(self.counts(), {"pending": 2, "approved": 0, "rejected": 0})
        self.assertEqual(self.c.get("/api/approvals/?status=bogus").status_code, 400)
        self.assertEqual(self.c.get("/api/dashboard/stats").get_json()["openTasks"], 2)

    def test_approving_seeded_refund_runs_it(self):
        r = self.c.post("/api/approvals/APR-1048/approve", json={"note": "Duplicate confirmed"})
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual((body["status"], body["decidedBy"], body["note"]), ("approved", "Sarah Chen", "Duplicate confirmed"))
        t = self.task("NXS-2045", {"Completed", "Failed"})
        self.assertEqual(t["status"], "Completed")
        self.assertIn("Refund of $2,480.00", t["output"])
        self.assertEqual(self.counts(), {"pending": 1, "approved": 1, "rejected": 0})
        self.assertEqual(len(self.c.get("/api/approvals/?status=approved").get_json()["approvals"]), 1)

    def test_rejecting_stops_the_task(self):
        self.assertEqual(self.c.post("/api/approvals/APR-1048/reject").status_code, 200)
        t = self.task("NXS-2045", {"Rejected", "Failed"})
        self.assertEqual(t["status"], "Rejected")
        self.assertEqual(t["steps"][-1]["state"], "skipped")
        self.assertNotIn("Refund of", t["output"])

    def test_double_decision_is_conflict(self):
        self.assertEqual(self.c.post("/api/approvals/APR-1048/approve").status_code, 200)
        r = self.c.post("/api/approvals/APR-1048/reject")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already approved", r.get_json()["error"])
        self.task("NXS-2045", {"Completed"})

    def test_unknown_approval_is_404(self):
        self.assertEqual(self.c.post("/api/approvals/APR-0000/approve").status_code, 404)

    def test_approval_without_task_only_records_decision(self):
        self.assertEqual(self.c.post("/api/approvals/APR-1045/reject").status_code, 200)
        self.assertEqual(self.counts()["rejected"], 1)

    def test_decision_is_audited(self):
        self.c.post("/api/approvals/APR-1045/approve", json={"note": "ok"})
        events = self.c.get("/api/audit/?q=Approval").get_json()["events"]
        top = next(e for e in events if e["action"] == "Approval approved")      # not events[0]: the demo seed has events stamped later in the day
        self.assertEqual(top["actor"], "Sarah Chen")
        self.assertIn("“ok”", top["detail"])

    def test_new_task_full_loop_over_http(self):
        tid = self.c.post("/api/tasks/", json={"text": "Send follow-up emails to last week's leads"}).get_json()["id"]
        self.task(tid, {"Awaiting approval"})
        apr = [a for a in self.c.get("/api/approvals/?status=pending").get_json()["approvals"] if a["taskId"] == tid][0]
        self.assertEqual(apr["amount"], "9 emails")
        self.c.post(f"/api/approvals/{apr['id']}/approve")
        t = self.task(tid, {"Completed", "Failed"})
        self.assertEqual(t["status"], "Completed")
        self.assertIn("9 emails queued", t["output"])
        self.assertEqual([s["state"] for s in t["steps"]], ["done"] * 4)


if __name__ == "__main__":
    unittest.main()
