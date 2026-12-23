import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class SamehWorkClient(models.Model):
    _inherit = "sameh.work.client"
    _order = "sequence, name, id"

    sequence = fields.Integer(default=100)
    text = fields.Char("Sector", translate=True, help="One or two words: furniture, food, real estate.")
    logo_color = fields.Char("Colour behind the Logo", default="#ffffff", help="White logos need a dark colour.")
    wall_show = fields.Boolean("Show in Clients", help="On the profile page, with the logo or the name.")
    home_show = fields.Boolean("Show on Home Page", default=True)

    @api.constrains("logo_color")
    def _check_logo_color(self):
        for client in self:
            if client.logo_color and not re.fullmatch(r"#[0-9a-fA-F]{6}", client.logo_color):
                raise ValidationError(_("Write the colour like #1a1917."))

    @api.model_create_multi
    def create(self, vals_list):
        clients = super().create(vals_list)
        self.env.registry.clear_cache("templates")
        return clients

    def unlink(self):
        result = super().unlink()
        self.env.registry.clear_cache("templates")
        return result
