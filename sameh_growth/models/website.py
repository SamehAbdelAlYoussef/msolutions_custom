import json
import logging
import os
import re
import secrets

import requests
from markupsafe import Markup

from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Domain
from odoo.http import request
from odoo.modules import module as odoo_module

from ..tools import host_of, is_public_host

_logger = logging.getLogger(__name__)

# Checked on 22 December 2026 in the documentation of each company (see README).
ANSWER_CRAWLERS = (
    "OAI-SearchBot", "ChatGPT-User", "Claude-SearchBot", "Claude-User", "PerplexityBot", "Perplexity-User",
)
TRAINING_CRAWLERS = {
    "sg_allow_gptbot": "GPTBot",
    "sg_allow_claudebot": "ClaudeBot",
    "sg_allow_google_extended": "Google-Extended",
    "sg_allow_ccbot": "CCBot",
}
INDEXNOW_URL = "https://api.indexnow.org/indexnow"
# Set on the live server only. A copy of the database on another computer
# keeps the settings of the live site, so a setting alone is not enough.
INDEXNOW_ENV = "SAMEH_INDEXNOW"


class Website(models.Model):
    _inherit = "website"

    sg_allow_gptbot = fields.Boolean("Allow GPTBot (OpenAI)", default=True)
    sg_allow_claudebot = fields.Boolean("Allow ClaudeBot (Anthropic)", default=True)
    sg_allow_google_extended = fields.Boolean("Allow Google-Extended (Gemini)", default=True)
    sg_allow_ccbot = fields.Boolean("Allow CCBot (Common Crawl)", default=True)
    sg_llms_txt = fields.Boolean("Publish /llms.txt", default=True)
    sg_indexnow = fields.Boolean("Use IndexNow")
    sg_indexnow_key = fields.Char("IndexNow Key", groups="website.group_website_designer")
    sg_indexnow_last_date = fields.Datetime(readonly=True)
    sg_indexnow_result = fields.Char(readonly=True)
    sg_brand_terms = fields.Char(
        "Brand Names", help="Names that count as a mention of us in an answer. Separate them with commas.")

    @api.model
    def _sg_lang_codes(self):
        """First part of the address of each language, for example ar."""
        return self.env["res.lang"].sudo().search([]).mapped("url_code")

    # ------------------------------------------------------------------
    # robots.txt
    # ------------------------------------------------------------------

    @api.model
    def _sg_split_robots(self, text):
        """(rules of the general group, names that have their own group) of the
        text the owner wrote in Odoo's robots.txt editor.

        Odoo prints that text after its own "User-agent: *" group, so lines
        before any other User-agent belong to the general group.
        """
        general, named = [], set()
        # True: the next User-agent line begins a new group.
        agents, in_rules = ["*"], True
        for line in str(text or "").splitlines():
            line = line.split("#")[0].strip()
            key, colon, value = line.partition(":")
            key, value = key.strip().lower(), value.strip()
            if not colon:
                continue
            if key == "user-agent":
                agents = [value.lower()] if in_rules else agents + [value.lower()]
                in_rules = False
                named.add(value.lower())
            elif key in ("allow", "disallow", "crawl-delay"):
                in_rules = True
                if "*" in agents:
                    general.append("%s: %s" % (key.capitalize(), value))
        return general, named

    def _sg_robots_groups(self, allowed_routes=()):
        """Groups for the AI crawlers, printed at the end of robots.txt.

        A crawler obeys only the group that names it and ignores "*", so every
        general rule is repeated here.
        """
        self.ensure_one()
        website = self.sudo()
        general, named = self._sg_split_robots(website.robots_txt)
        rules = ["Allow: %s" % route for route in allowed_routes] + general
        # An empty Disallow or an "Allow: /" changes nothing: rules with a
        # longer path still win (RFC 9309).
        allowed = [name for name in ANSWER_CRAWLERS if name.lower() not in named]
        blocked = []
        for field, name in TRAINING_CRAWLERS.items():
            if name.lower() not in named:
                (allowed if website[field] else blocked).append(name)
        lines = []
        if allowed:
            lines += ["User-agent: %s" % name for name in allowed]
            lines += [*rules, *([] if "Disallow: /" in rules else ["Allow: /"]), ""]
        if blocked:
            lines += ["User-agent: %s" % name for name in blocked] + ["Disallow: /", ""]
        return Markup("\n".join(lines))  # noqa: S704 only website editors write these texts

    # ------------------------------------------------------------------
    # sitemap.xml
    # ------------------------------------------------------------------

    def _enumerate_pages(self, query_string=None, force=False):
        """For the sitemap (no search text): every language, the date of the
        last change, and no feeds or technical pages.

        Odoo lists only the addresses of the default language.
        """
        pages = super()._enumerate_pages(query_string, force)
        if query_string or force or not self:
            yield from pages
            return
        self.ensure_one()
        dates = self._sg_change_dates()
        # The canonical address of the default language has no code.
        prefixes = [""] + ["/" + lang.url_code for lang in self.language_ids - self.default_lang_id]
        for page in pages:
            loc = page["loc"]
            if loc == "/website/info" or re.fullmatch(r"/blog/[^/]+/feed", loc):
                continue
            if not page.get("lastmod") and dates.get(loc):
                page = {**page, "lastmod": dates[loc].date()}
            for prefix in prefixes:
                yield {**page, "loc": (prefix + loc).rstrip("/") or "/"}

    def _sg_change_dates(self):
        """{path: last change} of the pages for which Odoo gives no date."""
        website = self.with_context(website_id=self.id, lang=self.default_lang_id.code)
        dates = {}
        slug = self.env["ir.http"]._slug
        for _title, records in website._sg_public_records():
            for post in records if records._name == "blog.post" else ():
                changed = max(post.write_date, post.post_date)
                for path in (post.website_url, "/blog/%s" % slug(post.blog_id), "/blog"):
                    dates[path] = max(changed, dates.get(path, changed))
        home = website.env["website.page"].sudo().search(
            [("url", "=", "/"), ("is_published", "=", True)] + website.website_domain(), order="website_id", limit=1)
        if home:
            dates["/"] = max(home.write_date, home.view_write_date or home.write_date)
        return dates

    # ------------------------------------------------------------------
    # llms.txt
    # ------------------------------------------------------------------

    @api.model
    def _sg_content_models(self):
        """[(model, title)] of the content that has its own public pages."""
        return [(model, title) for model, title in (
            # sameh.industry comes with sameh_industry, which may be missing.
            ("sameh.service", _("Services")), ("sameh.industry", _("Industries")), ("sameh.country.page", _("Countries")),
            ("sameh.case.study", _("Work")), ("blog.post", _("Articles")),
        ) if model in self.env]

    def _sg_public_records(self):
        """[(title, records)] of the published content, in menu order."""
        website = self.with_context(website_id=self.id)
        published = Domain("is_published", "=", True) & Domain(website.website_domain())
        visible_post = Domain("post_date", "<=", fields.Datetime.now()) & Domain("blog_id.active", "=", True)
        return [
            (title, website.env[model].sudo().search(
                published & visible_post if model == "blog.post" else published))
            for model, title in website._sg_content_models()
        ]

    def _sg_url(self, path, lang):
        root = self.get_base_url().rstrip("/")
        prefix = "" if lang == self.default_lang_id else "/" + lang.url_code
        return root + prefix + path

    def _sg_llms_txt(self):
        self.ensure_one()

        def line_of(text):
            return " ".join(str(text or "").split())

        def label(text):
            return line_of(text).replace("[", "(").replace("]", ")")

        languages = self.default_lang_id | self.language_ids
        website = self.with_context(lang=self.default_lang_id.code)
        about = website.env["sameh.page"].sudo()._ss_get("about")
        lines = ["# %s" % line_of(website.ss_person_name or website.name), ""]
        if about.is_published and about.summary:
            lines += ["> %s" % line_of(about.summary), ""]
        for lang in languages:
            website = self.with_context(lang=lang.code)
            for title, records in website._sg_public_records():
                if not records:
                    continue
                lines += ["## %s%s" % (title, "" if lang == self.default_lang_id else " (%s)" % lang.name.split(" / ")[-1]), ""]
                for record in records:
                    text = record.website_meta_description or (
                        (record.subtitle or record.teaser) if record._name == "blog.post" else record.summary)
                    text = line_of(text)
                    lines.append("- [%s](%s)%s" % (
                        label(record.name), self._sg_url(record.website_url, lang), ": " + text if text else ""))
                lines.append("")
            lines += ["## %s%s" % (website.env._("Contact"),
                                   "" if lang == self.default_lang_id else " (%s)" % lang.name.split(" / ")[-1]), "",
                      "- [%s](%s)" % (website.env._("Request a consultation"), self._sg_url("/consultation", lang)), ""]
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # IndexNow (Bing and other engines)
    # ------------------------------------------------------------------

    @api.constrains("sg_indexnow", "sg_indexnow_key")
    def _check_sg_indexnow(self):
        for website in self.sudo():
            if website.sg_indexnow_key and not re.fullmatch(r"[A-Za-z0-9-]{8,128}", website.sg_indexnow_key):
                raise ValidationError(_("The IndexNow key needs 8 to 128 letters, digits or hyphens."))

    @api.model_create_multi
    def create(self, vals_list):
        websites = super().create(vals_list)
        websites.filtered("sg_indexnow")._sg_sync_indexnow_key()
        return websites

    def write(self, vals):
        if vals.get("sg_indexnow"):
            for website in self.sudo():
                if not (vals.get("sg_indexnow_key") or website.sg_indexnow_key):
                    super(Website, website).write({"sg_indexnow_key": secrets.token_hex(16)})
        result = super().write(vals)
        if "sg_indexnow" in vals or "sg_indexnow_key" in vals:
            self._sg_sync_indexnow_key()
        return result

    def _sg_sync_indexnow_key(self):
        """The key must be readable at /<key>.txt. Odoo serves a public
        attachment at its own address, so no route is needed."""
        Attachment = self.env["ir.attachment"].sudo()
        for website in self.sudo():
            Attachment.search([("name", "=", "IndexNow key"), ("website_id", "=", website.id),
                               ("res_model", "=", False)]).unlink()
            if website.sg_indexnow and website.sg_indexnow_key:
                Attachment.create({
                    "name": "IndexNow key", "type": "binary", "public": True, "website_id": website.id,
                    "url": "/%s.txt" % website.sg_indexnow_key, "mimetype": "text/plain",
                    "raw": website.sg_indexnow_key.encode(),
                })

    def _sg_indexnow_blocked(self):
        """Why nothing may be sent now, or False."""
        self.ensure_one()
        website = self.sudo()
        ICP = self.env["ir.config_parameter"].sudo()
        if not website.sg_indexnow or not website.sg_indexnow_key:
            return _("IndexNow is turned off.")
        if tools.config["test_enable"] or odoo_module.current_test:
            return _("Tests are running.")
        if ICP.get_param("database.is_neutralized"):
            return _("This database is a neutralized copy.")
        if os.environ.get(INDEXNOW_ENV) != "1":
            return _("This server is not marked as the live server (environment variable %s=1).", INDEXNOW_ENV)
        hosts = [host_of(website.domain), host_of(ICP.get_param("web.base.url"))]
        if request:
            hosts.append(host_of(request.httprequest.url_root))
        for host in hosts:
            if not is_public_host(host):
                return _("%s is a local or test address.", host or _("The empty website domain"))
        return False

    def _sg_indexnow_urls(self):
        """Published pages changed since the last successful sending."""
        self.ensure_one()
        since = self.sg_indexnow_last_date
        return [
            self._sg_url(record.website_url, lang)
            for _title, records in self._sg_public_records()
            for record in records
            if not since or record.write_date > since
            for lang in self.default_lang_id | self.language_ids
        ][:10000]

    def _sg_indexnow_send(self):
        """Send the changed addresses. Returns the text shown in the settings."""
        self.ensure_one()
        website = self.sudo()
        blocked = website._sg_indexnow_blocked()
        if blocked:
            return blocked
        started = fields.Datetime.now()
        urls = website._sg_indexnow_urls()
        if not urls:
            return _("Nothing changed since the last sending.")
        root = website.get_base_url().rstrip("/")
        try:
            response = requests.post(INDEXNOW_URL, timeout=15, headers={
                "Content-Type": "application/json; charset=utf-8",
            }, data=json.dumps({
                "host": host_of(root), "key": website.sg_indexnow_key,
                "keyLocation": "%s/%s.txt" % (root, website.sg_indexnow_key), "urlList": urls,
            }))
        except requests.RequestException as error:
            _logger.warning("IndexNow: %s", type(error).__name__)
            result = _("The IndexNow server could not be reached.")
        else:
            if response.status_code in (200, 202):
                website.sg_indexnow_last_date = started
                result = _("%(count)s addresses received (answer %(code)s).",
                           count=len(urls), code=response.status_code)
            else:
                result = _("Refused with answer %s.", response.status_code)
        website.sg_indexnow_result = result
        return result

    @api.model
    def _cron_sg_indexnow(self):
        for website in self.search([("sg_indexnow", "=", True)]):
            website._sg_indexnow_send()

    def action_sg_indexnow_send(self):
        self.ensure_one()
        if not self.env.user.has_group("website.group_website_designer"):
            raise UserError(_("Only website editors can send addresses."))
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {"title": "IndexNow", "message": self._sg_indexnow_send(), "sticky": False},
        }

    def _get_brand_terms(self):
        terms = [term.strip() for term in (self.sg_brand_terms or "").split(",")]
        if not any(terms):
            terms = {self.with_context(lang=lang.code).ss_person_name for lang in self.language_ids}
        return [term for term in terms if term]

    def get_suggested_controllers(self):
        return super().get_suggested_controllers() + [
            (_("Request a consultation"), self.env["ir.http"]._url_for("/consultation"), "sameh_growth"),
        ]
