"""Orders saved on the server, merged field by field, linked to the CRM. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import copy
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from backend.app import create_app
from backend.src.orders import ORDER_FIELDS, PRODUCT_FIELDS, canon

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False, "BILLING_ENFORCE": False, "WORKFLOW_SCHEDULER": False,
       "WORKFLOW_SYNC": True, "INBOX_AI_AUTO": False}


def day(n=0):
    return (datetime.now() - timedelta(days=n)).strftime("%Y-%m-%d")


def order(number, n=0, payment="Paid", source="Online store", price=48, qty=2, **kw):
    return {"id": number, "customer": "Mira Patel", "email": "mira@example.com", "date": day(n), "status": "New", "payment": payment, "billingSynced": False, "assignee": "",
            "source": source, "campaignId": None, "campaignName": "", "items": [{"sku": "ST-01", "name": "Everyday Tote", "qty": qty, "price": price}], "shipment": None, **kw}


def changes(base, mine, key, fields):
    """What the Orders page sends: only the records that differ, each with the version it started from."""
    b, m = {x[key]: x for x in base}, {x[key]: x for x in mine}
    out = []
    for k in {**b, **m}:
        if k in b and k in m and all(canon(b[k].get(f)) == canon(m[k].get(f)) for f in fields):
            continue
        out.append({"base": b.get(k), "mine": m.get(k)})
    return out


class Client:
    """One person's copy of the page: what they last saw, and what they have edited since."""
    def __init__(self, c):
        self.c = c
        self.pull()

    def pull(self):
        self.base = self.c.get("/api/orders/state").get_json()
        self.mine = copy.deepcopy(self.base)

    def edit(self, number, **fields):
        next(o for o in self.mine["orders"] if o["id"] == number).update(fields)

    def add(self, o):
        self.mine["orders"].insert(0, o)

    def remove(self, number):
        self.mine["orders"] = [o for o in self.mine["orders"] if o["id"] != number]

    def save(self):
        r = self.c.post("/api/orders/sync", json={"orders": changes(self.base["orders"], self.mine["orders"], "id", ORDER_FIELDS),
                                                  "products": changes(self.base["products"], self.mine["products"], "sku", PRODUCT_FIELDS),
                                                  "notifications": self.mine["notifications"], "lastSync": self.mine["lastSync"]})
        assert r.status_code == 200, r.get_data(as_text=True)
        out = r.get_json()
        self.base, self.mine = out["state"], copy.deepcopy(out["state"])
        return out


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def state(self):
        return self.c.get("/api/orders/state").get_json()

    def seed(self, *orders, **extra):
        a = Client(self.c)
        for o in orders:
            a.add(o)
        a.mine.update(extra)
        a.save()

    def order(self, number):
        return next(o for o in self.state()["orders"] if o["id"] == number)

    def contact(self, email):
        return next((c for c in self.c.get("/api/crm/contacts?limit=200").get_json()["contacts"] if c["email"] == email), None)


class Saving(Base):
    def test_a_fresh_workspace_is_empty_and_has_the_product_catalog(self):
        s = self.state()
        self.assertEqual((s["orders"], s["empty"], s["version"]), ([], True, 0))
        self.assertEqual([p["sku"] for p in s["products"]], ["AC-12", "BT-04", "ST-01", "WT-09"])

    def test_orders_round_trip_exactly_as_the_page_sends_them(self):
        shipped = order("NS-3002", 1, shipment={"carrier": "UPS", "tracking": "1Z", "stage": "In transit", "updated": day()}, assignee="Jamie Lee", billingSynced=True, status="Shipped",
                        campaignId=7, campaignName="Spring")
        self.seed(order("NS-3001", 0), shipped, notifications=[{"order": "NS-3002", "customer": "Mira Patel", "type": "Shipment update", "channel": "Email", "time": "Today, 9:42 AM", "status": "Delivered"}],
                  lastSync="Today, 9:40 AM")
        s = self.state()
        self.assertEqual((s["empty"], s["lastSync"]), (False, "Today, 9:40 AM"))
        by = {o["id"]: o for o in s["orders"]}
        self.assertEqual(by["NS-3002"]["shipment"]["tracking"], "1Z")
        self.assertEqual((by["NS-3002"]["assignee"], by["NS-3002"]["billingSynced"], by["NS-3002"]["campaignId"], by["NS-3002"]["campaignName"]), ("Jamie Lee", True, 7, "Spring"))
        self.assertEqual(by["NS-3001"]["items"], [{"sku": "ST-01", "name": "Everyday Tote", "qty": 2, "price": 48.0}])
        self.assertEqual((by["NS-3001"]["date"], by["NS-3001"]["sample"]), (day(), False))
        self.assertEqual(s["notifications"][0]["type"], "Shipment update")

    def test_only_changes_are_sent_and_nothing_else_is_touched(self):
        self.seed(order("NS-1"), order("NS-2"))
        v = self.state()["version"]
        a = Client(self.c)
        self.assertEqual(a.save()["applied"], 0)                                           # nothing changed: nothing written
        self.assertEqual(self.state()["version"], v)
        a.edit("NS-1", status="Delivered")
        self.assertEqual(len(changes(a.base["orders"], a.mine["orders"], "id", ORDER_FIELDS)), 1)
        a.save()
        self.assertEqual((self.order("NS-1")["status"], self.order("NS-2")["status"]), ("Delivered", "New"))

    def test_notifications_do_not_duplicate_and_removals_work(self):
        n = [{"order": "NS-1", "customer": "x", "type": "Order update", "channel": "Email", "time": "T", "status": "Delivered"}]
        self.seed(order("NS-1"), order("NS-2"), notifications=n)
        a = Client(self.c)
        a.remove("NS-2")
        a.save()
        a.save()
        s = self.state()
        self.assertEqual(([o["id"] for o in s["orders"]], len(s["notifications"])), (["NS-1"], 1))
        self.assertEqual(self.app.test_client().get("/api/audit/?q=Orders").get_json()["events"][0]["action"], "Orders changed")

    def test_products_are_saved_including_new_and_removed_ones(self):
        a = Client(self.c)
        a.mine["products"][0]["stock"] = 3
        a.mine["products"].append({"sku": "zz-1", "name": "Zip Pouch", "category": "Bags", "price": 12.5, "stock": 9})
        a.save()
        got = {p["sku"]: p for p in self.state()["products"]}
        self.assertEqual((got["AC-12"]["stock"], got["ZZ-1"]["name"]), (3, "Zip Pouch"))
        a.mine["products"] = [p for p in a.mine["products"] if p["sku"] != "ZZ-1"]
        a.save()
        self.assertNotIn("ZZ-1", {p["sku"] for p in self.state()["products"]})

    def test_bad_changes_are_refused_and_nothing_changes(self):
        self.seed(order("NS-1"))

        def bad(mutate, why):
            a = Client(self.c)
            mutate(a.mine["orders"][0])
            r = self.c.post("/api/orders/sync", json={"orders": changes(a.base["orders"], a.mine["orders"], "id", ORDER_FIELDS)})
            self.assertEqual(r.status_code, 400, why)
            self.assertEqual(self.order("NS-1")["status"], "New")
        bad(lambda o: o.update(status="Teleported"), "status")
        bad(lambda o: o.update(payment="Maybe"), "payment")
        bad(lambda o: o.update(date="10/10/2026"), "date")
        bad(lambda o: o.update(email="nope"), "email")
        bad(lambda o: o.update(customer=""), "customer")
        bad(lambda o: o.update(items=[]), "no items")
        bad(lambda o: o["items"][0].update(qty=0), "zero quantity")
        bad(lambda o: o["items"][0].update(price=-1), "negative price")
        bad(lambda o: o["items"][0].update(qty=1.5), "fractional quantity")
        bad(lambda o: o.update(shipment="UPS"), "shipment shape")
        bad(lambda o: o.update(campaignId="x"), "campaign")
        for body in ({"orders": "x"}, {"orders": [{"base": None, "mine": None}]}, {"orders": [5]}, [1]):
            self.assertEqual(self.c.post("/api/orders/sync", json=body).status_code, 400)

    def test_sample_orders_can_be_removed_without_touching_real_ones(self):
        self.seed(order("NS-1", sample=True), order("NS-2", sample=True), order("NS-3"))
        self.assertEqual(sum(o["sample"] for o in self.state()["orders"]), 2)
        r = self.c.delete("/api/orders/sample").get_json()
        self.assertEqual((r["removed"], [o["id"] for o in r["orders"]], r["empty"]), (2, ["NS-3"], False))
        self.assertEqual(self.c.delete("/api/orders/sample").get_json()["removed"], 0)

    def test_the_page_loads_orders_other_modules_added_to_the_database(self):
        db_orders = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "demo.db"), **CFG, "SEED_DEMO_DATA": True}).test_client().get("/api/orders/state").get_json()
        self.assertGreater(len(db_orders["orders"]), 50)
        self.assertTrue(all(i["name"] for o in db_orders["orders"][:20] for i in o["items"]))
        self.assertFalse(db_orders["empty"])


class Merging(Base):
    """Two people open the page, both edit, both save."""

    def test_edits_to_different_orders_both_survive(self):
        self.seed(order("NS-1"), order("NS-2"))
        a, b = Client(self.c), Client(self.c)
        a.edit("NS-1", status="Shipped")
        b.edit("NS-2", status="Delivered")
        a.save()
        out = b.save()
        self.assertEqual(out["conflicts"], [])
        self.assertEqual((self.order("NS-1")["status"], self.order("NS-2")["status"]), ("Shipped", "Delivered"))
        self.assertEqual((b.mine["orders"][0]["status"], b.mine["orders"][1]["status"]).__len__(), 2)

    def test_different_fields_of_the_same_order_are_merged(self):
        self.seed(order("NS-1"))
        a, b = Client(self.c), Client(self.c)
        a.edit("NS-1", status="Processing")
        b.edit("NS-1", assignee="Ravi Shah", billingSynced=True)
        a.save()
        out = b.save()
        self.assertEqual(out["conflicts"], [])
        o = self.order("NS-1")
        self.assertEqual((o["status"], o["assignee"], o["billingSynced"]), ("Processing", "Ravi Shah", True))
        self.assertEqual((b.mine["orders"][0]["status"], b.mine["orders"][0]["assignee"]), ("Processing", "Ravi Shah"))        # b's page now shows both

    def test_the_same_field_changed_twice_keeps_the_first_save_and_says_so(self):
        self.seed(order("NS-1"))
        a, b = Client(self.c), Client(self.c)
        a.edit("NS-1", payment="Refunded")
        b.edit("NS-1", payment="Pending", assignee="Jamie Lee")
        a.save()
        out = b.save()
        self.assertEqual([(c["id"], c["fields"]) for c in out["conflicts"]], [("NS-1", ["payment"])])
        self.assertIn("someone else changed payment", out["conflicts"][0]["note"])
        o = self.order("NS-1")
        self.assertEqual((o["payment"], o["assignee"]), ("Refunded", "Jamie Lee"))                                              # b's other change still landed
        both = Client(self.c)
        self.assertEqual(both.save()["applied"], 0)

    def test_two_people_making_the_same_change_is_not_a_conflict(self):
        self.seed(order("NS-1"))
        a, b = Client(self.c), Client(self.c)
        a.edit("NS-1", status="Delivered")
        b.edit("NS-1", status="Delivered")
        a.save()
        self.assertEqual(b.save()["conflicts"], [])

    def test_deleting_an_order_someone_else_edited_is_refused_and_editing_a_deleted_one_is_reported(self):
        self.seed(order("NS-1"), order("NS-2"))
        a, b = Client(self.c), Client(self.c)
        a.edit("NS-1", status="Shipped")
        b.remove("NS-1")
        a.edit("NS-2", status="Shipped")
        b.remove("NS-2")
        a.save()
        out = b.save()
        self.assertEqual(sorted(c["fields"][0] for c in out["conflicts"]), ["deleted", "deleted"])
        self.assertEqual({o["id"] for o in self.state()["orders"]}, {"NS-1", "NS-2"})                                           # nothing was lost
        c, d = Client(self.c), Client(self.c)
        c.remove("NS-1")
        d.edit("NS-1", assignee="Mia Chen")
        c.save()
        self.assertEqual(d.save()["conflicts"][0]["fields"], ["removed"])
        self.assertEqual([o["id"] for o in self.state()["orders"]], ["NS-2"])

    def test_two_people_creating_an_order_at_once_get_different_numbers(self):
        self.seed(order("NS-2048"))
        a, b = Client(self.c), Client(self.c)
        a.add(order("NS-2049", customer="First"))
        b.add(order("NS-2049", customer="Second", email="second@example.com"))
        a.save()
        out = b.save()
        self.assertEqual(out["renamed"], {"NS-2049": "NS-2050"})
        by = {o["id"]: o["customer"] for o in self.state()["orders"]}
        self.assertEqual((by["NS-2049"], by["NS-2050"]), ("First", "Second"))
        self.assertEqual(Client(self.c).save()["applied"], 0)
        again = Client(self.c)
        self.assertEqual(self.c.post("/api/orders/sync", json={"orders": [{"base": None, "mine": a.base["orders"][-1]}]}).get_json()["renamed"], {})   # the same order sent twice is not duplicated

    def test_product_stock_edits_merge_the_same_way(self):
        a, b = Client(self.c), Client(self.c)
        a.mine["products"][0]["stock"] = 5
        b.mine["products"][0]["price"] = 99
        b.mine["products"][1]["stock"] = 1
        a.save()
        out = b.save()
        self.assertEqual(out["conflicts"], [])
        got = {p["sku"]: p for p in self.state()["products"]}
        self.assertEqual((got["AC-12"]["stock"], got["AC-12"]["price"], got["BT-04"]["stock"]), (5, 99, 1))


class CrmLink(Base):
    def test_a_new_order_matches_an_existing_contact_by_email_and_writes_to_their_timeline(self):
        priya = next(c for c in self.c.get("/api/crm/contacts?limit=100").get_json()["contacts"] if c["name"] == "Priya Nair")
        self.seed(order("NS-1", email=priya["email"].upper(), customer="Priya Nair", payment="Pending"))
        self.assertEqual(self.order("NS-1")["contactId"], priya["id"])
        d = self.c.get(f"/api/crm/contacts/{priya['id']}").get_json()
        self.assertEqual([(o["number"], o["total"], o["payment"]) for o in d["orders"]], [("NS-1", 96.0, "Pending")])
        self.assertTrue(any("Order NS-1 placed" in a["summary"] for a in d["activities"]))
        self.assertEqual(d["stage"], "Proposal sent")                                         # not paid yet: the deal does not move
        a = Client(self.c)
        a.edit("NS-1", payment="Paid")
        a.save()
        d = self.c.get(f"/api/crm/contacts/{priya['id']}").get_json()
        self.assertEqual(d["stage"], "Customer")                                              # paying makes them a customer
        summaries = [x["summary"] for x in d["activities"]]
        self.assertTrue(any("Pending → Paid" in s for s in summaries) and any("Proposal sent → Customer" in s for s in summaries))
        a.edit("NS-1", status="Shipped")
        a.save()
        self.assertTrue(any("is now shipped" in x["summary"] for x in self.c.get(f"/api/crm/contacts/{priya['id']}").get_json()["activities"]))

    def test_a_stranger_who_buys_is_added_to_the_crm_and_a_lost_contact_stays_lost(self):
        self.seed(order("NS-1", email="new@buyer.example", customer="New Buyer", payment="Paid", source="Retail"),
                  order("NS-2", email="later@buyer.example", customer="Later Buyer", payment="Pending"))
        paid, pending = self.contact("new@buyer.example"), self.contact("later@buyer.example")
        self.assertEqual((paid["stage"], paid["source"]), ("Customer", "Order NS-1"))
        self.assertEqual(pending["stage"], "New lead")
        tid = self.c.post("/api/crm/contacts", json={"name": "Gone", "company": "Gone Co", "email": "gone@x.example", "stage": "Lost"}).get_json()["id"]
        a = Client(self.c)
        a.add(order("NS-3", email="gone@x.example", customer="Gone"))
        a.save()
        self.assertEqual(self.c.get(f"/api/crm/contacts/{tid}").get_json()["stage"], "Lost")
        hist = [(h["from_stage"], h["to_stage"]) for h in __import__("backend.src.db", fromlist=["connect"]).connect(self.app.config["DATABASE_PATH"]).execute("SELECT * FROM stage_history WHERE contact_id = ?", (paid["id"],))]
        self.assertEqual(hist, [(None, "Customer")])

    def test_sample_orders_and_orders_without_an_email_leave_the_crm_alone(self):
        before = self.c.get("/api/crm/summary").get_json()["total"]
        self.seed(order("NS-1", sample=True, email="sample@x.example"), order("NS-2", email=""))
        self.assertEqual(self.c.get("/api/crm/summary").get_json()["total"], before)
        self.assertIsNone(self.order("NS-2")["contactId"])

    def test_the_plan_limit_stops_new_contacts_but_not_the_order(self):
        from unittest.mock import patch
        from backend.src import billing
        self.app.config["BILLING_ENFORCE"] = True
        with patch.dict(billing.PLANS["free"]["limits"], {"contacts": 0}):
            self.seed(order("NS-1", email="cap@x.example"))
        self.assertEqual((self.order("NS-1")["customer"], self.order("NS-1")["contactId"]), ("Mira Patel", None))

    def test_a_workflow_can_react_to_an_order_and_deleting_the_contact_keeps_the_order(self):
        self.c.post("/api/workflows/", json={"name": "On order", "definition": {"trigger": {"type": "event", "event": "order.placed", "filters": [{"left": "payment", "op": "==", "right": "Paid"}]},
                                                                                "steps": [{"id": "n", "type": "action", "action": "notify.send", "name": "n", "params": {"title": "Order {{trigger.number}} for ₹{{trigger.total}}", "message": "", "level": "info"}}]}})
        self.c.put("/api/workflows/WF-2", json={"status": "Active"})
        self.seed(order("NS-1", payment="Pending"), order("NS-2", payment="Paid"))
        self.assertEqual([n["title"] for n in self.c.get("/api/notifications/").get_json()["notifications"]], ["Order NS-2 for ₹96"])
        cid = self.order("NS-2")["contactId"]
        self.c.delete(f"/api/crm/contacts/{cid}")
        self.assertIsNone(self.order("NS-2")["contactId"])


class Analytics(Base):
    def test_analytics_counts_saved_orders_not_samples(self):
        self.seed(order("NS-1", 1, "Paid", "Online store", 48, 2, campaignId=3), order("NS-2", 2, "Paid", "Wholesale", 10, 5), order("NS-3", 3, "Pending"), order("NS-4", 4, "Refunded"),
                  order("NS-5", 45, "Paid", price=10, qty=1), order("NS-6", 0, "Paid", sample=True))
        O = self.c.get("/api/analytics/overview?days=30").get_json()["orders"]
        self.assertEqual((O["revenue"]["value"], O["revenue"]["previous"], O["orders"]["value"]), (146, 10, 4))
        self.assertEqual((O["avgOrder"], O["refunded"], O["pending"]), (73, 96, 96))
        self.assertEqual(({s["label"]: s["value"] for s in O["sources"]}, O["attributedRevenue"], O["attributedOrders"]), ({"Online store": 96, "Wholesale": 50}, 96, 1))
        self.assertEqual((O["samples"], O["recorded"]), (1, 5))
        self.assertIn("Orders,Paid revenue (₹),146,10", self.c.get("/api/analytics/export?days=30").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
