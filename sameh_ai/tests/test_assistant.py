import json
import re

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged

from ..models import conversation as conv
from .common import FAKE_KEY, AiMixin, gemini


@tagged("post_install", "-at_install")
class TestAssistant(AiMixin, HttpCase):

    def setUp(self):
        super().setUp()
        self.website = self.env["website"].get_current_website()
        self.service = self.env["sameh.service"].create({
            "name": "Zebra support", "slug": "zebra-support", "is_published": True, "body": "<p>We repair zebrafish pipelines.</p>"})
        self.env["sameh.ai.chunk"]._refresh()
        self.set_param("gemini_api_key", FAKE_KEY)
        self.set_param("assistant_enabled", "True")
        self.token = None
        if "sameh.ad" in self.env:  # the offers of the installed website do not count here
            self.env["sameh.ad"].search([]).state = "draft"

    def rpc(self, route, **params):
        return self.make_jsonrpc_request("/sameh_ai/" + route, params)

    def start(self):
        self.token = self.rpc("start")["token"]

    def ask(self, question="Do you repair zebrafish?", **params):
        return self.rpc("ask", question=question, token=self.token, **params)

    def model_says(self, reply="Yes, we repair pipelines.", status="answered", sources=(1,), actions=(), times=1):
        self.answer(*[gemini({
            "status": status, "reply": reply, "source_ids": list(sources),
            "actions": [{"type": kind, "id": number, "query": query} for kind, number, query in actions]})] * times)

    def offer(self, **values):
        today = fields.Date.today()
        return self.env["sameh.ai.offer"].create({
            "name": "Zebra week", "text": "Free zebra check", "url": "/contactus", "lang": "en_US",
            "date_start": today, "date_end": today, "is_published": True, **values})

    def test_off_by_default(self):
        self.set_param("assistant_enabled", False)
        self.assertEqual(self.rpc("start"), {"error": "off"})
        self.assertNotIn("sa-root", self.url_open("/").text)
        self.set_param("assistant_enabled", "True")
        self.set_param("gemini_api_key", False)
        self.assertEqual(self.rpc("ask", question="x", token="x"), {"error": "off"})
        self.assertEqual(self.rpc("lead", token="x"), {"error": "off"})

    def test_page_has_panel_and_no_key(self):
        text = self.url_open("/services/zebra-support").text
        self.assertIn("sa-root", text)
        self.assertNotIn(FAKE_KEY, text)

    def test_answer_with_sources(self):
        self.start()
        self.model_says()
        result = self.ask()
        self.assertEqual(result["text"], "Yes, we repair pipelines.")
        self.assertEqual([(card["kind"], card["url"]) for card in result["cards"]], [("page", "/services/zebra-support")])
        self.assertFalse(result["lead"])
        sent = self.sent()
        self.assertNotIn("tools", sent)
        self.assertNotIn("zebrafish", str(sent["systemInstruction"]), "visitor and page text is never in the system prompt")
        data = json.loads(sent["contents"][-1]["parts"][0]["text"])
        self.assertEqual(data["visitor_message"], "Do you repair zebrafish?")
        self.assertEqual(data["offers"], [])
        self.assertEqual(len(self.rpc("start")["messages"]), 2, "the same visitor sees the conversation again")
        self.opener.cookies.clear()
        self.assertEqual(self.rpc("start")["messages"], [])

    def test_answer_is_controlled(self):
        self.start()
        self.model_says("See https://evil.example/x now", sources=[1, 77])
        result = self.ask()
        self.assertNotIn("evil", result["text"])
        self.assertEqual(len(result["cards"]), 1)
        self.model_says("Trust me.", sources=[])
        result = self.ask()
        self.assertTrue(result["lead"], "no source means not known")
        self.assertNotIn("Trust", result["text"])
        for text in ("It costs $500.", "السعر 500 ريال", "Ready in 3 weeks", "خلال ٣ أيام"):
            self.assertTrue(conv.FORBIDDEN.search(text), text)
        for text in ("Odoo 18 to 19", "Tested with 10K order lines", "أودو 19"):
            self.assertFalse(conv.FORBIDDEN.search(text), text)
        self.model_says("It costs 500 USD.")
        self.assertNotIn("500", self.ask()["text"])

    def test_actions_are_checked(self):
        self.start()
        hidden = self.env["sameh.service"].create({"name": "Hidden", "slug": "hidden-one"})
        draft_offer = self.offer(is_published=False)
        self.model_says("Which one?", "clarify", [], [("show_service", hidden.id, ""), ("show_offer", draft_offer.id, ""), ("whatsapp", 0, "")])
        self.website.ss_whatsapp = False
        result = self.ask("hello")
        self.assertEqual((result["cards"], result["whatsapp"]), ([], False))
        self.website.ss_whatsapp = "201234567890"
        offer = self.offer()
        self.model_says("Here.", "clarify", [], [("show_service", self.service.id, ""), ("show_offer", offer.id, ""), ("whatsapp", 0, "")])
        result = self.ask("hello")
        self.assertEqual([(card["kind"], card["url"]) for card in result["cards"]],
                         [("service", "/services/zebra-support"), ("offer", "/contactus")])
        self.assertTrue(result["whatsapp"].startswith("https://wa.me/201234567890"))
        self.model_says("Results.", "clarify", [], [("search", 0, "zebrafish"), ("lead_form", 0, "")])
        result = self.ask("hello")
        self.assertEqual([card["url"] for card in result["cards"]], ["/services/zebra-support"])
        self.assertTrue(result["lead"])

    def test_page_greeting(self):
        text = self.url_open("/services/zebra-support").text
        greeting = self.env["sameh.ai.greeting"].search([("kind", "=", "service")], limit=1)
        self.assertIn(greeting.ask_label, text)
        self.assertIn("sa-hello", text)
        self.assertIn("Does this service fit you? Ask me.", text)
        self.assertNotIn("data-quiet", text)
        self.assertIn("data-quiet", self.url_open("/contactus").text)
        self.assertIn("data-sound", text)
        self.set_param("sound", "False")
        self.assertNotIn("data-sound", self.url_open("/services/zebra-support").text)
        blog = self.env["blog.blog"].create({"name": "Odoo support", "seo_name": "odoo-support"})
        slow = self.env["blog.post"].create({"name": "Slow", "blog_id": blog.id, "seo_name": "odoo-slow", "is_published": True})
        found = self.env["sameh.ai.greeting"]._for_page(slow)
        self.assertEqual(found["kind"], "support")
        self.assertIn("slow", found["text"].lower())
        self.post.assert_not_called()

    def test_page_token(self):
        Greeting = self.env["sameh.ai.greeting"]
        token = Greeting._page_token(self.service)
        self.assertEqual(Greeting._page_from_token(token, self.website, "en_US"), self.service)
        other = self.env["sameh.service"].create({"name": "Other", "slug": "other-one"})
        for bad in ("", None, 5, "x", token[:-1] + "0", token.replace(str(self.service.id), str(other.id), 1), "res.users,1," + "0" * 32, Greeting._page_token(other)):
            if bad != token:
                self.assertFalse(Greeting._page_from_token(bad, self.website, "en_US"), bad)
        self.start()
        self.model_says(times=2)
        self.ask(page=token)
        self.assertIn("Zebra support", str(json.loads(self.sent()["contents"][-1]["parts"][0]["text"])["current_page"]))
        self.ask(page="sameh.service,%d,bad" % self.service.id)
        self.assertFalse(json.loads(self.sent()["contents"][-1]["parts"][0]["text"])["current_page"])

    def test_scope_and_years(self):
        self.start()
        self.model_says("The capital is Paris.", "off_topic")
        result = self.ask("What is the capital of France?")
        self.assertNotIn("Paris", result["text"])
        self.assertEqual(result["cards"], [])
        self.model_says("We repair pipelines. Sameh has 3 years of experience.")
        self.assertEqual(self.ask()["text"], "We repair pipelines.")
        for text in ("three years", "٣ سنوات", "ثلاث سنوات", "years of experience", "سنوات خبرة"):
            self.assertTrue(conv.YEARS.search(text), text)

    def test_price_and_years(self):
        self.start()
        self.model_says("I give no number of years of experience. The price comes in writing after Sameh has seen the case.")
        self.assertEqual(self.ask("How many years and what does it cost?")["text"][:28], "I give no number of years of")
        self.model_says("He has 5 years of experience. What matters is the work.")
        text = self.ask("How many years?")["text"]
        self.assertTrue(text.startswith("I do not give a number of years."), text)
        self.assertNotIn("5", text)

    def test_projects_and_certificates(self):
        if "sameh.credential" not in self.env:
            self.skipTest("sameh_credentials is not installed")
        self.env["sameh.credential"].search([]).is_published = False
        self.env["sameh.credential"].create({
            "name": "Zebra Course", "issuer": "Zebra School", "verify_url": "https://example.com/v", "covers": "Stripes.", "is_published": True})
        self.env["sameh.ai.chunk"]._refresh()
        self.start()
        self.model_says()
        result = self.ask("How much experience does he have?")
        page = json.loads(self.sent()["contents"][-1]["parts"][0]["text"])["pages"][0]
        self.assertEqual(page["title"], "Zebra Course")
        self.assertIn("Certificate of completion", page["text"])
        self.assertEqual(result["cards"][0]["url"], "/about#certificates")

    def test_facts_name_no_years(self):
        from ..facts import KNOWN_FACTS
        self.assertFalse(conv.YEARS.search(KNOWN_FACTS))

    def test_privacy(self):
        name = {"deepseek": "People's Republic of China", "gemini": "Gemini API", "claude": "Anthropic"}
        for provider in name:
            self.set_param("provider", provider)
            self.set_param(provider + "_api_key", FAKE_KEY)
            arch = self.env["ir.qweb"].with_context(website_id=self.website.id)._render(
                "sameh_ai.privacy_processing", {"website": self.website})
            self.assertEqual([key for key, text in name.items() if text in str(arch)], [provider])
        self.assertEqual(self.url_open("/privacy").status_code, 200)
        self.assertNotIn("China", self.url_open("/services/zebra-support").text)

    def test_offers(self):
        self.assertEqual(self.rpc("start")["offers"], [])
        self.offer(date_start="2020-01-01", date_end="2020-01-02")
        self.offer(date_start="2999-01-01", date_end="2999-01-02")
        self.offer(is_published=False)
        self.assertEqual(self.rpc("start")["offers"], [])
        self.offer()
        self.assertEqual([card["title"] for card in self.rpc("start")["offers"]], ["Zebra week"])
        for url in ("https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)"):
            with self.assertRaises(ValidationError):
                self.offer(url=url)

    def test_ads_are_offers(self):
        if "sameh.ad" not in self.env:
            self.skipTest("sameh_ads is not installed")
        values = {
            "name": "Zebra ad", "headline": "Zebra check", "text": "We look at it.", "button_label": "See it", "link_type": "service",
            "service_id": self.service.id, "image_alt": "A zebra",
            "image_1920": "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="}
        ad = self.env["sameh.ad"].create(values)
        self.assertEqual(self.rpc("start")["offers"], [], "not approved")
        ad.state = "approved"
        self.start()
        self.model_says(actions=[("show_service", self.service.id, "")])
        offers = [card for card in self.ask()["cards"] if card["kind"] == "offer"]
        self.assertEqual([card["title"] for card in offers], ["Zebra check"])

    def test_contact_details_do_not_leave(self):
        self.start()
        self.model_says(times=2)
        self.ask("I am at visitor@example.com or +20 101 234 5678, do you repair zebrafish on Odoo 17?")
        self.rpc("lead", token=self.token, name="Secretname", phone="+201012345678", message="Secretneed", consent=True)
        self.ask()
        self.assertEqual(self.post.call_count, 2)
        sent = json.dumps([call.kwargs["json"] for call in self.post.call_args_list])
        for text in ("visitor@example.com", "5678", "Secretname", "Secretneed"):
            self.assertNotIn(text, sent)
        self.assertIn("Odoo 17", sent)

    def test_service_problem(self):
        self.start()
        self.answer(gemini({}, finish="SAFETY"))
        self.assertTrue(self.ask()["lead"])
        self.assertEqual(self.env["sameh.ai.message"].search([], limit=1, order="id desc").status, "error")

    def test_limits(self):
        self.assertEqual(self.rpc("ask", question="zebrafish", token="wrong"), {"error": "session"})
        self.start()
        self.assertEqual(self.ask("x" * 501)["error"], "length")
        self.assertEqual(self.ask(["zebrafish"])["error"], "length")
        self.model_says(times=conv.PER_MINUTE)
        for _i in range(conv.PER_MINUTE):
            self.ask()
        self.opener.cookies.clear()
        self.start()
        self.assertEqual(self.ask()["cards"], [], "a new session does not reset the limit of the address")
        self.assertEqual(self.post.call_count, conv.PER_MINUTE)

    def test_conversation_cap(self):
        self.start()
        self.model_says()
        self.ask()
        conversation = self.env["sameh.ai.conversation"].search([], limit=1)
        self.env["sameh.ai.message"].create(
            [{"conversation_id": conversation.id, "role": "user", "body": "q"}] * conv.MAX_QUESTIONS)
        self.ask()
        self.assertEqual(self.post.call_count, 1)

    def test_lead(self):
        self.start()
        data = {"token": self.token, "name": "Visitor", "email": "visitor@example.com", "message": "<b>Help</b>",
                "situation": "problem", "timing": "bad",
                "service": "zebra-support", "page": "/services"}
        count = self.env["crm.lead"].search_count([])
        self.assertEqual(self.rpc("lead", **data)["error"], "form", "no consent")
        self.assertEqual(self.rpc("lead", **{**data, "consent": True, "email": ""})["error"], "form")
        self.assertEqual(self.rpc("lead", **{**data, "consent": True, "token": "bad"})["error"], "session")
        self.assertTrue(self.rpc("lead", **{**data, "consent": True, "company_site": "x"})["ok"])
        self.assertEqual(self.env["crm.lead"].search_count([]), count)
        self.assertTrue(self.rpc("lead", **data, consent=True)["ok"])
        lead = self.env["crm.lead"].search([], limit=1, order="id desc")
        self.assertEqual((lead.contact_name, lead.email_from, lead.ss_service_id), ("Visitor", "visitor@example.com", self.service))
        self.assertNotIn("<b>", str(lead.description))
        self.assertIn("has a problem now", str(lead.description))
        self.assertIn("/services", str(lead.description))
        self.assertEqual(self.rpc("lead", **data, consent=True)["error"], "limit")
        self.assertEqual(self.env["crm.lead"].search_count([]), count + 1)

    def test_number_in_the_chat(self):
        """A WhatsApp number written into the chat is a lead, with the reason that comes before and after it."""
        self.start()
        self.model_says(times=3)
        count = self.env["crm.lead"].search_count([])
        self.assertFalse(self.ask("Our zebrafish stock is wrong")["lead"])
        self.assertFalse(self.ask("my number is +20 101 234 5678")["lead"], "It is not asked for again.")
        lead = self.env["crm.lead"].search([], limit=1, order="id desc")
        self.assertEqual(self.env["crm.lead"].search_count([]), count + 1)
        self.assertEqual(lead.phone.replace(" ", ""), "+201012345678")
        self.assertIn("stock is wrong", str(lead.description))
        self.ask("the shop is in Cairo, visitor@example.com")
        self.assertEqual(self.env["crm.lead"].search_count([]), count + 1)
        self.assertEqual(lead.email_from, "visitor@example.com")
        self.assertIn("in Cairo", str(lead.message_ids.mapped("body")))

    def test_when_whatsapp_is_asked(self):
        """In the second reply, after the reason; never in the first, never once the number is there."""
        self.start()
        self.model_says(times=4)
        for question in ("Our zebrafish stock is wrong", "two shops", "+201012345678", "thanks"):
            self.ask(question)
        sent = [json.dumps(call.kwargs["json"]) for call in self.post.call_args_list]
        self.assertEqual([bool(re.search(r'ask_for_whatsapp\W+true', text)) for text in sent], [False, True, False, False])

    def test_lead_needs_only_a_way_back(self):
        self.start()
        data = {"token": self.token, "message": "Stock", "consent": True}
        self.assertEqual(self.rpc("lead", **data)["error"], "form")
        self.assertTrue(self.rpc("lead", **data, phone="01012345678")["ok"])

    def test_public_cannot_read(self):
        public = self.env.ref("base.public_user")
        for model in ("conversation", "message", "usage", "suggestion", "chunk", "offer", "studio", "greeting", "model"):
            with self.assertRaises(AccessError):
                self.env["sameh.ai." + model].with_user(public).search([])

    def test_retention(self):
        conversation = self.env["sameh.ai.conversation"].create({"website_id": self.website.id})
        kept = self.env["sameh.ai.conversation"].create({"website_id": self.website.id})
        self.env.cr.execute("UPDATE sameh_ai_conversation SET create_date = now() - interval '91 days' WHERE id = %s", [conversation.id])
        self.env.invalidate_all()
        self.env["sameh.ai.conversation"]._gc_conversations()
        self.assertFalse(conversation.exists())
        self.assertTrue(kept.exists())

    def test_styles_compile(self):
        """One wrong rule would take all styles of the bundle away."""
        for name in ("web.assets_frontend", "sameh_ai.assets_assistant"):
            bundle = self.env["ir.qweb"]._get_asset_bundle(name, css=True, js=False)
            bundle.css()
            self.assertFalse(bundle.css_errors)
