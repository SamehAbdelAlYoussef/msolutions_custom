import hashlib
import hmac
import json

from odoo import http
from odoo.http import request
from odoo.tools import consteq


class MsInboundWebhook(http.Controller):
    """GET: Meta verification handshake (system parameter ms_custom_cash.webhook_token).
    POST, one of:
    - a native Meta event (WhatsApp Cloud API, Messenger, Instagram), signed by Meta with the app secret
      (system parameter ms_custom_cash.meta_app_secret);
    - a simple JSON message {phone, name, message, campaign, subject} with the header X-Webhook-Token."""

    def _param(self, name):
        return request.env['ir.config_parameter'].sudo().get_param('ms_custom_cash.' + name) or ''

    def _token_ok(self, token):
        expected = self._param('webhook_token')
        return bool(expected and token) and consteq(token, expected)

    def _signature_ok(self, body):
        secret = self._param('meta_app_secret')
        signature = request.httprequest.headers.get('X-Hub-Signature-256') or ''
        return bool(secret) and consteq(
            signature, 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest())

    @http.route('/ms_custom_cash/webhook/<string:channel>', type='http', auth='public', methods=['GET'], csrf=False)
    def verify(self, channel, **kw):
        if channel not in ('whatsapp', 'meta'):
            return request.make_response('unknown channel', status=404)
        if kw.get('hub.mode') == 'subscribe' and self._token_ok(kw.get('hub.verify_token')):
            return request.make_response(kw.get('hub.challenge', ''), headers=[('Content-Type', 'text/plain')])
        return request.make_response('forbidden', status=403)

    @http.route('/ms_custom_cash/webhook/<string:channel>', type='http', auth='public', methods=['POST'], csrf=False)
    def receive(self, channel, **kw):
        if channel not in ('whatsapp', 'meta'):
            return request.make_response('unknown channel', status=404)
        body = request.httprequest.get_data()
        signed = self._signature_ok(body)
        if not signed and not self._token_ok(request.httprequest.headers.get('X-Webhook-Token')):
            return request.make_response('forbidden', status=403)
        try:
            payload = json.loads(body or b'{}')
        except ValueError:
            payload = None
        if not isinstance(payload, dict) or not payload:
            return request.make_response('invalid JSON', status=400)
        Lead = request.env['crm.lead']
        messages = Lead._ms_parse_meta_event(payload) if 'entry' in payload else [(channel, payload)]
        leads = [Lead._ms_create_from_message(chan, message).id for chan, message in messages]
        return request.make_json_response({'lead_ids': leads})
