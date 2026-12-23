import re
from datetime import timedelta
from urllib.parse import urlsplit

from odoo import _, fields, http
from odoo.addons.sameh_growth.controllers.main import GrowthWebsiteForm
from odoo.addons.sameh_growth.models.ir_http import SESSION_KEY
from odoo.http import request

from ..models.website_visitor import COOKIE
from ..tools import whatsapp_number

KEY = re.compile(r"[0-9a-f]{16}")
YEAR = 365 * 86400
NEAR = ("SA", "AE", "QA", "KW", "BH", "OM", "EG", "JO", "IQ", "SY")  # first in the list of numbers
NUMBERS_PER_HOUR = 30  # from the whole website


class SamehVisitors(http.Controller):
    """Short neutral addresses on purpose, as for the offers."""

    def _is_ours(self):
        headers = request.httprequest.headers
        origin = headers.get("Origin") or headers.get("Referer") or ""
        return urlsplit(origin).netloc == request.httprequest.host and request.website.sv_on

    def _use_lang(self, path):
        """The beacon has one address for all languages: the page says which one it was."""
        website = request.website
        first = path.strip("/").split("/")[0]
        lang = website.language_ids.filtered(lambda lang: lang.url_code == first)[:1] or website.default_lang_id
        request.lang = request.env["res.lang"]._get_data(id=lang.id)
        request.update_context(lang=lang.code)

    @http.route("/sv/p", type="http", auth="public", methods=["POST"], csrf=False, website=True, multilang=False, sitemap=False, save_session=False)
    def page(self, k="", u="", t="", d="", e="", c="", **kwargs):
        """k: random key of this page view, u: address of the page, e: first page of a visit,
        c: the visitor has just agreed to optional cookies, t and d: seconds and depth when the page is left."""
        response = request.make_response("", status=204)
        if not self._is_ours() or not KEY.fullmatch(k or "") or not (u or "").startswith("/"):
            return response
        Visitor = request.env["website.visitor"].sudo()
        if request.env.user._is_internal():
            # The owner's browser stays out of the numbers, also when he is not signed in later.
            if not request.cookies.get("sv_own"):
                if token := request.cookies.get(COOKIE):
                    Visitor.search([("access_token", "=", token)]).sv_own = True
                response.set_cookie("sv_own", "1", max_age=YEAR, httponly=True, samesite="Lax")
            return response
        if not request.env["ir.http"]._sv_is_person():
            return response
        website = request.website
        remember = website._sv_remember()
        if not remember and request.cookies.get(COOKIE):
            response.set_cookie(COOKIE, "", max_age=0)  # the visitor changed the answer to no
        if t:
            visitor = Visitor._get_visitor_from_request() if remember else None
            if visitor and t.isdecimal() and (d or "0").isdecimal():
                visitor._sv_leave(k, int(t[:6]), int((d or "0")[:4]))
            return response
        self._use_lang(u)
        page = website._sv_page(u)
        if not page:
            return response
        if not c:
            country_id, _place = Visitor._sv_place()
            first = request.session.get(SESSION_KEY) or {}
            request.env["sameh.visitor.day"].sudo()._count(
                website, page, country_id, request.lang.id, Visitor._sv_browser_device(), first.get("class") or "unknown", e == "1")
        if remember:
            visitor = Visitor._sv_open(page, k)
            if request.env.user._is_public() and request.cookies.get(COOKIE) != visitor.access_token:
                days = int(request.env["ir.config_parameter"].sudo().get_param("website.visitor.live.days", 60))
                response.set_cookie(
                    COOKIE, visitor.access_token, max_age=max(days, 1) * 86400, httponly=True, samesite="Lax",
                    secure=request.httprequest.scheme == "https", cookie_type="optional")
        return response

    # ------------------------------------------------------------------
    # The invitation
    # ------------------------------------------------------------------

    def _invited_service(self, path):
        page = request.website._sv_page(path or "")
        return request.env["sameh.service"].sudo().browse(page["service_id"] if page and page["kind"] == "service" else [])

    @http.route("/sv/ask", type="http", auth="public", website=True, sitemap=False)
    def ask(self, u="", **kwargs):
        website = request.website
        empty = request.make_response("", status=204)
        service = self._invited_service(u)
        if not (service and website.sv_on and website.sv_invite and request.env["ir.http"]._sv_is_person()) or request.session.get("sv_left"):
            return empty
        if website._sv_remember():
            visitor = request.env["website.visitor"].sudo()._get_visitor_from_request()
            if visitor and visitor.sv_contact_state != "none":
                return empty  # we have a number already, or the person wants no contact
        Country = request.env["res.country"].sudo()
        countries = Country.search([("phone_code", "!=", 0)])
        near = {code: position for position, code in enumerate(NEAR)}
        request.session.touch()  # the token of the form needs a saved session
        html = request.env["ir.qweb"]._render("sameh_visitors.invitation", {
            "service": service, "website": website, "consent_text": request.env["crm.lead"]._sv_consent_text(website),
            "countries": countries.sorted(lambda country: (near.get(country.code, 99), country.name)),
            "chosen": request.env["website.visitor"].sudo()._sv_country_of_browser(), "csrf_token": request.csrf_token(),
            "has_privacy": bool(request.env["website.page"].sudo().search_count([("url", "=", "/privacy"), ("is_published", "=", True)], limit=1)),
        })
        return request.make_response(html, headers=[
            ("Content-Type", "text/html; charset=utf-8"), ("X-Robots-Tag", "noindex"), ("Cache-Control", "no-store")])

    @http.route("/sv/leave", type="http", auth="public", methods=["POST"], website=True, sitemap=False)
    def leave(self, u="", name="", phone="", country="", agree="", company_site="", **kwargs):
        def answer(text, ok=False):
            return request.make_json_response({"ok": ok, "text": text})

        done = _("Thank you. I will reply to you on WhatsApp.")
        website = request.website
        if company_site:  # hidden field that only robots fill in
            return answer(done, True)
        service = self._invited_service(u)
        if not service or not website.sv_on or not website.sv_invite:
            return answer(_("This form is closed now. Please use the contact page."))
        if agree != "1":
            return answer(_("Please tick the box first, so that I may write to you."))
        name = " ".join((name or "").split())[:80]
        Country = request.env["res.country"].sudo()
        chosen = Country.browse(int(country)).exists() if (country or "").isdecimal() and len(country) < 10 else Country
        phone = (phone or "").strip()[:30]
        if not chosen and not re.match(r"\+|00", phone):
            return answer(_("Please choose the country of your number."))
        number = whatsapp_number(phone, chosen)
        if not number:
            return answer(_("Please check the number."))
        Lead = request.env["crm.lead"].sudo()
        recent = Lead.search_count([
            ("sv_wa_consent_date", ">", fields.Datetime.now() - timedelta(hours=1)), ("sv_wa_consent", "=", True)], limit=NUMBERS_PER_HOUR)
        if request.session.get("sv_left") or recent >= NUMBERS_PER_HOUR:
            return answer(_("Your number was already sent. You can also use the WhatsApp button."))
        path = website._sv_page(u)["path"]
        lead = Lead.create(Lead.website_form_input_filter(request, {
            "name": " - ".join(filter(None, [service.name, name or number])),
            "contact_name": name or False,
            "phone": number,
            "ss_service_id": service.id,
            "ss_source_url": path,
            "lang_id": request.lang.id,
            "country_id": chosen.id,
            "company_id": website.company_id.id,
            "sv_wa_consent": True,
        }))
        request.session["sv_left"] = lead.id
        return answer(done, True)


class SamehVisitorsForm(GrowthWebsiteForm):

    def insert_record(self, request, model_sudo, values, custom, meta=None):
        if model_sudo.model == "crm.lead" and not values.get("phone"):
            values.pop("sv_wa_consent", None)  # there is nothing to agree to without a number
        return super().insert_record(request, model_sudo, values, custom, meta=meta)
