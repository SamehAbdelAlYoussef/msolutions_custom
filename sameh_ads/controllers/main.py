import re
from urllib.parse import urlsplit

from odoo import http
from odoo.http import request

from ..models.website import PAGE_KINDS

SIZES = {"w": "image_1920", "s": "image_512", "p": "image_phone"}


class SamehOffers(http.Controller):
    """Short neutral addresses on purpose: ad blockers hide anything called ad or banner."""

    def _is_editor(self):
        return request.env.user.has_group("website.group_website_designer")

    @http.route("/sd/pic/<int:offer_id>/<string:size>/<int:unique>", type="http", auth="public", readonly=True, sitemap=False, save_session=False)
    def picture(self, offer_id, size, unique, **kwargs):
        offer = request.env["sameh.ad"].sudo().browse(offer_id).exists()
        if size not in SIZES or not offer or not offer[SIZES[size]] or not (offer.state == "approved" or self._is_editor()):
            raise request.not_found()
        stream = request.env["ir.binary"]._get_stream_from(offer, SIZES[size])
        stream.public = offer.state == "approved"
        return stream.get_response(immutable=True, max_age=http.STATIC_CACHE_LONG, content_security_policy="default-src 'none'")

    @http.route("/sd/set/<int:picture_id>/<string:size>/<int:unique>", type="http", auth="public", readonly=True, sitemap=False, save_session=False)
    def more(self, picture_id, size, unique, **kwargs):
        picture = request.env["sameh.ad.picture"].sudo().browse(picture_id).exists()
        name = {"w": "image", "p": "image_small"}.get(size)
        if not name or not picture or not picture[name] or not (picture.ad_id.state == "approved" or self._is_editor()):
            raise request.not_found()
        stream = request.env["ir.binary"]._get_stream_from(picture, name)
        stream.public = picture.ad_id.state == "approved"
        return stream.get_response(immutable=True, max_age=http.STATIC_CACHE_LONG, content_security_policy="default-src 'none'")

    def _counted_offer(self, o):
        """The offer of this count, or nothing for robots, employees and other sites."""
        headers = request.httprequest.headers
        origin = headers.get("Origin") or headers.get("Referer") or ""
        if urlsplit(origin).netloc != request.httprequest.host or request.env["ir.http"].is_a_bot():
            return None
        if request.env.user._is_internal() or not re.fullmatch(r"[0-9]{1,9}", o or ""):
            return None
        offer = request.env["sameh.ad"].sudo().browse(int(o)).exists()
        return offer if offer and offer.is_running else None

    @http.route("/sd/seen", type="http", auth="public", methods=["POST"], csrf=False, website=True, sitemap=False, save_session=False)
    def seen(self, o=None, **kwargs):
        offer = self._counted_offer(o)
        if offer:
            request.env["sameh.ad.stat"].sudo()._count(offer, "views")
        return request.make_response("", status=204)

    @http.route("/sd/go", type="http", auth="public", methods=["POST"], csrf=False, website=True, sitemap=False, save_session=False)
    def go(self, o=None, **kwargs):
        offer = self._counted_offer(o)
        response = request.make_response("", status=204)
        if offer:
            request.env["sameh.ad.stat"].sudo()._count(offer, "clicks")
            # The number of the offer, not of the visitor. Odoo drops it when optional cookies are refused.
            response.set_cookie("sd_o", str(offer.id), max_age=86400, httponly=True, samesite="Lax", cookie_type="optional")
        return response

    @http.route("/sd/block", type="http", auth="public", website=True, sitemap=False, readonly=True, save_session=False)
    def block(self, page="", o=None, **kwargs):
        """The strip for the building block, fresh although the page itself may be cached."""
        website = request.website
        Offer = request.env["sameh.ad"].sudo()
        offers = Offer
        match = re.fullmatch(r"([a-z.]+),([0-9]{1,9})", page)
        if match and match[1] in PAGE_KINDS and match[1] in request.env:
            record = request.env[match[1]].sudo().browse(int(match[2])).exists()
            if record:
                offers = website._sd_offers(record, "strip")
        if o and re.fullmatch(r"[0-9]{1,9}", o):
            chosen = Offer.browse(int(o)).exists()
            if chosen and chosen.is_running and chosen._href(website):
                offers = chosen
        html = request.env["ir.qweb"]._render("sameh_ads.slot", {
            "website": website, "design": "strip", "offers": offers, "sd_plain": True,
        }) if offers else ""
        return request.make_response(html, headers=[("Content-Type", "text/html; charset=utf-8"), ("X-Robots-Tag", "noindex")])

    @http.route("/sd/look/<int:offer_id>", type="http", auth="user", website=True, sitemap=False, readonly=True)
    def look(self, offer_id, **kwargs):
        offer = request.env["sameh.ad"].browse(offer_id).exists()
        if not offer or not self._is_editor():
            raise request.not_found()
        return request.render("sameh_ads.look", {"offer": offer})
