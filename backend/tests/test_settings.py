"""Settings, connector switches and CSV export. Everything here must change real behaviour, not just store values.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False,
       "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def put(self, url, **body):
        return self.c.put(url, json=body)

    def run_task(self, text, until=("Completed", "Failed", "Awaiting approval")):
        tid = self.c.post("/api/tasks/", json={"text": text}).get_json()["id"]
        end = time.time() + 10
        while time.time() < end:
            t = self.get(f"/api/tasks/{tid}")
            if t["status"] in until:
                return t
            time.sleep(0.05)
        self.fail(f"stuck at {t['status']}")

    def integration(self, name):
        return [i for i in self.get("/api/integrations")["integrations"] if i["name"] == name][0]

    def switch(self, name, on):
        r = self.put(f"/api/integrations/{self.integration(name)['id']}", connected=on)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()


class Settings(Base):
    def test_defaults_and_what_agents_may_do(self):
        s = self.get("/api/settings")
        self.assertEqual(s["values"], {"workspace_name": "Nexus workspace", "refund_review_threshold": 1000, "refund_high_risk_threshold": 5000,
                                       "discount_limit_pct": 15, "invoice_review_threshold": 5000, "minutes_saved_per_task": 10, "nba_stale_days_late": 5, "nba_stale_days_early": 10,
                                       "plan_review": "off", "sensitive_tools": [], "blocked_tools": []})
        access = {a["agent"]: [t["name"] for t in a["tools"]] for a in s["agentAccess"]}
        self.assertIn("issue_refund", access["Finance Agent"])
        self.assertNotIn("issue_refund", access["Sales Agent"])
        self.assertIn("create_contact", access["Nexus Agent"])                             # the cross-module assistant
        self.assertIn("query_crm", access["Finance Agent"])                                # reading is open to every agent
        self.assertTrue(any("campaign" in line for line in s["alwaysReviewed"]))

    def test_validation(self):
        bad = [{}, {"nope": 1}, {"workspace_name": ""}, {"workspace_name": "x" * 61}, {"discount_limit_pct": 101}, {"discount_limit_pct": -1},
               {"discount_limit_pct": "15"}, {"discount_limit_pct": True}, {"minutes_saved_per_task": 2.5}, {"minutes_saved_per_task": 0},
               {"refund_review_threshold": 9999999}, {"refund_review_threshold": 6000}]            # 6000 > the 5000 high-risk amount
        for body in bad:
            self.assertEqual(self.put("/api/settings", **body).status_code, 400, body)
        self.assertEqual(self.get("/api/settings")["values"]["discount_limit_pct"], 15)           # nothing was saved

    def test_saving_persists_and_is_audited_once(self):
        r = self.put("/api/settings", workspace_name="  Acme Ops ", discount_limit_pct=20, minutes_saved_per_task=15)
        self.assertEqual(r.status_code, 200)
        v = self.get("/api/settings")["values"]
        self.assertEqual((v["workspace_name"], v["discount_limit_pct"], v["minutes_saved_per_task"]), ("Acme Ops", 20, 15))
        self.put("/api/settings", discount_limit_pct=20)                                           # same value again: no new audit entry
        changes = [e for e in self.get("/api/audit/?q=Setting")["events"] if e["action"] == "Setting changed"]
        self.assertEqual(sorted(e["detail"] for e in changes), ["10 → 15", "15 → 20", "Nexus workspace → Acme Ops"])
        app2 = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG})          # survives a restart
        self.assertEqual(app2.test_client().get("/api/settings").get_json()["values"]["workspace_name"], "Acme Ops")

    def test_a_higher_refund_limit_lets_a_big_refund_through_unreviewed(self):
        self.assertEqual(self.run_task("Refund invoice INV-2084")["status"], "Awaiting approval")      # ₹2,480 > ₹1,000
        self.put("/api/settings", refund_high_risk_threshold=20000, refund_review_threshold=3000)
        t = self.run_task("Refund invoice INV-2084")
        self.assertEqual(t["status"], "Completed")
        self.assertIn("Refund of ₹2,480.00", t["output"])

    def test_the_high_risk_line_moves_too(self):
        self.put("/api/settings", refund_review_threshold=1000, refund_high_risk_threshold=2000)
        self.run_task("Refund invoice INV-2084")
        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.assertEqual(apr["risk"], "High")                                                         # 2,480 > the new 2,000 line

    def test_the_discount_limit_governs_offers_and_the_workflow_backstop(self):
        self.assertEqual(self.run_task("Send Juniper Labs a 22% discount offer")["status"], "Awaiting approval")
        self.put("/api/settings", discount_limit_pct=30)
        self.assertEqual(self.run_task("Send Juniper Labs a 22% discount offer")["status"], "Completed")
        wid = self.c.post("/api/workflows/", json={"template": "quick"}).get_json()["id"]            # no review node: only the backstop applies
        r = self.c.post(f"/api/workflows/{wid}/runs", json={"company": "Juniper Labs", "message": "Can we get 22% off?"})
        end = time.time() + 10
        while time.time() < end:
            t = self.get(f"/api/tasks/{r.get_json()['taskId']}")
            if t["status"] != "In Progress":
                break
            time.sleep(0.05)
        self.assertEqual(t["status"], "Completed")
        self.put("/api/settings", discount_limit_pct=10)
        self.assertEqual(self.run_task("Send Juniper Labs a 12% discount offer")["status"], "Awaiting approval")

    def test_the_time_saved_estimate_is_used(self):
        self.run_task("Hello")
        self.assertEqual(self.get("/api/dashboard/stats")["timeSavedMinutes"], 10)
        self.put("/api/settings", minutes_saved_per_task=25)
        s = self.get("/api/dashboard/stats")
        self.assertEqual((s["timeSavedMinutes"], s["minutesPerTask"]), (25, 25))


class Connectors(Base):
    def test_switching_and_audit(self):
        self.assertTrue(self.integration("Email")["connected"])
        off = self.switch("Email", False)
        self.assertEqual((off["connected"], off["status"]), (False, "Switched off"))
        self.switch("Email", True)
        actions = [e["action"] for e in self.get("/api/audit/?q=Integration")["events"]]
        self.assertEqual(actions[:2], ["Integration switched on", "Integration switched off"])
        self.switch("Email", True)                                                                    # no change, no new entry
        self.assertEqual(len([e for e in self.get("/api/audit/?q=Integration")["events"] if "switched" in e["action"]]), 2)

    def test_validation(self):
        slack = self.integration("Slack")
        self.assertFalse(slack["available"])
        r = self.put(f"/api/integrations/{slack['id']}", connected=True)
        self.assertEqual((r.status_code, "isn't available" in r.get_json()["error"]), (409, True))
        self.assertEqual(self.put(f"/api/integrations/{self.integration('CRM')['id']}", connected="yes").status_code, 400)
        self.assertEqual(self.put("/api/integrations/999", connected=True).status_code, 404)

    def test_a_switched_off_connector_stops_the_tasks_that_need_it(self):
        self.switch("Stripe Test Mode", False)
        t = self.run_task("Refund invoice INV-2071")
        self.assertEqual(t["status"], "Failed")
        self.assertIn("Stripe Test Mode connector is switched off", t["steps"][0]["detail"])
        self.assertIn("Turn it on in Integrations", t["messages"][-1]["content"])
        self.switch("Stripe Test Mode", True)
        self.assertEqual(self.run_task("Refund invoice INV-2071")["status"], "Completed")

    def test_it_fails_before_asking_a_manager_to_approve_something_that_cannot_run(self):
        self.switch("Email", False)
        t = self.run_task("Send follow-up emails to last week's leads")
        self.assertEqual(t["status"], "Failed")                                                      # not "Awaiting approval"
        self.assertEqual(self.get("/api/approvals/?status=pending")["counts"]["pending"], 0)
        self.assertEqual({s["name"]: s["state"] for s in t["steps"]}["Sending emails"], "failed")

    def test_crm_off_stops_lead_lookups(self):
        self.switch("CRM", False)
        t = self.run_task("Send follow-up emails to last week's leads")
        self.assertEqual((t["status"], t["steps"][0]["state"]), ("Failed", "failed"))
        self.assertIn("CRM connector is switched off", t["steps"][0]["detail"])

    def test_workflows_respect_the_switches_too(self):
        self.switch("CRM", False)
        r = self.c.post("/api/workflows/WF-1/runs", json={"company": "Juniper Labs", "message": "10% off?"})
        end = time.time() + 10
        while time.time() < end:
            t = self.get(f"/api/tasks/{r.get_json()['taskId']}")
            if t["status"] != "In Progress":
                break
            time.sleep(0.05)
        self.assertEqual(t["status"], "Failed")
        self.assertIn("CRM connector is switched off", [s for s in t["steps"] if s["state"] == "failed"][0]["detail"])

    def test_marketing_needs_the_email_connector(self):
        c = self.c.post("/api/marketing/campaigns", json={"name": "N", "goal": "g", "emails": 2}).get_json()
        self.switch("Email", False)
        r = self.c.post(f"/api/marketing/campaigns/{c['id']}/launch")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Email connector is switched off", r.get_json()["error"])
        self.switch("Email", True)
        apr = self.c.post(f"/api/marketing/campaigns/{c['id']}/launch").get_json()["approvalId"]
        self.c.post(f"/api/approvals/{apr}/approve")
        self.assertEqual(self.get(f"/api/marketing/campaigns/{c['id']}")["stats"]["sent"], 5)
        self.switch("Email", False)                                                                   # mid-sequence
        self.c.post("/api/marketing/simulate/advance", json={"days": 3})
        self.assertEqual(self.get(f"/api/marketing/campaigns/{c['id']}")["stats"]["sent"], 5)       # held back, not lost
        self.switch("Email", True)
        self.c.post("/api/marketing/simulate/advance", json={"days": 1})
        self.assertEqual(self.get(f"/api/marketing/campaigns/{c['id']}")["stats"]["sent"], 10)


class TaskExport(Base):
    def test_csv_follows_the_filters(self):
        self.run_task("Hello")
        self.run_task("Refund invoice INV-2071")
        r = self.c.get("/api/tasks/export")
        self.assertEqual((r.mimetype, "attachment" in r.headers["Content-Disposition"]), ("text/csv", True))
        lines = r.get_data(as_text=True).strip().splitlines()
        self.assertEqual(lines[0], "task_id,name,agent,created_by,status,started")
        self.assertEqual(len(lines), 3)
        finance = self.c.get("/api/tasks/export?agent=Finance Agent").get_data(as_text=True).strip().splitlines()
        self.assertEqual(len(finance), 2)
        self.assertIn("Finance Agent", finance[1])
        nexus = self.get("/api/tasks/?agent=Nexus Agent")["tasks"]
        self.assertEqual([t["agent"] for t in nexus], ["Nexus Agent"])
        self.assertEqual(self.get("/api/tasks/?agent=Nobody")["tasks"], [])

    def test_spreadsheet_formulas_are_neutralised(self):
        self.run_task("=HYPERLINK(\"http://evil.example\")")
        text = self.c.get("/api/tasks/export").get_data(as_text=True)
        self.assertIn("'=HYPERLINK", text)
        self.assertNotIn(",=HYPERLINK", text)


if __name__ == "__main__":
    unittest.main()
