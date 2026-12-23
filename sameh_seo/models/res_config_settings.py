from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    ss_whatsapp = fields.Char(related="website_id.ss_whatsapp", readonly=False)
    ss_person_name = fields.Char(related="website_id.ss_person_name", readonly=False)
    ss_person_job = fields.Char(related="website_id.ss_person_job", readonly=False)
    ss_person_links = fields.Text(related="website_id.ss_person_links", readonly=False)
    ss_bing_verification = fields.Char(related="website_id.ss_bing_verification", readonly=False)
