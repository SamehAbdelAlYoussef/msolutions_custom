from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ms_cheque_ids = fields.One2many('ms.cheque', 'partner_id', string='Cheques')
    ms_open_bounced_count = fields.Integer(
        string='Open bounced cheques', compute='_compute_ms_open_bounced_count')

    @api.depends('ms_cheque_ids.state', 'ms_cheque_ids.cheque_type')
    def _compute_ms_open_bounced_count(self):
        for partner in self:
            partner.ms_open_bounced_count = len(partner.ms_cheque_ids.filtered(
                lambda c: c.cheque_type == 'in' and c.state == 'bounced'))
