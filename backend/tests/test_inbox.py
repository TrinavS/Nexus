"""Omnichannel inbox. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import unittest
from unittest.mock import patch

from backend.app import create_app
from backend.src import billing
from backend.src.ai.ollama import OllamaUnavailable

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False,
       "BILLING_ENFORCE": False, "INBOX_AI_AUTO": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000}


class Base(unittest.TestCase):
    EXTRA = {}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG, **self.EXTRA})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def post(self, url, **body):
        return self.c.post(url, json=body)

    def patch_conv(self, cid, **body):
        return self.c.patch(f"/api/inbox/conversations/{cid}", json=body)

    def token(self):
        return self.get("/api/inbox/setup")["webhookUrl"].split("/api/public/inbox/")[1].split("/")[0]

    def incoming(self, message="Hello there", channel="email", sender="someone@example.org", **kw):
        r = self.post("/api/inbox/simulate", channel=channel, **{"from": sender}, message=message, name=kw.pop("name", "Sam Stranger"), **kw)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()["conversationId"]

    def conv(self, cid):
        return self.get(f"/api/inbox/conversations/{cid}")

    def contact(self, name):
        return next(c for c in self.get("/api/crm/contacts?limit=100")["contacts"] if c["name"] == name)


class Receiving(Base):
    def test_webhook_creates_a_thread_and_rejects_a_wrong_token(self):
        body = {"channel": "email", "from": "Dana@Example.org", "name": "Dana", "subject": "Hi", "message": "Do you integrate with Slack?"}
        r = self.c.post(f"/api/public/inbox/{self.token()}/messages", json=body)
        self.assertEqual(r.status_code, 201)
        self.assertTrue(r.get_json()["newConversation"])
        self.assertEqual(self.c.post("/api/public/inbox/wrong-token/messages", json=body).status_code, 404)
        c = self.conv(r.get_json()["conversationId"])
        self.assertEqual((c["handle"], c["subject"], c["unread"], c["status"]), ("dana@example.org", "Hi", 1, "open"))

    def test_rotating_the_token_breaks_the_old_url(self):
        old = self.token()
        self.assertEqual(self.post("/api/inbox/setup/rotate").status_code, 200)
        self.assertNotEqual(old, self.token())
        self.assertEqual(self.c.post(f"/api/public/inbox/{old}/messages", json={"channel": "email", "from": "a@b.co", "message": "x"}).status_code, 404)

    def test_same_sender_stays_in_one_thread_and_a_resolved_thread_reopens(self):
        a = self.incoming("First question", sender="kim@example.org")
        b = self.incoming("Second question", sender="KIM@example.org")
        self.assertEqual(a, b)
        self.assertEqual(len(self.conv(a)["messages"]), 2)
        self.patch_conv(a, status="resolved")
        self.assertEqual(self.incoming("One more thing", sender="kim@example.org"), a)
        self.assertEqual(self.conv(a)["status"], "open")
        self.assertNotEqual(self.incoming("Same person, other channel", channel="whatsapp", sender="+1 415 555 0100"), a)

    def test_validation(self):
        bad = [{"channel": "fax", "from": "a@b.co", "message": "x"}, {"channel": "email", "from": "not-an-email", "message": "x"},
               {"channel": "email", "from": "a@b.co", "message": " "}, {"channel": "email", "from": "a@b.co", "message": "x" * 4001},
               {"channel": "whatsapp", "from": "12", "message": "x"}, {"channel": "instagram", "from": "", "message": "x"}]
        for b in bad:
            self.assertEqual(self.post("/api/inbox/simulate", **b).status_code, 400, b)

    def test_a_switched_off_channel_refuses_messages_and_replies(self):
        wa = next(i for i in self.get("/api/integrations")["integrations"] if i["name"] == "WhatsApp")
        cid = self.incoming(channel="email")
        self.assertEqual(self.c.put(f"/api/integrations/{wa['id']}", json={"connected": False}).status_code, 200)
        r = self.post("/api/inbox/simulate", channel="whatsapp", **{"from": "+14155550100"}, message="hi")
        self.assertEqual(r.status_code, 409)
        self.assertIn("switched off", r.get_json()["error"])
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/reply", body="ok").status_code, 201)   # email still on

    def test_simulation_can_be_turned_off(self):
        self.app.config["INBOX_SIMULATE"] = False
        self.assertEqual(self.post("/api/inbox/simulate", channel="email", **{"from": "a@b.co"}, message="x").status_code, 404)


class CrmMatching(Base):
    def test_matches_by_email_flags_the_contact_and_writes_the_timeline(self):
        priya = self.contact("Priya Nair")
        cid = self.incoming("Can you resend the proposal?", sender=priya["email"].upper())
        c = self.conv(cid)
        self.assertEqual(c["contact"]["id"], priya["id"])
        self.assertEqual(c["assignee"], priya["owner"])                       # the CRM owner picks it up
        self.assertTrue(self.contact("Priya Nair")["activeConversation"])     # campaigns now skip her
        kinds = [a["kind"] for a in self.get(f"/api/crm/contacts/{priya['id']}")["activities"]]
        self.assertIn("inquiry", kinds)
        self.assertEqual(self.get(f"/api/crm/contacts/{priya['id']}")["conversations"][0]["id"], cid)

    def test_matches_by_phone_in_any_format(self):
        tom = self.contact("Tom Becker")
        self.c.put(f"/api/crm/contacts/{tom['id']}", json={"phone": "(415) 555-0142"})
        cid = self.incoming("Is the demo still on?", channel="whatsapp", sender="+1 415 555 0142")
        self.assertEqual(self.conv(cid)["contact"]["id"], tom["id"])

    def test_resolving_releases_the_contact_only_when_no_thread_is_left_open(self):
        mei = self.contact("Mei Tanaka")
        a = self.incoming("Hello", sender=mei["email"])
        self.c.put(f"/api/crm/contacts/{mei['id']}", json={"phone": "+4915112345678"})
        b = self.incoming("Hallo", channel="whatsapp", sender="+4915112345678")
        self.assertEqual(self.conv(b)["contact"]["id"], mei["id"])
        self.patch_conv(a, status="resolved")
        self.assertTrue(self.contact("Mei Tanaka")["activeConversation"])
        self.patch_conv(b, status="resolved")
        self.assertFalse(self.contact("Mei Tanaka")["activeConversation"])

    def test_a_sales_inquiry_from_a_stranger_becomes_a_lead_other_messages_do_not(self):
        before = self.get("/api/crm/summary")["total"]
        cid = self.incoming("Hi, what is your pricing for 20 seats? Interested in a demo.", sender="ceo@newco.example", name="Rita Newco", company="NewCo")
        c = self.conv(cid)
        self.assertEqual((c["intent"], c["contact"]["company"], c["contact"]["stage"]), ("sales_inquiry", "NewCo", "New lead"))
        self.assertEqual(self.get("/api/crm/summary")["total"], before + 1)
        other = self.incoming("My dashboard is not working", sender="who@else.example")
        self.assertIsNone(self.conv(other)["contact"])
        self.assertEqual(self.get("/api/crm/summary")["total"], before + 1)

    def test_no_lead_is_created_when_the_plan_has_no_room(self):
        self.app.config["BILLING_ENFORCE"] = True
        with patch.dict(billing.PLANS["free"]["limits"], {"contacts": 0}):
            cid = self.incoming("What is the price? I want a demo", sender="x@y.example")
        self.assertIsNone(self.conv(cid)["contact"])      # the message still arrived

    def test_manual_link_unlink_and_create_lead(self):
        cid = self.incoming("Question about my account", sender="unknown@x.example")
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/lead", company="Acme Ltd").status_code, 201)
        c = self.conv(cid)
        self.assertEqual(c["contact"]["company"], "Acme Ltd")
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/lead").status_code, 409)
        self.assertEqual(self.c.delete(f"/api/inbox/conversations/{cid}/contact").status_code, 200)
        self.assertIsNone(self.conv(cid)["contact"])
        lena = self.contact("Lena Fischer")
        r = self.c.put(f"/api/inbox/conversations/{cid}/contact", json={"contactId": lena["id"]})
        self.assertEqual(r.get_json()["contact"]["id"], lena["id"])
        self.assertEqual(self.c.put(f"/api/inbox/conversations/{cid}/contact", json={"contactId": 99999}).status_code, 404)
        self.assertTrue(any(m["author"] == "Nexus" for m in self.conv(cid)["messages"]))


class Triage(Base):
    def test_rules_set_intent_sentiment_tags_and_priority_without_a_model(self):
        c = self.conv(self.incoming("I was charged twice for my invoice and I want a refund. This is unacceptable.", sender="a@x.example"))
        self.assertEqual((c["intent"], c["sentiment"], c["priority"], c["analysedBy"]), ("refund_request", "negative", "high", "built-in rules"))
        self.assertIn("refund", c["tags"])
        self.assertTrue(c["summary"])

    def test_urgent_wording_and_important_customers_raise_priority(self):
        self.assertEqual(self.conv(self.incoming("Our site is down, please fix ASAP", sender="b@x.example"))["priority"], "urgent")
        lena = self.contact("Lena Fischer")                       # in Negotiation
        self.assertEqual(self.conv(self.incoming("Quick question about terms", sender=lena["email"]))["priority"], "high")
        self.assertEqual(self.conv(self.incoming("Thanks, love the product!", sender="c@x.example"))["priority"], "low")

    def test_the_model_improves_triage_but_priority_stays_rule_based(self):
        cid = self.incoming("Something is odd with my login", sender="d@x.example")
        out = {"intent": "support_issue", "sentiment": "negative", "tags": ["Login!", "access"], "summary": "Customer cannot sign in and wants help."}
        with patch("backend.src.ai.llm.chat_json", return_value=out), patch("backend.src.ai.llm.model_name", return_value="test-model"):
            c = self.post(f"/api/inbox/conversations/{cid}/analyze").get_json()
        self.assertEqual((c["intent"], c["analysedBy"], c["tags"], c["priority"]), ("support_issue", "test-model", ["login", "access"], "high"))
        self.assertEqual(c["summary"], out["summary"])

    def test_a_bad_model_answer_falls_back_to_rules(self):
        cid = self.incoming("Do you have pricing for teams?", sender="e@x.example")
        for bad in ({"intent": "made_up", "sentiment": "neutral", "tags": [], "summary": "A long enough summary here."}, {"intent": "general"}):
            with patch("backend.src.ai.llm.chat_json", return_value=bad):
                self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/analyze").get_json()["analysedBy"], "built-in rules")
        with patch("backend.src.ai.llm.chat_json", side_effect=OllamaUnavailable("down")):
            self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/analyze").status_code, 200)

    def test_hand_edits_survive_new_messages_until_the_ai_is_re_run(self):
        cid = self.incoming("Question about pricing", sender="f@x.example")
        c = self.patch_conv(cid, priority="urgent", tags=["VIP", "vip", "renewal"]).get_json()
        self.assertEqual((c["priority"], c["tags"], sorted(c["lockedFields"])), ("urgent", ["vip", "renewal"], ["priority", "tags"]))
        self.incoming("Any update? thanks", sender="f@x.example")
        c = self.conv(cid)
        self.assertEqual((c["priority"], c["tags"]), ("urgent", ["vip", "renewal"]))
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/analyze").get_json()["lockedFields"], [])
        self.assertEqual(self.patch_conv(cid, priority="huge").status_code, 400)
        self.assertEqual(self.patch_conv(cid, intent="nope").status_code, 400)

    def test_background_triage_runs_when_enabled(self):
        self.app.config["INBOX_AI_AUTO"] = True
        out = {"intent": "scheduling", "sentiment": "neutral", "tags": ["meeting"], "summary": "Customer wants to move a meeting."}
        with patch("backend.src.ai.llm.chat_json", return_value=out), patch("backend.src.ai.llm.model_name", return_value="bg-model"):
            cid = self.incoming("Can we reschedule our call?", sender="g@x.example")
            import time
            end = time.time() + 5
            while time.time() < end and self.conv(cid)["analysedBy"] != "bg-model":
                time.sleep(0.05)
        self.assertEqual(self.conv(cid)["analysedBy"], "bg-model")


class Replying(Base):
    def test_ai_draft_falls_back_to_a_template_and_rejects_placeholders(self):
        cid = self.incoming("I need a refund for invoice INV-2084", sender="h@x.example", name="Hana Park")
        d = self.post(f"/api/inbox/conversations/{cid}/draft").get_json()
        self.assertEqual(d["by"], "built-in template")
        self.assertIn("Hi Hana", d["draft"])
        self.assertNotIn("$", d["draft"])                                    # a template never promises money
        with patch("backend.src.ai.llm.chat_text", return_value="Dear [customer name], we will refund you right away today."):
            self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/draft").get_json()["by"], "built-in template")
        good = "Hi Hana, thanks for flagging this. A teammate from billing will confirm the next steps with you shortly."
        with patch("backend.src.ai.llm.chat_text", return_value=good), patch("backend.src.ai.llm.model_name", return_value="m"):
            self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/draft").get_json(), {"draft": good, "by": "m"})
        self.assertEqual(len(self.conv(cid)["messages"]), 1)                 # a draft is not saved or sent
        with patch("backend.src.ai.llm.chat_text", return_value="Subject: Your refund\n\n" + good), patch("backend.src.ai.llm.model_name", return_value="m"):
            self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/draft").get_json()["draft"], good)

    def test_the_draft_prompt_never_includes_internal_notes(self):
        cid = self.incoming("Help with my account", sender="i@x.example")
        self.post(f"/api/inbox/conversations/{cid}/notes", body="SECRET: customer is on the watchlist")
        seen = []
        with patch("backend.src.ai.llm.chat_text", side_effect=lambda msgs, **k: seen.append(str(msgs)) or "x"):
            self.post(f"/api/inbox/conversations/{cid}/draft")
        self.assertTrue(seen)
        self.assertNotIn("SECRET", seen[0])

    def test_sending_a_reply_updates_the_thread_status_crm_and_audit(self):
        priya = self.contact("Priya Nair")
        cid = self.incoming("Please resend the proposal", sender=priya["email"])
        r = self.post(f"/api/inbox/conversations/{cid}/reply", body="Sent it just now.", aiDrafted=True)
        self.assertEqual(r.status_code, 201)
        c = r.get_json()
        self.assertEqual((c["status"], c["unread"]), ("pending", 0))
        self.assertEqual(c["messages"][-1]["direction"], "outbound")
        self.assertTrue(c["messages"][-1]["aiDrafted"])
        self.assertIsNotNone(c["firstResponseMinutes"])
        self.assertNotEqual(self.contact("Priya Nair")["lastContacted"], "Never")
        acts = self.get(f"/api/crm/contacts/{priya['id']}")["activities"]
        self.assertTrue(any(a["kind"] == "email" and "Sent it just now" in a["summary"] for a in acts))
        actions = [e["action"] for e in self.get("/api/audit/?q=Inbox")["events"]]
        self.assertIn("Reply sent", actions)
        self.incoming("Thanks!", sender=priya["email"])
        self.assertEqual(self.conv(cid)["status"], "open")                   # a customer reply reopens a pending thread

    def test_reply_rules(self):
        cid = self.incoming("Hello", sender="j@x.example")
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/reply", body="  ").status_code, 400)
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/reply", body="x" * 4001).status_code, 400)
        self.patch_conv(cid, status="resolved")
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/reply", body="late").status_code, 409)
        self.assertEqual(self.post("/api/inbox/conversations/9999/reply", body="x").status_code, 404)

    def test_a_reply_takes_ownership_of_an_unassigned_thread(self):
        cid = self.incoming("Hello", sender="k@x.example")
        self.assertEqual(self.conv(cid)["assignee"], "")
        self.post(f"/api/inbox/conversations/{cid}/reply", body="Hi!")
        self.assertEqual(self.conv(cid)["assignee"], self.get("/api/me")["name"])

    def test_email_replies_count_toward_the_email_allowance_other_channels_do_not(self):
        used = lambda: self.get("/api/billing")["usage"]["emails"]["used"]   # noqa: E731
        e, w = self.incoming(sender="l@x.example"), self.incoming(channel="whatsapp", sender="+14155550111")
        self.post(f"/api/inbox/conversations/{w}/reply", body="Hi")
        self.assertEqual(used(), 0)
        self.post(f"/api/inbox/conversations/{e}/reply", body="Hi")
        self.assertEqual(used(), 1)

    def test_an_email_reply_is_refused_when_the_allowance_is_used_up(self):
        self.app.config["BILLING_ENFORCE"] = True
        cid = self.incoming(sender="m@x.example")
        with patch.dict(billing.PLANS["free"]["limits"], {"emails": 0}):
            r = self.post(f"/api/inbox/conversations/{cid}/reply", body="Hi")
        self.assertEqual(r.status_code, 402)


class Collaboration(Base):
    def test_assignment_notes_and_status(self):
        cid = self.incoming("Hello", sender="n@x.example")
        c = self.patch_conv(cid, assignee="Maya Patel").get_json()
        self.assertEqual(c["assignee"], "Maya Patel")
        self.assertIn("Maya Patel", self.get("/api/inbox/summary")["team"])
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/notes", body="Call her back first.").status_code, 201)
        msgs = self.conv(cid)["messages"]
        self.assertEqual([m["direction"] for m in msgs], ["inbound", "note", "note"])
        self.assertEqual(self.post(f"/api/inbox/conversations/{cid}/notes", body=" ").status_code, 400)
        self.assertEqual(self.patch_conv(cid, assignee="x" * 61).status_code, 400)
        self.assertEqual(self.patch_conv(cid, status="bogus").status_code, 400)
        self.assertEqual(self.patch_conv(cid).status_code, 400)
        self.assertEqual(self.patch_conv(cid, assignee="").get_json()["assignee"], "")

    def test_notes_do_not_appear_in_previews_search_or_the_crm_timeline(self):
        priya = self.contact("Priya Nair")
        cid = self.incoming("Resend please", sender=priya["email"])
        self.post(f"/api/inbox/conversations/{cid}/notes", body="private zebra note")
        self.assertEqual(self.get("/api/inbox/conversations?q=zebra")["conversations"], [])
        self.assertEqual(self.get("/api/inbox/conversations")["conversations"][0]["preview"]["text"], "Resend please")
        self.assertFalse(any("zebra" in a["summary"] for a in self.get(f"/api/crm/contacts/{priya['id']}")["activities"]))

    def test_unread_clears_when_read(self):
        cid = self.incoming(sender="o@x.example")
        self.assertEqual(self.get("/api/inbox/summary")["unread"], 1)
        self.post(f"/api/inbox/conversations/{cid}/read")
        self.assertEqual(self.get("/api/inbox/summary")["unread"], 0)

    def test_filters_search_and_summary(self):
        a = self.incoming("Refund my invoice please", sender="p@x.example", name="Pat")
        b = self.incoming("Pricing for a demo?", channel="whatsapp", sender="+14155550122", name="Quinn")
        c = self.incoming("Love it, thanks", channel="instagram", sender="@fan", name="Fan")
        self.patch_conv(a, assignee=self.get("/api/me")["name"])
        self.patch_conv(c, status="resolved")
        ids = lambda qs: sorted(x["id"] for x in self.get("/api/inbox/conversations" + qs)["conversations"])   # noqa: E731
        self.assertEqual(ids(""), sorted([a, b]))
        self.assertEqual(ids("?status=resolved"), [c])
        self.assertEqual(ids("?status=all"), sorted([a, b, c]))
        self.assertEqual(ids("?channel=whatsapp"), [b])
        self.assertEqual(ids("?assignee=me"), [a])
        self.assertEqual(ids("?assignee=unassigned"), [b])
        self.assertEqual(ids("?q=pricing"), [b])
        self.assertEqual(ids("?q=quinn"), [b])
        self.assertEqual(ids("?intent=refund_request"), [a])
        s = self.get("/api/inbox/summary")
        self.assertEqual((s["open"], s["unassigned"], s["mine"], s["resolved"]), (2, 1, 1, 1))
        self.assertEqual(s["byChannel"]["whatsapp"], 1)

    def test_history_shows_the_same_persons_other_conversations(self):
        mei = self.contact("Mei Tanaka")
        a = self.incoming("Hello", sender=mei["email"])
        self.c.put(f"/api/crm/contacts/{mei['id']}", json={"phone": "+819012345678"})
        b = self.incoming("Konnichiwa", channel="whatsapp", sender="+819012345678")
        h = self.conv(b)["history"]
        self.assertEqual([x["id"] for x in h], [a])
        self.assertTrue(self.conv(b)["crmTimeline"])

    def test_deleting_a_contact_keeps_the_conversation(self):
        priya = self.contact("Priya Nair")
        cid = self.incoming("Hi", sender=priya["email"])
        self.c.delete(f"/api/crm/contacts/{priya['id']}")
        self.assertIsNone(self.conv(cid)["contact"])


if __name__ == "__main__":
    unittest.main()
