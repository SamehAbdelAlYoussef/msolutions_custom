from odoo import models
from odoo.http import request


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _match(cls, path):
        """The address decides the language, never the browser.

        Odoo sends a first visit to the language of the browser. Many customers use a phone
        or a computer in English and still want the Arabic website, also after an Arabic
        search result. The default language opens for everybody, and the language button
        still does what it always did."""
        if (request and not hasattr(request, "is_frontend")
                and request.httprequest.method in ("GET", "HEAD") and not request.cookies.get("frontend_lang")
                and not request.session.uid):
            # The browser may ask for a language that is not installed (ar-SY, ar-EG). Odoo refuses
            # that language as soon as it has to read a record, so it must be gone before the lookup.
            request.update_context(lang="en_US")
            request.update_context(lang=request.env["ir.http"]._get_default_lang().code)
        return super()._match(path)
