"""AI layer: chat agent, knowledge answers, model-written drafts, planner retry.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from backend.app import create_app
from backend.src.ai.ollama import OllamaBadOutput, OllamaUnavailable
from backend.src.ai.planner import make_plan, validate_plan

GOOD_PLAN = {"title": "Greeting", "agent": "Sales Agent", "summary": "",
             "steps": [{"name": "Say hi", "detail": "", "tool": "respond", "args": {"message": "Hi there"}}]}


def make_app(tmp):
    return create_app({"DATABASE_PATH": os.path.join(tmp, "t.db"), "OLLAMA_HOST": "http://127.0.0.1:9",
                       "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "SEED_DEMO_DATA": True, "OLLAMA_WARMUP": False})


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = make_app(self.dir.name)
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def run_task(self, text, until=("Completed", "Failed", "Awaiting approval")):
        tid = self.c.post("/api/tasks/", json={"text": text}).get_json()["id"]
        end = time.time() + 10
        while time.time() < end:
            t = self.c.get(f"/api/tasks/{tid}").get_json()
            if t["status"] in until:
                return t
            time.sleep(0.05)
        self.fail(f"stuck at {t['status']}")


class ChatAgent(Base):
    def test_greeting_goes_to_nexus_agent_without_boilerplate(self):
        t = self.run_task("Hi")
        self.assertEqual((t["status"], t["agent"]), ("Completed", "Nexus Agent"))
        self.assertEqual([m["role"] for m in t["messages"]], ["user", "agent"])      # no "I've assigned this..." preamble
        self.assertNotIn("Sensitive actions", t["messages"][-1]["content"])
        self.assertTrue(t["messages"][-1]["content"].startswith("Hello!"))

    def test_policy_question_is_answered_from_knowledge_base(self):
        t = self.run_task("What is our refund limit?")                                # model offline -> keyword fallback
        self.assertEqual(t["agent"], "Nexus Agent")
        self.assertIn("Refund & returns policy", t["output"])
        self.assertIn("₹1,000", t["output"])

    def test_question_is_answered_by_model_when_available(self):
        with patch("backend.src.ai.llm.chat_text", return_value="Refunds above ₹1,000 need manager approval."):
            t = self.run_task("What is our refund limit?")
        self.assertEqual(t["output"], "Refunds above ₹1,000 need manager approval.")

    def test_chat_tasks_do_not_inflate_agent_stats_or_appear_as_agents(self):
        self.run_task("Hello")
        names = [a["name"] for a in self.c.get("/api/agents/").get_json()["agents"]]
        self.assertNotIn("Nexus Agent", names)
        self.assertEqual(self.c.get("/api/audit/?agent=Nexus Agent&category=data").status_code, 200)

    def test_chat_only_plan_is_reassigned_to_nexus_agent(self):
        self.assertEqual(validate_plan(GOOD_PLAN, "hi")["agent"], "Nexus Agent")


class EmailDrafts(Base):
    TEMPLATE = {"subject": "Next steps for {company}",
                "body": "Hi {first_name}, {stage_line} Could we talk this week about {company}?\n\nThe Nexus team"}

    def test_model_written_template_is_personalized_per_lead(self):
        with patch("backend.src.ai.llm.chat_json", return_value=self.TEMPLATE):
            t = self.run_task("Send follow-up emails to last week's leads")
        self.assertEqual(t["status"], "Awaiting approval")
        draft_step = [s for s in t["steps"] if s["name"] == "Drafting follow-up emails"][0]
        self.assertIn("written by", draft_step["detail"])
        approval = [a for a in self.c.get("/api/approvals/?status=pending").get_json()["approvals"] if a["taskId"] == t["id"]][0]
        self.assertIn("Sample to Priya Nair", approval["context"])                    # reviewer sees a real draft
        self.assertIn("Hi Priya", approval["context"])
        self.assertIn("Juniper Labs", approval["context"])
        self.assertNotIn("{", approval["context"])                                    # every placeholder was filled

    def test_bad_template_falls_back_to_builtin(self):
        with patch("backend.src.ai.llm.chat_json", return_value={"subject": "x", "body": "no placeholders here"}):
            t = self.run_task("Send follow-up emails to last week's leads")
        draft_step = [s for s in t["steps"] if s["name"] == "Drafting follow-up emails"][0]
        self.assertIn("built-in template", draft_step["detail"])


class PlannerReliability(Base):
    def test_retries_once_on_bad_output_then_succeeds(self):
        calls = []

        def flaky(messages, schema):
            calls.append(messages)
            if len(calls) == 1:
                raise OllamaBadOutput("bad json")
            return GOOD_PLAN

        with patch("backend.src.ai.llm.chat_json", side_effect=flaky):
            plan, source = make_plan("hi")
        self.assertEqual(len(calls), 2)
        self.assertIn("not usable", calls[1][-1]["content"])                          # the retry explains what was wrong
        self.assertIn("after retry", source)
        self.assertEqual(plan["agent"], "Nexus Agent")

    def test_unreachable_model_skips_retry_and_uses_fallback(self):
        with patch("backend.src.ai.llm.chat_json", side_effect=OllamaUnavailable("down")) as m:
            plan, source = make_plan("Refund invoice INV-2071")
        self.assertEqual(m.call_count, 1)
        self.assertIn("rule-based fallback", source)
        self.assertEqual(plan["agent"], "Finance Agent")

    def test_two_bad_replies_fall_back(self):
        with patch("backend.src.ai.llm.chat_json", side_effect=OllamaBadOutput("nope")) as m:
            plan, source = make_plan("Schedule a team meeting")
        self.assertEqual(m.call_count, 2)
        self.assertEqual(plan["agent"], "Scheduling Agent")


if __name__ == "__main__":
    unittest.main()
