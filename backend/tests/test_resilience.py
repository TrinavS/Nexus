"""The Command Center keeps working when the model or the database misbehaves.

Covers: the rule-based reading of "add X as a lead", the fast path that skips the model for it, Gemini retry / model fallback /
pause, JSON error answers instead of bare 500s, and recovery of tasks a restart left half-done.

Run:  venv/bin/python -m unittest backend.tests.test_resilience
"""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from backend.app import create_app
from backend.src import cache
from backend.src.ai import agent, gemini, llm, planner
from backend.tests import dbhelp


class AddLeadParsing(unittest.TestCase):
    def args(self, text):
        step = planner.fallback_plan(text)["steps"][0]
        return step["tool"], step["args"]

    def test_name_before_the_word_lead(self):
        self.assertEqual(self.args("add Ravi Kumar from Zenith Tools as a CRM lead"), ("create_contact", {"name": "Ravi Kumar", "company": "Zenith Tools"}))

    def test_a_lead_needs_only_a_name(self):
        self.assertEqual(self.args("Add XYZ as CRM lead"), ("create_contact", {"name": "XYZ"}))

    def test_named_form_and_details(self):
        tool, args = self.args("add a lead named Jane Doe at Acme Corp jane@acme.example")
        self.assertEqual((tool, args["name"], args["company"], args["email"]), ("create_contact", "Jane Doe", "Acme Corp", "jane@acme.example"))

    def test_to_the_crm_wording(self):
        tool, args = self.args("Add Priya Shah at Acme Labs to the CRM, email priya@acme.test")
        self.assertEqual((tool, args["name"], args["company"]), ("create_contact", "Priya Shah", "Acme Labs"))

    def test_no_name_means_ask(self):
        self.assertEqual(self.args("add CRM lead"), ("create_contact", {}))

    def test_company_is_not_required_by_the_agent(self):
        self.assertEqual(agent._REQUIRED["create_contact"], ("name",))

    def test_fast_path_only_for_plain_requests(self):
        self.assertIsNotNone(planner._quick_plan("add Ravi Kumar from Zenith Tools as a CRM lead"))
        self.assertIsNone(planner._quick_plan("add Jane Doe as a lead and send her an invoice for ₹500"))
        self.assertIsNone(planner._quick_plan("How many leads do we have?"))

    def test_fast_path_skips_the_model(self):
        with mock.patch.object(llm, "chat_json", side_effect=AssertionError("the model must not be called")):
            plan, source = planner.make_plan("Add XYZ as CRM lead")
        self.assertEqual(plan["steps"][0]["args"], {"name": "XYZ"})
        self.assertIn("fast path", source)


class GeminiResilience(unittest.TestCase):
    def setUp(self):
        self._saved = dict(llm._cfg), dict(llm._down)
        llm._cfg.update(provider="gemini", api_key="k", model="main", fallbacks=["backup"], timeout=120, budget=25, used=None)
        llm._down["until"] = 0.0
        patcher = mock.patch("backend.src.ai.llm.time.sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        llm._cfg.clear(); llm._cfg.update(self._saved[0])
        llm._down.clear(); llm._down.update(self._saved[1])

    def test_busy_model_is_retried_then_replaced(self):
        calls = []

        def fake(key, model, messages, schema, timeout):
            calls.append(model)
            if model == "main":
                raise gemini.GeminiUnavailable("busy")
            return {"ok": True}

        with mock.patch.object(gemini, "chat_json", fake):
            self.assertEqual(llm.chat_json([], {}), {"ok": True})
        self.assertEqual(calls, ["main", "main", "backup"])
        self.assertEqual(llm.model_name(), "backup")

    def test_after_total_failure_gemini_is_skipped_for_a_while(self):
        with mock.patch.object(gemini, "chat_json", side_effect=gemini.GeminiUnavailable("down")) as call:
            with self.assertRaises(gemini.GeminiUnavailable):
                llm.chat_json([], {})
            used = call.call_count
            with self.assertRaises(gemini.GeminiUnavailable):
                llm.chat_json([], {})
            self.assertEqual(call.call_count, used)      # the second request did not even try

    def test_a_rejected_key_is_not_retried(self):
        with mock.patch.object(gemini, "chat_json", side_effect=gemini.GeminiAuthenticationError("bad key")) as call:
            with self.assertRaises(gemini.GeminiAuthenticationError):
                llm.chat_json([], {})
        self.assertEqual(call.call_count, 1)

    def test_planner_falls_back_to_rules_when_gemini_is_down(self):
        with mock.patch.object(gemini, "chat_json", side_effect=gemini.GeminiUnavailable("down")):
            plan, source = planner.make_plan("How many contacts are in Qualified?")
        self.assertEqual(plan["steps"][0]["tool"], "query_crm")
        self.assertIn("rule-based fallback", source)


class ServerBehaviour(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, "AI_PROVIDER": "ollama", "OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1,
                               "STEP_DELAY": 0, "BILLING_ENFORCE": False, "AUTH_REQUIRED": False, "WORKFLOW_SCHEDULER": False})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def test_unexpected_errors_answer_in_json(self):
        @self.app.get("/api/_boom")
        def boom():
            raise RuntimeError("secret internals")

        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        res = self.c.get("/api/_boom")
        self.assertEqual(res.status_code, 500)
        self.assertIn("Something went wrong", res.get_json()["error"])
        self.assertNotIn("secret internals", json.dumps(res.get_json()))     # the cause goes to the log, not to the browser

    def test_a_database_blip_is_a_503_with_a_plain_message(self):
        class OperationalError(Exception):
            pass

        @self.app.get("/api/_blip")
        def blip():
            raise OperationalError("connection reset")

        self.app.config["PROPAGATE_EXCEPTIONS"] = False
        res = self.c.get("/api/_blip")
        self.assertEqual(res.status_code, 503)
        self.assertIn("try again", res.get_json()["error"])

    def test_clearing_the_cache_bumps_its_generation(self):
        before = cache._generation
        cache.clear()
        self.assertEqual(cache._generation, before + 1)

    def test_restart_leaves_no_task_spinning(self):
        db = dbhelp.connect(self.path)
        plan = json.dumps({"agent": "Nexus Agent", "title": "t", "steps": [{"name": "s", "detail": "", "tool": "respond", "args": {}}]})
        db.execute("INSERT INTO tasks (id, name, agent_id, created_by, status, started_at, updated_at, request, plan_json) VALUES (?,?,?,?,?,?,?,?,?)",
                   ("NXS-9001", "half done", None, "tester", "In Progress", "2020-01-01T00:00:00", "2020-01-01T00:00:00", "half done", plan))
        db.commit()
        db.close()
        agent.recover_orphans(self.app, "2026-01-01T00:00:00")
        db = dbhelp.connect(self.path)
        row = db.execute("SELECT status FROM tasks WHERE id = 'NXS-9001'").fetchone()
        db.close()
        self.assertEqual(row[0], "Failed")

    def test_tasks_started_after_boot_are_left_alone(self):
        db = dbhelp.connect(self.path)
        db.execute("INSERT INTO tasks (id, name, agent_id, created_by, status, started_at, updated_at, request, plan_json) VALUES (?,?,?,?,?,?,?,?,?)",
                   ("NXS-9002", "running now", None, "tester", "In Progress", "2099-01-01T00:00:00", "2099-01-01T00:00:00", "x", None))
        db.commit()
        db.close()
        agent.recover_orphans(self.app, "2026-01-01T00:00:00")
        time.sleep(0.2)
        db = dbhelp.connect(self.path)
        row = db.execute("SELECT status FROM tasks WHERE id = 'NXS-9002'").fetchone()
        db.close()
        self.assertEqual(row[0], "In Progress")


if __name__ == "__main__":
    unittest.main()
