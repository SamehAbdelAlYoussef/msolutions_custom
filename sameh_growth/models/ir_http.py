import re

from odoo import models
from odoo.http import request

from ..tools import classify_source, clean_path, host_of

SESSION_KEY = "sg_first_visit"


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _post_dispatch(cls, response):
        # First: super() saves the session.
        cls._sg_remember_first_visit(response)
        cls._sg_mark_noindex(response)
        super()._post_dispatch(response)

    @classmethod
    def _sg_mark_noindex(cls, response):
        """Pages of a blog tag repeat a few cards of the blog, under the title of
        the blog. Search engines follow their links and leave them out. The same
        for Odoo's own page about the installed apps."""
        if getattr(request, "is_frontend", False) and getattr(response, "status_code", 0) == 200:
            path = clean_path(request.httprequest.path, request.env["website"]._sg_lang_codes())
            if re.match(r"/blog/(?:[^/]+/)?tag/|/website/info$", path):
                response.headers["X-Robots-Tag"] = "noindex, follow"

    @classmethod
    def _sg_remember_first_visit(cls, response):
        """Keep where the visit came from, once per session, on the server.

        Only the class, the host name of the referrer, the first page and the
        campaign tags are kept: no full referrer address and no IP.
        """
        if (
            SESSION_KEY in request.session
            or request.httprequest.method != "GET"
            or not getattr(request, "is_frontend", False)
            or getattr(response, "status_code", 0) != 200
            or not (getattr(response, "mimetype", "") or "").startswith("text/html")
            or request.env["ir.http"].is_a_bot()
        ):
            return
        params = request.httprequest.args
        referrer = request.httprequest.headers.get("Referer", "")
        utm = {key: (params.get("utm_" + key) or "").strip()[:80] for key in ("source", "medium", "campaign")}
        languages = request.env["website"]._sg_lang_codes()
        request.session[SESSION_KEY] = {
            "class": classify_source(
                referrer, host_of(request.httprequest.url_root), utm["source"], utm["medium"]),
            "host": host_of(referrer)[:120],
            "page": clean_path(request.httprequest.path, languages)[:250],
            **{"utm_" + key: value for key, value in utm.items() if value},
        }
