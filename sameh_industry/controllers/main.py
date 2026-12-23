from odoo import _, http
from odoo.http import request
from odoo.tools.translate import LazyTranslate

from odoo.addons.sameh_seo.controllers.main import SERVICES_PER_PAGE, SamehPages, _published, _sitemap

_lt = LazyTranslate(__name__)


def sitemap_industries(env, rule, qs):
    # An empty list page has nothing for a search engine.
    if _published(env, "sameh.industry"):
        yield from _sitemap(env, "sameh.industry", "/industries", qs)


class SamehIndustryPages(SamehPages):

    @http.route(["/industries", "/industries/page/<int:page>"], type="http", auth="public", website=True,
                sitemap=sitemap_industries, readonly=True, list_as_website_content=_lt("Industries"))
    def industries(self, page=1, **kwargs):
        return self._index("sameh.industry", "industries-index", "/industries", page,
                           SERVICES_PER_PAGE, "sameh_industry.industries_index", _("Industries"))

    @http.route("/industries/<string:slug>", type="http", auth="public", website=True, sitemap=False, readonly=True)
    def industry(self, slug, **kwargs):
        industry = self._find("sameh.industry", slug)
        if not industry:
            return self._missing()
        index = request.env["sameh.page"]._ss_get("industries-index")
        return request.render("sameh_industry.industry_page", {
            "industry": industry,
            "main_object": industry,
            "related_services": industry.service_ids._ss_published(),
            "case_studies": industry.case_study_ids._ss_published(),
            "ss_breadcrumbs": [(_("Home"), "/"), (index.name or _("Industries"), "/industries"),
                               (industry.name, industry.website_url)],
        })
