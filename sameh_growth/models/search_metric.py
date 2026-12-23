from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class SamehSearchMetric(models.Model):
    """One line of a Search Console export for one period."""
    _name = "sameh.search.metric"
    _description = "Search Result Figures"
    _order = "date_to desc, impressions desc, id"
    _rec_name = "value"

    kind = fields.Selection([("query", "Search phrase"), ("page", "Page")], required=True, index=True)
    value = fields.Char("Phrase or Page", required=True)
    date_from = fields.Date("From", required=True)
    date_to = fields.Date("To", required=True, index=True)
    clicks = fields.Integer()
    impressions = fields.Integer()
    ctr = fields.Float("Click Rate (%)", digits=(6, 2), aggregator="avg")
    position = fields.Float("Average Position", digits=(6, 1), aggregator="avg")
    source = fields.Selection([
        ("gsc_csv", "Search Console file"),
        ("gsc_api", "Search Console API"),
        ("bing_csv", "Bing Webmaster file"),
    ], default="gsc_csv", required=True)

    _unique_line = models.Constraint(
        "UNIQUE(kind, value, date_from, date_to, source)", "This line was already imported for the period.")

    @api.constrains("date_from", "date_to")
    def _check_dates(self):
        for line in self:
            if line.date_from > line.date_to:
                raise ValidationError(_("The first day must be before the last day."))

    @api.model
    def _latest(self, kind):
        """The lines of the most recent period, from one source only: periods
        that overlap must not be added together."""
        last = self.search([("kind", "=", kind)], order="date_to desc, id desc", limit=1)
        if not last:
            return self.browse()
        return self.search([
            ("kind", "=", kind), ("source", "=", last.source),
            ("date_from", "=", last.date_from), ("date_to", "=", last.date_to),
        ], order="impressions desc, id")
