from odoo import api, fields, models
from odoo.addons.sameh_seo.webp import WebpImage


class SamehAdPicture(models.Model):
    _name = "sameh.ad.picture"
    _description = "Picture of an Offer"
    _order = "sequence, id"
    _rec_name = "alt"

    ad_id = fields.Many2one("sameh.ad", "Offer", required=True, index=True, ondelete="cascade")
    sequence = fields.Integer(default=10)
    image = WebpImage("Picture", max_width=1400, max_height=1400, help="Wide, about 2 to 1, with the subject in the middle.")
    image_small = WebpImage("Small Picture", related="image", max_width=800, max_height=800, store=True)
    alt = fields.Char("Description", translate=True, help="What the picture shows, for people who cannot see it.")
    prompt = fields.Text("Description for the AI", help="What Gemini draws. Empty: a picture of your own.")

    # Ready pages are kept for an hour, see sameh.ad.
    @api.model_create_multi
    def create(self, vals_list):
        self.env.registry.clear_cache("templates")
        return super().create(vals_list)

    def write(self, vals):
        self.env.registry.clear_cache("templates")
        return super().write(vals)

    def unlink(self):
        self.env.registry.clear_cache("templates")
        return super().unlink()

    def _address(self, size):
        self.ensure_one()
        return "/sd/set/%d/%s/%d" % (self.id, size, int(self.write_date.timestamp()))
