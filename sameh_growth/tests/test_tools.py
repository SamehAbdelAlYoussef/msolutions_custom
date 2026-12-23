from odoo.tests import BaseCase, tagged

from ..tools import classify_source, clean_path, has_arabic, is_public_host, same_topic


@tagged("post_install", "-at_install")
class TestTools(BaseCase):

    def test_classify_source(self):
        for referrer, expected in {
            "https://www.google.com/": "organic",
            "https://www.google.com.sa/": "organic",
            "https://google.co.uk/search?q=x": "organic",
            "https://www.bing.com/": "organic",
            "android-app://com.google.android.googlequicksearchbox/": "organic",
            "https://gemini.google.com/app": "ai",
            "https://chatgpt.com/": "ai",
            "https://www.perplexity.ai/search/1": "ai",
            "https://copilot.microsoft.com/": "ai",
            "https://l.facebook.com/": "social",
            "https://t.co/abc": "social",
            "https://mail.google.com/": "referral",
            "https://google.com.evil.net/": "referral",
            "https://notchatgpt.com/": "referral",
            "https://some-blog.net/post": "referral",
            "https://sameh.ink/services": "unknown",
            "http://[broken": "direct",
            "": "direct",
        }.items():
            with self.subTest(referrer=referrer):
                self.assertEqual(classify_source(referrer, "sameh.ink"), expected)
        self.assertEqual(classify_source("", utm_source="chatgpt.com"), "ai")
        self.assertEqual(classify_source("https://www.google.com/", utm_source="google", utm_medium="cpc"), "paid")
        self.assertEqual(classify_source("", utm_source="partner"), "referral")

    def test_clean_path(self):
        self.assertEqual(clean_path("https://a.b/ar/services/x/?q=1#f", ["ar", "en"]), "/services/x")
        self.assertEqual(clean_path("https://a.b/ar", ["ar"]), "/")
        self.assertEqual(clean_path("/arabic", ["ar"]), "/arabic")

    def test_is_public_host(self):
        for host in ("sameh.ink", "www.sameh.ink"):
            self.assertTrue(is_public_host(host), host)
        for host in ("", "localhost", "127.0.0.1", "192.168.1.5", "8.8.8.8", "::1", "my-pc", "odoo.local",
                     "site.test", "www.example.com", "staging.sameh.ink", "test.sameh.ink", "dev2.sameh.ink"):
            self.assertFalse(is_public_host(host), host)

    def test_topics(self):
        self.assertTrue(same_topic("odoo support services", "Odoo support"))
        self.assertTrue(same_topic("دعم اودو الفني", "الدعم الفني أودو"))
        self.assertFalse(same_topic("odoo pos printer setup", "Odoo support"))
        self.assertFalse(same_topic("", "Odoo"))
        self.assertTrue(has_arabic("خدمة"))
        self.assertFalse(has_arabic("Service، 123"))
