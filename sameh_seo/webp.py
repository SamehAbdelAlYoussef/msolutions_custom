import base64
import io

# Odoo loads only a few PIL formats at start; this import adds WebP.
from PIL import Image as Picture
from PIL import ImageOps, WebPImagePlugin  # noqa: F401

from odoo import fields
from odoo.tools.image import IMAGE_MAX_RESOLUTION

QUALITY = 82


class WebpImage(fields.Image):
    """An image field that keeps WebP in the size that was asked for.

    Odoo leaves WebP uploads as they are, so image_1024 or image_512 of one would
    be the complete picture, and it keeps a PNG or JPEG in its own heavier format.
    Whatever the owner uploads is stored here as WebP, no larger than the field
    allows. SVG, moving pictures and unreadable files are left to Odoo."""

    def _image_process(self, value, env):
        if not value or (self.readonly and not self.max_width and not self.max_height):
            return value
        try:
            data = base64.b64decode(value)
            picture = Picture.open(io.BytesIO(data))
            if getattr(picture, "is_animated", False) or picture.width * picture.height > IMAGE_MAX_RESOLUTION:
                return super()._image_process(value, env)
            limit = (self.max_width or picture.width, self.max_height or picture.height)
            is_webp = picture.format == "WEBP"
            if is_webp and picture.width <= limit[0] and picture.height <= limit[1]:
                return value
            picture = ImageOps.exif_transpose(picture)
            has_alpha = picture.mode in ("RGBA", "LA", "PA") or "transparency" in picture.info
            picture = picture.convert("RGBA" if has_alpha else "RGB")
            picture.thumbnail(limit, Picture.Resampling.LANCZOS)
            out = io.BytesIO()
            picture.save(out, "WEBP", quality=QUALITY, method=4)
        except (OSError, ValueError, SyntaxError):
            return super()._image_process(value, env)
        return base64.b64encode(out.getvalue())
