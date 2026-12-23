from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.http import request

from ..tools import whatsapp_number
from .website_visitor import CONTACT_STATES


class CrmLead(models.Model):
    _inherit = "crm.lead"

    sv_wa_consent = fields.Boolean("Agreed to WhatsApp", copy=False)
    sv_wa_consent_date = fields.Datetime("Agreed on", readonly=True, copy=False)
    sv_wa_consent_text = fields.Text("Agreed Text", readonly=True, copy=False)
    sv_wa_consent_page = fields.Char("Agreed on Page", readonly=True, copy=False)
    sv_wa_consent_number = fields.Char("Agreed for Number", readonly=True, copy=False)
    sv_contact_state = fields.Selection(CONTACT_STATES, "WhatsApp Contact", compute="_compute_sv_contact_state", compute_sudo=True)
    sv_contacted = fields.Datetime("Last WhatsApp Message", readonly=True, copy=False)
    sv_track_ids = fields.One2many("website.track", string="Website Visits", compute="_compute_sv_track_ids", compute_sudo=True)

    def _sv_number(self):
        self.ensure_one()
        return whatsapp_number(self.phone, self.country_id or self.partner_id.country_id)

    @api.depends("sv_wa_consent", "sv_wa_consent_number", "phone", "country_id", "partner_id.country_id")
    def _compute_sv_contact_state(self):
        numbers = {lead: lead._sv_number() for lead in self}
        blocked = set(self.env["phone.blacklist"].sudo().search(
            [("number", "in", list(filter(None, numbers.values())))]).mapped("number"))
        for lead, number in numbers.items():
            if not number:
                lead.sv_contact_state = "none"
            elif number in blocked:
                lead.sv_contact_state = "stopped"
            else:
                # The consent is for one number. After a change of the number it no longer counts.
                lead.sv_contact_state = "ok" if lead.sv_wa_consent and lead.sv_wa_consent_number == number else "no_consent"

    @api.depends("visitor_ids", "partner_id.visitor_ids")
    def _compute_sv_track_ids(self):
        for lead in self:
            lead.sv_track_ids = (lead.visitor_ids | lead.partner_id.visitor_ids).website_track_ids.sorted(
                lambda track: (track.visit_datetime, track.id), reverse=True)[:200]

    # ------------------------------------------------------------------
    # From the website
    # ------------------------------------------------------------------

    @api.model
    def _sv_consent_text(self, website):
        name = website.sudo().ss_person_name or website.sudo().company_id.name
        return _("I agree that %s contacts me on WhatsApp about this request. I can stop this at any time.", name)

    @api.model_create_multi
    def create(self, vals_list):
        leads = super().create(vals_list)
        if request and getattr(request, "is_frontend", False) and hasattr(request, "website"):
            leads._sv_join_visitor()
        return leads

    def _sv_join_visitor(self):
        """The person gave details on the website. The earlier visits of this
        browser belong to this lead from now on."""
        website = request.website
        for lead in self.sudo():
            if lead.sv_wa_consent and lead._sv_number() and not lead.sv_wa_consent_date:
                lead.write({
                    "sv_wa_consent_date": fields.Datetime.now(), "sv_wa_consent_text": self._sv_consent_text(website),
                    "sv_wa_consent_page": lead.ss_source_url or lead.sg_form_page, "sv_wa_consent_number": lead._sv_number()})
            if not website.sv_on or not self.env["ir.http"]._sv_is_person():
                continue
            visitor = self.env["website.visitor"].sudo()._get_visitor_from_request(force_create=True)
            if not visitor:
                continue
            visitor.lead_ids = [(4, lead.id)]
            missing = {name: visitor[source] for name, source in (
                ("sg_source_class", "sv_source_class"), ("sg_referrer_host", "sv_source_host"), ("sg_landing_page", "sv_landing"),
            ) if visitor[source] and lead[name] in (False, "unknown")}
            if missing:
                lead.write(missing)
            path = request.httprequest.path
            action = "chat_sent" if path.endswith("/sameh_ai/lead") else "number" if path.endswith("/sv/leave") else "form_sent"
            visitor._sv_act(action, lead.ss_source_url or lead.sg_form_page, service=lead.ss_service_id)

    # ------------------------------------------------------------------
    # Follow-up
    # ------------------------------------------------------------------

    def _sv_check_whatsapp(self):
        self.ensure_one()
        if self.sv_contact_state != "ok":
            raise UserError({
                "none": _("There is no phone number with a country code on this lead."),
                "no_consent": _("This person did not agree to be contacted on WhatsApp for this number."),
                "stopped": _("This person asked not to be contacted."),
            }[self.sv_contact_state])

    def action_sv_whatsapp(self):
        self._sv_check_whatsapp()
        return {
            "type": "ir.actions.act_window", "name": _("WhatsApp Message"), "res_model": "sameh.visitor.message",
            "views": [(False, "form")], "target": "new", "context": {**self.env.context, "default_lead_id": self.id},
        }

    def _sv_numbers(self):
        """Without the package phonenumbers Odoo may know the number in another form: use both."""
        return list(filter(None, {self._sv_number(), self.phone_sanitized}))

    def action_sv_stop(self):
        """Uses Odoo's own lists of blocked numbers and addresses, so every tool respects it."""
        for lead in self:
            numbers = lead._sv_numbers()
            if not (numbers or lead.email_normalized):
                raise UserError(_("There is no number or email address to block."))
            if numbers:
                self.env["phone.blacklist"].sudo()._add(numbers)
            if lead.email_normalized:
                self.env["mail.blacklist"].sudo()._add(lead.email_normalized)
            lead.message_post(body=_("Contact stopped: this person does not want to be contacted."))
        self.invalidate_recordset(["sv_contact_state"])

    def action_sv_allow(self):
        for lead in self:
            if lead._sv_numbers():
                self.env["phone.blacklist"].sudo()._remove(lead._sv_numbers())
            if lead.email_normalized:
                self.env["mail.blacklist"].sudo()._remove(lead.email_normalized)
            lead.message_post(body=_("Contact allowed again at the wish of this person."))
        self.invalidate_recordset(["sv_contact_state"])

    def _sv_log_message(self, text, days, summary):
        """What was prepared, and the next step. Odoo cannot see if WhatsApp really sent it."""
        self.ensure_one()
        self.sv_contacted = fields.Datetime.now()
        self.message_post(body=Markup("<p>%s</p><p>%s</p>") % (
            _("WhatsApp was opened with this message:"), Markup("<br/>").join(text.split("\n"))))
        if days > 0:
            self.activity_schedule(
                "mail.mail_activity_data_todo", fields.Date.add(fields.Date.context_today(self), days=days),
                summary=summary or _("Follow up"), user_id=(self.user_id or self.env.user).id)
