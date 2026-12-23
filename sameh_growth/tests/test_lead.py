import json

from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, TransactionCase, tagged

BROWSER = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0"}


@tagged("post_install", "-at_install")
class TestLeadScore(TransactionCase):

    def test_score_and_reasons(self):
        lead = self.env["crm.lead"].create({
            "name": "A", "sg_situation": "problem", "sg_timing": "now", "sg_company_size": "11-50",
            "phone": "+201000000000"})
        self.assertEqual(lead.sg_score, 25 + 20 + 15 + 10)
        self.assertIn("+25", lead.sg_score_reasons)
        lead.sg_timing = "later"
        self.assertEqual(lead.sg_score, 25 - 5 + 15 + 10)
        # Changing a rule updates the existing leads.
        self.env.ref("sameh_growth.rule_problem").points = 40
        self.assertEqual(lead.sg_score, 40 - 5 + 15 + 10)
        self.env.ref("sameh_growth.rule_exploring").active = False
        self.assertEqual(lead.sg_score, 40 + 15 + 10)

    def test_reasons_are_escaped(self):
        self.env["sameh.lead.score.rule"].create({
            "name": "<img src=x>", "domain": "[('partner_name', '=', 'X')]", "points": 1})
        lead = self.env["crm.lead"].create({"name": "A", "partner_name": "X"})
        self.assertNotIn("<img", lead.sg_score_reasons)

    def test_bad_rules(self):
        for domain in ("[]", "[('create_uid', '=', 1)]", "import os", "[('sg_timing', '=')]"):
            with self.subTest(domain=domain), self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.env["sameh.lead.score.rule"].create({"name": "x", "domain": domain, "points": 1})


@tagged("post_install", "-at_install")
class TestConsultation(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.service = cls.env["sameh.service"].create({
            "name": "Growth Test Service", "slug": "growth-test-service", "is_published": True})
        cls.hidden = cls.env["sameh.service"].create({"name": "Growth Hidden", "slug": "growth-hidden"})

    def _send(self, **values):
        data = {"contact_name": "Mona", "email_from": "mona@test.example", "description": "Reports are wrong",
                "sg_situation": "problem", **values}
        response = self.url_open("/website/form/crm.lead", data=data, headers={
            **BROWSER, "Referer": self.base_url() + "/consultation?service=growth-test-service"})
        return self.env["crm.lead"].browse(json.loads(response.text)["id"])

    def test_page(self):
        page = self.url_open("/consultation?service=growth-test-service", headers=BROWSER)
        self.assertEqual(page.status_code, 200)
        self.assertRegex(page.text, r'<option value="%d" selected="[^"]*">Growth Test Service' % self.service.id)
        self.assertNotIn("Growth Hidden", page.text)
        self.assertIn('data-model_name="crm.lead"', page.text)

    def test_every_option_is_a_real_value(self):
        page = self.url_open("/consultation", headers=BROWSER).text
        from lxml import html
        root = html.fromstring(page)
        Lead = self.env["crm.lead"]
        for name in ("sg_situation", "sg_odoo_version", "sg_company_size", "sg_timing"):
            options = {o.get("value") for o in root.xpath("//select[@name='%s']/option" % name)} - {""}
            self.assertEqual(options, set(dict(Lead._fields[name].selection)), name)

    def test_lead_from_ai_assistant(self):
        self.url_open("/consultation?utm_campaign=spring", headers={**BROWSER, "Referer": "https://chatgpt.com/"})
        # A later page view does not change the first source.
        self.url_open("/contactus", headers={**BROWSER, "Referer": "https://www.google.com/"})
        lead = self._send(ss_service_id=str(self.service.id), sg_source_class="organic", sg_score="999")
        self.assertEqual(lead.sg_source_class, "ai")
        self.assertEqual(lead.sg_referrer_host, "chatgpt.com")
        self.assertEqual(lead.sg_landing_page, "/consultation")
        self.assertEqual(lead.sg_form_page, "/consultation")
        self.assertEqual(lead.ss_service_id, self.service)
        self.assertEqual(lead.campaign_id.name, "spring")
        self.assertEqual(lead.name, "Growth Test Service - Mona")
        self.assertEqual(lead.sg_score, 25 + 10)

    def test_lead_without_a_visit(self):
        lead = self._send()
        self.assertEqual(lead.sg_source_class, "unknown")
        self.assertTrue(lead.lang_id)

    def test_unpublished_service_is_dropped(self):
        lead = self._send(ss_service_id=str(self.hidden.id))
        self.assertNotEqual(lead.ss_service_id, self.hidden)

    def test_events(self):
        Event = self.env["sameh.growth.event"]
        before = Event.search_count([])
        headers = {**BROWSER, "Origin": self.base_url()}
        send = lambda **data: self.url_open("/growth/event", data=data, headers=headers)  # noqa: E731
        send(action="whatsapp", page="/x")
        self.assertEqual(Event.search_count([]), before, "No page was opened in this session")
        self.url_open("/consultation", headers=BROWSER)
        send(action="whatsapp", page="/consultation?a=1")
        send(action="other", page="/")
        self.url_open("/growth/event", data={"action": "phone"}, headers={**BROWSER, "Origin": "https://bad.net"})
        self.assertEqual(Event.search_count([]), before + 1)
        event = Event.search([], limit=1)
        self.assertEqual((event.action, event.page, event.source_class), ("whatsapp", "/consultation", "direct"))
        for _i in range(35):
            send(action="email", page="/")
        self.assertEqual(Event.search_count([]), before + 30)
