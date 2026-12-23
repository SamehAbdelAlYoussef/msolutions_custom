from odoo import _, http
from odoo.http import request
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)


def sitemap_profile(env, rule, qs):
    if not qs or qs.lower() in "/profile":
        items = env["sameh.profile.item"].sudo().search([("is_published", "=", True)])
        if items:
            yield {"loc": "/profile", "lastmod": max(items.mapped("write_date")).date()}


class SamehProfile(http.Controller):

    @http.route("/profile", type="http", auth="public", website=True, sitemap=sitemap_profile, readonly=True,
                list_as_website_content=_lt("Profile"))
    def profile(self, **kwargs):
        page = request.env["sameh.page"]._ss_get("profile")
        return request.render("sameh_profile.profile_page", {
            "page_record": page,
            **({"main_object": page} if page else {}),
            "additional_title": _("Profile"),
            "ss_breadcrumbs": [(_("Home"), "/"), (page.name or _("Profile"), "/profile")],
        })
