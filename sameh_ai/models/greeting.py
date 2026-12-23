import hmac
import hashlib

from odoo import _, api, fields, models

KINDS = [
    ("home", "Home page"), ("service", "Service page"), ("support", "Support article or support page"), ("article", "Other article"),
    ("industry", "Industry page"), ("country", "Country page"), ("project", "Project page"), ("other", "Every other page"),
]
MODEL_KINDS = {
    "sameh.service": "service", "sameh.industry": "industry", "sameh.country.page": "country", "sameh.case.study": "project",
}


class SamehAiGreeting(models.Model):
    """First words of the assistant. Written by the owner, no AI and no cost."""
    _name = "sameh.ai.greeting"
    _description = "Assistant Greeting"
    _order = "kind, sequence, id"
    _rec_name = "kind"

    kind = fields.Selection(KINDS, "Page", required=True, default="other")
    url_part = fields.Char(
        "Only When the Address Contains", help="For one page or subject, for example odoo-slow. Empty: every page of this kind.")
    text = fields.Text("First Words", required=True, translate=True, help="{page} is replaced by the name of the page.")
    short_text = fields.Char(
        "Short Line on Phones", translate=True, size=60, help="At most about 45 characters. Empty: a ready line for this kind of page.")
    ask_label = fields.Char("First Button", translate=True)
    ask_question = fields.Char("Question It Sends", translate=True, size=300)
    lead_label = fields.Char("Contact Button", translate=True, help="Opens the short contact form.")
    show_whatsapp = fields.Boolean("WhatsApp Button", default=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)

    @api.model
    def _short_line(self, kind):
        return {
            "home": _("Which Odoo service fits your business?"),
            "service": _("Does this service fit you? Ask me."),
            "support": _("A problem in Odoo? Describe it to me."),
            "article": _("A question about this article? Ask me."),
            "industry": _("What can Odoo do for your business?"),
            "country": _("Do you need Odoo help here? Ask me."),
            "project": _("Do you want something similar? Ask me."),
        }.get(kind) or _("A question about Odoo? Ask me.")

    @api.model
    def _page_kind(self, record):
        """Kind of page from the record behind it, never from text in the request."""
        name = getattr(record, "_name", None)
        if not name or len(record) != 1:
            return "other"
        record = record.sudo()
        if name == "blog.post":
            return "support" if "support" in "%s %s" % (record.seo_name or "", record.blog_id.seo_name or "") else "article"
        if name == "website.page":
            return {"/": "home", "/support": "support"}.get(record.url, "other")
        return MODEL_KINDS.get(name, "other")

    @api.model
    def _for_page(self, record):
        kind = self._page_kind(record)
        url = ""
        title = ""
        if kind != "other":
            record = record.sudo()
            url = "%s %s" % (record.website_url or "", record.seo_name or "") if "seo_name" in record._fields else record.website_url or ""
            title = record.name or ""
        greetings = self.sudo().search([("kind", "in", (kind, "other"))])
        # The most exact one: this address, then this kind, then every page.
        for wanted, exact in ((kind, True), (kind, False), ("other", False)):
            for greeting in greetings:
                if greeting.kind == wanted and (greeting.url_part in url if exact and greeting.url_part else not exact and not greeting.url_part):
                    return {
                        "kind": kind, "text": (greeting.text or "").replace("{page}", title),
                        "short": greeting.short_text or self._short_line(kind),
                        "ask_label": greeting.ask_label if greeting.ask_question else False,
                        "ask_question": (greeting.ask_question or "").replace("{page}", title)[:500],
                        "lead_label": greeting.lead_label, "whatsapp": greeting.show_whatsapp,
                    }
        return {"kind": kind, "text": False}

    # The page travels as "model,id,signature": a visitor cannot choose another record or add text.

    @api.model
    def _sign(self, value):
        secret = self.env["ir.config_parameter"].sudo().get_param("database.secret")
        return hmac.new(secret.encode(), ("sameh_ai_page|" + value).encode(), hashlib.sha256).hexdigest()[:32]

    @api.model
    def _page_token(self, record):
        name = getattr(record, "_name", None)
        if len(record or ()) != 1 or name not in (*MODEL_KINDS, "blog.post", "website.page"):
            return ""
        value = "%s,%d" % (name, record.id)
        return "%s,%s" % (value, self._sign(value))

    @api.model
    def _page_from_token(self, token, website, lang):
        """The public page behind the token, or None."""
        value, _comma, signature = (token if isinstance(token, str) and token.isascii() else "").rpartition(",")
        if not value or not hmac.compare_digest(signature, self._sign(value)):
            return None
        name, number = value.split(",")
        return self.env["sameh.ai.chunk"]._visible(website, lang, name, [int(number)])[:1] or None
