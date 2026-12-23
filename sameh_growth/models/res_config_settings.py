from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sg_allow_gptbot = fields.Boolean(related="website_id.sg_allow_gptbot", readonly=False)
    sg_allow_claudebot = fields.Boolean(related="website_id.sg_allow_claudebot", readonly=False)
    sg_allow_google_extended = fields.Boolean(related="website_id.sg_allow_google_extended", readonly=False)
    sg_allow_ccbot = fields.Boolean(related="website_id.sg_allow_ccbot", readonly=False)
    sg_llms_txt = fields.Boolean(related="website_id.sg_llms_txt", readonly=False)
    sg_brand_terms = fields.Char(related="website_id.sg_brand_terms", readonly=False)
    sg_indexnow = fields.Boolean(related="website_id.sg_indexnow", readonly=False)
    sg_indexnow_key = fields.Char(related="website_id.sg_indexnow_key", readonly=False)
    sg_indexnow_result = fields.Char(related="website_id.sg_indexnow_result")
    sg_indexnow_blocked = fields.Char(compute="_compute_sg_indexnow_blocked")
    sg_api_checks = fields.Boolean("Automatic AI Checks", config_parameter="sameh_growth.api_checks")
    sg_openai_key = fields.Char("OpenAI API Key", config_parameter="sameh_growth.openai_api_key")
    sg_perplexity_key = fields.Char("Perplexity API Key", config_parameter="sameh_growth.perplexity_api_key")
    sg_review_days = fields.Integer(
        "Review Articles After (days)", config_parameter="sameh_growth.review_days", default=180)

    @api.depends("website_id", "sg_indexnow")
    def _compute_sg_indexnow_blocked(self):
        for settings in self:
            website = settings.website_id
            settings.sg_indexnow_blocked = website._sg_indexnow_blocked() if website.sg_indexnow else False

    def action_sg_indexnow_send(self):
        return self.website_id.action_sg_indexnow_send()
