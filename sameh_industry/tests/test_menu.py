import base64

from lxml import html as lxml_html

from odoo.tests import tagged

from odoo.addons.sameh_industry.hooks import setup_menus

from .common import IndustryCase


@tagged("post_install", "-at_install")
class TestPanelMenu(IndustryCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.root = cls.website.menu_id
        cls.root.child_id.unlink()
        cls.home, cls.services, cls.last = cls.env["website.menu"].create([
            {"name": name, "url": url, "parent_id": cls.root.id, "website_id": cls.website.id, "sequence": sequence}
            for name, url, sequence in (("Start", "/", 0), ("What I do", "/services", 1), ("Work", "/work", 2))])

    def panels(self, url="/contactus"):
        page = lxml_html.fromstring(self.get(url))
        return page, page.xpath("//header//div[contains(@class, 'si-panel')]")

    def test_setup_keeps_names_and_order(self):
        setup_menus(self.env)
        setup_menus(self.env)
        menus = self.env["website.menu"].search([("parent_id", "=", self.root.id)])
        self.assertEqual(menus.mapped("url"), ["/", "/services", "/industries", "/work"])
        self.assertEqual(self.services.name, "What I do")
        self.assertEqual(menus.mapped("sameh_dynamic"), [False, "services", "industries", False])
        self.assertEqual(menus[2].with_context(lang="ar_001").name, "القطاعات")

    def test_panel_is_live(self):
        self.services.sameh_dynamic = "services"
        page, panels = self.panels()
        self.assertEqual(len(panels), 1)
        links = panels[0].xpath(".//a/@href")
        self.assertIn("/services/test-repair", links)
        self.assertNotIn("/services/test-hidden", links)
        self.assertIn("/services", links)
        # The toggle itself is a link to the list, for search engines.
        self.assertEqual(page.xpath("//header//a[contains(@class, 'si-toggle')]/@href"), ["/services"])
        # Phone menu: the same records in a folding list.
        self.assertTrue(page.xpath("//div[@id='top_menu_collapse_mobile']//a[contains(@class, 'si-row')][@href='/services/test-repair']"))
        self.hidden.is_published = True
        # /contactus was just put in the page cache of Odoo: it must not be served from there.
        self.assertIn("/services/test-hidden", self.panels()[1][0].xpath(".//a/@href"))
        self.hidden.name = "New name"
        self.assertIn("New name", self.panels()[1][0].text_content())
        self.hidden.unlink()
        self.assertNotIn("/services/test-hidden", self.panels()[1][0].xpath(".//a/@href"))

    def test_arabic_panel(self):
        self.services.sameh_dynamic = "services"
        panel = self.panels(self.ar + "/contactus")[1][0]
        self.assertIn(self.ar + "/services/test-repair", panel.xpath(".//a/@href"))
        self.assertIn("إصلاح الاختبارات", panel.text_content())

    def test_images_reserve_their_place(self):
        self.service.image_1920 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        self.assertTrue(base64.b64decode(self.service.image_menu).startswith(b"RIFF"))
        self.services.sameh_dynamic = "services"
        images = self.panels()[1][0].xpath(".//img")
        self.assertTrue(images)
        for image in images:
            self.assertEqual((image.get("loading"), image.get("width"), image.get("height")), ("lazy", "512", "288"))

    def test_other_menus_are_untouched(self):
        self.env["website.menu"].create({
            "name": "Child", "url": "/about", "parent_id": self.last.id, "website_id": self.website.id})
        mega = self.env["website.menu"].create({
            "name": "Mega", "parent_id": self.root.id, "website_id": self.website.id, "sequence": 9,
            "mega_menu_content": "<section><p>My own mega menu</p></section>"})
        self.assertTrue(mega.is_mega_menu)
        self.services.sameh_dynamic = "services"
        page, panels = self.panels()
        self.assertEqual(len(panels), 1)
        self.assertEqual(len(page.xpath("//header//div[contains(@class, 'o_mega_menu ')]")), 1)
        self.assertTrue(page.xpath("//header//ul[contains(@class, 'dropdown-menu')]//a[@href='/about']"))
        self.assertEqual(len(page.xpath("//header//ul[@id='top_menu']/li")), 4)

    def test_menu_editor_keeps_the_panel(self):
        self.services.sameh_dynamic = "services"
        tree = self.env["website.menu"].get_tree(self.website.id)
        data = [child["fields"] for child in tree["children"]]
        self.assertFalse(any(item["is_mega_menu"] for item in data))
        for item in data:
            if item["id"] == self.services.id:
                item.update(name="Our services", sequence=9)
        self.env["website.menu"].save(self.website.id, {"data": data, "to_delete": []})
        self.assertEqual((self.services.name, self.services.sequence, self.services.url, self.services.sameh_dynamic),
                         ("Our services", 9, "/services", "services"))
        self.assertIn("Our services", self.get("/contactus"))

    def test_plain_link_when_there_is_nothing_to_show(self):
        self.services.sameh_dynamic = "industries"
        self.env["sameh.industry"].search([]).is_published = False
        page, panels = self.panels()
        self.assertFalse(panels)
        self.assertTrue(page.xpath("//ul[@id='top_menu']//a[@href='/services']"))

    def test_menu_text(self):
        Menu = self.env["website.menu"]
        self.assertEqual(Menu._si_short(self.service), "We repair tests.")
        self.service.summary = "word " * 60
        self.assertLessEqual(len(Menu._si_short(self.service)), 60)
        self.service.menu_text = "Short text"
        self.assertEqual(Menu._si_short(self.service), "Short text")
