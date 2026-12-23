import re

from odoo import api, fields, models


class SamehVisitorTemplate(models.Model):
    _name = "sameh.visitor.template"
    _description = "WhatsApp Message Template"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    stage = fields.Selection(
        [("interested", "First message"), ("contacted", "Reminder"), ("quoted", "After the offer")], "Use as", required=True, default="interested")
    service_id = fields.Many2one("sameh.service", "Only for Service", ondelete="cascade")
    body = fields.Text(
        "Message", required=True, translate=True,
        help="{name}, {service} and {sender} are filled in. Translate the text: it is used in the language of the person.")
    next_days = fields.Integer("Next Step after (days)", default=2, help="0 plans nothing.")
    next_summary = fields.Char("Next Step", translate=True)

    @api.model
    def _best(self, lead, service):
        """The template of the same stage, one made for this service first."""
        stage = "contacted" if lead.sv_contacted else "interested"
        if lead.stage_id.sv_stage == "quoted":
            stage = "quoted"
        found = self.search([("stage", "=", stage), ("service_id", "in", [False, service.id])])
        return found.sorted(lambda template: (not template.service_id, template.sequence, template.id))[:1]

    @api.model
    def _fill(self, text, name, service, sender):
        text = text or ""
        if not name:
            text = re.sub(r"[ ]*\{name\}", "", text)
        for word, value in (("{name}", name), ("{service}", service or "Odoo"), ("{sender}", sender)):
            text = text.replace(word, value or "")
        return text
