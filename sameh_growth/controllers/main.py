import re

from odoo import _, http
from odoo.addons.sameh_seo.controllers.form import SamehWebsiteForm
from odoo.addons.website.controllers.main import Website
from odoo.http import request

from ..models.ir_http import SESSION_KEY
from ..tools import clean_path, host_of

CONSULTATION_VIEW = "sameh_growth.consultation"
EVENTS = ("whatsapp", "phone", "email", "form_start")
EVENTS_PER_SESSION = 30


def sitemap_consultation(env, rule, qs):
    if not qs or qs.lower() in "/consultation":
        view = env["website"].with_context(website_id=env["website"].get_current_website().id).viewref(CONSULTATION_VIEW)
        yield {"loc": "/consultation", "lastmod": view.write_date.date()}


class GrowthWebsiteForm(SamehWebsiteForm):

    def insert_record(self, request, model_sudo, values, custom, meta=None):
        if model_sudo.model == "crm.lead":
            self._sg_complete_lead(request, values)
        return super().insert_record(request, model_sudo, values, custom, meta=meta)

    def _sg_complete_lead(self, request, values):
        """Source of the visit, from the session and never from the form."""
        env = request.env(su=True)
        first = request.session.get(SESSION_KEY) or {}
        languages = env["website"]._sg_lang_codes()
        values.update({
            "sg_source_class": first.get("class") or "unknown",
            "sg_referrer_host": first.get("host"),
            "sg_landing_page": first.get("page"),
        })
        referrer = request.httprequest.referrer
        if host_of(referrer) == host_of(request.httprequest.url_root):
            values["sg_form_page"] = clean_path(referrer, languages)[:250]
        # Odoo reads the campaign from its own cookies. Those are optional
        # cookies: without consent they are missing and the session is used.
        for key, field, cookie in env["utm.mixin"].tracking_fields():
            name = first.get(key)
            if name and not request.cookies.get(cookie):
                model = env["crm.lead"]._fields[field].comodel_name
                values[field] = env["utm.mixin"]._find_or_create_record(model, name).id
        service = env["sameh.service"].browse(values.get("ss_service_id") or [])
        if values.get("ss_service_id") and not (service.exists() and service.is_published):
            values.pop("ss_service_id")
            service = service.browse()
        if not values.get("name"):
            who = values.get("partner_name") or values.get("contact_name") or values.get("email_from") or ""
            values["name"] = " - ".join(filter(None, [service.name or env._("Consultation"), who]))[:200]


class GrowthWebsite(Website):

    @http.route("/llms.txt", type="http", auth="public", website=True, multilang=False, sitemap=False, readonly=True)
    def sg_llms_txt(self, **kwargs):
        website = request.website.sudo()
        if not website.sg_llms_txt:
            raise request.not_found()
        return request.make_response(website._sg_llms_txt(), [
            ("Content-Type", "text/plain; charset=utf-8"), ("Cache-Control", "public, max-age=3600"),
            ("X-Robots-Tag", "noindex"),
        ])

    @http.route("/consultation", type="http", auth="public", website=True, sitemap=sitemap_consultation)
    def sg_consultation(self, service="", **kwargs):
        services = request.env["sameh.service"].sudo().search(
            [("is_published", "=", True)] + request.website.website_domain())
        chosen = services.filtered(lambda record: record.slug == service)
        return request.render(CONSULTATION_VIEW, {
            "services": services,
            "chosen_service": chosen,
            "whatsapp_url": request.website.sudo()._ss_whatsapp_url(chosen.name),
            "ss_breadcrumbs": [(_("Home"), "/"), (_("Request a consultation"), "/consultation")],
        })

    @http.route("/growth/event", type="http", auth="public", website=True, methods=["POST"],
                multilang=False, sitemap=False, csrf=False)
    def sg_event(self, action="", page="", **kwargs):
        """Count a click. Only fixed names are accepted, at most 30 a session,
        and only from a browser that opened a page of this site before."""
        count = request.session.get("sg_events", 0)
        first = request.session.get(SESSION_KEY)
        same_site = host_of(request.httprequest.headers.get("Origin") or request.httprequest.referrer) \
            == host_of(request.httprequest.url_root)
        if (action in EVENTS and first and same_site and count < EVENTS_PER_SESSION
                and not request.env["ir.http"].is_a_bot() and not request.env.user._is_internal()):
            request.session["sg_events"] = count + 1
            page = clean_path(page, request.env["website"]._sg_lang_codes())[:250]
            request.env["sameh.growth.event"].sudo().create({
                "action": action, "page": re.sub(r"[<>\"\s]", "", page), "source_class": first.get("class"),
                "website_id": request.website.id,
            })
        return request.make_response("", status=204)
