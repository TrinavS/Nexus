"""The AI action control plane. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.app import create_app
from backend.tests.dbhelp import connect

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False,
       "WORKFLOW_SYNC": True, "WORKFLOW_SCHEDULER": False, "INBOX_AI_AUTO": False}
SETTLED = ("Completed", "Failed", "Awaiting approval", "Awaiting review", "Rejected")


def plan_of(*steps, agent="Nexus Agent", title="Test plan"):
    return {"title": title, "agent": agent, "summary": "", "notes": [], "steps": [{"name": n, "detail": "", "tool": t, "args": a} for n, t, a in steps]}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()
        self.settings(plan_review="writes")

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def settings(self, **kw):
        r = self.c.put("/api/settings", json=kw)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def get(self, url):
        return self.c.get(url).get_json()

    def wait(self, tid, until=SETTLED):
        end = time.time() + 10
        while time.time() < end:
            t = self.get(f"/api/tasks/{tid}")
            if t["status"] in until:
                time.sleep(0.15)                       # the status changes a moment before the closing chat message is written
                return self.get(f"/api/tasks/{tid}")
            time.sleep(0.05)
        self.fail(f"{tid} stuck at {t['status']}")

    def ask(self, text, until=SETTLED, plan=None):
        if plan is not None:
            with patch("backend.src.ai.agent.make_plan", return_value=(plan, "test")):
                tid = self.c.post("/api/tasks/", json={"text": text}).get_json()["id"]
                return self.wait(tid, until)
        tid = self.c.post("/api/tasks/", json={"text": text}).get_json()["id"]
        return self.wait(tid, until)

    def run_plan(self, task, until=SETTLED):
        r = self.c.post(f"/api/tasks/{task['id']}/execute", json={"planHash": task["plan"]["hash"]})
        self.assertEqual(r.status_code, 202, r.get_data(as_text=True))
        return self.wait(task["id"], until)

    def contacts(self, q=""):
        return self.get(f"/api/crm/contacts?limit=200&q={q}")["contacts"]

    def invoices(self):
        return self.get("/api/billing/customer-invoices")["invoices"]

    def audit(self, q):
        return self.get(f"/api/audit/?q={q}")["events"]


class Review(Base):
    def test_a_question_runs_straight_away_but_a_plan_that_changes_records_waits_for_review(self):
        self.assertEqual(self.ask("How many contacts are in Negotiation?")["status"], "Completed")
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        self.assertEqual(t["status"], "Awaiting review")
        self.assertEqual([c for c in self.contacts() if c["name"] == "Jane Doe"], [])                  # nothing has happened yet
        self.assertIn("Review the plan", t["messages"][-1]["content"])
        self.assertTrue(any(e["action"] == "Plan awaiting review" for e in self.audit("Plan awaiting")))

    def test_the_review_shows_the_actions_targets_expected_outcomes_and_checks(self):
        t = self.ask("Create an invoice for Northstar Studio for ₹750")
        p = t["plan"]
        self.assertEqual((p["version"], p["awaitingReview"], p["editable"], p["canExecute"]), (1, True, True, True))
        self.assertEqual(len(p["hash"]), 64)
        s = p["steps"][0]
        self.assertEqual((s["tool"], s["kind"], s["args"]), ("create_invoice", "write", {"customer": "Northstar Studio", "amount": 750.0}))
        self.assertEqual([x["type"] for x in s["targets"]], ["Customer", "New invoice"])
        self.assertIn("linked to CRM contact Lena Fischer", s["targets"][0]["note"])
        self.assertIn("saved in Billing", s["outcome"])
        self.assertEqual({c["name"]: c["status"] for c in s["checks"]}, {"Permission": "pass", "Required data": "pass", "Integration": "pass", "Duplicates": "pass", "Approval": "pass"})
        self.assertEqual(self.invoices(), [])

    def test_running_the_reviewed_plan_executes_verifies_and_records_everything(self):
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        done = self.run_plan(t)
        self.assertEqual(done["status"], "Completed")
        jane = next(c for c in self.contacts() if c["name"] == "Jane Doe")
        self.assertEqual(jane["email"], "jane@acme.example")
        r = done["plan"]["report"]
        self.assertEqual((len(r["completed"]), len(r["unverified"]), len(r["failed"])), (1, 0, 0))
        self.assertIn("is in the CRM", r["completed"][0]["detail"])
        self.assertIn("Completed and verified (1)", done["messages"][-1]["content"])
        self.assertIn("✓ Verified", next(s for s in done["steps"] if s["name"])["detail"])
        trace = self.get(f"/api/tasks/{t['id']}/trace")
        self.assertEqual((len(trace["plans"]), trace["plans"][0]["current"], trace["executions"][0]["verification"], trace["executions"][0]["planHash"]), (1, True, "verified", t["plan"]["hash"]))
        self.assertEqual(trace["executions"][0]["executedBy"], "Sarah Chen")
        events = self.audit(t["id"]) if False else self.get(f"/api/audit/?task={t['id']}")["events"]
        text = " ".join(e["detail"] for e in events)
        self.assertIn(f"plan v1 #{t['plan']['hash'][:8]}", text)
        self.assertIn("Plan authorised", [e["action"] for e in events])

    def test_starting_a_plan_needs_the_exact_version_the_person_saw(self):
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        self.assertEqual(self.c.post(f"/api/tasks/{t['id']}/execute", json={"planHash": "0" * 64}).status_code, 409)
        self.assertEqual(self.c.post(f"/api/tasks/{t['id']}/execute", json={}).status_code, 409)
        self.assertEqual([c for c in self.contacts() if c["name"] == "Jane Doe"], [])
        self.run_plan(t)
        self.assertEqual(self.c.post(f"/api/tasks/{t['id']}/execute", json={"planHash": t["plan"]["hash"]}).status_code, 409)       # it can't be run twice

    def test_a_rejected_plan_changes_nothing(self):
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        r = self.c.post(f"/api/tasks/{t['id']}/reject-plan", json={"note": "not now"})
        self.assertEqual((r.status_code, r.get_json()["status"]), (200, "Rejected"))
        self.assertEqual([c for c in self.contacts() if c["name"] == "Jane Doe"], [])
        self.assertEqual(self.c.post(f"/api/tasks/{t['id']}/execute", json={"planHash": t["plan"]["hash"]}).status_code, 409)
        self.assertTrue(any(e["action"] == "Plan rejected" for e in self.audit("Plan rejected")))

    def test_review_modes(self):
        self.settings(plan_review="off")
        self.assertEqual(self.ask("Add a contact Zed Hall from Hall Co zed@hall.example")["status"], "Completed")      # off: safety checks and approvals still apply
        self.settings(plan_review="always")
        self.assertEqual(self.ask("Find suppliers for packaging")["status"], "Awaiting review")                          # always: even a plan that only prepares things
        self.assertEqual(self.ask("How many contacts are in Negotiation?")["status"], "Completed")                       # but answering a question never waits
        self.assertEqual(self.c.put("/api/settings", json={"plan_review": "sometimes"}).status_code, 400)


class Preflight(Base):
    def test_duplicates_are_blocked_before_and_not_just_after(self):
        priya = next(c for c in self.contacts() if c["name"] == "Priya Nair")
        t = self.ask(f"Add a contact Priya Nair from Juniper Labs {priya['email']}")
        s = t["plan"]["steps"][0]
        dup = next(c for c in s["checks"] if c["name"] == "Duplicates")
        self.assertEqual(dup["status"], "block")
        self.assertIn("already in the CRM", dup["message"])
        self.assertEqual((t["plan"]["canExecute"], t["plan"]["blockedCount"]), (False, 1))
        r = self.c.post(f"/api/tasks/{t['id']}/execute", json={"planHash": t["plan"]["hash"]})
        self.assertEqual(r.status_code, 409)
        self.assertIn("didn't pass the safety checks", r.get_json()["error"])
        self.assertEqual(self.get(f"/api/tasks/{t['id']}")["status"], "Awaiting review")

    def test_a_blocked_plan_can_be_fixed_by_editing_it_and_runs_as_a_new_version(self):
        priya = next(c for c in self.contacts() if c["name"] == "Priya Nair")
        t = self.ask(f"Add a contact Priya Nair from Juniper Labs {priya['email']}")
        r = self.c.patch(f"/api/tasks/{t['id']}/plan", json={"steps": [{"index": 0, "args": {"name": "Priya N. Two", "email": "priya.two@juniperlabs.example"}}]})
        self.assertEqual(r.status_code, 200)
        p = r.get_json()["plan"]
        self.assertEqual((p["version"], p["canExecute"], p["hash"] != t["plan"]["hash"], [v["reason"] for v in p["versions"]]), (2, True, True, ["planned", "edited"]))
        done = self.run_plan(r.get_json())
        self.assertEqual(done["status"], "Completed")
        self.assertEqual(done["plan"]["report"]["completed"][0]["title"], done["plan"]["steps"][0]["name"])
        self.assertEqual([e["planVersion"] for e in self.get(f"/api/tasks/{t['id']}/trace")["executions"]], [2])

    def test_required_data_and_unknown_values_are_checked(self):
        t = self.ask("x", plan=plan_of(("Add", "create_contact", {"email": "not-an-email"}), ("Invoice", "create_invoice", {"customer": "Acme", "amount": -5}),
                                       ("Offer", "send_discount_offer", {"customer": "Acme", "discount_pct": 150}), ("Event", "create_event", {})))
        msgs = {s["tool"]: next((c["message"] for c in s["checks"] if c["name"] == "Required data" and c["status"] == "block"), None) for s in t["plan"]["steps"]}
        self.assertEqual(msgs["create_contact"], "A contact needs a name.")
        self.assertEqual(msgs["create_invoice"], "An invoice needs an amount above ₹0.")
        self.assertEqual(msgs["send_discount_offer"], "The discount must be between 1% and 100%.")
        self.assertEqual(msgs["create_event"], "The event needs a title.")
        self.assertFalse(t["plan"]["canExecute"])

    def test_a_switched_off_connector_blocks_the_step(self):
        stripe = next(i for i in self.get("/api/integrations")["integrations"] if i["name"] == "Stripe Test Mode")
        self.c.put(f"/api/integrations/{stripe['id']}", json={"connected": False})
        t = self.ask("Create an invoice for Northstar Studio for ₹750")
        self.assertEqual(next(c for c in t["plan"]["steps"][0]["checks"] if c["name"] == "Integration")["status"], "block")
        self.assertFalse(t["plan"]["canExecute"])

    def test_the_admin_can_switch_an_action_off_for_agents(self):
        self.settings(blocked_tools=["create_invoice"])
        t = self.ask("Create an invoice for Northstar Studio for ₹750")
        perm = next(c for c in t["plan"]["steps"][0]["checks"] if c["name"] == "Permission")
        self.assertEqual((perm["status"], t["plan"]["canExecute"]), ("block", False))
        self.assertIn("switched off for AI agents", perm["message"])
        self.assertEqual(self.c.post(f"/api/tasks/{t['id']}/execute", json={"planHash": t["plan"]["hash"]}).status_code, 409)
        self.assertEqual(self.invoices(), [])
        self.assertEqual(self.c.put("/api/settings", json={"blocked_tools": ["nothing"]}).status_code, 400)
        self.assertEqual(self.c.put("/api/settings", json={"sensitive_tools": ["create_invoice"]}).status_code, 400)       # can't be both blocked and sensitive

    def test_the_same_invoice_twice_and_the_same_refund_twice_are_caught(self):
        self.run_plan(self.ask("Create an invoice for Northstar Studio for ₹750"))
        again = self.ask("Create an invoice for Northstar Studio for ₹750")
        self.assertEqual(again["plan"]["steps"][0]["checks"][3]["status"], "block")
        self.assertIn("same customer and amount", again["plan"]["steps"][0]["checks"][3]["message"])
        self.assertEqual(len(self.invoices()), 1)
        self.run_plan(self.ask("Refund invoice INV-3001"))
        second = self.ask("Refund invoice INV-3001")
        refund = next(x for x in second["plan"]["steps"] if x["tool"] == "issue_refund")
        self.assertIn("already been refunded", next(c for c in refund["checks"] if c["name"] == "Duplicates")["message"])
        self.assertFalse(second["plan"]["canExecute"])

    def test_identical_actions_in_quick_succession_are_blocked_across_tasks(self):
        offer = lambda: self.ask("x", plan=plan_of(("Event", "create_event", {"title": "Design review", "when": "Friday"}), agent="Scheduling Agent"))   # noqa: E731
        self.run_plan(offer())
        dup = offer()
        self.assertIn("already ran in the last 10 minutes", next(c for c in dup["plan"]["steps"][0]["checks"] if c["name"] == "Duplicates")["message"])

    def test_an_action_the_agent_may_not_use_is_blocked(self):
        t = self.ask("x", plan=plan_of(("Refund", "issue_refund", {"invoice_id": "INV-2084", "amount": 50}), agent="Sales Agent"))
        self.assertEqual(next(c for c in t["plan"]["steps"][0]["checks"] if c["name"] == "Permission")["status"], "block")


class Approval(Base):
    def big_invoice(self):
        return self.ask("Create an invoice for Northstar Studio for ₹9,000")

    def test_sensitive_steps_still_pause_after_the_plan_is_authorised_and_the_approval_names_the_plan(self):
        t = self.big_invoice()
        self.assertEqual(t["plan"]["approvalsNeeded"], [0])
        self.assertIn("Invoice exceeds", t["plan"]["steps"][0]["approval"]["reason"])
        waiting = self.run_plan(t, ("Awaiting approval", "Completed", "Failed"))
        self.assertEqual(waiting["status"], "Awaiting approval")
        a = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.assertEqual((a["planVersion"], a["planHash"], a["stepIndex"], a["planCurrent"]), (1, t["plan"]["hash"], 0, True))
        self.assertIn(f"plan v1 (#{t['plan']['hash'][:8]})", a["context"])
        self.assertEqual(self.invoices(), [])
        self.c.post(f"/api/approvals/{a['id']}/approve", json={"planHash": a["planHash"]})
        done = self.wait(t["id"], ("Completed", "Failed"))
        self.assertEqual(done["status"], "Completed")
        tr = self.get(f"/api/tasks/{t['id']}/trace")
        self.assertEqual((tr["approvals"][0]["status"], tr["approvals"][0]["planHash"], tr["executions"][0]["approvalId"]), ("approved", t["plan"]["hash"], a["id"]))
        self.assertEqual(done["plan"]["report"]["completed"][0]["approvalId"], a["id"])
        self.assertIn(f"approved as {a['id']}", " ".join(e["detail"] for e in self.get(f"/api/audit/?task={t['id']}")["events"]))

    def test_an_approval_is_refused_if_the_reviewer_saw_a_different_plan(self):
        t = self.big_invoice()
        self.run_plan(t, ("Awaiting approval",))
        a = self.get("/api/approvals/?status=pending")["approvals"][0]
        r = self.c.post(f"/api/approvals/{a['id']}/approve", json={"planHash": "f" * 64})
        self.assertEqual(r.status_code, 409)
        self.assertIn("different version of the plan", r.get_json()["error"])
        self.assertEqual(self.get("/api/approvals/?status=pending")["counts"]["pending"], 1)
        self.assertEqual(self.invoices(), [])

    def test_changing_the_plan_withdraws_the_approval_and_the_old_one_cannot_be_used(self):
        t = self.big_invoice()
        self.run_plan(t, ("Awaiting approval",))
        old = self.get("/api/approvals/?status=pending")["approvals"][0]
        r = self.c.patch(f"/api/tasks/{t['id']}/plan", json={"steps": [{"index": 0, "args": {"amount": 8000}}]})
        self.assertEqual((r.status_code, r.get_json()["status"], r.get_json()["plan"]["version"]), (200, "Awaiting review", 2))
        gone = next(a for a in self.get("/api/approvals/")["approvals"] if a["id"] == old["id"])
        self.assertEqual((gone["status"], gone["decidedBy"], gone["planCurrent"]), ("rejected", "System", False))
        self.assertEqual(self.c.post(f"/api/approvals/{old['id']}/approve", json={}).status_code, 409)
        self.assertEqual(self.invoices(), [])
        waiting = self.run_plan(r.get_json(), ("Awaiting approval",))
        new = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.assertEqual((new["planVersion"], new["id"] != old["id"]), (2, True))
        self.c.post(f"/api/approvals/{new['id']}/approve", json={"planHash": new["planHash"]})
        self.assertEqual(self.wait(t["id"], ("Completed", "Failed"))["status"], "Completed")
        self.assertEqual([i["amountCents"] for i in self.invoices()], [800000])                         # the approved amount, not the original
        self.assertEqual(waiting["status"], "Awaiting approval")

    def test_a_plan_changed_behind_the_approval_is_not_run(self):
        t = self.big_invoice()
        self.run_plan(t, ("Awaiting approval",))
        a = self.get("/api/approvals/?status=pending")["approvals"][0]
        db = connect(self.path)                                                                         # someone edits the stored plan without going through review
        plan = json.loads(db.execute("SELECT plan_json FROM tasks WHERE id = ?", (t["id"],)).fetchone()[0])
        plan["steps"][0]["args"]["amount"] = 90000
        db.execute("UPDATE tasks SET plan_json = ? WHERE id = ?", (json.dumps(plan), t["id"]))
        db.commit()
        db.close()
        self.c.post(f"/api/approvals/{a['id']}/approve", json={"planHash": a["planHash"]})
        end = time.time() + 5
        while time.time() < end and self.get(f"/api/tasks/{t['id']}")["status"] in ("Awaiting approval", "In Progress"):
            time.sleep(0.05)
        now = self.get(f"/api/tasks/{t['id']}")
        self.assertEqual(now["status"], "Awaiting review")
        self.assertIn("approval no longer applies", now["messages"][-1]["content"])
        self.assertEqual(self.invoices(), [])
        self.assertTrue(any(e["action"] == "Execution blocked" for e in self.audit("Execution blocked")))

    def test_a_stored_plan_that_does_not_match_its_reviewed_hash_will_not_run(self):
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        db = connect(self.path)
        plan = json.loads(db.execute("SELECT plan_json FROM tasks WHERE id = ?", (t["id"],)).fetchone()[0])
        plan["steps"][0]["args"]["name"] = "Someone Else"
        db.execute("UPDATE tasks SET plan_json = ? WHERE id = ?", (json.dumps(plan), t["id"]))
        db.commit()
        db.close()
        self.c.post(f"/api/tasks/{t['id']}/execute", json={"planHash": t["plan"]["hash"]})
        done = self.wait(t["id"], ("Failed", "Completed"))
        self.assertEqual(done["status"], "Failed")
        self.assertIn("plan changed after it was reviewed", done["messages"][-1]["content"])
        self.assertEqual([c for c in self.contacts() if c["name"] in ("Jane Doe", "Someone Else")], [])

    def test_the_admin_can_make_any_action_need_approval(self):
        self.settings(sensitive_tools=["create_contact"])
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        self.assertIn("always need approval", t["plan"]["steps"][0]["approval"]["reason"])
        self.assertEqual(self.run_plan(t, ("Awaiting approval", "Completed"))["status"], "Awaiting approval")
        self.assertEqual([c for c in self.contacts() if c["name"] == "Jane Doe"], [])
        a = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.c.post(f"/api/approvals/{a['id']}/approve", json={"planHash": a["planHash"]})
        self.assertEqual(self.wait(t["id"], ("Completed", "Failed"))["status"], "Completed")


class EditingPlans(Base):
    def test_edit_rules(self):
        t = self.ask("Create an invoice for Northstar Studio for ₹750")
        url = f"/api/tasks/{t['id']}/plan"
        for body in ({}, {"steps": [{"index": 5, "args": {"amount": 1}}]}, {"steps": [{"index": 0, "args": "x"}]}, {"remove": [0]}, {"remove": [9]}):
            self.assertEqual(self.c.patch(url, json=body).status_code, 400, body)
        same = self.c.patch(url, json={"steps": [{"index": 0, "args": {"amount": 750}}]}).get_json()
        self.assertEqual(same["plan"]["version"], 1)                                                    # no real change: no new version
        self.run_plan(t)
        self.assertEqual(self.c.patch(url, json={"steps": [{"index": 0, "args": {"amount": 1}}]}).status_code, 409)
        self.assertEqual(self.c.patch("/api/tasks/NOPE/plan", json={"remove": [0]}).status_code, 404)

    def test_steps_can_be_removed_and_every_version_is_kept(self):
        plan = plan_of(("Add", "create_contact", {"name": "Zed Hall", "company": "Hall Co", "email": "zed@hall.example"}), ("Event", "create_event", {"title": "Kick-off"}))
        t = self.ask("x", plan=plan)
        r = self.c.patch(f"/api/tasks/{t['id']}/plan", json={"remove": [1]}).get_json()
        self.assertEqual([s["tool"] for s in r["plan"]["steps"]], ["create_contact"])
        self.assertEqual([s["state"] for s in r["steps"]], ["pending"])
        tr = self.get(f"/api/tasks/{t['id']}/trace")
        self.assertEqual([(p["version"], len(p["steps"]), p["current"]) for p in tr["plans"]], [(1, 2, False), (2, 1, True)])
        self.assertEqual(tr["plans"][1]["by"], "Sarah Chen")

    def test_the_hash_depends_on_what_would_happen_not_on_wording(self):
        from backend.src.control import plan_hash
        a = plan_of(("Add the contact", "create_contact", {"name": "A", "company": "B"}))
        b = plan_of(("Totally different label", "create_contact", {"company": "B", "name": "A"}))
        c = plan_of(("Add the contact", "create_contact", {"name": "A", "company": "C"}))
        self.assertEqual((plan_hash(a) == plan_hash(b), plan_hash(a) == plan_hash(c)), (True, False))


class Verification(Base):
    def test_completed_unverified_and_failed_are_reported_separately(self):
        plan = plan_of(("Add the contact", "create_contact", {"name": "Zed Hall", "company": "Hall Co", "email": "zed@hall.example"}),
                       ("Book the meeting", "create_event", {"title": "Kick-off", "when": "Friday"}),
                       ("Draft the webinar", "create_webinar_draft", {"query": "Reporting"}))
        t = self.ask("x", plan=plan)
        with patch.dict("backend.src.ai.tools.TOOLS", {}, clear=False):
            from backend.src.ai import tools as agent_tools
            real = agent_tools.TOOLS["create_webinar_draft"].fn
            agent_tools.TOOLS["create_webinar_draft"].fn = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("The webinar service is down"))
            try:
                done = self.run_plan(t, ("Failed", "Completed"))
            finally:
                agent_tools.TOOLS["create_webinar_draft"].fn = real
        self.assertEqual(done["status"], "Failed")
        r = done["plan"]["report"]
        self.assertEqual(([x["title"] for x in r["completed"]], [x["title"] for x in r["unverified"]], [x["title"] for x in r["failed"]]),
                         (["Add the contact"], ["Book the meeting"], ["Draft the webinar"]))
        text = done["messages"][-1]["content"]
        self.assertIn("What happened before it stopped", text)
        self.assertLess(text.index("Completed and verified"), text.index("could not be verified"))
        self.assertIn("The webinar service is down", text)

    def test_unverifiable_actions_are_reported_as_unverified_not_as_done(self):
        t = self.ask("Schedule a team meeting next week")
        self.assertEqual(t["status"], "Awaiting review")
        done = self.run_plan(t)
        self.assertEqual(done["status"], "Completed")
        self.assertEqual([x["title"] for x in done["plan"]["report"]["unverified"]], [done["plan"]["steps"][0]["name"]])
        self.assertIn("could not be verified", done["messages"][-1]["content"])
        self.assertTrue(any(e["result"] == "Unverified" for e in self.get(f"/api/audit/?task={t['id']}")["events"]))

    def test_a_saved_record_that_does_not_match_the_plan_fails_the_task(self):
        t = self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        with patch("backend.src.control.verify", return_value=("failed", "The saved email differs from the plan.")):
            done = self.run_plan(t, ("Failed", "Completed"))
        self.assertEqual(done["status"], "Failed")
        self.assertIn("doesn't match what was planned", done["messages"][-1]["content"])
        self.assertEqual(done["plan"]["report"]["failed"][0]["verification"], "failed")

    def test_every_write_tool_reads_its_result_back(self):
        from backend.src import control
        db = connect(self.path)
        self.assertEqual(control.verify(db, "create_contact", {"name": "X"}, {"contact_id": 99999}, "T")[0], "failed")
        self.assertEqual(control.verify(db, "create_invoice", {"customer": "X", "amount": 5}, {"created_invoice": {"id": "INV-9"}}, "T")[0], "failed")
        self.assertEqual(control.verify(db, "create_campaign_draft", {}, {"campaign_id": 9}, "T")[0], "failed")
        self.assertEqual(control.verify(db, "create_webinar_draft", {}, {"webinar_id": 9}, "T")[0], "failed")
        self.assertEqual(control.verify(db, "issue_refund", {"invoice_id": "INV-2084"}, {}, "T")[0], "unverified")      # a demo invoice keeps no refund state
        self.assertEqual(control.verify(db, "search_leads", {}, {}, "T")[0], "not_applicable")
        db.close()

    def test_a_discount_offer_is_verified_on_the_crm_timeline(self):
        t = self.ask("Offer Juniper Labs a 10% renewal discount")
        done = self.run_plan(t, ("Completed", "Awaiting approval", "Failed"))
        self.assertEqual(done["status"], "Completed", done["messages"][-1]["content"])
        self.assertEqual(len(done["plan"]["report"]["completed"]), 1)
        priya = next(c for c in self.contacts() if c["company"] == "Juniper Labs")
        self.assertTrue(any("Discount offer (10% off)" in a["summary"] for a in self.get(f"/api/crm/contacts/{priya['id']}")["activities"]))

    def test_the_follow_up_flow_checks_emails_against_the_crm_timeline(self):
        self.c.post("/api/crm/contacts", json={"name": "New Lead", "company": "Fresh Co", "email": "fresh@co.example"})
        t = self.ask("Follow up with last week’s leads")
        self.assertTrue(t["plan"]["approvalsNeeded"])
        waiting = self.run_plan(t, ("Awaiting approval",))
        a = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.c.post(f"/api/approvals/{a['id']}/approve", json={"planHash": a["planHash"]})
        done = self.wait(t["id"], ("Completed", "Failed"))
        self.assertEqual(done["status"], "Completed")
        self.assertIn("recorded on the leads' timelines", done["plan"]["report"]["completed"][0]["detail"])
        self.assertEqual(waiting["status"], "Awaiting approval")


class Visibility(Base):
    def test_a_task_waiting_for_review_counts_as_open_work(self):
        self.ask("Add a contact Jane Doe from Acme Corp jane@acme.example")
        self.assertEqual(self.get("/api/dashboard/stats")["openTasks"], 1)

    def test_settings_expose_the_controls_and_record_changes(self):
        s = self.get("/api/settings")
        self.assertEqual((s["values"]["plan_review"], s["values"]["sensitive_tools"], s["values"]["blocked_tools"]), ("writes", [], []))
        self.assertIn("create_invoice", [a["tool"] for a in s["actionCatalog"]])
        self.settings(sensitive_tools=["create_event", "create_contact"])
        self.assertEqual(self.get("/api/settings")["values"]["sensitive_tools"], ["create_contact", "create_event"])
        self.assertTrue(any("sensitive tools" in e["target"] for e in self.audit("Setting changed")))

    def test_workflow_runs_and_chat_answers_are_not_held_for_review(self):
        self.assertEqual(self.ask("Hello")["status"], "Completed")
        self.assertEqual(self.ask("What is our refund limit?")["status"], "Completed")


if __name__ == "__main__":
    unittest.main()
