import base64
import json
import tempfile
from pathlib import Path

from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.sameh_content.hooks import _Loader, load_content
from odoo.addons.sameh_content.tools.validate import experience_years, validate

LOG = "odoo.addons.sameh_content.hooks"


def text(en, ar):
    return {"en": en, "ar": ar}


SERVICE = {
    "key": "tst-service", "name": text("Tst Service", "خدمة"), "h1": text("Tst heading", "عنوان"),
    "summary": text("Tst summary", "ملخص"), "sequence": 1,
    "meta_title": text("T", "ت"), "meta_description": text("D", "و"),
    "primary_keyword": text("tst word", "كلمة"), "secondary_keywords": {"en": ["one", "two"], "ar": ["واحد"]},
    "search_intent": "commercial", "cta": text("Ask", "اسأل"), "related_services": [],
    "faq": [{"q": text("Why?", "لماذا؟"), "a": text("Because.", "لأن.")}],
    "blocks": [
        {"tag": "h2", **text("What & how", "ماذا وكيف")},
        {"tag": "p", **text('Read <a href="{{post:tst-post}}">the guide</a> & <strong>go</strong>.',
                            'اقرأ <a href="{{post:tst-post}}">الدليل</a> ثم <strong>ابدأ</strong>.')},
        # The links change places, and Arabic starts with a word.
        {"tag": "p", **text('<a href="{{page:about}}">About</a> then <a href="{{page:contact}}">contact</a>',
                            'أولًا <a href="{{page:contact}}">التواصل</a> ثم <a href="{{page:about}}">النبذة</a>')},
        {"tag": "li", **text("First", "أول")},
        {"tag": "li", **text("Second", "ثان")},
        {"tag": "p", **text('See <a href="{{post:tst-missing}}">nothing</a>.', 'انظر <a href="{{post:tst-missing}}">لا شيء</a>.')},
        {"tag": "code", "en": "if a < b:\n    pass"},
    ],
}
POST = {
    "key": "tst-post", "pillar": None, "name": text("Tst Post", "مقال"), "teaser": text("Teaser", "مقدمة"),
    "tags": [text("Tst Tag", "وسم")], "meta_title": text("T", "ت"), "meta_description": text("D", "و"),
    "primary_keyword": text("tst post", "مقال"), "secondary_keywords": {"en": ["a"], "ar": ["ب"]},
    "search_intent": "informational", "related_services": ["tst-service"], "related_posts": [],
    "blocks": [{"tag": "p", **text("Hello", "مرحبا")}],
}


@tagged("post_install", "-at_install")
class TestLoader(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env["res.lang"]._activate_lang("ar_001")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.content = Path(folder.name)
        self.put("services", SERVICE)
        self.put("posts", POST)
        self.put("countries", {**SERVICE, "key": "tst-country", "country_code": "IQ", "related_services": ["tst-service"],
                               "blocks": [{"tag": "p", **text('<a href="{{service:tst-service}}">Go</a>', '<a href="{{service:tst-service}}">اذهب</a>')}]})

    def put(self, kind, data):
        (self.content / kind).mkdir(exist_ok=True)
        (self.content / kind / (data["key"] + ".json")).write_text(json.dumps(data), encoding="utf-8")

    def test_load(self):
        with self.assertLogs(LOG, "WARNING") as logs:
            load_content(self.env, self.content)
        self.assertIn("{{post:tst-missing}}", "\n".join(logs.output))
        service = self.env.ref("sameh_content.service_tst_service")
        post = self.env.ref("sameh_content.post_tst_post")
        self.assertTrue(service.is_published and post.is_published)
        self.assertEqual(service.website_url, "/services/tst-service")
        self.assertIn('<h2 id="what-how">', service.body)
        self.assertIn('<a class="o_translate_inline" href="%s">the guide</a>' % post.website_url, service.body)
        self.assertIn("See nothing.", service.body)
        self.assertNotIn("{{", service.body)
        self.assertIn("if a &lt; b:", service.body)
        self.assertEqual(service.body.count("<ul>"), 1)
        self.assertEqual(post.related_service_ids, service)

        country = self.env.ref("sameh_content.country_tst_country")
        self.assertEqual(country.country_id.code, "IQ")
        self.assertEqual(country.related_service_ids, service)
        self.assertIn('href="/services/tst-service"', country.body)
        self.assertEqual(len(country.faq_ids), 1)

        arabic = service.with_context(lang="ar_001")
        self.assertEqual(arabic.name, "خدمة")
        self.assertIn('<h2 id="what-how">ماذا وكيف</h2>', arabic.body)
        self.assertIn('<a class="o_translate_inline" href="%s">الدليل</a> ثم <strong>ابدأ</strong>' % post.website_url, arabic.body)
        self.assertRegex(arabic.body, r'أولًا <a [^>]*href="/contactus">التواصل</a> ثم <a [^>]*href="/about">النبذة</a>')
        self.assertNotIn("Second", arabic.body)
        self.assertEqual(arabic.faq_ids.name, "لماذا؟")
        self.assertIn("لأن.", arabic.faq_ids.answer)

    @mute_logger(LOG)
    def test_edits_win(self):
        load_content(self.env, self.content)
        service = self.env.ref("sameh_content.service_tst_service")
        service.write({"name": "My own name", "body": "<p>My own text</p>", "slug": "my-own"})
        self.env.ref("sameh_content.post_tst_post").unlink()
        self.assertFalse(load_content(self.env, self.content))
        self.assertEqual(service.name, "My own name")
        self.assertEqual(service.body, "<p>My own text</p>")
        self.assertFalse(self.env["blog.post"].search([("name", "=", "Tst Post")]), "deleted stays deleted")

    @mute_logger(LOG)
    def test_broken_file_does_not_stop_the_rest(self):
        (self.content / "services" / "bad.json").write_text("{", encoding="utf-8")
        self.put("services", {"key": "tst-incomplete"})
        load_content(self.env, self.content)
        self.assertTrue(self.env.ref("sameh_content.service_tst_service"))
        self.assertFalse(self.env.ref("sameh_content.service_tst_incomplete", raise_if_not_found=False))

    @mute_logger(LOG)
    def test_existing_records_get_images_and_author_once(self):
        load_content(self.env, self.content)
        service = self.env.ref("sameh_content.service_tst_service")
        post = self.env.ref("sameh_content.post_tst_post")
        self.assertEqual(post.author_name, "Sameh Abdelaal")
        post.author_id = self.env.ref("base.partner_root")
        folder = self.content / "img"
        folder.mkdir()
        gif = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
        (folder / "a.gif").write_bytes(gif)
        image = {"file": "a.gif", "alt_en": "A desk", "alt_ar": "مكتب"}
        (folder / "images.json").write_text(json.dumps({
            "services": {"tst-service": image}, "posts": {"tst-post": image, "tst-none": image},
        }), encoding="utf-8")
        loader = _Loader(self.env, self.content)
        loader.load_images(folder)
        loader.set_authors()
        self.assertTrue(service.image_512)
        self.assertEqual(service.with_context(lang="ar_001").image_alt, "مكتب")
        self.assertEqual(post._ss_cover_url(), "/sameh_content/static/src/img/a.gif")
        self.assertEqual(post.author_name, "Sameh Abdelaal")
        # The owner's own choice stays.
        post.cover_properties = json.dumps({"background-image": "url('/mine.jpg')", "resize_class": "cover_auto"})
        loader.load_images(folder)
        self.assertEqual(post._ss_cover_url(), "/mine.jpg")

    @mute_logger(LOG)
    def test_contact_pages(self):
        website = self.env["website"].search([], limit=1)
        View = self.env["ir.ui.view"].with_context(website_id=website.id)
        loader = _Loader(self.env, self.content)
        # The content of this database was already loaded: back to the sample.
        for key in ("website.contactus", "website.contactus_thanks"):
            view = loader.website_view(website, key)
            view.write({"arch_db": view.arch_db.replace("Cairo, Egypt", "3575 Fake Buena Vista Avenue"),
                        "website_meta_title": False,
                        "website_meta_description": "This is the contact us page of the website"})
        loader.improve_existing()
        self.assertEqual(loader.website_view(website, "website.contactus").with_context(lang="ar_001").website_meta_title,
                         "تواصل مع مطور أودو: سامح عبدالعال")
        for key in ("website.contactus", "website.contactus_thanks"):
            view = loader.website_view(website, key)
            self.assertNotIn("Fake Buena", view.arch_db)
            self.assertIn("+20 101 772 9427", view.arch_db)
            arabic = view.with_context(lang="ar_001").arch_db
            self.assertIn("القاهرة، مصر", arabic)
            self.assertNotIn("Cairo", arabic)
        contact = loader.website_view(website, "website.contactus")
        self.assertIn('data-model_name="crm.lead"', contact.arch_db)
        contact.with_context(View.env.context).arch_db = contact.arch_db.replace("Contact me", "My own title")
        loader.improve_existing()
        self.assertIn("My own title", loader.website_view(website, "website.contactus").arch_db)

    def test_shipped_content_is_valid(self):
        errors, _warnings, count = validate()
        self.assertTrue(count)
        self.assertFalse(errors)

    def test_corrections_reach_only_untouched_words(self):
        load_content(self.env, self.content)
        service = self.env.ref("sameh_content.service_tst_service")
        arabic = service.with_context(lang="ar_001")
        loader = _Loader(self.env, self.content)
        change = [
            {"kind": "service", "key": "tst-service", "field": "body", "en": ["First", "Number one"], "ar": ["أول<", "رقم واحد<"]},
            {"kind": "service", "key": "tst-service", "field": "body", "en": ["Not there", "X"], "ar": ["غير موجود", "س"]},
            {"kind": "service", "key": "tst-service", "field": "website_meta_description", "en": ["D", "New"], "ar": ["و", "جديد"]},
            {"kind": "service", "key": "tst-gone", "field": "body", "en": ["a", "b"], "ar": ["a", "b"]},
        ]
        english_before, arabic_before = str(service.body), str(arabic.body)
        self.assertEqual(loader.correct_texts(change), {"service tst-service": ["body", "website_meta_description"]})
        self.assertEqual(str(service.body), english_before.replace("First", "Number one"))
        self.assertEqual(str(arabic.body), arabic_before.replace("أول<", "رقم واحد<"))
        self.assertEqual((service.website_meta_description, arabic.website_meta_description), ("New", "جديد"))
        self.assertFalse(loader.correct_texts(change), "the second time there is nothing to do")

    def test_corrections_of_whole_paragraphs(self):
        load_content(self.env, self.content)
        loader = _Loader(self.env, self.content)
        service = self.env.ref("sameh_content.service_tst_service")
        arabic = service.with_context(lang="ar_001")
        same = {"kind": "service", "key": "tst-service", "field": "body"}
        # Arabic was rewritten by the owner: neither language changes.
        self.assertFalse(loader.correct_texts([
            {**same, "together": True, "en": ["First", "Answer"], "ar": ["نص قديم", "إجابة"]},
            {**same, "insert_before_heading": True, "en": ["What & how", "Answer"], "ar": ["عنوان آخر", "إجابة"]}]))
        self.assertNotIn("Answer", service.body)
        first = {**same, "insert_before_heading": True,
                 "en": ["What & how", 'An <a href="https://example.com/">answer</a>.'],
                 "ar": ["ماذا وكيف", 'هذه <a href="https://example.com/">إجابة</a>.']}
        empty = [{**same, "field": "cta_text", "en": ["", "No"], "ar": ["", "لا"]},
                 {**same, "field": "image_alt", "en": ["", "A picture"], "ar": ["", "صورة"]}]
        self.assertTrue(loader.correct_texts([first, *empty]))
        self.assertTrue(service.body.startswith('<p>An <a class="o_translate_inline" href="https://example.com/">answer</a>.</p>\n<h2'))
        self.assertTrue(arabic.body.startswith('<p>هذه <a class="o_translate_inline" href="https://example.com/">إجابة</a>.</p>\n<h2'))
        self.assertEqual((service.cta_text, service.image_alt, arabic.image_alt), ("Ask", "A picture", "صورة"))
        # The owner removes the paragraph: it stays removed.
        service.body = service.body.split("</p>\n", 1)[1]
        self.assertFalse(loader.correct_texts([first, *empty]))
        self.assertTrue(service.body.startswith("<h2"))

    def test_correction_removes_a_wrong_relation(self):
        load_content(self.env, self.content)
        loader = _Loader(self.env, self.content)
        service = self.env.ref("sameh_content.service_tst_service")
        work = self.env["sameh.case.study"].create({"name": "Tst Work", "slug": "tst-work", "service_ids": [(4, service.id)]})
        loader.remember("work", "tst-work", work)
        change = [{"kind": "service", "key": "tst-service", "field": "case_study_ids", "unlink": ["work", "tst-work"]}]
        self.assertTrue(loader.correct_texts(change))
        self.assertFalse(work.service_ids)
        service.case_study_ids = [(4, work.id)]
        self.assertFalse(loader.correct_texts(change), "the owner linked it again")
        self.assertTrue(work.service_ids)

    def test_no_years_of_experience(self):
        for bad in ("I have 3 years of work.", "3+ years on Odoo", "Three years of Odoo", "Since 2026 I work with X.",
                    "<strong>X, Qatar (2025 to 2026).</strong>", "بخبرة 3 سنوات", "أعمل منذ ثلاث سنوات", "أعمل منذ 2026 مع X"):
            self.assertTrue(experience_years(bad), bad)
        for good in ("Each major version is supported for three years.", "يُدعم كل إصدار رئيسي لمدة ثلاث سنوات.",
                     "Revenue above SAR 187,500 in any year from 2022 to 2025.", "I found none on 22 December 2026."):
            self.assertFalse(experience_years(good), good)
