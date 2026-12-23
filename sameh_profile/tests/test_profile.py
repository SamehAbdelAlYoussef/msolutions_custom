from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, tagged

from odoo.addons.sameh_work.tools import capture


@tagged("post_install", "-at_install")
class TestProfile(HttpCase):
    def setUp(self):
        super().setUp()
        self.Item = self.env["sameh.profile.item"]

    def page(self, url):
        self.env.flush_all()
        self.env.registry.clear_cache("templates")
        answer = self.url_open(url)
        self.assertEqual(answer.status_code, 200)
        return answer.text

    def test_first_content(self):
        websites, clients = self.Item._pr_items(home=True)
        self.assertEqual((len(websites), len(clients)), (6, 12))
        self.assertEqual(clients.filtered(lambda client: not client.logo).mapped("name"), ["Touch Kitchens", "Minicash Furniture"])
        self.assertTrue(all(websites.mapped("picture")) and all(websites.mapped("open_link")))

    def test_both_pages(self):
        for url in ("/", "/profile"):
            html = self.page(url)
            for text in ("Qasswara", "iFruit", 'id="websites"', 'id="clients"', 'alt="SIDI Furniture"', 'href="https://qasswara.com"'):
                self.assertIn(text, html)
            for hidden in ('erp-ifruit.com', "touchkitchens.com"):
                self.assertNotIn(hidden, html)
        self.assertEqual(self.page("/profile").count("<h1"), 1)

    def test_choices_of_the_owner(self):
        item = self.Item.create({"name": "Shop of Tests", "url": "shop.example.com", "home_show": False})
        self.assertEqual((item.url, item.open_link), ("https://shop.example.com", True))
        self.assertNotIn("Shop of Tests", self.page("/"))
        self.assertIn("Shop of Tests", self.page("/profile"))
        item.is_published = False
        self.assertNotIn("Shop of Tests", self.page("/profile"))

    def test_menu(self):
        profile = self.env["website"].search([], limit=1).menu_id.child_id.filtered(lambda menu: menu.child_id and menu.child_id[0].url.startswith("/profile"))
        self.assertEqual(profile.child_id.mapped("url"), ["/profile#offer", "/profile#websites", "/profile#clients", "/work", "/about"])

    def test_offer(self):
        for url in ("/", "/profile"):
            html = self.page(url)
            self.assertEqual(html.count('id="offer"'), 1)
            self.assertIn("/services/odoo-implementation", html[html.index('class="pr-steps"'):])
        self.env["sameh.profile.offer"].search([]).is_published = False
        self.assertNotIn('class="pr-steps"', self.page("/"), "The explanation stays, without the steps.")

    def test_client(self):
        client = self.env["sameh.work.client"].create({"name": "Client of Tests"})
        self.assertNotIn("Client of Tests", self.page("/profile"), "a client shows only when the owner asks")
        client.wall_show = True
        self.assertIn("Client of Tests", self.page("/"))
        client.home_show = False
        self.assertNotIn("Client of Tests", self.page("/"))
        with self.assertRaises(ValidationError):
            client.logo_color = "red;position:fixed"

    def test_nothing_to_show(self):
        self.Item.search([]).is_published = False
        self.env["sameh.work.client"].search([]).wall_show = False
        self.assertNotIn('class="pr-card', self.page("/"))

    def test_camera(self):
        item = self.Item.search([], limit=1)
        before = item.picture
        with patch.object(capture, "can_capture", return_value=False), self.assertRaises(UserError):
            item.action_take_picture()
        self.assertEqual(item.picture, before)
