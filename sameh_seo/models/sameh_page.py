from odoo import api, fields, models


class SamehPage(models.Model):
    """Texts of the fixed pages: /about, /services, /work and /countries.

    The lists come from their own models. Here are only
    the heading, the introduction and the search texts.
    """
    _name = "sameh.page"
    _description = "Fixed Page Texts"
    _inherit = ["sameh.page.mixin"]
    _order = "sequence, id"

    PATHS = {"about": "/about", "services-index": "/services", "work-index": "/work",
             "countries-index": "/countries"}

    is_published = fields.Boolean(default=True)

    @api.depends("slug")
    def _compute_website_url(self):
        for page in self:
            page.website_url = self.PATHS.get(page.slug, "#")

    @api.model
    def _ss_get(self, slug):
        website = self.env["website"].get_current_website()
        return self.search([("slug", "=", slug)] + website.website_domain(), limit=1)
