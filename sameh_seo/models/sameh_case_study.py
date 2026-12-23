from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .seo_mixins import is_safe_url


class SamehCaseStudy(models.Model):
    _name = "sameh.case.study"
    _description = "Case Study"
    _inherit = ["sameh.page.mixin"]
    _order = "sequence, id"
    _ss_base_path = "/work"

    client_sector = fields.Char("Sector", translate=True)
    country = fields.Char(translate=True)
    odoo_version = fields.Char("Odoo Version")
    url = fields.Char("Client Website")
    service_ids = fields.Many2many(
        "sameh.service", "sameh_case_study_service_rel", "case_study_id", "service_id", "Services")

    @api.constrains("url")
    def _check_url(self):
        for record in self:
            if record.url and not is_safe_url(record.url):
                raise ValidationError(_("The client website must be a full http or https address."))
