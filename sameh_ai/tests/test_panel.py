import json

from odoo.tests import HttpCase, tagged

from .common import FAKE_KEY, AiMixin, gemini

JS = """
(async () => {
    const until = async (check, what) => {
        for (let i = 0; i < 100; i++) {
            const value = check();
            if (value) { return value; }
            await new Promise((resolve) => setTimeout(resolve, 50));
        }
        throw new Error("timeout: " + what);
    };
    const assert = (ok, what) => { if (!ok) { throw new Error(what); } };
    const $ = (selector) => document.querySelector(".sa-root " + selector);
    const shown = (selector) => $(selector) && $(selector).offsetParent !== null;
    await until(() => shown(".sa-launcher"), "launcher");
    assert(!shown(".sa-panel"), "closed at first");
    window.dispatchEvent(new Event("scroll"));
    await until(() => shown(".sa-panel.sa-compact .sa-hello") || shown(".sa-invite"), "greeting");
    assert(!document.querySelector(".sa-root").contains(document.activeElement), "no stolen focus");
    if (shown(".sa-launcher")) { $(".sa-launcher").click(); } else { $(".sa-question").focus(); }
    await until(() => shown(".sa-starters"), "open");
    assert(document.activeElement === $(".sa-question"), "focus in the question");
    assert(shown(".sa-note"), "notice before the first message");
    $(".sa-starter").click();
    await until(() => $(".sa-message-assistant"), "answer");
    assert($(".sa-message-assistant").textContent.includes("<b>Yes</b>"), "shown as text");
    assert(!$(".sa-message-assistant b"), "no html");
    assert($(".sa-message-assistant .sa-card").getAttribute("href") === "/services/zebra-support", "card");
    await until(() => shown(".sa-call-me") && !$(".sa-send").disabled, "call button");
    assert(!shown("#sa-lead"), "the form never opens by itself");
    assert(!shown(".sa-starters"), "starters gone");
    $(".sa-call-me").click();
    await until(() => shown("#sa-name"), "form");
    assert(!shown(".sa-log") && !shown(".sa-question"), "the form has the panel for itself");
    $("#sa-name").value = "Browser Visitor";
    $("#sa-phone").value = "+20 100 000 0000";
    $(".sa-main:not(.sa-send)").click();
    await until(() => shown(".sa-feedback"), "consent asked");
    assert(shown("#sa-lead"), "not sent without consent");
    $("[name=consent]").click();
    $(".sa-main:not(.sa-send)").click();
    await until(() => !shown("#sa-lead") && shown(".sa-question"), "sent");
    $(".sa-question").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await until(() => shown(".sa-launcher"), "closed with Escape");
    assert(document.activeElement === $(".sa-launcher"), "focus returns");
    console.log("test successful");
})().catch((error) => console.error(error.message));
"""


@tagged("post_install", "-at_install")
class TestPanel(AiMixin, HttpCase):

    def test_panel(self):
        service = self.env["sameh.service"].create({
            "name": "Zebra support", "slug": "zebra-support", "is_published": True, "body": "<p>Which service fits a slow zebra.</p>"})
        self.env["sameh.ai.chunk"]._refresh()
        self.set_param("gemini_api_key", FAKE_KEY)
        self.set_param("assistant_enabled", "True")

        def reply(url, **options):
            data = json.loads(options["json"]["contents"][-1]["parts"][0]["text"])
            assert data["services"]
            return gemini({
                "status": "answered", "reply": "<b>Yes</b>", "source_ids": [1],
                "actions": [{"type": "show_service", "id": service.id, "query": ""}, {"type": "lead_form", "id": 0, "query": ""}]})

        self.post.side_effect = reply
        self.browser_js("/services/zebra-support", JS, ready="odoo.isReady === true")
        lead = self.env["crm.lead"].search([], limit=1, order="id desc")
        self.assertEqual((lead.contact_name, lead.ss_service_id), ("Browser Visitor", service))
