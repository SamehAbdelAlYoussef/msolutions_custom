from odoo import http
from odoo.addons.website.controllers.main import Website
from odoo.http import request


class SamehCrawlFiles(Website):
    """Behind a proxy that does not pass X-Forwarded-Host, Odoo believes that every
    visit is http, and writes that into the files for search engines. When the domain
    of the website is https, the addresses in them are https too."""

    def _https_addresses(self, response):
        host = request.httprequest.host
        if response.status_code == 200 and (request.website.domain or "").rstrip("/") == "https://" + host:
            response.flatten()
            response.set_data(response.get_data().replace(b"http://%s/" % host.encode(), b"https://%s/" % host.encode()))
        return response

    @http.route()
    def robots(self, **kwargs):
        return self._https_addresses(super().robots(**kwargs))

    @http.route()
    def sitemap_xml_index(self, **kwargs):
        return self._https_addresses(super().sitemap_xml_index(**kwargs))
