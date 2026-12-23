import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

LINK_RE = r"/(?![/\\])[^\s<>\"'\\]*"


class SamehAiOffer(models.Model):
    _name = "sameh.ai.offer"
    _description = "Assistant Offer"
    _order = "sequence, id desc"

    name = fields.Char("Title", required=True)
    text = fields.Text(required=True, help="Shown as written. Only what you really offer.")
    url = fields.Char("Link", required=True, default="/contactus", help="A page of this website, for example /services/odoo-support.")
    lang = fields.Selection(selection=lambda self: self.env["res.lang"].get_installed(), string="Language", required=True,
                            default=lambda self: self.env.lang)
    date_start = fields.Date("From", required=True, default=fields.Date.context_today)
    date_end = fields.Date("Until", required=True)
    is_published = fields.Boolean("Published", copy=False)
    sequence = fields.Integer(default=10)
    website_id = fields.Many2one("website", ondelete="cascade", help="Empty: every website.")

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for offer in self:
            if offer.date_end < offer.date_start:
                raise ValidationError(_("The offer ends before it starts."))

    @api.constrains("url")
    def _check_url(self):
        for offer in self:
            if not re.fullmatch(LINK_RE, offer.url or ""):
                raise ValidationError(_("The link must be a page of this website and start with one slash."))

    @api.model
    def _active(self, website, lang):
        today = fields.Date.today()
        return self.sudo().search([
            ("is_published", "=", True), ("lang", "=", lang), ("date_start", "<=", today), ("date_end", ">=", today),
            ("website_id", "in", (False, website.id)),
        ], limit=5)

    @api.model
    def _for_chat(self, website, lang):
        """Offers as plain data: the ones written here, then the running website offers of sameh_ads when it is installed."""
        found = [{"id": offer.id, **offer._card(website)} for offer in self._active(website, lang)]
        if "sameh.ad" in self.env:
            Ad = self.env["sameh.ad"].sudo().with_context(lang=lang)
            for ad in Ad.search(Ad._running_domain() & Domain("website_id", "in", (False, website.id)), limit=5):
                url = ad._href(website)
                # Only offers written in this language, that lead to a page of this website.
                if url and re.fullmatch(LINK_RE, url) and not ad._missing_languages([lang]):
                    found.append({
                        "id": -ad.id, "kind": "offer", "title": ad.headline, "text": ad.text or "", "service_id": ad.service_id.id,
                        "url": self.env["sameh.ai.chunk"]._localized_url(website, lang, url)})
        return found[:6]

    def _card(self, website):
        self.ensure_one()
        return {
            "kind": "offer", "title": self.name, "text": self.text,
            "url": self.env["sameh.ai.chunk"]._localized_url(website, self.lang, self.url),
        }
