from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import plaintext2html


class CrmStage(models.Model):
    _inherit = 'crm.stage'

    ms_requires_received = fields.Boolean(string='Needs goods received in the warehouse')
    ms_requires_survey = fields.Boolean(string='Needs the survey uploaded')


class CrmLead(models.Model):
    _inherit = 'crm.lead'

    ms_received = fields.Boolean(string='Received in the warehouse', copy=False, tracking=True)
    ms_channel = fields.Selection([('manual', 'Manual'), ('whatsapp', 'WhatsApp'), ('meta', 'Meta (Facebook / Instagram / Messenger)')],
                                  string='Channel', default='manual', copy=False)
    ms_survey_file = fields.Binary(string='Survey', attachment=True, copy=False)
    ms_survey_filename = fields.Char(copy=False)
    ms_has_survey = fields.Boolean(string='Survey uploaded', compute='_compute_ms_has_survey', store=True)

    @api.depends('ms_survey_file')
    def _compute_ms_has_survey(self):
        for lead in self:
            lead.ms_has_survey = bool(lead.ms_survey_file)

    @api.constrains('stage_id', 'ms_received', 'ms_survey_file')
    def _check_ms_stage_requirements(self):
        for lead in self:
            stage = lead.stage_id
            if stage.ms_requires_received and not lead.ms_received:
                raise ValidationError(_('Stage "%s" needs the goods to be received in the warehouse first.', stage.name))
            if stage.ms_requires_survey and not lead.ms_survey_file:
                raise ValidationError(_('Stage "%s" needs the survey uploaded on the lead first.', stage.name))

    def _read_group_stage_ids(self, stages, domain):
        """A gated stage is shown as a column only when some lead in view meets its conditions."""
        def is_open(stage):
            conditions = Domain(domain or [])
            if stage.ms_requires_received:
                conditions &= Domain('ms_received', '=', True)
            if stage.ms_requires_survey:
                conditions &= Domain('ms_has_survey', '=', True)
            return bool(self.search_count(conditions, limit=1))

        stage_ids = super()._read_group_stage_ids(stages, domain)
        return stage_ids.filtered(
            lambda s: s in stages or not (s.ms_requires_received or s.ms_requires_survey) or is_open(s))

    @api.model
    def _ms_create_from_message(self, channel, payload):
        """Shared by the WhatsApp and Meta webhooks: find or create the contact and the campaign, then the lead.
        A new message of a contact that already has an open lead on the channel is added to that lead."""
        Partner = self.env['res.partner'].sudo()
        phone = (payload.get('phone') or '').strip()
        sender = (payload.get('sender_id') or '').strip()
        message = payload.get('message') or ''
        name = payload.get('name') or phone or (sender and _('Meta contact %s', sender)) or _('Unknown contact')
        partner = Partner
        if sender:
            partner = Partner.search([('ms_meta_id', '=', sender)], limit=1)
        if not partner and phone:
            digits = ''.join(c for c in phone if c.isdigit())
            partner = Partner.search(['|', ('phone', '=', phone), ('phone_sanitized', '=', '+' + digits)], limit=1)
        if not partner:
            partner = Partner.create({'name': name, 'phone': phone or False, 'ms_meta_id': sender or False})

        lead = self.sudo().search([
            ('partner_id', '=', partner.id), ('ms_channel', '=', channel), ('stage_id.is_won', '=', False)], limit=1)
        if lead:
            if message:
                lead.message_post(body=message, author_id=partner.id, message_type='comment', subtype_xmlid='mail.mt_note')
            return lead

        campaign = self.env['utm.campaign'].sudo()
        if payload.get('campaign'):
            campaign = campaign.search([('title', '=', payload['campaign'])], limit=1) or \
                campaign.create({'title': payload['campaign']})
        return self.sudo().create({
            'name': payload.get('subject') or _('%(channel)s message from %(name)s', channel=channel, name=name),
            'partner_id': partner.id, 'contact_name': name, 'phone': phone or False,
            'description': plaintext2html(message), 'campaign_id': campaign.id,
            'ms_channel': channel, 'user_id': False,
        })

    @api.model
    def _ms_parse_meta_event(self, event):
        """Turn a native Meta webhook event (WhatsApp Cloud API, Messenger, Instagram) into (channel, payload) pairs.
        Status updates and echoes of our own messages are ignored."""
        result = []
        for entry in event.get('entry') or []:
            for change in entry.get('changes') or []:
                value = change.get('value') or {}
                if event.get('object') != 'whatsapp_business_account':
                    continue
                names = {c.get('wa_id'): (c.get('profile') or {}).get('name') for c in value.get('contacts') or []}
                for msg in value.get('messages') or []:
                    referral = msg.get('referral') or {}
                    result.append(('whatsapp', {
                        'phone': '+' + msg['from'], 'name': names.get(msg['from']),
                        'message': (msg.get('text') or {}).get('body') or '[%s]' % msg.get('type', 'message'),
                        'campaign': referral.get('headline') or referral.get('source_id'),
                    }))
            for msg in entry.get('messaging') or []:
                content = msg.get('message') or {}
                if not content or content.get('is_echo'):
                    continue
                referral = content.get('referral') or msg.get('referral') or {}
                result.append(('meta', {
                    'sender_id': str(msg['sender']['id']),
                    'message': content.get('text') or '[attachment]',
                    'campaign': (referral.get('ads_context_data') or {}).get('ad_title') or referral.get('ad_id'),
                }))
        return result
