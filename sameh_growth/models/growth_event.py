from odoo import api, fields, models

from ..tools import SOURCE_CLASSES


class SamehGrowthEvent(models.Model):
    """A click that shows interest. No visitor, no IP: only what is counted."""
    _name = "sameh.growth.event"
    _description = "Conversion Action"
    _order = "id desc"
    _log_access = False

    date = fields.Datetime(default=fields.Datetime.now, required=True, readonly=True, index=True)
    website_id = fields.Many2one("website", readonly=True, ondelete="cascade")
    action = fields.Selection([
        ("whatsapp", "WhatsApp click"),
        ("phone", "Phone click"),
        ("email", "Email click"),
        ("form_start", "Form started"),
    ], required=True, readonly=True)
    page = fields.Char(readonly=True)
    source_class = fields.Selection(SOURCE_CLASSES, "Visit Source", readonly=True)

    @api.autovacuum
    def _gc_old_events(self):
        limit = fields.Datetime.subtract(fields.Datetime.now(), months=25)
        self.search([("date", "<", limit)], limit=10000).unlink()
