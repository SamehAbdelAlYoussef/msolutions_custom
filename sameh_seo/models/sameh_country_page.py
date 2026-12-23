from odoo import api, fields, models


class SamehCountryPage(models.Model):
    _name = "sameh.country.page"
    _description = "Country Page"
    _inherit = ["sameh.page.mixin", "sameh.keyword.mixin"]
    _order = "sequence, id"
    _ss_base_path = "/countries"

    country_id = fields.Many2one("res.country", required=True, index=True, ondelete="restrict")
    flag_url = fields.Char(related="country_id.image_url", string="Flag", related_sudo=True)
    cta_text = fields.Char("Call to Action", translate=True)
    faq_ids = fields.One2many("sameh.service.faq", "country_page_id", "Questions", copy=True)
    related_service_ids = fields.Many2many(
        "sameh.service", "sameh_country_page_service_rel", "page_id", "service_id", "Related Services")
    case_study_ids = fields.Many2many(
        "sameh.case.study", "sameh_country_page_case_study_rel", "page_id", "case_study_id", "Related Work")
    blog_post_ids = fields.Many2many(
        "blog.post", "sameh_country_page_blog_post_rel", "page_id", "post_id", "Articles")

    @api.model
    def _ss_linking_to(self, record):
        """Published country pages that name this service or case study."""
        field = {"sameh.service": "related_service_ids", "sameh.case.study": "case_study_ids"}[record._name]
        website = self.env["website"].get_current_website()
        return self.search([(field, "in", record.ids), ("is_published", "=", True)] + website.website_domain())
