import logging

import requests

from odoo import _, api, models

_logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """A text that can be shown to the user. Never holds the API key."""


class SamehVisibilityProvider(models.AbstractModel):
    """Official APIs only. The chat websites are never opened by a program.

    To add a service: add a value to ``provider`` on the platform and a method
    ``_request_<provider>`` that returns (address, key parameter, body). Both
    services below answer in the same format, read by ``_read_answer``.
    """
    _name = "sameh.visibility.provider"
    _description = "AI Visibility Provider"

    ProviderError = ProviderError
    TIMEOUT = 90

    @api.model
    def _key_parameter(self, provider):
        return "sameh_growth.%s_api_key" % provider

    @api.model
    def _is_ready(self, platform):
        ICP = self.env["ir.config_parameter"].sudo()
        return bool(
            platform.provider != "manual"
            and ICP.get_param("sameh_growth.api_checks")
            and ICP.get_param(self._key_parameter(platform.provider))
            and (platform.provider != "openai" or platform.api_model))

    @api.model
    def _request_openai(self, platform, question):
        tool = {"type": "web_search"}
        if question.market != "any":
            tool["user_location"] = {"type": "approximate", "country": question.market.upper()}
        return "https://api.openai.com/v1/responses", {
            "model": platform.api_model, "tools": [tool], "input": question.name}

    @api.model
    def _request_perplexity(self, platform, question):
        return "https://api.perplexity.ai/v1/responses", {"effort": "fast", "input": question.name}

    @api.model
    def _ask(self, platform, question):
        """(answer text, list of source addresses). Only the question is sent."""
        if not self._is_ready(platform):
            raise ProviderError(_("This service is not configured."))
        url, body = getattr(self, "_request_%s" % platform.provider)(platform, question)
        key = self.env["ir.config_parameter"].sudo().get_param(self._key_parameter(platform.provider))
        try:
            response = requests.post(url, json=body, headers={"Authorization": "Bearer %s" % key}, timeout=self.TIMEOUT)
            answer = response.json() if response.ok else None
        except (requests.RequestException, ValueError) as error:
            _logger.warning("AI visibility, %s: %s", platform.provider, type(error).__name__)
            raise ProviderError(_("No usable answer from the service.")) from None
        if answer is None:
            raise ProviderError(_("The service refused the request (answer %s).", response.status_code))
        text, urls = self._read_answer(answer)
        if not text:
            raise ProviderError(_("The service sent an empty answer."))
        return text, urls

    @api.model
    def _read_answer(self, answer):
        texts, urls = [], []
        for item in answer.get("output") or []:
            if item.get("type") == "search_results":
                urls += [result.get("url") for result in item.get("results") or []]
            for part in item.get("content") or [] if item.get("type") == "message" else []:
                if part.get("type") == "output_text":
                    texts.append(part.get("text") or "")
                    urls += [note.get("url") for note in part.get("annotations") or []
                             if note.get("type") == "url_citation"]
        return "\n".join(texts).strip(), list(dict.fromkeys(url for url in urls if url))
