"""Sign-in and access roles: tokens, bootstrap, role limits, and that every route has a permission rule.
Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import base64
import json
import os
import re
import tempfile
import time
import unittest

import jwt
from cryptography.hazmat.primitives.asymmetric import ec

from backend.app import create_app
from backend.src import rbac
from backend.tests import dbhelp

KEY = ec.generate_private_key(ec.SECP256R1())
OTHER = ec.generate_private_key(ec.SECP256R1())


def _jwk(key, kid):
    d = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(key.public_key()))
    d.update(kid=kid, alg="ES256", use="sig")
    return d


JWKS = {"keys": [_jwk(KEY, "k1")]}
CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "OLLAMA_WARMUP": False, "STEP_DELAY": 0, "BILLING_ENFORCE": False,
       "PUBLIC_RATE_LIMIT_PER_MIN": 1000, "AUTH_REQUIRED": True, "AUTH_JWKS": JWKS, "SEED_DEMO_DATA": True}


def token(sub, email, name="", verified=True, key=KEY, kid="k1", exp=3600, aud="authenticated"):
    claims = {"sub": sub, "email": email, "aud": aud, "exp": int(time.time()) + exp, "role": "authenticated",
              "user_metadata": {"email_verified": verified, "full_name": name}}
    return jwt.encode(claims, key, algorithm="ES256", headers={"kid": kid})


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "t.db")
        self.app = create_app({"DATABASE_PATH": self.path, **CFG})
        self.c = self.app.test_client()

    def tearDown(self):
        self.dir.cleanup()

    def sql(self, q, *a):
        db = dbhelp.connect(self.path)
        try:
            cur = db.execute(q, a)
            rows = cur.fetchall() if cur.description is not None or hasattr(cur, "_rows") else []
            db.commit()
            return rows
        finally:
            db.close()

    def call(self, method, url, who=None, **kw):
        headers = {"Authorization": "Bearer " + who} if who else {}
        return getattr(self.c, method)(url, headers=headers, **kw)

    def person(self, role, email=None, name=None):
        """A signed-in person with this role (created by a first sign-in, then given the role directly)."""
        n = name or role.title() + " Person"
        email = email or f"{role}@example.test"
        sub = "sub-" + role + "-" + n.replace(" ", "")
        tok = token(sub, email, n)
        self.call("get", "/api/me", tok)                     # first sign-in creates the record
        self.sql("UPDATE team_members SET role_key = ? WHERE auth_user_id = ?", role, sub)
        return tok

    def owner(self):
        return self.person("owner")


class Tokens(Base):
    def test_no_token_or_a_bad_one_is_refused_but_health_and_public_pages_are_open(self):
        self.assertEqual(self.call("get", "/api/crm/summary").status_code, 401)
        self.assertEqual(self.call("get", "/api/crm/summary", "not-a-jwt").status_code, 401)
        self.assertEqual(self.call("get", "/api/crm/summary", token("u", "a@b.test", key=OTHER)).status_code, 401)          # signed by someone else
        self.assertEqual(self.call("get", "/api/crm/summary", token("u", "a@b.test", exp=-10)).status_code, 401)           # expired
        self.assertEqual(self.call("get", "/api/crm/summary", token("u", "a@b.test", aud="other")).status_code, 401)       # wrong audience
        self.assertEqual(self.call("get", "/api/crm/summary", token("u", "a@b.test", kid="unknown")).status_code, 401)
        forged = jwt.encode({"sub": "u", "aud": "authenticated", "exp": int(time.time()) + 99}, "secret", algorithm="HS256", headers={"kid": "k1"})
        self.assertEqual(self.call("get", "/api/crm/summary", forged).status_code, 401)                                      # symmetric algorithms are never accepted
        none = base64.urlsafe_b64encode(b'{"alg":"none"}').decode().rstrip("=") + "." + base64.urlsafe_b64encode(b'{"sub":"u"}').decode().rstrip("=") + "."
        self.assertEqual(self.call("get", "/api/crm/summary", none).status_code, 401)
        self.assertEqual(self.c.get("/api/health/").status_code, 200)
        self.assertEqual(self.c.get("/api/public/webinars/nope").status_code, 404)           # reachable without a token (the page does not exist)

    def test_an_unmapped_route_is_refused_not_open(self):
        self.assertEqual(rbac.classify("GET", "/api/brand-new/thing"), ("unmapped",))

    def test_every_route_in_the_app_has_a_permission_rule(self):
        missing = []
        for rule in self.app.url_map.iter_rules():
            if not rule.rule.startswith("/api/"):
                continue
            path = re.sub(r"<(int:)?[^>]+>", lambda m: "1" if m.group(1) else "x", rule.rule)
            for method in rule.methods - {"HEAD", "OPTIONS"}:
                if rbac.classify(method, path) == ("unmapped",):
                    missing.append(f"{method} {rule.rule}")
        self.assertEqual(missing, [], "These routes would be refused for everyone. Add them to rbac.ROUTES (or PUBLIC): " + ", ".join(missing))

    def test_every_permission_a_route_needs_exists(self):
        used = {perm for _, _, perm in rbac.ROUTES}
        self.assertEqual(sorted(used - set(rbac.PERMISSIONS)), [])
        for role in rbac.ROLES.values():
            self.assertTrue(role["perms"] <= set(rbac.PERMISSIONS))


class SignUp(Base):
    def test_the_first_verified_person_becomes_the_owner_and_later_ones_wait(self):
        first = token("s1", "founder@example.test", "Fiona Founder")
        me = self.call("get", "/api/me", first).get_json()
        self.assertEqual((me["roleKey"], me["name"], me["pending"]), ("owner", "Fiona Founder", False))
        second = token("s2", "new@example.test", "Nick New")
        me2 = self.call("get", "/api/me", second).get_json()
        self.assertEqual((me2["roleKey"], me2["pending"], me2["permissions"]), ("pending", True, []))
        for url in ("/api/crm/summary", "/api/tasks/", "/api/ai/status"):
            r = self.call("get", url, second)
            self.assertEqual((r.status_code, r.get_json().get("code")), (403, "pending"), url if url != "/api/ai/status" else url)
        self.assertEqual(self.call("get", "/api/crm/summary", first).status_code, 200)
        actions = [r[0] for r in self.sql("SELECT action FROM audit_log WHERE agent = 'Access' ORDER BY id")]
        self.assertEqual(actions, ["First owner created", "Sign-up awaiting access"])

    def test_an_unconfirmed_email_never_becomes_owner_and_never_links(self):
        self.sql("INSERT INTO team_members (name, email, role, role_key, created_at) VALUES ('Admin Alex', 'alex@example.test', 'x', 'admin', '2026-01-01T00:00:00')")
        spoof = token("s9", "alex@example.test", "Spoofer", verified=False)
        me = self.call("get", "/api/me", spoof).get_json()
        self.assertEqual(me["roleKey"], "pending")
        self.assertEqual(self.sql("SELECT auth_user_id FROM team_members WHERE name = 'Admin Alex'")[0][0], "")

    def test_a_confirmed_email_links_to_the_person_an_admin_added(self):
        self.owner()
        self.sql("INSERT INTO team_members (name, email, role, role_key, created_at) VALUES ('Mia Manager', 'mia@example.test', 'Ops', 'manager', '2026-01-01T00:00:00')")
        me = self.call("get", "/api/me", token("s7", "MIA@example.test", "Whoever")).get_json()
        self.assertEqual((me["name"], me["roleKey"]), ("Mia Manager", "manager"))
        again = self.call("get", "/api/me", token("s7", "mia@example.test")).get_json()
        self.assertEqual(again["name"], "Mia Manager")
        self.assertEqual(self.sql("SELECT COUNT(*) FROM team_members WHERE email = 'mia@example.test'")[0][0], 1)

    def test_the_bootstrap_email_can_be_locked(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "b.db"), **CFG, "AUTH_BOOTSTRAP_EMAIL": "boss@example.test"})
        c = app.test_client()
        stranger = c.get("/api/me", headers={"Authorization": "Bearer " + token("x1", "stranger@example.test", "Stranger")}).get_json()
        boss = c.get("/api/me", headers={"Authorization": "Bearer " + token("x2", "boss@example.test", "Boss")}).get_json()
        self.assertEqual((stranger["roleKey"], boss["roleKey"]), ("pending", "owner"))

    def test_a_deactivated_person_is_locked_out(self):
        tok = self.owner()
        member = self.person("member", name="Gone Soon")
        self.sql("UPDATE team_members SET active = 0 WHERE name = 'Gone Soon'")
        self.assertEqual(self.call("get", "/api/crm/summary", member).status_code, 403)
        self.assertEqual(self.call("get", "/api/crm/summary", tok).status_code, 200)


class Permissions(Base):
    def allowed(self, who, method, url, **kw):
        return self.call(method, url, who, **kw).status_code not in (401, 403)

    def test_each_role_can_do_exactly_what_it_should(self):
        people = {r: self.person(r) for r in ("owner", "admin", "manager", "member", "viewer")}
        matrix = [  # (method, url, {roles that may})
            ("get", "/api/crm/summary", {"owner", "admin", "manager", "member", "viewer"}),
            ("post", "/api/crm/contacts", {"owner", "admin", "manager", "member"}),
            ("delete", "/api/crm/contacts/99999", {"owner", "admin", "manager"}),
            ("post", "/api/approvals/APR-0/approve", {"owner", "admin", "manager"}),
            ("post", "/api/tasks/", {"owner", "admin", "manager", "member"}),
            ("post", "/api/tasks/NXS-0/execute", {"owner", "admin", "manager"}),
            ("get", "/api/audit/", {"owner", "admin", "manager"}),
            ("get", "/api/billing/", {"owner", "admin", "manager"}),
            ("post", "/api/billing/subscribe", {"owner"}),
            ("get", "/api/settings/", {"owner", "admin", "manager"}),
            ("put", "/api/settings/", {"owner", "admin"}),
            ("put", "/api/integrations/1", {"owner", "admin"}),
            ("post", "/api/team/members", {"owner", "admin"}),
            ("post", "/api/marketing/campaigns/1/launch", {"owner", "admin", "manager"}),
            ("post", "/api/marketing/campaigns", {"owner", "admin", "manager", "member"}),
            ("post", "/api/knowledge/", {"owner", "admin", "manager"}),
            ("delete", "/api/workflows/wf-1", {"owner", "admin", "manager"}),
            ("post", "/api/workflows/wf-1/rotate-token", {"owner", "admin"}),
            ("get", "/api/team/members", {"owner", "admin", "manager", "member", "viewer"}),
            ("patch", "/api/nba/recommendations/1", {"owner", "admin", "manager", "member"}),
            ("post", "/api/inventory/adjustments", {"owner", "admin", "manager", "member"}),
        ]
        wrong = []
        for method, url, may in matrix:
            for role, tok in people.items():
                got = self.allowed(tok, method, url, json={})
                if got != (role in may):
                    wrong.append(f"{role} {method.upper()} {url}: {'allowed' if got else 'refused'}")
        self.assertEqual(wrong, [])

    def test_the_actor_in_records_is_the_signed_in_person(self):
        who = self.person("member", name="Maya Member")
        r = self.call("post", "/api/crm/contacts", who, json={"name": "Zed", "company": "Zed Co", "stage": "New lead"})
        self.assertEqual(r.status_code, 201)
        cid = r.get_json()["id"]
        self.assertEqual(self.sql("SELECT author FROM crm_activities WHERE contact_id = ? AND kind = 'created'", cid)[0][0], "Maya Member")
        self.assertEqual(self.sql("SELECT actor FROM audit_log WHERE action = 'Contact added' ORDER BY id DESC LIMIT 1")[0][0], "Maya Member")

    def test_nobody_but_an_owner_can_approve_their_own_request(self):
        mgr = self.person("manager", name="Max Manager")
        own = self.person("owner", name="Olive Owner")
        for i, who in enumerate(("Max Manager", "Olive Owner")):
            self.sql("INSERT INTO approvals (id, task_id, person, initials, agent, description, amount, risk, status, requested_at) "
                     "VALUES (?,NULL,?,?,?,?,?,?,?,?)", f"APR-90{i}", who, "XX", "Finance Agent", "d", "$1", "Low", "pending", "2026-10-01T00:00:00")
        r = self.call("post", "/api/approvals/APR-900/approve", mgr, json={})
        self.assertEqual(r.status_code, 403)
        self.assertIn("your own request", r.get_json()["error"])
        self.assertNotEqual(self.call("post", "/api/approvals/APR-901/approve", own, json={}).status_code, 403)         # an owner may; the trail flags it

    def test_a_permission_error_says_what_was_missing(self):
        viewer = self.person("viewer")
        body = self.call("post", "/api/crm/contacts", viewer, json={}).get_json()
        self.assertEqual(body["permission"], "crm.write")
        self.assertIn("Viewer", body["error"])


class RoleChanges(Base):
    def setUp(self):
        super().setUp()
        self.own = self.owner()
        self.adm = self.person("admin")
        self.mgr = self.person("manager")
        self.mem = self.person("member")
        self.ids = {n: r[0] for n, r in ((n, self.sql("SELECT id FROM team_members WHERE name = ?", n)[0]) for n in ("Owner Person", "Admin Person", "Manager Person", "Member Person"))}

    def put(self, who, member, role):
        return self.call("put", f"/api/auth/members/{self.ids[member]}/role", who, json={"role": role})

    def role_of(self, member):
        return self.sql("SELECT role_key FROM team_members WHERE id = ?", self.ids[member])[0][0]

    def test_an_admin_manages_people_below_them_but_not_owners_admins_or_themselves(self):
        self.assertEqual(self.put(self.adm, "Member Person", "manager").status_code, 200)
        self.assertEqual(self.role_of("Member Person"), "manager")
        self.assertEqual(self.put(self.adm, "Member Person", "admin").status_code, 403)            # only roles below their own
        self.assertEqual(self.put(self.adm, "Member Person", "owner").status_code, 403)
        self.assertEqual(self.put(self.adm, "Owner Person", "member").status_code, 403)            # can't touch an owner
        self.assertEqual(self.put(self.adm, "Admin Person", "member").status_code, 403)            # not themselves
        self.assertEqual(self.put(self.adm, "Manager Person", "viewer").status_code, 200)
        self.assertEqual(self.put(self.adm, "Manager Person", "pending").status_code, 400)         # pending is not something you give

    def test_members_and_managers_cannot_change_roles_at_all(self):
        self.assertEqual(self.put(self.mgr, "Member Person", "viewer").status_code, 403)
        self.assertEqual(self.put(self.mem, "Member Person", "viewer").status_code, 403)
        self.assertEqual(self.role_of("Member Person"), "member")

    def test_an_owner_can_promote_and_a_second_owner_can_step_the_first_down(self):
        self.assertEqual(self.put(self.own, "Admin Person", "owner").status_code, 200)
        self.assertEqual(self.put(self.own, "Owner Person", "admin").status_code, 403)             # never your own role
        self.assertEqual(self.put(self.adm, "Owner Person", "admin").status_code, 200)             # the new owner demotes the first
        self.assertEqual(self.role_of("Owner Person"), "admin")
        self.assertEqual(self.put(self.own, "Admin Person", "member").status_code, 403)            # and the old owner, now an admin, can't touch an owner

    def test_the_last_active_owner_cannot_be_removed(self):
        self.sql("UPDATE team_members SET role_key = 'owner' WHERE name = 'Admin Person'")
        self.assertEqual(self.put(self.adm, "Owner Person", "member").status_code, 200)            # fine while another owner exists
        self.sql("UPDATE team_members SET role_key = 'owner', active = 1 WHERE name = 'Owner Person'")
        self.sql("UPDATE team_members SET active = 0 WHERE name = 'Admin Person'")
        self.sql("INSERT INTO team_members (name, email, role, role_key, auth_user_id, created_at) VALUES ('Third', 't@x.test', 'x', 'owner', 'third-sub', '2026-01-01T00:00:00')")
        self.ids["Third"] = self.sql("SELECT id FROM team_members WHERE name = 'Third'")[0][0]
        third = token("third-sub", "t@x.test", "Third")
        self.sql("UPDATE team_members SET active = 0 WHERE name = 'Owner Person'")                 # now Third is the only active owner
        self.sql("INSERT INTO team_members (name, email, role, role_key, auth_user_id, created_at) VALUES ('Fourth', 'f@x.test', 'x', 'admin', 'fourth-sub', '2026-01-01T00:00:00')")
        self.ids["Fourth"] = self.sql("SELECT id FROM team_members WHERE name = 'Fourth'")[0][0]
        self.sql("UPDATE team_members SET role_key = 'owner' WHERE name = 'Fourth'")
        fourth = token("fourth-sub", "f@x.test", "Fourth")
        self.assertEqual(self.put(fourth, "Third", "member").status_code, 200)                     # two active owners: allowed
        self.assertEqual(self.put(third, "Fourth", "member").status_code, 403)                     # Third is now a member and can't

    def test_changes_are_audited_and_the_new_role_applies_at_once(self):
        self.put(self.adm, "Member Person", "viewer")
        row = self.sql("SELECT actor, detail FROM audit_log WHERE action = 'Access role changed' ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual((row[0], row[1]), ("Admin Person", "Member -> Viewer"))
        self.assertEqual(self.call("post", "/api/crm/contacts", self.mem, json={}).status_code, 403)

    def test_the_role_catalogue_is_readable_by_anyone_signed_in(self):
        body = self.call("get", "/api/auth/roles", self.mem).get_json()
        self.assertEqual([r["key"] for r in body["roles"]][:2], ["owner", "admin"])
        self.assertIn("crm.write", body["permissions"])
        self.assertEqual(self.call("get", "/api/auth/roles").status_code, 401)


class DemoMode(Base):
    def test_with_auth_off_everyone_is_the_owner_and_nothing_is_checked(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "d.db"), **CFG, "AUTH_REQUIRED": False})
        c = app.test_client()
        me = c.get("/api/me").get_json()
        self.assertEqual((me["name"], me["roleKey"], me["authRequired"]), ("Sarah Chen", "owner", False))
        self.assertEqual(c.get("/api/crm/summary").status_code, 200)


if __name__ == "__main__":
    unittest.main()
