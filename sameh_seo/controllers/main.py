import re

from odoo import _, http
from odoo.http import request
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

SERVICES_PER_PAGE = 24
WORK_PER_PAGE = 12


def _published(env, model):
    website = env["website"].get_current_website()
    return env[model].sudo().search([("is_published", "=", True)] + website.website_domain())


def sitemap_services(env, rule, qs):
    yield from _sitemap(env, "sameh.service", "/services", qs)


def sitemap_work(env, rule, qs):
    yield from _sitemap(env, "sameh.case.study", "/work", qs)


def sitemap_countries(env, rule, qs):
    # An empty list page has nothing for a search engine.
    if _published(env, "sameh.country.page"):
        yield from _sitemap(env, "sameh.country.page", "/countries", qs)


def _sitemap(env, model, index_url, qs):
    records = _published(env, model)
    if not qs or qs.lower() in index_url:
        entry = {"loc": index_url}
        if records:
            entry["lastmod"] = max(records.mapped("write_date")).date()
        yield entry
    for record in records:
        if not qs or qs.lower() in record.website_url:
            yield {"loc": record.website_url, "lastmod": record.write_date.date()}


def sitemap_about(env, rule, qs):
    page = env["sameh.page"].sudo()._ss_get("about")
    if page.is_published and (not qs or qs.lower() in "/about"):
        yield {"loc": "/about", "lastmod": page.write_date.date()}


class SamehPages(http.Controller):

    def _find(self, model, slug):
        """The record of this address. Record rules hide unpublished records
        from visitors, website editors can open them to review them."""
        if not re.fullmatch(r"[a-z0-9-]+", slug):
            return request.env[model]
        return request.env[model].search(
            [("slug", "=", slug)] + request.website.website_domain(), limit=1)

    def _missing(self):
        """A permanent redirect when the address was renamed, a real 404 otherwise."""
        redirect = request.env["ir.http"]._serve_redirect()
        if redirect:
            target = request.env["ir.http"]._url_for(redirect.url_to)
            return request.redirect(target, code=int(redirect.redirect_type), local=False)
        raise request.not_found()

    def _index(self, model, page_slug, url, page, step, template, title):
        Model = request.env[model]
        domain = request.website.website_domain()
        if not request.env.user.has_group("website.group_website_designer"):
            domain = [("is_published", "=", True)] + domain
        total = Model.search_count(domain)
        pager = request.website.pager(url=url, total=total, page=page, step=step)
        if page > max(pager["page_count"], 1):
            raise request.not_found()
        intro = request.env["sameh.page"]._ss_get(page_slug)
        return request.render(template, {
            "records": Model.search(domain, limit=step, offset=(page - 1) * step),
            "pager": pager,
            "page_record": intro,
            # Without this record Odoo takes the search texts of the template.
            **({"main_object": intro} if intro else {}),
            "additional_title": title,
            "ss_breadcrumbs": [(_("Home"), "/"), (intro.name or title, url)],
        })

    @http.route(["/services", "/services/page/<int:page>"], type="http", auth="public",
                website=True, sitemap=sitemap_services, readonly=True, list_as_website_content=_lt("Services"))
    def services(self, page=1, **kwargs):
        return self._index("sameh.service", "services-index", "/services", page,
                           SERVICES_PER_PAGE, "sameh_seo.services_index", _("Services"))

    @http.route("/services/<string:slug>", type="http", auth="public", website=True, sitemap=False, readonly=True)
    def service(self, slug, **kwargs):
        service = self._find("sameh.service", slug)
        if not service:
            return self._missing()
        index = request.env["sameh.page"]._ss_get("services-index")
        return request.render("sameh_seo.service_page", {
            "service": service,
            "main_object": service,
            "related_services": service.related_service_ids._ss_published(),
            "case_studies": service.case_study_ids._ss_published(),
            "posts": service._ss_posts(),
            "countries": request.env["sameh.country.page"]._ss_linking_to(service),
            "ss_breadcrumbs": [(_("Home"), "/"), (index.name or _("Services"), "/services"),
                            (service.name, service.website_url)],
        })

    @http.route(["/work", "/work/page/<int:page>"], type="http", auth="public",
                website=True, sitemap=sitemap_work, readonly=True, list_as_website_content=_lt("Work"))
    def work_index(self, page=1, **kwargs):
        return self._index("sameh.case.study", "work-index", "/work", page,
                           WORK_PER_PAGE, "sameh_seo.work_index", _("Work"))

    @http.route("/work/<string:slug>", type="http", auth="public", website=True, sitemap=False, readonly=True)
    def work(self, slug, **kwargs):
        work = self._find("sameh.case.study", slug)
        if not work:
            return self._missing()
        index = request.env["sameh.page"]._ss_get("work-index")
        return request.render("sameh_seo.work_page", {
            "work": work,
            "main_object": work,
            "related_services": work.service_ids._ss_published(),
            "countries": request.env["sameh.country.page"]._ss_linking_to(work),
            "ss_breadcrumbs": [(_("Home"), "/"), (index.name or _("Work"), "/work"),
                            (work.name, work.website_url)],
        })

    @http.route(["/countries", "/countries/page/<int:page>"], type="http", auth="public",
                website=True, sitemap=sitemap_countries, readonly=True, list_as_website_content=_lt("Countries"))
    def countries(self, page=1, **kwargs):
        return self._index("sameh.country.page", "countries-index", "/countries", page,
                           SERVICES_PER_PAGE, "sameh_seo.countries_index", _("Countries"))

    @http.route("/countries/<string:slug>", type="http", auth="public", website=True, sitemap=False, readonly=True)
    def country(self, slug, **kwargs):
        country_page = self._find("sameh.country.page", slug)
        if not country_page:
            return self._missing()
        index = request.env["sameh.page"]._ss_get("countries-index")
        return request.render("sameh_seo.country_page", {
            "country_page": country_page,
            "main_object": country_page,
            "related_services": country_page.related_service_ids._ss_published(),
            "case_studies": country_page.case_study_ids._ss_published(),
            "posts": country_page.sudo().blog_post_ids._ss_filter_visible(),
            "ss_breadcrumbs": [(_("Home"), "/"), (index.name or _("Countries"), "/countries"),
                               (country_page.name, country_page.website_url)],
        })

    @http.route("/about", type="http", auth="public", website=True, sitemap=sitemap_about, readonly=True)
    def about(self, **kwargs):
        page = request.env["sameh.page"]._ss_get("about")
        if not page:
            return self._missing()
        return request.render("sameh_seo.about_page", {
            "page_record": page,
            "main_object": page,
            "ss_breadcrumbs": [(_("Home"), "/"), (page.name, "/about")],
        })
