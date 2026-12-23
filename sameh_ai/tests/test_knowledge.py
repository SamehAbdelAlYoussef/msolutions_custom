from odoo.tests import TransactionCase, tagged

from ..models.knowledge import split_chunks, tokens


@tagged("post_install", "-at_install")
class TestKnowledge(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env["website"].get_current_website()
        cls.env["res.lang"]._activate_lang("ar_001")
        cls.website.language_ids |= cls.env["res.lang"].search([("code", "=", "ar_001")])
        cls.website.default_lang_id = cls.env.ref("base.lang_en")
        cls.Chunk = cls.env["sameh.ai.chunk"]
        cls.service = cls.env["sameh.service"].create({
            "name": "Zebra invoicing", "slug": "zebra-invoicing", "is_published": True,
            "body": "<p>We connect zebrafish invoices to the tax portal.</p>",
            "faq_ids": [(0, 0, {"name": "Which quokka?", "answer": "<p>The published quokka.</p>"})],
        })
        cls.service.update_field_translations("body", {"ar_001": {
            "We connect zebrafish invoices to the tax portal.": "نربط الفواتير الإلكترونية ببوابة الضرائب."}})
        cls.service.with_context(lang="ar_001").name = "ربط الفاتورة"
        cls.draft = cls.env["sameh.service"].create({
            "name": "Hidden zebrafish", "slug": "hidden-zebra", "body": "<p>secret zebrafish plan</p>"})
        cls.post = cls.env["blog.post"].create({
            "name": "Wombat guide", "blog_id": cls.env["blog.blog"].create({"name": "B"}).id,
            "content": "<p>wombat upgrade steps</p>", "is_published": True})
        cls.Chunk._refresh()

    def find(self, text, lang="en_US"):
        return self.Chunk._search_text(self.website, lang, text)

    def test_tokens(self):
        self.assertEqual(tokens("الفَاتورة"), tokens("فاتوره"))
        self.assertEqual(tokens("Invoices"), tokens("invoice"))
        self.assertFalse(tokens("' | & ! :* ()"))

    def test_split(self):
        self.assertEqual(split_chunks([]), [])
        chunks = split_chunks(["word " * 1000, "end"])
        self.assertTrue(all(len(chunk) <= 1300 for chunk in chunks))
        self.assertEqual(sum(chunk.count("word") for chunk in chunks), 1000)

    def test_search_both_languages(self):
        # Real articles about invoices of the installed website do not count here.
        self.Chunk.search([]).filtered(lambda chunk: "zebra" not in chunk.url).unlink()
        found = self.find("zebrafish?")
        self.assertEqual(found.mapped("url"), ["/services/zebra-invoicing"])
        self.assertIn("published quokka", found.content)
        found = self.find("كيف أربط الفواتير الالكترونية؟", "ar_001")
        self.assertEqual(found[0].lang, "ar_001")
        found = found.filtered(lambda chunk: chunk.url == "/ar/services/zebra-invoicing")
        self.assertIn("الضرائب", found[:1].content)

    def test_untranslated_is_not_arabic(self):
        chunks = self.Chunk.search([("res_model", "=", "blog.post"), ("res_id", "=", self.post.id)])
        self.assertEqual(chunks.mapped("lang"), ["en_US"])

    def test_only_published(self):
        self.assertFalse(self.Chunk.search([("content", "ilike", "secret zebrafish")]))
        self.service.is_published = False
        self.assertFalse(self.find("zebrafish"), "hidden at once, before the refresh")
        self.Chunk._refresh()
        self.assertFalse(self.find("zebrafish"))

    def test_scheduled_post_is_private(self):
        self.post.post_date = "2999-01-01"
        self.Chunk._refresh()
        self.assertFalse(self.find("wombat"))

    def test_change_schedules_refresh(self):
        cron = self.env.ref("sameh_ai.ir_cron_refresh")
        self.env.cr.precommit.data.pop("sameh_ai_refresh", None)
        before = self.env["ir.cron.trigger"].search_count([("cron_id", "=", cron.id)])
        self.service.body = "<p>zebrafish and numbat</p>"
        self.service.summary = "Again"
        self.assertEqual(self.env["ir.cron.trigger"].search_count([("cron_id", "=", cron.id)]), before + 1)
        self.assertFalse(self.find("quokka"))
        self.Chunk._refresh()
        self.assertTrue(self.find("numbat"))

    def test_faq_change_forgets_service(self):
        self.service.faq_ids.answer = "<p>corrected</p>"
        self.assertFalse(self.find("quokka"))

    def test_page_conditions_and_groups(self):
        view = self.env["ir.ui.view"].create({
            "name": "P", "type": "qweb", "key": "sameh_ai.test_page",
            "arch": '<t t-name="sameh_ai.test_page"><t t-call="website.layout"><div id="wrap"><p>open platypus</p>'
                    '<p groups="base.group_user">staff platypus</p>tail<p t-if="False">hidden platypus</p></div></t></t>'})
        page = self.env["website.page"].create({"view_id": view.id, "url": "/platypus", "is_published": True, "website_id": self.website.id})
        self.Chunk._refresh()
        text = self.find("platypus").content
        self.assertIn("open platypus", text)
        self.assertIn("tail", text)
        self.assertNotIn("staff", text)
        self.assertNotIn("hidden", text)
        view.visibility = "connected"
        self.assertFalse(self.find("platypus"))
        self.Chunk._refresh()
        self.assertFalse(self.find("platypus"))
        view.visibility = ""
        page.is_published = False
        self.Chunk._refresh()
        self.assertFalse(self.find("platypus"))
