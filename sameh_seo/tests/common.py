import json
import re

from odoo.tests import HttpCase

LD_RE = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def structured_data(html):
    """All JSON-LD nodes of a page. Fails when one of them is not valid JSON."""
    nodes = []
    for text in LD_RE.findall(html):
        nodes += json.loads(text)["@graph"]
    return {node["@type"]: node for node in nodes}


class SamehCase(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.lang_en = cls.env["res.lang"]._activate_lang("en_US")
        cls.lang_ar = cls.env["res.lang"]._activate_lang("ar_001")
        cls.website = cls.env["website"].search([], limit=1)
        cls.website.write({
            "language_ids": [(6, 0, (cls.lang_en + cls.lang_ar).ids)],
            "default_lang_id": cls.lang_en.id,
            "ss_whatsapp": "201234567890",
            "ss_person_name": "Test Person",
        })
        # Odoo keeps a built sitemap for 12 hours.
        cls.env["ir.attachment"].search([("type", "=", "binary"), ("url", "=like", "/sitemap-%.xml")]).unlink()
        cls.ar = "/" + cls.lang_ar.url_code
        cls.service, cls.hidden = cls.env["sameh.service"].create([{
            "name": "Test Repair", "slug": "test-repair", "summary": "We repair tests.",
            "website_meta_title": "Repair title", "website_meta_description": "Repair description",
            "body": '<h2>How it works</h2><p>See <a href="/services/test-hidden">this</a>.</p><h2>How it works</h2>',
            "is_published": True,
            "faq_ids": [(0, 0, {"name": "Is </script><b>it</b> safe?", "answer": "<p>Yes & sure</p>"})],
        }, {"name": "Hidden Service", "slug": "test-hidden", "is_published": False}])
        cls.service.update_field_translations("name", {"ar_001": "إصلاح الاختبارات"})
        cls.country = cls.env["sameh.country.page"].create({
            "name": "Test Iraq", "slug": "test-iraq", "is_published": True, "country_id": cls.env.ref("base.iq").id,
            "related_service_ids": [(6, 0, (cls.service + cls.hidden).ids)],
            "faq_ids": [(0, 0, {"name": "Do you visit?", "answer": "<p>The work is remote.</p>"})],
        })
        cls.work = cls.env["sameh.case.study"].create({
            "name": "Test Project", "slug": "test-project", "is_published": True, "country": "Egypt",
            "odoo_version": "19", "url": "https://example.com", "service_ids": [(6, 0, (cls.service + cls.hidden).ids)],
        })
