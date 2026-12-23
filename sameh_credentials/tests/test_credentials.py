import json

from lxml import html

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged

IDS = ["au35thvtgzut", "isqjyopz5qr4", "psaeo8w5ijpu", "qoakc3yu3r7u"]


@tagged("post_install", "-at_install")
class TestCredentials(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Credential = cls.env["sameh.credential"]
        cls.four = cls.Credential.browse([
            cls.env.ref("sameh_credentials.credential_%s" % name).id
            for name in ("claude_code", "agent_skills", "claude_api", "mcp")])
        cls.Credential.search([("id", "not in", cls.four.ids)]).active = False
        cls.four.write({"is_published": True, "show_on_home": True})
        cls.website = cls.env["website"].search([], limit=1)
        cls.website.ss_person_name = "Test Person"
        cls.env.ref("base.lang_en").active = True
        cls.home = cls.env.ref("sameh_theme.home")
        cls.url = "/sc-home"
        view = cls.home.copy({"key": "sameh_credentials.test_home", "website_id": cls.website.id})
        cls.env.ref("sameh_credentials.home").copy({"inherit_id": view.id, "key": "sameh_credentials.test_child"})
        cls.page = cls.env["website.page"].create({
            "url": cls.url, "view_id": view.id, "is_published": True, "website_id": cls.website.id})

    def _tree(self, url):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def _person(self, tree):
        people = []

        def walk(node):
            if isinstance(node, dict):
                if node.get("@type") == "Person":
                    people.append(node)
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for value in node:
                    walk(value)
        for script in tree.xpath("//script[@type='application/ld+json']"):
            walk(json.loads(script.text))
        self.assertEqual(len(people), 1)
        self.assertTrue(people[0]["@id"].endswith("/#person"))
        return people[0]

    def test_data(self):
        self.assertEqual(self.four.mapped("credential_id"), IDS)
        for record in self.four:
            self.assertEqual(record.verify_url, "https://verify.skilljar.com/c/" + record.credential_id)
            self.assertEqual(record.year, 2026)
        self.assertFalse(self.four[1].date_issued)
        self.assertEqual(self.four[1]._date_label(), "2026")
        self.assertEqual(self.four[2]._date_label(), "1 April 2026")

    def test_checks(self):
        for url in ("javascript:alert(1)", "verify.example.com", "ftp://example.com/x", "https://", "https://a b"):
            with self.assertRaises(ValidationError, msg=url):
                self.four[0].verify_url = url
        with self.assertRaises(ValidationError):
            self.four[1].year = 26
        with self.assertRaises(ValidationError):
            self.four[0].year = 2020

    def test_rights(self):
        public = self.env.ref("base.public_user")
        self.four[0].is_published = False
        self.assertEqual(self.Credential.with_user(public)._visible(), self.four[1:])
        with self.assertRaises(AccessError):
            self.four[1].with_user(public).name = "X"

    def test_home(self):
        tree = self._tree(self.url)
        sections = tree.xpath("//div[@id='wrap']/section")
        names = [s.get("data-name") for s in sections[:3]]
        self.assertEqual(names, ["Hero", "Certificates", "Odoo Apps"])
        links = sections[1].xpath(".//a")
        self.assertEqual([a.get("href").rsplit("/", 1)[1] for a in links], IDS)
        for link in links:
            self.assertEqual((link.get("target"), link.get("rel")), ("_blank", "noopener"))
        self.assertIn("4 certificates from Anthropic", sections[1].text_content())

    def test_change_reaches_cached_page(self):
        self._tree(self.url)
        self.four[0].show_on_home = False
        self.env.flush_all()
        section = self._tree(self.url).xpath("//section[@data-name='Certificates']")[0]
        self.assertEqual(len(section.xpath(".//a")), 3)
        self.four.write({"show_on_home": False})
        self.assertFalse(self._tree(self.url).xpath("//section[@data-name='Certificates']"))

    def test_logo(self):
        src = self._tree(self.url).xpath("//img[contains(@class,'sc-mark')]/@src")[0]
        response = self.url_open(src)
        self.assertEqual(response.status_code, 200)
        self.assertIn("image/svg+xml", response.headers["Content-Type"])
        self.assertIn(b"#D97757", response.content)

    def test_about(self):
        about = self.env["sameh.page"]._ss_get("about")
        about.is_published = True
        self.four[0].show_on_home = False
        tree = self._tree("/about")
        self.assertEqual(len(tree.xpath("//section[@id='certificates']//li")), 4)
        self.assertEqual(len(self._person(tree)["hasCredential"]), 4)

    def test_jsonld_home(self):
        # The page the theme put at "/", as visitors get it
        self.website.homepage_url = False
        node = self._person(self._tree("/"))["hasCredential"]
        self.assertEqual([n["identifier"] for n in node], IDS)
        self.assertEqual(node[0]["@type"], "EducationalOccupationalCredential")
        self.assertEqual(node[0]["recognizedBy"]["name"], "Anthropic")
        self.assertEqual(node[0]["url"], self.four[0].verify_url)
        self.assertEqual(node[1]["dateCreated"], "2026")

    def test_editor_copy(self):
        """Editing the generic home page copies it: the section must follow."""
        view = self.home.with_context(website_id=self.website.id)
        old = self.env["ir.ui.view"].search([("key", "=", self.home.key), ("website_id", "=", self.website.id)])
        if not old:
            view.write({"arch": view.arch.replace("How we work together", "How we work, edited")})
        page = self.env["ir.ui.view"].search([("key", "=", self.home.key), ("website_id", "=", self.website.id)])
        self.assertEqual(len(page), 1)
        combined = page.with_context(website_id=self.website.id)._get_combined_arch()
        self.assertEqual(len(combined.xpath("//section[@data-name='Certificates']")), 1)

    def test_hero_removed(self):
        view = self.page.view_id
        tree = html.fromstring(view.arch)
        arch = view.arch.replace('class="sh-hero o_cc o_cc1"', 'class="s_banner"')
        self.assertNotEqual(arch, view.arch)
        self.assertTrue(len(tree))
        view.arch = arch
        names = [s.get("data-name") for s in self._tree(self.url).xpath("//div[@id='wrap']/section")]
        self.assertEqual(names[:2], ["Hero", "Certificates"])

    def test_save_stores_no_copy(self):
        child = self.page.view_id.inherit_children_ids
        # The address the website editor sends back when it saves this section
        branded = self.page.view_id.with_context(inherit_branding=True, website_id=self.website.id)
        node = branded._get_view_etrees()[0].xpath("//section[@data-name='Certificates']")[0]
        self.assertEqual(node.get("data-oe-id"), str(child.id))
        section = '<section class="s_sameh_credentials o_cc o_cc1" data-name="Certificates"><div>Old copy</div></section>'
        child.save(section, xpath=node.get("data-oe-xpath"))
        self.assertIn("s_sameh_credentials", child.arch)
        self.assertNotIn("Old copy", child.arch)

    def test_html_field(self):
        convert = self.env["ir.qweb.field.html"].value_to_html
        out = convert('<p>Before</p><section class="s_sameh_credentials">Old</section><p>After</p>', {})
        self.assertIn(IDS[0], out)
        self.assertIn("After", out)
        self.assertNotIn(">Old<", out)

    def test_snippet_in_editor_panel(self):
        panel = self.env.ref("website.snippets")._get_combined_arch()
        self.assertTrue(panel.xpath("//t[@t-snippet='sameh_credentials.s_sameh_credentials']"))
        # The panel renders blocks without the website variables
        out = self.env["ir.qweb"]._render("sameh_credentials.s_sameh_credentials")
        self.assertIn(IDS[0], out)

    def test_no_false_claims(self):
        text = self._tree(self.url).xpath("//section[@data-name='Certificates']")[0].text_content().lower()
        self.assertIn("certificate of completion", text)
        for word in ("partner", "certified", "employee", "endorse"):
            self.assertNotIn(word, text)
