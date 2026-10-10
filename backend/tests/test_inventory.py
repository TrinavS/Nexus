"""Inventory: products, stock, suppliers, and purchase orders.
Run: python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

from backend.app import create_app

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "OLLAMA_WARMUP": False}


class InventoryBase(unittest.TestCase):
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

    def product(self, sku):
        return [p for p in self.get(f"/api/inventory/products?q={sku}&status=all")["products"] if p["sku"] == sku][0]


class InventoryApi(InventoryBase):
    def test_seed_summary_and_low_stock(self):
        s = self.get("/api/inventory/summary")
        self.assertEqual((s["totalProducts"], s["lowStockCount"], s["pendingPurchaseOrders"], s["activeReservations"]), (10, 2, 0, 0))
        self.assertGreater(s["stockValue"], 0)
        low = self.get("/api/inventory/low-stock")["products"]
        self.assertEqual({p["sku"] for p in low}, {"CTN-001", "LABEL-001"})

    def test_list_search_and_categories(self):
        self.assertEqual(self.get("/api/inventory/products")["total"], 10)
        self.assertEqual(self.get("/api/inventory/products?q=MW")["total"], 2)
        self.assertEqual(self.product("LABEL-001")["isLowStock"], True)
        self.assertEqual(sorted(self.get("/api/inventory/categories")["categories"]), ["Office Supplies", "Packaging"])

    def test_update_product_accepts_camel_case(self):
        pid = self.product("PEN-001")["id"]
        r = self.c.put(f"/api/inventory/products/{pid}", json={"salePrice": 19.5, "reorderPoint": 7, "reorderQty": 120})
        self.assertEqual(r.status_code, 200)
        p = r.get_json()
        self.assertEqual((p["salePrice"], p["reorderPoint"], p["reorderQty"]), (19.5, 7, 120))
        self.assertEqual(self.product("PEN-001")["salePrice"], 19.5)

    def test_create_product_validates_and_adjusts_stock(self):
        self.assertEqual(self.c.post("/api/inventory/products", json={"name": "No SKU"}).status_code, 400)
        self.assertEqual(self.c.post("/api/inventory/products", json={"sku": "BOX-001", "name": "Dup"}).status_code, 409)
        created = self.c.post("/api/inventory/products", json={"sku": "NEW-001", "name": "New Widget", "unitCost": 2, "reorderPoint": 5}).get_json()
        self.assertEqual(created["quantityOnHand"], 0)

        pid = created["id"]
        self.assertEqual(self.c.post(f"/api/inventory/stock/{pid}/adjust", json={"delta": 0, "reason": "x"}).status_code, 400)
        self.assertEqual(self.c.post(f"/api/inventory/stock/{pid}/adjust", json={"delta": 20}).status_code, 400)
        result = self.c.post(f"/api/inventory/stock/{pid}/adjust", json={"delta": 20, "reason": "count"}).get_json()
        self.assertEqual((result["quantityOnHand"], result["quantityAvailable"]), (20, 20))
        out = self.c.post(f"/api/inventory/stock/{pid}/adjust", json={"delta": -5, "reason": "damage"}).get_json()
        self.assertEqual((out["quantityOnHand"], out["quantityAvailable"]), (15, 15))

        movements = self.get(f"/api/inventory/movements?productId={pid}")["movements"]
        self.assertEqual([m["type"] for m in movements], ["out", "in"])
        self.assertEqual(self.get("/api/audit/?q=NEW-001")["events"][0]["action"], "Stock reduction")

    def test_update_supplier_accepts_camel_case(self):
        sid = self.get("/api/inventory/suppliers")["suppliers"][0]["id"]
        r = self.c.put(f"/api/inventory/suppliers/{sid}", json={"leadTimeDays": 3, "paymentTerms": "Net 60", "contactName": "Jane Doe"})
        self.assertEqual(r.status_code, 200)
        s = r.get_json()
        self.assertEqual((s["leadTimeDays"], s["paymentTerms"], s["contactName"]), (3, "Net 60", "Jane Doe"))


class PurchaseOrders(InventoryBase):
    def test_create_and_receive_with_camel_case(self):
        supplier = self.get("/api/inventory/suppliers")["suppliers"][0]
        pid = self.product("CTN-001")["id"]
        before = self.product("CTN-001")["quantityOnHand"]

        r = self.c.post("/api/inventory/purchase-orders", json={
            "supplierId": supplier["id"],
            "items": [{"productId": pid, "quantity": 10, "unitCost": 0.58}],
        })
        self.assertEqual(r.status_code, 201)
        po = r.get_json()
        self.assertEqual((po["status"], po["totalAmount"]), ("draft", 5.8))
        self.assertEqual(len(po["items"]), 1)

        self.assertEqual(self.get("/api/inventory/purchase-orders")["total"], 1)
        detail = self.get(f"/api/inventory/purchase-orders/{po['id']}")
        self.assertEqual(detail["items"][0]["product"]["sku"], "CTN-001")

        rec = self.c.post(f"/api/inventory/purchase-orders/{po['id']}/receive", json={"receipts": [{"productId": pid, "quantity": 10}]})
        self.assertEqual(rec.status_code, 200)
        self.assertEqual(rec.get_json()["status"], "received")
        self.assertEqual(self.product("CTN-001")["quantityOnHand"], before + 10)

        self.assertEqual(self.c.post(f"/api/inventory/purchase-orders/{po['id']}/receive", json={"receipts": [{"productId": pid, "quantity": 1}]}).status_code, 400)

    def test_create_requires_supplier_and_items(self):
        self.assertEqual(self.c.post("/api/inventory/purchase-orders", json={"items": []}).status_code, 400)
        supplier = self.get("/api/inventory/suppliers")["suppliers"][0]
        self.assertEqual(self.c.post("/api/inventory/purchase-orders", json={"supplierId": supplier["id"], "items": []}).status_code, 400)


class Reservations(InventoryBase):
    def test_reserve_release_and_fulfill(self):
        pid = self.product("BOX-001")["id"]
        available = self.product("BOX-001")["quantityAvailable"]
        self.assertEqual(self.c.post("/api/inventory/reservations", json={"productId": pid, "orderId": "SO-1", "quantity": available + 1}).status_code, 400)
        res = self.c.post("/api/inventory/reservations", json={"productId": pid, "orderId": "SO-1", "quantity": 5}).get_json()
        self.assertEqual(self.product("BOX-001")["quantityAvailable"], available - 5)
        self.c.post(f"/api/inventory/reservations/{res['reservationId']}/release")
        self.assertEqual(self.product("BOX-001")["quantityAvailable"], available)

        self.c.post("/api/inventory/reservations", json={"productId": pid, "orderId": "SO-2", "quantity": 4})
        self.assertEqual(self.c.post("/api/inventory/reservations/fulfill", json={"orderId": "SO-2", "orderType": "sale"}).get_json()["fulfilled"], 1)
        self.assertEqual(self.product("BOX-001")["quantityAvailable"], available - 4)

    def test_reorder_suggestions_group_by_supplier(self):
        result = self.get("/api/inventory/ai/reorder-suggestions")
        self.assertTrue(result["suggestions"])
        skus = {i["sku"] for s in result["suggestions"] for i in s["items"]}
        self.assertEqual(skus, {"CTN-001", "LABEL-001"})


class InventoryTools(InventoryBase):
    def test_ai_tools_use_seeded_data(self):
        from backend.src.ai.tools import TOOLS
        with self.app.app_context():
            from backend.src.db import get_db
            db = get_db()
            ctx = {}
            out = TOOLS["check_stock"].fn({"sku": "BOX-001"}, ctx, db)
            self.assertIn("BOX-001", out)
            self.assertEqual(ctx["product"]["sku"], "BOX-001")

            low = TOOLS["list_low_stock"].fn({}, ctx, db)
            self.assertIn("CTN-001", low)
            item = ctx["low_stock"][0]
            po = TOOLS["create_purchase_order"].fn(
                {"supplier_id": item["supplierId"], "items": [{"product_id": item["id"], "quantity": 5, "unit_cost": 1.0}]}, ctx, db)
            self.assertIn("PO-", po)
            self.assertEqual(ctx["purchase_order"]["totalAmount"], 5.0)

            suggestions = TOOLS["suggest_reorders"].fn({}, ctx, db)
            self.assertIn("supplier", suggestions.lower())

    def test_permission_thresholds(self):
        from backend.src.security.permissions import DEFAULT_POLICY, check
        self.assertIsNone(check("adjust_stock", {"sku": "BOX-001", "delta": 50}, {}, DEFAULT_POLICY))
        self.assertEqual(check("adjust_stock", {"sku": "BOX-001", "delta": 150}, {}, DEFAULT_POLICY).risk, "Medium")
        self.assertIsNone(check("create_purchase_order", {"items": [{"quantity": 1, "unit_cost": 100}]}, {}, DEFAULT_POLICY))
        self.assertEqual(check("create_purchase_order", {"items": [{"quantity": 100, "unit_cost": 100}]}, {}, DEFAULT_POLICY).risk, "Medium")


if __name__ == "__main__":
    unittest.main()
