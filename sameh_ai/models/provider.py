import base64
import io
import json
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
from PIL import Image, WebPImagePlugin  # noqa: F401 - Odoo loads only a few formats, this one registers itself

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..facts import KNOWN_FACTS, RULES

_logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
DEEPSEEK_URL = "https://api.deepseek.com"
CLAUDE_URL = "https://api.anthropic.com/v1"
CLAUDE_VERSION = "2026-10-21"
PROVIDERS = {"gemini": "Google Gemini", "claude": "Claude (Anthropic)", "deepseek": "DeepSeek"}
RETRY_STATUS = (408, 429, 500, 502, 503, 504, 529)
# Problems after which the other provider is asked, when that is switched on.
FALLBACK_CODES = ("timeout", "unavailable", "bad_answer", "auth", "no_credit", "model")
MAX_PARALLEL_CHAT = 4
# Gemini models that write text and know the setting thinkingLevel (3.0 and later).
GEMINI_NOT_TEXT = re.compile(r"image|banana|tts|audio|live|embed|robotic|computer|veo|omni|gemini-[12]\.")
ASPECT_RATIOS = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")
IMAGE_RULES = """

Quiet, realistic editorial style, dark neutral tones with one warm gold accent, one clear subject, natural light. \
Do not show: text, letters, numbers, logos, brand names, flags, recognisable or real people, faces, software screens, dashboards or \
documents of a client."""

# Parameter -> default. An empty or zero setting means the default.
DEFAULTS = {
    "mode": "one",  # "one": provider does everything, "together": one provider per job
    "provider": "gemini",
    "job_chat": "gemini",
    "job_write": "claude",
    "job_review": "",  # empty: no second opinion
    "fallback": True,
    "gemini_model": "gemini-3.5-flash-lite",
    "claude_model": "claude-opus-5-6",
    "deepseek_model": "deepseek-flash",
    "image_model": "gemini-nano-banana-3",
    "monthly_requests": 2000,
    "daily_requests": 0,  # 0: no limit
    "minute_requests": 0,
    "images_enabled": True,
    "monthly_spend": 10.0,
    "retention_days": 90,
    "stale_days": 365,
    "known_facts": "",
    "assistant_enabled": False,
    "sound": True,
}


def matches(schema, value):
    """Strict check of an answer: DeepSeek promises JSON, not our structure."""
    kind = schema["type"]
    if kind == "object":
        return isinstance(value, dict) and all(
            name in value and matches(child, value[name]) for name, child in schema["properties"].items())
    if kind == "array":
        return isinstance(value, list) and all(matches(schema["items"], item) for item in value)
    if kind == "string":
        return isinstance(value, str) and ("enum" not in schema or value in schema["enum"])
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, bool)


class SamehAiError(UserError):
    """A problem that can be shown to a backend user. Never holds the key."""

    def __init__(self, message, code="error", detail=""):
        super().__init__(message)
        self.code = code
        self.detail = detail  # words of the provider, for the connection test only


class SamehAiModel(models.Model):
    """Models an administrator can choose, with the prices for the estimate (USD)."""
    _name = "sameh.ai.model"
    _description = "AI Model"
    _order = "provider, kind desc, sequence, code"
    _rec_name = "code"

    provider = fields.Selection(list(PROVIDERS.items()), required=True, readonly=True)
    kind = fields.Selection([("text", "Text"), ("image", "Pictures")], required=True, default="text", readonly=True)
    code = fields.Char("Model", required=True, readonly=True)
    sequence = fields.Integer(default=50)
    # Unknown models count as expensive, so the monthly limit stops too early and not too late.
    price_input = fields.Float("Input (USD per Million Tokens)", default=4.0)
    price_output = fields.Float("Output (USD per Million Tokens)", default=20.0)
    price_image = fields.Float("USD per Picture", default=0.15, digits=(12, 4))
    active = fields.Boolean(default=True)

    _code_uniq = models.Constraint("UNIQUE(provider, code)", "This model is already in the list.")

    @api.model
    def _get_model(self, provider, code):
        return self.sudo().with_context(active_test=False).search([("provider", "=", provider), ("code", "=", code)], limit=1)

    @api.model
    def _refresh(self, provider):
        """Take over the list that the provider offers to this key."""
        found = self.env["sameh.ai.provider"]._list_models(provider)
        if not found:
            return
        Model = self.sudo().with_context(active_test=False)
        known = Model.search([("provider", "=", provider)])
        for model in known:
            model.active = model.code in found
        codes = set(known.mapped("code"))
        Model.create([{"provider": provider, "code": code, "kind": kind} for code, kind in found.items() if code not in codes])


class SamehAiUsage(models.Model):
    _name = "sameh.ai.usage"
    _description = "AI Request"
    _order = "id desc"

    purpose = fields.Selection([
        ("chat", "Website chat"), ("ideas", "Content ideas"),
        ("advice", "Page advice"), ("draft", "Article draft"), ("studio", "AI Studio"), ("review", "Second opinion"), ("image", "Picture"),
        ("test", "Connection test"), ("other", "Other module"),
    ], required=True, readonly=True)
    provider = fields.Selection(list(PROVIDERS.items()), readonly=True)
    model = fields.Char(readonly=True)
    state = fields.Selection([
        ("pending", "Running"), ("done", "Done"), ("failed", "Failed"),
    ], default="pending", readonly=True, index=True)
    input_tokens = fields.Integer(readonly=True)
    output_tokens = fields.Integer(readonly=True)
    cost = fields.Float(
        "Estimated Cost (USD)", digits=(12, 5), readonly=True,
        help="Calculated from the prices in the list of models. The invoice of the provider is the real figure.")


class SamehAiProvider(models.AbstractModel):
    _name = "sameh.ai.provider"
    _description = "AI Providers"

    @api.model
    def _get(self, name):
        default = DEFAULTS[name]
        value = self.env["ir.config_parameter"].sudo().get_param("sameh_ai.%s" % name)
        if isinstance(default, bool):
            # Odoo removes the parameter of a switch that is off, so "off" is written as a word where the default is on.
            return value == "True" if value else default
        if not value:
            return default
        try:
            return type(default)(value)
        except ValueError:
            return default

    @api.model
    def _api_key(self, provider):
        return (self.env["ir.config_parameter"].sudo().get_param("sameh_ai.%s_api_key" % provider) or "").strip()

    @api.model
    def _providers(self, purpose):
        """Usable providers for this kind of work, first choice first."""
        if purpose == "image":
            names = ["gemini"]  # the others make no pictures
        elif self._get("mode") == "one":
            names = [self._get("provider")]
        else:
            first = self._get("job_" + (purpose if purpose in ("chat", "review") else "write"))
            names = [first]
            if first and purpose != "review" and self._get("fallback"):
                names += [name for name in PROVIDERS if name != first]
        return [name for name in names if name in PROVIDERS and self._api_key(name)]

    # ------------------------------------------------------------------
    # Caps. Usage lines use their own cursor: they stay when the request that
    # caused them is rolled back, because the money is spent anyway.
    # ------------------------------------------------------------------

    @api.model
    def _cost(self, provider, model, input_tokens, output_tokens, images=0):
        Model = self.env["sameh.ai.model"]
        prices = Model._get_model(provider, model) or Model.new()
        return (input_tokens * prices.price_input + output_tokens * prices.price_output) / 1_000_000 + images * prices.price_image

    @api.model
    def _reserve(self, purpose, provider, model, cost):
        """Book the highest possible cost before the call, so parallel requests
        cannot pass the cap together."""
        max_requests, max_spend = self._get("monthly_requests"), self._get("monthly_spend")
        now = fields.Datetime.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        with self.env.registry.cursor() as cr:
            # First statement of the transaction: the counts below see every earlier booking.
            cr.execute("LOCK TABLE sameh_ai_usage IN SHARE ROW EXCLUSIVE MODE")
            Usage = self.env(cr=cr, su=True)["sameh.ai.usage"]
            [(count, spent)] = Usage._read_group([("create_date", ">=", month_start)], [], ["__count", "cost:sum"])
            if count >= max_requests or (spent or 0) + cost > max_spend:
                raise SamehAiError(_("The monthly limit of the AI service is reached. Raise it in Settings or wait for next month."), "cap")
            # The limits of a free account. Google starts its day at midnight in California.
            max_day, max_minute = self._get("daily_requests"), self._get("minute_requests")
            if max_day:
                day = datetime.now(ZoneInfo("America/Los_Angeles")).replace(hour=0, minute=0, second=0, microsecond=0)
                used = Usage.search_count([("provider", "=", provider), ("create_date", ">=", day.astimezone(timezone.utc).replace(tzinfo=None))])
                # The last fifth is for visitors: work for the owner can wait until tomorrow.
                if used >= (max_day if purpose == "chat" else max_day * 4 // 5):
                    raise SamehAiError(_("The daily limit of the AI service is reached. It goes on tomorrow, or raise the limit in Settings."), "cap")
            if max_minute and Usage.search_count([
                ("provider", "=", provider), ("create_date", ">", fields.Datetime.subtract(now, minutes=1))]) >= max_minute:
                raise SamehAiError(_("The assistant is busy. Please try again in a minute."), "busy")
            if purpose == "chat" and Usage.search_count([
                ("purpose", "=", "chat"), ("state", "=", "pending"),
                ("create_date", ">=", fields.Datetime.subtract(now, minutes=2)),
            ]) >= MAX_PARALLEL_CHAT:
                raise SamehAiError(_("The assistant is busy. Please try again in a minute."), "busy")
            return Usage.create({"purpose": purpose, "provider": provider, "model": model, "cost": cost}).id

    @api.model
    def _settle(self, usage_id, vals):
        with self.env.registry.cursor() as cr:
            self.env(cr=cr, su=True)["sameh.ai.usage"].browse(usage_id).write(vals)

    # ------------------------------------------------------------------
    # Call
    # ------------------------------------------------------------------

    @api.model
    def _ask_json(self, purpose, system, messages, schema, max_tokens=4000, think=False, timeout=60):
        """One question. Returns a dict that follows ``schema``.

        ``messages``: list of (role, text), role is "user" or "assistant".
        No tools are ever given to the model: it can only return text.
        """
        providers = self._providers(purpose)
        if not providers:
            raise SamehAiError(_("The AI service is not configured. An administrator can add an API key in Settings."), "not_configured")
        for position, provider in enumerate(providers, 1):
            last = position == len(providers)
            try:
                return self._ask_provider(provider, purpose, system, messages, schema, max_tokens, think, timeout, 3 if last else 1)
            except SamehAiError as error:
                if last or error.code not in FALLBACK_CODES:
                    raise
                _logger.warning("%s: %s, asking the next provider", provider, error.code)

    @api.model
    def _ask_provider(self, provider, purpose, system, messages, schema, max_tokens, think, timeout, attempts):
        model = self._get(provider + "_model")
        url, headers, body = getattr(self, "_%s_request" % provider)(model, system, messages, schema, max_tokens, think)
        # One token per two characters is on the high side, also for Arabic.
        size = len(json.dumps(body, ensure_ascii=False))
        usage_id = self._reserve(purpose, provider, model, self._cost(provider, model, size // 2, body.get("max_tokens", max_tokens)))
        data = self._booked_post(usage_id, url, headers, body, timeout, attempts)
        try:
            finish, text, tokens_in, tokens_out = getattr(self, "_%s_answer" % provider)(data)
        except (AttributeError, IndexError, KeyError, TypeError):
            finish, text, tokens_in, tokens_out = "unreadable", "", 0, 0
        result = self._parse(finish, text, schema)
        failed = isinstance(result, SamehAiError)
        self._settle(usage_id, {
            "state": "failed" if failed else "done", "input_tokens": tokens_in, "output_tokens": tokens_out,
            "cost": self._cost(provider, model, tokens_in, tokens_out),
        })
        if failed:
            raise result
        return result

    @api.model
    def _booked_post(self, usage_id, url, headers, body, timeout, attempts):
        try:
            return self._http(url, headers, body, timeout, attempts)
        except SamehAiError as error:
            vals = {"state": "failed"}
            if error.code != "timeout":  # after a timeout the work may still be billed
                vals["cost"] = 0
            self._settle(usage_id, vals)
            raise

    # Adapters: how each provider wants the request, and (finish, text, input tokens, output tokens) of its answer.
    # finish is "ok", "length" or "blocked".

    @api.model
    def _headers(self, provider):
        key = self._api_key(provider)
        if provider == "gemini":
            return {"x-goog-api-key": key}
        if provider == "claude":
            return {"x-api-key": key, "anthropic-version": CLAUDE_VERSION}
        return {"Authorization": "Bearer " + key}

    @api.model
    def _gemini_url(self, model):
        return "%s/%s:generateContent" % (GEMINI_URL, quote(model, safe=""))

    @api.model
    def _gemini_request(self, model, system, messages, schema, max_tokens, think):
        # generateContent keeps no conversation on the side of Google, unlike the default of the newer Interactions API.
        return self._gemini_url(model), self._headers("gemini"), {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]} for role, text in messages],
            "generationConfig": {
                "responseMimeType": "application/json", "responseJsonSchema": schema, "maxOutputTokens": max_tokens,
                "thinkingConfig": {"thinkingLevel": "MEDIUM" if think else "LOW"},
            },
        }

    @api.model
    def _gemini_answer(self, data):
        usage = data.get("usageMetadata") or {}
        candidate = (data.get("candidates") or [{}])[0]
        reason = candidate.get("finishReason")
        parts = (candidate.get("content") or {}).get("parts") or []
        blocked = (data.get("promptFeedback") or {}).get("blockReason") or reason in (
            "SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII")
        return (
            "blocked" if blocked else "length" if reason == "MAX_TOKENS" else "ok",
            "".join(part.get("text") or "" for part in parts if not part.get("thought")),
            usage.get("promptTokenCount") or 0,
            (usage.get("candidatesTokenCount") or 0) + (usage.get("thoughtsTokenCount") or 0),
        )

    @api.model
    def _claude_request(self, model, system, messages, schema, max_tokens, think):
        # Current models always think a little and take that from max_tokens, so there is room for it on top.
        return CLAUDE_URL + "/messages", self._headers("claude"), {
            "model": model, "max_tokens": max_tokens + (4000 if think else 2000), "system": system,
            "output_config": {"effort": "medium" if think else "low", "format": {"type": "json_schema", "schema": schema}},
            "messages": [{"role": role, "content": text} for role, text in messages],
        }

    @api.model
    def _claude_answer(self, data):
        usage = data.get("usage") or {}
        reason = data.get("stop_reason")
        text = "".join(block.get("text") or "" for block in data["content"] if block.get("type") == "text")
        return (
            {"max_tokens": "length", "refusal": "blocked"}.get(reason, "ok"),
            "" if reason == "schema_enforcement_failed" else text,
            sum(usage.get(name) or 0 for name in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")),
            usage.get("output_tokens") or 0,
        )

    @api.model
    def _deepseek_request(self, model, system, messages, schema, max_tokens, think):
        # JSON mode needs the word json and the wanted structure in the prompt.
        system = "%s\n\nAnswer with one json object that follows this JSON schema, and nothing else:\n%s" % (system, json.dumps(schema))
        body = {
            "model": model, "max_tokens": max_tokens, "stream": False, "response_format": {"type": "json_object"},
            "thinking": {"type": "enabled" if think else "disabled"},
            "messages": [{"role": "system", "content": system}] + [{"role": role, "content": text} for role, text in messages],
        }
        if think:
            body["reasoning_effort"] = "low"
        return DEEPSEEK_URL + "/chat/completions", self._headers("deepseek"), body

    @api.model
    def _deepseek_answer(self, data):
        usage = data.get("usage") or {}
        choice = data["choices"][0]
        return (
            {"length": "length", "content_filter": "blocked"}.get(choice.get("finish_reason"), "ok"),
            choice["message"].get("content") or "",
            usage.get("prompt_tokens") or 0, usage.get("completion_tokens") or 0,
        )

    @api.model
    def _http(self, url, headers, body=None, timeout=60, attempts=1):
        """POST with retries, or GET without a body. Only the host, status and error type are logged."""
        host = url.split("/")[2]
        status, detail = None, ""
        for attempt in range(1, attempts + 1):
            status = None
            try:
                # No redirects: requests would send the key header to the new host.
                options = {"headers": headers, "timeout": (10, timeout), "allow_redirects": False}
                response = requests.get(url, **options) if body is None else requests.post(url, json=body, **options)
            except requests.ReadTimeout:
                _logger.warning("%s: no answer after %s seconds", host, timeout)
                raise SamehAiError(_("The AI service did not answer in time. Please try again."), "timeout") from None
            except requests.RequestException as error:
                _logger.warning("%s: connection problem (%s)", host, type(error).__name__)
            else:
                status = response.status_code
                try:
                    data = response.json()
                except ValueError:
                    data = None
                if status == 200:
                    if isinstance(data, dict):
                        return data
                    raise SamehAiError(_("The AI service sent an answer that cannot be read."), "bad_answer")
                _logger.warning("%s: status %s", host, status)
                detail = self._error_text(data, headers)
                if status not in RETRY_STATUS:
                    break
            if attempt < attempts:
                time.sleep(2)
        if status is None:
            raise SamehAiError(_("The AI service cannot be reached. Check the internet connection of the server."), "unavailable")
        # Google answers a wrong key with status 400.
        if status == 401 or "api key" in detail.lower():
            raise SamehAiError(_("The AI service refused the API key. Check it in Settings."), "auth", detail)
        if status == 403:
            raise SamehAiError(_("This API key has no permission for this model or service."), "auth", detail)
        if status == 402 or "credit balance" in detail.lower():
            raise SamehAiError(_("The account at the AI service has no credit left. Add credit there, then try again."), "no_credit", detail)
        if status == 404 or re.search(r"model.{0,80}(not exist|not found)", detail, re.I | re.S):
            raise SamehAiError(_("The AI service does not know this model. Choose another one in Settings."), "model", detail)
        if status == 429:
            raise SamehAiError(_("The AI service refuses more requests now: too many at once, or the quota or credit of the account is used up."), "unavailable", detail)
        if status not in RETRY_STATUS:
            raise SamehAiError(_("The AI service refused the request (status %s). Check the key, the model and the account.", status), "refused", detail)
        raise SamehAiError(_("The AI service is not available now. Please try again later."), "unavailable", detail)

    @api.model
    def _error_text(self, data, headers):
        """What the provider says about the problem, without the key."""
        error = data.get("error") if isinstance(data, dict) else None
        text = error.get("message") if isinstance(error, dict) else None
        if not isinstance(text, str):
            return ""
        for value in headers.values():
            text = text.replace(value.removeprefix("Bearer "), "...")
        return " ".join(text.split())[:300]

    # ------------------------------------------------------------------
    # Models and connection
    # ------------------------------------------------------------------

    @api.model
    def _list_models(self, provider):
        """{code: kind} of the usable models that the provider offers to the saved key."""
        if provider == "deepseek":
            data = self._http(DEEPSEEK_URL + "/models", self._headers(provider), timeout=15)
            return {str(item["id"]): "text" for item in data.get("data") or [] if isinstance(item, dict) and item.get("id")}
        if provider == "claude":
            data = self._http(CLAUDE_URL + "/models?limit=1000", self._headers(provider), timeout=15)
            # The request sets "effort", which some older models refuse.
            return {
                str(item["id"]): "text" for item in data.get("data") or []
                if isinstance(item, dict) and item.get("id")
                and ((item.get("capabilities") or {}).get("effort") or {}).get("supported", True)}
        data = self._http(GEMINI_URL + "?pageSize=1000", self._headers(provider), timeout=15)
        found = {}
        for item in data.get("models") or []:
            code = str(item.get("name") or "").removeprefix("models/")
            if not code.startswith("gemini-") or "generateContent" not in (item.get("supportedGenerationMethods") or []):
                continue
            if re.search(r"image|banana", code):
                found[code] = "image"
            elif not GEMINI_NOT_TEXT.search(code):
                found[code] = "text"
        return found

    @api.model
    def _test_connection(self, provider):
        """The smallest real request to the chosen model. Raises a SamehAiError with the reason."""
        model = self._get(provider + "_model")
        if not self._api_key(provider):
            raise SamehAiError(_("There is no API key yet. Paste it first."), "not_configured")
        url, headers, body = getattr(self, "_%s_request" % provider)(
            model, "Reply with OK.", [("user", "OK?")], {"type": "object", "properties": {}}, 16, False)
        # Plain text, not JSON: only the connection, the key, the credit and the model are tested.
        body.pop("response_format", None)
        if provider == "gemini":
            for name in ("responseMimeType", "responseJsonSchema"):
                body["generationConfig"].pop(name)
        elif provider == "claude":
            body["max_tokens"] = 64
            body["output_config"].pop("format")
        else:
            body["messages"] = [{"role": "user", "content": "Reply with OK."}]
        usage_id = self._reserve("test", provider, model, self._cost(provider, model, 100, 64))
        self._booked_post(usage_id, url, headers, body, 30, 1)
        self._settle(usage_id, {"state": "done"})
        return model

    @api.model
    def _test_image_key(self):
        """Free of charge: asks for the description of the picture model, makes no picture."""
        model = self._get("image_model")
        if not self._api_key("gemini"):
            raise SamehAiError(_("There is no API key yet. Paste it first."), "not_configured")
        self._http("%s/%s" % (GEMINI_URL, quote(model, safe="")), self._headers("gemini"), timeout=15)
        return model

    # ------------------------------------------------------------------
    # For other modules (see README)
    # ------------------------------------------------------------------

    @api.model
    def _generate_json(self, purpose, instructions, schema, data=None, **options):
        """Content for the owner to review: a dict that follows ``schema``.

        ``instructions``: the task, written by a developer. ``data``: anything
        that comes from people or pages; it is passed as data, not as instructions.
        ``options``: max_tokens, think, timeout. Raises SamehAiError (a UserError).
        """
        known = dict(self.env["sameh.ai.usage"]._fields["purpose"].selection)
        return self._ask_json(
            purpose if purpose in known else "other",
            RULES + (self._get("known_facts") or KNOWN_FACTS) + "\n\nTask: " + instructions,
            [("user", json.dumps(data or {}, ensure_ascii=False))], schema, **options)

    @api.model
    def _can_generate_images(self):
        return self._get("images_enabled") and bool(self._providers("image"))

    @api.model
    def _generate_image(self, prompt, aspect_ratio="16:9", name=None):
        """One picture as a private WebP attachment. A person must look at it before it is used."""
        prompt = " ".join((prompt or "").split())[:2000]
        if not prompt:
            raise SamehAiError(_("Describe the picture first."), "error")
        if aspect_ratio not in ASPECT_RATIOS:
            raise ValueError("Unknown aspect ratio %r" % aspect_ratio)
        if not self._can_generate_images():
            raise SamehAiError(_("Pictures need a Gemini key: Claude and DeepSeek cannot make pictures. An administrator can add one in Settings, only for pictures."), "not_configured")
        model = self._get("image_model")
        usage_id = self._reserve("image", "gemini", model, self._cost("gemini", model, 1000, 2000, images=1))
        data = self._booked_post(usage_id, self._gemini_url(model), self._headers("gemini"), {
            "contents": [{"role": "user", "parts": [{"text": prompt + IMAGE_RULES}]}],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"], "imageConfig": {"aspectRatio": aspect_ratio, "imageSize": "1K"}},
        }, 110, 1)
        raw, tokens_in, tokens_out = None, 0, 0
        try:
            finish, _text, tokens_in, tokens_out = self._gemini_answer(data)
            parts = data["candidates"][0]["content"]["parts"]
            raw = next(part["inlineData"]["data"] for part in parts if part.get("inlineData") and not part.get("thought"))
            picture = self._to_webp(base64.b64decode(raw))
        except (AttributeError, IndexError, KeyError, StopIteration, TypeError, ValueError, OSError):
            picture = None
        self._settle(usage_id, {
            "state": "done" if picture else "failed", "input_tokens": tokens_in, "output_tokens": tokens_out,
            # Output tokens of a picture model are the picture itself: the price per picture covers them.
            "cost": self._cost("gemini", model, tokens_in, 0, images=1 if raw else 0),
        })
        if not picture:
            raise SamehAiError(_("The AI service made no picture. Describe it in another way and try again."), "declined")
        return self.env["ir.attachment"].create({
            "name": "%s.webp" % (name or "picture")[:80], "raw": picture, "mimetype": "image/webp"})

    @api.model
    def _to_webp(self, raw):
        with Image.open(io.BytesIO(raw)) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("too large")
            output = io.BytesIO()
            image.convert("RGB").save(output, "WEBP", quality=82, method=4)
        return output.getvalue()

    @api.model
    def _parse(self, finish, text, schema):
        """The answer as a dict, or the SamehAiError to raise."""
        if finish == "length":
            return SamehAiError(_("The answer was too long and was cut. Please try again with a smaller subject."), "too_long")
        if finish == "blocked":
            return SamehAiError(_("The AI service declined this request."), "declined")
        try:
            result = json.loads(text)
        except ValueError:
            result = None
        if not matches(schema, result):
            return SamehAiError(_("The AI service sent an answer that cannot be read."), "bad_answer")
        return result
