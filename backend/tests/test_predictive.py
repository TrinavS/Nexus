"""Predictive analytics: lead scoring, churn risk, sales/demand forecasts and anomaly detection.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app
from backend.src import predictive
from backend.src.db import get_db

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0,
       "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False,
       "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "OLLAMA_WARMUP": False}


class PredictBase(unittest.TestCase):
    demo = False

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"),
                               "SEED_DEMO_DATA": self.demo, **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def db(self, sql, *args):
        with self.app.app_context():
            db = get_db()
            db.execute(sql, args)
            db.commit()


class Stats(unittest.TestCase):
    def test_central_tendency(self):
        self.assertEqual(predictive.mean([1, 2, 3, 4]), 2.5)
        self.assertEqual(predictive.median([3, 1, 2]), 2)
        self.assertEqual(predictive.median([4, 1, 3, 2]), 2.5)
        self.assertEqual(predictive.mean([]), 0.0)

    def test_dispersion_and_z(self):
        self.assertEqual(round(predictive.stdev([2, 4, 4, 4, 5, 5, 7, 9]), 2), 2.0)
        self.assertEqual(predictive.mad([1, 1, 2, 2, 4, 6, 9]), 1.0)
        self.assertEqual(predictive.zscore(5, 5, 0), 0.0)

    def test_robust_z_and_fences(self):
        z, centre = predictive.robust_z(100, [1, 2, 3, 4, 5, 100])
        self.assertEqual(centre, 3.5)
        self.assertGreater(z, 5)
        self.assertIsNone(predictive.iqr_bounds([1, 2]))
        lo, hi = predictive.iqr_bounds([1, 2, 3, 4, 5, 6, 7, 8])
        self.assertLess(lo, hi)

    def test_trend_moving_average_and_guards(self):
        slope, intercept = predictive.linear_trend([1, 2, 3, 4])
        self.assertEqual((round(slope, 3), round(intercept, 3)), (1.0, 1.0))
        self.assertEqual(predictive.moving_average([2, 4, 6], 2), [2, 3, 5])
        self.assertEqual(predictive.clamp(5), 1.0)
        self.assertEqual(predictive.safe_div(0, 0), 0.0)


class LeadsAndChurn(PredictBase):
    def test_lead_scores_are_ranked_and_explained(self):
        leads = self.get("/api/predictive/leads")["leads"]
        self.assertEqual(len(leads), 12)
        scores = [l["score"] for l in leads]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertTrue(all(0 <= s <= 100 for s in scores))
        self.assertTrue(all(l["grade"] in ("A", "B", "C") for l in leads))
        self.assertTrue(all(l["drivers"] for l in leads))
        self.assertTrue(all(l["action"] for l in leads))

    def test_priced_negotiation_beats_a_bare_new_lead(self):
        leads = {l["company"]: l for l in self.get("/api/predictive/leads")["leads"]}
        self.assertGreater(leads["Northstar Studio"]["score"], leads["Walker Analytics"]["score"])

    def test_churn_only_covers_priced_accounts(self):
        accounts = self.get("/api/predictive/churn")["accounts"]
        self.assertEqual({a["company"] for a in accounts}, {"Juniper Labs", "Northstar Studio"})
        self.assertTrue(all(a["annualPrice"] > 0 for a in accounts))
        self.assertTrue(all(a["band"] in ("low", "medium", "high") for a in accounts))

    def test_churn_reacts_to_sentiment_and_opt_out(self):
        account = next(a for a in self.get("/api/predictive/churn")["accounts"] if a["company"] == "Juniper Labs")
        cid, before = account["id"], account["risk"]
        self.db("UPDATE contacts SET marketing_opt_out = 1, last_contacted_at = NULL, updated_at = ? WHERE id = ?",
                "2000-01-01T00:00:00", cid)
        self.db("INSERT INTO conversations (channel, handle, customer_name, contact_id, sentiment, status, created_at, updated_at, last_message_at) "
                "VALUES ('email','x@juniper.example','Priya Nair', ?, 'negative','open', ?, ?, ?)",
                cid, "2026-01-01T00:00:00", "2026-01-01T00:00:00", "2026-01-01T00:00:00")
        after = next(a for a in self.get("/api/predictive/churn")["accounts"] if a["id"] == cid)
        self.assertGreater(after["risk"], before)
        self.assertEqual(after["band"], "high")


class Forecast(PredictBase):
    demo = True

    def test_sales_buckets_are_ordered_and_ranged(self):
        sales = self.get("/api/predictive/forecast")["sales"]
        buckets = sales["buckets"]
        self.assertEqual([b["days"] for b in buckets], [30, 60, 90])
        expected = [b["expected"] for b in buckets]
        self.assertEqual(expected, sorted(expected))
        for b in buckets:
            self.assertLessEqual(b["low"], b["expected"])
            self.assertGreaterEqual(b["high"], b["expected"])
        self.assertGreater(sales["weightedPipeline"], 0)

    def test_demand_forecast_covers_every_product(self):
        demand = self.get("/api/predictive/forecast")["demand"]
        self.assertTrue(demand["hasHistory"])
        self.assertEqual(len(demand["products"]), 4)
        self.assertEqual(len(demand["months"]), 3)
        for product in demand["products"]:
            self.assertEqual(len(product["forecast"]), 3)
            self.assertTrue(all(value >= 0 for value in product["forecast"]))
            self.assertIn(product["risk"], ("high", "medium", "low"))
        self.assertGreater(demand["totalForecast"], 0)

    def test_anomalies_flag_the_busy_days(self):
        found = self.get("/api/predictive/anomalies?window=120")["anomalies"]
        self.assertTrue(found)
        self.assertTrue(all(a["severity"] in ("high", "medium") for a in found))
        self.assertTrue(all(a["direction"] in ("spike", "drop") for a in found))
        revenues = [a for a in found if a["metric"] == "Order revenue"]
        self.assertTrue(revenues)
        self.assertTrue(all(a["observed"] > a["expected"] for a in revenues))


class Endpoints(PredictBase):
    def test_overview_shape(self):
        overview = self.get("/api/predictive/overview")
        self.assertEqual(set(overview), {"leads", "churn", "anomalies"})
        self.assertEqual(overview["leads"]["count"], 12)
        self.assertEqual(overview["churn"]["count"], 2)

    def test_bad_query_params_are_rejected(self):
        for url in ("/api/predictive/leads?limit=0", "/api/predictive/leads?limit=999",
                    "/api/predictive/churn?limit=-1", "/api/predictive/anomalies?window=2",
                    "/api/predictive/forecast?days=10", "/api/predictive/forecast?months=99"):
            self.assertEqual(self.c.get(url).status_code, 400, url)

    def test_insights_falls_back_when_the_model_is_unavailable(self):
        result = self.c.post("/api/predictive/insights").get_json()
        self.assertEqual(result["generatedBy"], "Built-in predictive rules")
        self.assertTrue(result["summary"])
        self.assertTrue(1 <= len(result["recommendations"]) <= 4)

    def test_empty_workspace_degrades_gracefully(self):
        self.c.delete("/api/crm/sample")
        self.assertEqual(self.get("/api/predictive/leads")["leads"], [])
        self.assertEqual(self.get("/api/predictive/churn")["accounts"], [])
        self.assertEqual(self.get("/api/predictive/anomalies")["anomalies"], [])
        demand = self.get("/api/predictive/forecast")["demand"]
        self.assertFalse(demand["hasHistory"])
        self.assertEqual(len(demand["products"]), 4)          # the catalog is always present
        self.assertEqual(demand["totalForecast"], 0.0)


if __name__ == "__main__":
    unittest.main()
