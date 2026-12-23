import re

from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.sameh_seo.tests.common import structured_data

from odoo.addons.sameh_industry.hooks import correct_industries

from .common import IndustryCase


@tagged("post_install", "-at_install")
class TestIndustryPages(IndustryCase):

    def test_pages_both_languages(self):
        for prefix in ("", self.ar):
            for url in ("/industries", "/industries/test-bakeries"):
                html = self.get(prefix + url)
                self.assertEqual(len(re.findall(r"<h1[\s>]", html)), 1, prefix + url)
                self.assertEqual(html.count('rel="canonical"'), 1)
                self.assertIn("BreadcrumbList", structured_data(html))
        self.assertIn("مخابز الاختبار", self.get(self.ar + "/industries/test-bakeries"))

    def test_content_of_a_page(self):
        html = self.get("/industries/test-bakeries")
        self.assertIn("<title>Bakery title</title>", html)
        self.assertIn('content="Bakery description"', html)
        for text in ("Bread is late.", "Production orders.", "One order.", "Is it fast?", "/services/test-repair", "/work/test-project"):
            self.assertIn(text, html)
        self.assertNotIn("Hidden Service", html)
        nodes = structured_data(html)
        self.assertEqual(nodes["Service"]["audience"]["name"], "Test Bakeries")
        self.assertEqual(nodes["FAQPage"]["mainEntity"][0]["name"], "Is it fast?")
        self.assertEqual(nodes["BreadcrumbList"]["itemListElement"][-1]["name"], "Test Bakeries")

    def test_drafts_and_wrong_addresses(self):
        self.get("/industries/test-draft-industry", 404)
        self.get("/industries/nothing-here", 404)
        self.get("/industries/page/99", 404)
        self.assertNotIn("Draft Industry", self.get("/industries"))

    def test_sitemap(self):
        xml = self.get("/sitemap.xml")
        self.assertIn("/industries</loc>", xml)
        self.assertIn("/industries/test-bakeries</loc>", xml)
        self.assertNotIn("test-draft-industry", xml)

    def test_new_address_redirects(self):
        self.industry.slug = "test-bakery-shops"
        for prefix in ("", self.ar):
            self.opener.cookies.pop("frontend_lang", None)
            response = self.url_open(prefix + "/industries/test-bakeries", allow_redirects=False)
            self.assertEqual(response.status_code, 301)
            self.assertTrue(response.headers["Location"].endswith(prefix + "/industries/test-bakery-shops"))

    def test_links_back(self):
        for url in ("/services/test-repair", "/work/test-project"):
            self.assertIn("ss-section-industries", self.get(url))
        self.industry.is_published = False
        self.assertNotIn("ss-section-industries", self.get("/services/test-repair"))

    def test_question_has_one_owner(self):
        Faq = self.env["sameh.service.faq"]
        with self.assertRaises(ValidationError):
            Faq.create({"name": "a", "answer": "<p>b</p>", "industry_id": self.industry.id, "service_id": self.service.id})
        with self.assertRaises(ValidationError):
            self.industry.faq_ids.country_page_id = self.country

    def test_visitor_reads_only_published_questions(self):
        self.draft.faq_ids = [(0, 0, {"name": "Secret?", "answer": "<p>Yes</p>"})]
        found = self.env["sameh.service.faq"].with_user(self.env.ref("base.public_user")).search([])
        self.assertIn(self.industry.faq_ids, found)
        self.assertIn(self.service.faq_ids, found)
        self.assertNotIn(self.draft.faq_ids, found)

    def test_address_is_unique(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["sameh.industry"].create({"name": "Copy", "slug": "test-bakeries"})
            self.env.flush_all()

    def test_site_search(self):
        count, _details, _term = self.website._search_with_fuzzy(
            "si_industries", "Test Bakeries", limit=5, order="name asc",
            options={"displayDescription": True, "displayDetail": False, "displayExtraDetail": False,
                     "displayExtraLink": False, "displayImage": False, "allowFuzzy": False})
        self.assertEqual(count, 1)

    def test_corrections_keep_what_the_owner_wrote(self):
        change = [{"kind": "industry", "key": "test-bakeries", "field": "body", "insert_before_heading": True,
                   "en": ["Start here", "The answer."], "ar": ["ابدأ هنا", "الإجابة."]}]
        self.industry.body = "<h2>My own start</h2><p>One order.</p>"
        self.assertFalse(correct_industries(self.env, change))
        self.industry.body = "<h2>Start here</h2><p>One order.</p>"
        change[0]["en"][1] = "The new answer."
        self.assertTrue(correct_industries(self.env, change))
        self.assertTrue(self.industry.body.startswith("<p>The new answer.</p>\n<h2"))
        self.assertFalse(correct_industries(self.env, change))
