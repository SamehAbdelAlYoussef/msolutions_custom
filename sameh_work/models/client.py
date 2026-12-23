from odoo import api, fields, models


class SamehWorkClient(models.Model):
    """A name, a logo and a country for the website. Not a contact: the
    address book stays private and visitors never get rights on it."""
    _name = "sameh.work.client"
    _description = "Project Client"
    _order = "name, id"

    name = fields.Char(required=True, translate=True)
    logo = fields.Image(max_width=512, max_height=256)
    country_id = fields.Many2one("res.country", "Country")
    project_ids = fields.One2many("sameh.case.study", "client_id", "Projects")
    project_count = fields.Integer(compute="_compute_project_count")

    @api.depends("project_ids")
    def _compute_project_count(self):
        for client in self:
            client.project_count = len(client.project_ids)

    def write(self, vals):
        result = super().write(vals)
        self.env.registry.clear_cache("templates")
        return result
