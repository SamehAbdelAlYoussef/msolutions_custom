from odoo import api, fields, models
from odoo.http import request


class CrmLead(models.Model):
    _inherit = "crm.lead"

    sd_offer_id = fields.Many2one(
        "sameh.ad", "Website Offer", index="btree_not_null", ondelete="set null", readonly=True, copy=False,
        help="The offer the visitor clicked before sending the request.")

    @api.model_create_multi
    def create(self, vals_list):
        leads = super().create(vals_list)
        if request and getattr(request, "is_frontend", False):
            value = request.cookies.get("sd_o") or ""
            offer = self.env["sameh.ad"].sudo().browse(int(value)).exists() if value.isdecimal() and len(value) < 10 else None
            if offer:
                for lead in leads.sudo().filtered(lambda lead: not lead.sd_offer_id):
                    lead.sd_offer_id = offer
                    self.env["sameh.ad.stat"].sudo()._count(offer, "leads")
        return leads
