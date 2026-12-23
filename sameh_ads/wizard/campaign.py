from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.ai_writer import MAX_PICTURES


class SamehAdCampaign(models.TransientModel):
    _name = "sameh.ad.campaign"
    _description = "Offers with Pictures for Many Services"

    service_ids = fields.Many2many(
        "sameh.service", string="Services", required=True, domain=[("is_published", "=", True)],
        default=lambda self: self.env["sameh.service"].search([("is_published", "=", True)]),
        help="One new offer for each of them.")
    pictures = fields.Integer("Pictures per Offer", default=lambda self: 3 if self.env["sameh.ad"]._can_draw() else 0)
    goal = fields.Text(help="Optional, in your own words. Arabic or English.")
    problem = fields.Char(compute="_compute_problem")
    note = fields.Char(compute="_compute_problem")

    @api.depends_context("uid")
    @api.depends("service_ids", "pictures")
    def _compute_problem(self):
        Ad = self.env["sameh.ad"]
        missing, can_draw = Ad._provider() is None, Ad._can_draw()
        for wizard in self:
            wizard.problem = _("The module Sameh AI is not installed. You can still write offers by hand.") if missing else False
            count = len(wizard.service_ids)
            wizard.note = (
                _("Gemini writes %(offers)s offers and draws %(pictures)s pictures.", offers=count, pictures=count * wizard.pictures) if can_draw
                else _("Only the texts are written: drawing needs a paid Gemini account and is switched off, or there is no key. Add your own pictures."))

    @api.constrains("pictures")
    def _check_pictures(self):
        for wizard in self:
            if not 0 <= wizard.pictures <= MAX_PICTURES:
                raise UserError(_("Choose between 0 and %s pictures.", MAX_PICTURES))

    def action_create(self):
        self.ensure_one()
        Ad = self.env["sameh.ad"]
        Ad.check_access("create")
        if self.problem:
            raise UserError(self.problem)
        offers = Ad.create([{
            "name": service.name, "headline": service.name, "service_id": service.id, "link_type": "service", "state": "draft",
            "whatsapp_too": True, "show_corner": True, "made_with_ai": True,
            "ai_step": "text", "ai_goal": self.goal, "ai_pictures": self.pictures if Ad._can_draw() else 0,
        } for service in self.service_ids])
        offers.action_ai_continue()
        return {
            **self.env["ir.actions.act_window"]._for_xml_id("sameh_ads.offer_action"),
            "domain": [("id", "in", offers.ids)], "context": {}, "target": "main",
        }
