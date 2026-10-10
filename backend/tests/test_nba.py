"""Next-best-action recommendations and follow-up drafts.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest import mock

from backend.app import create_app
from backend.src import nba_draft

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False,
       "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "OLLAMA_WARMUP": False}


def ago(days=0, hours=0):
    return (datetime.now() - timedelta(days=days, hours=hours)).isoformat(timespec="seconds")


class Nba(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    # --- helpers -------------------------------------------------------------------------------
    def sql(self, query, *args):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute(query, args).fetchall()
            db.commit()
            return rows
        finally:
            db.close()

    def contact(self, stage="Proposal sent", days=8, email="dana@brightwave.test", phone="", name="Dana Okafor", company="Brightwave", **extra):
        r = self.c.post("/api/crm/contacts", json={"name": name, "company": company, "email": email, "phone": phone, "stage": stage, "plan": extra.pop("plan", ""),
                                                   **extra})
        self.assertEqual(r.status_code, 201, r.get_json())
        cid = r.get_json()["id"]
        self.sql("UPDATE contacts SET created_at = ?, last_contacted_at = ? WHERE id = ?", ago(60), ago(days) if days is not None else None, cid)
        return cid

    def recommend(self, cid):
        r = self.c.post(f"/api/nba/contacts/{cid}/recommendation")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["recommendation"]

    def post(self, url, **body):
        return self.c.post(url, json=body)

    def audit(self):
        return [r["action"] for r in self.sql("SELECT action FROM audit_log WHERE agent = 'Next best action' ORDER BY id")]

    def activity_kinds(self, cid):
        return [r["kind"] for r in self.sql("SELECT kind FROM crm_activities WHERE contact_id = ? ORDER BY id", cid)]

    def conversation(self, cid, direction="inbound", body="Can you send the pricing again?", days=1, status="open"):
        self.sql("INSERT INTO conversations (channel, handle, subject, contact_id, customer_name, status, created_at, updated_at, last_message_at) VALUES ('email','x@y.test','Pricing',?,?,?,?,?,?)",
                 cid, "Dana", status, ago(days), ago(days), ago(days))
        conv = self.sql("SELECT MAX(id) AS id FROM conversations")[0]["id"]
        self.sql("INSERT INTO conversation_messages (conversation_id, direction, author, body, created_at) VALUES (?,?,?,?,?)", conv, direction, "Dana", body, ago(days))
        return conv

    # --- the decision ---------------------------------------------------------------------------
    def test_a_neglected_lead_gets_an_email_recommendation_that_cites_records(self):
        cid = self.contact(stage="Proposal sent", days=8)
        rec = self.recommend(cid)
        self.assertEqual((rec["action"], rec["status"]), ("prepare_followup_email", "pending"))
        self.assertIsNone(rec["draft"])                                   # nothing is written until it is asked for
        self.assertTrue(any("8 days" in r for r in rec["reasons"]))
        self.assertTrue(any("5 days" in r for r in rec["reasons"]))      # the limit for Proposal sent
        self.assertIn(("contact", cid), [(e["type"], e["id"]) for e in rec["evidence"]])
        self.assertEqual(self.recommend(cid)["id"], rec["id"])           # asking again doesn't create a second one
        self.assertEqual(len(self.sql("SELECT id FROM nba_recommendations")), 1)

    def test_thresholds_depend_on_stage_and_settings(self):
        early, late = self.contact("Qualified", 7, name="E", company="Early Co"), self.contact("Negotiation", 7, name="L", company="Late Co")
        self.assertEqual(self.recommend(early)["action"], "no_action")    # 7 days is fine this early (limit 10)...
        self.assertEqual(self.recommend(early)["code"], "not_due")
        self.assertEqual(self.recommend(late)["action"], "prepare_followup_email")   # ...but not near a decision (limit 5)
        r = self.c.put("/api/settings", json={"nba_stale_days_early": 6})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.recommend(early)["action"], "prepare_followup_email")

    def test_closed_deals_and_recent_contact_get_no_action(self):
        self.assertEqual(self.recommend(self.contact("Customer", 40, name="C", company="C Co"))["code"], "closed_stage")
        self.assertEqual(self.recommend(self.contact("Lost", 40, name="D", company="D Co"))["code"], "closed_stage")
        rec = self.recommend(self.contact("Negotiation", 1, name="R", company="R Co"))
        self.assertEqual((rec["action"], rec["code"]), ("no_action", "recent_contact"))
        self.assertIsNone(rec["id"])
        self.assertEqual(self.sql("SELECT id FROM nba_recommendations"), [])      # 'do nothing' is explained, never stored

    def test_active_conversation_means_leave_them_alone(self):
        cid = self.contact("Negotiation", 20, activeConversation=True)
        self.assertEqual(self.recommend(cid)["code"], "active_conversation")

    def test_existing_task_blocks_a_duplicate_whether_linked_or_hand_made(self):
        linked = self.contact("Proposal sent", 9, name="A One", company="Alpha Inc")
        self.sql("INSERT INTO team_tasks (title, status, created_by, source, created_at, updated_at, contact_id) VALUES ('Chase proposal','todo','me','Manual',?,?,?)", ago(1), ago(1), linked)
        r = self.recommend(linked)
        self.assertEqual((r["action"], r["code"]), ("no_action", "open_task"))
        self.assertIn("task", [e["type"] for e in r["evidence"]])
        handmade = self.contact("Proposal sent", 9, name="B Two", company="Bravo Ltd")
        self.sql("INSERT INTO team_tasks (title, status, created_by, source, created_at, updated_at) VALUES ('Call Bravo Ltd about renewal','todo','me','Manual',?,?)", ago(1), ago(1))
        self.assertEqual(self.recommend(handmade)["code"], "open_task")
        done = self.contact("Proposal sent", 9, name="C Three", company="Charlie Co")
        self.sql("INSERT INTO team_tasks (title, status, created_by, source, created_at, updated_at, contact_id) VALUES ('Old','done','me','Manual',?,?,?)", ago(1), ago(1), done)
        self.assertEqual(self.recommend(done)["action"], "prepare_followup_email")      # a finished task doesn't block

    def test_an_unanswered_customer_message_becomes_a_reply_task(self):
        cid = self.contact("Qualified", 1)
        conv = self.conversation(cid, "inbound", "Can you send the pricing again?", days=1)
        rec = self.recommend(cid)
        self.assertEqual((rec["action"], rec["task"]["priority"]), ("create_task", "high"))
        self.assertIn(("conversation", conv), [(e["type"], e["id"]) for e in rec["evidence"]])
        self.assertIn("pricing", rec["task"]["description"])
        replied = self.contact("Qualified", 1, name="Z", company="Z Co")
        self.conversation(replied, "outbound", "Here you go", days=1)
        self.assertNotEqual(self.recommend(replied)["code"], "unanswered_message")

    def test_no_email_or_unsubscribed_gets_a_task_not_an_email(self):
        none = self.recommend(self.contact("Proposal sent", 9, email="", phone="+1 555 0100", name="N", company="N Co"))
        self.assertEqual(none["action"], "create_task")
        self.assertTrue(none["task"]["title"].startswith("Call N"))
        self.assertTrue(any("no email" in r.lower() for r in none["reasons"]))
        cid = self.contact("Proposal sent", 9, name="U", company="U Co")
        self.c.put(f"/api/crm/contacts/{cid}", json={"marketingOptOut": True})
        out = self.recommend(cid)
        self.assertEqual(out["action"], "create_task")
        self.assertTrue(any("unsubscribed" in r for r in out["reasons"]))

    def test_a_lead_about_to_go_stale_gets_a_dated_reminder(self):
        cid = self.contact("Proposal sent", 4)       # limit 5: tomorrow it is neglected
        rec = self.recommend(cid)
        self.assertEqual(rec["action"], "schedule_reminder")
        self.assertTrue(rec["task"]["dueAt"] > datetime.now().isoformat(timespec="minutes"))
        approved = self.post(f"/api/nba/recommendations/{rec['id']}/approve").get_json()
        task = self.sql("SELECT * FROM team_tasks WHERE id = ?", approved["result"]["taskId"])[0]
        self.assertEqual((task["due_at"], task["contact_id"]), (rec["task"]["dueAt"], cid))
        self.assertEqual(self.recommend(cid)["code"], "open_task")

    # --- drafts ---------------------------------------------------------------------------------
    def test_a_draft_is_built_from_the_record_and_never_invents(self):
        cid = self.contact("Proposal sent", 9, plan="Growth", annual_price=None)
        rec = self.recommend(cid)
        out = self.post(f"/api/nba/recommendations/{rec['id']}/draft").get_json()
        d = out["draft"]
        self.assertEqual((d["kind"], d["warnings"], d["saved"], d["sent"]), ("template", [], False, False))   # Ollama is unreachable here
        self.assertIn("Hi Dana", d["body"])
        self.assertIn("Brightwave", d["subject"])
        self.assertIn("template", out["note"])
        self.assertNotIn("₹", d["body"])

    def test_a_model_draft_that_invents_a_price_is_replaced(self):
        cid = self.contact("Proposal sent", 9)
        rec = self.recommend(cid)
        invented = {"subject": "Special offer", "body": "Hi Dana, we can give Brightwave 30% off at ₹99 per month with a 100% money-back guarantee. Free to start by Friday?\n\nThe Nexus team"}
        with mock.patch.object(nba_draft.llm, "chat_json", return_value=invented):
            out = self.post(f"/api/nba/recommendations/{rec['id']}/draft").get_json()
        self.assertEqual(out["draft"]["kind"], "template")
        self.assertNotIn("₹99", out["draft"]["body"])
        self.assertIn("figures", out["note"])

    def test_a_grounded_model_draft_is_kept(self):
        cid = self.contact("Proposal sent", 9, plan="Growth")
        rec = self.recommend(cid)
        good = {"subject": "Following up on Brightwave's proposal", "body": "Hi Dana,\n\nI wanted to check whether you had any questions about the Growth plan proposal for Brightwave. Would a short call help?\n\nThe Nexus team"}
        with mock.patch.object(nba_draft.llm, "chat_json", return_value=good), mock.patch.object(nba_draft.llm, "model_name", return_value="test-model"):
            d = self.post(f"/api/nba/recommendations/{rec['id']}/draft").get_json()["draft"]
        self.assertEqual((d["kind"], d["author"], d["warnings"]), ("model", "test-model", []))

    def test_the_model_is_shown_only_verified_facts(self):
        cid = self.contact("Proposal sent", 9, plan="Growth")
        rec = self.recommend(cid)
        seen = {}

        def fake(messages, schema):
            seen["prompt"] = "\n".join(m["content"] for m in messages)
            raise nba_draft.OllamaError("down")
        with mock.patch.object(nba_draft.llm, "chat_json", side_effect=fake):
            self.post(f"/api/nba/recommendations/{rec['id']}/draft", instruction="keep it short")
        p = seen["prompt"]
        for fact in ("Dana Okafor at Brightwave", "Pipeline stage: Proposal sent", "Plan: Growth", "keep it short", "Sales playbook"):
            self.assertIn(fact, p)

    def test_regenerating_and_editing_keep_every_version(self):
        rec = self.recommend(self.contact("Proposal sent", 9))
        url = f"/api/nba/recommendations/{rec['id']}"
        self.post(url + "/draft")
        self.post(url + "/draft", instruction="shorter")
        edited = self.c.patch(url, json={"subject": "Quick check-in", "body": "Hi Dana,\n\nAny questions on the proposal?\n\nThe Nexus team"}).get_json()
        self.assertEqual((edited["draft"]["version"], edited["draft"]["kind"], edited["draft"]["author"]), (3, "user", "Sarah Chen"))
        versions = self.c.get(url).get_json()["versions"]
        self.assertEqual([v["version"] for v in versions], [1, 2, 3])
        self.assertEqual(versions[1]["instruction"], "shorter")
        self.assertEqual([v["saved"] for v in versions], [False] * 3)
        self.assertEqual(self.audit(), ["Recommendation created", "Draft written", "Draft regenerated", "Draft edited"])

    def test_an_edit_that_adds_an_unsupported_claim_needs_acknowledgement(self):
        rec = self.recommend(self.contact("Proposal sent", 9))
        url = f"/api/nba/recommendations/{rec['id']}"
        self.post(url + "/draft")
        edited = self.c.patch(url, json={"body": "Hi Dana,\n\nWe can offer a 20% discount if you sign by Friday. Interested?\n\nThe Nexus team"}).get_json()
        self.assertTrue(edited["draft"]["warnings"])
        blocked = self.post(url + "/approve")
        self.assertEqual(blocked.status_code, 409)
        self.assertTrue(blocked.get_json()["needsAcknowledgement"])
        self.assertEqual(self.sql("SELECT saved FROM nba_drafts")[-1]["saved"], 0)
        ok = self.post(url + "/approve", acknowledgeWarnings=True)
        self.assertEqual(ok.status_code, 200)
        self.assertIn("acknowledged", self.sql("SELECT detail FROM audit_log WHERE action = 'Draft approved and saved'")[0]["detail"])

    def test_an_unedited_draft_with_warnings_cannot_be_approved(self):
        rec = self.recommend(self.contact("Proposal sent", 9))
        self.post(f"/api/nba/recommendations/{rec['id']}/draft")
        self.sql("UPDATE nba_drafts SET warnings_json = '[\"Mentions figures that no record supports: 99.\"]'")
        r = self.post(f"/api/nba/recommendations/{rec['id']}/approve", acknowledgeWarnings=True)
        self.assertEqual(r.status_code, 409)                      # acknowledging isn't enough for a draft nobody has edited
        self.assertEqual(self.sql("SELECT status FROM nba_recommendations")[0]["status"], "pending")

    def test_the_checker_flags_what_the_records_do_not_support(self):
        ground = "Contact: Dana at Brightwave\nAnnual price on record: ₹4,800\nSales playbook: discounts up to 15% off list price"
        self.assertEqual(nba_draft.verify("Hi Dana, the ₹4,800 plan is ready.", ground), [])
        self.assertTrue(nba_draft.verify("It is ₹5,200 a year.", ground))
        self.assertTrue(nba_draft.verify("We guarantee results.", ground))
        self.assertTrue(nba_draft.verify("Let's talk on Thursday.", ground))
        self.assertTrue(nba_draft.verify("Hi [first name],", ground))
        self.assertEqual(nba_draft.verify("A discount may be possible.", ground), [])    # the playbook does mention discounts
        self.assertEqual(nba_draft.verify("Freedom to choose.", ground), [])             # whole words only

    # --- approving, rejecting, traceability -----------------------------------------------------
    def test_approving_an_email_saves_a_draft_and_sends_nothing(self):
        cid = self.contact("Proposal sent", 9)
        before = self.sql("SELECT last_contacted_at FROM contacts WHERE id = ?", cid)[0][0]
        rec = self.recommend(cid)
        url = f"/api/nba/recommendations/{rec['id']}"
        self.assertEqual(self.post(url + "/approve").status_code, 409)         # no draft yet
        self.post(url + "/draft")
        out = self.post(url + "/approve").get_json()
        self.assertEqual(out["status"], "approved")
        self.assertEqual((out["draft"]["saved"], out["draft"]["sent"], out["draft"]["deliveryLabel"]), (True, False, "Saved draft · not sent"))
        self.assertEqual(out["result"]["delivery"], "not_sent")
        kinds = self.activity_kinds(cid)
        self.assertIn("draft", kinds)
        self.assertNotIn("email", kinds)                                     # a draft is not an email that went out
        self.assertEqual(self.sql("SELECT last_contacted_at FROM contacts WHERE id = ?", cid)[0][0], before)   # and nobody was contacted
        self.assertEqual(self.sql("SELECT COUNT(*) FROM marketing_messages")[0][0], 0)
        hist = self.c.get(f"/api/nba/contacts/{cid}").get_json()
        self.assertEqual([d["recommendationId"] for d in hist["savedDrafts"]], [rec["id"]])
        self.assertEqual(self.audit(), ["Recommendation created", "Draft written", "Draft approved and saved"])
        self.assertEqual(self.recommend(cid)["code"], "draft_waiting")        # no second draft for the same lead
        self.assertEqual(self.post(url + "/approve").status_code, 409)         # decisions are final

    def test_approving_a_task_creates_it_once_and_links_it(self):
        cid = self.contact("Qualified", 1)
        self.conversation(cid)
        rec = self.recommend(cid)
        edited = self.c.patch(f"/api/nba/recommendations/{rec['id']}", json={"title": "Reply to Dana today", "priority": "urgent"}).get_json()
        self.assertEqual((edited["task"]["title"], edited["task"]["priority"]), ("Reply to Dana today", "urgent"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM team_tasks")[0][0], 0)       # editing creates nothing
        out = self.post(f"/api/nba/recommendations/{rec['id']}/approve").get_json()
        task = self.sql("SELECT * FROM team_tasks")[0]
        self.assertEqual((task["title"], task["priority"], task["contact_id"], task["created_by"]), ("Reply to Dana today", "urgent", cid, "Sarah Chen"))
        self.assertIn(f"rec #{rec['id']}", task["source"])
        self.assertEqual(out["result"], {"taskId": task["id"]})
        self.assertIn("task", self.activity_kinds(cid))
        self.assertEqual(self.post(f"/api/nba/recommendations/{rec['id']}/approve").status_code, 409)
        self.assertEqual(len(self.sql("SELECT id FROM team_tasks")), 1)

    def test_a_rejected_recommendation_is_never_executed(self):
        cid = self.contact("Qualified", 1)
        self.conversation(cid)
        rec = self.recommend(cid)
        out = self.post(f"/api/nba/recommendations/{rec['id']}/reject", note="Handled by phone").get_json()
        self.assertEqual((out["status"], out["decisionNote"], out["decidedBy"]), ("rejected", "Handled by phone", "Sarah Chen"))
        self.assertEqual(self.sql("SELECT COUNT(*) FROM team_tasks")[0][0], 0)
        self.assertNotIn("task", self.activity_kinds(cid))
        self.assertEqual(self.post(f"/api/nba/recommendations/{rec['id']}/approve").status_code, 409)     # can't approve afterwards
        self.assertEqual(self.sql("SELECT COUNT(*) FROM team_tasks")[0][0], 0)
        self.assertEqual(self.recommend(cid)["code"], "recently_rejected")     # and it is not simply offered again
        self.assertEqual(self.audit(), ["Recommendation created", "Recommendation rejected"])

    def test_a_rejected_email_draft_is_never_filed_on_the_contact(self):
        cid = self.contact("Proposal sent", 9)
        rec = self.recommend(cid)
        self.post(f"/api/nba/recommendations/{rec['id']}/draft")
        self.post(f"/api/nba/recommendations/{rec['id']}/reject")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM nba_drafts WHERE saved = 1")[0][0], 0)
        self.assertNotIn("draft", self.activity_kinds(cid))
        self.assertEqual(self.c.get(f"/api/nba/contacts/{cid}").get_json()["savedDrafts"], [])

    def test_approval_is_refused_when_the_situation_changed(self):
        cid = self.contact("Proposal sent", 9)
        rec = self.recommend(cid)
        self.post(f"/api/nba/recommendations/{rec['id']}/draft")
        self.sql("INSERT INTO team_tasks (title, status, created_by, source, created_at, updated_at, contact_id) VALUES ('Chase Brightwave','todo','me','Manual',?,?,?)", ago(0), ago(0), cid)
        r = self.post(f"/api/nba/recommendations/{rec['id']}/approve")
        self.assertEqual(r.status_code, 409)
        self.assertTrue(r.get_json()["superseded"])
        self.assertEqual(self.sql("SELECT status FROM nba_recommendations")[0]["status"], "superseded")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM nba_drafts WHERE saved = 1")[0][0], 0)
        self.assertEqual(len(self.sql("SELECT id FROM team_tasks")), 1)          # no duplicate was made

    def test_a_pending_recommendation_is_superseded_once_it_no_longer_applies(self):
        cid = self.contact("Proposal sent", 9)
        rec = self.recommend(cid)
        self.sql("UPDATE contacts SET last_contacted_at = ? WHERE id = ?", ago(0), cid)       # someone got in touch
        self.assertEqual(self.recommend(cid)["code"], "recent_contact")
        self.assertEqual(self.sql("SELECT status FROM nba_recommendations WHERE id = ?", rec["id"])[0][0], "superseded")
        self.assertEqual(self.post(f"/api/nba/recommendations/{rec['id']}/approve").status_code, 409)

    def test_edits_after_a_decision_are_refused(self):
        cid = self.contact("Qualified", 1)
        self.conversation(cid)
        rec = self.recommend(cid)
        self.post(f"/api/nba/recommendations/{rec['id']}/reject")
        self.assertEqual(self.c.patch(f"/api/nba/recommendations/{rec['id']}", json={"title": "x"}).status_code, 409)
        self.assertEqual(self.post(f"/api/nba/recommendations/{rec['id']}/draft").status_code, 409)

    def test_bad_input_is_rejected(self):
        cid = self.contact("Qualified", 1)
        self.conversation(cid)
        rec = self.recommend(cid)
        url = f"/api/nba/recommendations/{rec['id']}"
        for body in ({"title": ""}, {"title": "x" * 161}, {"priority": "asap"}, {"dueAt": "tomorrow"}, {}):
            self.assertEqual(self.c.patch(url, json=body).status_code, 400, body)
        self.assertEqual(self.post(url + "/draft").status_code, 400)               # a task has no email draft
        self.assertEqual(self.c.post("/api/nba/contacts/9999/recommendation").status_code, 404)
        self.assertEqual(self.c.get("/api/nba/recommendations/9999").status_code, 404)
        self.assertEqual(self.c.get("/api/nba/contacts/9999").status_code, 404)

    # --- the queue ------------------------------------------------------------------------------
    def test_the_queue_lists_only_leads_that_need_action_most_overdue_first(self):
        a = self.contact("Proposal sent", 9, name="Aa", company="A Co")       # 4 days over
        b = self.contact("Negotiation", 20, name="Bb", company="B Co")        # 15 days over
        self.contact("Negotiation", 1, name="Cc", company="C Co")             # fine
        self.contact("Customer", 90, name="Dd", company="D Co")               # closed
        soon = self.contact("Proposal sent", 4, name="Ee", company="E Co")    # reminder: listed last
        leads = self.c.get("/api/nba/queue").get_json()["leads"]
        mine = [l["contactId"] for l in leads if l["contactId"] in (a, b, soon)]
        self.assertEqual(mine, [b, a, soon])
        self.assertEqual({l["contactId"]: l["overdueDays"] for l in leads}[b], 15)
        self.assertEqual(self.sql("SELECT id FROM nba_recommendations"), [])      # listing stores nothing

    def test_the_queue_skips_leads_with_an_open_task(self):
        cid = self.contact("Proposal sent", 9)
        self.assertIn(cid, [l["contactId"] for l in self.c.get("/api/nba/queue").get_json()["leads"]])
        self.sql("INSERT INTO team_tasks (title, status, created_by, source, created_at, updated_at, contact_id) VALUES ('t','in_progress','me','Manual',?,?,?)", ago(0), ago(0), cid)
        self.assertNotIn(cid, [l["contactId"] for l in self.c.get("/api/nba/queue").get_json()["leads"]])


if __name__ == "__main__":
    unittest.main()
