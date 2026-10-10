"""Marketing automation. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.app import create_app
from backend.src import billing
from backend.src.db import get_db

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False,
       "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000}


class MktBase(unittest.TestCase):
    EXTRA = {}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG, **self.EXTRA})
        self.c = self.app.test_client()

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def post(self, url, **body):
        return self.c.post(url, json=body)

    def make(self, emails=3, **extra):
        r = self.post("/api/marketing/campaigns", name="Autumn push", goal="our new reporting dashboard", emails=emails, **extra)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()

    def approval(self, campaign):
        return [a for a in self.get("/api/approvals/?status=pending")["approvals"] if a["campaignId"] == campaign["id"]][0]

    def launch_and_approve(self, campaign, note=""):
        r = self.post(f"/api/marketing/campaigns/{campaign['id']}/launch")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.post(f"/api/approvals/{r.get_json()['approvalId']}/approve", note=note)
        return self.get(f"/api/marketing/campaigns/{campaign['id']}")

    def advance(self, days):
        return self.post("/api/marketing/simulate/advance", days=days)

    def contact(self, company):
        return [c for c in self.get(f"/api/crm/contacts?q={company}")["contacts"] if c["company"] == company][0]


class Drafting(MktBase):
    def test_create_with_fallback_template(self):
        c = self.make()
        self.assertEqual((c["status"], c["draftedBy"], len(c["steps"])), ("draft", "built-in template", 3))
        self.assertEqual([s["delayDays"] for s in c["steps"]], [0, 3, 4])
        self.assertIn("our new reporting dashboard", c["steps"][0]["body"])
        self.assertEqual(c["audience"], {"stages": ["New lead", "Qualified"], "owner": "", "excludeActive": True})

    def test_model_written_sequence_is_used_when_valid_and_rejected_when_not(self):
        good = {"emails": [{"subject": "Hello {company}", "body": "Hi {first_name}, a thought for you."},
                           {"subject": "Following up", "body": "Hi {first_name}, any thoughts?"}]}
        with patch("backend.src.ai.llm.chat_json", return_value=good):
            c = self.make(emails=2)
        self.assertEqual(c["draftedBy"], "qwen2.5:7b")
        self.assertEqual(c["steps"][0]["subject"], "Hello {company}")
        bad = {"emails": [{"subject": "Hi", "body": "Your secret is {api_key}"}, {"subject": "x", "body": "y"}]}   # unknown merge tag
        with patch("backend.src.ai.llm.chat_json", return_value=bad):
            c = self.make(emails=2)
        self.assertEqual(c["draftedBy"], "built-in template")

    def test_validation(self):
        p = lambda **b: self.post("/api/marketing/campaigns", **b).status_code  # noqa: E731
        self.assertEqual(p(goal="x"), 400)                                              # no name
        self.assertEqual(p(name="N"), 400)                                              # nothing to base the emails on
        self.assertEqual(p(name="N", goal="g", emails=0), 400)
        self.assertEqual(p(name="N", goal="g", emails=6), 400)
        self.assertEqual(p(name="N", goal="g", audience={"stages": ["Nope"]}), 400)
        ok = {"subject": "S", "body": "B"}
        self.assertEqual(p(name="N", steps=[{**ok, "body": "Hi {secret}"}]), 400)
        self.assertEqual(p(name="N", steps=[{**ok, "subject": ""}]), 400)
        self.assertEqual(p(name="N", steps=[ok, {**ok, "delayDays": 61}]), 400)
        self.assertEqual(p(name="N", steps=[ok] * 6), 400)
        self.assertEqual(p(name="N", steps=[ok]), 201)

    def test_preview_renders_merge_tags_with_footer(self):
        r = self.post("/api/marketing/preview", subject="For {company}", body="Hi {first_name}").get_json()
        self.assertEqual(r["subject"], "For Juniper Labs")
        self.assertTrue(r["body"].startswith("Hi Priya"))
        self.assertIn("unsubscribe", r["body"].lower())
        self.assertEqual(self.post("/api/marketing/preview", subject="x", body="{nope}").status_code, 400)


class Audience(MktBase):
    def preview(self, **aud):
        return self.post("/api/marketing/audience/preview", audience=aud).get_json()

    def test_filters_and_exclusions(self):
        self.assertEqual(self.preview(stages=["New lead", "Qualified"])["count"], 5)
        n = self.preview(stages=["Negotiation"])
        self.assertEqual((n["count"], n["leftOut"]["inConversation"]), (0, 2))              # both are in a sales conversation
        self.assertEqual(self.preview(stages=["Negotiation"], excludeActive=False)["count"], 2)
        self.assertEqual(self.preview(stages=["New lead"], owner="maya patel")["count"], 1)   # case-insensitive owner
        self.assertEqual(self.preview()["count"], 12 - 3)                                    # every open stage, minus the 3 in conversation

    def test_no_email_and_opted_out_are_left_out(self):
        marco = self.contact("Rossi Logistics")
        self.c.put(f"/api/crm/contacts/{marco['id']}", json={"email": ""})
        chris = self.contact("Walker Analytics")
        self.c.put(f"/api/crm/contacts/{chris['id']}", json={"marketingOptOut": True})
        p = self.preview(stages=["New lead"])
        self.assertEqual((p["count"], p["leftOut"]["noEmail"], p["leftOut"]["optedOut"]), (1, 1, 1))
        self.assertEqual(self.post("/api/marketing/audience/preview", audience={"stages": ["Nope"]}).status_code, 400)


class Launching(MktBase):
    def test_nothing_is_sent_until_a_manager_approves(self):
        c = self.make()
        r = self.post(f"/api/marketing/campaigns/{c['id']}/launch")
        self.assertEqual(r.status_code, 200)
        cur = r.get_json()["campaign"]
        self.assertEqual(cur["status"], "pending_approval")
        self.assertEqual(cur["stats"]["sent"], 0)
        apr = self.approval(c)
        self.assertEqual((apr["agent"], apr["amount"], apr["taskId"]), ("Marketing", "5 contacts", None))
        self.assertIn("Autumn push", apr["desc"])
        self.assertIn("Email 1 to Marco Rossi", apr["context"])
        self.advance(5)
        self.assertEqual(self.get(f"/api/marketing/campaigns/{c['id']}")["stats"]["sent"], 0)   # still waiting

    def test_approval_starts_the_sequence_and_logs_to_the_crm(self):
        c = self.make()
        run = self.launch_and_approve(c)
        self.assertEqual((run["status"], run["stats"]["sent"], run["stats"]["active"]), ("running", 5, 5))   # email 1 goes out at once
        marco = self.contact("Rossi Logistics")
        self.assertEqual(marco["lastContacted"], "Just now")
        acts = self.get(f"/api/crm/contacts/{marco['id']}")["activities"]
        self.assertEqual(acts[0]["kind"], "email")
        self.assertIn("Autumn push", acts[0]["summary"])
        actions = [e["action"] for e in self.get("/api/audit/?q=Marketing")["events"]]
        for expected in ("Campaign created", "Campaign submitted for approval", "Campaign launched", "Campaign emails sent"):
            self.assertIn(expected, actions)

    def test_drip_timing_and_completion(self):
        run = self.launch_and_approve(self.make())
        cid = run["id"]
        sent = lambda: self.get(f"/api/marketing/campaigns/{cid}")["stats"]["sent"]  # noqa: E731
        self.advance(2)
        self.assertEqual(sent(), 5)                                                       # email 2 is 3 days after email 1
        self.advance(1)
        self.assertEqual(sent(), 10)
        self.advance(3)
        self.assertEqual(sent(), 10)                                                      # email 3 is 4 days after email 2
        self.advance(1)
        done = self.get(f"/api/marketing/campaigns/{cid}")
        self.assertEqual((done["stats"]["sent"], done["status"], done["stats"]["completed"]), (15, "completed", 5))
        self.assertEqual([s["sent"] for s in done["stepStats"]], [5, 5, 5])
        self.assertIn("Campaign completed", [e["action"] for e in self.get("/api/audit/?q=Marketing")["events"]])

    def test_rendered_emails_are_personal_and_carry_an_unsubscribe_note(self):
        run = self.launch_and_approve(self.make())
        with self.app.app_context():
            m = get_db().execute("SELECT m.*, c.name FROM marketing_messages m JOIN contacts c ON c.id = m.contact_id WHERE c.company = 'Rossi Logistics'").fetchone()
        self.assertIn("Marco", m["body"])
        self.assertIn("Rossi Logistics", m["subject"] + m["body"])
        self.assertIn("unsubscribe", m["body"].lower())
        self.assertNotIn("{", m["subject"] + m["body"])
        self.assertEqual(run["stats"]["sent"], 5)

    def test_launch_guards(self):
        c = self.make()
        self.assertEqual(self.post("/api/marketing/campaigns/999/launch").status_code, 404)
        empty = self.post("/api/marketing/campaigns", name="Nobody", goal="g", audience={"stages": ["Lost"]}).get_json()
        r = self.post(f"/api/marketing/campaigns/{empty['id']}/launch")
        self.assertEqual(r.status_code, 400)
        self.assertIn("nobody to email", r.get_json()["error"])
        self.post(f"/api/marketing/campaigns/{c['id']}/launch")
        self.assertEqual(self.post(f"/api/marketing/campaigns/{c['id']}/launch").status_code, 409)       # already submitted

    def test_rejection_returns_it_to_draft_with_the_reason(self):
        c = self.make()
        r = self.post(f"/api/marketing/campaigns/{c['id']}/launch").get_json()
        self.post(f"/api/approvals/{r['approvalId']}/reject", note="Too salesy, soften the subject")
        back = self.get(f"/api/marketing/campaigns/{c['id']}")
        self.assertEqual((back["status"], back["reviewNote"], back["stats"]["sent"]), ("draft", "Too salesy, soften the subject", 0))
        edited = self.c.put(f"/api/marketing/campaigns/{c['id']}", json={"name": "Softer"})
        self.assertEqual((edited.status_code, edited.get_json()["reviewNote"]), (200, ""))             # editing clears the note
        self.assertEqual(self.post(f"/api/marketing/campaigns/{c['id']}/launch").status_code, 200)       # and it can go again

    def test_editing_and_deleting_rules(self):
        c = self.make()
        self.assertEqual(self.c.put(f"/api/marketing/campaigns/{c['id']}", json={"audience": {"stages": ["Qualified"]}}).status_code, 200)
        self.assertEqual(self.c.put(f"/api/marketing/campaigns/{c['id']}", json={}).status_code, 400)
        run = self.launch_and_approve(c)
        self.assertEqual(self.c.put(f"/api/marketing/campaigns/{run['id']}", json={"name": "x"}).status_code, 409)   # running
        self.assertEqual(self.c.delete(f"/api/marketing/campaigns/{run['id']}").status_code, 409)
        self.post(f"/api/marketing/campaigns/{run['id']}/cancel")
        self.assertEqual(self.c.delete(f"/api/marketing/campaigns/{run['id']}").status_code, 200)
        self.assertEqual(self.c.get(f"/api/marketing/campaigns/{run['id']}").status_code, 404)


class Controls(MktBase):
    def test_pause_resume_cancel(self):
        run = self.launch_and_approve(self.make())
        cid = run["id"]
        self.assertEqual(self.post(f"/api/marketing/campaigns/{cid}/pause").get_json()["status"], "paused")
        self.advance(3)
        self.assertEqual(self.get(f"/api/marketing/campaigns/{cid}")["stats"]["sent"], 5)               # paused: nothing goes out
        self.assertEqual(self.post(f"/api/marketing/campaigns/{cid}/resume").get_json()["stats"]["sent"], 10)
        self.assertEqual(self.post(f"/api/marketing/campaigns/{cid}/resume").status_code, 409)           # not paused any more
        cancelled = self.post(f"/api/marketing/campaigns/{cid}/cancel").get_json()
        self.assertEqual((cancelled["status"], cancelled["stats"]["active"], cancelled["stats"]["stopped"]), ("cancelled", 0, 5))
        self.advance(10)
        self.assertEqual(self.get(f"/api/marketing/campaigns/{cid}")["stats"]["sent"], 10)
        self.assertEqual(self.post(f"/api/marketing/campaigns/{cid}/pause").status_code, 409)

    def test_cancelling_before_approval_withdraws_the_request(self):
        c = self.make()
        self.post(f"/api/marketing/campaigns/{c['id']}/launch")
        self.post(f"/api/marketing/campaigns/{c['id']}/cancel")
        self.assertEqual([a for a in self.get("/api/approvals/?status=pending")["approvals"] if a["campaignId"] == c["id"]], [])
        self.assertEqual(self.get(f"/api/marketing/campaigns/{c['id']}")["status"], "cancelled")

    def test_advance_validation_and_switch(self):
        self.assertEqual(self.advance(0).status_code, 400)
        self.assertEqual(self.advance(61).status_code, 400)
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "x.db"), **CFG, "MARKETING_SIMULATE": False})
        self.assertEqual(app.test_client().post("/api/marketing/simulate/advance", json={"days": 1}).status_code, 404)


class Consent(MktBase):
    def test_unsubscribing_mid_sequence_stops_later_emails(self):
        run = self.launch_and_approve(self.make())
        marco = self.contact("Rossi Logistics")
        self.c.put(f"/api/crm/contacts/{marco['id']}", json={"marketingOptOut": True})
        self.advance(3)
        done = self.get(f"/api/marketing/campaigns/{run['id']}")
        self.assertEqual(done["stats"]["sent"], 5 + 4)                                    # everyone but Marco got email 2
        self.assertEqual(done["enrollmentStops"], [{"reason": "Unsubscribed", "count": 1}])
        self.assertTrue(self.contact("Rossi Logistics")["marketingOptOut"])

    def test_unsubscribe_link_is_case_insensitive_idempotent_and_does_not_leak(self):
        marco = self.contact("Rossi Logistics")
        r1 = self.post("/api/marketing/unsubscribe", email=marco["email"].upper()).get_json()
        r2 = self.post("/api/marketing/unsubscribe", email="nobody@nowhere.example").get_json()
        self.assertEqual(r1, r2)                                                          # same answer whether or not they exist
        self.assertTrue(self.contact("Rossi Logistics")["marketingOptOut"])
        self.post("/api/marketing/unsubscribe", email=marco["email"])
        kinds = [a["summary"] for a in self.get(f"/api/crm/contacts/{marco['id']}")["activities"]]
        self.assertEqual(sum("Unsubscribed" in k for k in kinds), 1)                       # recorded once
        self.assertEqual(self.post("/api/marketing/unsubscribe").status_code, 200)

    def test_consent_changes_are_audited_and_reversible(self):
        marco = self.contact("Rossi Logistics")
        self.c.put(f"/api/crm/contacts/{marco['id']}", json={"marketingOptOut": True})
        self.c.put(f"/api/crm/contacts/{marco['id']}", json={"marketingOptOut": False})
        self.assertFalse(self.contact("Rossi Logistics")["marketingOptOut"])
        details = [e["detail"] for e in self.get("/api/audit/?q=consent")["events"]]
        self.assertEqual(details[:2], ["Resubscribed", "Unsubscribed"])


class Limits(MktBase):
    EXTRA = {"BILLING_ENFORCE": True}

    def test_plan_email_allowance_is_enforced_at_launch(self):
        with patch.dict(billing.PLANS["free"]["limits"], {"emails": 6}):
            c = self.make(3)                                                              # 5 contacts x 3 emails = 15
            r = self.post(f"/api/marketing/campaigns/{c['id']}/launch")
            self.assertEqual(r.status_code, 402)
            self.assertIn("15 emails", r.get_json()["error"])
            self.assertIn("Upgrade", r.get_json()["error"])
            one = self.make(1)                                                            # 5 emails fits
            self.launch_and_approve(one)
            self.assertEqual(self.get("/api/billing")["usage"]["emails"], {"used": 5, "limit": 6})
            again = self.make(1)
            self.assertEqual(self.post(f"/api/marketing/campaigns/{again['id']}/launch").status_code, 402)   # only 1 left


class Engagement(MktBase):
    EXTRA = {"MARKETING_SIMULATE_ENGAGEMENT": True}

    def test_simulated_numbers_are_consistent_and_clearly_flagged(self):
        run = self.launch_and_approve(self.make(1, audience={"stages": ["New lead", "Qualified", "Demo scheduled", "Proposal sent"]}))
        s = run["stats"]
        self.assertGreaterEqual(s["sent"], 7)
        self.assertTrue(s["clicked"] <= s["opened"] <= s["sent"])
        optouts = len([c for c in self.get("/api/crm/contacts")["contacts"] if c["marketingOptOut"]])
        self.assertEqual(s["unsubscribed"], optouts)                                      # an unsubscribe in an email really opts the contact out
        self.assertTrue(self.get("/api/marketing/summary")["simulated"])
        again = self.get(f"/api/marketing/campaigns/{run['id']}")["stats"]
        self.assertEqual(again, s)                                                        # deterministic, not random per request


class Summary(MktBase):
    def test_summary_and_the_agent_tool(self):
        s = self.get("/api/marketing/summary")
        self.assertEqual((s["campaigns"], s["emailsSentPeriod"], s["openRate"], s["optedOut"]), (0, 0, None, 0))
        tid = self.post("/api/tasks/", text="Draft a campaign to re-engage our qualified leads").get_json()["id"]
        end = time.time() + 10
        while time.time() < end and self.get(f"/api/tasks/{tid}")["status"] == "In Progress":
            time.sleep(0.05)
        t = self.get(f"/api/tasks/{tid}")
        self.assertEqual((t["status"], t["agent"]), ("Completed", "Sales Agent"))
        self.assertIn("Marketing page", t["output"])
        campaigns = self.get("/api/marketing/campaigns")["campaigns"]
        self.assertEqual((len(campaigns), campaigns[0]["status"], len(campaigns[0]["steps"])), (1, "draft", 3))   # drafted, never launched
        self.assertEqual(self.get("/api/marketing/summary")["campaigns"], 1)


if __name__ == "__main__":
    unittest.main()
