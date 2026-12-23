from odoo import models

# Pages where the person is only mentioned, not described.
OTHER_PAGES = ("sameh.service", "sameh.country.page", "sameh.case.study", "blog.post")


class Website(models.Model):
    _inherit = "website"

    def _ss_jsonld(self, main_object=None, breadcrumbs=None):
        model = getattr(main_object, "_name", None)
        if model not in OTHER_PAGES:
            # The markup lists what the page shows: all on /about, a choice on the home page.
            self = self.with_context(sc_credentials="all" if model == "sameh.page" else "home")
        return super()._ss_jsonld(main_object, breadcrumbs)

    def _ss_ld_owner(self, full=False):
        node = super()._ss_ld_owner(full=full)
        scope = self.env.context.get("sc_credentials")
        if full and scope and node["@type"] == "Person":
            credentials = self.env["sameh.credential"]._visible(home=scope == "home")._jsonld()
            if credentials:
                node["hasCredential"] = credentials
        return node
