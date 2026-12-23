import json

from odoo import fields
from odoo.tests import tagged

from .common import VisitorCase


@tagged("post_install", "-at_install")
class TestVisits(VisitorCase):

    def test_last_page_and_service(self):
        self.read("/services/test-sv-repair?email=a@b.c", 40, referrer="https://www.google.com/", e="1")
        self.read("/services/test-sv-move", 20)
        self.read("/about" if self.website._sv_page("/about") else "/", 5)
        visitor = self.visitor
        self.assertEqual(len(visitor), 1)
        self.assertEqual(visitor.sv_service_id, self.move)
        self.assertNotEqual(visitor.sv_last_track_id.sv_path, "/services/test-sv-move")
        self.assertEqual((visitor.sv_source_class, visitor.sv_landing, visitor.sv_device), ("organic", "/services/test-sv-repair", "phone"))
        self.assertEqual((visitor.sv_views, visitor.sv_seconds), (3, 65))
        self.assertEqual(visitor.website_track_ids.filtered("sv_is_last"), visitor.sv_last_track_id)
        self.assertFalse(any("@" in track.url for track in visitor.website_track_ids), "No query strings are kept")
        day = self.Day.search([("path", "=", "/services/test-sv-repair")])
        self.assertEqual((day.visits, day.views, day.source_class), (1, 1, "organic"))

    def test_reload_counts_once(self):
        self.read("/services/test-sv-repair", 10)
        self.read("/services/test-sv-repair", 12)
        self.assertEqual(len(self.visitor.website_track_ids), 1)

    def test_no_consent_only_counts(self):
        self.website.cookies_bar = True
        self.read("/services/test-sv-repair", 30, e="1")
        self.assertFalse(self.visitor)
        self.assertNotIn("sv_v", self.opener.cookies)
        self.assertEqual(self.Day.search([("path", "=", "/services/test-sv-repair")]).views, 1)
        # Yes to optional cookies: the open page is recorded, but not counted twice.
        self.opener.cookies.set("website_cookies_bar", json.dumps({"required": True, "optional": True}))
        self.read("/services/test-sv-repair", c="1")
        self.assertEqual(self.visitor.sv_service_id, self.repair)
        self.assertEqual(self.Day.search([("path", "=", "/services/test-sv-repair")]).views, 1)

    def test_cookie_keeps_the_visitor(self):
        self.read("/services/test-sv-repair", 30)
        first = self.visitor
        token = self.opener.cookies["sv_v"]
        self.new_browser()  # the session of Odoo is over, our cookie is not
        self.opener.cookies.set("sv_v", token)
        first.last_connection_datetime = fields.Datetime.subtract(fields.Datetime.now(), days=3)
        self.env.flush_all()
        self.read("/services/test-sv-move", 30)
        self.assertEqual(self.visitor, first)
        self.assertEqual(first.visit_count, 2)

    def test_robots_owner_and_strangers(self):
        self.new_browser("Mozilla/5.0 (compatible; GPTBot/1.2)")
        self.read("/services/test-sv-repair")
        self.new_browser()
        self.authenticate("admin", "admin")
        self.opener.headers.update({"User-Agent": "Mozilla/5.0 Mobi", "Origin": self.base_url()})
        self.read("/services/test-sv-repair")
        self.assertEqual(self.opener.cookies.get("sv_own"), "1")
        self.new_browser()
        self.opener.headers["Origin"] = "https://evil.example"
        self.read("/services/test-sv-repair")
        self.assertFalse(self.visitor)
        self.assertFalse(self.Day.search([("path", "=", "/services/test-sv-repair")]))

    def test_only_real_public_pages(self):
        for path in ("/services/not-there", "/buy-my-words", "/web/login", "/my/home", "/blog/x-1/y-99999999"):
            self.assertIsNone(self.website._sv_page(path), path)
        self.assertEqual(self.website._sv_page("/ar/services/test-sv-repair")["service_id"], self.repair.id)
        self.assertEqual(self.website._sv_page("/")["kind"], "home")
        self.assertEqual(self.website._sv_page("/services")["kind"], "page")

    def test_actions_and_score(self):
        self.read("/services/test-sv-repair", 30)
        self.read("/services/test-sv-move", 30)
        self.read("/services/test-sv-repair", 30)
        for _i in range(2):
            self.url_open("/growth/event", data={"action": "whatsapp", "page": "/services/test-sv-repair"})
        self.env.invalidate_all()
        visitor = self.visitor
        self.assertEqual(visitor.website_track_ids.filtered("sv_action").mapped("sv_action"), ["whatsapp"])
        self.assertEqual((visitor.sv_score, visitor.sv_level), (65, "hot"))
        self.assertIn('Read "Test repair" 2 times', visitor.with_context(lang="en_US").sv_reason)
        self.assertIn("Clicked WhatsApp", visitor.with_context(lang="en_US").sv_reason)
        self.assertTrue(visitor.sv_notified)
        self.assertEqual(visitor.sv_views, 3, "An action is not a page view")

    def test_cleaning(self):
        self.read("/services/test-sv-repair", 30)
        self.env["ir.config_parameter"].set_param("website.visitor.live.days", 180)
        visitor = self.visitor
        for days, kept in ((170, True), (190, False)):
            visitor.last_connection_datetime = fields.Datetime.subtract(fields.Datetime.now(), days=days)
            self.env.flush_all()
            self.assertEqual(bool(self.Visitor.search(self.Visitor._inactive_visitors_domain()) & visitor), not kept)
