"""Webinar management. Run: venv/bin/python -m unittest discover -s backend/tests -t ."""
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from backend.app import create_app
from backend.src import billing
from backend.src.db import get_db

CFG = {"OLLAMA_HOST": "http://127.0.0.1:9", "OLLAMA_TIMEOUT": 1, "STEP_DELAY": 0, "OLLAMA_WARMUP": False,
       "BILLING_ENFORCE": False, "MARKETING_SIMULATE_ENGAGEMENT": False, "PUBLIC_RATE_LIMIT_PER_MIN": 1000}


def when(**delta):
    return (datetime.now() + timedelta(**delta)).replace(microsecond=0).isoformat()


class Base(unittest.TestCase):
    EXTRA = {}

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "t.db"), **CFG, **self.EXTRA})
        self.c = self.app.test_client()

    def tearDown(self):
        end = time.time() + 10
        while time.time() < end and self.c.get("/api/tasks/?status=In Progress").get_json()["tasks"]:
            time.sleep(0.05)
        self.dir.cleanup()

    def get(self, url):
        return self.c.get(url).get_json()

    def post(self, url, **body):
        return self.c.post(url, json=body)

    def make(self, publish=True, **kw):
        body = {"title": "Reporting masterclass", "description": "How teams use the new dashboard.", "agenda": "- Intro\n- Demo",
                "startAt": when(days=7), "durationMin": 45, "capacity": 3, **kw}
        r = self.post("/api/webinars/", **body)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        w = r.get_json()
        if publish:
            self.assertEqual(self.post(f"/api/webinars/{w['id']}/publish").status_code, 200)
            w = self.get(f"/api/webinars/{w['id']}")
        return w

    def signup(self, w, name="Ada Lovelace", email="ada@analytical.example", **extra):
        return self.post(f"/api/public/webinars/{w['slug']}/register", name=name, email=email, **extra)

    def registrants(self, w, qs=""):
        return self.get(f"/api/webinars/{w['id']}/registrants{qs}")["registrants"]

    def detail(self, w):
        return self.get(f"/api/webinars/{w['id']}")

    def emails(self, w):
        return [e["kind"] for e in self.detail(w)["emails"]]

    def contact_by_email(self, email):
        return self.get(f"/api/crm/contacts?q={email}")["contacts"]


class Creating(Base):
    def test_defaults_and_validation(self):
        w = self.make(publish=False)
        self.assertEqual((w["status"], w["host"], w["capacity"]), ("draft", "Sarah Chen", 3))
        self.assertRegex(w["slug"], r"^reporting-masterclass-[0-9a-f]{4}$")
        bad = [{"title": ""}, {"capacity": 0}, {"capacity": "10"}, {"durationMin": 14}, {"durationMin": 481}, {"startAt": "tomorrow-ish"}, {"startAt": ""},
               {"title": "x" * 121}, {"description": "x" * 2001}]
        for override in bad:
            body = {"title": "T", "startAt": when(days=3), "durationMin": 45, "capacity": 5, **override}
            self.assertEqual(self.post("/api/webinars/", **body).status_code, 400, override)

    def test_plan_caps_attendees_per_webinar(self):
        with patch.dict(billing.PLANS["free"]["limits"], {"webinar_attendees": 10}):
            r = self.post("/api/webinars/", title="T", startAt=when(days=3), capacity=11)
            self.assertEqual(r.status_code, 402)
            self.assertIn("up to 10 attendees", r.get_json()["error"])
            self.assertEqual(self.post("/api/webinars/", title="T", startAt=when(days=3), capacity=10).status_code, 201)

    def test_ai_writes_the_page_copy_when_asked(self):
        r = self.post("/api/webinars/draft-copy", topic="our new reporting dashboard").get_json()
        self.assertEqual(r["draftedBy"], "built-in template")                                 # model offline
        self.assertTrue(r["agenda"].startswith("- "))
        w = self.post("/api/webinars/", title="Reporting 101", startAt=when(days=3), capacity=5, ai=True).get_json()
        self.assertTrue(w["description"] and w["agenda"])
        self.assertEqual(w["draftedBy"], "built-in template")
        self.assertEqual(self.post("/api/webinars/draft-copy", topic="").status_code, 400)

    def test_editing_rules(self):
        w = self.make(publish=False)
        r = self.c.put(f"/api/webinars/{w['id']}", json={"title": "Renamed", "capacity": 8})
        self.assertEqual((r.status_code, r.get_json()["title"], r.get_json()["capacity"]), (200, "Renamed", 8))
        self.assertEqual(self.c.put(f"/api/webinars/{w['id']}", json={}).status_code, 400)
        self.assertEqual(self.c.put("/api/webinars/999", json={"title": "x"}).status_code, 404)

    def test_publishing_rules_and_what_the_public_can_see(self):
        w = self.make(publish=False)
        self.assertEqual(self.get(f"/api/public/webinars/{w['slug']}") .get("error"), "Webinar not found")      # a draft isn't public
        self.c.put(f"/api/webinars/{w['id']}", json={"startAt": when(hours=-1)})
        r = self.post(f"/api/webinars/{w['id']}/publish")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already passed", r.get_json()["error"])
        self.c.put(f"/api/webinars/{w['id']}", json={"startAt": when(days=2), "description": ""})
        self.assertIn("description", self.post(f"/api/webinars/{w['id']}/publish").get_json()["error"])
        self.c.put(f"/api/webinars/{w['id']}", json={"description": "Now there is one."})
        self.assertEqual(self.post(f"/api/webinars/{w['id']}/publish").status_code, 200)
        self.assertEqual(self.post(f"/api/webinars/{w['id']}/publish").status_code, 409)
        pub = self.get(f"/api/public/webinars/{w['slug']}")
        self.assertEqual((pub["title"], pub["spotsLeft"], pub["full"]), ("Reporting masterclass", 3, False))
        self.assertTrue({"capacity", "createdBy", "id", "registrants"}.isdisjoint(pub))                          # nothing internal leaks


class Registration(Base):
    def test_registering_confirms_and_lands_in_the_crm(self):
        w = self.make()
        r = self.signup(w, question="Will there be a recording?")
        self.assertEqual((r.status_code, r.get_json()["outcome"]), (201, "registered"))
        self.assertEqual(self.emails(w), ["confirmation"])
        mail = self.get(f"/api/webinars/{w['id']}/registrants")["registrants"][0]
        self.assertEqual((mail["status"], mail["source"], mail["question"]), ("registered", "Registration page", "Will there be a recording?"))
        lead = self.contact_by_email("ada@analytical.example")[0]
        self.assertEqual((lead["stage"], lead["source"]), ("New lead", "Webinar: Reporting masterclass"))
        kinds = [a["kind"] for a in self.get(f"/api/crm/contacts/{lead['id']}")["activities"]]
        self.assertIn("webinar", kinds)
        self.assertIn("email", kinds)
        with self.app.app_context():
            body = get_db().execute("SELECT body FROM webinar_emails").fetchone()[0]
        self.assertIn(w["joinLink"], body)

    def test_an_existing_contact_is_linked_not_duplicated(self):
        w = self.make()
        before = self.get("/api/crm/summary")["total"]
        priya = self.contact_by_email("priya@juniperlabs.example")[0]
        self.signup(w, name="Priya N.", email="PRIYA@juniperlabs.example")
        self.assertEqual(self.get("/api/crm/summary")["total"], before)
        self.assertEqual(self.registrants(w)[0]["contactId"], priya["id"])

    def test_duplicates_and_bad_input(self):
        w = self.make()
        self.signup(w)
        again = self.signup(w, email="ADA@analytical.example")
        self.assertEqual((again.status_code, again.get_json()["outcome"]), (200, "already"))
        self.assertEqual(len(self.registrants(w)), 1)
        self.assertEqual(self.emails(w), ["confirmation"])                                                       # no second email
        self.assertEqual(self.signup(w, email="nope").status_code, 400)
        self.assertEqual(self.signup(w, name="  ").status_code, 400)
        self.assertEqual(self.signup(w, email="x@y.example", question="q" * 501).status_code, 400)
        self.assertEqual(self.post("/api/public/webinars/missing-1234/register", name="A", email="a@b.example").status_code, 404)

    def test_closed_for_drafts_and_cancelled_webinars(self):
        d = self.make(publish=False)
        self.assertEqual(self.signup(d).status_code, 404)
        w = self.make()
        self.post(f"/api/webinars/{w['id']}/cancel")
        r = self.signup(w)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.get(f"/api/public/webinars/{w['slug']}")["status"], "cancelled")

    def test_full_webinars_use_a_waitlist_that_promotes_in_order(self):
        w = self.make(capacity=2)
        for i in range(4):
            self.signup(w, name=f"Person {i}", email=f"p{i}@example.test")
        by = {r["email"]: r["status"] for r in self.registrants(w)}
        self.assertEqual(by, {"p0@example.test": "registered", "p1@example.test": "registered", "p2@example.test": "waitlisted", "p3@example.test": "waitlisted"})
        self.assertEqual(self.get(f"/api/public/webinars/{w['slug']}")["full"], True)
        self.assertEqual(sorted(self.emails(w)), ["confirmation", "confirmation", "waitlist", "waitlist"])
        first = [r for r in self.registrants(w) if r["email"] == "p0@example.test"][0]
        self.c.put(f"/api/webinars/{w['id']}/registrants/{first['id']}", json={"status": "cancelled"})
        by = {r["email"]: r["status"] for r in self.registrants(w)}
        self.assertEqual((by["p2@example.test"], by["p3@example.test"]), ("registered", "waitlisted"))          # first in line got the seat
        self.assertIn("promoted", self.emails(w))

    def test_raising_capacity_promotes_the_waitlist_and_lowering_it_is_guarded(self):
        w = self.make(capacity=1)
        self.signup(w, email="a@example.test")
        self.signup(w, email="b@example.test")
        self.c.put(f"/api/webinars/{w['id']}", json={"capacity": 2})
        self.assertEqual({r["status"] for r in self.registrants(w)}, {"registered"})
        r = self.c.put(f"/api/webinars/{w['id']}", json={"capacity": 1})
        self.assertEqual(r.status_code, 409)

    def test_cancelling_and_coming_back(self):
        w = self.make()
        self.signup(w)
        rid = self.registrants(w)[0]["id"]
        self.c.put(f"/api/webinars/{w['id']}/registrants/{rid}", json={"status": "cancelled"})
        self.assertEqual(self.registrants(w)[0]["status"], "cancelled")
        r = self.signup(w)
        self.assertEqual(r.get_json()["outcome"], "registered")
        self.assertEqual(len(self.registrants(w)), 1)
        self.assertEqual(self.emails(w), ["confirmation"])                                                       # a fresh sign-up, one fresh email

    def test_manual_registration_is_recorded_as_such(self):
        w = self.make()
        r = self.post(f"/api/webinars/{w['id']}/registrants", name="Grace Hopper", email="grace@navy.example", company="US Navy")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(self.registrants(w)[0]["source"], "Added manually")
        self.assertEqual(self.contact_by_email("grace@navy.example")[0]["company"], "US Navy")


class Reminders(Base):
    def test_day_before_reminder_is_sent_once_to_registered_people_only(self):
        w = self.make(startAt=when(days=3), capacity=1)
        self.signup(w, email="in@example.test")
        self.signup(w, email="waiting@example.test")                                                             # waitlisted
        self.assertEqual(self.post("/api/webinars/simulate/advance", days=1).get_json()["message"], "Moved 1 day closer: 0 reminders sent.")   # 2 days to go
        r = self.post("/api/webinars/simulate/advance", days=1)                                                  # 1 day to go
        self.assertIn("1 reminder sent", r.get_json()["message"])
        self.assertEqual(sorted(self.emails(w)), ["confirmation", "reminder_1d", "waitlist"])
        self.detail(w)
        self.assertEqual(self.emails(w).count("reminder_1d"), 1)                                                 # asking again changes nothing

    def test_an_hour_before_only_the_urgent_reminder_goes(self):
        w = self.make(startAt=when(minutes=30))
        self.signup(w)
        self.detail(w)
        self.assertEqual(sorted(self.emails(w)), ["confirmation", "reminder_1h"])

    def test_reminders_stop_once_it_has_started(self):
        w = self.make(startAt=when(days=2))
        self.signup(w)
        self.post(f"/api/webinars/{w['id']}/start")
        self.post("/api/webinars/simulate/advance", days=5)
        self.assertEqual(self.emails(w), ["confirmation"])

    def test_test_clock_validation_and_switch(self):
        self.assertEqual(self.post("/api/webinars/simulate/advance", days=0).status_code, 400)
        self.assertEqual(self.post("/api/webinars/simulate/advance", days=61).status_code, 400)
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "x.db"), **CFG, "WEBINAR_SIMULATE": False})
        self.assertEqual(app.test_client().post("/api/webinars/simulate/advance", json={"days": 1}).status_code, 404)


class Running(Base):
    def setUp(self):
        super().setUp()
        self.w = self.make(capacity=10)
        for i, name in enumerate(["Ann", "Ben", "Cat"]):
            self.signup(self.w, name=name, email=f"{name.lower()}@example.test")

    def rid(self, name):
        return [r["id"] for r in self.registrants(self.w) if r["name"] == name][0]

    def mark(self, name, status, **kw):
        return self.c.put(f"/api/webinars/{self.w['id']}/registrants/{self.rid(name)}", json={"status": status, **kw})

    def test_full_lifecycle_with_follow_ups(self):
        self.assertEqual(self.mark("Ann", "attended").status_code, 409)                                          # not live yet
        self.assertEqual(self.post(f"/api/webinars/{self.w['id']}/end").status_code, 409)                        # can't end what hasn't started
        self.assertEqual(self.post(f"/api/webinars/{self.w['id']}/start").status_code, 200)
        self.assertEqual(self.post(f"/api/webinars/{self.w['id']}/start").status_code, 409)
        self.assertEqual(self.mark("Ann", "attended", minutes=40).json["minutesAttended"], 40)
        self.assertEqual(self.mark("Ben", "attended").json["minutesAttended"], 45)                               # defaults to the full length
        self.assertEqual(self.mark("Ben", "attended", minutes=-1).status_code, 400)
        self.assertEqual(self.mark("Cat", "waitlisted").status_code, 400)
        done = self.post(f"/api/webinars/{self.w['id']}/end").get_json()
        self.assertEqual(done["status"], "completed")
        s = done["stats"]
        self.assertEqual((s["signedUp"], s["attended"], s["noShow"], s["attendanceRate"], s["avgMinutes"]), (3, 2, 1, 66.7, 42))
        self.assertEqual({r["name"]: r["status"] for r in self.registrants(self.w)}, {"Ann": "attended", "Ben": "attended", "Cat": "no_show"})
        self.assertEqual(sorted(k for k in self.emails(self.w) if k in ("thanks", "missed")), ["missed", "thanks", "thanks"])
        cat = self.contact_by_email("cat@example.test")[0]
        self.assertTrue(any("Missed the webinar" in a["summary"] for a in self.get(f"/api/crm/contacts/{cat['id']}")["activities"]))

    def test_unsubscribed_contacts_do_not_get_follow_ups(self):
        self.post(f"/api/webinars/{self.w['id']}/start")
        self.mark("Ann", "attended")
        ann = self.contact_by_email("ann@example.test")[0]
        self.c.put(f"/api/crm/contacts/{ann['id']}", json={"marketingOptOut": True})
        self.post(f"/api/webinars/{self.w['id']}/end")
        self.assertNotIn("thanks", self.emails(self.w))
        self.assertEqual(self.emails(self.w).count("missed"), 2)

    def test_simulated_attendance_is_repeatable_and_needs_a_live_webinar(self):
        self.assertEqual(self.post(f"/api/webinars/{self.w['id']}/simulate-attendance").status_code, 409)
        self.post(f"/api/webinars/{self.w['id']}/start")
        n = self.post(f"/api/webinars/{self.w['id']}/simulate-attendance").get_json()["message"]
        self.assertIn("(simulated)", n)
        attended = len([r for r in self.registrants(self.w) if r["status"] == "attended"])
        self.assertEqual(self.post(f"/api/webinars/{self.w['id']}/simulate-attendance").get_json()["message"].split()[0], "0")
        self.assertEqual(len([r for r in self.registrants(self.w) if r["status"] == "attended"]), attended)

    def test_cancelling_tells_everyone_and_locks_the_webinar(self):
        self.signup(self.w, name="Zed", email="zed@example.test")
        r = self.post(f"/api/webinars/{self.w['id']}/cancel")
        self.assertEqual(r.get_json()["status"], "cancelled")
        self.assertEqual(self.emails(self.w).count("cancelled"), 4)
        self.assertEqual(self.c.put(f"/api/webinars/{self.w['id']}", json={"title": "x"}).status_code, 409)
        self.assertEqual(self.post(f"/api/webinars/{self.w['id']}/publish").status_code, 409)
        self.assertEqual(self.c.delete(f"/api/webinars/{self.w['id']}").status_code, 200)                         # cancelled ones can be removed
        self.assertEqual(self.c.get(f"/api/webinars/{self.w['id']}").status_code, 404)

    def test_completed_webinars_are_kept(self):
        self.post(f"/api/webinars/{self.w['id']}/start")
        self.post(f"/api/webinars/{self.w['id']}/end")
        self.assertEqual(self.c.delete(f"/api/webinars/{self.w['id']}").status_code, 409)
        self.assertEqual(self.c.put(f"/api/webinars/{self.w['id']}", json={"title": "x"}).status_code, 409)
        self.assertEqual(self.c.post(f"/api/webinars/{self.w['id']}/cancel").status_code, 409)


class Sharing(Base):
    def test_calendar_file(self):
        w = self.make(title="Q&A, live; with \"quotes\"")
        r = self.c.get(f"/api/public/webinars/{w['slug']}/calendar.ics")
        text = r.get_data(as_text=True)
        self.assertEqual(r.mimetype, "text/calendar")
        for line in ("BEGIN:VCALENDAR", "BEGIN:VEVENT", "DURATION:PT45M", f"URL:http://localhost:5173/w/{w['slug']}"):
            self.assertIn(line, text)
        self.assertRegex(text, r"DTSTART:\d{8}T\d{6}")
        self.assertIn("SUMMARY:Q&A\\, live\; with", text)                                                      # commas and semicolons are escaped
        self.assertEqual(self.c.get(f"/api/webinars/{w['id']}/calendar.ics").status_code, 200)
        draft = self.make(publish=False)
        self.assertEqual(self.c.get(f"/api/public/webinars/{draft['slug']}/calendar.ics").status_code, 404)

    def test_inviting_contacts_creates_a_reviewable_marketing_draft(self):
        w = self.make()
        r = self.post(f"/api/webinars/{w['id']}/invite", audience={"stages": ["Qualified"], "owner": "", "excludeActive": True})
        self.assertEqual(r.status_code, 201)
        c = self.get(f"/api/marketing/campaigns/{r.get_json()['campaignId']}")
        self.assertEqual((c["status"], len(c["steps"]), c["audience"]["stages"]), ("draft", 1, ["Qualified"]))
        self.assertEqual(c["name"], "Invite: Reporting masterclass")
        self.assertIn(f"/w/{w['slug']}", c["steps"][0]["body"])                                                  # the registration link is in the email
        self.assertIn("{first_name}", c["steps"][0]["body"])
        self.assertEqual(self.post(f"/api/webinars/{w['id']}/invite", audience={"stages": ["Nope"]}).status_code, 400)

    def test_public_form_is_rate_limited(self):
        app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "rl.db"), **CFG, "PUBLIC_RATE_LIMIT_PER_MIN": 3})
        c = app.test_client()
        w = c.post("/api/webinars/", json={"title": "T", "description": "d", "startAt": when(days=3), "capacity": 20}).get_json()
        c.post(f"/api/webinars/{w['id']}/publish")
        codes = [c.post(f"/api/public/webinars/{w['slug']}/register", json={"name": "A", "email": f"a{i}@example.test"}).status_code for i in range(5)]
        self.assertEqual(codes, [201, 201, 201, 429, 429])


class Limits(Base):
    EXTRA = {"BILLING_ENFORCE": True}

    def test_webinars_per_period_and_the_email_meter(self):
        w = self.make()                                                                                           # Free allows 1 per period
        r = self.post("/api/webinars/", title="Second", startAt=when(days=3), capacity=5)
        self.assertEqual(r.status_code, 402)
        self.assertIn("1 webinar", r.get_json()["error"])
        self.signup(w)
        usage = self.get("/api/billing")["usage"]
        self.assertEqual((usage["webinars"], usage["emails"]), ({"used": 1, "limit": 1}, {"used": 1, "limit": 100}))   # the confirmation counts


class Summary(Base):
    def test_summary_and_the_agent_tool(self):
        s = self.get("/api/webinars/summary")
        self.assertEqual((s["total"], s["upcoming"], s["registrations"], s["attendanceRate"]), (0, 0, 0, None))
        tid = self.post("/api/tasks/", text="Plan a webinar about our new reporting dashboard").get_json()["id"]
        end = time.time() + 10
        while time.time() < end and self.get(f"/api/tasks/{tid}")["status"] == "In Progress":
            time.sleep(0.05)
        t = self.get(f"/api/tasks/{tid}")
        self.assertEqual((t["status"], t["agent"]), ("Completed", "Sales Agent"))
        self.assertIn("Webinars page", t["output"])
        ws = self.get("/api/webinars/")["webinars"]
        self.assertEqual((len(ws), ws[0]["status"], ws[0]["createdBy"]), (1, "draft", "Sales Agent"))
        self.assertGreater(len(ws[0]["description"]), 20)
        self.assertEqual(self.get("/api/webinars/summary")["total"], 1)

    def test_agent_limits_read_as_plain_messages(self):
        with patch.dict(billing.PLANS["free"]["limits"], {"webinars": 0}):
            app = create_app({"DATABASE_PATH": os.path.join(self.dir.name, "lim.db"), **CFG, "BILLING_ENFORCE": True})
            c = app.test_client()
            tid = c.post("/api/tasks/", json={"text": "Plan a webinar about onboarding"}).get_json()["id"]
            end = time.time() + 10
            while time.time() < end and c.get(f"/api/tasks/{tid}").get_json()["status"] == "In Progress":
                time.sleep(0.05)
            t = c.get(f"/api/tasks/{tid}").get_json()
            msg = t["messages"][-1]["content"]
            time.sleep(0.3)
        self.assertEqual(t["status"], "Failed")
        self.assertIn("Upgrade", msg)
        self.assertNotIn("Payment Required", msg)                                                                # no raw HTTP error text


if __name__ == "__main__":
    unittest.main()
