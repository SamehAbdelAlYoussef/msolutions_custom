"""The website of a project: is it live in a frame, and what it looks like."""
import base64
import logging
import random
import time
from datetime import timedelta
from urllib.parse import urlsplit

from odoo import _, api, fields, models
from odoo.addons.sameh_seo.webp import WebpImage
from odoo.exceptions import UserError

from ..tools import capture, link

_logger = logging.getLogger(__name__)
CHROME = "sameh_work.chrome_path"  # system parameter, only when Chrome is in an unusual place


def host_of(url):
    return (urlsplit(url or "").hostname or "").removeprefix("www.")


class SamehCaseStudy(models.Model):
    _inherit = "sameh.case.study"

    preview_state = fields.Selection([
        ("none", "Not checked"),
        ("live", "Live"),
        ("refused", "Picture"),
        ("unreachable", "No answer"),
    ], "Website Preview", default="none", readonly=True, copy=False)
    preview_reason = fields.Char(readonly=True, copy=False)
    preview_checked = fields.Datetime("Link Checked", readonly=True, copy=False)
    preview_image = WebpImage(
        "Page Picture", max_width=1440, max_height=12000, copy=False,
        help="A picture of the whole page. It moves slowly in the frame while the website itself cannot be shown.")
    preview_small = WebpImage("Page Picture for Phones", related="preview_image", max_width=720, max_height=12000, store=True, copy=False)
    preview_date = fields.Date("Picture Taken", readonly=True, copy=False)
    preview_own = fields.Boolean("Uploaded by Hand", copy=False, help="The weekly refresh leaves this picture alone.")
    preview_note = fields.Char(compute="_compute_preview_note")
    site_lang = fields.Char("Website Language", readonly=True, copy=False)

    def _sw_preview_srcset(self):
        if not self.preview_small:
            return False
        website = self.env["website"]
        # The camera saves pictures 1200 pixels wide (tools/capture.py).
        return "%s 720w, %s 1200w" % (website.image_url(self, "preview_small"), website.image_url(self, "preview_image"))

    @api.depends("url", "preview_state", "preview_reason", "preview_image")
    @api.depends_context("lang")
    def _compute_preview_note(self):
        for work in self:
            host = work._sw_own_host()
            picture = _("Visitors see a moving picture of the page.") if work.preview_image else _(
                "Visitors see the name of the website until there is a picture.")
            if not work.url:
                note = _("Write the website link first.")
            elif work.preview_state == "live":
                note = _("The website itself is shown in the page.")
            elif work.preview_state == "refused" and work.preview_reason == "http":
                note = _("This website has no https, so browsers do not show it inside another page.") + " " + picture
            elif work.preview_state == "refused" and work.preview_reason == "own":
                note = _("This is your own website, it is not loaded inside itself.") + " " + picture
            elif work.preview_state == "refused":
                note = _(
                    "This website does not let other websites show it (%(header)s). To make it live, its owner sets the header "
                    "Content-Security-Policy: frame-ancestors 'self' https://%(host)s",
                    header=work.preview_reason, host=host) + ". " + picture
            elif work.preview_state == "unreachable":
                note = _("The website did not answer (%s).", work.preview_reason or "?") + " " + picture
            else:
                note = _("The link was not checked yet.") + " " + picture
            work.preview_note = note

    def _sw_own_host(self):
        website = self.website_id or self.env["website"].sudo().search([], limit=1)
        return urlsplit(website.get_base_url()).hostname or "sameh.ink"

    def _sw_domain(self):
        self.ensure_one()
        return host_of(self.url)

    def _sw_live(self):
        self.ensure_one()
        return bool(self.url and self.preview_state == "live")

    # -- check, never while a page is being shown to a visitor

    def _sw_check(self):
        for work in self.filtered("url"):
            state, reason = "live", False
            try:
                own = work._sw_own_host()
                final, headers, _body = link.fetch(work.url)
                if host_of(final) == own.removeprefix("www."):
                    state, reason = "refused", "own"
                else:
                    reason = link.refusal(final, headers, own)
                    state = "refused" if reason else "live"
            except link.LinkError as error:
                state = "unreachable"
                reason = {"address": _("not a full web address"), "private": _("not a public address")}.get(
                    error.code, error.detail)
            work.write({"preview_state": state, "preview_reason": reason, "preview_checked": fields.Datetime.now()})

    def _sw_chrome(self):
        return self.env["ir.config_parameter"].sudo().get_param(CHROME) or None

    def _sw_capture(self):
        """True when every picture was made."""
        done = True
        for work in self.filtered("url"):
            try:
                final, _headers, _body = link.fetch(work.url)
            except link.LinkError:
                done = False
                continue
            data = capture.capture(final, self._sw_chrome())
            if data:
                work.with_context(sw_capture=True).write({
                    "preview_image": base64.b64encode(data), "preview_date": fields.Date.context_today(work), "preview_own": False})
            done = done and bool(data)
        return done

    def _sw_message(self, text, kind="success"):
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {"message": text, "type": kind, "next": {"type": "ir.actions.client", "tag": "soft_reload"}},
        }

    def action_check_link(self):
        self._sw_need_url()
        self._sw_check()
        return self._sw_message(self[:1].preview_note, "success" if self[:1].preview_state == "live" else "warning")

    def action_refresh_preview(self):
        self._sw_need_url()
        if not capture.can_capture(self._sw_chrome()):
            raise UserError(_("There is no Chrome on this server, so the picture cannot be made here. "
                              "Upload a picture of the whole page instead, or install Chrome and set the system parameter %s.", CHROME))
        if self._sw_capture():
            return self._sw_message(_("The new picture is ready."))
        return self._sw_message(_("The page could not be captured. The last picture is still in place."), "warning")

    def _sw_need_url(self):
        if not all(self.mapped("url")):
            raise UserError(_("Write the website link first."))

    def action_read_link(self):
        """Suggest name, description and language from what the page says
        about itself. A text somebody wrote is not replaced."""
        self.ensure_one()
        self._sw_need_url()
        try:
            _final, _headers, content = link.fetch(self.url, body=True)
        except link.LinkError as error:
            raise UserError(_("The website could not be read (%s).", error.detail)) from None
        facts = link.page_facts(content)
        installed = {code.split("_")[0]: code for code, _name in self.env["res.lang"].get_installed()}
        work = self.with_context(lang=installed.get(facts.get("lang"), self.env.lang))
        vals = {"site_lang": facts.get("lang")}
        if facts.get("name") and self._sw_name_is_free():
            vals["name"] = facts["name"]
            if not self.is_published:
                slug = self.new({"name": facts["name"]}).slug or "page"
                if not slug.startswith("page"):  # nothing readable left, as in an Arabic name
                    vals["slug"] = slug
        if facts.get("summary") and not self.summary:
            vals["summary"] = facts["summary"]
        work.write(vals)
        if "name" in vals and self._sw_name_is_free():
            self.name = facts["name"]
        self._sw_check()
        if not {"name", "summary"} & vals.keys():
            return self._sw_message(_("Nothing new to fill: the page has no other text, or the fields are already written."), "warning")
        return self._sw_message(_("Filled from the page. Read it and change what does not fit."))

    def _sw_name_is_free(self):
        return not self.name or self.name == self._sw_domain()

    # -- jobs

    @api.model
    def _cron_check_links(self):
        """Longest unchecked first. Stops early, a slow website must not hold the server."""
        end = time.monotonic() + 45
        for work in self.search([("url", "!=", False)], order="preview_checked nulls first"):
            work._sw_check()
            self.env["ir.cron"]._commit_progress(1)
            if time.monotonic() > end:
                break

    @api.model
    def _cron_refresh_previews(self):
        """One page picture per run: a browser is heavy. With a run every six
        hours each picture is renewed about once a week."""
        if not capture.can_capture(self._sw_chrome()):
            _logger.info("sameh_work: no Chrome on this server, page pictures are not refreshed")
            return
        due = self.search([
            ("url", "!=", False), ("is_published", "=", True), ("preview_own", "=", False),
            "|", ("preview_date", "=", False), ("preview_date", "<", fields.Date.today() - timedelta(days=6))])
        if due:
            # Any of them, so a page that always fails does not block the others.
            random.choice(due)._sw_capture()
