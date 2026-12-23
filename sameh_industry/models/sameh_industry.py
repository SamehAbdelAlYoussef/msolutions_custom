from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.translate import html_translate


class SamehIndustry(models.Model):
    _name = "sameh.industry"
    _description = "Industry Page"
    _inherit = ["sameh.page.mixin", "sameh.keyword.mixin", "sameh.menu.source"]
    _order = "sequence, id"
    _ss_base_path = "/industries"

    icon = fields.Char(help="One word the design uses to pick a drawing, for example factory.")
    cta_text = fields.Char("Call to Action", translate=True)
    problems = fields.Html("Common Problems", translate=html_translate, sanitize=False)
    coverage = fields.Html("What Odoo Covers", translate=html_translate, sanitize=False)
    service_ids = fields.Many2many(
        "sameh.service", "sameh_industry_service_rel", "industry_id", "service_id", "Related Services")
    case_study_ids = fields.Many2many(
        "sameh.case.study", "sameh_industry_case_study_rel", "industry_id", "case_study_id", "Related Work")
    faq_ids = fields.One2many("sameh.service.faq", "industry_id", "Questions", copy=True)

    @api.model
    def _si_linking_to(self, record):
        """Published industries that name this service or case study."""
        field = {"sameh.service": "service_ids", "sameh.case.study": "case_study_ids"}[record._name]
        website = self.env["website"].get_current_website()
        return self.search([(field, "in", record.ids), ("is_published", "=", True)] + website.website_domain())


class SamehServiceFaq(models.Model):
    _inherit = "sameh.service.faq"

    industry_id = fields.Many2one("sameh.industry", index="btree_not_null", ondelete="cascade")

    @api.constrains("service_id", "country_page_id", "industry_id")
    def _check_owner(self):
        for question in self:
            if bool(question.service_id) + bool(question.country_page_id) + bool(question.industry_id) != 1:
                raise ValidationError(_("A question belongs to one service, one country page or one industry."))


class SamehPage(models.Model):
    _inherit = "sameh.page"

    @api.depends("slug")
    def _compute_website_url(self):
        super()._compute_website_url()
        for page in self:
            if page.slug == "industries-index":
                page.website_url = "/industries"
