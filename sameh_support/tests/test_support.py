import io
import re
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.addons.base.models.ir_mail_server import IrMail_Server

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


@tagged("post_install", "-at_install")
class TestSupport(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # No email leaves the machine: Odoo already mocks smtp in tests, this makes it certain.
        cls.startClassPatcher(patch.object(IrMail_Server, "_connect__", side_effect=AssertionError("no smtp")))
        website = cls.env["website"].search([], limit=1)
        english = cls.env["res.lang"]._activate_lang("en_US")
        website.write({"language_ids": [(4, english.id)], "default_lang_id": english.id})
        website.auth_signup_uninvited = "b2c"  # Odoo's "Free sign up" setting
        cls.Ticket = cls.env["helpdesk.ticket"]
        # tickets that were already in this database do not count in the tests
        cls.Ticket.search([("support_source", "!=", False)]).support_source = False
        cls.category = cls.env.ref("sameh_support.category_slow")
        cls.portal = new_test_user(cls.env, login="sp_portal", groups="base.group_portal",
                                   name="Known Person", email="known@example.com")

    def _post(self, files=(), **values):
        page = self.url_open("/support").text
        data = {
            "csrf_token": re.search(r'name="csrf_token" value=["\']([^"\']+)', page).group(1),
            "category": self.category.id, "urgency": "3", "odoo_version": "18",
            "name": "New Visitor", "email": "Visitor@Example.com", "company": "Example Co",
            "subject": "Sales list is slow", "description": "Line one\n<b>Line two</b>", "fax": "",
        }
        data.update(values)
        return self.url_open("/support/ticket", data=data, files=[("attachment", f) for f in files] or None)

    def _tickets(self):
        return self.Ticket.search([("support_source", "!=", False)])

    def test_page_and_menu(self):
        page = self.env.ref("sameh_support.page_support")
        self.assertEqual(page.url, "/support")
        menu = self.env.ref("sameh_support.menu_support")
        self.assertEqual((menu.sequence, menu.url), (35, "/support"))
        html = self.url_open("/support").text
        self.assertIn('action="/support/ticket"', html)
        for field in ("category", "urgency", "name", "email", "company", "odoo_version",
                      "subject", "description", "attachment"):
            self.assertRegex(html, rf'<(input|select|textarea)[^>]* name="{field}"')
        self.assertIn(page.website_meta_description[:40], html)
        for url in re.findall(r'class="sp-articles".*?</div>', html, re.S):
            for href in re.findall(r'href="([^"]+)"', url):
                self.assertEqual(self.url_open(href).status_code, 200, href)

    def test_full_cycle(self):
        before = self.env["mail.mail"].search([])
        response = self._post(files=[("screen.png", io.BytesIO(PNG), "image/png"),
                                     ("server.log", io.BytesIO(b"Traceback"), "text/plain")])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.url.endswith("/support/received"))
        ticket = self._tickets()
        self.assertEqual(len(ticket), 1)
        self.assertIn(ticket.number, response.text)
        self.assertNotIn(f"/my/ticket/{ticket.id}", response.text)
        self.assertEqual(ticket.channel_id.name, "Website")
        self.assertEqual((ticket.priority, ticket.odoo_version, ticket.category_id), ("3", "18", self.category))
        self.assertEqual((ticket.partner_id.name, ticket.partner_id.email), ("New Visitor", "visitor@example.com"))
        self.assertEqual(ticket.partner_id.company_name, "Example Co")
        self.assertIn("&lt;b&gt;", str(ticket.description))
        self.assertEqual(sorted(ticket.attachment_ids.mapped("name")), ["screen.png", "server.log"])
        self.assertFalse(any(ticket.attachment_ids.mapped("public")))
        # nobody without the token or an account gets in
        self.assertNotIn("Sales list is slow", self.url_open(f"/my/ticket/{ticket.id}").text)

        # the owner sees it and answers
        admin = self.env.ref("base.user_admin")
        self.assertIn(admin.partner_id, ticket.message_partner_ids)
        own = ticket.with_user(admin)
        self.assertIn(ticket, self.Ticket.with_user(admin).search([("unattended", "=", True)]))
        own.stage_id = self.env.ref("helpdesk_mgmt.helpdesk_ticket_stage_in_progress")
        own.message_post(body="I need the module list.", message_type="comment", subtype_xmlid="mail.mt_comment",
                         partner_ids=ticket.partner_id.ids)
        mail = (self.env["mail.mail"].search([]) - before).filtered(
            lambda m: "I need the module list." in (m.body_html or "") and ticket.partner_id in m.recipient_ids)
        self.assertTrue(mail, "the reply is prepared for the customer")

        # the customer follows the link in that email, creates the account, sees the ticket
        link = next(u for u in re.findall(r'href="([^"]+)"', mail[0].body_html) if "auth_signup_token" in u)
        query = parse_qs(urlsplit(link.replace("&amp;", "&")).query)
        token = query["auth_signup_token"][0]
        # the link alone already opens this one ticket, without an account
        self.assertIn("Sales list is slow", self.url_open(
            f"/my/ticket/{ticket.id}?access_token={query['access_token'][0]}").text)
        self.env["res.users"].sudo().signup(
            {"login": "visitor@example.com", "name": "New Visitor", "password": "Str0ng-visitor-1"}, token)
        user = self.env["res.users"].search([("login", "=", "visitor@example.com")])
        self.assertEqual(user.partner_id, ticket.partner_id)
        self.authenticate("visitor@example.com", "Str0ng-visitor-1")
        self.assertIn(ticket.number, self.url_open("/my/tickets").text)
        detail = self.url_open(f"/my/ticket/{ticket.id}")
        self.assertIn("Sales list is slow", detail.text)
        self.assertIn("ticket_close_buttons", detail.text)
        self.assertRegex(detail.text, rf'<h2[^>]*data-id="number"[^>]*>\s*(<span>)?{ticket.number}')

        # and closes it
        done = self.env.ref("helpdesk_mgmt.helpdesk_ticket_stage_done")
        self.url_open(f"/ticket/close?ticket_id={ticket.id}&stage_id={done.id}")
        self.env.invalidate_all()
        self.assertTrue(ticket.closed)
        self.assertTrue(ticket.closed_date)

    def test_known_address_is_not_revealed(self):
        phone = "+20 100 000 0000"
        self.portal.partner_id.phone = phone
        known = self._post(email="KNOWN@example.com", name="Somebody Else")
        first = self._tickets()
        unknown = self._post(email="nobody@example.com", name="Somebody Else")
        second = self._tickets() - first
        self.assertEqual(first.partner_id, self.portal.partner_id)
        self.assertEqual(self.portal.partner_id.name, "Known Person")

        def main(response, number):
            text = re.search(r'<div id="wrap".*?</section>', response.text, re.S).group(0)
            return text.replace(number, "N")
        self.assertEqual(main(known, first.number), main(unknown, second.number))
        self.assertNotIn(phone, known.text)
        self.assertNotIn("Known Person", known.text)

    def test_signed_in_customer(self):
        self.authenticate("sp_portal", "sp_portal")
        self.assertIn('/my/tickets"', self.url_open("/support").text)
        response = self._post(email="other@example.com", name="Other")
        ticket = self._tickets()
        self.assertEqual(ticket.partner_id, self.portal.partner_id)
        self.assertEqual(ticket.partner_email, "known@example.com")
        self.assertTrue(response.url.endswith(f"/my/ticket/{ticket.id}"))

    def test_refused(self):
        def bad(**values):
            response = self._post(**values)
            self.assertEqual(response.status_code, 422, values)
            self.assertFalse(self._tickets(), values)
            return response.text
        self.assertIn("Line one", bad(email="not-an-email"))  # what was typed stays
        bad(name="")
        bad(subject="  ")
        bad(description="x" * 5001)
        bad(category="999999")
        bad(category="abc")
        bad(urgency="9")
        bad(odoo_version="12")
        bad(files=[("page.html", io.BytesIO(b"<script>1</script>"), "text/html")])
        bad(files=[("page.svg", io.BytesIO(b"<svg/>"), "image/svg+xml")])
        bad(files=[("fake.png", io.BytesIO(b"MZ\x90\x00"), "image/png")])
        bad(files=[("fake.txt", io.BytesIO(b"MZ\x90\x00"), "text/plain")])
        bad(files=[(f"{n}.txt", io.BytesIO(b"a"), "text/plain") for n in range(6)])
        bad(files=[("big.txt", io.BytesIO(b"a" * (10 * 1024 * 1024 + 1)), "text/plain")])

    def test_robots(self):
        self.assertTrue(self._post(fax="123").url.endswith("/support/received"))
        self.assertEqual(self._post(csrf_token="wrong").status_code, 400)
        with patch.object(self.env.registry["ir.http"], "_verify_recaptcha_token", return_value="is_bot"):
            self.assertEqual(self._post().status_code, 422)
        self.assertFalse(self._tickets())

    def test_rate_limit(self):
        for number in range(6):
            self.assertEqual(self._post(email=f"v{number}@example.com").status_code, 200)
        self.assertEqual(self._post(email="v7@example.com").status_code, 422)
        self.assertEqual(len(self._tickets()), 6)

    def test_articles_only_when_published(self):
        website = self.env["website"].search([], limit=1)
        self.category.support_articles = "nothing.here, 99999999, base.main_company"
        types = {t["id"]: t["articles"] for t in website.support_problem_types()}
        self.assertEqual(types[self.category.id], [])
        if "blog.post" not in self.env:
            return
        blog = self.env["blog.blog"].create({"name": "Help"})
        post = self.env["blog.post"].create({"name": "Slow Odoo", "blog_id": blog.id})
        self.category.support_articles = str(post.id)
        self.assertFalse(website._support_posts(self.category.support_articles))
        post.is_published = True
        self.assertEqual(website._support_posts(self.category.support_articles), post)

    def test_offers_choose_the_problem(self):
        html = self.url_open("/support").text
        keys = set(re.findall(r'href="/support\?problem=(\w+)#ticket"', html))
        self.assertEqual(keys, {"service", "error", "server", "slow", "access", "change"})
        for key in keys:
            picked = re.findall(r'<input[^>]*name="category"[^>]*checked[^>]*>', self.url_open(f"/support?problem={key}").text)
            self.assertEqual(len(picked), 1, key)
            self.assertIn(f'data-key="{key}"', picked[0])
        self.assertNotRegex(self.url_open("/support?problem=zzz").text, r'<input[^>]*name="category"[^>]*checked')

    def test_visitors_cannot_write_stages(self):
        stage = self.env.ref("helpdesk_mgmt.helpdesk_ticket_stage_new")
        visitor = stage.with_user(self.env.ref("base.public_user"))
        self.assertTrue(visitor.has_access("read"))
        for operation in ("write", "create", "unlink"):
            self.assertFalse(visitor.has_access(operation), operation)
