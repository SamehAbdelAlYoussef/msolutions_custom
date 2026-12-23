from odoo.tests import HttpCase, tagged

BROWSER = {"User-Agent": "Mozilla/5.0 Chrome/130", "Accept-Language": "en-US,en;q=0.9"}


@tagged("post_install", "-at_install")
class TestLanguage(HttpCase):
    def setUp(self):
        super().setUp()
        self.env["res.lang"]._activate_lang("ar_001")
        site = self.env["website"].search([], limit=1)
        site.language_ids = self.env["res.lang"].search([("code", "in", ("ar_001", "en_US"))])
        site.default_lang_id = self.env["res.lang"]._lang_get("ar_001")
        self.env.flush_all()
        self.env.registry.clear_all_caches()

    def lands_on(self, url):
        self.opener.cookies.clear()
        answer = self.url_open(url, headers=BROWSER)
        self.assertEqual(answer.status_code, 200)
        return answer.url.split("/", 3)[3], answer.text.split('lang="', 1)[1][:2]

    def test_a_search_result_keeps_its_language(self):
        self.assertEqual(self.lands_on("/services"), ("services", "ar"))
        self.assertEqual(self.lands_on("/en/services"), ("en/services", "en"))

    def test_home_opens_in_the_default_language(self):
        self.assertEqual(self.lands_on("/"), ("", "ar"))
        self.assertEqual(self.lands_on("/en")[1], "en")
        # A visitor who chose English keeps it.
        self.url_open("/en/services", headers=BROWSER)
        self.assertIn('lang="en', self.url_open("/", headers=BROWSER).text[:300])

    def test_a_browser_language_that_is_not_installed(self):
        # Only a website with its own domain is looked up by a record that has to be read.
        self.env["website"].search([], limit=1).domain = self.base_url()
        self.env.flush_all()
        for language in ("ar", "ar-EG,ar;q=0.9,en;q=0.8", "fr-FR"):
            for url in ("/", "/services", "/en/services", "/contactus", "/robots.txt", "/web/login"):
                self.opener.cookies.clear()
                self.env.invalidate_all()
                self.env.registry.clear_all_caches()  # like a server process that has just started
                answer = self.url_open(url, headers={**BROWSER, "Accept-Language": language})
                self.assertEqual(answer.status_code, 200, (language, url))

    def test_https_in_the_files_for_search_engines(self):
        site = self.env["website"].search([], limit=1)
        for scheme in ("https", "http"):
            site.domain = scheme + "://" + self.base_url().split("//")[1]
            self.env.flush_all()
            self.assertIn("Sitemap: %s/sitemap.xml" % site.domain, self.url_open("/robots.txt").text)
            sitemap = self.url_open("/sitemap.xml").text
            self.assertIn("<loc>%s/services</loc>" % site.domain, sitemap)
            self.assertEqual("http://" in sitemap.replace("http://www.sitemaps.org", "").replace("http://www.w3.org", ""), scheme == "http")
