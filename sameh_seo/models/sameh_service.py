from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.translate import html_translate


class SamehService(models.Model):
    _name = "sameh.service"
    _description = "Service Page"
    _inherit = ["sameh.page.mixin", "sameh.keyword.mixin"]
    _order = "sequence, id"
    _ss_base_path = "/services"

    icon = fields.Char(help="One word the design uses to pick a drawing, for example support.")
    cta_text = fields.Char("Call to Action", translate=True)
    faq_ids = fields.One2many("sameh.service.faq", "service_id", "Questions", copy=True)
    related_service_ids = fields.Many2many(
        "sameh.service", "sameh_service_related_rel", "service_id", "related_id", "Related Services")
    case_study_ids = fields.Many2many(
        "sameh.case.study", "sameh_case_study_service_rel", "service_id", "case_study_id", "Related Work")
    blog_post_ids = fields.Many2many(
        "blog.post", "sameh_blog_post_service_rel", "service_id", "post_id", "Articles")

    def _ss_posts(self, limit=6):
        """Published articles about this service, pillar pages first."""
        self.ensure_one()
        return self.env["blog.post"]._ss_visible(
            [("related_service_ids", "in", self.ids)], limit=limit, pillars_first=True)


class SamehServiceFaq(models.Model):
    _name = "sameh.service.faq"
    _description = "Question on a Service or Country Page"
    _order = "sequence, id"

    service_id = fields.Many2one("sameh.service", index="btree_not_null", ondelete="cascade")
    country_page_id = fields.Many2one("sameh.country.page", index="btree_not_null", ondelete="cascade")
    sequence = fields.Integer(default=10)
    name = fields.Char("Question", required=True, translate=True)
    answer = fields.Html(required=True, translate=html_translate, sanitize=False)

    @api.constrains("service_id", "country_page_id")
    def _check_owner(self):
        for question in self:
            if bool(question.service_id) == bool(question.country_page_id):
                raise ValidationError(_("A question belongs to one service or to one country page."))
