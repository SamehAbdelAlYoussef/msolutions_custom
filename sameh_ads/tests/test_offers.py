import base64
import importlib.util
import io
from unittest.mock import patch

from PIL import Image

from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Date
from odoo.tests import HttpCase, tagged
from odoo.tools.misc import file_path


def picture(color="#0b0b0b"):
    stream = io.BytesIO()
    Image.new("RGB", (60, 40), color).save(stream, "PNG")
    return base64.b64encode(stream.getvalue())


@tagged("post_install", "-at_install")
class TestOffers(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["sameh.ad"].search([]).active = False
        cls.website = cls.env["website"].search([], limit=1)
        cls.website.write({"ss_whatsapp": "201234567890", "sd_available": False})
        cls.env = cls.env(context=dict(cls.env.context, website_id=cls.website.id))
        Service = cls.env["sameh.service"]
        cls.fix = Service.create({"name": "Fix", "slug": "sd-fix", "is_published": True, "body": "<h2>A</h2><p>a</p>"})
        cls.move = Service.create({
            "name": "Move", "slug": "sd-move", "is_published": True, "body": "<h2>A</h2><p>a</p>",
            "related_service_ids": [(6, 0, cls.fix.ids)]})
        cls.fix_offer = cls.offer("Fix offer", service_id=cls.fix.id)
        cls.move_offer = cls.offer("Move offer", service_id=cls.move.id)
        cls.general = cls.offer("General offer", link_type="page", link="/contactus")
        cls.post = cls.env["blog.post"].create({
            "name": "Slow", "blog_id": cls.env["blog.blog"].search([], limit=1).id or cls.env["blog.blog"].create({"name": "B"}).id,
            "is_published": True, "content": "<p>x</p>", "related_service_ids": [(6, 0, cls.fix.ids)]})

    @classmethod
    def offer(cls, name, **values):
        return cls.env["sameh.ad"].create({
            "name": name, "headline": name, "image_1920": picture(), "image_alt": "Black", "state": "approved",
            "show_corner": True, **values})

    def pick(self, record, design):
        return self.website._sd_offers(record, design)

    def count(self, route, offer, origin=None, **headers):
        return self.url_open(route, data={"o": offer.id}, headers={"Origin": origin or self.base_url(), "User-Agent": "Mozilla/5.0", **headers})

    def test_strip_shows_something_else(self):
        self.assertEqual(self.pick(self.move, "strip")[:1], self.fix_offer, "A related service comes first.")
        self.assertNotIn(self.move_offer, self.pick(self.move, "strip"))
        self.assertNotIn(self.website._sd_side(self.move), self.website._sd_strip(self.move, "body"))

    def test_side_answers_the_page(self):
        self.assertEqual(self.pick(self.post, "side")[:1], self.fix_offer)
        self.assertEqual(self.pick(self.fix, "side")[:1], self.fix_offer)
        self.assertEqual(self.fix_offer._side_href(self.website, self.fix), "/services/sd-fix#ss-contact")
        other = self.fix.create({"name": "Other", "slug": "sd-other", "is_published": True})
        self.assertEqual(self.pick(other, "side")[:1], self.general)
        self.assertFalse(self.pick(self.post, "corner"), "One moving offer per page: no corner card where a side offer is.")
        # An article without services follows its guide.
        child = self.post.create({"name": "Child", "blog_id": self.post.blog_id.id, "is_published": True, "pillar_post_id": self.post.id})
        self.assertEqual(self.pick(child, "side")[:1], self.fix_offer)

    def test_targets(self):
        self.fix_offer.write({"target": "chosen", "service_ids": [(6, 0, self.move.ids)]})
        self.assertEqual(self.pick(self.move, "strip")[:1], self.fix_offer)
        self.assertNotIn(self.fix_offer, self.pick(self.post, "strip"))
        self.fix_offer.on_posts = True
        self.assertIn(self.fix_offer, self.pick(self.post, "strip"))
        egypt = self.env.ref("base.eg")
        page = self.env["sameh.country.page"].search([("country_id", "=", egypt.id)], limit=1) or self.env["sameh.country.page"].create(
            {"name": "Egypt", "slug": "sd-egypt", "country_id": egypt.id, "is_published": True})
        self.assertNotIn(self.fix_offer, self.pick(page, "strip"))
        self.fix_offer.country_ids = egypt
        self.assertEqual(self.pick(page, "strip")[:1], self.fix_offer)

    def test_only_running_offers(self):
        self.fix_offer.date_end = Date.subtract(Date.today(), days=1)
        self.move_offer.state = "draft"
        self.assertEqual(self.pick(self.post, "strip"), self.general)
        self.assertNotIn(self.fix_offer, self.env["sameh.ad"].search([("is_running", "=", True)]))
        self.fix.is_published = False
        self.fix_offer.date_end = False
        self.assertNotIn(self.fix_offer, self.pick(self.post, "strip"), "Its page is not published.")

    def test_language(self):
        self.env["res.lang"]._activate_lang("ar_001")
        website = self.website.with_context(lang="ar_001")
        self.assertFalse(website._sd_offers(self.post, "strip"))
        self.assertIn("translation", self.fix_offer.review_note)
        self.fix_offer.with_context(lang="ar_001").headline = "عرض"
        self.assertEqual(website._sd_offers(self.post, "strip"), self.fix_offer)

    def test_checks(self):
        for values in (
            {"link_type": "page", "link": "//evil.example"}, {"link_type": "page", "link": "javascript:alert(1)"},
            {"link_type": "url", "link": "javascript:alert(1)"}, {"link_type": "url", "link": "https://a@b.example"},
            {"image_alt": False}, {"image_1920": False}, {"date_start": "2026-02-02", "date_end": "2026-01-01"}, {"service_id": False},
        ):
            with self.subTest(values), self.assertRaises(ValidationError), self.cr.savepoint():
                self.fix_offer.write(values)
        self.fix_offer.headline = "3 years of experience, 20% discount"
        self.assertEqual(len([line for line in self.fix_offer.review_note.splitlines() if "translation" not in line]), 2)

    def test_for_page(self):
        Offer = self.env["sameh.ad"]
        self.fix_offer.write({"whatsapp_too": True, "show_available": True})
        data = Offer._for_page(self.post)
        self.assertEqual((data["id"], data["url"], data["service_slug"]), (self.fix_offer.id, "/services/sd-fix", "sd-fix"))
        self.assertTrue(data["whatsapp_url"].startswith("https://wa.me/"))
        self.assertFalse(data["available"])
        self.website.sd_available = True
        self.assertTrue(Offer._for_page(self.post)["available"])
        self.assertEqual(Offer._for_page()["id"], self.general.id)
        self.env["sameh.ad"].search([]).active = False
        self.assertEqual(Offer._for_page(self.post), {})

    def test_pages(self):
        html = self.url_open("/services/sd-move").text
        self.assertIn("sd-strip", html)
        self.assertIn("sd-rail", html)
        self.assertNotIn("Available now", html)
        for url in ("/web/login", "/contactus"):
            self.assertNotIn("sd-offer sd-", self.url_open(url).text, url)
        self.assertIn("sd-corner", self.url_open("/services").text)

    def test_pictures(self):
        self.assertEqual(self.url_open(self.fix_offer._picture("w")).status_code, 200)
        self.fix_offer.state = "draft"
        self.assertEqual(self.url_open(self.fix_offer._picture("w")).status_code, 404)
        self.assertEqual(self.url_open("/sd/look/%d" % self.fix_offer.id, allow_redirects=False).status_code, 303)

    def test_counts(self):
        self.assertEqual(self.count("/sd/seen", self.fix_offer).status_code, 204)
        self.count("/sd/seen", self.fix_offer)
        self.count("/sd/seen", self.fix_offer, **{"User-Agent": "Googlebot/2.1"})
        self.count("/sd/seen", self.fix_offer, origin="https://other.example")
        response = self.count("/sd/go", self.fix_offer)
        self.assertEqual((self.fix_offer.views, self.fix_offer.clicks), (2, 1))
        self.assertEqual(response.cookies.get("sd_o"), str(self.fix_offer.id))
        self.assertNotIn("session_id", response.cookies)
        self.fix_offer.state = "draft"
        self.count("/sd/seen", self.fix_offer)
        self.assertEqual(self.fix_offer.views, 2)

    def test_lead(self):
        self.authenticate(None, None)
        self.count("/sd/go", self.fix_offer)
        self.opener.cookies.set("sd_o", str(self.fix_offer.id))
        self.url_open("/website/form/crm.lead", data={
            "name": "Need", "contact_name": "Visitor", "email_from": "v@example.com", "description": "x", "csrf_token": http.Request.csrf_token(self)},
            headers={"Origin": self.base_url()})
        lead = self.env["crm.lead"].search([("email_from", "=", "v@example.com")])
        self.assertEqual(lead.sd_offer_id, self.fix_offer)
        self.assertEqual(self.fix_offer.leads, 1)

    def test_block(self):
        html = self.url_open("/sd/block?page=blog.post,%d&o=%d" % (self.post.id, self.move_offer.id)).text
        self.assertIn("Move offer", html)
        self.assertEqual(self.url_open("/sd/block?page=res.users,2").text, "")

    def provider(self, can_draw=True):
        pair, test = {"en": "Hello", "ar": "مرحبا"}, self

        class Provider:
            def sudo(self):
                return self

            def _can_generate_images(self):
                return can_draw

            def _generate_json(self, purpose, instructions, schema, data=None, **options):
                count = data["picture_count"]
                return {**dict.fromkeys(("headline", "text", "button", "button_short"), pair), "search_words": ["ربط", "sync"],
                        "pictures": [{"prompt": "A desk %d" % number, "alt": pair} for number in range(count)]}

            def _generate_image(self, prompt, aspect_ratio="16:9", name=None):
                return test.env["ir.attachment"].create({"name": "x", "raw": base64.b64decode(picture())})
        return patch.object(self.registry["sameh.ad"], "_provider", lambda self: Provider())

    def test_ai(self):
        self.env["res.lang"]._activate_lang("ar_001")
        wizard = self.env["sameh.ad.ai"].create({"goal": "Sell", "service_id": self.fix.id, "pictures": 0})
        with patch.object(self.registry["sameh.ad"], "_provider", lambda self: None), self.assertRaises(UserError):
            wizard.action_create()
        wizard.invalidate_recordset()
        with self.provider():
            action = wizard.action_create()
        offer = self.env["sameh.ad"].browse(action["res_id"])
        self.assertEqual((offer.state, offer.headline, offer.with_context(lang="ar_001").headline), ("draft", "Hello", "مرحبا"))
        self.assertFalse(offer.ai_step)

    def test_campaign(self):
        """One draft with a set of pictures for each service, step by step."""
        self.env["res.lang"]._activate_lang("ar_001")
        campaign = self.env["sameh.ad.campaign"].create({"service_ids": [(6, 0, (self.fix | self.move).ids)], "pictures": 3})
        with self.provider():
            offers = self.env["sameh.ad"].search(campaign.action_create()["domain"])
            self.assertEqual(offers.mapped("ai_step"), ["text", "text"])
            for offer in offers:
                for _step in range(4):
                    offer._ai_next()
        for offer in offers:
            self.assertEqual((offer.state, offer.ai_step, offer.ai_error), ("draft", False, False))
            self.assertTrue(offer.image_1920)
            self.assertEqual(offer.with_context(lang="ar_001").image_alt, "مرحبا")
            self.assertEqual(len(offer._more_pictures()), 2)
            self.assertEqual(offer.search_words, "ربط, sync")
        offers.action_approve()

    def test_campaign_without_picture_key(self):
        """The text stays, the reason is on the offer."""
        offer = self.env["sameh.ad"].create({"name": "A", "headline": "A", "service_id": self.fix.id, "ai_step": "text", "ai_pictures": 2})
        with self.provider(can_draw=False):
            offer._ai_next()
            offer._ai_next()
        self.assertEqual((offer.headline, offer.ai_step), ("Hello", "pictures"))
        self.assertIn("Gemini", offer.ai_error)

    def test_picture_set(self):
        more = self.env["sameh.ad.picture"].create({"ad_id": self.fix_offer.id, "image": picture("#d4af61"), "alt": "Gold"})
        html = self.url_open("/services/sd-move").text
        self.assertIn(more._address("w"), html)
        self.assertIn("sd-dots", html)
        self.assertEqual(self.url_open(more._address("p")).status_code, 200)
        self.fix_offer.state = "draft"
        self.assertEqual(self.url_open(more._address("w")).status_code, 404)

    def test_interest(self):
        """The browser gets what it needs to choose: topics of the page, words of the offers."""
        self.fix_offer.search_words = "repair،  إصلاح, repair"
        self.assertEqual(self.fix_offer._words(), "Fix,repair,إصلاح")
        self.assertIn('data-topics="sd-fix"', self.url_open(self.post.website_url).text)
        html = self.url_open("/website/search?search=repair").text
        self.assertIn('data-words="Fix,repair,إصلاح"', html)
        self.assertIn('data-about="sd-move"', html)
        self.assertNotIn("data-words", self.url_open("/services/sd-move").text)

    def test_new_pictures(self):
        """The update replaces a shipped picture, but not one of the owner."""
        path = file_path("sameh_ads/migrations/19.0.1.1.0/post-migrate.py")
        spec = importlib.util.spec_from_file_location("sd_migration", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        shipped = self.offer("Shipped", service_id=self.fix.id)
        owned = self.offer("Owned", service_id=self.fix.id, image_1920=picture("#d4af61"))
        checksum = self.env["ir.attachment"].search([
            ("res_model", "=", "sameh.ad"), ("res_id", "=", shipped.id), ("res_field", "=", "image_1920")]).checksum
        before = owned.image_1920
        with patch.dict(module.OLD, {("upgrade", "service"): (checksum, "none")}, clear=True):
            module.migrate(self.cr, "19.0.1.0.0")
        self.assertEqual(base64.b64decode(shipped.image_1920), base64.b64decode(module._read("upgrade")))
        self.assertFalse(shipped.image_phone)
        self.assertIn("17, 18 and 19", shipped.image_alt)
        self.assertEqual((owned.image_1920, owned.image_alt), (before, "Black"))
