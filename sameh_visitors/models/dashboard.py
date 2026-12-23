from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models


class SamehVisitorDashboard(models.TransientModel):
    _name = "sameh.visitor.dashboard"
    _description = "Visitors Overview"

    days = fields.Selection([("7", "Last 7 days"), ("30", "Last 30 days"), ("90", "Last 90 days"), ("365", "Last 12 months")], "Lists for", default="30", required=True)
    content = fields.Html(compute="_compute_content", sanitize=False)

    def _compute_display_name(self):
        self.display_name = _("Visitors Overview")

    @api.model
    def action_open(self):
        return {"type": "ir.actions.act_window", "name": _("Visitors Overview"), "res_model": self._name,
                "res_id": self.create({}).id, "views": [(False, "form")], "target": "current"}

    @api.model
    def _numbers(self, first_day, tz):
        """Counts since a day. Only counts, so read as superuser."""
        since = tz.localize(datetime.combine(first_day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        Visitor = self.env["website.visitor"].sudo().with_context(active_test=False)
        Track = self.env["website.track"].sudo()
        mine = [("visitor_id.sv_own", "=", False), ("visit_datetime", ">=", since)]
        [(visits, views)] = self.env["sameh.visitor.day"].sudo()._read_group([("date", ">=", first_day)], [], ["visits:sum", "views:sum"])
        return {
            "visits": visits or 0, "views": views or 0,
            "visitors": Visitor.search_count([("sv_own", "=", False), ("last_connection_datetime", ">=", since)]),
            "hot": Visitor.search_count([("sv_own", "=", False), ("sv_level", "=", "hot"), ("last_connection_datetime", ">=", since)]),
            "people": len(Track._read_group(mine + [("sv_action", "in", ("form_sent", "chat_sent", "ticket", "number"))], ["visitor_id"])),
            "whatsapp": Track.search_count(mine + [("sv_action", "=", "whatsapp")]),
        }

    @api.model
    def _values(self, days):
        website = self.env["website"].get_current_website()
        today = website._sv_today()
        tz = pytz.timezone(website._sv_tz())
        since = today - timedelta(days=days - 1)
        Day, Track = self.env["sameh.visitor.day"].sudo(), self.env["website.track"].sudo()
        Visitor = self.env["website.visitor"].sudo()
        periods = [self._numbers(first, tz) for first in (today, fields.Date.start_of(today, "week"), fields.Date.start_of(today, "month"))]
        labels = [
            ("visits", _("Visits")), ("views", _("Page views")), ("visitors", _("Visitors we may remember")),
            ("people", _("People who left details")), ("whatsapp", _("WhatsApp clicks")), ("hot", _("Hot visitors"))]
        sources = dict(Day._fields["source_class"]._description_selection(self.env))
        stages = dict(Visitor._fields["sv_stage"]._description_selection(self.env))
        moment = fields.Datetime.now() - timedelta(days=days)
        mine = [("visitor_id.sv_own", "=", False), ("visit_datetime", ">=", moment)]

        def top(rows):
            return sorted(rows, key=lambda row: -row[1])[:8]

        exits = {}
        for path, page, model, res_id, count in Track._read_group(
                mine + [("sv_is_last", "=", True), ("visit_datetime", "<", fields.Datetime.now() - timedelta(minutes=30))],
                ["sv_path", "page_id", "sv_model", "sv_res_id"], ["__count"]):
            exits[path] = exits.get(path, 0) + count
        titles = {path: Track.search([("sv_path", "=", path), ("url", "!=", False)], limit=1).sv_title
                  for path, _number in top(exits.items())}
        seen = Visitor.search([("sv_own", "=", False), ("last_connection_datetime", ">=", moment)])
        stage_counts = dict(Visitor._read_group([("id", "in", seen.ids)], ["sv_stage"], ["__count"]))
        return {
            "cards": [(label, [period[key] for period in periods]) for key, label in labels],
            "services": top([(service.name, views, visits or 0) for service, views, visits in Day._read_group(
                [("date", ">=", since), ("service_id", "!=", False)], ["service_id"], ["views:sum", "visits:sum"])]),
            "exits": [(titles[path] or path, count) for path, count in top(exits.items())],
            "countries": top([(country.name or _("Not known"), visits or 0) for country, visits in Day._read_group(
                [("date", ">=", since), ("visits", ">", 0)], ["country_id"], ["visits:sum"])]),
            "sources": top([(sources.get(source) or "-", visits or 0) for source, visits in Day._read_group(
                [("date", ">=", since), ("visits", ">", 0)], ["source_class"], ["visits:sum"])]),
            "stages": [(label, stage_counts.get(key, 0)) for key, label in stages.items()],
            "remembered": len(seen), "has_geo": bool(Day.search_count([("country_id", "!=", False)], limit=1)),
        }

    @api.depends("days")
    @api.depends_context("lang")
    def _compute_content(self):
        for dashboard in self:
            dashboard.content = self.env["ir.qweb"]._render("sameh_visitors.dashboard_content", self._values(int(dashboard.days or 30)))
