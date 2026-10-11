"""Demo accounts on the sign-in page.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest

import jwt

from backend.app import create_app
from backend.src.auth import DEMO_ACCOUNTS
from backend.tests import dbhelp
from backend.tests.test_rbac import CFG, token


class Demo(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG, "DEMO_LOGIN": True})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def login(self, key):
        r = self.c.post("/api/auth/demo-login", json={"account": key})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return {"Authorization": "Bearer " + r.get_json()["token"]}

    def sql(self, q, *a):
        db = dbhelp.connect(self.path)
        try:
            cur = db.execute(q, a)
            rows = cur.fetchall() if cur.description is not None else []
            db.commit()
            return rows
        finally:
            db.close()

    def test_off_by_default(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "off.db"), **CFG})
        c = app.test_client()
        self.assertEqual(c.get("/api/auth/demo-accounts").get_json(), {"enabled": False, "accounts": []})
        self.assertEqual(c.post("/api/auth/demo-login", json={"account": "sarah"}).status_code, 404)
        stolen = self.login("sarah")                                              # a token from an app where demo login is on
        self.assertEqual(c.get("/api/crm/summary", headers=stolen).status_code, 401)

    def test_four_accounts_with_different_roles_are_offered_without_signing_in(self):
        body = self.c.get("/api/auth/demo-accounts").get_json()
        self.assertTrue(body["enabled"])
        self.assertEqual([(a["name"], a["roleKey"]) for a in body["accounts"]],
                         [("Sarah Chen", "owner"), ("Maya Patel", "manager"), ("James Wilson", "member"), ("Ava Thompson", "viewer")])
        self.assertNotIn("token", str(body))

    def test_each_account_gets_exactly_its_roles_powers(self):
        who = {a["key"]: self.login(a["key"]) for a in DEMO_ACCOUNTS}
        me = {k: self.c.get("/api/me", headers=h).get_json() for k, h in who.items()}
        self.assertEqual([(m["name"], m["roleKey"], m["demo"]) for m in me.values()],
                         [("Sarah Chen", "owner", True), ("Maya Patel", "manager", True), ("James Wilson", "member", True), ("Ava Thompson", "viewer", True)])
        post = lambda k: self.c.post("/api/crm/contacts", headers=who[k], json={}).status_code      # noqa: E731
        self.assertEqual([post(k) == 403 for k in who], [False, False, False, True])                  # the viewer is read-only
        put = lambda k: self.c.put("/api/settings/", headers=who[k], json={}).status_code            # noqa: E731
        self.assertEqual([put(k) == 403 for k in who], [False, True, True, True])                     # only the owner (an admin-level role) edits settings
        self.assertEqual(self.c.get("/api/crm/summary", headers=who["ava"]).status_code, 200)
        self.assertEqual(self.c.get("/api/audit/", headers=who["james"]).status_code, 403)
        self.assertEqual(self.c.get("/api/audit/", headers=who["maya"]).status_code, 200)

    def test_actions_are_recorded_under_the_chosen_account(self):
        h = self.login("james")
        cid = self.c.post("/api/crm/contacts", headers=h, json={"name": "Zed", "company": "Zed Co", "stage": "New lead"}).get_json()["id"]
        self.assertEqual(self.sql("SELECT author FROM crm_activities WHERE contact_id = ? AND kind = 'created'", cid)[0][0], "James Wilson")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM audit_log WHERE action = 'Demo sign-in'")[0][0], 1)

    def test_a_role_changed_by_a_person_survives_the_next_demo_sign_in(self):
        owner = self.login("sarah")
        self.login("james")
        jid = self.sql("SELECT id FROM team_members WHERE name = 'James Wilson'")[0][0]
        self.assertEqual(self.c.put(f"/api/auth/members/{jid}/role", headers=owner, json={"role": "manager"}).status_code, 200)
        self.login("james")
        self.assertEqual(self.sql("SELECT role_key FROM team_members WHERE name = 'James Wilson'")[0][0], "manager")

    def test_forged_and_borrowed_tokens_do_not_work(self):
        claims = {"iss": "nexus-demo", "sub": "demo:sarah", "aud": "authenticated", "exp": int(time.time()) + 600}
        forged = jwt.encode(claims, "guess", algorithm="HS256")
        self.assertEqual(self.c.get("/api/crm/summary", headers={"Authorization": "Bearer " + forged}).status_code, 401)
        self.login("sarah")
        self.assertEqual(self.c.post("/api/auth/demo-login", json={"account": "nobody"}).status_code, 400)
        # a demo token can't be pointed at a real person by email
        self.sql("INSERT INTO team_members (name, email, role, role_key, created_at) VALUES ('Real Admin', 'admin@real.test', 'x', 'admin', '2026-01-01T00:00:00')")
        sneaky = jwt.encode({**claims, "sub": "demo:ghost", "email": "admin@real.test", "user_metadata": {"email_verified": True}}, "guess", algorithm="HS256")
        self.assertEqual(self.c.get("/api/me", headers={"Authorization": "Bearer " + sneaky}).status_code, 401)
        self.assertEqual(self.sql("SELECT auth_user_id FROM team_members WHERE name = 'Real Admin'")[0][0], "")

    def test_a_real_first_sign_up_still_becomes_owner_next_to_the_demo_owner(self):
        self.login("sarah")
        me = self.c.get("/api/me", headers={"Authorization": "Bearer " + token("real-1", "founder@real.test", "Fiona Founder")}).get_json()
        self.assertEqual(me["roleKey"], "owner")

    def test_a_real_account_with_the_same_name_blocks_that_demo_account(self):
        self.sql("UPDATE team_members SET auth_user_id = 'real-sub' WHERE name = 'Maya Patel'")
        self.assertEqual(self.c.post("/api/auth/demo-login", json={"account": "maya"}).status_code, 409)


if __name__ == "__main__":
    unittest.main()
