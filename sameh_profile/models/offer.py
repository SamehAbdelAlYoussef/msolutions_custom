from odoo import api, fields, models


class SamehProfileOffer(models.Model):
    _name = "sameh.profile.offer"
    _description = "What I Offer"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    text = fields.Char("One Line", translate=True)
    service_id = fields.Many2one("sameh.service", "Service Page", ondelete="set null", index="btree_not_null")
    sequence = fields.Integer(default=100)
    is_published = fields.Boolean("Published", default=True)

    @api.model_create_multi
    def create(self, vals_list):
        offers = super().create(vals_list)
        self.env.registry.clear_cache("templates")
        return offers

    def write(self, vals):
        result = super().write(vals)
        self.env.registry.clear_cache("templates")
        return result

    def unlink(self):
        result = super().unlink()
        self.env.registry.clear_cache("templates")
        return result

    @api.model
    def _pr_offers(self):
        """The steps of the work, for visitors."""
        return self.search([("is_published", "=", True)])

    def _pr_link(self):
        self.ensure_one()
        service = self.service_id.sudo()
        return service.website_url if service.is_published else False
