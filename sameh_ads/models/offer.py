import re

from odoo import _, api, fields, models
from odoo.addons.sameh_seo.models.seo_mixins import is_safe_url
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import SQL

PAGE_RE = re.compile(r"/(?![/\\])[^\s<>\"'\\]*")
WORD_CUT_RE = re.compile(r"[,،;\n]+")
SLUGS_RE = re.compile(r"[a-z0-9-]+(\s*,\s*[a-z0-9-]+)*")
MAX_CHOICES = 3
MAX_OPEN = 14
TEXTS = ("headline", "text", "button_label", "button_short", "image_alt")

# Promises the owner has to be able to prove. Only a reminder on the form: the
# owner decides. (pattern, kind)
CLAIMS = [
    (r"\d+\s*\+?\s*(years?|yrs)\b|years of experience|(سنة|سنوات|سنين|أعوام)", "years"),
    (r"%|٪|\bdiscount|\boff\b|\bsale\b|خصم|تخفيض", "discount"),
    (r"\bfree\b|مجان", "free"),
    (r"guarantee|\bensure[sd]?\b|نضمن|أضمن|مضمون|ضمان", "guarantee"),
    (r"limited time|last chance|hurry|only \d+ left|today only|لفترة محدودة|آخر فرصة|سارع|اليوم فقط", "pressure"),
    (r"\bbest\b|number one|#1|cheapest|\bالأفضل\b|رقم واحد|الأرخص", "best"),
]


class SamehAd(models.Model):
    _name = "sameh.ad"
    _description = "Website Offer"
    _inherit = ["image.mixin"]
    _order = "priority desc, id desc"

    name = fields.Char("Internal Name", required=True, help="Only you see it.")
    headline = fields.Char(required=True, translate=True)
    text = fields.Text("Short Text", translate=True, help="One or two sentences.")
    button_label = fields.Char("Button", required=True, translate=True, default="See the service")
    button_short = fields.Char(
        "Short Button", translate=True, help="One or two words, for the narrow card beside the text. Empty: the normal button text.")
    service_id = fields.Many2one(
        "sameh.service", "Offered Service", ondelete="set null", index="btree_not_null",
        help="The strip and the corner card never appear on the page of this service. They come first on related pages.")
    link_type = fields.Selection([
        ("service", "Page of the offered service"), ("form", "Request form of the offered service"), ("page", "Another page of this website"),
        ("whatsapp", "WhatsApp"), ("url", "Other website"),
    ], "Button Opens", required=True, default="service")
    link = fields.Char("Address", help="A page such as /contactus, or a full address that starts with https://.")

    whatsapp_too = fields.Boolean("WhatsApp as a second link", help="In the offer beside the text and in the chat.")
    show_available = fields.Boolean(
        "Say \"Available now\"", help="Appears only while Available Now is switched on in the website settings.")

    image_1920 = fields.Image("Picture", help="Wide picture, about 2 to 1, with the subject in the middle: narrow cards show only the middle.")
    image_phone = fields.Image("Phone Picture", max_width=1000, max_height=1000, help="Optional, about 16 to 10.")
    image_alt = fields.Char("Picture Description", translate=True, help="What the picture shows, for people who cannot see it.")

    picture_ids = fields.One2many(
        "sameh.ad.picture", "ad_id", "More Pictures", copy=True,
        help="The wide strip shows them one after the other, after the first picture.")

    search_words = fields.Text(
        "What Visitors Search For",
        help="Words and short phrases in Arabic and English, separated by commas. A visitor who searched for one of them, "
             "on this website or in an advertisement that leads here, sees this offer first.")

    show_strip = fields.Boolean("Wide strip in the page", default=True)
    show_side = fields.Boolean(
        "Beside the text", default=True,
        help="On articles, services, projects, countries and industries about the offered service. "
             "Follows the reader on a wide screen; on a small screen it is a tile inside the text.")
    show_corner = fields.Boolean("Small card at the corner")

    target = fields.Selection([
        ("all", "All pages"), ("chosen", "Chosen places"),
    ], "Show On", required=True, default="all")
    service_ids = fields.Many2many(
        "sameh.service", "sameh_ad_service_rel", "ad_id", "service_id", "Service Pages",
        help="The pages of these services and the articles about them.")
    industry_slugs = fields.Char(
        "Industry Pages", help="Last part of the page address, separated by commas, for example: retail, clinics.")
    on_posts = fields.Boolean("All articles")
    on_projects = fields.Boolean("All projects")
    country_ids = fields.Many2many("res.country", "sameh_ad_country_rel", "ad_id", "country_id", "Country Pages")

    date_start = fields.Date("From")
    date_end = fields.Date("Until", help="Last day. Empty: no end.")
    priority = fields.Selection([("0", "Normal"), ("1", "Higher"), ("2", "High"), ("3", "First")], default="0")
    visitor_limit = fields.Integer(
        "Views per Visitor", default=12, help="In seven days, counted in the browser of the visitor. 0: no limit.")
    website_id = fields.Many2one("website", ondelete="cascade", help="Empty: every website.")
    active = fields.Boolean(default=True)
    state = fields.Selection([("draft", "Draft"), ("approved", "Approved")], default="draft", required=True, copy=False, index=True)
    is_running = fields.Boolean("On the Website Now", compute="_compute_is_running", search="_search_is_running")

    stat_ids = fields.One2many("sameh.ad.stat", "ad_id")
    views = fields.Integer(compute="_compute_totals")
    clicks = fields.Integer(compute="_compute_totals")
    leads = fields.Integer(
        compute="_compute_totals", help="Requests sent from the website within a day after a click on this offer.")
    click_rate = fields.Float("Clicks per 100 Views", compute="_compute_totals", digits=(5, 1))

    review_note = fields.Text("To Check", compute="_compute_review_note")
    made_with_ai = fields.Boolean(readonly=True, copy=False)
    ai_step = fields.Selection([("text", "Text"), ("pictures", "Pictures")], "AI Is Writing", readonly=True, copy=False, index="btree_not_null")
    ai_goal = fields.Text(readonly=True, copy=False)
    ai_pictures = fields.Integer(readonly=True, copy=False)
    ai_error = fields.Char("AI Stopped", readonly=True, copy=False)

    # ------------------------------------------------------------------
    # Computed
    # ------------------------------------------------------------------

    @api.model
    def _running_domain(self):
        today = fields.Date.today()
        return Domain([
            ("state", "=", "approved"), ("active", "=", True),
            "|", ("date_start", "=", False), ("date_start", "<=", today),
            "|", ("date_end", "=", False), ("date_end", ">=", today),
        ])

    @api.depends("state", "active", "date_start", "date_end")
    def _compute_is_running(self):
        today = fields.Date.today()
        for offer in self:
            offer.is_running = (
                offer.state == "approved" and offer.active
                and (not offer.date_start or offer.date_start <= today)
                and (not offer.date_end or offer.date_end >= today))

    def _search_is_running(self, operator, value):
        if operator != "in":
            return NotImplemented
        return self._running_domain() if True in value else ~self._running_domain()

    @api.depends("stat_ids.views", "stat_ids.clicks", "stat_ids.leads")
    def _compute_totals(self):
        totals = {
            offer.id: numbers for offer, *numbers in self.env["sameh.ad.stat"]._read_group(
                [("ad_id", "in", self.ids)], ["ad_id"], ["views:sum", "clicks:sum", "leads:sum"])}
        for offer in self:
            offer.views, offer.clicks, offer.leads = totals.get(offer._origin.id, (0, 0, 0))
            offer.click_rate = 100 * offer.clicks / offer.views if offer.views else 0

    @api.depends(*TEXTS, "image_1920")
    @api.depends_context("lang")
    def _compute_review_note(self):
        labels = {
            "years": _("It names a number of years."),
            "discount": _("It mentions a discount or a percentage. Is it real?"),
            "free": _("It says something is free. Is it?"),
            "guarantee": _("It guarantees something. Can you keep it?"),
            "pressure": _("It puts the visitor under time pressure."),
            "best": _("It says you are the best. Can you prove it?"),
        }
        languages = [code for code, _name in self.env["res.lang"].get_installed()]
        for offer in self:
            notes = []
            if isinstance(offer.id, int):
                texts = " \n ".join(filter(None, (
                    offer.with_context(lang=code)[name] for code in languages for name in TEXTS)))
                missing = offer._missing_languages(languages)
                if missing:
                    notes.append(_("No translation yet, so visitors do not see it in: %s", ", ".join(missing)))
            else:
                texts = " \n ".join(filter(None, (offer[name] for name in TEXTS)))
            notes += [labels[kind] for pattern, kind in CLAIMS if re.search(pattern, texts, re.I)]
            offer.review_note = "\n".join(notes) or False

    def _missing_languages(self, languages):
        """Names of the languages in which the headline was never written."""
        self.ensure_one()
        self.flush_recordset(["headline"])
        written = self.env.execute_query(SQL("SELECT headline FROM sameh_ad WHERE id = %s", self.id))[0][0] or {}
        # The first language of the text itself is stored as en_US.
        names = dict(self.env["res.lang"].get_installed())
        return [names[code] for code in languages if not written.get(code)]

    # ------------------------------------------------------------------
    # Checks
    # ------------------------------------------------------------------

    @api.constrains("date_start", "date_end")
    def _check_dates(self):
        for offer in self:
            if offer.date_start and offer.date_end and offer.date_end < offer.date_start:
                raise ValidationError(_("The offer ends before it starts."))

    @api.constrains("link_type", "link", "service_id", "state")
    def _check_link(self):
        for offer in self:
            if offer.link_type == "page" and not PAGE_RE.fullmatch(offer.link or ""):
                raise ValidationError(_("The address must be a page of this website and start with one slash."))
            if offer.link_type == "url" and not is_safe_url(offer.link):
                raise ValidationError(_("The address must be complete and start with https:// or http://."))
            if offer.link_type in ("service", "form") and offer.state == "approved" and not offer.service_id:
                raise ValidationError(_("Choose the offered service, or another target for the button."))

    @api.constrains("visitor_limit")
    def _check_limit(self):
        for offer in self:
            if offer.visitor_limit < 0:
                raise ValidationError(_("The limit cannot be negative."))

    @api.constrains("industry_slugs")
    def _check_industries(self):
        for offer in self:
            if offer.industry_slugs and not SLUGS_RE.fullmatch(offer.industry_slugs.strip()):
                raise ValidationError(_("Write the page addresses of the industries in small Latin letters, separated by commas."))

    @api.constrains("state", "image_1920", "image_alt")
    def _check_complete(self):
        for offer in self:
            if offer.state == "approved" and not (offer.image_1920 and offer.image_alt):
                raise ValidationError(_("An approved offer needs a picture and a description of the picture."))

    # ------------------------------------------------------------------
    # Life cycle. Odoo keeps ready pages for an hour: a change empties that store.
    # ------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        offers = super().create(vals_list)
        if "approved" in offers.mapped("state"):
            self.env.registry.clear_cache("templates")
        return offers

    def write(self, vals):
        was_public = "approved" in self.mapped("state")
        result = super().write(vals)
        if was_public or vals.get("state") == "approved":
            self.env.registry.clear_cache("templates")
        return result

    def unlink(self):
        self.env.registry.clear_cache("templates")
        return super().unlink()

    def copy_data(self, default=None):
        return [dict(vals, name=_("%s (copy)", offer.name))
                for offer, vals in zip(self, super().copy_data(default=default))]

    def action_approve(self):
        self.write({"state": "approved"})

    def action_draft(self):
        self.write({"state": "draft"})

    def action_preview(self):
        self.ensure_one()
        return {"type": "ir.actions.act_url", "url": "/sd/look/%d" % self.id, "target": "new"}

    def action_results(self):
        self.ensure_one()
        return {
            **self.env["ir.actions.act_window"]._for_xml_id("sameh_ads.stat_action"),
            "domain": [("ad_id", "=", self.id)], "context": {},
        }

    # ------------------------------------------------------------------
    # What the page needs
    # ------------------------------------------------------------------

    def _href(self, website):
        """Address of the button, or False when it leads nowhere now."""
        self.ensure_one()
        if self.link_type == "whatsapp":
            return website._ss_whatsapp_url(self.service_id.name if self.service_id else None) or "/contactus"
        if self.link_type in ("service", "form"):
            if not self.service_id.is_published:
                return False
            if self.link_type == "service":
                return self.service_id.website_url
            return self._support_form(website) or self.service_id.website_url + "#ss-contact"
        return self.link

    def _support_form(self, website):
        """The ticket form of the module Sameh Support, when it is there."""
        if self.service_id.slug == "odoo-support" and self.env["website.page"].sudo().search_count(
                [("url", "=", "/support"), ("is_published", "=", True), ("website_id", "in", (False, website.id))], limit=1):
            return "/support#ticket"
        return False

    def _side_href(self, website, record=None):
        """On the page of the service itself the button goes to its form."""
        href = self._href(website)
        if href and self.link_type == "service" and self.service_id == record:
            return href + "#ss-contact"
        return href

    def _whatsapp(self, website):
        if not self.whatsapp_too or self.link_type == "whatsapp":
            return False
        return website._ss_whatsapp_url(self.service_id.name if self.service_id else None)

    def _available(self, website):
        return bool(self.show_available and website.sudo().sd_available)

    def _written_in(self, lang):
        """Only offers written in this language."""
        if not self:
            return self
        self.flush_recordset(["headline"])
        written = {row[0] for row in self.env.execute_query(SQL(
            "SELECT id FROM sameh_ad WHERE id IN %s AND headline ->> %s <> ''", tuple(self.ids), lang))}
        return self.filtered(lambda offer: offer.id in written)

    @api.model
    def _for_page(self, record=None):
        """The one offer that fits a page, as plain data. For other modules, see README.

        ``record``: the main record of the page (service, article, country page,
        industry, project or website page), or nothing for the general offer.
        Texts are in the language of the environment. {} when no offer runs.
        """
        website = self.env["website"].get_current_website()
        Offer = self.env["sameh.ad"].sudo()
        offer = Offer
        if record:
            for design in ("side", "strip", "corner"):
                offer = website._sd_offers(record, design)[:1]
                if offer:
                    break
        if not offer:
            running = Offer.search(Offer._running_domain() & Domain("target", "=", "all") & Domain("website_id", "in", (False, website.id)))
            running = running._written_in(self.env.lang or "en_US").filtered(lambda offer: offer._href(website))
            offer = running.sorted(lambda offer: (bool(offer.service_id), -int(offer.priority or 0), -offer.id))[:1]
        if not offer:
            return {}
        service = offer.service_id
        return {
            "id": offer.id, "headline": offer.headline, "text": offer.text or "", "button": offer.button_label,
            "url": offer._side_href(website, record), "whatsapp_url": offer._whatsapp(website) or "",
            "image_url": offer._picture("s"), "image_alt": offer.image_alt or "",
            "available": offer._available(website), "service_slug": service.slug or "", "service_name": service.name or "",
        }

    def _words(self):
        """The search words for the script in the page: name of the service first, then the words of the owner."""
        self.ensure_one()
        service = self.service_id
        words = [service.name] if service else []
        words += WORD_CUT_RE.split(self.search_words or "")
        return ",".join(dict.fromkeys(" ".join(word.split()) for word in words if word and word.strip()))

    def _more_pictures(self):
        return self.picture_ids.filtered("image")

    def _related(self):
        """Up to three services that go with the offered one."""
        return self.service_id.related_service_ids.filtered("is_published")[:3]

    def _picture(self, size):
        """Own address for the pictures: /web/image/sameh.ad/... is hidden by ad blockers."""
        self.ensure_one()
        if size == "p" and not self.image_phone:
            size = "w"
        return "/sd/pic/%d/%s/%d" % (self.id, size, int(self.write_date.timestamp()))
