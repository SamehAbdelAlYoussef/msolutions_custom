import base64
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models import visibility_provider


@tagged("post_install", "-at_install")
class TestFigures(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Recommendation = cls.env["sameh.growth.recommendation"]
        cls.website = cls.env["website"].get_current_website()
        cls.website.write({"domain": "https://sameh.ink", "sg_brand_terms": "Sameh Abdelaal, سامح عبدالعال"})
        cls.service = cls.env["sameh.service"].create({
            "name": "Zebra Repair", "slug": "zebra-repair", "is_published": True, "focus_keyword": "zebra repair"})
        cls.question = cls.env["sameh.visibility.question"].create({"name": "Who repairs zebras?"})
        cls.platform = cls.env.ref("sameh_growth.platform_1")

    def _import(self, kind, text, **values):
        return self.env["sameh.growth.import"].create({
            "kind": kind, "file": base64.b64encode(text.encode()),
            "date_from": "2026-11-01", "date_to": "2026-11-30", **values}).action_import()

    def _found(self, key):
        return self.Recommendation.search([("key", "=", key)])

    def test_search_import(self):
        text = '\ufeffTop queries,Clicks,Impressions,CTR,Position\nzebra repair price,4,"1,200",0.33%,8.4\nodd purple thing,0,50,0%,31.2\n'
        self._import("query", text)
        lines = self.env["sameh.search.metric"]._latest("query")
        self.assertEqual(lines[0].impressions, 1200)
        self.assertAlmostEqual(lines[0].ctr, 100 * 4 / 1200, 2)
        self._import("query", text)
        self.assertEqual(len(self.env["sameh.search.metric"]._latest("query")), 2, "Same period: replaced")
        self.assertTrue(self._found("query:odd purple thing"))
        self.assertFalse(self._found("query:zebra repair price"), "The service targets this phrase")
        self._import("page", "Page,Clicks,Impressions,CTR,Position\nhttps://sameh.ink/ar/services/zebra-repair,2,900,0.2%,6\n")
        task = self._found("ctr:https://sameh.ink/ar/services/zebra-repair")
        self.assertEqual((task.res_model, task.res_id), ("sameh.service", self.service.id))
        self.assertEqual(task.action_open_record()["res_id"], self.service.id)

    def test_bad_files(self):
        for kind, text in (
            ("query", "a,b,c,d,e\nx,1,2\n"), ("query", "a,b,c,d,e\nx,one,2,3,4\n"), ("query", "only,a,title,line,here"),
            ("page", "Top queries,b,c,d,e\nzebra,1,2,3,4\n"), ("query", "PK\x03\x04"),
            ("visibility", "question,date\nx,2026-01-01\n"),
            ("visibility", "question,platform,date\nx,Nothing,2026-01-01\n"),
            ("visibility", "question,platform,date\nx,ChatGPT,31/12/2026\n"),
        ):
            with self.subTest(text=text), self.assertRaises(UserError), self.env.cr.savepoint():
                self._import(kind, text)

    def test_visibility_import(self):
        self._import("visibility", (
            "question,platform,date,brand_mentioned,site_cited,cited_url,competitors,accuracy,evidence\n"
            'Who repairs zebras?,chatgpt,2026-11-02,no,no,,Acme; Beta,none,"Try Acme, or Beta"\n'))
        check = self.question.check_ids
        self.assertEqual(check.method, "csv")
        self.assertEqual(check.competitor_ids.mapped("name"), ["Acme", "Beta"])
        self.assertEqual(self.question.state, "absent")
        self.assertIn("Acme", self._found("absent:%s" % self.question.id).evidence)

    def test_question_state_uses_newest_result(self):
        Check = self.env["sameh.visibility.check"]
        base = {"question_id": self.question.id, "platform_id": self.platform.id}
        self.assertEqual(self.question.state, "never")
        Check.create({**base, "date": "2026-10-01", "brand_mentioned": True, "site_cited": True})
        self.assertEqual(self.question.state, "cited")
        Check.create({**base, "date": "2026-11-01"})
        self.assertEqual(self.question.state, "absent")
        Check.create({**base, "date": "2026-12-01", "brand_mentioned": True, "accuracy": "no"})
        self.Recommendation._refresh()
        self.assertTrue(self._found("accuracy:%s" % self.question.id))
        with self.assertRaises(ValidationError):
            Check.create({**base, "date": fields.Date.today() + timedelta(days=3)})

    def test_provider_is_off_until_configured(self):
        self.platform.write({"provider": "openai", "api_model": "some-model"})
        with patch.object(visibility_provider.requests, "post") as post:
            self.question.action_check_now()
            self.assertFalse(post.called)
            ICP = self.env["ir.config_parameter"].sudo()
            ICP.set_param("sameh_growth.openai_api_key", "secret")
            self.platform.invalidate_recordset(["is_ready"])
            self.assertFalse(self.platform.is_ready, "A key alone does not turn it on")
            ICP.set_param("sameh_growth.api_checks", "True")
            self.platform.invalidate_recordset(["is_ready"])
            post.return_value.ok = True
            post.return_value.json.return_value = {"output": [
                {"type": "web_search_call"},
                {"type": "message", "content": [{
                    "type": "output_text", "text": "Ask Sameh Abdelaal.",
                    "annotations": [{"type": "url_citation", "url": "https://www.sameh.ink/services"}]}]}]}
            self.question.action_check_now()
            check = self.question.check_ids
            self.assertTrue(check.brand_mentioned and check.site_cited)
            self.assertEqual((check.method, check.accuracy), ("api", "review"))
            post.return_value.ok = False
            post.return_value.status_code = 401
            action = self.question.action_check_now()
            self.assertIn("401", action["params"]["message"])
            self.assertNotIn("secret", action["params"]["message"])
            self.assertEqual(len(self.question.check_ids), 1)

    def test_content_rules(self):
        self.Recommendation._refresh()
        meta = self._found("meta:sameh.service:%s" % self.service.id)
        self.assertTrue(meta)
        self.assertTrue(self._found("service_posts:%s" % self.service.id))
        self.assertFalse(self._found("service_leads:%s" % self.service.id), "Nobody has seen the page yet")
        meta.action_dismiss()
        blog = self.env["blog.blog"].create({"name": "B"})
        post = self.env["blog.post"].create({
            "name": "Old", "blog_id": blog.id, "is_published": True, "post_date": "2020-01-01",
            "related_service_ids": [(4, self.service.id)]})
        visitor = self.env["website.visitor"].create({"access_token": "f" * 32})
        self.env["website.track"].create([
            {"visitor_id": visitor.id, "url": "https://sameh.ink/ar/services/zebra-repair?x=%s" % i} for i in range(25)])
        self.Recommendation._refresh()
        self.assertEqual(meta.state, "dismissed", "The choice is remembered")
        self.assertFalse(self._found("service_posts:%s" % self.service.id), "Solved")
        self.assertIn("25", self._found("service_leads:%s" % self.service.id).evidence)
        self.assertTrue(self._found("review:%s" % post.id))
        post.last_reviewed_date = fields.Date.today()
        self.env["crm.lead"].create({"name": "L", "ss_service_id": self.service.id})
        self.Recommendation._refresh()
        self.assertFalse(self._found("review:%s" % post.id))
        self.assertFalse(self._found("service_leads:%s" % self.service.id))

    def test_dashboard(self):
        self.env["crm.lead"].search([]).unlink()
        self.env["sameh.growth.event"].search([]).unlink()
        self.env["sameh.visibility.check"].search([]).unlink()
        action = self.env["sameh.growth.dashboard"].action_open()
        dashboard = self.env["sameh.growth.dashboard"].browse(action["res_id"])
        self.assertIn("No leads in this period.", dashboard.content)
        self.assertIn("No clicks recorded", dashboard.content)
        self.assertTrue(dashboard.recommendation_ids)
        self.env["crm.lead"].create({"name": "L", "ss_service_id": self.service.id, "sg_source_class": "ai"})
        self.env.invalidate_all()
        self.assertIn("Zebra Repair", dashboard.content)
        self.assertIn("AI assistant", dashboard.content)
        self._import("query", "q,Clicks,Impressions,CTR,Position\nzebra repair price,5,40,12.5%,8.4\n")
        self.env["sameh.visibility.check"].create({
            "question_id": self.question.id, "platform_id": self.platform.id, "brand_mentioned": True})
        self.env.invalidate_all()
        self.assertIn(">12.5%<", dashboard.content)
        self.assertIn(">8.4<", dashboard.content)
        self.assertIn(">100%<", dashboard.content)

    def test_website_editor_without_sales_role(self):
        editor = new_test_user(self.env, "growth_editor", "base.group_user,website.group_website_designer")
        self.env["crm.lead"].create({"name": "Secret name", "ss_service_id": self.service.id})
        Dashboard = self.env["sameh.growth.dashboard"].with_user(editor)
        dashboard = Dashboard.browse(Dashboard.action_open()["res_id"])
        self.assertIn("Zebra Repair", dashboard.content)
        self.assertNotIn("Secret name", dashboard.content)
        dashboard.recommendation_ids[:1].action_dismiss()
        with self.assertRaises(AccessError):
            self.env["crm.lead"].with_user(editor).search([]).mapped("name")

    def test_salesman_sees_the_score(self):
        salesman = new_test_user(self.env, "growth_sales", "base.group_user,sales_team.group_sale_salesman_all_leads")
        lead = self.env["crm.lead"].create({"name": "L", "sg_timing": "now"}).with_user(salesman)
        self.assertEqual(lead.sg_score, 20)
        self.assertIn("+20", lead.sg_score_reasons)
        with self.assertRaises(AccessError):
            self.env["sameh.lead.score.rule"].with_user(salesman).create({
                "name": "x", "domain": "[('phone', '!=', False)]"})

    def test_project_name_may_stay_latin(self):
        work = self.env["sameh.case.study"].create({"name": "BrandName", "slug": "brandname", "is_published": True})
        self.Recommendation._refresh()
        self.assertFalse(self._found("arabic:sameh.case.study:%s" % work.id))
        self.assertTrue(self._found("arabic:sameh.service:%s" % self.service.id))
