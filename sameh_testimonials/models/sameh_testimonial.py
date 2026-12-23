import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import consteq

LINK_DAYS = 14
EDITOR = "website.group_website_restricted_editor"
DESIGNER = "website.group_website_designer"


class SamehTestimonial(models.Model):
    _name = "sameh.testimonial"
    _description = "Client Testimonial"
    _order = "sequence, date desc, id desc"

    name = fields.Char("Person", required=True, translate=True)
    role = fields.Char(translate=True)
    company = fields.Char(translate=True)
    quote = fields.Text("Review", translate=True)
    photo = fields.Image(max_width=512, max_height=512)
    logo = fields.Image("Company Logo", max_width=512, max_height=512)
    country_id = fields.Many2one("res.country")
    project_url = fields.Char("Project Link", help="A page of this site (/work/...) or a full http(s) address.")
    date = fields.Date(default=fields.Date.context_today)
    sequence = fields.Integer(default=10)
    original_lang = fields.Selection([("en", "English"), ("ar", "Arabic")], "Original Language", default="en", required=True)
    active = fields.Boolean(default=True)
    state = fields.Selection(
        [("requested", "Requested"), ("received", "Received"), ("approved", "Approved")],
        default="received", required=True, copy=False, index=True)
    is_published = fields.Boolean("Published", copy=False)
    is_sample = fields.Boolean("Sample", readonly=True, copy=True, help="Placeholder text, only ever shown to website editors.")

    source_note = fields.Text("Source Note", groups=EDITOR, help="Internal: where this review comes from.")
    consent_date = fields.Datetime("Consent Given On", readonly=True, copy=False, groups=EDITOR)
    access_token = fields.Char(readonly=True, copy=False, groups=DESIGNER)
    token_expiry = fields.Datetime("Link Valid Until", readonly=True, copy=False, groups=DESIGNER)
    request_url = fields.Char("Review Link", compute="_compute_request_url", groups=DESIGNER)
    preview_html = fields.Html(compute="_compute_preview_html", sanitize=False, groups=EDITOR)

    _published_is_real = models.Constraint(
        "CHECK (is_published IS NOT TRUE OR (state = 'approved' AND is_sample IS NOT TRUE))",
        "Only an approved, real review can be published. Samples never can.",
    )

    @api.constrains("is_published", "state", "is_sample", "quote")
    def _check_published(self):
        for rec in self:
            if rec.is_published and (rec.state != "approved" or rec.is_sample):
                raise ValidationError(_("Only an approved, real review can be published. Samples never can."))
            if rec.is_published and not (rec.quote or "").strip():
                raise ValidationError(_("There is no review text to publish yet."))

    @api.constrains("project_url")
    def _check_project_url(self):
        for rec in self.filtered("project_url"):
            url = rec.project_url
            local = url.startswith("/") and not url.startswith("//")
            try:
                parts = urlsplit(url)
                remote = parts.scheme in ("http", "https") and bool(parts.netloc)
            except ValueError:
                local = remote = False
            if "\\" in url or any(c.isspace() or ord(c) < 32 for c in url) or not (local or remote):
                raise ValidationError(_("The project link must be a page of this site (/work/...) or start with http:// or https://."))

    @api.depends("access_token")
    def _compute_request_url(self):
        base = self.env["website"].get_current_website().get_base_url()
        for rec in self:
            rec.request_url = f"{base}/review/{rec.id}/{rec.access_token}" if rec.access_token and rec.id else False

    @api.depends("name", "role", "company", "quote", "photo", "logo", "country_id", "is_sample", "project_url")
    def _compute_preview_html(self):
        for rec in self:
            rec.preview_html = self.env["ir.qweb"]._render("sameh_testimonials.preview", {"item": rec})

    # -- page cache: public pages are kept rendered, so drop them on changes

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env.registry.clear_cache("templates")
        return records

    def write(self, vals):
        if vals.get("state", "approved") != "approved" and "is_published" not in vals:
            vals = dict(vals, is_published=False)
        res = super().write(vals)
        self.env.registry.clear_cache("templates")
        return res

    def unlink(self):
        res = super().unlink()
        self.env.registry.clear_cache("templates")
        return res

    # -- backend buttons

    def action_create_link(self):
        """Private link for the client. The owner copies it and sends it himself."""
        for rec in self:
            if rec.is_sample or rec.state == "approved":
                raise UserError(_("A link can only be made for a real review that is not approved yet."))
            rec.write({
                "access_token": secrets.token_urlsafe(32),
                "token_expiry": fields.Datetime.now() + timedelta(days=LINK_DAYS),
                "state": "requested",
            })

    def action_cancel_link(self):
        self.write({"access_token": False, "token_expiry": False, "state": "received"})

    def action_approve(self):
        for rec in self:
            if rec.is_sample:
                raise UserError(_("This is sample text. Add a new record for a real review."))
            if not (rec.quote or "").strip():
                raise UserError(_("There is no review text to approve yet."))
        self.write({"state": "approved", "access_token": False, "token_expiry": False})

    def action_back_to_received(self):
        self.write({"state": "received"})

    def action_toggle_published(self):
        for rec in self:
            rec.is_published = not rec.is_published

    # -- review link

    def _link_is_valid(self, token):
        """`self` is sudo, and may not exist."""
        rec = self.exists()
        # Compare in all cases, so timing does not tell which ids exist.
        same = consteq((rec.access_token or "-").encode(), (token or "").encode())
        return bool(
            rec and same and rec.access_token and rec.state == "requested" and not rec.is_sample and rec.active
            and rec.token_expiry and rec.token_expiry > fields.Datetime.now()
        )

    def _receive(self, vals, lang):
        """Store what the client wrote and burn the link."""
        self.ensure_one()
        texts = {key: vals[key] for key in ("name", "role", "company", "quote")}
        # In every language, so no draft typed by the owner stays behind on
        # one of them. The owner translates afterwards where useful.
        for code, _name in self.env["res.lang"].get_installed():
            self.with_context(lang=code).write(texts)
        self.write({
            **{key: vals[key] for key in ("photo", "logo") if vals.get(key)},
            "original_lang": lang, "state": "received",
            "access_token": False, "token_expiry": False,
            "consent_date": fields.Datetime.now(), "date": fields.Date.context_today(self),
        })

    # -- website block

    @api.model
    def _is_editor(self):
        return self.env.user.has_group(EDITOR)

    @api.model
    def _slider_items(self):
        """Published reviews. Editors get the samples while there are none."""
        items = self.search([("is_published", "=", True), ("state", "=", "approved"), ("is_sample", "=", False)], limit=30)
        if not items and self._is_editor():
            items = self.search([("is_sample", "=", True)], limit=3)
        return items

    @api.model
    def _block_visible(self):
        return self._is_editor() or bool(self._slider_items())

    def _quote_lang(self):
        """Language of the text shown: the original when it is not translated."""
        self.ensure_one()
        lang = (self.env.lang or "en_US").split("_")[0]
        if lang == self.original_lang:
            return lang
        code = next((c for c, _name in self.env["res.lang"].get_installed() if c.split("_")[0] == self.original_lang), None)
        if not code:
            return None
        same = self.with_context(lang=code).quote == self.quote
        return self.original_lang if same else lang
