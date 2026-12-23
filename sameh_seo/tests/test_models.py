from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.sameh_seo.models.seo_mixins import add_heading_ids, get_toc, is_safe_url


@tagged("post_install", "-at_install")
class TestModels(TransactionCase):

    def test_heading_ids(self):
        html = add_heading_ids('<h2>How to fix it?</h2><h2 class="a">How to fix it?</h2><h3>كيف تصلحها؟</h3><h2 id="x">Kept</h2>')
        self.assertEqual([item["id"] for item in get_toc(html)], ["how-to-fix-it", "how-to-fix-it-2", "كيف-تصلحها", "x"])
        self.assertEqual(add_heading_ids(html), html)

    def test_heading_ids_are_the_same_in_every_language(self):
        self.env["res.lang"]._activate_lang("ar_001")
        post = self.env["blog.post"].create({"name": "P", "content": "<h2>First part</h2><p>Text</p>"})
        post.update_field_translations("content", {"ar_001": {"First part": "الجزء الأول", "Text": "نص"}})
        self.assertEqual(post.with_context(lang="ar_001")._ss_toc(),
                         [{"level": 2, "id": "first-part", "text": "الجزء الأول"}])

    def test_safe_url(self):
        for url in ("https://example.com/a?b=c", "http://example.com"):
            self.assertTrue(is_safe_url(url), url)
        for url in ("javascript:alert(1)", "//example.com", "https://a@b.com", "https://", 'https://a.com/"x', "/page", None):
            self.assertFalse(is_safe_url(url), url)
        with self.assertRaises(ValidationError):
            self.env["blog.post"].create({"name": "P", "canonical_url": "javascript:alert(1)"})

    def test_slug(self):
        first = self.env["sameh.service"].create({"name": "Odoo & More"})
        second = self.env["sameh.service"].create({"name": "Odoo & More"})
        self.assertEqual((first.slug, second.slug), ("odoo-more", "odoo-more-2"))
        self.assertTrue(self.env["sameh.service"].create({"name": "خدمة"}).slug)
        with self.assertRaises(ValidationError):
            first.slug = "Not Good/"

    def test_visitor_rights(self):
        service = self.env["sameh.service"].create({"name": "Hidden"})
        public = service.with_user(self.env.ref("base.public_user"))
        with self.assertRaises(AccessError), mute_logger("odoo.addons.base.models.ir_rule"):
            public.read(["name"])
        service.is_published = True
        self.assertEqual(public.read(["name"])[0]["name"], "Hidden")
        with self.assertRaises(AccessError), mute_logger("odoo.addons.base.models.ir_model"):
            public.write({"name": "x"})

    def test_topic_and_related(self):
        Post = self.env["blog.post"]
        blog = self.env["blog.blog"].create({"name": "B"})
        pillar = Post.create({"name": "Guide", "blog_id": blog.id, "is_published": True})
        posts = Post.create([
            {"name": "A%d" % i, "blog_id": blog.id, "is_published": True, "pillar_post_id": pillar.id} for i in range(3)])
        self.assertEqual(posts[0]._ss_cluster()[0], pillar)
        self.assertEqual(posts[0]._ss_related_posts()[:2].sorted("id"), posts[1:])
        posts[0].related_post_ids = pillar
        self.assertEqual(posts[0]._ss_related_posts(), pillar)
        with self.assertRaises(ValidationError):
            pillar.pillar_post_id = posts[0]

    def test_link_suggestions(self):
        service = self.env["sameh.service"].create({
            "name": "Zeppelin Repair", "slug": "zeppelin", "focus_keyword": "zeppelin repair", "is_published": True})
        post = self.env["blog.post"].create({"name": "P", "content": "<p>All about Zeppelin repair today</p>"})
        self.assertIn("/services/zeppelin", post.link_suggestions)
        post.content = '<p>All about <a href="/services/zeppelin">Zeppelin repair</a></p>'
        post.invalidate_recordset(["link_suggestions"])
        self.assertNotIn("/services/zeppelin", post.link_suggestions or "")
        self.assertTrue(service.exists())
