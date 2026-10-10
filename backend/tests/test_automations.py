"""The workflow automation engine. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import copy
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from backend.app import create_app
from backend.src import billing
from backend.src.ai.ollama import OllamaUnavailable
from backend.src.automation import ai_builder, definition, templates

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False, "BILLING_ENFORCE": False, "INBOX_AI_AUTO": False,
       "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "WORKFLOW_SYNC": True, "WORKFLOW_SCHEDULER": False}


def act(id, action, params=None, name=None, **extra):
    return {"id": id, "type": "action", "action": action, "name": name or id, "params": params or {}, **extra}


def notify_step(id="n", title="Hello", **extra):
    return act(id, "notify.send", {"title": title, "message": "", "level": "info"}, **extra)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def post(self, url, **body):
        return self.c.post(url, json=body)

    def make(self, trigger=None, steps=None, settings=None, status="Active", name="Test automation"):
        d = {"trigger": trigger or {"type": "manual"}, "steps": steps or [notify_step()]}
        if settings:
            d["settings"] = settings
        r = self.post("/api/workflows/", name=name, definition=d)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        wf = r.get_json()
        if status == "Active":
            r = self.c.put(f"/api/workflows/{wf['id']}", json={"status": "Active"})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            wf = r.get_json()
        return wf

    def run_it(self, wf, payload=None):
        r = self.post(f"/api/workflows/{wf['id']}/runs", payload=payload or {})
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return self.show_run(r.get_json()["runId"])

    def show_run(self, run_id):
        return self.get(f"/api/workflows/runs/{run_id}")

    def runs(self, wf=None):
        return self.get("/api/workflows/runs" + (f"?workflow={wf['id']}" if wf else ""))["runs"]

    def notifications(self):
        return self.get("/api/notifications/")["notifications"]

    def advance(self, minutes):
        r = self.post("/api/workflows/simulate/advance", minutes=minutes)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def contact(self, name):
        return next((c for c in self.get("/api/crm/contacts?limit=100")["contacts"] if c["name"] == name), None)

    def states(self, run):
        return [(s["name"], s["state"]) for s in run["steps"]]


class Definitions(Base):
    def test_every_template_is_valid_and_can_be_created_as_a_draft(self):
        tpls = {t["id"]: t for t in self.get("/api/workflows/templates")["templates"] if t["kind"] == "automation"}
        self.assertEqual(set(tpls), set(templates.TEMPLATES))
        for tid, t in tpls.items():
            r = self.post("/api/workflows/", template=tid, name=f"My {tid}")
            self.assertEqual(r.status_code, 201, tid)
            w = r.get_json()
            self.assertEqual((w["kind"], w["status"], w["name"]), ("automation", "Draft", f"My {tid}"))
            self.assertTrue(t["trigger"] and t["steps"] >= 1)
        listed = {w["id"]: w for w in self.get("/api/workflows/")["workflows"]}
        digest = next(w for w in listed.values() if w["name"] == "My daily_digest")
        self.assertEqual((digest["kind"], digest["triggerType"], digest["trigger"], digest["steps"]), ("automation", "schedule", "Every day at 09:00", 2))
        self.assertIn("Reports", digest["modules"])
        self.assertEqual(listed["WF-1"]["kind"], "inquiry")                    # the original inquiry workflow is untouched
        self.assertNotIn("webhookToken", digest)

    def test_the_builder_catalog_describes_events_actions_and_comparisons(self):
        c = self.get("/api/workflows/catalog")
        events = {e["id"]: e for e in c["events"]}
        self.assertIn("email", [f["key"] for f in events["contact.created"]["fields"]])
        actions = {a["id"]: a for a in c["actions"]}
        self.assertGreaterEqual(len(actions), 15)
        self.assertTrue(actions["billing.create_invoice"]["approval"])
        self.assertEqual([p["key"] for p in actions["email.send"]["params"]][:3], ["to", "subject", "body"])
        self.assertIn("contact_id", [o["key"] for o in actions["crm.find_contact"]["outputs"]])
        self.assertIn("is_empty", [o["id"] for o in c["ops"]])

    def test_invalid_definitions_are_refused_and_nothing_is_saved(self):
        wf = self.make(status="Draft")
        good = self.get(f"/api/workflows/{wf['id']}")["definition"]
        c = lambda d: self.c.put(f"/api/workflows/{wf['id']}", json={"definition": d})   # noqa: E731

        def bad(mutate, why):
            d = copy.deepcopy(good)
            mutate(d)
            r = c(d)
            self.assertEqual(r.status_code, 400, why)
            return r.get_json()["error"]

        bad(lambda d: d["steps"][0].update(action="shell.run"), "unknown action")
        bad(lambda d: d["steps"][0]["params"].update(title=""), "required parameter")
        bad(lambda d: d["steps"][0]["params"].update(secret="x"), "parameter the action doesn't have")
        bad(lambda d: d["steps"][0]["params"].update(level="loud"), "bad option")
        self.assertIn("isn't a variable", bad(lambda d: d["steps"][0]["params"].update(message="{{secrets.key}}"), "unknown variable root"))
        self.assertIn("no earlier step", bad(lambda d: d["steps"][0]["params"].update(message="{{steps.later.x}}"), "reference to a later step"))
        bad(lambda d: d["steps"].append(copy.deepcopy(d["steps"][0])), "duplicate ids")
        bad(lambda d: d.update(steps=[]), "no steps")
        bad(lambda d: d.update(steps=[notify_step(f"s{i}") for i in range(31)]), "too many steps")
        bad(lambda d: d["steps"].append({"id": "d", "type": "delay", "amount": 31, "unit": "days"}), "delay over 30 days")
        bad(lambda d: d["steps"].append({"id": "d", "type": "delay", "amount": 0, "unit": "hours"}), "zero delay")
        bad(lambda d: d.update(trigger={"type": "event", "event": "nope"}), "unknown event")
        bad(lambda d: d.update(trigger={"type": "schedule", "frequency": "daily", "time": "25:00"}), "bad time")
        bad(lambda d: d.update(trigger={"type": "schedule", "frequency": "interval", "everyMinutes": 1}), "too frequent")
        bad(lambda d: d.update(trigger={"type": "teleport"}), "unknown trigger")
        bad(lambda d: d["steps"].append({"id": "c", "type": "condition", "name": "c", "rules": [], "then": [], "else": []}), "condition without rules")
        bad(lambda d: d["steps"].append({"id": "c", "type": "condition", "name": "c", "rules": [{"left": "a", "op": "DROP", "right": "b"}], "then": [], "else": []}), "bad op")
        bad(lambda d: d["steps"][0].update(retry={"max": 9, "backoffMinutes": 1}), "too many retries")
        bad(lambda d: d["steps"][0].update(onError="explode"), "bad on-error")
        bad(lambda d: d.update(settings={"notifyOnFailure": {"email": "not-an-email"}}), "bad failure email")
        deep = {"id": "x", "type": "condition", "name": "x", "rules": [{"left": "1", "op": "==", "right": "1"}], "then": [], "else": []}
        node = deep
        for i in range(4):                                                   # nested 5 deep
            inner = copy.deepcopy(deep)
            inner["id"] = f"x{i}"
            node["then"] = [inner]
            node = inner
        bad(lambda d: d["steps"].append(deep), "too deeply nested")
        self.assertEqual(self.get(f"/api/workflows/{wf['id']}")["definition"], good)

    def test_what_a_branch_produces_is_not_available_after_it(self):
        steps = [{"id": "c", "type": "condition", "name": "c", "rules": [{"left": "{{trigger.x}}", "op": "==", "right": "1"}],
                  "then": [act("inside", "crm.find_contact", {"email": "a@b.co"})], "else": []},
                 notify_step("after", "Found {{steps.inside.name}}")]
        r = self.post("/api/workflows/", name="x", definition={"trigger": {"type": "manual"}, "steps": steps})
        self.assertEqual(r.status_code, 400)

    def test_schedule_math(self):
        t = lambda **k: definition.next_run(k, datetime(2026, 10, 10, 10, 30))   # noqa: E731    (a Saturday)
        self.assertEqual(t(frequency="interval", everyMinutes=90), datetime(2026, 10, 10, 12, 0))
        self.assertEqual(t(frequency="daily", time="09:00"), datetime(2026, 10, 11, 9, 0))
        self.assertEqual(t(frequency="daily", time="11:00"), datetime(2026, 10, 10, 11, 0))
        self.assertEqual(t(frequency="weekly", day="mon", time="09:00"), datetime(2026, 10, 12, 9, 0))
        self.assertEqual(t(frequency="weekly", day="sat", time="10:00"), datetime(2026, 10, 17, 10, 0))

    def test_an_automation_can_be_duplicated_renamed_and_deleted(self):
        wf = self.make()
        copy_ = self.post(f"/api/workflows/{wf['id']}/duplicate").get_json()
        self.assertEqual((copy_["kind"], copy_["status"], copy_["definition"]), ("automation", "Draft", self.get(f"/api/workflows/{wf['id']}")["definition"]))
        self.assertNotEqual(copy_["webhookToken"], wf["webhookToken"])
        self.assertEqual(self.c.put(f"/api/workflows/{copy_['id']}", json={"name": "Renamed"}).get_json()["name"], "Renamed")
        self.assertEqual(self.c.delete(f"/api/workflows/{copy_['id']}").status_code, 200)
        self.assertEqual(self.get(f"/api/workflows/{copy_['id']}"), {"error": "Workflow not found"})


class Executing(Base):
    def test_a_manual_run_logs_every_step_and_passes_data_between_them(self):
        wf = self.make(steps=[act("find", "crm.find_contact", {"email": "{{trigger.who}}"}),
                              notify_step("tell", "Found {{steps.find.name}} at {{steps.find.company}} ({{trigger.who}})")])
        run = self.run_it(wf, {"who": "priya@juniperlabs.example"})
        self.assertEqual((run["status"], run["trigger"], run["payload"]), ("completed", "manual", {"who": "priya@juniperlabs.example"}))
        self.assertEqual(self.states(run), [("find", "done"), ("tell", "done")])
        self.assertEqual(run["outputs"]["find"]["found"], "yes")
        self.assertEqual(self.notifications()[0]["title"], "Found Priya Nair at Juniper Labs (priya@juniperlabs.example)")
        self.assertIsNotNone(run["durationSec"])
        self.assertEqual(self.runs(wf)[0]["id"], run["id"])
        self.assertEqual(self.get("/api/workflows/")["workflows"][-1]["runs"], 1)

    def test_a_draft_can_be_test_run_but_a_run_uses_the_saved_definition(self):
        wf = self.make(status="Draft")
        self.assertEqual(self.run_it(wf)["status"], "completed")
        self.assertEqual(self.c.post(f"/api/workflows/{wf['id']}/runs", json={"payload": "nope"}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/workflows/{wf['id']}/runs", json={"payload": {f"k{i}": "y" * 2000 for i in range(10)}}).status_code, 400)

    def test_if_else_branches(self):
        cond = {"id": "c", "type": "condition", "name": "Big deal?", "match": "all", "rules": [{"left": "{{trigger.amount}}", "op": ">", "right": "1000"}],
                "then": [notify_step("big", "BIG")], "else": [notify_step("small", "small")]}
        wf = self.make(steps=[cond, notify_step("after", "done")])
        big, small = self.run_it(wf, {"amount": 5000}), self.run_it(wf, {"amount": "250"})
        self.assertEqual(self.states(big), [("Big deal?", "done"), ("big", "done"), ("after", "done")])
        self.assertEqual(self.states(small), [("Big deal?", "done"), ("small", "done"), ("after", "done")])
        self.assertIn("else", small["steps"][0]["detail"])
        anyone = {"id": "c", "type": "condition", "name": "c", "match": "any", "then": [notify_step("hit", "hit")], "else": [],
                  "rules": [{"left": "{{trigger.a}}", "op": "==", "right": "x"}, {"left": "{{trigger.b}}", "op": "contains", "right": "ell"}]}
        self.assertEqual(self.states(self.run_it(self.make(steps=[anyone]), {"a": "no", "b": "Hello"}))[1], ("hit", "done"))
        all_ = {**anyone, "match": "all"}
        self.assertEqual(len(self.run_it(self.make(steps=[all_]), {"a": "no", "b": "Hello"})["steps"]), 1)

    def test_comparisons(self):
        from backend.src.automation.catalog import compare
        for left, op, right, want in [("10", ">", "9", True), ("10", "<", "9", False), ("abc", "==", "ABC", True), ("1.0", "==", "1", True), ("a", "!=", "b", True),
                                      ("Hello", "contains", "ell", True), ("Hello", "not_contains", "xyz", True), ("Hello", "starts_with", "he", True),
                                      ("", "is_empty", "", True), ("x", "is_not_empty", "", True), ("abc", ">", "1", False), ("", ">", "1", False), ("₹1,200", ">", "1000", False)]:
            self.assertEqual(compare(left, op, right), want, (left, op, right))

    def test_delay_waits_then_continues_after_the_time_passes(self):
        wf = self.make(steps=[notify_step("a", "before"), {"id": "w", "type": "delay", "name": "Wait 2 days", "amount": 2, "unit": "days"}, notify_step("b", "after")])
        run = self.run_it(wf)
        self.assertEqual((run["status"], run["waitingFor"]), ("waiting", "delay"))
        self.assertEqual(self.states(run), [("a", "done"), ("Wait 2 days", "waiting")])
        self.assertEqual([n["title"] for n in self.notifications()], ["before"])
        self.assertEqual(self.post("/api/workflows/tick").get_json(), {"started": 0, "resumed": 0})
        self.assertEqual(self.advance(60 * 24)["resumed"], 0)                       # one day is not enough
        self.assertEqual(self.advance(60 * 24 + 5)["resumed"], 1)
        run = self.show_run(run["id"])
        self.assertEqual((run["status"], run["waitingFor"]), ("completed", ""))
        self.assertEqual(self.states(run), [("a", "done"), ("Wait 2 days", "done"), ("b", "done")])
        self.assertEqual([n["title"] for n in self.notifications()], ["after", "before"])

    def test_retries_back_off_then_fail_and_notify(self):
        wf = self.make(steps=[act("write", "ai.generate_text", {"prompt": "hi"}), notify_step("never")],
                       settings={"retry": {"max": 2, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": True, "email": "ops@example.org"}})
        run = self.run_it(wf)
        self.assertEqual((run["status"], run["waitingFor"]), ("waiting", "retry"))
        self.assertEqual([s["state"] for s in run["steps"]], ["retrying"])
        self.assertIn("Trying again in 1 min", run["steps"][0]["detail"])
        self.assertEqual(self.advance(1)["resumed"], 1)                             # attempt 2, then it waits 2 minutes (exponential)
        run = self.show_run(run["id"])
        self.assertEqual([s["attempt"] for s in run["steps"]], [1, 2])
        self.assertIn("Trying again in 2 min", run["steps"][1]["detail"])
        self.advance(2)                                                             # attempt 3 is the last
        run = self.show_run(run["id"])
        self.assertEqual((run["status"], [s["state"] for s in run["steps"]]), ("failed", ["retrying", "retrying", "failed"]))
        self.assertIn("after 3 attempts", run["steps"][-1]["detail"])
        self.assertIn("“write” failed", run["error"])
        n = self.notifications()[0]
        self.assertEqual((n["level"], n["title"]), ("critical", "Automation failed: Test automation"))
        self.assertIn(f"run={run['id']}", n["link"])
        self.assertNotIn("never", [s["step_id"] if "step_id" in s else s["stepId"] for s in run["steps"]])
        mail = self.get("/api/billing")["usage"]["emails"]["used"]
        self.assertEqual(mail, 1)                                                    # the failure email to ops@ is recorded (and counted)

    def test_a_failed_run_can_be_retried_from_the_failed_step(self):
        wf = self.make(steps=[notify_step("first", "once"), act("write", "ai.generate_text", {"prompt": "hi"}), notify_step("last", "end")],
                       settings={"retry": {"max": 0, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": False, "email": ""}})
        run = self.run_it(wf)
        self.assertEqual(run["status"], "failed")
        self.assertEqual(self.notifications(), [{"id": 1, "level": "info", "title": "once", "body": "", "link": "/workflows?wf=" + wf["id"] + f"&run={run['id']}", "ago": self.notifications()[0]["ago"], "read": False}])
        with patch("backend.src.ai.llm.chat_text", return_value="A fine text"), patch("backend.src.ai.llm.model_name", return_value="m"):
            self.assertEqual(self.post(f"/api/workflows/runs/{run['id']}/retry").status_code, 200)
        run = self.show_run(run["id"])
        self.assertEqual(run["status"], "completed")
        self.assertEqual([n["title"] for n in self.notifications()], ["end", "once"])           # "once" did not run a second time
        self.assertEqual(self.post(f"/api/workflows/runs/{run['id']}/retry").status_code, 409)

    def test_problems_retrying_cannot_fix_fail_at_once_and_on_error_continue_keeps_going(self):
        dup = act("dup", "crm.create_contact", {"name": "Priya Nair", "company": "Juniper Labs", "email": "priya@juniperlabs.example"})
        run = self.run_it(self.make(steps=[dup, notify_step("never")]))
        self.assertEqual((run["status"], [s["state"] for s in run["steps"]]), ("failed", ["failed"]))      # no retries for a duplicate
        self.assertIn("already in the CRM", run["steps"][0]["detail"])
        run = self.run_it(self.make(steps=[{**dup, "onError": "continue"}, notify_step("ok", "carried on {{steps.dup.error}}")]))
        self.assertEqual((run["status"], [s["state"] for s in run["steps"]]), ("completed", ["failed", "done"]))
        self.assertIn("already in the CRM", self.notifications()[0]["title"])

    def test_a_switched_off_connector_is_retried_not_failed_forever(self):
        wf = self.make(steps=[act("tell", "crm.add_note", {"contact": "priya@juniperlabs.example", "note": "x"})],
                       settings={"retry": {"max": 1, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": True, "email": ""}})
        crm = next(i for i in self.get("/api/integrations")["integrations"] if i["name"] == "CRM")
        self.c.put(f"/api/integrations/{crm['id']}", json={"connected": False})
        run = self.run_it(wf)
        self.assertEqual(run["status"], "waiting")
        self.assertIn("switched off", run["steps"][0]["detail"])
        self.c.put(f"/api/integrations/{crm['id']}", json={"connected": True})        # someone turns it back on
        self.advance(1)
        self.assertEqual(self.show_run(run["id"])["status"], "completed")

    def test_stop_ends_a_run_early_and_successfully(self):
        run = self.run_it(self.make(steps=[act("stop", "flow.stop", {"reason": "nothing to do"}), notify_step("never")]))
        self.assertEqual((run["status"], run["error"]), ("completed", ""))
        self.assertEqual(self.states(run), [("stop", "done")])
        self.assertEqual(self.notifications(), [])

    def test_email_is_simulated_recorded_counted_and_respects_unsubscribes(self):
        send = act("mail", "email.send", {"to": "{{trigger.to}}", "subject": "Hi {{trigger.name}}", "body": "Body", "kind": "marketing"})
        wf = self.make(steps=[send])
        run = self.run_it(wf, {"to": "priya@juniperlabs.example", "name": "Priya"})
        self.assertIn("simulated", run["steps"][0]["detail"])
        self.assertEqual(self.get("/api/billing")["usage"]["emails"]["used"], 1)
        priya = self.contact("Priya Nair")
        self.assertTrue(any("Email sent by an automation" in a["summary"] for a in self.get(f"/api/crm/contacts/{priya['id']}")["activities"]))
        self.c.put(f"/api/crm/contacts/{priya['id']}", json={"marketingOptOut": True})
        run = self.run_it(wf, {"to": "priya@juniperlabs.example", "name": "Priya"})
        self.assertIn("unsubscribed", run["steps"][0]["detail"])
        self.assertEqual(self.get("/api/billing")["usage"]["emails"]["used"], 1)
        self.assertEqual(self.run_it(wf, {"to": "not-an-email", "name": "x"})["status"], "failed")

    def test_actions_across_modules(self):
        steps = [act("c", "crm.create_contact", {"name": "Zed Hall", "company": "Hall Co", "email": "zed@hall.example"}),
                 act("s", "crm.update_stage", {"contact": "{{steps.c.contact_id}}", "stage": "Qualified"}),
                 act("o", "crm.set_owner", {"contact": "zed@hall.example", "owner": "Maya Patel"}),
                 act("n", "crm.add_note", {"contact": "{{steps.c.contact_id}}", "note": "Hello"}),
                 act("i", "billing.create_invoice", {"customer": "Hall Co", "amount": "₹750"}),
                 act("m", "marketing.create_campaign", {"goal": "Win back quiet leads", "stage": "Qualified"}),
                 act("w", "webinars.create_draft", {"topic": "Reporting"}),
                 act("d", "reports.digest")]
        run = self.run_it(self.make(steps=steps))
        self.assertEqual(run["status"], "completed", run["steps"])
        zed = self.contact("Zed Hall")
        self.assertEqual((zed["stage"], zed["owner"], zed["source"]), ("Qualified", "Maya Patel", "Automation: Test automation"))
        self.assertEqual(self.get("/api/billing/customer-invoices")["invoices"][0]["customer"], "Hall Co")
        self.assertEqual(self.get("/api/billing/customer-invoices")["invoices"][0]["createdBy"], "Test automation")
        self.assertEqual(len(self.get("/api/marketing/campaigns")["campaigns"]), 1)
        self.assertEqual(len(self.get("/api/webinars/")["webinars"]), 1)
        self.assertIn("CRM", run["outputs"]["d"]["text"])

    def test_inbox_actions(self):
        cid = self.c.post("/api/inbox/simulate", json={"channel": "email", "from": "a@b.example", "message": "Need help", "name": "Ana"}).get_json()["conversationId"]
        steps = [act("a", "inbox.assign", {"conversation": "{{trigger.cid}}", "assignee": "Maya Patel"}), act("p", "inbox.set_priority", {"conversation": "{{trigger.cid}}", "priority": "urgent"}),
                 act("n", "inbox.add_note", {"conversation": "{{trigger.cid}}", "note": "Looked at by an automation"}), act("r", "inbox.reply", {"conversation": "{{trigger.cid}}", "message": "We're on it."})]
        run = self.run_it(self.make(steps=steps), {"cid": cid})
        self.assertEqual(run["status"], "completed", run["steps"])
        conv = self.get(f"/api/inbox/conversations/{cid}")
        self.assertEqual((conv["assignee"], conv["priority"], conv["status"]), ("Maya Patel", "urgent", "pending"))
        self.assertEqual([m["direction"] for m in conv["messages"]][-1], "outbound")
        self.assertEqual(self.run_it(self.make(steps=[steps[0]]), {"cid": 9999})["status"], "failed")

    def test_the_ai_agent_and_ai_text_actions(self):
        run_text = self.make(steps=[act("w", "ai.generate_text", {"prompt": "Say hi to {{trigger.name}}"}), notify_step("n", "{{steps.w.text}}")])
        with patch("backend.src.ai.llm.chat_text", return_value="Hello Ada!") as m, patch("backend.src.ai.llm.model_name", return_value="m"):
            run = self.run_it(run_text, {"name": "Ada"})
        self.assertEqual((run["status"], self.notifications()[0]["title"]), ("completed", "Hello Ada!"))
        self.assertIn("Say hi to Ada", str(m.call_args))
        run = self.run_it(self.make(steps=[act("t", "agent.run_task", {"instruction": "How many contacts are in Negotiation?"})]))
        self.assertEqual(run["status"], "completed")
        self.assertTrue(self.get("/api/tasks/")["tasks"])

    def test_runs_count_toward_the_plan_and_the_quota_blocks_manual_runs(self):
        wf = self.make()
        self.run_it(wf)
        self.assertEqual(self.get("/api/billing")["usage"]["tasks"]["used"], 1)
        self.app.config["BILLING_ENFORCE"] = True
        with patch.dict(billing.PLANS["free"]["limits"], {"tasks": 1}):
            self.assertEqual(self.post(f"/api/workflows/{wf['id']}/runs", payload={}).status_code, 402)


class Approvals(Base):
    def test_an_approval_step_pauses_the_run_until_a_person_decides(self):
        steps = [notify_step("a", "before"), {"id": "ok", "type": "approval", "name": "Manager approval", "note": "Check it"}, notify_step("b", "after")]
        wf = self.make(steps=steps)
        run = self.run_it(wf, {"x": "1"})
        self.assertEqual((run["status"], run["waitingFor"]), ("waiting", "approval"))
        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.assertEqual((apr["agent"], run["approvalId"]), ("Workflows", apr["id"]))
        self.assertIn("Test automation", apr["desc"])
        self.assertEqual(self.c.post(f"/api/approvals/{apr['id']}/approve").status_code, 200)
        run = self.show_run(run["id"])
        self.assertEqual((run["status"], self.states(run)), ("completed", [("a", "done"), ("Manager approval", "done"), ("b", "done")]))
        self.assertIn("Approved by", run["steps"][1]["detail"])

    def test_a_decision_is_an_event_but_an_approval_step_cannot_loop_back_into_its_own_automation(self):
        watcher = self.make({"type": "event", "event": "approval.decided", "filters": [{"left": "status", "op": "==", "right": "approved"}]},
                            [notify_step("n", "Decided: {{trigger.status}} by {{trigger.decided_by}}")], name="Watcher")
        gated = self.make({"type": "event", "event": "approval.decided", "filters": []},
                          [{"id": "ok", "type": "approval", "name": "Review", "note": ""}], name="Gated")
        starter = self.make(steps=[{"id": "ok", "type": "approval", "name": "Review", "note": ""}], name="Starter")
        self.run_it(starter)
        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.c.post(f"/api/approvals/{apr['id']}/approve")
        self.assertEqual([r["status"] for r in self.runs(watcher)], ["completed"])
        self.assertEqual(self.notifications()[0]["title"], "Decided: approved by Sarah Chen")
        self.assertEqual(len(self.runs(gated)), 1)                      # started once by the decision on Starter's approval
        pending = self.get("/api/approvals/?status=pending")["approvals"]
        self.assertEqual(len(pending), 1)                               # Gated is waiting for its own approval...
        self.c.post(f"/api/approvals/{pending[0]['id']}/approve")
        self.assertEqual(len(self.runs(gated)), 1)                      # ...and approving it does not start Gated again
        self.assertEqual(self.get("/api/approvals/?status=pending")["counts"]["pending"], 0)

    def test_rejecting_stops_the_run(self):
        wf = self.make(steps=[{"id": "ok", "type": "approval", "name": "Manager approval", "note": ""}, notify_step("b", "after")])
        run = self.run_it(wf)
        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.c.post(f"/api/approvals/{apr['id']}/reject", json={"note": "no"})
        run = self.show_run(run["id"])
        self.assertEqual((run["status"], run["error"]), ("rejected", "Rejected by Sarah Chen"))
        self.assertEqual(self.notifications(), [])

    def test_a_large_invoice_needs_approval_even_though_the_workflow_has_no_approval_step(self):
        wf = self.make(steps=[act("i", "billing.create_invoice", {"customer": "Northstar Studio", "amount": "{{trigger.amount}}"})])
        small = self.run_it(wf, {"amount": 400})
        self.assertEqual(small["status"], "completed")
        big = self.run_it(wf, {"amount": 9000})
        self.assertEqual((big["status"], big["waitingFor"]), ("waiting", "approval"))
        self.assertEqual(len(self.get("/api/billing/customer-invoices")["invoices"]), 1)            # nothing issued yet
        apr = self.get("/api/approvals/?status=pending")["approvals"][0]
        self.assertEqual((apr["risk"], apr["amount"]), ("Medium", "₹9,000.00"))
        self.c.post(f"/api/approvals/{apr['id']}/approve")
        self.assertEqual(self.show_run(big["id"])["status"], "completed")
        self.assertEqual(self.get("/api/billing/customer-invoices")["totalCents"], 40000 + 900000)

    def test_cancelling_a_waiting_run_withdraws_its_approval(self):
        run = self.run_it(self.make(steps=[{"id": "ok", "type": "approval", "name": "Manager approval", "note": ""}]))
        self.assertEqual(self.post(f"/api/workflows/runs/{run['id']}/cancel").get_json()["status"], "cancelled")
        self.assertEqual(self.get("/api/approvals/?status=pending")["counts"]["pending"], 0)
        self.assertEqual(self.post(f"/api/workflows/runs/{run['id']}/cancel").status_code, 409)
        self.assertEqual(self.post("/api/workflows/runs/999/cancel").status_code, 404)

    def test_deleting_an_automation_cancels_what_is_waiting_and_keeps_the_history(self):
        wf = self.make(steps=[{"id": "w", "type": "delay", "name": "w", "amount": 1, "unit": "days"}, notify_step()])
        run = self.run_it(wf)
        self.assertEqual(self.c.delete(f"/api/workflows/{wf['id']}").status_code, 200)
        run = self.show_run(run["id"])
        self.assertEqual((run["status"], run["workflowName"]), ("cancelled", "Test automation"))
        self.assertEqual(self.advance(2000)["resumed"], 0)


class Triggers(Base):
    def test_an_event_starts_active_automations_only_and_honours_filters(self):
        steps = [notify_step("n", "New: {{trigger.name}} ({{trigger.stage}})")]
        active = self.make({"type": "event", "event": "contact.created", "filters": [{"left": "stage", "op": "==", "right": "Qualified"}]}, steps, name="Qualified only")
        draft = self.make({"type": "event", "event": "contact.created", "filters": []}, steps, status="Draft", name="Draft")
        self.post("/api/crm/contacts", name="Ann One", company="One Co", stage="New lead")
        self.assertEqual(self.runs(), [])
        self.post("/api/crm/contacts", name="Bea Two", company="Two Co", stage="Qualified")
        runs = self.runs()
        self.assertEqual([(r["workflowId"], r["trigger"], r["status"]) for r in runs], [(active["id"], "event", "completed")])
        self.assertEqual(runs[0]["triggerLabel"], "A contact is created")
        self.assertEqual(self.notifications()[0]["title"], "New: Bea Two (Qualified)")
        self.assertEqual(self.runs(draft), [])

    def test_events_from_every_module(self):
        def watch(event, name):
            return self.make({"type": "event", "event": event, "filters": []}, [notify_step("n", name)], name=name)
        for ev in ("contact.stage_changed", "conversation.received", "webinar.registered", "invoice.created", "approval.decided"):
            watch(ev, ev)
        priya = self.contact("Priya Nair")
        self.c.put(f"/api/crm/contacts/{priya['id']}", json={"stage": "Negotiation"})
        self.c.post("/api/inbox/simulate", json={"channel": "email", "from": "z@z.example", "message": "urgent: site down", "name": "Zed"})
        w = self.post("/api/webinars/", title="Reporting", description="How teams use the dashboard.", agenda="- Intro\n- Demo", startAt=(datetime.now() + timedelta(days=7)).replace(microsecond=0).isoformat(), durationMin=45, capacity=5).get_json()
        self.post(f"/api/webinars/{w['id']}/publish")
        self.post(f"/api/public/webinars/{w['slug']}/register", name="Ada", email="ada@x.example")
        self.post("/api/tasks/", text="Create an invoice for Northstar Studio for ₹750")       # by the AI agent, in the background
        end = time.time() + 10
        while time.time() < end and "invoice.created" not in {n["title"] for n in self.notifications()}:
            time.sleep(0.05)
        self.assertEqual({n["title"] for n in self.notifications()},
                         {"contact.stage_changed", "conversation.received", "webinar.registered", "invoice.created"})
        pending = self.get("/api/approvals/?status=pending")["approvals"]
        self.assertEqual(pending, [])
        self.c.post("/api/approvals/APR-9999/approve")                                          # unknown id: no event
        self.assertNotIn("approval.decided", {n["title"] for n in self.notifications()})

    def test_conversation_event_carries_triage_so_an_urgent_filter_works(self):
        wf = self.make({"type": "event", "event": "conversation.received", "filters": [{"left": "priority", "op": "==", "right": "urgent"}]},
                       [act("a", "inbox.assign", {"conversation": "{{trigger.conversation_id}}", "assignee": "On call"}), notify_step("n", "Urgent: {{trigger.customer_name}}")])
        self.c.post("/api/inbox/simulate", json={"channel": "email", "from": "calm@z.example", "message": "Thanks for the great product", "name": "Calm"})
        self.assertEqual(self.runs(wf), [])
        cid = self.c.post("/api/inbox/simulate", json={"channel": "whatsapp", "from": "+14155550100", "message": "Our dashboard is down, urgent!", "name": "Pat"}).get_json()["conversationId"]
        self.assertEqual(len(self.runs(wf)), 1)
        self.assertEqual(self.get(f"/api/inbox/conversations/{cid}")["assignee"], "On call")

    def test_an_automation_never_triggers_itself_and_chains_stop_at_a_limit(self):
        selfish = self.make({"type": "event", "event": "contact.created", "filters": []},
                            [act("c", "crm.create_contact", {"name": "Clone {{trigger.contact_id}}", "company": "Loop Co"})], name="Selfish")
        self.post("/api/crm/contacts", name="Seed", company="Seed Co")
        self.assertEqual(len(self.runs(selfish)), 1)                                                   # it ran once, for the seed contact only
        a = self.make({"type": "event", "event": "contact.created", "filters": [{"left": "company", "op": "==", "right": "Ping"}]},
                      [act("c", "crm.create_contact", {"name": "Pong {{trigger.contact_id}}", "company": "Pong"})], name="A")
        b = self.make({"type": "event", "event": "contact.created", "filters": [{"left": "company", "op": "==", "right": "Pong"}]},
                      [act("c", "crm.create_contact", {"name": "Ping {{trigger.contact_id}}", "company": "Ping"})], name="B")
        self.post("/api/crm/contacts", name="Start", company="Ping")
        total = len(self.runs(a)) + len(self.runs(b))
        self.assertTrue(0 < total <= 4, total)                                                         # the ping-pong ends by itself

    def test_a_full_plan_skips_event_runs_and_says_so(self):
        self.make({"type": "event", "event": "contact.created", "filters": []})
        self.app.config["BILLING_ENFORCE"] = True
        with patch.dict(billing.PLANS["free"]["limits"], {"tasks": 0}):
            self.post("/api/crm/contacts", name="Over Limit", company="X")
        self.assertEqual(self.runs(), [])
        self.assertIn("Automation skipped", self.notifications()[0]["title"])

    def test_webhook_triggers_need_the_token_an_active_workflow_and_a_webhook_trigger(self):
        wf = self.make({"type": "webhook"}, [notify_step("n", "Got {{trigger.order.id}} for {{trigger.name}}")])
        url = f"/api/workflows/{wf['id']}/trigger"
        token = self.get(f"/api/workflows/{wf['id']}")["webhookToken"]
        body = {"name": "Ada", "order": {"id": 42}}
        self.assertEqual(self.c.post(url, json=body).status_code, 401)
        self.assertEqual(self.c.post(url, json=body, headers={"X-Webhook-Token": "wrong"}).status_code, 401)
        r = self.c.post(url, json=body, headers={"X-Webhook-Token": token})
        self.assertEqual(r.status_code, 202)
        run = self.show_run(r.get_json()["runId"])
        self.assertEqual((run["status"], run["trigger"], run["createdBy"]), ("completed", "webhook", "Webhook"))
        self.assertEqual(self.notifications()[0]["title"], "Got 42 for Ada")
        self.assertEqual(self.c.post(url, json=[1, 2], headers={"X-Webhook-Token": token}).status_code, 400)
        self.c.put(f"/api/workflows/{wf['id']}", json={"status": "Draft"})
        self.assertEqual(self.c.post(url, json=body, headers={"X-Webhook-Token": token}).status_code, 409)
        manual = self.make({"type": "manual"})
        t2 = self.get(f"/api/workflows/{manual['id']}")["webhookToken"]
        self.assertEqual(self.c.post(f"/api/workflows/{manual['id']}/trigger", json={}, headers={"X-Webhook-Token": t2}).status_code, 409)

    def test_schedules_fire_when_due_and_stop_when_deactivated(self):
        wf = self.make({"type": "schedule", "frequency": "interval", "everyMinutes": 60}, [notify_step("n", "tick {{trigger.fired_at}}")])
        self.assertTrue(self.get(f"/api/workflows/{wf['id']}")["nextRun"])
        self.assertEqual(self.get("/api/workflows/")["workflows"][-1]["triggerType"], "schedule")
        self.assertEqual(self.advance(30)["started"], 0)
        self.assertEqual(self.advance(31)["started"], 1)
        run = self.runs(wf)[0]
        self.assertEqual((run["trigger"], run["createdBy"]), ("schedule", "Scheduler"))
        self.assertEqual(self.advance(60)["started"], 1)                                            # and it keeps going
        self.c.put(f"/api/workflows/{wf['id']}", json={"status": "Draft"})
        self.assertIsNone(self.get(f"/api/workflows/{wf['id']}")["nextRun"])
        self.assertEqual(self.advance(500)["started"], 0)
        self.assertEqual(len(self.runs(wf)), 2)

    def test_changing_a_schedule_recomputes_when_it_next_runs(self):
        wf = self.make({"type": "schedule", "frequency": "weekly", "day": "mon", "time": "09:00"})
        first = self.get(f"/api/workflows/{wf['id']}")["nextRun"]
        d = self.get(f"/api/workflows/{wf['id']}")["definition"]
        d["trigger"] = {"type": "schedule", "frequency": "interval", "everyMinutes": 5}
        self.c.put(f"/api/workflows/{wf['id']}", json={"definition": d})
        self.assertNotEqual(self.get(f"/api/workflows/{wf['id']}")["nextRun"], first)

    def test_the_test_clock_validates_and_can_be_switched_off(self):
        self.assertEqual(self.post("/api/workflows/simulate/advance", minutes=0).status_code, 400)
        self.assertEqual(self.post("/api/workflows/simulate/advance", minutes="x").status_code, 400)
        self.app.config["WORKFLOW_SIMULATE"] = False
        self.assertEqual(self.post("/api/workflows/simulate/advance", minutes=5).status_code, 404)


class AiDrafting(Base):
    PROMPTS = [
        "When a new lead is added, wait 2 days then send an email and notify the team",
        "Every Monday at 9am post a business digest",
        "If an urgent message comes in on WhatsApp, assign it and notify the team",
        "When a contact moves to Negotiation, add a note",
        "When a webinar registration comes in, move them to Qualified",
        "After an invoice is issued, wait 3 days and send a reminder email",
        "do something",
    ]

    def test_without_a_model_simple_rules_still_produce_a_valid_draft(self):
        for p in self.PROMPTS:
            r = self.post("/api/workflows/ai-draft", prompt=p)
            self.assertEqual(r.status_code, 200, p)
            out = r.get_json()
            self.assertEqual(out["by"], "built-in rules")
            definition.validate(out["definition"])                                                  # it is a real, valid definition
            self.assertTrue(out["triggerLabel"] and out["notes"], p)
        out = self.post("/api/workflows/ai-draft", prompt=self.PROMPTS[0]).get_json()["definition"]
        self.assertEqual((out["trigger"]["event"], [s["type"] for s in out["steps"]]), ("contact.created", ["delay", "action", "action"]))
        self.assertEqual(out["steps"][0]["unit"], "days")
        monday = self.post("/api/workflows/ai-draft", prompt=self.PROMPTS[1]).get_json()["definition"]["trigger"]
        self.assertEqual((monday["frequency"], monday["day"], monday["time"]), ("weekly", "mon", "09:00"))
        self.assertEqual(self.post("/api/workflows/ai-draft", prompt="  ").status_code, 400)
        self.assertEqual(self.post("/api/workflows/ai-draft", prompt="x" * 1501).status_code, 400)
        self.assertEqual(self.get("/api/workflows/")["workflows"][-1]["id"], "WF-1")                # drafting creates nothing

    def test_a_model_draft_is_repaired_validated_and_limited_to_the_catalog(self):
        raw = {"name": "Welcome flow", "description": "Greets new leads", "notes": ["Assumed marketing email"],
               "trigger": {"type": "event", "event": "contact.created", "filters": [{"left": "{{trigger.email}}", "op": "is_not_empty", "right": ""}]},
               "steps": [{"type": "action", "action": "ai.generate_text", "name": "Write", "params": {"prompt": "Welcome {{trigger.name}}", "bogus": "x"}},
                         {"id": "run_shell", "type": "action", "action": "os.system", "params": {"cmd": "rm -rf /"}},
                         {"id": "s2", "type": "action", "action": "email.send", "name": "Send",
                          "params": {"to": "{{trigger.email}}", "subject": "Hi", "body": "{{steps.s1.text}}", "kind": "MARKETING"}}]}
        with patch("backend.src.ai.llm.chat_json", return_value=raw), patch("backend.src.ai.llm.model_name", return_value="test-model"):
            out = self.post("/api/workflows/ai-draft", prompt="welcome new leads by email").get_json()
        self.assertEqual((out["by"], out["name"]), ("test-model", "Welcome flow"))
        d = out["definition"]
        self.assertEqual([s.get("action") for s in d["steps"]], ["ai.generate_text", "email.send"])   # the made-up action was dropped
        self.assertEqual(d["steps"][1]["params"]["kind"], "marketing")
        self.assertNotIn("bogus", d["steps"][0]["params"])

    def test_a_bad_model_answer_is_retried_once_then_falls_back(self):
        bad = {"trigger": {"type": "event", "event": "contact.created", "filters": []},
               "steps": [{"type": "action", "action": "email.send", "params": {"to": "{{steps.nope.x}}", "subject": "s", "body": "b"}}]}
        with patch("backend.src.ai.llm.chat_json", return_value=bad) as m:
            out = self.post("/api/workflows/ai-draft", prompt="When a new lead is added, send an email").get_json()
        self.assertEqual((m.call_count, out["by"]), (2, "built-in rules"))
        with patch("backend.src.ai.llm.chat_json", side_effect=OllamaUnavailable("down")) as m:
            self.assertEqual(self.post("/api/workflows/ai-draft", prompt="Every day notify the team").get_json()["by"], "built-in rules")
        self.assertEqual(m.call_count, 1)

    def test_the_draft_can_be_saved_as_a_draft_workflow(self):
        d = self.post("/api/workflows/ai-draft", prompt=self.PROMPTS[1]).get_json()
        r = self.post("/api/workflows/", name=d["name"], description=d["description"], definition=d["definition"])
        self.assertEqual((r.status_code, r.get_json()["status"], r.get_json()["kind"]), (201, "Draft", "automation"))
        self.assertEqual(self.post("/api/workflows/", name="x", definition={"trigger": {"type": "manual"}, "steps": [act("a", "nope")]}).status_code, 400)


class RunsAndNotifications(Base):
    def test_the_global_log_filters_and_details_include_payload_and_outputs(self):
        ok, bad = self.make(name="Good"), self.make(steps=[act("w", "ai.generate_text", {"prompt": "x"})], settings={"retry": {"max": 0, "backoffMinutes": 1}, "notifyOnFailure": {"inApp": True, "email": ""}}, name="Bad")
        self.run_it(ok, {"a": 1})
        self.run_it(bad)
        r = self.get("/api/workflows/runs")
        self.assertEqual((len(r["runs"]), r["counts"]), (2, {"completed": 1, "failed": 1}))
        self.assertEqual([x["workflowName"] for x in self.get("/api/workflows/runs?status=failed")["runs"]], ["Bad"])
        self.assertEqual(len(self.runs(ok)), 1)
        self.assertEqual(self.get("/api/workflows/runs/9999"), {"error": "Run not found"})
        failed = self.get("/api/workflows/runs?status=failed")["runs"][0]
        self.assertTrue(failed["error"])

    def test_notifications_can_be_marked_read(self):
        self.run_it(self.make(steps=[notify_step("a", "One"), notify_step("b", "Two")]))
        n = self.get("/api/notifications/")
        self.assertEqual((n["unread"], [x["title"] for x in n["notifications"]]), (2, ["Two", "One"]))
        self.post(f"/api/notifications/{n['notifications'][0]['id']}/read")
        self.assertEqual(self.get("/api/notifications/")["unread"], 1)
        self.post("/api/notifications/read-all")
        self.assertEqual(self.get("/api/notifications/")["unread"], 0)
        self.assertEqual(self.post("/api/notifications/999/read").status_code, 404)

    def test_runs_leave_an_audit_trail(self):
        self.run_it(self.make())
        actions = [e["action"] for e in self.get("/api/audit/?q=Test automation")["events"]]
        self.assertIn("Automation started", actions)
        self.assertIn("Automation completed", actions)


if __name__ == "__main__":
    unittest.main()
