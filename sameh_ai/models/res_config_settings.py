import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..facts import KNOWN_FACTS
from .provider import DEFAULTS, PROVIDERS, SamehAiError

CHOICES = list(PROVIDERS.items())
JOBS = ("sa_job_chat", "sa_job_write", "sa_job_review")


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    sa_mode = fields.Selection([
        ("one", "One provider"), ("together", "Work together"),
    ], "AI Providers", config_parameter="sameh_ai.mode", default=DEFAULTS["mode"])
    sa_provider = fields.Selection(CHOICES, "Provider", config_parameter="sameh_ai.provider", default=DEFAULTS["provider"])
    sa_job_chat = fields.Selection(CHOICES, "Website Chat", config_parameter="sameh_ai.job_chat", default=DEFAULTS["job_chat"])
    sa_job_write = fields.Selection(CHOICES, "Articles, Pages and Offers", config_parameter="sameh_ai.job_write", default=DEFAULTS["job_write"])
    sa_job_review = fields.Selection(CHOICES, "Second Opinion on Drafts", config_parameter="sameh_ai.job_review")
    sa_fallback = fields.Boolean("Ask Another Provider When One Does Not Answer")

    sa_gemini_model_id = fields.Many2one("sameh.ai.model", "Gemini Model", domain="[('provider', '=', 'gemini'), ('kind', '=', 'text')]")
    sa_gemini_api_key = fields.Char("Gemini Key", compute="_compute_sa_keys", inverse="_inverse_sa_gemini_api_key", groups="base.group_system")
    sa_has_gemini_key = fields.Boolean(compute="_compute_sa_has_keys", groups="base.group_system")
    sa_use_gemini = fields.Boolean(compute="_compute_sa_uses")
    sa_claude_model_id = fields.Many2one("sameh.ai.model", "Claude Model", domain="[('provider', '=', 'claude'), ('kind', '=', 'text')]")
    sa_claude_api_key = fields.Char("Claude Key", compute="_compute_sa_keys", inverse="_inverse_sa_claude_api_key", groups="base.group_system")
    sa_has_claude_key = fields.Boolean(compute="_compute_sa_has_keys", groups="base.group_system")
    sa_use_claude = fields.Boolean(compute="_compute_sa_uses")
    sa_deepseek_model_id = fields.Many2one("sameh.ai.model", "DeepSeek Model", domain="[('provider', '=', 'deepseek'), ('kind', '=', 'text')]")
    sa_deepseek_api_key = fields.Char("DeepSeek Key", compute="_compute_sa_keys", inverse="_inverse_sa_deepseek_api_key", groups="base.group_system")
    sa_has_deepseek_key = fields.Boolean(compute="_compute_sa_has_keys", groups="base.group_system")
    sa_use_deepseek = fields.Boolean(compute="_compute_sa_uses")

    sa_image_model_id = fields.Many2one("sameh.ai.model", "Picture Model", domain="[('kind', '=', 'image')]")
    sa_advanced = fields.Boolean("Show Advanced Settings", compute="_compute_sa_keys", readonly=False)
    sa_monthly_requests = fields.Integer(
        "Requests per Month", config_parameter="sameh_ai.monthly_requests", default=DEFAULTS["monthly_requests"])
    sa_daily_requests = fields.Integer("Requests per Day", config_parameter="sameh_ai.daily_requests")
    sa_minute_requests = fields.Integer("Requests per Minute", config_parameter="sameh_ai.minute_requests")
    sa_images_enabled = fields.Boolean("Draw Pictures", help="Needs a paid Gemini account.")
    sa_monthly_spend = fields.Float("USD per Month", config_parameter="sameh_ai.monthly_spend", default=DEFAULTS["monthly_spend"])
    sa_stale_days = fields.Integer("Days Until Outdated", config_parameter="sameh_ai.stale_days", default=DEFAULTS["stale_days"])
    sa_retention_days = fields.Integer(
        "Days to Keep Conversations", config_parameter="sameh_ai.retention_days", default=DEFAULTS["retention_days"])
    sa_assistant_enabled = fields.Boolean("Show the Assistant", config_parameter="sameh_ai.assistant_enabled")
    sa_sound = fields.Boolean("Greeting Sound")
    sa_known_facts = fields.Text("Known Facts")

    # A saved key is never read back: the form only knows whether there is one.
    def _compute_sa_keys(self):
        for settings in self:
            settings.sa_advanced = False
            for provider in PROVIDERS:
                settings["sa_%s_api_key" % provider] = False

    @api.depends(*("sa_%s_api_key" % provider for provider in PROVIDERS))
    def _compute_sa_has_keys(self):
        for settings in self:
            for provider in PROVIDERS:
                settings["sa_has_%s_key" % provider] = bool(self.env["sameh.ai.provider"]._api_key(provider))

    @api.depends("sa_mode", "sa_provider", *JOBS)
    def _compute_sa_uses(self):
        """Only the providers that have work are shown."""
        for settings in self:
            names = {settings[job] for job in JOBS} if settings.sa_mode == "together" else {settings.sa_provider}
            for provider in PROVIDERS:
                settings["sa_use_%s" % provider] = provider in names

    def _inverse_sa_gemini_api_key(self):
        self._sa_save_key("gemini")

    def _inverse_sa_claude_api_key(self):
        self._sa_save_key("claude")

    def _inverse_sa_deepseek_api_key(self):
        self._sa_save_key("deepseek")

    def _sa_save_key(self, provider):
        for settings in self:
            key = (settings["sa_%s_api_key" % provider] or "").strip()
            if not key:
                continue
            if not re.fullmatch(r"[\x21-\x7e]{20,300}", key):
                raise UserError(_("This does not look like an API key."))
            if provider != "claude" and key.startswith("sk-ant-"):
                raise UserError(_("This is a Claude key. Choose Claude, then paste it there."))
            self.env["ir.config_parameter"].set_param("sameh_ai.%s_api_key" % provider, key)
            try:
                self.env["sameh.ai.model"]._refresh(provider)
            except SamehAiError:
                pass  # the list keeps its known models, Test Connection tells the reason

    # ------------------------------------------------------------------
    # Buttons
    # ------------------------------------------------------------------

    @api.model
    def _sa_notify(self, kind, title, message):
        return {
            "type": "ir.actions.client", "tag": "display_notification",
            "params": {"type": kind, "title": title, "message": message, "sticky": kind != "success"}}

    def _sa_button_provider(self):
        provider = self.env.context.get("sa_provider")
        if provider not in PROVIDERS:
            raise UserError(_("Choose a provider first."))
        return provider

    def _sa_check(self, name, check, success):
        """The whole form is saved first: what is tested is what the website uses."""
        self.ensure_one()
        self.check_access("write")
        self.set_values()
        try:
            model = check()
        except SamehAiError as error:
            lines = [str(error)] + ([_("Answer of the service: %s", error.detail)] if error.detail else [])
            return self._sa_notify("danger", _("%s: not connected", name), "\n".join(lines))
        return self._sa_notify("success", _("%s: connected", name), success(model))

    def action_sa_test(self):
        provider = self._sa_button_provider()
        return self._sa_check(
            PROVIDERS[provider], lambda: self.env["sameh.ai.provider"]._test_connection(provider),
            lambda model: self.env._("The settings are saved and the model %s answers.", model))

    def action_sa_test_image(self):
        return self._sa_check(
            _("Pictures"), self.env["sameh.ai.provider"]._test_image_key,
            lambda model: self.env._("The settings are saved. The key knows the picture model %s. Pictures need a paid Google account.", model))

    def action_sa_refresh_models(self):
        """Ask the provider which models this key may use."""
        provider = self._sa_button_provider()
        return self._sa_check(
            PROVIDERS[provider], lambda: self.env["sameh.ai.model"]._refresh(provider),
            lambda _model: self.env._("The list of models is up to date."))

    def action_sa_remove_key(self):
        self.env["ir.config_parameter"].set_param("sameh_ai.%s_api_key" % self._sa_button_provider(), False)
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    # ------------------------------------------------------------------
    # Values
    # ------------------------------------------------------------------

    @api.model
    def get_values(self):
        values = super().get_values()
        provider, Model = self.env["sameh.ai.provider"], self.env["sameh.ai.model"]
        values["sa_known_facts"] = provider._get("known_facts") or KNOWN_FACTS
        values["sa_fallback"], values["sa_sound"] = provider._get("fallback"), provider._get("sound")
        values["sa_images_enabled"] = provider._get("images_enabled")
        values["sa_image_model_id"] = Model._get_model("gemini", provider._get("image_model")).id
        for name in PROVIDERS:
            values["sa_%s_model_id" % name] = Model._get_model(name, provider._get(name + "_model")).id
        return values

    def set_values(self):
        super().set_values()
        parameters = self.env["ir.config_parameter"]
        facts = (self.sa_known_facts or "").strip()
        parameters.set_param("sameh_ai.known_facts", facts if facts != KNOWN_FACTS.strip() else False)
        # These two are on by default, so "off" has to be stored.
        parameters.set_param("sameh_ai.fallback", str(self.sa_fallback))
        parameters.set_param("sameh_ai.sound", str(self.sa_sound))
        parameters.set_param("sameh_ai.images_enabled", str(self.sa_images_enabled))
        for name, field in [("image", "sa_image_model_id"), *((name, "sa_%s_model_id" % name) for name in PROVIDERS)]:
            if self[field]:
                parameters.set_param("sameh_ai.%s_model" % name, self[field].code)
