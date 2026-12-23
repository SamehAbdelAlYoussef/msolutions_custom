from odoo import api, fields, models
from odoo.tools import SQL


class SamehAdStat(models.Model):
    _name = "sameh.ad.stat"
    _description = "Offer Results per Day"
    _order = "date desc, id desc"
    _rec_name = "ad_id"

    ad_id = fields.Many2one("sameh.ad", "Offer", required=True, index=True, ondelete="cascade", readonly=True)
    date = fields.Date(required=True, readonly=True)
    views = fields.Integer(readonly=True)
    clicks = fields.Integer(readonly=True)
    leads = fields.Integer(readonly=True)

    _day_uniq = models.Constraint("UNIQUE(ad_id, date)", "One line per offer and day.")

    @api.model
    def _count(self, offer, name):
        """One more view, click or lead today. A single statement: two visitors
        at the same moment do not overwrite each other. Nothing about the visitor is kept."""
        column = SQL.identifier({"views": "views", "clicks": "clicks", "leads": "leads"}[name])
        self.env.cr.execute(SQL(
            """INSERT INTO sameh_ad_stat AS s (ad_id, date, views, clicks, leads, create_date, write_date)
               VALUES (%(ad)s, %(day)s, %(views)s, %(clicks)s, %(leads)s, now() AT TIME ZONE 'UTC', now() AT TIME ZONE 'UTC')
               ON CONFLICT (ad_id, date) DO UPDATE SET %(column)s = COALESCE(s.%(column)s, 0) + 1""",
            ad=offer.id, day=fields.Date.today(), column=column,
            views=int(name == "views"), clicks=int(name == "clicks"), leads=int(name == "leads")))
        self.env["sameh.ad.stat"].invalidate_model()
        offer.invalidate_recordset(["stat_ids", "views", "clicks", "leads", "click_rate"])
