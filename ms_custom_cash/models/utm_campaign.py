from odoo import api, fields, models


class UtmCampaign(models.Model):
    _inherit = 'utm.campaign'

    ms_expected_revenue = fields.Monetary(
        string='Campaign expected revenue', compute='_compute_ms_expected_revenue',
        currency_field='ms_currency_id')
    ms_currency_id = fields.Many2one('res.currency', default=lambda s: s.env.company.currency_id)

    @api.depends('name')
    def _compute_ms_expected_revenue(self):
        groups = self.env['crm.lead']._read_group(
            [('campaign_id', 'in', self.ids), ('active', 'in', (True, False))],
            ['campaign_id'], ['expected_revenue:sum'])
        totals = {campaign.id: total for campaign, total in groups}
        for campaign in self:
            campaign.ms_expected_revenue = totals.get(campaign.id, 0.0)
