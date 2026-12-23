import logging

from odoo import api, models
from odoo.http import request

_logger = logging.getLogger(__name__)
QUIET_PATHS = ("/web/", "/contactus", "/shop/cart", "/shop/checkout", "/shop/payment", "/payment", "/my", "/privacy", "/support/ticket", "/support/received")


class Website(models.Model):
    _inherit = "website"

    def _sa_assistant_ready(self):
        provider = self.env["sameh.ai.provider"]
        return provider._get("assistant_enabled") and bool(provider._providers("chat"))

    def _sa_chat_providers(self):
        """Who receives the questions: shown on the privacy page."""
        return self.env["sameh.ai.provider"]._providers("chat")

    def _sa_page(self, record):
        """What the assistant knows about this page and says first."""
        Greeting = self.env["sameh.ai.greeting"]
        path = request.httprequest.path if request else "/"
        for lang in self.language_ids:
            if path.startswith("/%s/" % lang.url_code):
                path = path[len(lang.url_code) + 1:]
        return {
            **Greeting._for_page(record), "token": Greeting._page_token(record),
            # It never opens by itself where the visitor is busy with a form.
            "quiet": path.startswith(QUIET_PATHS),
            "sound": self.env["sameh.ai.provider"]._get("sound"),
        }

    def _sa_retention_days(self):
        return self.env["sameh.ai.provider"]._get("retention_days")

    @api.model
    def _sa_create_privacy_page(self):
        """/privacy is made once. A page that is already there is left as it is."""
        pages = self.env["website.page"].search([("url", "=", "/privacy")])
        if not pages:
            self.env["website.page"].create({
                "url": "/privacy", "view_id": self.env.ref("sameh_ai.privacy_page").id, "is_published": True})
        elif not any("sameh_ai.privacy_processing" in (page.view_id.arch_db or "") for page in pages):
            _logger.warning("sameh_ai: /privacy exists already. Add <t t-call=\"sameh_ai.privacy_processing\"/> to it by hand.")
