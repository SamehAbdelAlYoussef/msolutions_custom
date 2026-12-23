import logging
import re

from odoo import models
from odoo.addons.sameh_growth.tools import clean_path
from odoo.http import request

_logger = logging.getLogger(__name__)
CLICKS = ("whatsapp", "phone", "email", "form_start")
# Robots that Odoo's own list does not name.
ROBOTS = re.compile(
    r"headless|lighthouse|pagespeed|gptbot|claude|perplexity|bytespider|semrush|ahrefs|python-|curl/|wget|go-http|node-fetch|axios|phantom|preview", re.I)
AFTER = ("/growth/event", "/sd/go", "/support/ticket", "/sameh_ai/ask")


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    @classmethod
    def _post_dispatch(cls, response):
        # The website already reports clicks, offers, chats and tickets to these
        # addresses. They are noted here, so the page needs no second report.
        if request.httprequest.method == "POST" and request.httprequest.path.endswith(AFTER):
            try:
                with request.env.cr.savepoint():
                    cls._sv_note_action(response)
            except Exception:
                _logger.exception("The action of a visitor was not recorded")
        super()._post_dispatch(response)

    @classmethod
    def _sv_is_person(cls):
        """Not a robot, not an employee and not the owner's own browser."""
        return not (
            request.env["ir.http"].is_a_bot() or ROBOTS.search(request.httprequest.user_agent.string or "robot")
            or request.env.user._is_internal() or request.cookies.get("sv_own"))

    @classmethod
    def _sv_note_action(cls, response):
        if getattr(response, "status_code", 0) >= 400 or not getattr(request, "is_frontend", False) or not cls._sv_is_person():
            return
        website = request.website
        if not website.sv_on:
            return
        path = clean_path(request.httprequest.path, request.env["website"]._sg_lang_codes())
        Visitor = request.env["website.visitor"].sudo()
        referrer = request.httprequest.referrer
        if path == "/support/ticket" and "helpdesk.ticket" in request.env:
            Ticket = request.env["helpdesk.ticket"].sudo()
            location = re.search(r"/my/ticket/(\d+)", response.headers.get("Location") or "")
            number = request.session.get("support_ticket_number")
            if location:
                ticket = Ticket.browse(int(location[1])).exists()
            elif number and "/support/received" in (response.headers.get("Location") or ""):
                ticket = Ticket.search([("number", "=", number)], limit=1)
            else:
                return
            # The person gave a name and an address: from now on a known visitor.
            visitor = Visitor._get_visitor_from_request(force_create=True)
            if ticket and visitor and not visitor.website_track_ids.filtered(
                    lambda track: track.sv_model == Ticket._name and track.sv_res_id == ticket.id):
                if not visitor.partner_id and ticket.partner_id:
                    visitor.partner_id = ticket.partner_id
                visitor._sv_act("ticket", "/support", ticket._name, ticket.id)
            return
        if not website._sv_remember():
            return
        visitor = Visitor._get_visitor_from_request()
        if not visitor:
            return
        if path == "/growth/event" and request.params.get("action") in CLICKS:
            visitor._sv_act(request.params["action"], request.params.get("page"))
        elif path == "/sd/go" and (request.params.get("o") or "").isdecimal():
            visitor._sv_act("offer", referrer, "sameh.ad", int(request.params["o"][:9]))
        elif path == "/sameh_ai/ask" and request.session.get("sameh_ai_conversation"):
            visitor._sv_act("chat", referrer, "sameh.ai.conversation", request.session["sameh_ai_conversation"])
