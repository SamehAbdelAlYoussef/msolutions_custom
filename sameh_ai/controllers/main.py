import re

from odoo import _, fields, http
from odoo.http import request
from odoo.tools import plaintext2html
from odoo.tools.mail import email_normalize

from ..models.conversation import MAX_QUESTION, MAX_QUESTIONS

SESSION_KEY = "sameh_ai_conversation"
LEADS_PER_DAY = 5  # per address


class SamehAiAssistant(http.Controller):
    """Public endpoints of the assistant.

    Contact details go to CRM only. A number or an address that is written into
    the chat is covered before the text goes to an AI provider.

    They answer only while the assistant is switched on. The conversation id
    lives in the server session, never in the request, so a visitor cannot ask
    for the conversation of somebody else.
    """

    def _prepare(self, token, lang):
        if not request.website._sa_assistant_ready():
            return {"error": "off"}
        if token is not None and not (isinstance(token, str) and request.validate_csrf(token)):
            return {"error": "session"}
        if lang in request.website.language_ids.mapped("code"):
            request.update_context(lang=lang)
        return None

    def _conversation(self):
        conversation_id = request.session.get(SESSION_KEY)
        if not conversation_id:
            return request.env["sameh.ai.conversation"].sudo()
        return request.env["sameh.ai.conversation"].sudo().search([
            ("id", "=", conversation_id), ("website_id", "=", request.website.id),
            ("create_date", ">", fields.Datetime.subtract(fields.Datetime.now(), days=1)),
        ])

    @http.route("/sameh_ai/start", type="jsonrpc", auth="public", methods=["POST"], website=True)
    def start(self, lang=None):
        problem = self._prepare(None, lang)
        if problem:
            return problem
        request.session.touch()  # the token below needs a saved session
        return {
            "token": request.csrf_token(),
            "messages": [
                {"role": message.role, "text": message.body, "cards": message.cards or []}
                for message in self._conversation().message_ids],
            "offers": [
                {key: offer[key] for key in ("kind", "title", "text", "url")}
                for offer in request.env["sameh.ai.offer"]._for_chat(request.website, request.env.lang)[:2]],
        }

    @http.route("/sameh_ai/ask", type="jsonrpc", auth="public", methods=["POST"], website=True)
    def ask(self, question=None, token="", lang=None, page=None):
        problem = self._prepare(token or "", lang)
        if problem:
            return problem
        question = " ".join(question.split()) if isinstance(question, str) else ""
        if not question or len(question) > MAX_QUESTION:
            return {"error": "length", "text": _("Write a question of up to %s characters.", MAX_QUESTION)}
        Conversation = request.env["sameh.ai.conversation"].sudo()
        address_hash = Conversation._address_hash(request.httprequest.remote_addr)
        limit = Conversation._limit_reached(address_hash)
        conversation = self._conversation()
        if not limit and len(conversation.message_ids.filtered(lambda m: m.role == "user")) >= MAX_QUESTIONS:
            limit = "limit"
        if limit:
            return {"text": Conversation._fallback(limit), "cards": [], "lead": limit == "limit", "whatsapp": False}
        if not conversation:
            conversation = Conversation.create({"website_id": request.website.id, "lang": request.env.lang})
            request.session[SESSION_KEY] = conversation.id
        elif conversation.lang != request.env.lang:
            conversation.lang = request.env.lang
        page = request.env["sameh.ai.greeting"]._page_from_token(page, request.website, request.env.lang)
        answer = conversation._reply(question, address_hash, page)
        self._contact_in_chat(conversation, address_hash, question, page)
        return {**answer, "lead": answer["lead"] and not conversation.lead_id}

    @http.route("/sameh_ai/lead", type="jsonrpc", auth="public", methods=["POST"], website=True)
    def lead(self, token="", lang=None, name="", email="", phone="", message="", situation="", timing="", service="", consent=False, page="", company_site=""):
        problem = self._prepare(token or "", lang)
        if problem:
            return problem
        values = {"name": name, "email": email, "phone": phone, "message": message,
                  "situation": situation, "timing": timing, "service": service, "page": page}
        values = {key: value.strip() if isinstance(value, str) else "" for key, value in values.items()}
        if company_site:  # hidden field that only robots fill in
            return {"ok": True}
        if consent is not True:
            return {"error": "form", "text": _("Please accept the contact line first.")}
        address = email_normalize(values["email"]) if values["email"] else False
        number = values["phone"] if re.fullmatch(r"\+?[0-9٠-٩ ()\-]{7,20}", values["phone"]) else False
        if (values["email"] and not address) or (values["phone"] and not number) or not (address or number):
            return {"error": "form", "text": _("Please write a correct WhatsApp number or email address.")}
        if len(values["name"]) > 100 or len(values["email"]) > 200 or len(values["message"]) > 2000:
            return {"error": "form", "text": _("The text is too long.")}

        conversation = self._conversation()
        if not conversation:
            conversation = conversation.create({"website_id": request.website.id, "lang": request.env.lang})
            request.session[SESSION_KEY] = conversation.id
        address_hash = conversation._address_hash(request.httprequest.remote_addr)
        if (not conversation._lock_address(address_hash) or conversation.lead_hash
                or conversation.search_count([("lead_hash", "=", address_hash)]) >= LEADS_PER_DAY):
            return {"error": "limit", "text": _("Your message was already sent. You can also use WhatsApp.")}

        self._save_lead(conversation, address_hash, {**values, "email": address, "phone": number}, _(
            "The visitor agreed to be contacted on %s (UTC).", fields.Datetime.now().replace(microsecond=0)))
        return {"ok": True, "text": _("Thank you. Your message was sent.")}

    def _save_lead(self, conversation, address_hash, values, note):
        found = request.env["sameh.ai.chunk"]._visible(request.website, request.env.lang, "sameh.service").filtered(
            lambda s: s.slug == values["service"])
        Lead = request.env["crm.lead"].sudo()
        situations = {
            "none": _("Does not use Odoo yet."), "has_odoo": _("Uses Odoo and wants more."), "problem": _("Uses Odoo and has a problem now.")}
        timings = {
            "now": _("Wants to start as soon as possible."), "quarter": _("Wants to start within three months."), "later": _("Only comparing now.")}
        # The growth module, when installed, has fields for the same two answers.
        extra = {
            field: values[key] for field, key, known in (("sg_situation", "situation", situations), ("sg_timing", "timing", timings))
            if field in Lead._fields and values[key] in known}
        # Same team, salesperson, type and medium as the contact form.
        summary = conversation._summary()
        lead = Lead.create(Lead.website_form_input_filter(request, {
            "name": _("Website assistant: %s", found.name or values["name"] or values["phone"] or values["email"]),
            "contact_name": values["name"] or False,
            "email_from": values["email"],
            "phone": values["phone"],
            "description": plaintext2html("\n".join(line for line in (
                values["message"],
                situations.get(values["situation"]),
                timings.get(values["timing"]),
                values["page"].startswith("/") and _("Page: %s", values["page"][:300]),
                summary and "\n" + _("Conversation with the assistant") + "\n" + "\n".join(summary) + "\n",
                note,
            ) if line)),
            "ss_service_id": found.id,
            "ss_source_url": values["page"][:300] if values["page"].startswith("/") else False,
            **extra,
        }))
        conversation.write({"lead_id": lead.id, "lead_hash": address_hash})

    def _contact_in_chat(self, conversation, address_hash, question, page):
        """A visitor who writes a number or an address into the chat wants an answer there: it becomes a lead.
        Later messages of the same conversation are added to it, so the reason is there even when it comes last."""
        lead = conversation.lead_id
        email, phone = conversation._find_contact(question)
        if lead:
            lead.write({name: value for name, value in (("email_from", email), ("phone", phone)) if value and not lead[name]})
            lead._message_log(body=_("Visitor: %s", question))
        elif ((email or phone) and conversation._lock_address(address_hash)
                and conversation.search_count([("lead_hash", "=", address_hash)]) < LEADS_PER_DAY):
            slugs = [card["slug"] for message in conversation.message_ids for card in message.cards or [] if card.get("slug")]
            self._save_lead(conversation, address_hash, {
                "name": "", "email": email, "phone": phone, "message": "", "situation": "", "timing": "",
                "service": slugs[-1] if slugs else "", "page": page and page.website_url or "",
            }, _("The visitor wrote the contact details into the chat on %s (UTC).", fields.Datetime.now().replace(microsecond=0)))
