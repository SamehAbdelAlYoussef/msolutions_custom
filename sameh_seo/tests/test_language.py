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

    def test_home_follows_the_browser(self):
        self.assertEqual(self.lands_on("/")[1], "en")
