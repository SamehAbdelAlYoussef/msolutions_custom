from odoo import api, fields, models

PAGE_KINDS = [
    ("home", "Home"), ("service", "Service"), ("industry", "Industry"), ("project", "Project"), ("article", "Article"),
    ("country", "Country"), ("help", "Support page"), ("contact", "Contact page"), ("page", "Other page"),
]
DEVICES = [("computer", "Computer"), ("phone", "Phone"), ("tablet", "Tablet")]
ACTIONS = [
    ("whatsapp", "Clicked WhatsApp"),
    ("phone", "Clicked the phone number"),
    ("email", "Clicked the email address"),
    ("form_start", "Started a form"),
    ("form_sent", "Sent a request"),
    ("chat", "Asked the assistant"),
    ("chat_sent", "Left contact details in the chat"),
    ("ticket", "Opened a support ticket"),
    ("offer", "Clicked an offer"),
    ("number", "Left a WhatsApp number"),
]


class WebsiteTrack(models.Model):
    """One line for a page (url is set) or for an action (url is empty, as Odoo does for products)."""
    _inherit = "website.track"

    sv_key = fields.Char(readonly=True, index="btree_not_null")
    sv_path = fields.Char("Page Address", readonly=True)
    sv_kind = fields.Selection(PAGE_KINDS, "Kind of Page", readonly=True)
    sv_action = fields.Selection(ACTIONS, "Action", readonly=True)
    sv_service_id = fields.Many2one("sameh.service", "Service", readonly=True, index="btree_not_null", ondelete="set null")
    sv_model = fields.Char(readonly=True)
    sv_res_id = fields.Integer(readonly=True)
    sv_seconds = fields.Integer("Seconds", readonly=True)
    sv_depth = fields.Integer("Read (%)", readonly=True, aggregator="avg", help="How far down the page was scrolled.")
    sv_visit = fields.Integer("Visit", readonly=True, aggregator=False)
    sv_is_last = fields.Boolean("Last Page of the Visit", readonly=True)
    sv_title = fields.Char("Page Name", compute="_compute_sv_title")
    sv_what = fields.Char("What", compute="_compute_sv_title")
    sv_time = fields.Char("Time on Page", compute="_compute_sv_time")

    @api.depends("sv_model", "sv_res_id", "sv_path", "sv_action", "sv_kind")
    @api.depends_context("lang")
    def _compute_sv_title(self):
        actions = dict(self._fields["sv_action"]._description_selection(self.env))
        kinds = dict(self._fields["sv_kind"]._description_selection(self.env))
        lists = {
            "/services": self.env._("All services"), "/work": self.env._("All projects"), "/blog": self.env._("Blog"),
            "/industries": self.env._("All industries"), "/countries": self.env._("All countries"), "/about": self.env._("About")}
        names = {}
        for model in set(filter(None, self.mapped("sv_model"))):
            if model in self.env and "name" in self.env[model]._fields:
                ids = self.filtered(lambda track: track.sv_model == model).mapped("sv_res_id")
                for record in self.env[model].sudo().browse(ids).exists():
                    names[model, record.id] = record.name
        for track in self:
            path = track.sv_path or track.url
            track.sv_title = (
                names.get((track.sv_model, track.sv_res_id))
                or (kinds[track.sv_kind] if track.sv_kind in ("home", "help", "contact") else False)
                or lists.get(path) or track.page_id.sudo().name or path)
            track.sv_what = actions.get(track.sv_action) or kinds.get(track.sv_kind) or self.env._("Page")

    @api.depends("sv_seconds")
    def _compute_sv_time(self):
        for track in self:
            track.sv_time = "%d:%02d" % divmod(track.sv_seconds, 60) if track.sv_seconds else False
