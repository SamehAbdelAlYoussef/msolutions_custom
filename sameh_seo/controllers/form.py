from urllib.parse import parse_qs, urlsplit

from odoo.addons.website_crm.controllers.website_form import WebsiteForm


class SamehWebsiteForm(WebsiteForm):

    def _ss_lead_origin(self, request):
        """(service, page) of the visitor, read from the address of the page
        that sent the form: /services/<slug> or /contactus?service=&from=."""
        Service = request.env["sameh.service"].sudo()
        referrer = urlsplit(request.httprequest.referrer or "")
        if not referrer.path or referrer.netloc != request.httprequest.host:
            return Service, False
        query = parse_qs(referrer.query)
        source = (query.get("from") or [""])[0]
        if not source.startswith("/") or source.startswith("//"):
            source = referrer.path
        slug = (query.get("service") or [""])[0]
        parts = source.strip("/").split("/")
        if not slug and "services" in parts[:-1]:
            slug = parts[-1]
        service = Service.search([("slug", "=", slug), ("is_published", "=", True)], limit=1) if slug else Service
        return service, source[:255]

    def insert_record(self, request, model_sudo, values, custom, meta=None):
        if model_sudo.model == "crm.lead":
            service, source = self._ss_lead_origin(request)
            if service and not values.get("ss_service_id"):
                values["ss_service_id"] = service.id
            if source and not values.get("ss_source_url"):
                values["ss_source_url"] = source
        return super().insert_record(request, model_sudo, values, custom, meta=meta)
