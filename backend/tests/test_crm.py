"""CRM: API, validation, and the agents/workflows that use it.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "OLLAMA_WARMUP": False}


class CrmBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def wait(self, tid, until, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            t = self.get(f"/api/tasks/{tid}")
            if t["status"] in until:
                return t
            time.sleep(0.05)
        self.fail(f"{tid} stuck at {t['status']}")

    def contact(self, company):
        return [c for c in self.get(f"/api/crm/contacts?q={company}")["contacts"] if c["company"] == company][0]

    def kinds(self, contact_id):
        return [a["kind"] for a in self.get(f"/api/crm/contacts/{contact_id}")["activities"]]


class CrmApi(CrmBase):
    def test_sample_data_and_summary(self):
        s = self.get("/api/crm/summary")
        self.assertEqual((s["total"], s["samples"], s["activeConversations"], s["addedThisWeek"]), (12, 12, 3, 12))
        self.assertEqual(s["pipelineValue"], 8640 + 4800 + 1800)            # only open stages that have a price
        self.assertEqual(s["byStage"]["Proposal sent"], 3)
        self.assertEqual(self.get("/api/crm/stages")["pipeline"][0], "New lead")

    def test_list_search_filter_and_paging(self):
        self.assertEqual(self.get("/api/crm/contacts")["total"], 12)
        self.assertEqual(self.get("/api/crm/contacts?q=juniper")["contacts"][0]["name"], "Priya Nair")
        self.assertEqual({c["stage"] for c in self.get("/api/crm/contacts?stage=New lead")["contacts"]}, {"New lead"})
        page = self.get("/api/crm/contacts?limit=5&offset=10")
        self.assertEqual((len(page["contacts"]), page["total"]), (2, 12))
        self.assertEqual(self.get("/api/crm/contacts?q=zzzz")["contacts"], [])

    def test_create_validates_and_records(self):
        bad = [({"company": "X"}, "Name"), ({"name": "A"}, "Company"), ({"name": "A", "company": "B", "email": "nope"}, "email"),
               ({"name": "A", "company": "B", "stage": "Won"}, "Stage"), ({"name": "A", "company": "B", "annualPrice": -5}, "price"),
               ({"name": "x" * 81, "company": "B"}, "Name")]
        for body, word in bad:
            r = self.c.post("/api/crm/contacts", json=body)
            self.assertEqual(r.status_code, 400, body)
            self.assertIn(word, r.get_json()["error"])
        r = self.c.post("/api/crm/contacts", json={"name": "Zed Zimmer", "company": "Zimmer Co", "email": "zed@zimmer.example",
                                                   "stage": "Qualified", "annualPrice": 3000, "plan": "Starter"})
        c = r.get_json()
        self.assertEqual((r.status_code, c["owner"], c["source"], c["isSample"], c["annualPrice"]), (201, "Sarah Chen", "Manual", False, 3000))
        self.assertEqual(self.kinds(c["id"]), ["created"])
        self.assertEqual(self.get("/api/audit/?q=Zimmer")["events"][0]["action"], "Contact added")

    def test_update_logs_stage_changes(self):
        cid = self.contact("Khan Retail")["id"]
        r = self.c.put(f"/api/crm/contacts/{cid}", json={"stage": "Proposal sent", "phone": "555-0100", "activeConversation": True})
        c = r.get_json()
        self.assertEqual((c["stage"], c["phone"], c["activeConversation"], c["name"]), ("Proposal sent", "555-0100", True, "Aisha Khan"))
        self.assertIn("stage", self.kinds(cid))
        self.assertEqual(self.get("/api/audit/?q=Khan")["events"][0]["detail"], "Qualified → Proposal sent")
        self.c.put(f"/api/crm/contacts/{cid}", json={"plan": "Pro"})             # not a stage change: no new stage event
        self.assertEqual(self.kinds(cid).count("stage"), 1)
        self.assertEqual(self.c.put(f"/api/crm/contacts/{cid}", json={}).status_code, 400)
        self.assertEqual(self.c.put(f"/api/crm/contacts/{cid}", json={"stage": "Nope"}).status_code, 400)
        self.assertEqual(self.c.put("/api/crm/contacts/9999", json={"plan": "x"}).status_code, 404)

    def test_notes(self):
        cid = self.contact("Tanaka Design")["id"]
        r = self.c.post(f"/api/crm/contacts/{cid}/notes", json={"body": "Prefers calls in the morning."})
        self.assertEqual(r.status_code, 201)
        top = r.get_json()["activities"][0]
        self.assertEqual((top["kind"], top["summary"], top["author"]), ("note", "Prefers calls in the morning.", "Sarah Chen"))
        self.assertEqual(self.c.post(f"/api/crm/contacts/{cid}/notes", json={"body": "  "}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/crm/contacts/{cid}/notes", json={"body": "x" * 1001}).status_code, 400)

    def test_notes_are_kept_as_their_own_list_for_later(self):
        cid = self.contact("Tanaka Design")["id"]
        for i in range(3):
            self.c.post(f"/api/crm/contacts/{cid}/notes", json={"body": f"Note {i}"})
        for i in range(120):                                                       # lots of other timeline activity must not bury the notes
            self.c.put(f"/api/crm/contacts/{cid}", json={"stage": "Qualified" if i % 2 else "Negotiation"})
        d = self.get(f"/api/crm/contacts/{cid}")
        self.assertEqual([n["body"] for n in d["notes"]], ["Note 2", "Note 1", "Note 0"])
        self.assertEqual(d["notes"][0]["author"], "Sarah Chen")
        self.assertNotIn("note", [a["kind"] for a in d["activities"]])               # the timeline is capped, the list is not
        gone = self.c.delete(f"/api/crm/contacts/{cid}/notes/{d['notes'][1]['id']}")
        self.assertEqual([n["body"] for n in gone.get_json()["notes"]], ["Note 2", "Note 0"])
        self.assertEqual(self.c.delete(f"/api/crm/contacts/{cid}/notes/{d['notes'][1]['id']}").status_code, 404)
        stage_id = self.get(f"/api/crm/contacts/{cid}")["activities"][0]["id"]
        self.assertEqual(self.c.delete(f"/api/crm/contacts/{cid}/notes/{stage_id}").status_code, 404)   # only notes can be deleted this way
        self.assertEqual(self.c.delete("/api/crm/contacts/9999/notes/1").status_code, 404)

    def test_delete_removes_timeline_and_is_audited(self):
        cid = self.contact("Cole Fitness")["id"]
        self.c.post(f"/api/crm/contacts/{cid}/notes", json={"body": "hello"})
        self.assertEqual(self.c.delete(f"/api/crm/contacts/{cid}").status_code, 200)
        self.assertEqual(self.c.get(f"/api/crm/contacts/{cid}").status_code, 404)
        self.assertEqual(self.c.delete(f"/api/crm/contacts/{cid}").status_code, 404)
        self.assertEqual(self.get("/api/audit/?q=Cole")["events"][0]["action"], "Contact deleted")
        with self.app.app_context():
            from backend.src.db import get_db
            self.assertEqual(get_db().execute("SELECT COUNT(*) FROM crm_activities WHERE contact_id = ?", (cid,)).fetchone()[0], 0)

    def test_removing_sample_data_keeps_your_own_and_stays_removed(self):
        mine = self.c.post("/api/crm/contacts", json={"name": "Real Person", "company": "Real Co"}).get_json()
        self.assertEqual(self.c.delete("/api/crm/sample").get_json(), {"removed": 12})
        self.assertEqual(self.get("/api/crm/summary")["total"], 1)
        self.assertEqual(self.c.delete("/api/crm/sample").get_json(), {"removed": 0})
        app2 = create_app({"DATABASE_PATH": self.path, **CFG})                  # a restart must not bring the samples back
        self.assertEqual(app2.test_client().get("/api/crm/summary").get_json()["total"], 1)
        self.assertEqual(self.get(f"/api/crm/contacts/{mine['id']}")["name"], "Real Person")


class CrmConnections(CrmBase):
    def follow_up(self):
        tid = self.c.post("/api/tasks/", json={"text": "Send follow-up emails to last week's leads"}).get_json()["id"]
        return tid, self.wait(tid, ("Awaiting approval", "Failed", "Completed"))

    def test_follow_up_reads_the_crm_and_writes_back(self):
        tid, t = self.follow_up()
        self.assertEqual(t["status"], "Awaiting approval")
        self.assertIn("12 records matched · 3 excluded", t["steps"][0]["detail"])
        self.assertIn("9 leads", t["steps"][1]["detail"])
        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.c.post(f"/api/approvals/{apr['id']}/approve")
        self.wait(tid, ("Completed",))

        priya = self.contact("Juniper Labs")
        self.assertEqual(priya["lastContacted"], "Just now")
        detail = self.get(f"/api/crm/contacts/{priya['id']}")
        self.assertEqual(detail["activities"][0]["kind"], "email")
        self.assertEqual(detail["activities"][0]["taskId"], tid)
        self.assertEqual(detail["tasks"][0]["id"], tid)                        # the contact page can link to the run
        self.assertEqual(self.contact("Northstar Studio")["lastContacted"], "2 days ago")   # had an active conversation: not emailed

        _, again = self.follow_up()                                           # everyone was just contacted: nothing left to send
        self.assertEqual(again["status"], "Failed")
        self.assertIn("CRM tab", again["messages"][-1]["content"])

    def test_follow_up_with_no_leads_explains_itself(self):
        self.c.delete("/api/crm/sample")
        _, t = self.follow_up()
        self.assertEqual(t["status"], "Failed")
        self.assertIn("No leads were added to the CRM", t["messages"][-1]["content"])

    def test_your_own_lead_is_picked_up(self):
        self.c.delete("/api/crm/sample")
        self.c.post("/api/crm/contacts", json={"name": "Zed Zimmer", "company": "Zimmer Co", "email": "zed@zimmer.example"})
        _, t = self.follow_up()
        self.assertEqual(t["status"], "Awaiting approval")
        self.assertIn("1 records matched · 0 excluded", t["steps"][0]["detail"])

    def run_workflow(self, company, message, sender=""):
        r = self.c.post("/api/workflows/WF-1/runs", json={"company": company, "from": sender, "message": message})
        return self.wait(r.get_json()["taskId"], ("Completed", "Awaiting approval", "Failed"))

    def test_workflow_uses_the_contact_record_and_logs_to_it(self):
        t = self.run_workflow("Juniper Labs", "Could we get 10% off?", "priya@juniper.example")
        self.assertEqual(t["status"], "Completed")
        self.assertIn("Juniper Labs · Growth plan · ₹8,640/yr · owner Maya Patel", t["steps"][1]["detail"])
        c = self.contact("Juniper Labs")
        acts = self.get(f"/api/crm/contacts/{c['id']}")["activities"]
        self.assertEqual([a["kind"] for a in acts[:2]], ["email", "inquiry"])
        self.assertEqual(c["lastContacted"], "Just now")

    def test_unknown_company_becomes_a_lead(self):
        before = self.get("/api/crm/summary")["total"]
        t = self.run_workflow("Brand New Co", "Can you send pricing?", "ada.lovelace@brandnew.example")
        self.assertIn("added as a new lead", t["steps"][1]["detail"])
        self.assertEqual(self.get("/api/crm/summary")["total"], before + 1)
        c = self.contact("Brand New Co")
        self.assertEqual((c["stage"], c["source"], c["name"], c["email"]), ("New lead", "Workflow inquiry", "Ada Lovelace", "ada.lovelace@brandnew.example"))
        self.assertIn("inquiry", self.kinds(c["id"]))
        self.run_workflow("brand new co", "Following up")                     # same company, different case: no duplicate
        self.assertEqual(self.get("/api/crm/summary")["total"], before + 1)

    def test_a_contact_without_a_plan_is_still_found(self):
        t = self.run_workflow("Khan Retail", "Tell me about pricing")
        self.assertIn("Khan Retail · Qualified · owner Maya Patel · no plan on record", t["steps"][1]["detail"])


if __name__ == "__main__":
    unittest.main()
