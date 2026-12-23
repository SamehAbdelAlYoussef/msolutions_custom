from urllib.parse import urlsplit

from odoo import fields, models
from odoo.fields import Domain
from odoo.tools import SQL

from .offer import MAX_CHOICES, MAX_OPEN

# Pages where an offer would be in the way of what the visitor is doing.
QUIET_PAGES = ("/contactus", "/privacy", "/terms", "/cookie-policy")
SUPPORT_PAGE = "/support"
SUPPORT_SERVICE = "odoo-support"
# Record of the page -> kind. Other pages (login, portal, forms) show no offers.
PAGE_KINDS = {
    "sameh.service": "service", "sameh.country.page": "country", "sameh.case.study": "project",
    "sameh.industry": "industry", "blog.post": "article",
    "sameh.page": "page", "blog.blog": "page", "website.page": "page",
}
# Pages with one subject: the offer beside the text follows it.
SUBJECT_KINDS = ("service", "country", "project", "industry", "article", "help")


class Website(models.Model):
    _inherit = "website"

    sd_available = fields.Boolean(
        "Available Now", help="Offers that are set to say it show \"Available now\". Switch it off when you cannot take new work.")

    def _sd_kind(self, record):
        kind = PAGE_KINDS.get(getattr(record, "_name", None))
        if not kind or len(record) != 1:
            return None
        if record._name == "website.page":
            url = record.sudo().url or ""
            if url.startswith(QUIET_PAGES):
                return None
            if url == SUPPORT_PAGE:
                return "help"
        return kind

    def _sd_topics(self, kind, record):
        """The services this page is about, the nearest first."""
        Service = self.env["sameh.service"].sudo()
        if kind == "service":
            return record
        if kind == "help":
            return Service.search([("slug", "=", SUPPORT_SERVICE)], limit=1)
        if kind == "article":
            # An article without services has the subject of its main guide.
            return record.related_service_ids or record.pillar_post_id.related_service_ids
        for name in ("related_service_ids", "service_ids"):
            if name in record._fields and record._fields[name].comodel_name == "sameh.service":
                return record[name]
        return Service

    def _sd_matches(self, offer, kind, record, topics):
        """True when the owner chose this page, None when the offer is for all pages."""
        if offer.target == "all":
            return None
        if kind == "article":
            return offer.on_posts or bool(topics & offer.service_ids)
        if kind in ("service", "help"):
            return bool(topics & offer.service_ids)
        if kind == "project":
            return offer.on_projects
        if kind == "country":
            return record.country_id in offer.country_ids
        if kind == "industry":
            return record.slug in [slug.strip() for slug in (offer.industry_slugs or "").split(",")]
        return False

    def _sd_offers(self, record, design, skip=None):
        """Running offers for this page and design, best first.

        design: "strip", "corner" or "side". The strip and the corner card show
        something else than the page; the side offer answers the page itself.
        """
        self.ensure_one()
        kind = self._sd_kind(record)
        Offer = self.env["sameh.ad"].sudo()
        if not kind or (design == "side") != (kind in SUBJECT_KINDS) and design != "strip" or (design, kind) == ("strip", "help"):
            return Offer
        record = record.sudo()
        offers = Offer.search(
            Offer._running_domain() & Domain("show_" + design, "=", True) & Domain("website_id", "in", (False, self.id)))
        offers = offers._written_in(self.env.lang or "en_US") - (skip or Offer)
        topics = self._sd_topics(kind, record)
        near = record.related_service_ids if kind == "service" and design != "side" else topics
        path = (record.url if "url" in record._fields else record.website_url if "website_url" in record._fields else "") or ""

        ranked = []
        for offer in offers:
            chosen = self._sd_matches(offer, kind, record, topics)
            href = urlsplit(offer._href(self) or "")
            is_here = not href.netloc and href.path.rstrip("/") == path.rstrip("/")
            if design == "side":
                answers = bool(offer.service_id) and offer.service_id == topics[:1]
                if not href.geturl() or chosen is False and not answers:
                    continue
                if is_here and not href.fragment and offer.service_id != record:
                    continue
                # Nothing about this subject: the offer without a service is the general one.
                rank = 0 if answers and chosen else 1 if answers else 2 if chosen else 3 if offer.service_id in near else 4 if not offer.service_id else 5
            else:
                if not href.geturl() or is_here or chosen is False and kind != "page" or kind == "service" and offer.service_id == record:
                    continue
                rank = 0 if chosen else 1 if offer.service_id in near else 2 if chosen is None else 3  # 3: only for who looks for it
            ranked.append((rank, -int(offer.priority or 0), -offer.id, offer))
        return Offer.browse([offer.id for *_order, offer in sorted(ranked, key=lambda line: line[:3])[:MAX_OPEN if kind == "page" else MAX_CHOICES]])

    def _sd_search_offers(self):
        """The result page of the website search has no record: every running strip, the browser takes the one that answers."""
        self.ensure_one()
        Offer = self.env["sameh.ad"].sudo()
        offers = Offer.search(
            Offer._running_domain() & Domain("show_strip", "=", True)
            & Domain("website_id", "in", (False, self.id)))
        return offers._written_in(self.env.lang or "en_US").filtered(lambda offer: offer._href(self))[:MAX_OPEN]

    def _sd_is_open(self, record):
        """Pages without one subject (home, lists): there the interest of the visitor decides."""
        return self._sd_kind(record) in (None, "page")

    def _sd_topic_slugs(self, record):
        """What this page says about the interest of its reader, for the script in the page."""
        kind = self._sd_kind(record)
        if kind not in SUBJECT_KINDS:
            return ""
        topics = self._sd_topics(kind, record.sudo())
        return ",".join(slug for slug in topics.filtered("is_published")[:3].mapped("slug") if slug)

    def _sd_side(self, record):
        return self._sd_offers(record, "side")[:1]

    def _sd_strip(self, record, place):
        """The strip, when it belongs to this place: right after the text or before the footer."""
        in_body = self._sd_kind(record) in ("service", "country", "project", "article")
        if in_body != (place == "body"):
            return self.env["sameh.ad"].sudo()
        return self._sd_offers(record, "strip", skip=self._sd_side(record))

    def _sd_corner(self, record):
        """Only on pages without a side offer. The browser leaves out the offer already in the page."""
        return self._sd_offers(record, "corner")

    def _sd_page_ref(self, record):
        return "%s,%s" % (record._name, record.id) if self._sd_kind(record) else ""


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sd_available = fields.Boolean(related="website_id.sd_available", readonly=False)
