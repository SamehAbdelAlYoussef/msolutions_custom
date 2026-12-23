from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    sv_track_ids = fields.One2many(
        "website.track", string="Website Visits", compute="_compute_sv_track_ids", compute_sudo=True, groups="sales_team.group_sale_salesman")

    @api.depends("visitor_ids")
    def _compute_sv_track_ids(self):
        """Visits of the contact itself and of every lead of this contact."""
        for partner in self:
            leads = self.env["crm.lead"].with_context(active_test=False).search([("partner_id", "=", partner.id)]) if partner.id else self.env["crm.lead"]
            partner.sv_track_ids = (partner.visitor_ids | leads.visitor_ids).website_track_ids.sorted(
                lambda track: (track.visit_datetime, track.id), reverse=True)[:200]
