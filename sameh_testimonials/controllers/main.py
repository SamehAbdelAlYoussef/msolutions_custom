import base64
import collections
import datetime
import io
import logging

from PIL import Image, ImageOps

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)

MAX_FILE = 4 * 1024 * 1024
MAX_PIXELS = 40_000_000
FORMATS = ("PNG", "JPEG", "WEBP")
LIMITS = {"name": 100, "role": 100, "company": 100, "quote": 1500}


def clean_image(data):
    """Decode and draw again as a new PNG: only pixels survive, no metadata
    and nothing hidden in the file. Returns None when it is not an image."""
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as image:
            if image.width * image.height > MAX_PIXELS:
                return None
            image = ImageOps.exif_transpose(image)
            image = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
            image.thumbnail((512, 512))
            clean = Image.new(image.mode, image.size)
            clean.paste(image)
            out = io.BytesIO()
            clean.save(out, "PNG", optimize=True)
            return base64.b64encode(out.getvalue())
    except Exception:  # noqa: BLE001  PIL raises many kinds on broken files
        _logger.info("Review link: unreadable image refused")
        return None


class TestimonialController(http.Controller):

    def _failures(self):
        """Failed attempts by address, like Odoo's login cooldown (and with
        its two settings), but counted apart so neither can reset the other."""
        registry = request.env.registry
        if not hasattr(registry, "_review_failures"):
            registry._review_failures = collections.defaultdict(lambda: (0, datetime.datetime.min))
        return registry._review_failures

    def _count_failure(self):
        failures, source = self._failures(), request.httprequest.remote_addr
        failures[source] = (failures[source][0] + 1, datetime.datetime.now())

    def _page(self, status, code=200, **values):
        response = request.render("sameh_testimonials.review_page", {"status": status, "errors": [], "form": {}, **values}, status=code)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        return response

    @http.route("/review/<int:testimonial_id>/<string:token>", type="http", auth="public", website=True,
                multilang=False, sitemap=False, methods=["GET", "POST"], max_content_length=10 * 1024 * 1024)
    def review(self, testimonial_id, token, **post):
        count, last = self._failures().get(request.httprequest.remote_addr, (0, datetime.datetime.min))
        if request.env["res.users"].sudo()._on_login_cooldown(count, last):
            return self._page("busy", 429)
        testimonial = request.env["sameh.testimonial"].sudo().browse(testimonial_id)
        is_post = request.httprequest.method == "POST"
        if is_post:
            # Two posts at once: the second waits, then finds the link used.
            request.env.cr.execute("SELECT id FROM sameh_testimonial WHERE id = %s FOR UPDATE", [testimonial_id])
            testimonial.invalidate_recordset()
        if not testimonial._link_is_valid(token):
            self._count_failure()
            return self._page("invalid", 404)
        if not is_post:
            return self._page("form")

        vals = {key: str(post.get(key) or "").replace("\x00", "").strip() for key in LIMITS}
        lang = "ar" if post.get("lang") == "ar" else "en"
        errors = []
        if not vals["name"] or not vals["quote"]:
            errors.append(("Please fill in your name and your review.", "يرجى كتابة الاسم والرأي."))
        if any(len(vals[key]) > limit for key, limit in LIMITS.items()):
            errors.append(("One of the texts is too long.", "أحد النصوص أطول من المسموح."))
        if post.get("consent") != "1":
            errors.append(("Please tick the box to agree to publication.", "يرجى الموافقة على النشر."))
        images = {}
        for key in ("photo", "logo"):
            upload = request.httprequest.files.get(key)
            if not upload or not upload.filename:
                continue
            data = upload.read(MAX_FILE + 1)
            image = clean_image(data) if len(data) <= MAX_FILE else None
            if image:
                images[key] = image
            else:
                errors.append(("The %s must be a PNG, JPG or WebP image up to 4 MB." % key,
                               "يجب أن تكون الصورة بصيغة PNG أو JPG أو WebP وبحجم لا يتجاوز 4 ميجابايت."))
        if errors:
            self._count_failure()
            return self._page("form", 400, errors=errors, form={**vals, "lang": lang})
        testimonial._receive({**vals, **images}, lang)
        return self._page("done")
