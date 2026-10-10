"""SaaS billing: plans, trials, proration, renewals, failed payments, limits.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from backend.app import create_app
from backend.src import billing
from backend.src.db import get_db

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False, "BILLING_ENFORCE": True}


class BillingBase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def state(self):
        return self.c.get("/api/billing").get_json()

    def post(self, url, **body):
        return self.c.post(url, json=body)

    def card(self, card_id="visa_ok"):
        r = self.post("/api/billing/payment-method", cardId=card_id)
        self.assertEqual(r.status_code, 200)
        return r.get_json()

    def subscribe(self, plan, interval="month"):
        return self.post("/api/billing/subscribe", plan=plan, interval=interval)

    def renew(self):
        return self.post("/api/billing/simulate/renewal").get_json()["billing"]

    def invoices(self):
        return self.c.get("/api/billing/invoices").get_json()["invoices"]

    def db(self, sql, *args):
        with self.app.app_context():
            db = get_db()
            db.execute(sql, args)
            db.commit()


class Plans(BillingBase):
    def test_defaults_and_catalog(self):
        s = self.state()
        self.assertEqual((s["plan"], s["status"], s["interval"], s["paymentMethod"], s["upcoming"]), ("free", "active", "month", None, None))
        self.assertEqual(s["usage"]["tasks"]["limit"], 50)
        plans = self.c.get("/api/billing/plans").get_json()
        self.assertEqual([p["id"] for p in plans["plans"]], ["free", "pro", "business"])
        pro = plans["plans"][1]
        self.assertEqual((pro["price"]["month"], pro["price"]["year"]), (4900, 49000))        # the yearly price is 10 months
        self.assertIsNone(plans["plans"][2]["limits"]["workflows"])                           # unlimited
        self.assertEqual(len(self.c.get("/api/billing/test-cards").get_json()["cards"]), 4)

    def test_card_numbers_are_never_accepted_or_stored(self):
        self.assertEqual(self.post("/api/billing/payment-method", cardId="4242424242424242").status_code, 400)
        self.card()
        with self.app.app_context():
            raw = get_db().execute("SELECT payment_method FROM subscription").fetchone()[0]
        self.assertEqual(sorted(__import__("json").loads(raw)), ["brand", "cardId", "exp", "last4"])

    def test_validation(self):
        self.assertEqual(self.subscribe("gold").status_code, 400)
        self.assertEqual(self.subscribe("pro", "week").status_code, 400)
        r = self.subscribe("free")                       # already free
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "You're already on this plan."))


class Subscriptions(BillingBase):
    def test_upgrading_needs_a_card(self):
        r = self.subscribe("pro")
        self.assertEqual(r.status_code, 402)
        self.assertIn("payment method", r.get_json()["error"])
        self.assertEqual(self.state()["plan"], "free")
        preview = self.post("/api/billing/preview", plan="pro", interval="month").get_json()
        self.assertEqual((preview["kind"], preview["amount"], preview["needsCard"]), ("trial", 0, True))

    def test_first_upgrade_is_a_free_trial_then_renews(self):
        self.card()
        r = self.subscribe("pro")
        self.assertEqual(r.status_code, 200)
        self.assertIn("14-day free trial", r.get_json()["message"])
        s = self.state()
        self.assertEqual((s["plan"], s["status"], s["trialUsed"]), ("pro", "trialing", True))
        self.assertEqual(self.invoices(), [])                                                  # nothing charged yet
        self.assertEqual((s["upcoming"]["amountCents"], s["daysLeft"]), (4900, 13))

        s = self.renew()                                                                       # the trial ends
        self.assertEqual((s["status"], s["plan"]), ("active", "pro"))
        inv = self.invoices()
        self.assertEqual((len(inv), inv[0]["amountCents"], inv[0]["status"]), (1, 4900, "paid"))
        self.assertTrue(inv[0]["number"].startswith("NXB-"))

    def test_second_time_is_charged_immediately(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        r = self.subscribe("pro")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([(i["amountCents"], i["status"]) for i in self.invoices()], [(4900, "paid")])
        self.assertEqual(self.state()["status"], "active")

    def test_mid_period_upgrade_is_prorated(self):
        self.card()
        self.subscribe("pro")
        self.renew()                                                                           # now a paid, active Pro period
        r = self.subscribe("business")
        amount = self.invoices()[0]["amountCents"]
        self.assertEqual(r.status_code, 200)
        self.assertTrue(14990 <= amount <= 15000, amount)                                      # (19900 - 4900) for the whole remaining period
        self.assertEqual(self.state()["plan"], "business")
        self.assertEqual(self.invoices()[0]["number"].split("-")[-1], "0002")

    def test_switching_to_yearly_credits_unused_time_and_restarts_the_cycle(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("pro")                                                                  # charged 4900
        r = self.subscribe("pro", "year")
        self.assertEqual(r.status_code, 200)
        inv = self.invoices()[0]
        self.assertTrue(44090 <= inv["amountCents"] <= 44100, inv["amountCents"])              # 49000 - ~4900 unused
        s = self.state()
        self.assertEqual((s["interval"], s["upcoming"]["amountCents"]), ("year", 49000))
        detail = self.c.get(f"/api/billing/invoices/{inv['number']}").get_json()
        self.assertEqual([line["amountCents"] < 0 for line in detail["lines"]], [True, False])

    def test_downgrade_is_scheduled_and_applied_at_renewal(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("business")
        r = self.subscribe("pro")
        self.assertIn("You keep your current plan", r.get_json()["message"])
        s = self.state()
        self.assertEqual((s["plan"], s["pending"]["plan"]), ("business", "pro"))
        self.assertEqual(len(self.invoices()), 1)                                              # no refund, no new charge
        s = self.renew()
        self.assertEqual((s["plan"], s["pending"]), ("pro", None))
        self.assertEqual(self.invoices()[0]["amountCents"], 4900)

    def test_cancel_resume_and_ending_on_free(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("pro")
        r = self.subscribe("free")
        self.assertIn("move to Free", r.get_json()["message"])
        self.assertTrue(self.state()["cancelAtPeriodEnd"])
        self.assertEqual(self.post("/api/billing/resume").status_code, 200)                   # changed my mind
        self.assertFalse(self.state()["cancelAtPeriodEnd"])
        self.subscribe("free")
        count = len(self.invoices())
        s = self.renew()
        self.assertEqual((s["plan"], s["status"], s["upcoming"], s["cancelAtPeriodEnd"]), ("free", "active", None, False))
        self.assertEqual(len(self.invoices()), count)                                          # ending costs nothing

    def test_lazy_renewal_catches_up_after_a_long_gap(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("pro")
        self.db("UPDATE subscription SET period_end = ?", (datetime.now() - timedelta(days=65)).isoformat(timespec="seconds"))
        s = self.state()                                                                       # nobody was watching for 65 days
        self.assertEqual(s["status"], "active")
        self.assertEqual(len(self.invoices()), 1 + 3)                                          # signup + three missed months
        self.assertGreater(s["daysLeft"], 20)

    def test_free_plan_rolls_over_without_invoices(self):
        self.db("UPDATE subscription SET period_end = ?", (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"))
        self.assertGreater(self.state()["daysLeft"], 25)
        self.assertEqual(self.invoices(), [])


class FailedPayments(BillingBase):
    def test_declined_renewal_goes_past_due_and_recovers_with_a_new_card(self):
        self.card("declined")
        self.subscribe("pro")                                                                  # a trial does not charge
        s = self.renew()                                                                       # first real charge fails
        self.assertEqual((s["status"], s["failedInvoices"]), ("past_due", 1))
        self.assertIsNotNone(s["graceEnds"])
        inv = self.invoices()[0]
        self.assertEqual((inv["status"], inv["failureReason"]), ("failed", "Your card was declined."))

        r = self.card("visa_ok")                                                               # fixing the card retries automatically
        self.assertIn("1 outstanding invoice paid", r["message"])
        s = self.state()
        self.assertEqual((s["status"], s["failedInvoices"], s["graceEnds"]), ("active", 0, None))
        self.assertEqual(self.invoices()[0]["status"], "paid")

    def test_retry_with_the_same_bad_card_fails_again(self):
        self.card("insufficient")
        self.subscribe("pro")
        self.renew()
        r = self.post("/api/billing/retry-payment")
        self.assertEqual(r.status_code, 402)
        self.assertIn("insufficient funds", r.get_json()["error"])
        self.assertEqual(self.state()["status"], "past_due")

    def test_a_failed_upgrade_charge_changes_nothing(self):
        self.card("visa_ok")
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("pro")
        self.card("declined")
        r = self.subscribe("business")
        self.assertEqual(r.status_code, 402)
        self.assertIn("Your plan was not changed", r.get_json()["error"])
        self.assertEqual(self.state()["plan"], "pro")
        self.assertEqual(len(self.invoices()), 1)

    def test_grace_period_then_free_limits_apply(self):
        self.card("declined")
        self.subscribe("pro")
        self.renew()
        self.assertEqual(self.state()["usage"]["tasks"]["limit"], 1000)                        # still within the grace period
        self.db("UPDATE subscription SET past_due_since = ?", (datetime.now() - timedelta(days=8)).isoformat(timespec="seconds"))
        s = self.state()
        self.assertEqual((s["plan"], s["effectivePlan"], s["usage"]["tasks"]["limit"]), ("pro", "free", 50))


class Limits(BillingBase):
    def new_task(self, text="Hello"):
        return self.post("/api/tasks/", text=text)

    def test_task_limit_blocks_with_a_clear_message(self):
        with patch.dict(billing.PLANS["free"]["limits"], {"tasks": 2}):
            self.assertEqual(self.new_task().status_code, 201)
            self.assertEqual(self.new_task().status_code, 201)
            r = self.new_task()
            self.assertEqual(r.status_code, 402)
            msg = r.get_json()["error"]
            self.assertIn("all 2 tasks on the Free plan", msg)
            self.assertIn("Billing page", msg)
            self.assertEqual(self.state()["usage"]["tasks"], {"used": 2, "limit": 2})
            self.assertEqual(self.post("/api/workflows/WF-1/runs", company="X", message="y").status_code, 402)   # runs count as tasks

    def test_upgrading_lifts_the_limit_and_a_new_period_resets_usage(self):
        with patch.dict(billing.PLANS["free"]["limits"], {"tasks": 1}):
            self.new_task()
            self.assertEqual(self.new_task().status_code, 402)
            self.card()
            self.subscribe("pro")
            self.assertEqual(self.new_task().status_code, 201)
            time.sleep(1.1)                                                                    # period boundaries are whole seconds
            self.renew()
            self.assertEqual(self.state()["usage"]["tasks"]["used"], 0)

    def test_workflow_and_contact_limits(self):
        with patch.dict(billing.PLANS["free"]["limits"], {"workflows": 2, "contacts": 12}):
            self.assertEqual(self.post("/api/workflows/", template="blank").status_code, 201)     # WF-1 exists: this is the 2nd
            r = self.post("/api/workflows/", template="blank")
            self.assertEqual(r.status_code, 402)
            self.assertIn("2 workflows", r.get_json()["error"])
            self.assertEqual(self.post("/api/workflows/WF-1/duplicate").status_code, 402)
            r = self.post("/api/crm/contacts", name="A", company="B")                            # 12 sample contacts = at the limit
            self.assertEqual(r.status_code, 402)
            self.assertIn("12 contacts", r.get_json()["error"])
            self.c.delete("/api/crm/sample")
            self.assertEqual(self.post("/api/crm/contacts", name="A", company="B").status_code, 201)

    def test_unlimited_plans_have_no_cap(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("business")
        u = self.state()["usage"]
        self.assertIsNone(u["workflows"]["limit"])
        for _ in range(3):
            self.assertEqual(self.post("/api/workflows/", template="blank").status_code, 201)

    def test_limits_can_be_switched_off(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "off.db"), **CFG, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000})
        c = app.test_client()
        with patch.dict(billing.PLANS["free"]["limits"], {"workflows": 1}):
            self.assertEqual(c.post("/api/workflows/", json={"template": "blank"}).status_code, 201)


class Extras(BillingBase):
    def test_everything_is_audited(self):
        self.card()
        self.subscribe("pro")
        actions = [e["action"] for e in self.c.get("/api/audit/?q=Billing").get_json()["events"]]
        self.assertIn("Plan changed", actions)
        self.assertIn("Payment method updated", actions)

    def test_invoice_detail_and_404(self):
        self.card()
        self.db("UPDATE subscription SET trial_used = 1")
        self.subscribe("pro")
        n = self.invoices()[0]["number"]
        d = self.c.get(f"/api/billing/invoices/{n}").get_json()
        self.assertEqual((d["status"], d["plan"], d["lines"][0]["amountCents"]), ("paid", "Pro", 4900))
        self.assertEqual(self.c.get("/api/billing/invoices/NXB-0000").status_code, 404)

    def test_the_test_clock_can_be_disabled(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "nosim.db"), **CFG, "BILLING_SIMULATE": False})
        self.assertEqual(app.test_client().post("/api/billing/simulate/renewal").status_code, 404)


if __name__ == "__main__":
    unittest.main()
