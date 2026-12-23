import os
from unittest.mock import patch
from urllib.robotparser import RobotFileParser

from odoo.tests import HttpCase, tagged

from ..models import website as website_module


@tagged("post_install", "-at_install")
class TestCrawlers(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].get_current_website()
        cls.arabic = cls.env["res.lang"]._activate_lang("ar_001")
        cls.website.write({"domain": False, "robots_txt": False, "language_ids": [(4, cls.arabic.id)]})

    def _robots(self):
        text = self.url_open("/robots.txt").text
        parser = RobotFileParser()
        # Python ends a group at an empty line. The standard (RFC 9309) and the
        # search engines do not.
        parser.parse([line for line in text.splitlines() if line.strip()])
        return text, parser

    def test_robots_defaults(self):
        text, parser = self._robots()
        for name in (*website_module.ANSWER_CRAWLERS, *website_module.TRAINING_CRAWLERS.values()):
            self.assertIn("User-agent: %s\n" % name, text + "\n")
            self.assertTrue(parser.can_fetch(name, "/services"), name)

    def test_robots_owner_choice(self):
        self.website.write({"sg_allow_gptbot": False, "robots_txt": "Disallow: /secret/"})
        text, parser = self._robots()
        self.assertFalse(parser.can_fetch("GPTBot", "/services"))
        self.assertTrue(parser.can_fetch("OAI-SearchBot", "/services"))
        self.assertTrue(parser.can_fetch("ClaudeBot", "/services"))
        # The general rule is valid for the crawlers with their own group too.
        for name in ("Googlebot", "OAI-SearchBot", "ClaudeBot"):
            self.assertFalse(parser.can_fetch(name, "/secret/x"), name)
        self.assertEqual(text.count("Disallow: /secret/"), 2)

    def test_robots_owner_group_wins(self):
        self.website.robots_txt = "User-agent: ccbot\nDisallow: /\n\nUser-agent: *\nDisallow: /b"
        text, parser = self._robots()
        self.assertNotIn("User-agent: CCBot", text)
        self.assertFalse(parser.can_fetch("CCBot", "/services"))
        self.assertFalse(parser.can_fetch("GPTBot", "/b"))

    def test_robots_shared_group(self):
        general, named = self.website._sg_split_robots(
            "User-agent: *\nUser-agent: Foo\nDisallow: /a\n\nUser-agent: Bar # note\nDisallow: /b")
        self.assertEqual(general, ["Disallow: /a"])
        self.assertEqual(named, {"*", "foo", "bar"})

    def test_robots_other_domain(self):
        self.website.domain = "https://sameh.ink"
        text, parser = self._robots()
        self.assertNotIn("OAI-SearchBot", text)
        self.assertFalse(parser.can_fetch("OAI-SearchBot", "/"))

    def test_llms_txt(self):
        self.env["sameh.service"].create([
            {"name": "Llms Test [One]", "slug": "llms-one", "summary": "Line\nbreak", "is_published": True},
            {"name": "Llms Hidden", "slug": "llms-hidden"}])
        blog = self.env["blog.blog"].create({"name": "B"})
        self.env["blog.post"].create([
            {"name": "Llms Now", "blog_id": blog.id, "is_published": True},
            {"name": "Llms Later", "blog_id": blog.id, "is_published": True, "post_date": "2099-01-01"}])
        response = self.url_open("/llms.txt")
        self.assertEqual(response.headers["Content-Type"], "text/plain; charset=utf-8")
        self.assertIn("- [Llms Test (One)](", response.text)
        self.assertIn("/services/llms-one): Line break", response.text)
        self.assertIn("Llms Now", response.text)
        self.assertNotIn("Llms Hidden", response.text)
        self.assertNotIn("Llms Later", response.text)
        self.website.sg_llms_txt = False
        self.assertEqual(self.url_open("/llms.txt").status_code, 404)

    def test_sitemap(self):
        blog = self.env["blog.blog"].create({"name": "Map"})
        post = self.env["blog.post"].create({"name": "Map Post", "blog_id": blog.id, "is_published": True})
        code = self.arabic.url_code
        pages = {page["loc"]: page for page in self.website.with_context(website_id=self.website.id)._enumerate_pages()}
        for path in (post.website_url, "/blog", "/consultation"):
            for loc in (path, "/%s%s" % (code, path)):
                self.assertTrue(pages[loc].get("lastmod"), loc)
        self.assertIn("/%s" % code, pages, "Home page in Arabic")
        self.assertFalse([loc for loc in pages if loc.endswith(("/feed", "/website/info"))])
        self.assertTrue(all(page["loc"].startswith("/blog") for page in self.website._enumerate_pages("/blog")),
                        "The link search of the editor stays as in Odoo")

    def test_tag_pages_noindex(self):
        blog = self.env["blog.blog"].create({"name": "Tags"})
        tag = self.env["blog.tag"].create({"name": "One tag"})
        post = self.env["blog.post"].create({
            "name": "Tagged", "blog_id": blog.id, "is_published": True, "tag_ids": tag.ids})
        slug = self.env["ir.http"]._slug
        for path in ("/blog/tag/%s" % slug(tag), "/%s/blog/%s/tag/%s" % (self.arabic.url_code, slug(blog), slug(tag))):
            self.assertEqual(self.url_open(path).headers.get("X-Robots-Tag"), "noindex, follow", path)
        self.assertEqual(self.url_open("/website/info").headers.get("X-Robots-Tag"), "noindex, follow")
        self.assertNotIn("X-Robots-Tag", self.url_open(post.website_url).headers)

    def test_indexnow_key_file(self):
        self.assertFalse(self.website.sg_indexnow, "Off by default")
        self.website.sg_indexnow = True
        key = self.website.sg_indexnow_key
        self.assertRegex(key, r"^[0-9a-f]{32}$")
        self.assertEqual(self.url_open("/%s.txt" % key).text, key)
        self.website.sg_indexnow = False
        self.assertEqual(self.url_open("/%s.txt" % key).status_code, 404)

    def test_indexnow_never_from_here(self):
        website = self.website
        website.write({"sg_indexnow": True, "domain": "https://sameh.ink"})
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("web.base.url", "https://sameh.ink")
        ICP.search([("key", "=", "database.is_neutralized")]).unlink()
        self.env["sameh.service"].create({"name": "Now", "slug": "indexnow-one", "is_published": True})
        with patch.object(website_module.requests, "post") as post:
            website._sg_indexnow_send()
            self.assertFalse(post.called, "Tests never send")
            with patch.object(website_module.odoo_module, "current_test", False), \
                    patch.dict(website_module.tools.config.options, {"test_enable": False}):
                website._sg_indexnow_send()
                self.assertFalse(post.called, "Not marked as the live server")
                with patch.dict(os.environ, {website_module.INDEXNOW_ENV: "1"}):
                    for domain, base in (("http://localhost:8069", "https://sameh.ink"),
                                         ("https://sameh.ink", "http://localhost:8069"),
                                         ("https://staging.sameh.ink", "https://sameh.ink")):
                        website.domain = domain
                        ICP.set_param("web.base.url", base)
                        website._sg_indexnow_send()
                        self.assertFalse(post.called, (domain, base))
                    website.domain = "https://sameh.ink"
                    ICP.set_param("web.base.url", "https://sameh.ink")
                    ICP.set_param("database.is_neutralized", "True")
                    website._sg_indexnow_send()
                    self.assertFalse(post.called, "Neutralized copy")
                    ICP.set_param("database.is_neutralized", False)
                    post.return_value.status_code = 200
                    website._sg_indexnow_send()
                    self.assertTrue(post.called)
                    self.assertIn("https://sameh.ink/services/indexnow-one", post.call_args.kwargs["data"])
