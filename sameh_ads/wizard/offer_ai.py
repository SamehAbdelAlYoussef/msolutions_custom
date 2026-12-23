from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.ai_writer import MAX_PICTURES


class SamehAdAi(models.TransientModel):
    _name = "sameh.ad.ai"
    _description = "Create an Offer with AI"

    goal = fields.Text(required=True, help="What the offer should achieve, in your own words. Arabic or English.")
    service_id = fields.Many2one("sameh.service", "Offered Service", help="Its page is what the AI may say about the offer.")
    offer_id = fields.Many2one("sameh.ad", "Rewrite This Draft")
    pictures = fields.Integer(default=3)
    problem = fields.Char(compute="_compute_problem")
    can_draw = fields.Boolean(compute="_compute_problem")

    @api.depends_context("uid")
    def _compute_problem(self):
        Ad = self.env["sameh.ad"]
        for wizard in self:
            wizard.problem = _("The module Sameh AI is not installed. You can still write offers by hand.") if Ad._provider() is None else False
            wizard.can_draw = Ad._can_draw()

    def action_create(self):
        """The text now, the pictures one by one in the background."""
        self.ensure_one()
        Ad = self.env["sameh.ad"]
        Ad.check_access("create")
        if self.problem:
            raise UserError(self.problem)
        if not 0 <= self.pictures <= MAX_PICTURES:
            raise UserError(_("Choose between 0 and %s pictures.", MAX_PICTURES))
        offer, service = self.offer_id, self.service_id
        if offer.state == "approved":
            raise UserError(_("Visitors see this offer now. Take it off the website first, or create a new one."))
        values = {"ai_step": "text", "ai_error": False, "ai_goal": self.goal, "made_with_ai": True,
                  "ai_pictures": self.pictures if self.can_draw else 0}
        if offer:
            offer.write({**values, **({"service_id": service.id} if service else {})})
        else:
            offer = Ad.create({
                **values, "name": self.goal[:60], "headline": self.goal[:60], "service_id": service.id,
                "link_type": "service" if service else "whatsapp"})
        offer._ai_text()
        if offer.ai_step:
            offer.action_ai_continue()
        return {
            "type": "ir.actions.act_window", "res_model": "sameh.ad", "res_id": offer.id,
            "view_mode": "form", "views": [[False, "form"]], "target": "current",
        }
