from urllib.parse import unquote

from lxml import html

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .common import VisitorCase


@tagged("post_install", "-at_install")
class TestFollowUp(VisitorCase):

    def test_number_joins_earlier_visits(self):
        self.read("/services/test-sv-move", 30)
        self.read("/services/test-sv-repair", 30)
        self.assertFalse(self.visitor.sv_known)
        self.assertFalse(self.leave_number(agree="")["ok"])
        self.assertFalse(self.leave_number(phone="12")["ok"])
        self.assertFalse(self.visitor.lead_ids)
        self.assertTrue(self.leave_number()["ok"])
        visitor, lead = self.visitor, self.visitor.lead_ids
        self.assertEqual((len(lead), lead.contact_name, lead._sv_number()), (1, "Mona Test", "+966501234567"))
        self.assertEqual(lead.ss_service_id, self.repair)
        self.assertTrue(visitor.sv_known)
        self.assertEqual(visitor.display_name, "Mona Test")
        self.assertIn("/services/test-sv-move", lead.sv_track_ids.mapped("sv_path"), "The visit before the number belongs to the lead")
        self.assertEqual((lead.sv_contact_state, lead.sv_wa_consent_page), ("ok", "/services/test-sv-repair"))
        self.assertIn("WhatsApp", lead.sv_wa_consent_text)
        self.assertTrue(lead.sv_wa_consent_date)
        # The contact shows them too, and the invitation does not come again.
        partner = self.env["res.partner"].create({"name": "Mona Test"})
        lead.partner_id = partner
        self.assertEqual(partner.sv_track_ids, lead.sv_track_ids)
        self.assertEqual(self.url_open("/sv/ask?u=/services/test-sv-repair").status_code, 204)

    def test_contact_form(self):
        self.read("/services/test-sv-repair", 30)
        values = {"contact_name": "Ali Test", "email_from": "ali@example.com", "phone": "+971501234567", "description": "x", "name": "x"}
        headers = {"Referer": self.base_url() + "/services/test-sv-repair"}
        self.url_open("/website/form/crm.lead", data=values, headers=headers)
        self.env.invalidate_all()
        lead = self.visitor.lead_ids
        self.assertEqual(lead.contact_name, "Ali Test")
        self.assertEqual(lead.sv_contact_state, "no_consent")
        self.assertIn("form_sent", lead.sv_track_ids.mapped("sv_action"))
        with self.assertRaises(UserError):
            lead.action_sv_whatsapp()
        self.url_open("/website/form/crm.lead", data={**values, "sv_wa_consent": "Yes", "sv_wa_consent_text": "forged"}, headers=headers)
        self.env.invalidate_all()
        lead = self.visitor.lead_ids - lead
        self.assertEqual(lead.sv_contact_state, "ok")
        self.assertNotIn("forged", lead.sv_wa_consent_text)

    def test_whatsapp_message(self):
        self.read("/services/test-sv-repair", 30)
        self.leave_number()
        salesman = new_test_user(self.env, "sv_sales", groups="sales_team.group_sale_salesman_all_leads,base.group_user")
        visitor = self.visitor.with_user(salesman)
        action = visitor.action_sv_whatsapp()
        message = self.env["sameh.visitor.message"].with_user(salesman).with_context(**action["context"]).create({})
        self.assertIn("Test repair", message.body)
        self.assertIn("Mona Test", message.body)
        self.assertNotIn("{", message.body)
        opened = message.action_open()
        self.assertTrue(opened["url"].startswith("https://wa.me/966501234567?text="))
        self.assertIn("Test repair", unquote(opened["url"]))
        lead = visitor.lead_ids
        self.assertTrue(lead.activity_ids)
        self.assertIn("Test repair", lead.message_ids[:1].body)
        self.assertEqual(visitor.sv_stage, "contacted")
        lead.action_sv_stop()
        self.assertEqual(lead.sv_contact_state, "stopped")
        with self.assertRaises(UserError):
            message.action_open()
        lead.action_sv_allow()
        self.assertEqual(lead.sv_contact_state, "ok")
        lead.phone = "+966501111111"
        self.assertEqual(lead.sv_contact_state, "no_consent", "The agreement was for another number")

    def test_message_language(self):
        lead = self.env["crm.lead"].create({"name": "x", "phone": "+966501234567", "sv_wa_consent": True, "sv_wa_consent_number": "+966501234567"})
        fill = self.env["sameh.visitor.template"]._fill
        self.assertEqual(fill("Hello {name}, about {service}", False, False, "S"), "Hello, about Odoo")
        self.assertEqual(lead.sv_contact_state, "ok")

    def test_stages_are_the_lead(self):
        self.read("/services/test-sv-repair", 30)
        visitor = self.visitor
        self.assertEqual(visitor.sv_stage, "new")
        with self.assertRaises(UserError), self.cr.savepoint():
            visitor.sv_stage = "contacted"
            self.env.flush_all()
        self.env.invalidate_all()
        self.leave_number()
        lead = visitor.lead_ids
        self.assertEqual(visitor.sv_stage, "interested")
        visitor.sv_stage = "quoted"
        self.assertEqual(lead.stage_id.sv_stage, "quoted")
        visitor.sv_stage = "won"
        self.assertEqual(lead.won_status, "won")
        visitor.sv_stage = "contacted"
        visitor.sv_stage = "lost"
        self.assertEqual((lead.won_status, visitor.sv_stage), ("lost", "lost"))
        visitor.sv_stage = "contacted"
        self.assertTrue(lead.active)
        lead.action_set_won()
        self.assertEqual(visitor.sv_stage, "won")

    def test_return_is_told_once(self):
        self.read("/services/test-sv-repair", 30)
        self.leave_number()
        visitor = self.visitor
        user = self.env.ref("base.user_admin")
        visitor.lead_ids.user_id = user
        self.env.cr.execute("UPDATE website_visitor SET last_connection_datetime = now() at time zone 'UTC' - interval '2 days', sv_notified = NULL WHERE id = %s", [visitor.id])
        self.env.invalidate_all()
        visitor.lead_ids.activity_ids.unlink()
        self.read("/services/test-sv-move", 10)
        self.read("/services/test-sv-repair", 10)
        self.assertEqual(len(visitor.lead_ids.activity_ids), 1)
        self.assertEqual(visitor.lead_ids.activity_ids.user_id, user)

    def test_ticket(self):
        if "helpdesk.ticket" not in self.env or not self.website._sv_page("/support"):
            self.skipTest("sameh_support is not installed")
        self.read("/services/test-sv-repair", 30)
        page = html.fromstring(self.url_open("/support").text)
        self.url_open("/support/ticket", data={
            "csrf_token": page.xpath("//input[@name='csrf_token']/@value")[0],
            "name": "Omar Test", "email": "omar@example.com", "subject": "x", "description": "x", "odoo_version": "unknown", "urgency": "1",
            "category": str(self.website._support_categories()[:1].id)})
        self.env.invalidate_all()
        self.assertIn("ticket", self.visitor.website_track_ids.mapped("sv_action"))
        self.assertEqual(self.visitor.partner_id.email, "omar@example.com")

    def test_overview(self):
        self.read("/services/test-sv-repair", 30, e="1")
        content = self.env["sameh.visitor.dashboard"].create({"days": "7"}).content
        self.assertIn("Test repair", content)
