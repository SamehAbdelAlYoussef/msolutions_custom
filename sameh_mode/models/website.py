from odoo import fields, models


class Website(models.Model):
    _inherit = "website"

    sm_mode = fields.Selection(
        [("auto", "Same as the visitor's device"), ("dark", "Dark"), ("light", "Light")],
        string="Website Colours", default="dark", required=True,
    )
    sm_switch = fields.Boolean("Dark and Light Button", default=True)


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sm_mode = fields.Selection(related="website_id.sm_mode", readonly=False)
    sm_switch = fields.Boolean(related="website_id.sm_switch", readonly=False)
