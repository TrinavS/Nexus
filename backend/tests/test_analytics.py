"""Cross-module analytics. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app
from backend.tests.dbhelp import connect

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False, "BILLING_ENFORCE": False, "INBOX_AI_AUTO": False,
       "MARKETING_SIMULATE_ENGAGEMENT": False, "WORKFLOW_SYNC": True, "WORKFLOW_SCHEDULER": False}


class Analytics(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def get(self, days=30):
        r = self.c.get(f"/api/analytics/overview?days={days}")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def sql(self, query, *a):
        db = connect(self.path)
        db.execute(query, a)
        db.commit()
        db.close()

    def add(self, name, stage="New lead", source="Manual"):
        r = self.c.post("/api/crm/contacts", json={"name": name, "company": name + " Co", "stage": stage})
        cid = r.get_json()["id"]
        self.sql("UPDATE contacts SET source = ? WHERE id = ?", source, cid)
        return cid

    def test_periods_are_validated(self):
        for d in ("5", "x", "0"):
            self.assertEqual(self.c.get(f"/api/analytics/overview?days={d}").status_code, 400)
        self.assertEqual(self.get(7)["days"], 7)

    def test_an_empty_workspace_shows_zeros_not_invented_numbers(self):
        r = self.get()
        self.assertEqual((r["leads"]["newLeads"]["value"], r["leads"]["won"]["value"], r["leads"]["conversionRate"]["value"]), (0, 0, None))   # sample contacts are excluded
        self.assertEqual((r["campaigns"]["sent"]["value"], r["campaigns"]["openRate"]["value"]), (0, None))
        self.assertEqual((r["workflows"]["runs"]["value"], r["workflows"]["successRate"]["value"], r["workflows"]["hoursSaved"]["value"]), (0, None, 0))
        self.assertEqual(r["subscription"]["mrrCents"], 0)
        self.assertEqual(r["leads"]["samples"], 12)
        self.assertEqual(len(r["leads"]["series"]), 30)
        self.assertEqual(r["insights"], [])

    def test_lead_conversion_counts_real_moves_and_ignores_samples(self):
        a, b, c = self.add("Ann", source="Webinar"), self.add("Bob", source="Webinar"), self.add("Cy", source="Referral")
        for cid, stage in ((a, "Qualified"), (a, "Customer"), (b, "Lost")):
            self.c.put(f"/api/crm/contacts/{cid}", json={"stage": stage})
        direct = self.add("Dee", stage="Customer")
        L = self.get()["leads"]
        self.assertEqual((L["newLeads"]["value"], L["won"]["value"], L["lost"]["value"]), (4, 2, 1))     # Ann moved, Dee created as a customer
        self.assertEqual(L["conversionRate"]["value"], 50.0)                                              # 2 of the 4 leads created this period
        self.assertEqual({s["source"]: (s["leads"], s["won"]) for s in L["sources"]}, {"Webinar": (2, 1), "Referral": (1, 0), "Manual": (1, 1)})
        self.assertEqual({m["move"]: m["count"] for m in L["moves"]}["Qualified → Customer"], 1)
        st = {x["stage"]: x for x in L["stages"]}
        self.assertEqual((st["New lead"]["entered"], st["Qualified"]["entered"], st["Customer"]["entered"], st["Lost"]["entered"]), (3, 1, 2, 1))
        self.assertEqual((st["Qualified"]["ofNewLeads"], st["Customer"]["ofNewLeads"], st["New lead"]["ofNewLeads"]), (33.3, 66.7, None))
        self.assertEqual(st["New lead"]["avgDaysInStage"], 0)
        self.assertEqual(L["avgDaysToWin"], 0)
        self.assertEqual({f["stage"]: f["count"] for f in L["funnel"]}["Customer"], 2)
        self.assertEqual(L["series"][-1]["value"], 4)
        self.sql("UPDATE contacts SET created_at = ? WHERE id = ?", "2020-01-01T00:00:00", direct)
        self.assertEqual(self.get()["leads"]["newLeads"]["value"], 3)

    def test_stage_history_is_recorded_everywhere_a_stage_changes_and_backfilled_for_old_data(self):
        cid = self.add("Hist")
        self.c.put(f"/api/crm/contacts/{cid}", json={"stage": "Qualified"})
        self.c.post("/api/workflows/", json={"name": "m", "definition": {"trigger": {"type": "manual"}, "steps": [
            {"id": "s", "type": "action", "action": "crm.update_stage", "name": "s", "params": {"contact": str(cid), "stage": "Proposal sent"}}]}})
        self.c.post("/api/workflows/WF-2/runs", json={"payload": {}})
        db = connect(self.path)
        rows = [(r["from_stage"], r["to_stage"]) for r in db.execute("SELECT * FROM stage_history WHERE contact_id = ? ORDER BY id", (cid,))]
        self.assertEqual(rows, [(None, "New lead"), ("New lead", "Qualified"), ("Qualified", "Proposal sent")])
        # a database from before stage history existed: rebuild it from the CRM timeline
        old = db.execute("INSERT INTO contacts (name, company, stage, source, created_at, updated_at) VALUES ('Old', 'Old Co', 'Customer', 'Manual', '2026-01-01T00:00:00', '2026-01-01T00:00:00')").lastrowid
        db.execute("INSERT INTO crm_activities (contact_id, kind, summary, author, created_at) VALUES (?, 'stage', 'Stage: New lead → Customer', 'x', '2026-02-01T00:00:00')", (old,))
        db.execute("DELETE FROM stage_history")
        db.execute("DELETE FROM meta WHERE key = 'stage_history_backfilled'")
        db.commit()
        from backend.src.seed import backfill_stage_history
        backfill_stage_history(db)
        got = [(r["from_stage"], r["to_stage"], r["at"]) for r in db.execute("SELECT * FROM stage_history WHERE contact_id = ? ORDER BY id", (old,))]
        db.close()
        self.assertEqual(got, [(None, "New lead", "2026-01-01T00:00:00"), ("New lead", "Customer", "2026-02-01T00:00:00")])

    def test_the_previous_period_is_the_comparison(self):
        old = self.add("Old")
        self.sql("UPDATE contacts SET created_at = datetime('now', '-40 days') WHERE id = ?", old)
        self.sql("UPDATE contacts SET created_at = replace(created_at, ' ', 'T') WHERE id = ?", old)
        self.add("New1")
        self.add("New2")
        n = self.get(30)["leads"]["newLeads"]
        self.assertEqual((n["value"], n["previous"], n["change"]), (2, 1, 100.0))

    def test_subscription_metrics(self):
        self.assertEqual(self.c.post("/api/billing/payment-method", json={"cardId": "visa_ok"}).status_code, 200)
        self.assertEqual(self.c.post("/api/billing/subscribe", json={"plan": "pro", "interval": "year"}).status_code, 200)
        self.c.post("/api/billing/simulate/renewal")                                   # the trial ends and the first payment is taken
        s = self.get()["subscription"]
        self.assertEqual((s["plan"], s["interval"], s["status"]), ("Pro", "year", "active"))
        self.assertEqual((s["mrrCents"], s["arrCents"]), (49000 // 12, 49000 // 12 * 12))
        self.assertEqual((s["paid"]["value"], s["failedPayments"]["value"]), (49000, 0))
        self.assertEqual(next(u for u in s["usage"] if u["key"] == "tasks")["limit"], 1000)
        self.c.post("/api/billing/payment-method", json={"cardId": "declined"})
        self.c.post("/api/billing/simulate/renewal")
        self.assertEqual(self.get()["subscription"]["failedPayments"]["value"], 1)
        self.assertTrue(any("failed payment" in i["text"] for i in self.get()["insights"]))
        self.c.post("/api/tasks/", json={"text": "Create an invoice for Northstar Studio for ₹750"})
        end = time.time() + 10
        while time.time() < end and not self.c.get("/api/billing/customer-invoices").get_json()["invoices"]:
            time.sleep(0.05)
        s = self.get()["subscription"]
        self.assertEqual((s["issued"]["value"], s["invoicesIssued"]["value"], s["issuedSeries"][-1]["value"]), (75000, 1, 750))

    def test_campaign_success_uses_only_messages_sent_in_the_period(self):
        db = connect(self.path)
        db.execute("INSERT INTO campaigns (id, name, goal, status, audience_json, steps_json, created_by, created_at, updated_at) VALUES (1, 'Spring', 'g', 'running', '{}', '[]', 'x', '2026-01-01T00:00:00', '2026-01-01T00:00:00')")
        cid = db.execute("SELECT id FROM contacts LIMIT 1").fetchone()["id"]
        for i in range(4):
            db.execute("INSERT INTO marketing_messages (campaign_id, contact_id, step, subject, body, sent_at, opened_at, clicked_at, unsubscribed_at) VALUES (1, ?, ?, 's', 'b', datetime('now', 'localtime', '-1 days'), ?, ?, ?)",
                       (cid, i, "2026-10-10T00:00:00" if i < 2 else None, "2026-10-10T00:00:00" if i == 0 else None, "2026-10-10T00:00:00" if i == 3 else None))
        db.execute("INSERT INTO marketing_messages (campaign_id, contact_id, step, subject, body, sent_at) VALUES (1, ?, 9, 's', 'b', '2020-01-01T00:00:00')", (cid,))
        db.commit()
        db.close()
        C = self.get()["campaigns"]
        self.assertEqual((C["sent"]["value"], C["openRate"]["value"], C["clickRate"]["value"], C["unsubscribeRate"]["value"]), (4, 50.0, 25.0, 25.0))
        self.assertEqual((C["rows"][0]["name"], C["rows"][0]["sent"], C["rows"][0]["openRate"]), ("Spring", 4, 50.0))
        self.assertTrue(C["simulated"])
        self.assertEqual(C["byStatus"], {"running": 1})

    def test_workflow_outcomes_across_automations_tasks_and_approvals(self):
        ok = self.c.post("/api/workflows/", json={"name": "Good", "definition": {"trigger": {"type": "manual"}, "steps": [
            {"id": "n", "type": "action", "action": "notify.send", "name": "n", "params": {"title": "x", "message": "", "level": "info"}}]}}).get_json()
        bad = self.c.post("/api/workflows/", json={"name": "Bad", "definition": {"trigger": {"type": "manual"}, "steps": [
            {"id": "w", "type": "action", "action": "ai.generate_text", "name": "Write it", "params": {"prompt": "x"}}], "settings": {"retry": {"max": 0, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": True, "email": ""}}}}).get_json()
        for _ in range(3):
            self.c.post(f"/api/workflows/{ok['id']}/runs", json={"payload": {}})
        self.c.post(f"/api/workflows/{bad['id']}/runs", json={"payload": {}})
        gated = self.c.post("/api/workflows/", json={"name": "Gated", "definition": {"trigger": {"type": "manual"}, "steps": [{"id": "a", "type": "approval", "name": "a", "note": ""}]}}).get_json()
        self.c.post(f"/api/workflows/{gated['id']}/runs", json={"payload": {}})
        W = self.get()["workflows"]
        self.assertEqual((W["runs"]["value"], W["completed"], W["failed"]["value"], W["waiting"]), (5, 3, 1, 1))
        self.assertEqual(W["successRate"]["value"], 75.0)                                                  # 3 of the 4 that finished
        self.assertEqual({w["name"]: (w["runs"], w["failed"]) for w in W["byWorkflow"]}, {"Good": (3, 0), "Bad": (1, 1), "Gated": (1, 0)})
        self.assertEqual(W["failingSteps"], [{"step": "Write it", "count": 1}])
        self.assertEqual(W["approvals"]["pending"], 1)
        self.assertEqual(W["completedSeries"][-1]["value"], 3)
        self.assertEqual(W["failedSeries"][-1]["value"], 1)
        apr = self.c.get("/api/approvals/?status=pending").get_json()["approvals"][0]
        self.c.post(f"/api/approvals/{apr['id']}/approve")
        W = self.get()["workflows"]
        self.assertEqual((W["completed"], W["approvals"]["approved"], W["approvals"]["avgMinutes"]), (4, 1, 0))
        self.assertTrue(any("failed" in i["text"] for i in self.get()["insights"]))
        self.c.put("/api/settings", json={"minutes_saved_per_task": 60})
        self.assertEqual(self.get()["workflows"]["hoursSaved"]["value"], 4.0)                              # 4 completed runs at 60 minutes each

    def test_inbox_and_webinars(self):
        a = self.c.post("/api/inbox/simulate", json={"channel": "email", "from": "a@x.example", "message": "urgent: down", "name": "A"}).get_json()["conversationId"]
        self.c.post("/api/inbox/simulate", json={"channel": "whatsapp", "from": "+14155550100", "message": "hello", "name": "B"})
        self.c.post(f"/api/inbox/conversations/{a}/reply", json={"body": "On it"})
        self.c.patch(f"/api/inbox/conversations/{a}", json={"status": "resolved"})
        I = self.get()["inbox"]
        self.assertEqual((I["conversations"]["value"], I["resolved"]["value"], I["openNow"], I["firstResponseMin"]["value"]), (2, 1, 1, 0))
        self.assertEqual({c["label"] for c in I["byChannel"]}, {"Email", "Whatsapp"})

    def test_export_is_csv_with_a_row_per_metric_and_safe_cells(self):
        r = self.c.get("/api/analytics/export?days=7")
        self.assertEqual(r.mimetype, "text/csv")
        lines = r.get_data(as_text=True).strip().splitlines()
        self.assertEqual(lines[0], "section,metric,last 7 days,previous period")
        self.assertGreater(len(lines), 25)
        self.assertTrue(all(not l.split(",")[2].startswith(("=", "+", "@")) for l in lines[1:]))
        self.assertIn("Workflows,Success rate (%),,", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
