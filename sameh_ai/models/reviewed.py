from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class SamehAiReviewed(models.AbstractModel):
    _name = "sameh.ai.reviewed"
    _description = "Content that a person checks before it is published"

    sa_needs_review = fields.Boolean(
        "AI Draft: Needs Review", copy=True, readonly=True,
        help="Written by AI. It cannot be published before a person has checked it.")
    sa_claims = fields.Text("Claims to Confirm", readonly=True)

    @api.constrains("is_published", "sa_needs_review")
    def _check_sa_needs_review(self):
        for record in self:
            if record.is_published and record.sa_needs_review:
                raise ValidationError(_(
                    '"%s" is an AI draft. Check it, then press "Mark as Reviewed" before you publish it.', record.display_name))

    def action_sa_reviewed(self):
        self.check_access("write")
        for record in self.filtered("sa_needs_review"):
            record.sa_needs_review = False
            if "message_ids" in record._fields:
                record.message_post(body=_("AI draft reviewed by %s.", self.env.user.name))

    def action_sa_improve(self):
        self.ensure_one()
        return self.env["sameh.ai.studio"]._open_for(self)


class BlogPost(models.Model):
    _name = "blog.post"
    _inherit = ["blog.post", "sameh.ai.indexed", "sameh.ai.reviewed"]


class SamehService(models.Model):
    _name = "sameh.service"
    _inherit = ["sameh.service", "sameh.ai.indexed", "sameh.ai.reviewed"]


class SamehCaseStudy(models.Model):
    """The project form of sameh_work shows its button when this method exists. The review is kept by AI Studio."""
    _inherit = "sameh.case.study"

    def action_sa_improve(self):
        self.ensure_one()
        return self.env["sameh.ai.studio"]._open_for(self)
