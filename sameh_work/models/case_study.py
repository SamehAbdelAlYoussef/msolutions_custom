import base64
import json
import re
from datetime import date
from pathlib import Path

from odoo import _, api, fields, models
from odoo.addons.sameh_seo.models.seo_mixins import heading_anchor
from odoo.addons.sameh_seo.webp import WebpImage
from odoo.tools.misc import file_path

from ..tools import link
from .preview import host_of

FILLED = "sameh_work.filled"  # system parameter: projects that got their first pictures
THEME, OWN, PREVIEWS = "sameh_theme/static/src/img/", "sameh_work/static/src/img/", "sameh_work/static/src/previews/"
PREVIEWED = "sameh_work.previewed"  # system parameter: projects that got their first page picture and client
HOME = ("tatpack", "relief-center", "taqat-prop")  # on the home page at first
# slug: (picture name, client, country code when the project text has none, text for the second screen)
FIRST = {
    "tatpack": ("tatpack", "TatPack", None, ("About section of tatpack.net", "قسم التعريف في موقع tatpack.net")),
    "relief-center": ("relief", None, None, ("Emergencies page", "صفحة حالات الطوارئ")),
    # The site says it itself: "property for rent in Qatar".
    "taqat-prop": ("taqatprop", None, "QA", ("Property search and results", "البحث عن العقارات ونتائجه")),
    "silkway-tourism": ("silkway", "Silkway Tourism", None, ("A travel package page", "صفحة باقة سياحية")),
    "manager-solutions": ("msolutions", "Manager Solutions", None, None),
    "supplies-pack": (None, "Supplies Pack", None, None),
}
SCOPE = {
    "tatpack": ("Sales, purchase, inventory, manufacturing, quality, accounting, CRM, 7 custom modules, website",
                "المبيعات والمشتريات والمخزون والتصنيع والجودة والحسابات وCRM و7 موديولات مخصصة وموقع"),
    "relief-center": ("Bilingual website, donor portal, receipts, NGO verification API",
                      "موقع بلغتين وبوابة للمتبرعين وإيصالات وواجهة API للتحقق من الجمعيات"),
    "taqat-prop": ("Property search, website, CRM", "بحث عن العقارات وموقع وCRM"),
    "silkway-tourism": ("CRM, sales, website theme, server, training", "CRM والمبيعات وتصميم الموقع والخادم والتدريب"),
    "manager-solutions": ("Multi-tenant Odoo platform and its servers", "منصة أودو لعدة عملاء مع خوادمها"),
    "supplies-pack": ("Version migration and continuing work", "ترقية الإصدار وعمل مستمر"),
}


class SamehCaseStudy(models.Model):
    _inherit = "sameh.case.study"

    client_id = fields.Many2one("sameh.work.client", "Client", index="btree_not_null", ondelete="set null",
                                help="Leave it empty when the client must stay unnamed.")
    # Before clients had their own list. Kept so no text is lost on update.
    client_name = fields.Char("Client Name", translate=True)
    home_show = fields.Boolean("Show on Home Page", help="The others stay one click away, behind \"Show more\".")
    sequence = fields.Integer(default=lambda self: self._default_sequence())
    scope = fields.Char(translate=True, help="What was delivered, in one line: apps, modules, website, server.")
    country_id = fields.Many2one(
        "res.country", "Client Country", compute="_compute_country_id", store=True, readonly=False,
        help="Gives the flag, the country name on the page and the country filter.")
    gallery_ids = fields.One2many("sameh.case.study.image", "case_study_id", "More Screens", copy=True)

    @api.depends("country")
    def _compute_country_id(self):
        Country = self.env["res.country"].sudo()
        for work in self:
            if not work.country:
                work.country_id = False
                continue
            found = Country
            for lang in ("en_US", self.env.lang):
                found = found or Country.with_context(lang=lang).search([("name", "=ilike", work.country)], limit=1)
            work.country_id = found or work.country_id

    @api.model
    def _default_sequence(self):
        """A new project goes to the end of the list."""
        last = self.with_context(active_test=False).search([], order="sequence desc", limit=1)
        return last.sequence + 10

    @api.onchange("client_id")
    def _onchange_client_id(self):
        if self.client_id.country_id and not self.country_id:
            self.country_id = self.client_id.country_id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("url"):
                vals["url"] = self._sw_full_url(vals["url"])
            if not vals.get("name") and vals.get("url"):
                vals["name"] = host_of(vals["url"]) or vals["url"]
                if not vals.get("slug"):
                    vals.pop("slug", None)  # sent empty by the form, made from the name
            if vals.get("preview_image"):
                vals.update(preview_own=True, preview_date=fields.Date.context_today(self))
        works = super().create(vals_list)
        self.env.registry.clear_cache("templates")
        for work, vals in zip(works, vals_list):
            if vals.get("country_id") and not vals.get("country"):
                work._sw_country_text()
        return works

    @api.model
    def _sw_full_url(self, url):
        """ "tatpack.net" is what people type."""
        url = url.strip()
        return url if "://" in url or not url else "https://" + url

    def write(self, vals):
        if vals.get("url"):
            vals = dict(vals, url=self._sw_full_url(vals["url"]))
        if "url" in vals:
            moved = self.filtered(lambda work: work.url != vals["url"])
            if moved:
                # What is known about the old address says nothing about the new one.
                super(SamehCaseStudy, moved).write({"preview_state": "none", "preview_reason": False, "preview_checked": False})
        if "preview_image" in vals and not self.env.context.get("sw_capture"):
            vals = dict(vals, preview_own=bool(vals["preview_image"]),
                        preview_date=fields.Date.context_today(self) if vals["preview_image"] else False)
        result = super().write(vals)
        # Rendered pages are kept for visitors, the change must show at once.
        self.env.registry.clear_cache("templates")
        if "country_id" in vals and "country" not in vals:
            self._sw_country_text()
        return result

    def unlink(self):
        result = super().unlink()
        self.env.registry.clear_cache("templates")
        return result

    @api.model
    def _sw_home(self, more=12):
        """(projects chosen for the home page, those behind "Show more"), both
        in the order of the backend list."""
        website = self.env["website"].get_current_website()
        works = self.search([("is_published", "=", True)] + website.website_domain())
        chosen = works.filtered("home_show") or works[:3]
        return chosen, (works - chosen)[:more]

    def _sw_client(self):
        self.ensure_one()
        return self.client_id.name or self.client_name

    # -- AI, only when sameh_ai adds the method

    sw_has_ai = fields.Boolean(compute="_compute_sw_has_ai")

    def _compute_sw_has_ai(self):
        self.sw_has_ai = hasattr(type(self), "action_sa_improve")

    def action_improve_with_ai(self):
        self.ensure_one()
        return self.action_sa_improve() if self.sw_has_ai else False

    def _sw_ai_facts(self):
        """Everything the AI may use about the project, and nothing else."""
        self.ensure_one()
        work = self.with_context(lang="en_US")
        try:
            page = link.page_facts(link.fetch(work.url, body=True)[2]) if work.url else {}
        except link.LinkError:
            page = {}
        return {
            "name": work.name, "client": work._sw_client() or "", "sector": work.client_sector or "",
            "country": work.country or "", "odoo_version": work.odoo_version or "", "scope": work.scope or "",
            "website": work.url or "", "summary": work.summary or "", "text": str(work.body or ""),
            "services": work.service_ids.mapped("name"), "page_title": page.get("name", ""), "page_description": page.get("summary", ""),
        }

    def _sw_country_text(self):
        """The page text follows the chosen country, in every language."""
        for work in self:
            country = work.country_id
            if not country:
                work.country = False
                continue
            for code, _name in self.env["res.lang"].get_installed():
                work.with_context(lang=code).country = country.with_context(lang=code).name

    def _sw_sector_key(self):
        """The same key in every language, so a filter link can be translated."""
        self.ensure_one()
        sector = self.with_context(lang="en_US").client_sector
        return heading_anchor(sector) if sector else ""

    def _sw_version(self):
        """ "17 to 19" in the language of the page."""
        self.ensure_one()
        move = re.fullmatch(r"\s*([\d.]+)\s*(?:to|-|–|→|>)\s*([\d.]+)\s*", self.odoo_version or "")
        return _("%(old)s to %(new)s", old=move[1], new=move[2]) if move else self.odoo_version

    def _sw_next(self):
        """The project after this one, and the first one after the last."""
        self.ensure_one()
        works = self.search([])._ss_published()
        ids = works.ids
        if self.id not in ids:
            return works[:1]
        return works[(ids.index(self.id) + 1) % len(ids)] if len(ids) > 1 else works.browse()

    @api.model
    def _sw_fill_first_images(self):
        """Pictures of the known projects. Every project is filled once, only
        where it is empty; after that the pictures belong to the owner."""
        Param = self.env["ir.config_parameter"].sudo()
        done = set(json.loads(Param.get_param(FILLED, "[]")))
        works = self.with_context(active_test=False, lang="en_US").search([("slug", "in", list(set(FIRST) - done))])
        arabic = "ar_001" in dict(self.env["res.lang"].get_installed())
        for work in works:
            picture, client, country, second = FIRST[work.slug]
            vals = {}
            if client and not work.client_name:
                vals["client_name"] = client
            if country and not work.country:
                vals["country_id"] = self.env["res.country"].search([("code", "=", country)], limit=1).id
            if picture and not work.image_1920:
                vals["image_1920"] = self._sw_file(THEME + picture + ".webp")
            new_scope = not work.scope
            if new_scope:
                vals["scope"] = SCOPE[work.slug][0]
            if vals:
                work.write(vals)
            if new_scope and arabic:
                work.update_field_translations("scope", {"ar_001": SCOPE[work.slug][1]})
            if second and not work.gallery_ids:
                line = self.env["sameh.case.study.image"].with_context(lang="en_US").create({
                    "case_study_id": work.id, "name": second[0], "image_1920": self._sw_file(OWN + picture + "-2.webp")})
                if arabic:
                    line.update_field_translations("name", {"ar_001": second[1]})
            done.add(work.slug)
        Param.set_param(FILLED, json.dumps(sorted(done)))

    @api.model
    def _sw_first_previews(self):
        """Once per project: its client in the client list, a first page
        picture, and the first choice for the home page."""
        Param = self.env["ir.config_parameter"].sudo()
        done = set(json.loads(Param.get_param(PREVIEWED, "[]")))
        first_time = not done
        works = self.with_context(active_test=False, lang="en_US").search([("slug", "in", list(set(FIRST) - done))])
        Client = self.env["sameh.work.client"].with_context(lang="en_US")
        for work in works:
            picture = FIRST[work.slug][0]
            if work.client_name and not work.client_id:
                client = Client.search([("name", "=", work.client_name)], limit=1) or Client.create(
                    {"name": work.client_name, "country_id": work.country_id.id})
                for code, _name in self.env["res.lang"].get_installed():
                    client.with_context(lang=code).name = work.with_context(lang=code).client_name
                work.client_id = client
            if first_time and work.slug in HOME:
                work.home_show = True
            if picture and work.url and not work.preview_image:
                try:
                    data = self._sw_file(PREVIEWS + picture + ".webp")
                except FileNotFoundError:
                    data = False
                if data:
                    work.with_context(sw_capture=True).write({"preview_image": data, "preview_date": date(2026, 12, 23)})
            if work.url and work.preview_state == "none":
                # Measured on 23 December 2026; the daily job keeps it true.
                work.write({"preview_state": "live"} if picture in ("tatpack", "taqatprop") else {
                    "preview_state": "refused", "preview_reason": "frame-ancestors" if picture == "relief" else "X-Frame-Options"})
            done.add(work.slug)
        Param.set_param(PREVIEWED, json.dumps(sorted(done)))

    def _sw_file(self, path):
        return base64.b64encode(Path(file_path(path)).read_bytes())


class SamehCaseStudyImage(models.Model):
    _name = "sameh.case.study.image"
    _description = "Case Study Screen"
    _inherit = ["image.mixin"]
    _order = "sequence, id"

    case_study_id = fields.Many2one("sameh.case.study", required=True, index=True, ondelete="cascade")
    name = fields.Char("Caption", translate=True, required=True, help="Shown under the picture and read by search engines.")
    sequence = fields.Integer(default=10)
    image_1920 = WebpImage(required=True, max_width=1920, max_height=1920)
    image_1024 = WebpImage(related="image_1920", max_width=1024, max_height=1024, store=True)
    image_512 = WebpImage(related="image_1920", max_width=512, max_height=512, store=True)
