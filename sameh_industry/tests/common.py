from odoo.addons.sameh_seo.tests.common import SamehCase


class IndustryCase(SamehCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.industry, cls.draft = cls.env["sameh.industry"].create([{
            "name": "Test Bakeries", "slug": "test-bakeries", "summary": "Ovens and orders.", "is_published": True,
            "website_meta_title": "Bakery title", "website_meta_description": "Bakery description",
            "problems": "<ul><li>Bread is late.</li></ul>", "coverage": "<ul><li>Production orders.</li></ul>",
            "body": "<h2>Start here</h2><p>One order.</p>",
            "service_ids": [(6, 0, (cls.service + cls.hidden).ids)], "case_study_ids": [(6, 0, cls.work.ids)],
            "faq_ids": [(0, 0, {"name": "Is it fast?", "answer": "<p>It depends.</p>"})],
        }, {"name": "Draft Industry", "slug": "test-draft-industry"}])
        cls.industry.update_field_translations("name", {"ar_001": "مخابز الاختبار"})

    def get(self, url, status=200):
        # Odoo sends a returning visitor to the language of the last visit.
        self.opener.cookies.pop("frontend_lang", None)
        response = self.url_open(url, allow_redirects=False)
        self.assertEqual(response.status_code, status, url)
        return response.text
