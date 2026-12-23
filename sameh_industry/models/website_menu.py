import textwrap

from odoo import api, fields, models
from odoo.http import request

# Value of sameh_dynamic: the model whose published records fill the panel.
SOURCES = {"services": "sameh.service", "industries": "sameh.industry"}
WIDTH = 60  # characters of the summary, when a record has no menu text


class WebsiteMenu(models.Model):
    """A normal menu with a normal address. Only its rendering changes: the
    link opens a panel with the published records. Odoo's own mega menu flag is
    not used, because it stores its content and removes the address."""
    _inherit = "website.menu"

    sameh_dynamic = fields.Selection(
        [("services", "All services"), ("industries", "All industries")], "Picture Panel",
        help="Opens a wide panel with the published records and their pictures. "
             "The panel always shows the current records. The menu keeps its own address.")

    def _si_records(self):
        """Published records of the panel. Empty means: show a plain link.

        A menu with its own child menus, or placed inside another menu, stays
        what it is in Odoo."""
        self.ensure_one()
        if not self.sameh_dynamic or self.is_mega_menu or self.child_id or self.parent_id.parent_id:
            return self.env["sameh.industry"].browse()
        website = self.env["website"].get_current_website()
        Model = self.env[SOURCES[self.sameh_dynamic]].with_context(bin_size=True)
        return Model.search_fetch(
            [("is_published", "=", True)] + website.website_domain(),
            ["name", "slug", "summary", "menu_text", "write_date"])

    @api.model
    def _si_short(self, record):
        text = record.menu_text or record.summary or ""
        return text if record.menu_text else textwrap.shorten(text, WIDTH, placeholder="…")

    def _is_active(self):
        if super()._is_active():
            return True
        # /services/odoo-support belongs to the Services menu.
        return bool(
            request and self.sameh_dynamic and self.url and self.url.startswith("/")
            and request.httprequest.path.startswith(self.url.rstrip("/") + "/"))
