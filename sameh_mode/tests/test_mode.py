import re

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install")
class TestMode(HttpCase):
    def setUp(self):
        super().setUp()
        self.site = self.env["website"].search([], limit=1)

    def page(self):
        self.env.flush_all()
        return self.url_open("/").text

    def test_dark_is_the_default(self):
        self.assertEqual(self.env["website"].create({"name": "New website"}).sm_mode, "dark")

    def test_can_follow_the_device(self):
        self.site.sm_mode = "auto"
        html = self.page()
        self.assertRegex(html, r'id="sm-look"[^>]*data-default="auto"')
        self.assertLess(html.index('id="sm-look"'), html.index("web.assets_frontend"), "decided before the styles")

    def test_settings_change_the_default(self):
        for mode in ("light", "auto", "dark"):
            self.env["res.config.settings"].create({"website_id": self.site.id, "sm_mode": mode}).execute()
            self.assertRegex(self.page(), r'id="sm-look"[^>]*data-default="%s"' % mode)

    def test_button_on_wide_screens_and_phones(self):
        self.assertEqual(len(re.findall(r'class="sm-switch', self.page())), 2)
        self.site.sm_switch = False
        html = self.page()
        self.assertNotIn('class="sm-switch', html)
        self.assertNotRegex(html, r'id="sm-look"[^>]*data-switch')

    def test_script_is_not_escaped(self):
        script = re.search(r'<script id="sm-look".*?</script>', self.page(), re.S)[0]
        self.assertNotRegex(script, r"&(amp|lt|gt);")
