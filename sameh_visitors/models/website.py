import re

import werkzeug.exceptions

from odoo import api, fields, models
from odoo.addons.sameh_growth.tools import clean_path
from odoo.http import request

# Address of a page -> (kind, model, field of the address part)
RECORD_PAGES = [
    (re.compile(r"/services/([^/]+)"), "service", "sameh.service", "slug"),
    (re.compile(r"/industries/([^/]+)"), "industry", "sameh.industry", "slug"),
    (re.compile(r"/work/([^/]+)"), "project", "sameh.case.study", "slug"),
    (re.compile(r"/countries/([^/]+)"), "country", "sameh.country.page", "slug"),
    (re.compile(r"/blog/(?:[^/]*-)?\d+/(?:[^/]*-)?(\d+)"), "article", "blog.post", "id"),
]
FIXED_PAGES = {"/": "home", "/support": "help", "/contactus": "contact", "/consultation": "contact"}
SUPPORT_SERVICE = "odoo-support"
# Never recorded: the back office, sign-in and what customers do in their own area.
PRIVATE = re.compile(r"/(?:web|odoo|my|mail|website|report|shop/payment|payment|support/ticket|helpdesk)(?:/|$)")


class Website(models.Model):
    _inherit = "website"

    sv_on = fields.Boolean("Record Visits", default=True)
    sv_invite = fields.Boolean("Invitation on Service Pages", default=True)
    sv_notify = fields.Boolean("Notify about Hot Visitors", default=True)

    def _sv_page(self, path):
        """What a page is about, or None for a page that is not recorded or does not exist.

        The browser sends the address. Only addresses of real public pages are
        accepted, so nobody can fill the reports with words of their own.
        """
        self.ensure_one()
        path = clean_path(path, self.env["website"]._sg_lang_codes())
        if len(path) > 250 or PRIVATE.match(path):
            return None
        page = {"path": path, "kind": FIXED_PAGES.get(path, "page"), "model": False, "id": False,
                "service_id": False, "page_id": False}
        for pattern, kind, model, field in RECORD_PAGES:
            match = pattern.fullmatch(path)
            if not match or model not in self.env:
                continue
            value = int(match[1][:9]) if field == "id" else match[1]
            record = self.env[model].sudo().search(
                [(field, "=", value), ("is_published", "=", True), ("website_id", "in", (False, self.id))], limit=1)
            if not record:
                return None
            page.update(kind=kind, model=model, id=record.id, service_id=record.id if kind == "service" else False)
            return page
        static = self.env["website.page"].sudo().search(
            [("url", "=", path), ("is_published", "=", True), ("website_id", "in", (False, self.id))], limit=1)
        if static:
            page["page_id"] = static.id
        elif path != "/" and not self._sv_is_route(path):
            return None
        if page["kind"] == "help":
            page["service_id"] = self.env["sameh.service"].sudo().search([("slug", "=", SUPPORT_SERVICE)], limit=1).id
        return page

    @api.model
    def _sv_is_route(self, path):
        try:
            rule, _arguments = self.env["ir.http"].routing_map().bind("").match(path, method="GET", return_rule=True)
        except (werkzeug.exceptions.HTTPException, ValueError):
            return False
        routing = rule.endpoint.routing
        return bool(routing.get("website") and routing.get("type") == "http" and routing.get("sitemap", True) is not False
                    or path in ("/services", "/work", "/countries", "/industries", "/blog", "/about", "/consultation"))

    def _sv_remember(self):
        """May this browser be remembered? With Odoo's cookies bar: only after "yes" to optional cookies."""
        return bool(request.env["ir.http"]._is_allowed_cookie("optional"))

    def _sv_today(self):
        """The local day of the company, for the counts of a day."""
        return fields.Date.context_today(self.with_context(tz=self._sv_tz()))

    def _sv_tz(self):
        return self.sudo().company_id.partner_id.tz or self.env.ref("base.partner_admin").sudo().tz or "Africa/Cairo"

    def _sv_days(self):
        return int(self.env["ir.config_parameter"].sudo().get_param("website.visitor.live.days", 60))

    @api.model
    def _sv_add_privacy_text(self):
        """Adds our paragraph to the privacy page of sameh_ai, when that module is installed."""
        page = self.env.ref("sameh_ai.privacy_page", raise_if_not_found=False)
        View = self.env["ir.ui.view"].with_context(active_test=False)
        if not page or View.search_count([("key", "=", "sameh_visitors.privacy_page")], limit=1):
            return
        view = View.create({
            "name": "Privacy: Visits", "key": "sameh_visitors.privacy_page", "type": "qweb", "inherit_id": page.id, "mode": "extension",
            "arch": """<data><xpath expr="//t[@t-call='sameh_ai.privacy_processing']" position="after">
                <t t-call="sameh_visitors.privacy_visits"/></xpath></data>"""})
        # With an own id the view leaves together with this module.
        self.env["ir.model.data"].create({
            "module": "sameh_visitors", "name": "privacy_page", "model": "ir.ui.view", "res_id": view.id, "noupdate": True})

    def _sv_owner_users(self):
        """Who is told about hot visitors."""
        self.ensure_one()
        user = self.sudo().crm_default_user_id
        if user:
            return user
        return self.env.ref("sales_team.group_sale_manager").sudo().all_user_ids.filtered(
            lambda user: user.active and user._is_internal() and user.id != 1)[:5]


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sv_on = fields.Boolean(related="website_id.sv_on", readonly=False)
    sv_invite = fields.Boolean(related="website_id.sv_invite", readonly=False)
    sv_notify = fields.Boolean(related="website_id.sv_notify", readonly=False)
    sv_live_days = fields.Integer("Delete Anonymous Visitors after", config_parameter="website.visitor.live.days", default=180)
    sv_cookies_bar = fields.Boolean(related="website_id.cookies_bar", string="Cookies Bar is On")
