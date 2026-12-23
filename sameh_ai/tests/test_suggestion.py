from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import FAKE_KEY, AiMixin, gemini


@tagged("post_install", "-at_install")
class TestSuggestion(AiMixin, TransactionCase):

    def setUp(self):
        super().setUp()
        self.website = self.env["website"].get_current_website()
        self.env["res.lang"]._activate_lang("ar_001")
        self.website.language_ids |= self.env["res.lang"].search([("code", "=", "ar_001")])
        self.blog = self.env["blog.blog"].create({"name": "B"})
        self.service = self.env["sameh.service"].create({
            "name": "Zebra support", "slug": "zebra-support", "is_published": True, "body": "<p>Short.</p>", "focus_keyword": "zebra help"})
        self.article = self.env["blog.post"].create({
            "name": "Zebra article", "blog_id": self.blog.id, "content": "<p>Short.</p>", "is_published": True,
            "post_date": "2020-01-01", "focus_keyword": "zebra help"})
        self.designer = new_test_user(self.env, "sa_designer", groups="base.group_user,website.group_website_designer")
        self.Suggestion = self.env["sameh.ai.suggestion"].with_user(self.designer)

    def about(self, record):
        return self.Suggestion.search([("res_model", "=", record._name), ("res_id", "=", record.id)])

    def test_rules_without_key(self):
        self.Suggestion.action_run_checks()
        kinds = set(self.about(self.article).mapped("type"))
        self.assertEqual(kinds, {"outdated", "page_improvement", "internal_link", "cluster"})
        self.assertEqual(set(self.about(self.service).mapped("type")), {"gap", "page_improvement", "internal_link", "overlap"})
        self.assertTrue(self.about(self.article).filtered(lambda s: ":lang:" in s.fingerprint))
        self.about(self.service).filtered(lambda s: s.type == "gap").action_dismiss()
        count = self.Suggestion.search_count([])
        self.article.write({"last_reviewed_date": "2999-01-01", "content": '<p><a href="/services/zebra-support">x</a></p>'})
        self.Suggestion.action_run_checks()
        self.assertEqual(self.Suggestion.search_count([]), count - 2, "solved ones leave, nothing is doubled")
        self.assertEqual(self.about(self.service).filtered(lambda s: s.type == "gap").state, "dismissed")

    def test_ideas(self):
        self.registry_enter_test_mode()
        self.set_param("gemini_api_key", FAKE_KEY)
        idea = {"type": "new_article", "title": "How to help a zebra", "detail": "d", "focus_keyword": "k", "page_id": 1}
        self.answer(gemini({"suggestions": [idea]}), gemini({"suggestions": [idea]}))
        self.Suggestion.action_ask_ideas()
        self.Suggestion.action_ask_ideas()
        found = self.Suggestion.search([("source", "=", "model")])
        self.assertEqual(found.mapped("name"), ["How to help a zebra"])
        self.assertTrue(found.page_url)
        self.assertIn("Never invent clients", str(self.sent()["systemInstruction"]))
        self.assertIn("TatPack", str(self.sent()["systemInstruction"]))

    def test_write_goes_to_the_studio(self):
        for kind, model in (("new_article", "blog.post"), ("new_service_page", "sameh.service")):
            idea = self.Suggestion.create({"type": kind, "name": "Zebra", "website_id": self.website.id})
            action = idea.action_write_draft()
            item = self.env[action["res_model"]].browse(action["res_id"])
            self.assertEqual((item._name, item.kind, item.state, idea.state), ("sameh.ai.studio", model, "new", "accepted"))
            self.assertIn("Zebra", item.request)

    def test_article_plan(self):
        plan = [("source", "=", "plan")]
        self.Suggestion.search(plan).unlink()
        self.Suggestion._load_article_plan()
        ideas = self.Suggestion.search(plan)
        self.assertEqual(len(ideas), 10)
        ideas[0].action_dismiss()
        self.Suggestion._load_article_plan()
        self.Suggestion.action_run_checks()
        self.assertEqual(self.Suggestion.search_count(plan), 10, "no doubles, and the checks leave them")
        item = self.env["sameh.ai.studio"].browse(ideas[1].action_write_draft()["res_id"])
        self.assertIn("Outline", item.request)

    def test_access(self):
        employee = new_test_user(self.env, "sa_employee", groups="base.group_user")
        with self.assertRaises(AccessError):
            self.env["sameh.ai.suggestion"].with_user(employee).action_run_checks()
        with self.assertRaises(AccessError):
            self.env["sameh.ai.chunk"].with_user(employee).action_refresh()
