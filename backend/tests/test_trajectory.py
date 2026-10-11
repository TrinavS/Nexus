"""Revenue & lead-pipeline trajectory.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from backend.app import create_app
from backend.tests import dbhelp

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False,
       "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "OLLAMA_WARMUP": False}


def month_start(back=0):
    d = datetime.now().replace(day=1, hour=12, minute=0, second=0, microsecond=0)
    for _ in range(back):
        d = (d - timedelta(days=1)).replace(day=1)
    return d


def iso(d):
    return d.isoformat(timespec="seconds")


class Trajectory(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()
        self.sql("DELETE FROM stage_history")            # start from an empty workspace, not the sample data
        self.sql("DELETE FROM contacts")
        self.sql("DELETE FROM orders")
        self.sql("DELETE FROM customer_invoices")

    def tearDown(self):
        self.dir.cleanup()

    def sql(self, query, *args):
        db = dbhelp.connect(self.path)
        try:
            cur = db.execute(query, args)
            db.commit()
            return cur.lastrowid
        finally:
            db.close()

    def get(self, months=6):
        r = self.c.get(f"/api/analytics/trajectory?months={months}")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def invoice(self, back, rupees, status="issued"):
        n = self.sql("SELECT COUNT(*) FROM customer_invoices") or 0
        self.sql("INSERT INTO customer_invoices (number, customer, amount_cents, status, created_by, created_at) VALUES (?,?,?,?,?,?)",
                 f"INV-T{back}-{rupees}-{status}", "Acme", rupees * 100, status, "t", iso(month_start(back) + timedelta(days=3)))

    def order(self, back, price, qty=1, payment="Paid"):
        oid = self.sql("INSERT INTO orders (number, customer, payment, created_at) VALUES (?,?,?,?)", f"NS-T{back}-{price}-{payment}", "Bo", payment, iso(month_start(back) + timedelta(days=5)))
        self.sql("INSERT INTO order_items (order_id, sku, qty, price) VALUES (?,?,?,?)", oid, "SKU", qty, price)

    def contact(self, stage, price, created_back=5, name="X"):
        cid = self.sql("INSERT INTO contacts (name, company, stage, annual_price, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                       name, name + " Co", stage, price, iso(month_start(created_back)), iso(month_start(created_back)))
        return cid

    def history(self, cid, from_stage, to_stage, back, day=2):
        self.sql("INSERT INTO stage_history (contact_id, from_stage, to_stage, at, by) VALUES (?,?,?,?,?)", cid, from_stage, to_stage, iso(month_start(back) + timedelta(days=day)), "t")

    def test_shape_and_validation(self):
        d = self.get(6)
        self.assertEqual((len(d["history"]), len(d["outlook"])), (6, 3))
        self.assertEqual(len(self.get(3)["history"]), 3)
        self.assertTrue(d["history"][-1]["partial"])
        self.assertFalse(any(r["partial"] for r in d["history"][:-1]))
        self.assertEqual([o["days"] for o in d["outlook"]], [30, 60, 90])
        self.assertEqual(d["outlook"][1]["label"], "Days 31–60")
        for bad in ("2", "12", "x"):
            self.assertEqual(self.c.get(f"/api/analytics/trajectory?months={bad}").status_code, 400)

    def test_empty_workspace_is_honest_not_flat_fiction(self):
        d = self.get()
        self.assertEqual(sum(r["revenue"] for r in d["history"]), 0)
        self.assertEqual([r["pipelineValue"] for r in d["history"]], [0] * 6)
        self.assertIn("No revenue has been recorded", d["summary"][0])
        self.assertEqual([o["expected"] for o in d["outlook"]], [0, 0, 0])

    def test_revenue_adds_issued_invoices_and_paid_orders_by_month(self):
        self.invoice(1, 1000)
        self.invoice(1, 500, status="refunded")        # refunded: not revenue
        self.order(1, 40, qty=3)                       # 120 paid
        self.order(1, 999, payment="Refunded")         # refunded: not revenue
        self.order(1, 77, payment="Pending")           # not paid yet
        self.invoice(2, 200)
        d = self.get()
        last, prev = d["history"][-2], d["history"][-3]
        self.assertEqual((last["invoices"], last["orders"], last["revenue"]), (1000, 120, 1120))
        self.assertEqual(prev["revenue"], 200)
        self.assertEqual(d["history"][-1]["revenue"], 0)
        self.assertIn("up 460%", d["summary"][0])      # 1,120 vs 200
        self.assertIn("₹1,120", d["summary"][0])

    def test_months_outside_the_window_are_left_out(self):
        self.invoice(5, 900)
        self.assertEqual(self.get(3)["history"][0]["revenue"], 0)
        self.assertEqual(self.get(6)["history"][0]["revenue"], 900)

    def test_past_pipeline_is_rebuilt_from_stage_history(self):
        a = self.contact("Customer", 4000, name="A")        # entered 3 months ago as New lead, then Proposal, won last month
        self.history(a, None, "New lead", 3)
        self.history(a, "New lead", "Proposal sent", 2)
        self.history(a, "Proposal sent", "Customer", 1)
        b = self.contact("Negotiation", 1000, created_back=1, name="B")
        self.history(b, None, "New lead", 1)
        self.history(b, "New lead", "Negotiation", 0, day=1)
        h = self.get()["history"]
        by_label = {r["label"][:3]: r for r in h}
        m3, m2, m1, m0 = h[-4], h[-3], h[-2], h[-1]
        self.assertEqual((m3["pipelineCount"], m3["pipelineValue"]), (1, 4000))     # A open, as a new lead
        self.assertEqual((m2["pipelineCount"], m2["pipelineValue"], m2["pipelineWeighted"]), (1, 4000, 2000))   # in Proposal sent (50%)
        self.assertEqual((m1["pipelineCount"], m1["pipelineValue"]), (1, 1000))     # A is a customer now; B has joined
        self.assertEqual((m0["pipelineCount"], m0["pipelineValue"], m0["pipelineWeighted"]), (1, 1000, 700))   # B in Negotiation (70%)
        self.assertEqual((m3["newLeads"], m1["newLeads"], m1["won"], m0["won"]), (1, 1, 1, 0))
        self.assertEqual(by_label[h[0]["label"][:3]]["pipelineValue"], 0)           # before anyone existed

    def test_the_latest_point_matches_the_crm_not_the_history(self):
        cid = self.contact("Qualified", 2500, created_back=2)
        self.history(cid, None, "New lead", 2)               # history is stale: the row's stage was changed without a record
        self.assertEqual(self.get()["history"][-1]["pipelineValue"], 2500)

    def test_a_contact_without_history_counts_from_when_it_was_created(self):
        self.contact("Qualified", 1500, created_back=2)
        h = self.get()["history"]
        self.assertEqual([r["pipelineValue"] for r in h[-4:]], [0, 1500, 1500, 1500])
        self.contact("Lost", 9000, created_back=2, name="L")
        self.assertEqual(self.get()["history"][-1]["pipelineValue"], 1500)          # closed stages are not pipeline

    def test_unpriced_leads_count_but_add_no_value(self):
        self.sql("INSERT INTO contacts (name, company, stage, created_at, updated_at) VALUES ('U','U Co','New lead',?,?)", iso(month_start(1)), iso(month_start(1)))
        now = self.get()["history"][-1]
        self.assertEqual((now["pipelineCount"], now["pipelineValue"]), (1, 0))

    def test_the_outlook_matches_the_sales_forecast_and_splits_into_parts(self):
        self.contact("Negotiation", 6000, name="N")
        self.contact("Proposal sent", 3000, name="P")
        self.invoice(1, 3000)
        d = self.get()
        fc = self.c.get("/api/predictive/forecast?days=90").get_json()["sales"]["buckets"]
        self.assertEqual(sum(o["expected"] for o in d["outlook"]), fc[-1]["expected"])
        self.assertEqual(sum(o["low"] for o in d["outlook"]), fc[-1]["low"])
        for o in d["outlook"]:
            self.assertLessEqual(abs(o["baseline"] + o["fromPipeline"] - o["expected"]), 1)     # rounding only
            self.assertLessEqual(o["low"], o["expected"])
            self.assertLessEqual(o["expected"], o["high"])
        self.assertEqual(sum(o["fromPipeline"] for o in d["outlook"]), fc[-1]["fromPipeline"])
        self.assertTrue(any("depends on open deals" in s for s in d["summary"]))


if __name__ == "__main__":
    unittest.main()
