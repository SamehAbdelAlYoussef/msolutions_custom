from urllib.parse import urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_date


class SamehCredential(models.Model):
    _name = "sameh.credential"
    _description = "Certificate"
    _inherit = ["website.published.mixin"]
    _order = "sequence, id"

    name = fields.Char("Certificate Title", required=True,
                       help="The official title, as printed by the issuer. It is the same in every language.")
    issuer = fields.Char(required=True, help="Who issued the certificate, in the issuer's own spelling.")
    issuer_logo = fields.Image("Issuer Logo", max_width=512, max_height=512,
                               help="Only identifies the issuer. It does not mean a partnership.")
    date_issued = fields.Date("Issue Date", help="Leave it empty when only the year is known.")
    year = fields.Integer(compute="_compute_year", store=True, readonly=False)
    credential_id = fields.Char("Certificate Number")
    verify_url = fields.Char("Verification Link", help="Public page of the issuer that confirms the certificate.")
    covers = fields.Text("What It Covers", translate=True, help="One sentence, only what the course page says.")
    service_ids = fields.Many2many("sameh.service", string="Related Services")
    sequence = fields.Integer(default=10)
    show_on_home = fields.Boolean("Show on Home Page", default=True)
    active = fields.Boolean(default=True)
    is_published = fields.Boolean(default=True)

    _credential_id_unique = models.Constraint(
        "unique(issuer, credential_id)", "This certificate number is already recorded for this issuer.")

    @api.depends("date_issued")
    def _compute_year(self):
        for record in self:
            record.year = record.date_issued.year if record.date_issued else record.year

    @api.constrains("verify_url")
    def _check_verify_url(self):
        for record in self.filtered("verify_url"):
            try:
                parts = urlsplit(record.verify_url)
                valid = parts.scheme in ("http", "https") and parts.hostname and not set(record.verify_url) & set(" \t\r\n")
            except ValueError:
                valid = False
            if not valid:
                raise ValidationError(_("The verification link must be a complete http or https address."))

    @api.constrains("year", "date_issued")
    def _check_year(self):
        for record in self:
            if record.year and not 1950 <= record.year <= 2100:
                raise ValidationError(_("Write the year with four digits."))
            if record.date_issued and record.year != record.date_issued.year:
                raise ValidationError(_("The year does not match the issue date."))

    # The home page is served from a cache that lives for one hour.
    @api.model_create_multi
    def create(self, vals_list):
        self.env.registry.clear_cache("templates")
        return super().create(vals_list)

    def write(self, vals):
        self.env.registry.clear_cache("templates")
        return super().write(vals)

    def unlink(self):
        self.env.registry.clear_cache("templates")
        return super().unlink()

    # -- website

    @api.model
    def _visible(self, home=False):
        domain = [("is_published", "=", True)]
        if home:
            domain.append(("show_on_home", "=", True))
        return self.search(domain)

    def _date_label(self):
        self.ensure_one()
        if self.date_issued:
            return format_date(self.env, self.date_issued, date_format="d MMMM y")
        return str(self.year) if self.year else ""

    def _logo_url(self):
        self.ensure_one()
        return self.env["website"].image_url(self, "issuer_logo") if self.issuer_logo else ""

    def _heading(self):
        """The number is always the number of cards below it."""
        issuers = set(self.mapped("issuer"))
        if len(issuers) != 1:
            return _("Certificates you can verify")
        issuer = issuers.pop()
        # Arabic counts 3 to 10 with the same plural; other numbers need no digit.
        if 3 <= len(self) <= 10:
            return _("%(count)s certificates from %(issuer)s", count=len(self), issuer=issuer)
        return _("Certificates from %(issuer)s", issuer=issuer)

    def _visible_services(self):
        self.ensure_one()
        return self.sudo().service_ids.filtered(lambda s: s.active and s.is_published)

    def _jsonld(self):
        nodes = []
        for record in self:
            node = {
                "@type": "EducationalOccupationalCredential",
                "name": record.name,
                "credentialCategory": "Certificate of completion",
                "recognizedBy": {"@type": "Organization", "name": record.issuer},
            }
            if record.verify_url:
                node["url"] = record.verify_url
            if record.credential_id:
                node["identifier"] = record.credential_id
            if record.date_issued or record.year:
                node["dateCreated"] = str(record.date_issued or record.year)
            nodes.append(node)
        return nodes
