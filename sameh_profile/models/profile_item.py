import base64

from odoo import _, api, fields, models
from odoo.addons.sameh_seo.webp import WebpImage
from odoo.addons.sameh_work.models.preview import host_of
from odoo.addons.sameh_work.tools import capture, link
from odoo.exceptions import UserError


class SamehProfileItem(models.Model):
    _name = "sameh.profile.item"
    _description = "Website of the Profile"
    _order = "sequence, id"

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=100)
    active = fields.Boolean(default=True)
    is_published = fields.Boolean("Published", default=True)
    home_show = fields.Boolean("Show on Home Page", default=True)
    text = fields.Char("One Line", translate=True, help="What the company does.")
    url = fields.Char("Link")
    show_address = fields.Boolean("Show the Address", default=True)
    open_link = fields.Boolean("Visitors Can Open It", default=True)
    picture = WebpImage(
        "Page Picture", max_width=1200, max_height=7000,
        help="The whole page from top to bottom, it moves under the pointer.")
    picture_small = WebpImage("Page Picture for Cards", related="picture", max_width=640, max_height=7000, store=True)
    case_study_id = fields.Many2one("sameh.case.study", "Project Page", ondelete="set null", index="btree_not_null")

    @api.model
    def _pr_full_url(self, vals):
        url = (vals.get("url") or "").strip()
        if not url:
            return vals
        return dict(vals, url=url if "://" in url else "https://" + url)

    @api.model_create_multi
    def create(self, vals_list):
        items = super().create([self._pr_full_url(vals) for vals in vals_list])
        self.env.registry.clear_cache("templates")
        return items

    def write(self, vals):
        result = super().write(self._pr_full_url(vals))
        # Visitors get kept pages, a change must show at once.
        self.env.registry.clear_cache("templates")
        return result

    def unlink(self):
        result = super().unlink()
        self.env.registry.clear_cache("templates")
        return result

    @api.model
    def _pr_items(self, home=False):
        """(websites, clients) that visitors may see, in the order of the backend."""
        home = [("home_show", "=", True)] if home else []
        return self.search([("is_published", "=", True)] + home), self.env["sameh.work.client"].search([("wall_show", "=", True)] + home)

    def _pr_domain(self):
        self.ensure_one()
        return host_of(self.url) if self.show_address else ""

    def _pr_link(self):
        """Where a click leads: the website itself, else the project page."""
        self.ensure_one()
        return self.url if self.open_link and self.url else False

    def _pr_project(self):
        self.ensure_one()
        work = self.case_study_id.sudo()
        return work.website_url if work.is_published else False

    def action_take_picture(self):
        """A new picture of the whole public page."""
        chrome = self.env["sameh.case.study"]._sw_chrome()
        if not capture.can_capture(chrome):
            raise UserError(_("There is no Chrome on this server. Upload a picture of the page instead."))
        for item in self:
            if not item.url:
                raise UserError(_("Write the link first."))
            try:
                address = link.fetch(item.url)[0]
            except link.LinkError:
                raise UserError(_("The website did not answer. The last picture is still in place.")) from None
            data = capture.capture(address, chrome)
            if not data:
                raise UserError(_("The page could not be photographed. Some websites refuse it, so upload a picture instead."))
            item.picture = base64.b64encode(data)
        return True
