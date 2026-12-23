import importlib.util
import json
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools.misc import file_path

from .common import FAKE_KEY, AiMixin, gemini, picture


def pair(en, ar=""):
    return {"en": en, "ar": ar}


DRAFT = {
    "title": pair("Draft title", "عنوان"), "summary": pair("Sub", "فرعي"), "name": pair("Short", "قصير"), "button": pair("Ask", "اسأل"),
    "meta_title": pair("MT", "عم"), "meta_description": pair("MD", "وص"), "focus_keyword": pair("kw", "كلمة"),
    "image_prompt": "A shelf", "image_alt": pair("Shelf", "رف"),
    "blocks": [
        {"tag": "h2", "en": "First", "ar": "أولا"},
        {"tag": "li", "en": "<script>alert(1)</script>", "ar": "بند"},
        {"tag": "p", "en": "A & B", "ar": "أ و ب"},
    ],
    "faq": [{"question": pair("Why?", "لماذا؟"), "answer": pair("Because.", "لأن.")}],
    "problems": [pair("P", "م")], "coverage": [pair("C", "ت")],
    "related_page_ids": [1, 9999], "claims_to_confirm": ["Claim one"],
}


@tagged("post_install", "-at_install")
class TestStudio(AiMixin, TransactionCase):

    def setUp(self):
        super().setUp()
        self.registry_enter_test_mode()
        self.website = self.env["website"].get_current_website()
        self.env["res.lang"]._activate_lang("ar_001")
        self.website.language_ids |= self.env["res.lang"].search([("code", "=", "ar_001")])
        self.blog = self.env["blog.blog"].create({"name": "B"})
        self.designer = new_test_user(self.env, "sa_designer", groups="base.group_user,website.group_website_designer")
        self.Studio = self.env["sameh.ai.studio"].with_user(self.designer)
        self.set_param("gemini_api_key", FAKE_KEY)

    def item(self, kind="blog.post", request="Write about zebras", **values):
        return self.Studio.create({"kind": kind, "request": request, "blog_id": self.blog.id, **values})

    def arabic(self, record):
        return record.with_context(lang="ar_001")

    def test_article(self):
        before = self.env["blog.post"].search_count([])
        item = self.item()
        self.answer(gemini(DRAFT))
        item.action_write()
        self.assertEqual((item.state, item.claims, item.name), ("ready", "- Claim one", "Draft title"))
        self.assertNotIn("<script", str(item.preview_en))
        self.assertIn('dir="rtl"', str(item.preview_ar))
        self.assertEqual(self.env["blog.post"].search_count([]), before, "nothing is created before Accept")
        self.assertIn("Never state a number of years", str(self.sent()["systemInstruction"]))
        item.change_request = "Shorter"
        self.answer(gemini({**DRAFT, "title": pair("Second", "ثان")}))
        item.action_write()
        data = json.loads(self.sent()["contents"][0]["parts"][0]["text"])
        self.assertEqual((data["change_request"], data["draft_now"]["title"]["en"]), ("Shorter", "Draft title"))
        self.assertEqual((item.name, item.change_request), ("Second", False))
        item.action_accept()
        post = self.env["blog.post"].browse(item.result_id)
        self.assertEqual((post.name, self.arabic(post).name, post.blog_id), ("Second", "ثان", self.blog))
        self.assertFalse(post.is_published)
        self.assertNotIn("<script", str(post.content))
        self.assertIn("<ul><li>", str(post.content))
        for text in ("أ و ب", "بند", "لماذا؟"):
            self.assertIn(text, str(self.arabic(post).content))
        with self.assertRaises(ValidationError):
            post.is_published = True
        post.invalidate_recordset()
        post.with_user(self.designer).action_sa_reviewed()
        post.is_published = True
        with self.assertRaises(UserError):
            item.action_accept()

    def test_service(self):
        item = self.item("sameh.service")
        self.answer(gemini(DRAFT))
        item.action_write()
        item.action_accept()
        service = self.env["sameh.service"].browse(item.result_id)
        self.assertEqual((service.name, service.h1, service.cta_text, service.is_published), ("Short", "Draft title", "Ask", False))
        self.assertEqual(self.arabic(service).name, "قصير")
        self.assertEqual(self.arabic(service.faq_ids).name, "لماذا؟")
        self.assertIn("لأن", str(self.arabic(service.faq_ids).answer))
        with self.assertRaises(ValidationError):
            service.is_published = True

    def test_improve(self):
        service = self.env["sameh.service"].create({
            "name": "Zebra", "slug": "zebra-x", "is_published": True, "body": "<p>Old text</p>", "focus_keyword": "keep me"})
        self.arabic(service).name = "حمار وحشي"
        item = self.Studio.browse(service.with_user(self.designer).action_sa_improve()["res_id"])
        self.assertEqual(service.with_user(self.designer).action_sa_improve()["res_id"], item.id, "one open item per page")
        self.assertIn("Old text", str(item.old_en))
        self.answer(gemini(DRAFT))
        item.action_write()
        self.assertIn("Old text", str(json.loads(self.sent()["contents"][0]["parts"][0]["text"])["current_page"]))
        self.assertIn("Old text", str(service.body))
        with self.assertRaises(UserError):
            item.action_accept()
        item.claims_checked = True
        item.action_accept()
        service.invalidate_recordset()
        self.assertEqual((service.name, service.slug, service.focus_keyword, service.h1), ("Zebra", "zebra-x", "keep me", "Draft title"))
        self.assertIn("First", str(service.body))
        self.assertTrue(service.is_published)
        item.action_restore()
        self.assertIn("Old text", str(service.body))
        self.assertNotIn("First", str(service.body))
        self.assertEqual(self.arabic(service).name, "حمار وحشي")
        self.assertFalse(service.h1)

    def test_picture(self):
        item = self.item()
        self.answer(gemini(DRAFT), picture())
        item.action_write()
        self.assertEqual((item.image_prompt, item.image_alt_ar), ("A shelf", "رف"))
        item.action_make_image()
        self.assertTrue(item.image)
        item.action_accept()
        post = self.env["blog.post"].browse(item.result_id)
        self.assertNotIn("/web/image/", post.cover_properties, "a picture that nobody accepted is not used")
        item.action_use_image()
        self.assertIn("/web/image/", post.cover_properties)
        cover = self.env["ir.attachment"].search([("res_model", "=", "blog.post"), ("res_id", "=", post.id), ("mimetype", "=", "image/webp")])
        self.assertTrue(cover.public)
        self.assertEqual(post.cover_alt, "Shelf")

    def test_second_opinion(self):
        self.set_param("mode", "together")
        self.set_param("job_write", "gemini")
        item = self.item()
        self.answer(gemini(DRAFT))
        item.action_write()
        self.assertFalse(item.can_review)
        self.set_param("job_review", "gemini")
        item.invalidate_recordset()
        self.assertTrue(item.can_review)
        self.answer(gemini({"notes": ["Fix the intro"], "claims_to_confirm": ["Claim two"]}), gemini(DRAFT))
        item.action_review()
        self.assertEqual((item.review_notes, item.claims), ("- Fix the intro", "- Claim one\n- Claim two"))
        item.action_use_notes()
        self.assertIn("Fix the intro", json.loads(self.sent()["contents"][0]["parts"][0]["text"])["change_request"])

    def test_years_are_named(self):
        item = self.item()
        self.answer(gemini({**DRAFT, "summary": pair("With 3 years of experience", "س")}))
        item.action_write()
        self.assertIn("number of years", item.claims)

    def test_kind_from_request(self):
        item = self.Studio.new({"request": "x"})
        for request, kind in (("اكتب مقال عن المخزون", "blog.post"), ("Create a service page for POS", "sameh.service"),
                              ("اعمل إعلان عن الدعم", "sameh.ad"), ("a page for the pharmacy industry", "sameh.industry")):
            if kind in self.env:
                item.request = request
                item._onchange_request()
                self.assertEqual(item.kind, kind, request)

    def test_ad(self):
        if "sameh.ad" not in self.env:
            self.skipTest("sameh_ads is not installed")
        item = self.item("sameh.ad")
        self.answer(gemini(DRAFT))
        item.action_write()
        item.action_accept()
        ad = self.env["sameh.ad"].browse(item.result_id)
        self.assertEqual((ad.headline, ad.state), ("Draft title", "draft"))

    def test_industry(self):
        if "sameh.industry" not in self.env:
            self.skipTest("sameh_industry is not installed")
        item = self.item("sameh.industry")
        self.answer(gemini(DRAFT))
        item.action_write()
        item.action_accept()
        page = self.env["sameh.industry"].browse(item.result_id)
        self.assertFalse(page.is_published)
        self.assertEqual(self.arabic(page).name, "قصير")
        with self.assertRaises(ValidationError):
            page.is_published = True
        page.invalidate_recordset()
        item.action_reviewed()
        page.is_published = True

    def test_project(self):
        item = self.item("sameh.case.study", "We moved Zebra Ltd to Odoo", project_url="zebra.example")
        with patch.object(type(item), "_project_facts", return_value={"page_title": "Zebra Ltd"}):
            self.answer(gemini(DRAFT))
            item.action_write()
        data = json.loads(self.sent()["contents"][0]["parts"][0]["text"])
        self.assertEqual(data["project_facts"], {"page_title": "Zebra Ltd"})
        self.assertNotIn("faq", item.draft)
        item.action_accept()
        project = self.env["sameh.case.study"].browse(item.result_id)
        self.assertEqual((project.name, project.url, project.is_published), ("Short", "https://zebra.example", False))
        self.assertEqual(self.arabic(project).name, "قصير")
        with self.assertRaises(ValidationError):
            project.is_published = True
        project.invalidate_recordset()
        item.action_reviewed()
        project.is_published = True
        better = self.Studio.browse(project.with_user(self.designer).action_sa_improve()["res_id"])
        facts = better._project_facts()
        self.assertEqual(facts["name"], "Short")

    def test_improve_any_page(self):
        service = self.env["sameh.service"].create({"name": "Zebra", "slug": "zebra-y", "body": "<p>Old text</p>"})
        item = self.item(improve_ref="sameh.service,%d" % service.id)
        opened = self.Studio.browse(item.action_improve_ref()["res_id"])
        self.assertFalse(item.exists())
        self.assertEqual((opened.source_id, opened.kind), (service.id, "sameh.service"))

    def test_access(self):
        employee = new_test_user(self.env, "sa_employee", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.env["sameh.ai.studio"].with_user(employee).create({"request": "x"})

    def test_upgrade(self):
        """The owner's old settings: DeepSeek for the chat, no Gemini key."""
        for name, value in {
            "chat_provider": "deepseek", "content_provider": "gemini,deepseek", "deepseek_api_key": FAKE_KEY, "gemini_api_key": False,
            "known_facts": "Sameh. Three years on Odoo, versions 16 to 20, with clients in Egypt.", "gemini_price_input": "1",
        }.items():
            self.set_param(name, value)
        spec = importlib.util.spec_from_file_location("sa_migrate", file_path("sameh_ai/migrations/19.0.2.0.0/post-migrate.py"))
        script = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(script)
        script._settings(self.env)
        provider = self.env["sameh.ai.provider"]
        self.assertEqual([provider._providers("chat"), provider._providers("studio")], [["deepseek"], ["deepseek"]])
        self.assertEqual(provider._api_key("deepseek"), FAKE_KEY)
        self.assertEqual(provider._get("known_facts"), "Sameh. Works with Odoo versions 16 to 20, with clients in Egypt.")
        self.assertFalse(self.env["ir.config_parameter"].search([("key", "in", ("sameh_ai.chat_provider", "sameh_ai.gemini_price_input"))]))
