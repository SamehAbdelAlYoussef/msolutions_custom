import re
from datetime import timedelta

from odoo import SUPERUSER_ID, fields, http
from odoo.exceptions import UserError, ValidationError
from odoo.http import request
from odoo.tools import email_normalize, plaintext2html
from odoo.tools.mimetypes import guess_mimetype
from odoo.tools.misc import hmac

MAX_FILES = 5
MAX_FILE_MB = 10
MAX_TOTAL_MB = 25
ZIP = {"application/zip"}
# Extension -> what the content itself may look like. No HTML, SVG or programs.
FILE_TYPES = {
    "png": {"image/png"}, "jpg": {"image/jpeg"}, "jpeg": {"image/jpeg"},
    "webp": {"image/webp"}, "gif": {"image/gif"}, "pdf": {"application/pdf"},
    "txt": None, "log": None, "csv": None,  # plain text: no NUL byte
    "zip": ZIP,
    "xlsx": ZIP | {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    "docx": ZIP | {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
}
LIMITS = {"name": 120, "email": 254, "company": 120, "subject": 150, "description": 5000}
URGENCIES = ("1", "2", "3")
PER_CONNECTION = 6  # tickets in one hour
PER_EMAIL = 6


class SupportController(http.Controller):

    @http.route("/support/ticket", type="http", auth="public", website=True,
                methods=["GET", "POST"], sitemap=False)
    def support_ticket(self, **post):
        if request.httprequest.method != "POST":
            return request.redirect("/support")
        if post.get("fax"):  # honeypot: people never see this field
            return request.redirect("/support/received")
        values, errors = self._support_values(post)
        files, file_error = self._support_files()
        if file_error:
            errors["attachment"] = file_error
        if not errors:
            try:
                request.env["ir.http"]._verify_request_recaptcha_token("sameh_support")
            except (UserError, ValidationError) as error:
                errors["form"] = str(error)
        if not errors and self._support_limited(values["email"]):
            errors["form"] = request.env._(
                "Too many tickets were sent in the last hour. Please wait a little and try again.")
        if errors:
            page = request.env.ref("sameh_support.page_support", raise_if_not_found=False)
            return request.render("sameh_support.support", {
                "main_object": page, "sp_values": values, "sp_errors": errors,
            }, status=422)
        ticket = self._support_create(values, files)
        if not request.env.user._is_public():
            return request.redirect(f"/my/ticket/{ticket.id}")
        # The number only. A link would show the contact behind an address nobody
        # has proved to own; that link goes to the mailbox with the first reply.
        request.session["support_ticket_number"] = ticket.number
        return request.redirect("/support/received")

    @http.route("/support/received", type="http", auth="public", website=True, sitemap=False)
    def support_received(self, **_kw):
        return request.render(
            "sameh_support.received",
            {"number": request.session.get("support_ticket_number")},
            headers={"X-Robots-Tag": "noindex", "Cache-Control": "no-store"},
        )

    # ------------------------------------------------------------------

    def _support_values(self, post):
        _ = request.env._
        user = request.env.user
        values = {key: (post.get(key) or "").strip()[:limit + 1] for key, limit in LIMITS.items()}
        for key in ("name", "email", "company", "subject"):  # one line each
            values[key] = re.sub(r"\s+", " ", values[key])
        values.update({key: post.get(key) or "" for key in ("category", "odoo_version", "urgency")})
        if not user._is_public():  # signed in: the account says who it is
            values.update(name=user.partner_id.name or "", email=user.partner_id.email or "", company="")
        errors = {}
        required = ["subject", "description"]
        if user._is_public():
            required += ["name", "email"]
        for key in required:
            if not values[key]:
                errors[key] = _("Please fill in this field.")
        for key, limit in LIMITS.items():
            if len(values[key]) > limit:
                errors[key] = _("Please keep this under %s characters.", limit)
        if user._is_public() and values["email"] and "email" not in errors:
            normalized = email_normalize(values["email"])
            if normalized and re.fullmatch(r"[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+", normalized):
                values["email"] = normalized
            else:
                errors["email"] = _("Please check the email address.")
        allowed = request.website._support_categories()
        if not values["category"].isdecimal() or int(values["category"]) not in allowed.ids:
            values["category"] = ""
            errors["category"] = _("Please choose one of the options.")
        versions = dict(request.env["helpdesk.ticket"]._fields["odoo_version"].selection)
        for key, options in (("odoo_version", versions), ("urgency", URGENCIES)):
            if values[key] not in options:
                values[key] = ""
                errors[key] = _("Please choose one of the options.")
        return values, errors

    def _support_files(self):
        _ = request.env._
        files, total = [], 0
        uploads = [f for f in request.httprequest.files.getlist("attachment") if f.filename]
        if len(uploads) > MAX_FILES:
            return [], _("Please attach no more than %s files.", MAX_FILES)
        for upload in uploads:
            name = re.sub(r"[\x00-\x1f/\\]", "_", upload.filename)[-120:]
            extension = name.rpartition(".")[2].lower()
            if extension not in FILE_TYPES:
                return [], _("This type of file is not accepted: %s", name)
            data = upload.read(MAX_FILE_MB * 1024 * 1024 + 1)
            total += len(data)
            if len(data) > MAX_FILE_MB * 1024 * 1024 or total > MAX_TOTAL_MB * 1024 * 1024:
                return [], _("The files are too large: %(file)s MB each, %(total)s MB together at most.",
                             file=MAX_FILE_MB, total=MAX_TOTAL_MB)
            kinds = FILE_TYPES[extension]
            if (b"\0" in data) if kinds is None else (guess_mimetype(data) not in kinds):
                return [], _("The content of this file does not match its type: %s", name)
            files.append((name, data))
        return files, None

    def _support_source(self):
        return hmac(request.env(su=True), "sameh_support-source", request.httprequest.remote_addr or "")

    def _support_limited(self, email):
        """Same answer for known and unknown addresses."""
        Ticket = request.env["helpdesk.ticket"].sudo().with_context(active_test=False)
        recent = [("create_date", ">", fields.Datetime.now() - timedelta(hours=1)),
                  ("support_source", "!=", False)]
        return (
            Ticket.search_count(recent + [("support_source", "=", self._support_source())]) >= PER_CONNECTION
            or Ticket.search_count(recent + [("partner_email", "=ilike", email.replace("_", r"\_").replace("%", r"\%"))]) >= PER_EMAIL
        )

    def _support_contact(self, values):
        """The contact with this address, else a new one. Never changes an existing contact."""
        if not request.env.user._is_public():
            return request.env.user.partner_id.sudo()
        company = request.website.company_id
        Partner = request.env["res.partner"].sudo()
        found = Partner.search([
            ("email_normalized", "=", values["email"]),
            ("company_id", "in", [False, company.id]),
        ])
        # the one with an account first, so the ticket shows in that person's portal
        found = found.sorted(lambda partner: (not partner.user_ids, partner.id))[:1]
        return found or Partner.create({
            "name": values["name"],
            "email": values["email"],
            "company_name": values["company"] or False,
            "lang": request.lang.code,
        })

    def _support_create(self, values, files):
        public = request.env.user._is_public()
        partner = self._support_contact(values)
        company = request.website.company_id
        category = request.website._support_categories().filtered(lambda c: c.id == int(values["category"]))
        team = category.default_team_id
        notes = False
        if public:
            notes = plaintext2html(request.env._(
                "Sent from the website without signing in, so the email address is not verified.\n"
                "Name: %(name)s\nCompany: %(company)s",
                name=values["name"], company=values["company"] or "-"))
        channel = request.env.ref("sameh_support.channel_website", raise_if_not_found=False)
        # As OdooBot, not sudo(): Odoo notifies the team while creating, and reads
        # the followers' contacts as the user, which a portal user may not do.
        env = request.env(user=SUPERUSER_ID)
        ticket = env["helpdesk.ticket"].with_company(company).with_context(
            mail_create_nosubscribe=True,
        ).create({
            "company_id": company.id,
            "name": values["subject"],
            "description": plaintext2html(values["description"]),
            "notes": notes,
            "partner_id": partner.id,
            "partner_name": values["name"],
            "partner_email": values["email"],
            "category_id": category.id,
            "team_id": team.id,
            # set here so that a mail template on the first stage is used, as in OCA's form
            "stage_id": team._get_applicable_stages()[:1].id,
            "channel_id": channel.id if channel else False,
            "priority": values["urgency"],
            "odoo_version": values["odoo_version"],
            "user_id": False,
            "support_source": self._support_source(),
        })
        ticket.message_subscribe(partner_ids=partner.ids)
        env["ir.attachment"].create([
            {"name": name, "raw": data, "res_model": ticket._name, "res_id": ticket.id}
            for name, data in files
        ])
        return ticket
