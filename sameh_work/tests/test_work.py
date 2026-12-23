import base64
import io
import json
import re
import socket
from unittest.mock import patch

from PIL import Image

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons.sameh_seo.tests.common import SamehCase, structured_data
from odoo.addons.sameh_work.tools import capture, link


def picture(color, size=(1200, 750)):
    data = io.BytesIO()
    Image.new("RGB", size, color).save(data, "PNG")
    return base64.b64encode(data.getvalue())


@tagged("post_install", "-at_install")
class TestWork(SamehCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["sameh.case.study"].search([("id", "!=", cls.work.id)]).is_published = False
        cls.work.sequence = 1
        cls.client_record = cls.env["sameh.work.client"].create({"name": "Owner Client", "logo": picture("blue", (200, 80))})
        # What the owner does in the backend, in the order of the form.
        cls.project = cls.env["sameh.case.study"].create({
            "name": "Owner Project", "client_id": cls.client_record.id, "client_sector": "Food trade", "sequence": 2,
            "country_id": cls.env.ref("base.jo").id, "odoo_version": "17 to 19", "summary": "A short summary.",
            "image_1920": picture("red"), "url": "owner-project.example", "body": "<p>The need.</p>",
            "gallery_ids": [(0, 0, {"name": "Order screen", "image_1920": picture("green")})],
            "service_ids": [(6, 0, cls.service.ids)],
        })

    def get(self, url, status=200):
        response = self.url_open(url)
        self.assertEqual(response.status_code, status, url)
        return response.text

    def sitemap(self):
        self.env["ir.attachment"].search([("url", "=like", "/sitemap-%.xml")]).unlink()
        return self.get("/sitemap.xml")

    def test_publish_cycle(self):
        url = self.project.website_url
        self.assertEqual(url, "/work/owner-project")
        gallery = "/web/image/sameh.case.study.image/%s/image_1920" % self.project.gallery_ids.id
        self.get(url, 404)
        self.assertNotIn("Owner Project", self.get("/work"))
        self.assertNotIn(url, self.sitemap())
        hidden = self.url_open(gallery).content

        self.project.is_published = True
        self.assertIn("Owner Project", self.get("/work"))
        self.assertIn(url, self.sitemap())
        page = self.get(url)
        for text in ("Owner Client", "Food trade", "Jordan", "country_flags/jo.png", "17 to 19", "Order screen",
                     "owner-project.example", "/logo", "/services/test-repair", "The need.", "/contactus?from=/work/owner-project"):
            self.assertIn(text, page)
        self.assertEqual(page.count("<h1"), 1)
        nodes = structured_data(page)
        self.assertEqual(nodes["CreativeWork"]["name"], "Owner Project")
        self.assertIn("BreadcrumbList", nodes)
        self.assertNotEqual(self.url_open(gallery).content, hidden)

        self.project.is_published = False
        self.get(url, 404)
        self.assertNotIn("Owner Project", self.get("/work"))
        self.assertNotIn(url, self.sitemap())
        self.assertEqual(self.url_open(gallery).content, hidden)

    def test_country_follows_the_choice(self):
        self.assertEqual(self.project.country, "Jordan")
        self.assertEqual(self.project.with_context(lang="ar_001").country,
                         self.env.ref("base.jo").with_context(lang="ar_001").name)
        # A project that only has the text gets the flag.
        self.assertEqual(self.work.country_id, self.env.ref("base.eg"))
        self.work.country_id = False
        self.assertFalse(self.work.country)

    def test_filters(self):
        self.project.is_published = True
        page = self.get("/work")
        self.assertIn("/work?country=jo", page)
        self.assertIn("/work?country=eg", page)
        only = self.get("/work?country=jo")
        self.assertIn('href="/work/owner-project"', only)
        self.assertNotIn('href="/work/test-project"', only)
        self.assertRegex(only, r'<link rel="canonical" href="[^"?]*/work"')
        self.work.client_sector = "Printing"
        self.assertNotIn('href="/work/test-project"', self.get("/work?sector=food-trade"))
        # Unknown values show everything instead of an empty page.
        for query in ("country=zz", "sector=%3Cscript%3E", "country=&sector="):
            page = self.get("/work?" + query)
            self.assertIn('href="/work/test-project"', page)
            self.assertNotIn("<script>\"", page)

    def test_arabic(self):
        self.project.is_published = True
        page = self.get(self.ar + "/work/owner-project")
        self.assertIn('dir="rtl"', page)
        self.assertIn(self.env.ref("base.jo").with_context(lang="ar_001").name, page)

    def test_text_only_and_next(self):
        page = self.get("/work/test-project")
        self.assertNotIn("data-sw-live", page)
        self.assertNotIn("sw-next", page, "the only project has no next one")
        self.project.is_published = True
        self.assertEqual(self.work._sw_next(), self.project)
        self.assertEqual(self.project._sw_next(), self.work)
        self.work.url = False
        self.assertIn("sw-frame-plain", self.get("/work"))

    def test_first_images_never_overwrite(self):
        Work = self.env["sameh.case.study"].with_context(active_test=False)
        self.env["ir.config_parameter"].sudo().set_param("sameh_work.filled", "[]")
        Work.search([("slug", "in", ("tatpack", "relief-center"))]).unlink()
        mine = picture("yellow")
        tatpack, relief = Work.create([
            {"name": "TatPack", "slug": "tatpack", "image_1920": mine},
            {"name": "Relief", "slug": "relief-center"}])
        before = tatpack.image_1920
        Work._sw_fill_first_images()
        self.assertEqual(tatpack.image_1920, before)
        self.assertTrue(tatpack.scope and relief.image_1920 and relief.gallery_ids)
        # Removed by the owner: the next update leaves it removed.
        relief.write({"image_1920": False})
        relief.gallery_ids.unlink()
        Work._sw_fill_first_images()
        self.assertFalse(relief.image_1920 or relief.gallery_ids)

    def test_lead_knows_the_project(self):
        self.project.is_published = True
        base = self.base_url()
        self.authenticate(None, None)
        page = self.url_open("/contactus?from=/work/owner-project")
        self.assertEqual(page.status_code, 200)
        token = page.text.split('csrf_token: "')[1].split('"')[0]
        response = self.url_open("/website/form/crm.lead", data={
            "csrf_token": token, "name": "Similar project", "contact_name": "Test Visitor",
            "email_from": "visitor@example.com", "description": "We need the same.",
        }, headers={"Referer": base + "/contactus?from=/work/owner-project"})
        lead = self.env["crm.lead"].browse(json.loads(response.text)["id"])
        self.assertEqual(lead.ss_source_url, "/work/owner-project")
        self.assertEqual(lead.sw_case_study_id, self.project)
        lead.ss_source_url = "/ar/work/test-project"
        self.assertEqual(lead.sw_case_study_id, self.work)
        lead.ss_source_url = "/services/test-repair"
        self.assertFalse(lead.sw_case_study_id)

    # -- home page

    def home(self, projects=3):
        works = self.env["sameh.case.study"].create([{
            "name": "Home %d" % number, "url": "https://home-%d.example/" % number, "is_published": True,
            "sequence": 10 + number, "home_show": number < 3} for number in range(1, projects + 1)])
        (self.work | self.project).is_published = False
        # The websites and clients of the profile take the place of this list while there are any.
        if "sameh.profile.item" in self.env:
            self.env["sameh.profile.item"].search([]).is_published = False
            self.env["sameh.work.client"].search([]).wall_show = False
        return works

    def test_home_order_and_more(self):
        first, second, third = self.home()
        self.assertEqual(self.project.sequence, 2)
        for lang in ("", self.ar):
            page = self.get(lang + "/")
            head, more = page.split('<details class="sw-more"')
            self.assertLess(head.index("Home 1"), head.index("Home 2"))
            self.assertNotIn("Home 3", head)
            self.assertIn("/work/home-3", more)
        # Dragged in the backend: the page follows at once.
        second.sequence = 1
        page = self.get("/")
        self.assertLess(page.index("Home 2"), page.index("Home 1"))
        third.home_show = True
        self.assertNotIn('class="sw-more"', self.get("/"))
        third.is_published = False
        self.assertNotIn("Home 3", self.get("/"))
        (first | second).is_published = False
        self.assertNotIn("sw-home", self.get("/"), "no projects, no section")

    def test_new_project_goes_last(self):
        new = self.env["sameh.case.study"].create({"url": "www.some-site.example"})
        self.assertEqual((new.name, new.url), ("some-site.example", "https://www.some-site.example"))
        # The form sends the empty fields too.
        form = Form(self.env["sameh.case.study"], view="sameh_work.project_view_form")
        form.url = "form-site.example"
        self.assertEqual(form.save().slug, "form-site-example")
        new.sequence = 0
        new = self.env["sameh.case.study"].create({"name": "Last"})
        self.assertEqual(new.sequence, max(self.env["sameh.case.study"].search([("id", "!=", new.id)]).mapped("sequence")) + 10)

    def test_home_survives_the_editor(self):
        self.home()
        view = self.env.ref("sameh_theme.page_home").view_id
        website = self.env["website"].get_current_website()
        # As a one-line placeholder the section is one editable zone, like its neighbours.
        view.arch = re.sub(r'(<section class="sh-work[^>]*[^>/]>).*?</section>', r"\1</section>", view.arch, count=1, flags=re.S)
        self.assertIn("/work/home-1", self.get("/"))
        branded = view.with_context(inherit_branding=True, website_id=website.id)
        section = branded._get_view_etrees()[0].xpath("//*[@id='work']")[0]
        self.assertEqual(section.get("data-oe-model"), "ir.ui.view", "one editable zone")
        view.with_context(website_id=website.id).save(
            '<section class="sh-work o_cc o_cc2" id="work"><p>Home 1 old</p></section>', xpath=section.get("data-oe-xpath"))
        views = self.env["ir.ui.view"].with_context(active_test=False).search([("key", "=", view.key)])
        self.assertIn("o_cc2", "".join(views.mapped("arch")))
        self.assertNotIn("Home 1 old", "".join(views.mapped("arch")))
        page = self.get("/")
        self.assertIn("/work/home-1", page)
        self.assertIn("sh-work o_cc o_cc2", page)

    def test_snippet_in_editor_panel(self):
        works = self.home()
        works[0].write({"preview_state": "refused", "preview_image": picture("red", (300, 900))})
        works[1].write({"url": False, "image_1920": picture("blue")})
        works[2].preview_state = "live"
        self.authenticate("admin", "admin")
        out = self.make_jsonrpc_request("/web/dataset/call_kw/ir.ui.view/render_public_asset", {
            "model": "ir.ui.view", "method": "render_public_asset", "args": ["website.snippets"],
            "kwargs": {"context": {"website_id": self.env["website"].get_current_website().id, "lang": "en_US"}},
        })
        self.assertIn('data-snippet="s_sw_projects"', out)
        # The panel is drawn without "website": every kind of frame must work there.
        for text in ("/preview_image", "/image_1024", "data-sw-live"):
            self.assertIn(text, out)

    # -- preview

    def test_preview_in_the_page(self):
        self.project.is_published = True
        url = self.project.website_url
        self.assertNotIn("data-sw-live", self.get(url), "not checked yet")
        self.project.preview_state = "live"
        for page in (self.get(url), self.get("/work")):
            self.assertIn('data-sw-live="https://owner-project.example"', page)
            self.assertNotIn("<iframe", page.split('id="wrap"')[1].split("</main>")[0], "the script adds it")
        self.project.write({"preview_state": "refused", "preview_image": picture("red", (300, 900))})
        page = self.get(url)
        self.assertIn("/preview_image", page)
        self.assertNotIn("data-sw-live", page)
        self.assertTrue(self.project.preview_own and self.project.preview_date)
        # Another address: nothing is known about it.
        self.project.url = "https://other.example"
        self.assertEqual(self.project.preview_state, "none")

    def test_check_link(self):
        def answer(headers):
            return patch.object(link, "fetch", return_value=("https://owner-project.example/", headers, b""))
        with answer({}):
            self.project.action_check_link()
        self.assertEqual(self.project.preview_state, "live")
        with answer({"X-Frame-Options": "SAMEORIGIN"}):
            self.project.action_check_link()
        self.assertEqual(self.project.preview_state, "refused")
        self.assertIn("X-Frame-Options", self.project.preview_note)
        self.assertIn("frame-ancestors 'self' https://", self.project.preview_note)
        with patch.object(link, "fetch", side_effect=link.LinkError("unreachable", "DNS")):
            self.project.action_check_link()
        self.assertEqual(self.project.preview_state, "unreachable")
        own = self.project._sw_own_host()
        with patch.object(link, "fetch", return_value=("https://%s/" % own, {}, b"")):
            self.project._sw_check()
        self.assertEqual((self.project.preview_state, self.project.preview_reason), ("refused", "own"))

    def test_read_link(self):
        page = ('<html lang="en-GB"><head><title>Shop | Home</title><meta property="og:site_name" content="Nice Shop"/>'
                '<meta name="description" content="Sells nice things."/></head><body>Secret body</body></html>').encode()
        new = self.env["sameh.case.study"].create({"url": "https://shop.example"})
        with patch.object(link, "fetch", return_value=("https://shop.example/", {}, page)):
            new.action_read_link()
            self.assertEqual((new.name, new.summary, new.slug, new.site_lang), ("Nice Shop", "Sells nice things.", "nice-shop", "en"))
            new.write({"name": "Mine", "summary": "Mine too"})
            new.action_read_link()
            self.assertEqual((new.name, new.summary), ("Mine", "Mine too"))
        self.assertFalse(new.is_published)

    def test_refresh_preview(self):
        data = base64.b64decode(picture("green", (1200, 3000)))
        with patch.object(link, "fetch", return_value=("https://owner-project.example/", {}, b"")), \
                patch.object(capture, "can_capture", return_value=True):
            with patch.object(capture, "capture", return_value=data):
                self.project.action_refresh_preview()
            self.assertTrue(self.project.preview_image)
            self.assertFalse(self.project.preview_own)
            before = self.project.preview_image
            with patch.object(capture, "capture", return_value=None):
                self.project.action_refresh_preview()
            self.assertEqual(self.project.preview_image, before, "a failed try keeps the last picture")
        with patch.object(capture, "can_capture", return_value=False), self.assertRaises(UserError):
            self.project.action_refresh_preview()

    def test_jobs(self):
        Work = self.env["sameh.case.study"]
        self.project.write({"is_published": True, "preview_state": "refused"})
        with patch.object(type(self.env["ir.cron"]), "_commit_progress", return_value=60), \
                patch.object(link, "fetch", return_value=("https://owner-project.example/", {"X-Frame-Options": "DENY"}, b"")):
            Work._cron_check_links()
            with patch.object(capture, "can_capture", return_value=True), \
                    patch.object(capture, "capture", return_value=base64.b64decode(picture("green"))) as made:
                for _run in range(len(Work.search([("url", "!=", False)])) + 1):
                    Work._cron_refresh_previews()
        self.assertTrue(self.project.preview_checked and self.project.preview_image)
        self.assertEqual(made.call_count, len(Work.search([("url", "!=", False), ("is_published", "=", True), ("preview_own", "=", False)])),
                         "each once, then nothing is due")

    def test_ai_button_needs_the_ai_module(self):
        self.assertEqual(self.project.sw_has_ai, hasattr(type(self.project), "action_sa_improve"))
        with patch.object(link, "fetch", side_effect=link.LinkError("unreachable")):
            facts = self.project._sw_ai_facts()
        self.assertEqual((facts["client"], facts["country"]), ("Owner Client", "Jordan"))

    def test_client_is_public_only_with_a_project(self):
        public = self.env.ref("base.public_user")
        Client = self.env["sameh.work.client"].with_user(public)
        self.assertFalse(Client.search([("id", "=", self.client_record.id)]))
        self.project.is_published = True
        self.assertTrue(Client.search([("id", "=", self.client_record.id)]))


@tagged("post_install", "-at_install")
class TestLink(TransactionCase):

    def answer(self, *addresses):
        return patch.object(socket, "getaddrinfo", return_value=[(2, 1, 6, "", (address, 443)) for address in addresses])

    def refused(self, url, code):
        with self.assertRaises(link.LinkError) as caught:
            link.check_public(url)
        self.assertEqual(caught.exception.code, code, url)

    def test_only_public_addresses(self):
        for url in ("file:///etc/passwd", "ftp://a.example", "https://u:p@a.example", "https://a.example:8069", "https://", "//a"):
            self.refused(url, "address")
        for address in ("127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.1", "169.254.169.254", "0.0.0.0", "::1", "fe80::1",
                        "fd00::1", "::ffff:127.0.0.1", "100.64.0.1", "224.0.0.1"):
            with self.answer(address):
                self.refused("https://a.example", "private")
        with self.answer("8.8.8.8", "10.0.0.1"):
            self.refused("https://a.example", "private")
        with self.answer("8.8.8.8"):
            link.check_public("https://a.example")

    def test_who_may_show_it(self):
        def refusal(**headers):
            return link.refusal("https://a.example/", {key.replace("_", "-"): value for key, value in headers.items()}, "sameh.ink")
        self.assertIsNone(refusal())
        self.assertIsNone(refusal(Content_Security_Policy="upgrade-insecure-requests"))
        self.assertEqual(refusal(X_Frame_Options="SAMEORIGIN"), "X-Frame-Options")
        self.assertEqual(refusal(Content_Security_Policy="default-src *; frame-ancestors 'self'"), "frame-ancestors")
        self.assertIsNone(refusal(Content_Security_Policy="frame-ancestors 'self' https://sameh.ink", X_Frame_Options="DENY"))
        self.assertIsNone(refusal(Content_Security_Policy="frame-ancestors *"))
        self.assertEqual(link.refusal("http://a.example/", {}, "sameh.ink"), "http")
