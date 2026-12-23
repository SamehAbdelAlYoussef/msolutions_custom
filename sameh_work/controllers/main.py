from odoo import http
from odoo.http import request

from odoo.addons.sameh_seo.controllers.main import SamehPages


class SamehWorkPages(SamehPages):

    @http.route()
    def work_index(self, page=1, country=None, sector=None, **kwargs):
        """The filters are plain links, built from the projects that exist.
        The canonical address of a filtered list stays /work."""
        response = super().work_index(page=page, **kwargs)
        context = getattr(response, "qcontext", None)
        if context is None:
            return response
        Work = request.env["sameh.case.study"]
        domain = request.website.website_domain()
        if not request.env.user.has_group("website.group_website_designer"):
            domain = [("is_published", "=", True)] + domain
        works = Work.search(domain)
        countries = works.sudo().country_id.sorted("name")
        sectors = {}
        for work in works:
            if work.client_sector:
                sectors.setdefault(work._sw_sector_key(), work.client_sector)
        active, found = None, Work
        if country:
            active = ("country", country.lower())
            found = works.filtered(lambda w: (w.sudo().country_id.code or "").lower() == active[1])
        elif sector:
            active = ("sector", sector)
            found = works.filtered(lambda w: w._sw_sector_key() == sector)
        if found:
            context["records"] = found
            context["pager"] = request.website.pager(url="/work", total=len(found), page=1, step=len(found))
        context.update(
            sw_countries=countries if len(countries) > 1 else countries.browse(),
            sw_sectors=sorted(sectors.items(), key=lambda item: item[1]) if len(sectors) > 1 else [],
            sw_active=active if found else None,
        )
        return response

    @http.route()
    def work(self, slug, **kwargs):
        response = super().work(slug, **kwargs)
        context = getattr(response, "qcontext", None)
        if context and context.get("work"):
            context["sw_next"] = context["work"]._sw_next()
        return response
