import base64
import io
import re
from datetime import timedelta

from lxml import html
from PIL import Image

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

BLOCK = '<section class="s_sameh_testimonials" data-snippet="s_sameh_testimonials" data-name="Client Reviews"></section>'


def png(size=(900, 600), fmt="PNG", **kw):
    out = io.BytesIO()
    Image.new("RGB", size, (120, 120, 120)).save(out, fmt, **kw)
    return out.getvalue()


@tagged("post_install", "-at_install")
class TestTestimonials(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.lang"]._activate_lang("ar_001")
        english = cls.env["res.lang"]._activate_lang("en_US")
        cls.website = cls.env["website"].search([], limit=1)
        cls.website.language_ids = cls.env["res.lang"].search([("code", "in", ("en_US", "ar_001"))])
        cls.website.default_lang_id = english
        cls.env.ref("base.user_admin").lang = "en_US"
        cls.Testimonial = cls.env["sameh.testimonial"]
        cls.Testimonial.search([("is_sample", "=", False)]).unlink()
        cls.samples = cls.Testimonial.search([("is_sample", "=", True)])
        cls.public = cls.env.ref("base.public_user")
        cls.page = cls.env["website.page"].create({
            "name": "Reviews test", "url": "/st-test", "type": "qweb", "is_published": True, "key": "sameh_testimonials.st_test",
            "arch": '<t t-name="sameh_testimonials.st_test"><t t-call="website.layout"><div id="wrap" class="oe_structure">%s</div></t></t>' % BLOCK,
        })

    def setUp(self):
        super().setUp()
        self.registry._review_failures = None
        del self.registry._review_failures

    def _real(self, **vals):
        return self.Testimonial.create({"name": "Test Person", "quote": "Unit test text", **vals})

    def _published(self, **vals):
        rec = self._real(**vals)
        rec.action_approve()
        rec.is_published = True
        return rec

    def _post(self, url, files=None, **vals):
        page = self.url_open(url)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
        data = {"csrf_token": token and token.group(1), "name": "A Client", "quote": "Written by the client", "lang": "en", "consent": "1", **vals}
        return self.url_open(url, data=data, files=files)

    # -- rules

    def test_publish_needs_approval(self):
        rec = self._real()
        with self.assertRaises(ValidationError):
            rec.is_published = True
            rec.flush_recordset()
        rec.action_approve()
        rec.is_published = True
        rec.action_back_to_received()
        self.assertFalse(rec.is_published)

    def test_samples(self):
        self.assertEqual(len(self.samples), 3)
        for sample in self.samples:
            self.assertTrue(sample.quote.startswith("Sample text:"))
            self.assertEqual(sample.name, "Client name")
        with self.assertRaises(UserError):
            self.samples[0].action_approve()
        with self.assertRaises(ValidationError):
            self.samples[0].write({"state": "approved", "is_published": True})
            self.samples[0].flush_recordset()

    def test_public_access(self):
        hidden = self._real(source_note="secret")
        shown = self._published()
        as_public = self.Testimonial.with_user(self.public)
        self.assertEqual(as_public.search([]), shown)
        for rec in (hidden, self.samples[0]):
            with self.assertRaises(AccessError):
                rec.with_user(self.public).read(["name"])
        for field in ("source_note", "access_token", "consent_date"):
            with self.assertRaises(AccessError):
                shown.with_user(self.public).read([field])
        with self.assertRaises(AccessError):
            shown.with_user(self.public).write({"name": "x"})

    def test_project_url(self):
        for good in ("/work/tatpack", "https://example.com/a", "http://example.com"):
            self._real(project_url=good)
        for bad in ("javascript:alert(1)", "//evil.example", "data:text/html,x", "work", "https://", "/\\evil.example", " https://example.com"):
            with self.assertRaises(ValidationError, msg=bad), self.env.cr.savepoint():
                self._real(project_url=bad)

    # -- block

    def test_block_public(self):
        page = self.url_open("/st-test").text
        for text in ("s_sameh_testimonials\"", "Sample text", "What clients say"):
            self.assertNotIn(text, page)
        # The page is now cached: publishing must show at once.
        rec = self._published(quote="Shown to visitors", company="Test Co", photo=base64.b64encode(png()))
        page = self.url_open("/st-test").text
        self.assertIn("Shown to visitors", page)
        self.assertNotIn("Sample text", page)
        self.assertNotIn("AggregateRating", page)
        image = html.fromstring(page).xpath("//img[contains(@class, 'st-photo')]/@src")[0]
        self.assertEqual(self.url_open(image).headers["Content-Type"], "image/png")
        rec.is_published = False
        self.assertNotIn("Shown to visitors", self.url_open("/st-test").text)

    def test_block_editor(self):
        self.authenticate("admin", "admin")
        page = self.url_open("/st-test").text
        self.assertIn("Sample text", page)
        self.assertIn('class="st-sample"', page)
        self._published(quote="A real one")
        page = self.url_open("/st-test").text
        self.assertIn("A real one", page)
        self.assertNotIn("Sample text", page)

    def test_block_arabic(self):
        rec = self._published(quote="English words")
        rec.with_context(lang="ar_001").quote = "كلمات عربية"
        code = self.env["res.lang"]._lang_get("ar_001").url_code
        page = self.url_open(f"/{code}/st-test").text
        self.assertIn("كلمات عربية", page)
        self.assertIn('lang="ar"', page)

    def test_page_stays_editable_and_stores_no_copy(self):
        view = self.page.view_id
        branded = view.with_context(inherit_branding=True, website_id=self.website.id)
        wrap = branded._get_view_etrees()[0].xpath("//*[@id='wrap']")[0]
        self.assertEqual(wrap.get("data-oe-model"), "ir.ui.view")
        filled = BLOCK.replace("></section>", '><div class="st-wrap"><p>Sample text: x</p></div></section>')
        view.save('<div id="wrap" class="oe_structure">%s<p>Kept</p></div>' % filled, xpath=wrap.get("data-oe-xpath"))
        self.assertIn("Kept", view.arch)
        self.assertIn("s_sameh_testimonials", view.arch)
        self.assertNotIn("Sample text", view.arch)

    def test_html_field(self):
        convert = self.env["ir.qweb.field.html"].with_user(self.public).value_to_html
        text = "<p>Before</p>%s<p>After</p>" % BLOCK.replace("></section>", ">Sample text: old copy</section>")
        out = convert(text, {})
        self.assertIn("After", out)
        self.assertNotIn("Sample text", out)
        self.assertNotIn("s_sameh_testimonials", out)
        self._published(quote="In a post")
        self.assertIn("In a post", convert(text, {}))

    def test_snippet_in_editor_panel(self):
        self.authenticate("admin", "admin")
        out = self.make_jsonrpc_request("/web/dataset/call_kw/ir.ui.view/render_public_asset", {
            "model": "ir.ui.view", "method": "render_public_asset", "args": ["website.snippets"],
            "kwargs": {"context": {"website_id": self.website.id, "lang": "en_US"}},
        })
        self.assertIn('data-snippet="s_sameh_testimonials"', out)
        self.assertIn("Sample text", out)

    # -- link

    def test_link_full(self):
        rec = self._real(quote=False)
        rec.action_create_link()
        path = "/review/%s/%s" % (rec.id, rec.access_token)
        self.assertTrue(rec.request_url.endswith(path))
        response = self._post(path, name="عميل", quote="نص كتبه العميل", lang="ar", files={
            "photo": ("a.jpg", png(fmt="JPEG", comment=b"hidden-comment"), "image/jpeg")})
        self.assertEqual(response.status_code, 200)
        self.assertIn("has been received", response.text)
        rec.invalidate_recordset()
        self.assertEqual((rec.state, rec.is_published, rec.access_token), ("received", False, False))
        self.assertTrue(rec.consent_date)
        self.assertEqual(rec.quote, "نص كتبه العميل")
        self.assertEqual(rec._quote_lang(), "ar")
        self.assertNotIn(b"hidden-comment", base64.b64decode(rec.photo))
        self.assertEqual(self.url_open(path).status_code, 404, "single use")

    def test_link_refused(self):
        rec = self._real()
        rec.action_create_link()
        path = "/review/%s/%s" % (rec.id, rec.access_token)
        self.assertEqual(self.url_open("/review/%s/wrong" % rec.id).status_code, 404)
        self.assertEqual(self.url_open("/review/999999/%s" % rec.access_token).status_code, 404)
        page = self.url_open(path)
        self.assertEqual(page.headers["Referrer-Policy"], "no-referrer")
        with mute_logger("odoo.http"):
            self.assertEqual(self._post(path, csrf_token="bad").status_code, 400)
        rec.token_expiry = fields.Datetime.now() - timedelta(minutes=1)
        self.assertEqual(self.url_open(path).status_code, 404)
        self.assertEqual(rec.quote, "Unit test text")

    def test_link_checks(self):
        rec = self._real(quote=False)
        rec.action_create_link()
        path = "/review/%s/%s" % (rec.id, rec.access_token)
        self.assertEqual(self._post(path, consent="").status_code, 400)
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
        self.assertEqual(self._post(path, files={"logo": ("a.png", svg, "image/png")}).status_code, 400)
        big = png() + b"0" * (4 * 1024 * 1024)
        self.assertEqual(self._post(path, files={"logo": ("a.png", big, "image/png")}).status_code, 400)
        self.assertEqual(rec.state, "requested")

    def test_rate_limit(self):
        self.env["ir.config_parameter"].sudo().set_param("base.login_cooldown_after", 3)
        codes = [self.url_open("/review/999999/x").status_code for _i in range(5)]
        self.assertEqual(codes, [404, 404, 404, 429, 429])
