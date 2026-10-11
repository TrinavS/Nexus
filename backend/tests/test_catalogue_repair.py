"""Starting the app on a database that still has the retired inventory design in `products`.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import sqlite3
import tempfile
import unittest

from backend.app import create_app

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "OLLAMA_WARMUP": False}


@unittest.skipIf(os.environ.get("NEXUS_TEST_PG"), "repairs an old SQLite file; PostgreSQL databases are never in the old shapes")
class CatalogueRepair(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")

    def tearDown(self):
        self.dir.cleanup()

    def old_database(self):
        db = sqlite3.connect(self.path)
        db.executescript("""
            CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT '', unit_cost REAL NOT NULL DEFAULT 0, sale_price REAL NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active');
            CREATE INDEX idx_products_status ON products(status);
            CREATE TABLE stock_levels (product_id INTEGER PRIMARY KEY REFERENCES products(id) ON DELETE CASCADE, quantity_on_hand INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE inventory_balances (product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE, location_id INTEGER NOT NULL, quantity INTEGER NOT NULL DEFAULT 0,
                reorder_point INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, PRIMARY KEY (product_id, location_id));
            CREATE TABLE store_products (id INTEGER PRIMARY KEY, sku TEXT NOT NULL UNIQUE, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '', price REAL NOT NULL DEFAULT 0, stock INTEGER NOT NULL DEFAULT 0);
            INSERT INTO products (sku, name) VALUES ('OLD-1', 'Retired design item');
            INSERT INTO stock_levels VALUES (1, 9);
            INSERT INTO store_products (sku, name, category, price, stock) VALUES ('ST-01', 'Everyday Tote', 'Bags', 48, 84), ('BT-04', 'Studio Bottle', 'Drinkware', 36, 12);
        """)
        db.commit()
        db.close()

    def rows(self, query):
        db = sqlite3.connect(self.path)
        try:
            return db.execute(query).fetchall()
        finally:
            db.close()

    def test_the_catalogue_comes_back_under_its_name_and_nothing_is_deleted(self):
        self.old_database()
        app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.assertEqual([r[0] for r in self.rows("SELECT sku FROM products ORDER BY sku")], ["BT-04", "ST-01"])
        self.assertEqual(self.rows("SELECT sku FROM retired_inventory_products"), [("OLD-1",)])
        self.assertEqual(self.rows("SELECT quantity_on_hand FROM retired_stock_levels"), [(9,)])
        self.assertEqual(self.rows("SELECT SUM(quantity) FROM inventory_balances"), [(96,)])       # balances rebuilt from the catalogue's stock
        self.assertIn("REFERENCES products(", self.rows("SELECT sql FROM sqlite_master WHERE name = 'inventory_balances'")[0][0])
        self.assertEqual(app.test_client().get("/api/orders/state").status_code, 200)

    def test_starting_again_changes_nothing(self):
        self.old_database()
        create_app({"DATABASE_PATH": self.path, **CFG})
        before = self.rows("SELECT sku, stock FROM products ORDER BY sku")
        create_app({"DATABASE_PATH": self.path, **CFG})
        self.assertEqual(self.rows("SELECT sku, stock FROM products ORDER BY sku"), before)

    def test_a_fresh_database_starts_and_has_every_blueprint(self):
        app = create_app({"DATABASE_PATH": self.path, **CFG})
        c = app.test_client()
        for url in ("/api/orders/state", "/api/predictive/overview", "/api/nba/queue", "/api/analytics/trajectory", "/api/inventory/summary", "/api/recovery/queue"):
            self.assertEqual(c.get(url).status_code, 200, url)


if __name__ == "__main__":
    unittest.main()
