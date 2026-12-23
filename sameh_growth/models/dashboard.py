from datetime import timedelta

from odoo import _, api, fields, models

from ..tools import clean_path


class SamehGrowthDashboard(models.TransientModel):
    """One screen made of stored figures. Nothing is estimated."""
    _name = "sameh.growth.dashboard"
    _description = "Growth Dashboard"

    days = fields.Selection([
        ("30", "Last 30 days"), ("90", "Last 90 days"), ("365", "Last 12 months"),
    ], "Period", default="30", required=True)
    content = fields.Html(compute="_compute_content", sanitize=False)
    recommendation_ids = fields.Many2many(
        "sameh.growth.recommendation", compute="_compute_recommendation_ids", string="To Do")

    def _compute_display_name(self):
        self.display_name = _("Growth Dashboard")

    def _compute_recommendation_ids(self):
        self.recommendation_ids = self.env["sameh.growth.recommendation"].search([("state", "=", "open")], limit=30)

    @api.model
    def action_open(self):
        self.env["sameh.growth.recommendation"]._refresh()
        return {
            "type": "ir.actions.act_window", "name": _("Growth Dashboard"), "res_model": self._name,
            "res_id": self.create({}).id, "views": [(False, "form")], "target": "current",
        }

    def action_refresh(self):
        self.env["sameh.growth.recommendation"]._refresh()
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    # ------------------------------------------------------------------
    # Figures. Counts only, read as superuser: a website editor may not have
    # access to the leads themselves.
    # ------------------------------------------------------------------

    @api.model
    def _page_views(self, since):
        """{path: views} from Odoo's own page tracking, languages together."""
        codes = self.env["website"]._sg_lang_codes()
        result = {}
        for url, count in self.env["website.track"].sudo()._read_group(
                [("visit_datetime", ">=", since), ("url", "!=", False)], ["url"], ["__count"]):
            path = clean_path(url, codes)
            result[path] = result.get(path, 0) + count
        return result

    @api.model
    def _lead_groups(self, since):
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        domain = [("create_date", ">=", since)]
        labels = dict(Lead._fields["sg_source_class"]._description_selection(self.env))

        def rows(field, label):
            groups = Lead._read_group(domain, [field], ["__count", "sg_score:avg"])
            return sorted(((label(value), count, round(score or 0)) for value, count, score in groups),
                          key=lambda row: -row[1])[:8]

        return {
            "total": Lead.search_count(domain),
            "won": Lead.search_count(domain + [("stage_id.is_won", "=", True)]),
            "source": rows("sg_source_class", lambda value: labels.get(value) or self.env._("Entered by hand")),
            "service": rows("ss_service_id", lambda service: service.name or self.env._("No service chosen")),
            "landing": rows("sg_landing_page", lambda value: value or self.env._("Not recorded")),
        }

    @api.model
    def _content_status(self):
        rows = []
        now = fields.Datetime.now()
        limit = fields.Date.today() - timedelta(days=self.env["sameh.growth.recommendation"]._review_days())
        for model, label in self.env["website"]._sg_content_models():
            Model = self.env[model].sudo()
            published = Model.search([("is_published", "=", True)])
            scheduled = old = 0
            if model == "blog.post":
                scheduled = len(published.filtered(lambda post: post.post_date > now))
                published = published.filtered(lambda post: post.post_date <= now)
                old = len(published.filtered(lambda post: (post.last_reviewed_date or post.post_date.date()) < limit))
            rows.append({
                "label": label, "published": len(published), "scheduled": scheduled,
                "draft": Model.search_count([("is_published", "=", False)]), "old": old,
            })
        return rows

    @api.model
    def _visibility_months(self):
        """One row a month and platform, for the last six months with data."""
        since = fields.Date.start_of(fields.Date.today(), "month") - timedelta(days=155)
        groups = self.env["sameh.visibility.check"].sudo()._read_group(
            [("date", ">=", since)], ["date:month", "platform_id"], ["__count", "mention_rate:avg", "cited_rate:avg"],
            order="date:month desc")
        return [{"month": month.strftime("%Y-%m"), "platform": platform.name, "count": count,
                 "mentioned": round(mentioned), "cited": round(cited)}
                for month, platform, count, mentioned, cited in groups]

    @api.model
    def _values(self, days):
        since = fields.Datetime.now() - timedelta(days=days)
        Event = self.env["sameh.growth.event"].sudo()
        labels = dict(Event._fields["action"]._description_selection(self.env))
        views = self._page_views(since)
        leads = self._lead_groups(since)
        Metric = self.env["sameh.search.metric"].sudo()
        search = {}
        for kind in ("query", "page"):
            lines = Metric._latest(kind)
            search[kind] = {
                "lines": lines[:8], "from": lines[:1].date_from, "to": lines[:1].date_to,
                "clicks": sum(lines.mapped("clicks")), "impressions": sum(lines.mapped("impressions")),
            }
        events = [(labels[action], count) for action, count in Event._read_group(
            [("date", ">=", since)], ["action"], ["__count"])]
        return {
            # QWeb reads "%%" in an expression in its own way: format here.
            "percent": lambda value, digits=0: "%.*f%%" % (digits, value),
            "leads": leads, "events": events, "event_total": sum(count for _label, count in events),
            "views": sorted(views.items(), key=lambda row: -row[1])[:10], "view_total": sum(views.values()),
            "search": search, "content": self._content_status(), "visibility": self._visibility_months(),
        }

    @api.depends("days")
    @api.depends_context("lang")
    def _compute_content(self):
        for dashboard in self:
            dashboard.content = self.env["ir.qweb"]._render(
                "sameh_growth.dashboard_content", self._values(int(dashboard.days or 30)))
