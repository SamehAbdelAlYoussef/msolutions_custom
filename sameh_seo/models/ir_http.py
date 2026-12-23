from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _match(cls, path):
        """A page opened from an Arabic search result stays Arabic.

        Odoo sends a first visit to the language of the browser. Many people who search
        in Arabic use a phone in English, and would land on another text than the one
        they chose. So only the home page follows the browser; on every other page the
        address decides, and the language button still does what it always did."""
        if (request and not hasattr(request, "is_frontend") and path != "/"
                and request.httprequest.method in ("GET", "HEAD") and not request.cookies.get("frontend_lang")
                and not request.session.uid):
            # The browser may ask for a language that is not installed (ar-SY, ar-EG). Odoo refuses
            # that language as soon as it has to read a record, so it must be gone before the lookup.
            request.update_context(lang="en_US")
            request.update_context(lang=request.env["ir.http"]._get_default_lang().code)
        return super()._match(path)
