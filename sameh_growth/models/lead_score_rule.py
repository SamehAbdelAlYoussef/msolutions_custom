import ast

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

# The score is stored. It is computed again when one of these fields changes,
# so a rule may only use these fields.
SCORE_FIELDS = (
    "ss_service_id", "sg_situation", "sg_odoo_version", "sg_company_size", "sg_timing", "sg_source_class",
    "email_from", "phone", "partner_name", "description", "country_id", "lang_id", "campaign_id", "medium_id",
    "source_id",
)


class SamehLeadScoreRule(models.Model):
    _name = "sameh.lead.score.rule"
    _description = "Lead Score Rule"
    _order = "sequence, id"

    name = fields.Char("Reason", required=True, translate=True, help="Shown on the lead when the rule applies.")
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    domain = fields.Char("Condition", required=True, default="[]")
    points = fields.Integer(required=True, default=10, help="Use a negative number to lower the score.")

    @api.constrains("domain")
    def _check_domain(self):
        for rule in self:
            try:
                domain = Domain(ast.literal_eval(rule.domain or "[]"))
                used = {condition.field_expr.split(".")[0] for condition in domain.iter_conditions()}
            except Exception as error:
                raise ValidationError(_("The condition of \"%s\" cannot be read.", rule.name)) from error
            unknown = used - set(SCORE_FIELDS)
            if unknown:
                labels = self.env["crm.lead"].fields_get(SCORE_FIELDS, ["string"])
                raise ValidationError(_(
                    "A score rule can only use these fields: %s",
                    ", ".join(label["string"] for label in labels.values())))
            if not used:
                raise ValidationError(_("A rule without a condition would apply to every lead."))
            self.env["crm.lead"].new({}).filtered_domain(domain)

    def _applies_to(self, lead):
        self.ensure_one()
        return bool(lead.filtered_domain(Domain(ast.literal_eval(self.domain))))

    @api.model
    def _recompute_leads(self):
        leads = self.env["crm.lead"].sudo().with_context(active_test=False).search([])
        self.env.add_to_compute(leads._fields["sg_score"], leads)

    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        self._recompute_leads()
        return rules

    def write(self, vals):
        result = super().write(vals)
        if {"domain", "points", "active"} & set(vals):
            self._recompute_leads()
        return result

    def unlink(self):
        result = super().unlink()
        self._recompute_leads()
        return result
