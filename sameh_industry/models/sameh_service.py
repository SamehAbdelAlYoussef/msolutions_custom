from odoo import models


class SamehService(models.Model):
    _name = "sameh.service"
    _inherit = ["sameh.service", "sameh.menu.source"]
