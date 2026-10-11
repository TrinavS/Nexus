"""The assistant's capabilities list must never crash on a module it has not heard of.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import unittest

from backend.app import create_app
from backend.src.security.permissions import MODULE_OF

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "OLLAMA_WARMUP": False}


class Capabilities(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.c = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG}).test_client()

    def tearDown(self):
        self.dir.cleanup()

    def test_every_module_is_listed_without_error(self):
        r = self.c.get("/api/ai/capabilities")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        modules = {c["module"] for c in r.get_json()["capabilities"]}
        self.assertIn("Inventory", modules)

    def test_an_unknown_module_sorts_last_instead_of_crashing(self):
        MODULE_OF["check_stock"] = "Brand new module"
        try:
            r = self.c.get("/api/ai/capabilities")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["capabilities"][-1]["module"], "Brand new module")
        finally:
            MODULE_OF["check_stock"] = "Inventory"


if __name__ == "__main__":
    unittest.main()
