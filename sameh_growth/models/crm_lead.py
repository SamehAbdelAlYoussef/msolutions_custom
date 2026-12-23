from markupsafe import Markup

from odoo import _, api, fields, models

from ..tools import SOURCE_CLASSES
from .lead_score_rule import SCORE_FIELDS


class CrmLead(models.Model):
    _inherit = "crm.lead"

    # Answers of the visitor
    sg_situation = fields.Selection([
        ("none", "Does not use Odoo yet"),
        ("has_odoo", "Uses Odoo and wants more"),
        ("problem", "Has a problem now"),
    ], "Current Situation")
    sg_odoo_version = fields.Selection([
        ("16", "16"), ("17", "17"), ("18", "18"), ("19", "19"), ("20", "20"),
        ("older", "15 or older"), ("unknown", "Not sure"),
    ], "Odoo Version")
    sg_company_size = fields.Selection([
        ("1-10", "1 to 10 people"), ("11-50", "11 to 50 people"),
        ("51-200", "51 to 200 people"), ("201+", "More than 200 people"),
    ], "Company Size")
    sg_timing = fields.Selection([
        ("now", "As soon as possible"), ("month", "Within a month"),
        ("quarter", "Within three months"), ("later", "Only exploring"),
    ], "Timing")

    # Filled by the server. Read-only fields are never accepted from a web form.
    sg_source_class = fields.Selection(
        SOURCE_CLASSES, "Visit Source", readonly=True, copy=False,
        help="Where the visit that led to this request came from, taken from its first page view.")
    sg_referrer_host = fields.Char("Referring Website", readonly=True, copy=False)
    sg_landing_page = fields.Char("First Page", readonly=True, copy=False)
    sg_form_page = fields.Char("Form Page", readonly=True, copy=False)

    sg_score = fields.Integer("Fit Score", compute="_compute_sg_score", store=True, aggregator="avg")
    sg_score_reasons = fields.Html("Score Reasons", compute="_compute_sg_score_reasons")

    @api.depends(*SCORE_FIELDS)
    def _compute_sg_score(self):
        rules = self.env["sameh.lead.score.rule"].sudo().search([])
        for lead in self:
            lead.sg_score = sum(rule.points for rule in rules if rule._applies_to(lead))

    @api.depends("sg_score", *SCORE_FIELDS)
    @api.depends_context("lang")
    def _compute_sg_score_reasons(self):
        rules = self.env["sameh.lead.score.rule"].sudo().search([])
        for lead in self:
            rows = [Markup("<li>%+d: %s</li>") % (rule.points, rule.name) for rule in rules if rule._applies_to(lead)]
            lead.sg_score_reasons = Markup("<ul class='mb-0'>%s</ul>") % Markup("").join(rows) if rows \
                else _("No rule applies.")
