import base64
import io

# Odoo loads only a few PIL formats at start; this import adds WebP.
from PIL import Image, ImageOps, WebPImagePlugin  # noqa: F401

from odoo import api, fields, models

# What the header panel shows, or what decides whether a record is in it.
SHOWN = {"name", "slug", "summary", "menu_text", "is_published", "website_published", "active", "sequence",
         "website_id", "image_1920"}
THUMB = (512, 288)  # 16:9, sharp on dense screens


class SamehMenuSource(models.AbstractModel):
    """Records listed in a picture panel of the header.

    Odoo keeps complete website pages in a cache for up to an hour. The header is
    part of them, so a change that shows in the panel must empty that cache, as
    Odoo does itself when a menu changes."""
    _name = "sameh.menu.source"
    _description = "Listed in a header panel"

    menu_text = fields.Char("Text in the Menu", translate=True, help="A few words under the name in the header menu. "
                            "The start of the summary is used when empty.")

    image_menu = fields.Binary("Small Picture", compute="_compute_image_menu", store=True, attachment=True)

    @api.depends("image_1920")
    def _compute_image_menu(self):
        """Odoo does not resize WebP: image_256 would be the complete picture."""
        for record in self.with_context(bin_size=False):
            record.image_menu = False
            if not record.image_1920:
                continue
            try:
                picture = Image.open(io.BytesIO(base64.b64decode(record.image_1920))).convert("RGB")
            except (OSError, ValueError):  # an SVG, for example
                record.image_menu = record.image_1920
                continue
            out = io.BytesIO()
            ImageOps.fit(picture, THUMB, Image.Resampling.LANCZOS, centering=(0.5, 0)).save(out, "WEBP", quality=80)
            record.image_menu = base64.b64encode(out.getvalue())

    def _si_clear_pages(self):
        self.env.registry.clear_cache("templates")

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self._si_clear_pages()
        return records

    def write(self, vals):
        result = super().write(vals)
        if SHOWN & vals.keys():
            self._si_clear_pages()
        return result

    def unlink(self):
        self._si_clear_pages()
        return super().unlink()

    def update_field_translations(self, field_name, translations, *args, **kwargs):
        result = super().update_field_translations(field_name, translations, *args, **kwargs)
        if field_name in SHOWN:
            self._si_clear_pages()
        return result
