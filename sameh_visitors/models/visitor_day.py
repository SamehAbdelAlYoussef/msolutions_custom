from odoo import api, fields, models
from odoo.addons.sameh_growth.tools import SOURCE_CLASSES
from odoo.tools import SQL

from .website_track import DEVICES, PAGE_KINDS


class SamehVisitorDay(models.Model):
    """Counts of one day. No person, no visitor number, no address of a computer:
    these are also kept for people who did not agree to be remembered."""
    _name = "sameh.visitor.day"
    _description = "Visits of a Day"
    _order = "date desc, views desc"
    _log_access = False
    _rec_name = "path"

    date = fields.Date(required=True, readonly=True, index=True)
    website_id = fields.Many2one("website", readonly=True, ondelete="cascade")
    path = fields.Char("Page", required=True, readonly=True)
    kind = fields.Selection(PAGE_KINDS, "Kind of Page", readonly=True)
    service_id = fields.Many2one("sameh.service", "Service", readonly=True, ondelete="set null")
    country_id = fields.Many2one("res.country", "Country", readonly=True)
    lang_id = fields.Many2one("res.lang", "Language", readonly=True)
    device = fields.Selection(DEVICES, readonly=True)
    source_class = fields.Selection(SOURCE_CLASSES, "Source", readonly=True)
    visits = fields.Integer(readonly=True, help="Times somebody came to the website and this was the first page.")
    views = fields.Integer("Page Views", readonly=True)

    _one_line = models.UniqueIndex(
        "(date, website_id, path, COALESCE(country_id, 0), COALESCE(lang_id, 0), device, source_class)")

    @api.model
    def _count(self, website, page, country_id, lang_id, device, source_class, is_entry):
        self.env.cr.execute(SQL("""
            INSERT INTO sameh_visitor_day (date, website_id, path, kind, service_id, country_id, lang_id, device, source_class, visits, views)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1)
            ON CONFLICT (date, website_id, path, COALESCE(country_id, 0), COALESCE(lang_id, 0), device, source_class)
            DO UPDATE SET views = sameh_visitor_day.views + 1, visits = sameh_visitor_day.visits + excluded.visits
        """, website._sv_today(), website.id, page["path"], page["kind"], page["service_id"] or None, country_id or None,
            lang_id or None, device, source_class, int(is_entry)))
        self.invalidate_model()

    @api.autovacuum
    def _gc_old_days(self):
        self.search([("date", "<", fields.Date.subtract(fields.Date.today(), months=25))], limit=20000).unlink()
