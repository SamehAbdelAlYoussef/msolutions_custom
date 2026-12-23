import base64
import io
import json
from unittest.mock import Mock, patch

from PIL import Image

POST = "odoo.addons.sameh_ai.models.provider.requests.post"
GET = "odoo.addons.sameh_ai.models.provider.requests.get"
SLEEP = "odoo.addons.sameh_ai.models.provider.time.sleep"
LOGGER = "odoo.addons.sameh_ai.models.provider"
FAKE_KEY = "test-key-not-real-000000"
FAKE_KEY_2 = "test-key-not-real-111111"


def gemini(result=None, finish="STOP", text=None):
    text = json.dumps(result) if text is None else text
    return Mock(status_code=200, json=lambda: {
        "candidates": [{"finishReason": finish, "content": {"role": "model", "parts": [
            {"text": "a thought", "thought": True}, {"text": text}]}}],
        "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 60, "thoughtsTokenCount": 40},
    })


def deepseek(result=None, finish="stop", text=None):
    text = json.dumps(result) if text is None else text
    return Mock(status_code=200, json=lambda: {
        "choices": [{"finish_reason": finish, "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": 1000, "completion_tokens": 100},
    })


def claude(result=None, reason="end_turn", text=None):
    text = json.dumps(result) if text is None else text
    return Mock(status_code=200, json=lambda: {
        "stop_reason": reason, "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
        "usage": {"input_tokens": 1000, "output_tokens": 100},
    })


def picture():
    output = io.BytesIO()
    Image.new("RGB", (64, 36), "#d4af61").save(output, "PNG")
    return Mock(status_code=200, json=lambda: {
        "candidates": [{"finishReason": "STOP", "content": {"parts": [
            {"text": "Here"}, {"inlineData": {"mimeType": "image/png", "data": base64.b64encode(output.getvalue()).decode()}}]}}],
        "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 1120},
    })


def failure(status, message=None):
    return Mock(status_code=status, json=lambda: {"error": {"message": message}})


class AiMixin:
    """Every HTTP call is replaced; a call that a test did not expect fails."""

    def setUp(self):
        super().setUp()
        self.post = self.startPatcher(patch(POST, side_effect=AssertionError("unexpected HTTP call")))
        self.get = self.startPatcher(patch(GET, side_effect=AssertionError("unexpected HTTP call")))
        self.startPatcher(patch(SLEEP))
        # Whatever the owner of this database has set does not count here.
        self.env["ir.config_parameter"].sudo().search([("key", "=like", "sameh_ai.%")]).unlink()

    def set_param(self, name, value):
        self.env["ir.config_parameter"].sudo().set_param("sameh_ai.%s" % name, value)

    def answer(self, *responses):
        self.post.side_effect = list(responses)

    def sent(self):
        return self.post.call_args.kwargs["json"]
