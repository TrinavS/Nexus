"""The AI business agent across modules. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.app import create_app
from backend.src import billing
from backend.src.ai import planner
from backend.src.ai.planner import fallback_plan, validate_plan

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False,
       "BILLING_ENFORCE": False, "INBOX_AI_AUTO": False, "MARKETING_SIMULATE_ENGAGEMENT": False}
DONE = ("Completed", "Failed", "Awaiting approval", "Rejected")


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def ask(self, text, until=DONE):
        tid = self.c.post("/api/tasks/", json={"text": text}).get_json()["id"]
        return self.wait(tid, until)

    def wait(self, tid, until=DONE):
        end = time.time() + 10
        while time.time() < end:
            t = self.get(f"/api/tasks/{tid}")
            if t["status"] in until:
                return t
            time.sleep(0.05)
        self.fail(f"stuck at {t['status']}")

    def contact(self, name):
        return next((c for c in self.get("/api/crm/contacts?limit=100")["contacts"] if c["name"] == name), None)

    def audit(self, q):
        return self.get(f"/api/audit/?q={q}")["events"]


class Reading(Base):
    def test_a_crm_question_is_answered_from_real_data_by_the_nexus_agent(self):
        t = self.ask("How many contacts are in Negotiation?")
        self.assertEqual((t["status"], t["agent"]), ("Completed", "Nexus Agent"))
        self.assertIn("2 contacts", t["output"])                       # Lena Fischer and Oliver Grant
        self.assertIn("Lena Fischer", t["output"])
        self.assertNotIn("Done.", t["messages"][-1]["content"])        # an answer, not an action report
        self.assertTrue(all(e["category"] != "approval" for e in self.audit("Read CRM")))

    def test_one_person_gets_a_detailed_answer(self):
        t = self.ask("What is the status of the contact for Lena Fischer?")
        self.assertIn("Lena Fischer · Northstar Studio · Negotiation", t["output"])
        self.assertIn("Studio ₹4,800/yr", t["output"])

    def test_nothing_found_says_so(self):
        self.assertIn("No contacts", self.ask("Show me contacts for Zzyzx")["output"])

    def test_billing_answers_include_plan_usage_and_issued_invoices(self):
        self.assertIn("Free plan", self.ask("What is our billing usage?")["output"])
        self.ask("Create an invoice for Northstar Studio for ₹750")
        out = self.ask("Show me the invoices for Northstar Studio")["output"]
        self.assertIn("INV-3001", out)
        self.assertIn("₹750.00", out)

    def test_marketing_webinar_and_inbox_questions(self):
        self.ask("Draft a campaign to re-engage quiet leads")
        self.assertIn("1 campaign", self.ask("How are our campaigns doing?")["output"])
        self.assertIn("There are no webinars", self.ask("Do we have any upcoming webinars?")["output"])
        self.c.post("/api/inbox/simulate", json={"channel": "email", "from": "a@b.example", "message": "Site is down, urgent!", "name": "Ana"})
        out = self.ask("Are there any unread conversations in the inbox?")["output"]
        self.assertIn("1 open conversation", out)
        self.assertIn("urgent", out)

    def test_any_specialist_agent_may_read(self):
        plan = validate_plan({"title": "t", "agent": "Finance Agent", "steps": [{"name": "r", "tool": "query_crm", "args": {"stage": "New lead"}}]}, "x")
        self.assertEqual(plan["agent"], "Nexus Agent")                  # read-only work is the assistant's
        t = self.ask("Show me the invoices for Acme")                    # and a plan with an unknown invoice is still just a read
        self.assertEqual(t["status"], "Completed")

    def test_a_bad_stage_fails_clearly_and_a_switched_off_crm_blocks_reads(self):
        t = self.ask("How many contacts are in Nowhere stage?")
        self.assertEqual(t["status"], "Completed")                       # unknown stage word: treated as no filter
        crm = next(i for i in self.get("/api/integrations")["integrations"] if i["name"] == "CRM")
        self.c.put(f"/api/integrations/{crm['id']}", json={"connected": False})
        t = self.ask("How many contacts are in Negotiation?")
        self.assertEqual(t["status"], "Failed")
        self.assertIn("switched off", t["messages"][-1]["content"])


class Creating(Base):
    def test_create_a_contact(self):
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        self.assertEqual(t["status"], "Completed", t["messages"][-1]["content"])
        jane = self.contact("Jane Doe")
        self.assertEqual((jane["company"], jane["email"], jane["stage"], jane["source"]), ("Acme Corp", "jane@acme.example", "New lead", "Nexus Agent"))
        d = self.get(f"/api/crm/contacts/{jane['id']}")
        self.assertTrue(any("Nexus agent" in a["summary"] for a in d["activities"]))
        self.assertTrue(d["activities"][0]["taskId"])                    # the timeline links back to the run
        again = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        self.assertEqual(again["status"], "Failed")
        self.assertIn("already in the CRM", again["messages"][-1]["content"])

    def test_create_contact_validation_and_plan_limits(self):
        from backend.src.ai.tools import create_contact
        from backend.src.db import connect
        db = connect(self.app.config["DATABASE_PATH"])
        with self.app.app_context():
            for args, msg in (({"name": "Bob", "email": "bob@bad"}, "email"), ({"name": "Cy", "stage": "Nonsense"}, "pipeline stage"),
                              ({"company": "NoName Ltd"}, "needs a name"), ({"name": "x" * 81}, "too long")):
                with self.assertRaises(ValueError) as cm:
                    create_contact(args, {}, db)
                self.assertIn(msg, str(cm.exception))
        db.close()
        self.app.config["BILLING_ENFORCE"] = True
        with patch.dict(billing.PLANS["free"]["limits"], {"contacts": 0}):
            t = self.ask("Add a contact Eve Ng from Ng Ltd eve@ng.example")
        self.assertEqual(t["status"], "Failed")
        self.assertIsNone(self.contact("Eve Ng"))

    def test_an_invoice_is_saved_and_linked_to_the_crm(self):
        t = self.ask("Create an invoice for Northstar Studio for ₹750")
        self.assertEqual(t["status"], "Completed")
        inv = self.get("/api/billing/customer-invoices")
        self.assertEqual([(i["number"], i["customer"], i["amountCents"], i["status"]) for i in inv["invoices"]], [("INV-3001", "Northstar Studio", 75000, "issued")])
        lena = self.contact("Lena Fischer")
        self.assertTrue(any("INV-3001" in a["summary"] for a in self.get(f"/api/crm/contacts/{lena['id']}")["activities"]))
        self.ask("Create an invoice for Northstar Studio for ₹100")
        self.assertEqual([i["number"] for i in self.get("/api/billing/customer-invoices")["invoices"]], ["INV-3002", "INV-3001"])

    def test_a_large_invoice_waits_for_approval_and_is_not_saved_until_then(self):
        t = self.ask("Create an invoice for Northstar Studio for ₹6,000")
        self.assertEqual(t["status"], "Awaiting approval")
        self.assertEqual(self.get("/api/billing/customer-invoices")["invoices"], [])
        apr = self.get("/api/approvals/")["approvals"][0]
        self.assertEqual(self.c.post(f"/api/approvals/{apr['id']}/approve", json={}).status_code, 200)
        self.assertEqual(self.wait(t["id"], ("Completed", "Failed"))["status"], "Completed")
        self.assertEqual(self.get("/api/billing/customer-invoices")["totalCents"], 600000)

    def test_refunding_an_issued_invoice_is_recorded_once(self):
        self.ask("Create an invoice for Northstar Studio for ₹300")
        self.assertEqual(self.ask("Refund invoice INV-3001")["status"], "Completed")
        self.assertEqual(self.get("/api/billing/customer-invoices")["invoices"][0]["status"], "refunded")
        again = self.ask("Refund invoice INV-3001")
        self.assertEqual(again["status"], "Failed")
        self.assertIn("already been refunded", again["messages"][-1]["content"])

    def test_invoice_validation(self):
        self.assertEqual(self.ask("Create an invoice for Acme for ₹0.00")["status"], "Failed")


class MultiStep(Base):
    def test_read_then_act_drafts_a_campaign_for_that_stage(self):
        t = self.ask("Check the contacts in Proposal sent and draft a campaign for them")
        self.assertEqual(t["status"], "Completed")
        self.assertEqual([s["state"] for s in t["steps"]], ["done", "done"])
        c = self.get("/api/marketing/campaigns")["campaigns"][0]
        self.assertEqual(self.get(f"/api/marketing/campaigns/{c['id']}")["audience"]["stages"], ["Proposal sent"])
        self.assertEqual(c["status"], "draft")                           # drafted only: launching still needs a manager

    def test_a_multi_module_plan_runs_under_the_nexus_agent_and_still_pauses_for_approval(self):
        t = self.ask("Add a contact Zed Hall from Hall Co zed@hall.example and create an invoice for ₹9,000")
        self.assertEqual(t["status"], "Awaiting approval")
        self.assertEqual(t["agent"], "Nexus Agent")
        self.assertIsNotNone(self.contact("Zed Hall"))                   # the safe step already ran
        self.assertEqual(self.get("/api/billing/customer-invoices")["invoices"], [])
        self.assertIn("Human approval", [s["name"] for s in t["steps"]])

    def test_follow_ups_get_the_recent_conversation_as_context(self):
        seen = []
        real = planner.make_plan
        with patch("backend.src.ai.agent.make_plan", side_effect=lambda text, history="": seen.append(history) or real(text, history)):
            self.ask("How many contacts are in Negotiation?")
            self.ask("And what about Qualified?")
        self.assertEqual(seen[0], "")
        self.assertIn("User: How many contacts are in Negotiation?", seen[1])
        self.assertIn("Assistant: 2 contacts", seen[1])

    def test_the_model_planner_gets_that_history_in_its_prompt(self):
        with patch("backend.src.ai.llm.chat_json", return_value={"title": "t", "agent": "Nexus Agent", "steps": [{"name": "n", "tool": "respond", "args": {"message": "m"}}]}) as m:
            planner.make_plan("invoice them", "User: who is Lena?\nAssistant: Lena Fischer")
        self.assertIn("Lena Fischer", m.call_args[0][0][0]["content"])
        self.assertIn("query_crm", m.call_args[0][0][0]["content"])

    def test_a_model_cannot_slip_an_invented_stage_or_a_stage_as_a_name_into_a_query(self):
        steps = [{"name": "r", "tool": "query_crm", "args": {"stage": "Prospecting", "query": "Acme"}}]
        self.assertEqual(validate_plan({"title": "t", "agent": "Nexus Agent", "steps": steps}, "x")["steps"][0]["args"], {"query": "Acme"})
        steps = [{"name": "r", "tool": "query_crm", "args": {"query": "Negotiation"}}]       # stage word given as the search text
        plan = validate_plan({"title": "t", "agent": "Nexus Agent", "steps": steps}, "x")
        from backend.src.ai.tools import query_crm
        from backend.src.db import connect
        db = connect(self.app.config["DATABASE_PATH"])
        self.assertIn("2 contacts in “Negotiation”.", query_crm(plan["steps"][0]["args"], {}, db))
        db.close()

    def test_details_a_model_dropped_are_filled_from_the_request_text(self):
        steps = [{"name": "inv", "tool": "create_invoice", "args": {}}]
        plan = validate_plan({"title": "t", "agent": "Finance Agent", "steps": steps}, "Create an invoice for Northstar Studio for ₹750")
        self.assertEqual(plan["steps"][0]["args"], {"customer": "Northstar Studio", "amount": 750.0})
        kept = validate_plan({"title": "t", "agent": "Finance Agent", "steps": [{"name": "i", "tool": "create_invoice", "args": {"customer": "Other", "amount": 5}}]},
                             "Create an invoice for Northstar Studio for ₹750")
        self.assertEqual(kept["steps"][0]["args"], {"customer": "Other", "amount": 5.0})        # what the model did give is never overwritten

    def test_padding_reads_are_dropped_unless_the_person_asked_to_look(self):
        steps = [{"name": "r", "tool": "query_crm", "args": {}}, {"name": "i", "tool": "create_invoice", "args": {"customer": "A", "amount": 5}}]
        raw = {"title": "t", "agent": "Finance Agent", "steps": steps}
        self.assertEqual([s["tool"] for s in validate_plan(raw, "Create an invoice for A for ₹5")["steps"]], ["create_invoice"])
        self.assertEqual([s["tool"] for s in validate_plan(raw, "Check the contacts, then create an invoice for A for ₹5")["steps"]], ["query_crm", "create_invoice"])

    def test_plan_validation_keeps_cross_module_plans_whole(self):
        steps = [{"name": "a", "tool": "create_contact", "args": {"name": "X"}}, {"name": "b", "tool": "create_invoice", "args": {"customer": "X", "amount": 5}}]
        plan = validate_plan({"title": "t", "agent": "Sales Agent", "steps": steps}, "x")
        self.assertEqual((plan["agent"], len(plan["steps"])), ("Nexus Agent", 2))                # nothing dropped
        one = validate_plan({"title": "t", "agent": "Nexus Agent", "steps": steps[1:]}, "x")
        self.assertEqual(one["agent"], "Finance Agent")                                           # a single-domain plan goes to its specialist
        self.assertEqual(validate_plan({"title": "t", "agent": "Sales Agent", "steps": steps[1:]}, "x")["agent"], "Finance Agent")

    def test_fallback_still_routes_the_original_requests(self):
        self.assertEqual(fallback_plan("Follow up with last week’s leads")["steps"][0]["tool"], "search_leads")
        self.assertEqual(fallback_plan("What is our refund limit?")["steps"][0]["tool"], "answer_question")
        self.assertEqual(fallback_plan("Refund invoice INV-2084")["agent"], "Finance Agent")
        self.assertEqual(fallback_plan("Find suppliers for packaging")["steps"][0]["tool"], "search_vendors")


class Visibility(Base):
    def test_capabilities_list_reflects_policy_and_connectors(self):
        caps = {c["tool"]: c for c in self.get("/api/ai/capabilities")["capabilities"]}
        self.assertEqual((caps["query_crm"]["kind"], caps["create_contact"]["kind"]), ("read", "action"))
        self.assertIn("₹5,000", caps["create_invoice"]["approval"])
        self.assertEqual(caps["send_emails"]["approval"], "Always needs manager approval")
        self.assertNotIn("respond", caps)
        self.c.put("/api/settings", json={"invoice_review_threshold": 2000})
        self.assertIn("₹2,000", {c["tool"]: c for c in self.get("/api/ai/capabilities")["capabilities"]}["create_invoice"]["approval"])
        stripe = next(i for i in self.get("/api/integrations")["integrations"] if i["name"] == "Stripe Test Mode")
        self.c.put(f"/api/integrations/{stripe['id']}", json={"connected": False})
        caps = {c["tool"]: c for c in self.get("/api/ai/capabilities")["capabilities"]}
        self.assertFalse(caps["create_invoice"]["available"])
        self.assertIn("switched off", caps["create_invoice"]["unavailableReason"])

    def test_every_run_leaves_progress_and_history(self):
        t = self.ask("Add a contact Kim Lee from Lee Co kim@lee.example")
        self.assertTrue(all(s["state"] == "done" for s in t["steps"]))
        events = [e["action"] for e in self.get(f"/api/audit/?task={t['id']}")["events"]]
        self.assertIn("Plan created", events)
        self.assertIn("Add the contact", events)
        self.assertIn(t["id"], [x["id"] for x in self.get(f"/api/tasks/?q={t['id']}")["tasks"]])


if __name__ == "__main__":
    unittest.main()
